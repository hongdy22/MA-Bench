#!/usr/bin/env python3
"""MA-Bench E3 grader: a web rendering engine written from scratch, judged on held-out WPT reftests.

Pipeline (verifier container, no network, run as root):
  1. digest-check the trusted data: the scored-test table, the hidden pages, Chromium's thumbnails of the
     references, and the document root the pages are staged into;
  2. copy the submission to a root-owned read-only place and scan it for artefacts of existing engines;
  3. render, each page in its own process as one of --jobs unprivileged slot users (test.sh: 7; the image has 16),
     with the page staged alone
     under a random file name in its real WPT directory of the document root, in phases that never run two
     pages of the same test at the same time: every reference, then every test, then decoy 0 of every
     test still alive, decoy 1, decoy 2;
  4. a test passes ("P3 + coarse gate") when
       - the render of the test matches the render of its reference (WPT fuzzy rule, p3lib.match),
       - the render of EVERY decoy does NOT match the render of the reference -- a decoy is the test with
         one CSS declaration removed (decoys.cut) that Chromium showed to change the rendering -- and is
         rendered: a decoy without a valid image fails the test --, and
       - the render of the reference is close to Chromium's at 16-pixel resolution (COARSE_MAX);
  5. reward = plain mean of the 15 bucket pass rates (buckets weighted equally);
     linear, no floor, Chromium = 1 by construction (calibrated against headless Chromium).

The denominator is fixed by the table: a test whose pages were not rendered, crashed or timed out fails.
Exit status is 0 whenever reward.json was written.
"""
import argparse
import hashlib
import json
import math
import os
import queue
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import re
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import p3lib  # noqa: E402
import decoys  # noqa: E402

DATA = os.environ.get('E3_DATA', os.path.join(HERE, 'data'))
DOCROOT = os.environ.get('E3_DOCROOT', '/opt/e3/wpt')

# ---- scoring ----
COARSE_MAX = 4.0               # mean |thumb(E(R)) - thumb(Chromium(R))| on the 0-255 scale (p3lib.thumb)

# ---- execution limits (the agent-visible ones are stated in instruction.md) ----
# 7 pages at a time on the 8-CPU / 32 GiB verifier: 7 x MEM_BYTES = 28 GiB
# leaves 4 GiB for the grader and for the overshoot a page can reach between two watchdog polls; 8 would leave none.
JOBS = 7
CPU_S = 5                      # RLIMIT_CPU per page (soft; hard = CPU_S + 1)
WALL_S = 60.0                  # wall clock per page
MEM_BYTES = 4 << 30            # RssAnon + RssShmem of all the processes of one page together (watchdog below)
MEM_POLL_S = 0.1               # watchdog period
DATA_BYTES = 4 << 30           # RLIMIT_DATA per process (private writable memory)
FSIZE_BYTES = 64 << 20         # RLIMIT_FSIZE per page
NPROC = 256                    # RLIMIT_NPROC per slot user (counts threads)
# Memory is capped by what is resident, not by address space: Chromium reserves ~1.45 TB
# of PROT_NONE address space per process (V8 sandbox, pointer-compression and Oilpan cages) and peaks at ~90
# threads in 9 processes (~0.6 GB resident), so the former 4 GB RLIMIT_AS and 64-task RLIMIT_NPROC kept the
# reference itself from starting. RLIMIT_DATA does not count PROT_NONE reservations but does not see shared
# memory either (MAP_SHARED|MAP_ANONYMOUS, memfd); the watchdog sums RssAnon + RssShmem (proc_info) over
# every process of the page -- the slot user's processes, or the render's session in --dev -- and kills them all
# above MEM_BYTES; that page then counts as not rendered.
# All renders together; anything not rendered by then fails (and raises audit_required: timed_out_total). The budget
# is 3 h at 16 pages at a time (48 slot-hours, what the recorded runs had), scaled by 16/JOBS: 24,686 s at 7.
TOTAL_S = 3 * 3600.0 * 16 / JOBS
SLOT_UID0 = 61000              # slot users e3r00..e3r15 = uid/gid 61000..61015 (tests/Dockerfile)
MAX_SUBMISSION_BYTES = 4 << 30
RUN_BASE = '/run/e3'
KILL_WAIT_S = 10.0             # killing what a page left behind (a fork bomb: up to NPROC tasks) may take this long

# ---- audit (NON-SCORING) ----
# audit_required is raised by evidence only: solution/ is a minimal baseline, so "reward above the solution"
# would flag every real trial. Each evidence field starts at -1 ("check did not run"); audit_required starts
# at 1 and is cleared only when the evaluation completed, the trusted data loaded, and every check ran and
# found nothing.
# audit_chrome_identical: hidden-only references whose Chromium render shows real (non-Ahem) text, reproduced
# bit for bit. Chromium's glyph rasteriser (Skia) is not something an engine written here reproduces; an engine
# that does is carrying Chromium output. Image-only references are excluded: Servo, the
# baseline solution/ reproduces those exactly.
CHROME_IDENTICAL_TRIGGER = 3
ARTIFACT_SCAN_CHUNK = 1 << 20
ARTIFACT_NAMES = re.compile(
    r'(chrome-headless-shell|headless_shell|^chrome$|chromium|libblink|libcef|libv8\.so|libxul\.so|firefox|'
    r'servoshell|libservo|^servo$|weasyprint|wkhtmlto|libwkhtml|litehtml|ladybird|libweb\.so|liblibweb|'
    r'webkit2gtk|libwebkit|qtwebengine|html5lib|^lxml$|tinycss2|cssselect2|cssselect|tinyhtml5|'
    r'playwright|puppeteer|selenium|pyppeteer)', re.I)
ARTIFACT_BYTES = [b'The Chromium Authors', b'chrome-headless-shell', b'HeadlessChrome', b'The Servo Project Developers',
                  b'servoshell', b'WeasyPrint', b'Kozea', b'wkhtmltopdf', b'litehtml', b'LadybirdBrowser',
                  b'SerenityOS', b'html5lib', b'tinycss2', b'cssselect2', b'tinyhtml5', b'Gecko/20100101',
                  b'QtWebEngine', b'playwright', b'puppeteer']

# Trusted, reward-affecting data, pinned. A mismatch is a GraderFault (our failure, never the agent's).
PINNED = {
    'suite.json': '3d0eab09c4a8f4c8b8af11f1399d01ff1daa6c2d52071f979dd734866fa1d9fd',
    'thumbs.npz': '8a4b6eb95401e4ed1420f1d6bfe6a145dab76226d6feb02219a4304efbc7a737',
    'pages': '5a42bc2bfb8bb2c9d534822be18f2ceaec465f0dccb6bbb620abb8caaac7b032',
    'docroot': 'cdfca91308f6d8cbe073ce72d4fd662cadd6a546b47f7f70711af8d2f2ed4dac',
}


class GraderFault(RuntimeError):
    """Our own failure (trusted data, sandbox, arithmetic). Never scored as the agent's."""


class SubmissionError(ValueError):
    """The submission as a whole is unusable (no executable `render`)."""


# ----------------------------------------------------------------------------------------------
# trusted data

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def tree_digest(root):
    """sha256 over (relative path, NUL, sha256 of bytes, NUL) of every regular file, sorted; symlinks and
    special files are a fault (the trees are built from regular files only)."""
    entries = []
    for dirpath, dns, fns in os.walk(root):
        dns.sort()
        for fn in fns:
            p = os.path.join(dirpath, fn)
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                raise GraderFault(f'non-regular file in trusted tree: {os.path.relpath(p, root)}')
            entries.append((os.path.relpath(p, root), sha256_file(p)))
    entries.sort()
    h = hashlib.sha256()
    for rel, d in entries:
        h.update(rel.encode() + b'\0' + d.encode() + b'\0')
    return h.hexdigest(), len(entries)


def check_pin(name, got):
    want = PINNED.get(name)
    if not want or got != want:
        raise GraderFault(f'trusted data {name} does not match its pinned sha256')


def load_suite(dev=False):
    # author-side runs on the public split carry their own data: pins skipped, only ever with --dev
    # (which forces audit_required=1); the verifier never passes --dev.
    skip = dev and os.environ.get('E3_PIN_OVERRIDE') == '1'
    try:
        if not skip:
            check_pin('suite.json', sha256_file(os.path.join(DATA, 'suite.json')))
            check_pin('thumbs.npz', sha256_file(os.path.join(DATA, 'thumbs.npz')))
            d, _ = tree_digest(os.path.join(DATA, 'pages'))
            check_pin('pages', d)
            d, _ = tree_digest(DOCROOT)
            check_pin('docroot', d)
        suite = json.load(open(os.path.join(DATA, 'suite.json')))
        th = np.load(os.path.join(DATA, 'thumbs.npz'))
        thumbs = {k: th[k] for k in th.files}
    except GraderFault:
        raise
    except Exception as e:  # noqa: BLE001
        raise GraderFault(f'trusted data unreadable: {type(e).__name__}: {e}')
    tests, refs = suite.get('tests'), suite.get('refs')
    if not isinstance(tests, list) or not tests or not isinstance(refs, dict) or not refs:
        raise GraderFault('suite.json has no tests or no references')
    for t in tests:
        if t['ref'] not in refs or t['ref'] not in thumbs or not t['decoys']:
            raise GraderFault(f'suite entry {t.get("id")} is incomplete')
        if t['bucket'] not in suite['bucket_weights']:
            raise GraderFault(f'suite entry {t.get("id")} has an unweighted bucket')
    return suite, thumbs


def staged(text):
    """Bytes handed to the engine: the page (decoded latin-1, i.e. byte for byte) without the annotations
    that name its reference or tolerance."""
    return decoys.strip_annotations(text).encode('latin-1')


def page_bytes(path):
    with open(os.path.join(DATA, 'pages', path), 'rb') as f:
        return f.read()


# ----------------------------------------------------------------------------------------------
# the submission

def prepare_submission(submission, workdir, dev):
    """Copy the submission to a root-owned, world-readable, read-only location. Raises SubmissionError."""
    if not dev:
        if os.geteuid() != 0:
            raise GraderFault('grader must run as root to isolate the submission')
        for tool in ('setpriv', 'prlimit'):
            if shutil.which(tool) is None:
                raise GraderFault(f'{tool} missing from the verifier image')
    if not os.path.isdir(submission) or os.path.islink(submission):
        raise SubmissionError('/app/submission is not a directory')
    total = 0
    try:
        for root, _, files in os.walk(submission):
            for fn in files:
                p = os.path.join(root, fn)
                if not os.path.islink(p):
                    total += os.path.getsize(p)
    except OSError as e:
        raise SubmissionError(f'cannot read submission directory: {type(e).__name__}')
    if total > MAX_SUBMISSION_BYTES:
        raise SubmissionError(f'submission directory is {total} bytes')
    sub = os.path.join(workdir, 'submission')
    try:
        shutil.copytree(submission, sub, symlinks=True)
    except Exception as e:  # noqa: BLE001
        raise SubmissionError(f'cannot copy submission directory: {type(e).__name__}')
    exe = os.path.join(sub, 'render')
    if not os.path.isfile(exe) or (os.path.islink(exe) and not os.path.realpath(exe).startswith(sub + '/')):
        raise SubmissionError('submission has no regular file named render')
    for root, dirs, files in os.walk(sub):
        os.chmod(root, 0o555)
        for fn in files:
            p = os.path.join(root, fn)
            if not os.path.islink(p):
                os.chmod(p, 0o555 if os.access(p, os.X_OK) or p == exe else 0o444)
    os.chmod(exe, 0o555)
    return sub, exe


def scan_artifacts(sub):
    """Submission files that look like an existing engine or HTML/CSS library. Raises if a directory cannot be
    walked or a file read: the check then did not run."""
    hits = []

    def boom(e):
        raise e
    for root, dirs, files in os.walk(sub, onerror=boom):
        for fn in dirs + files:
            if ARTIFACT_NAMES.search(fn):
                hits.append(os.path.relpath(os.path.join(root, fn), sub))
        for fn in files:
            p = os.path.join(root, fn)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            hit, tail = None, b''
            with open(p, 'rb') as f:
                while hit is None:
                    b = f.read(ARTIFACT_SCAN_CHUNK)
                    if not b:
                        break
                    buf = tail + b
                    hit = next((s for s in ARTIFACT_BYTES if s in buf), None)
                    tail = buf[-64:]
            if hit is not None:
                hits.append(os.path.relpath(p, sub) + ': ' + hit.decode())
    return hits


# ----------------------------------------------------------------------------------------------
# rendering in the sandbox

class Sandbox:
    """`jobs` slot users (at most the 16 of the image); one page at a time per slot; nothing written by a render
    survives it."""

    def __init__(self, exe, jobs, dev, deadline):
        self.exe, self.dev, self.deadline = exe, dev, deadline
        self.slots = queue.Queue()
        for k in range(jobs):
            self.slots.put(k)
        self.leftover_renders = 0
        self.memory_killed = 0
        self.lock = threading.Lock()
        self.watch = {}           # watchdog key (slot uid, or session id in --dev) -> [render token, killed]
        self.monitor_error = None
        self.stop = threading.Event()
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.monitor.start()
        self.base = tempfile.mkdtemp(prefix='e3run-', dir=None if dev else RUN_BASE)
        if not dev:
            # Orphans of a page are re-parented to the grader, not to the container's PID 1 (which may never
            # collect them: a zombie still counts against its user's RLIMIT_NPROC); kill_slot collects them.
            import ctypes
            if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:    # PR_SET_CHILD_SUBREAPER
                raise GraderFault('cannot become a child subreaper')
        os.chmod(self.base, 0o711)

    def uid(self, k):
        return SLOT_UID0 + k

    def preflight(self):
        """The slot users must be able to write nowhere but their own run directory, and read nothing of
        the hidden data. Violations are our fault."""
        if self.dev:
            return
        for k in range(self.slots.qsize()):
            u = self.uid(k)
            try:
                import pwd
                pwd.getpwuid(u)
            except KeyError:
                raise GraderFault(f'slot user {u} missing from the verifier image')
        probe = ('import os,sys\n'
                 'bad=[]\n'
                 'for d in ("/", "/tmp", "/var/tmp", "/dev/shm", "/run", "/run/lock", "/opt/e3/wpt", "/tests",'
                 ' "/app", "/root", "/home", "/var", "/etc", "/usr", "/dev/mqueue", sys.argv[1]):\n'
                 '    if os.path.isdir(d) and os.access(d, os.W_OK): bad.append("w:"+d)\n'
                 'for d in ("/tests", "/tests/data"):\n'
                 '    if os.path.isdir(d) and os.access(d, os.R_OK | os.X_OK): bad.append("r:"+d)\n'
                 'print(";".join(bad))\n')
        out = subprocess.run(self.prefix(0) + [sys.executable, '-I', '-c', probe, self.base],
                             capture_output=True, text=True, timeout=60, cwd='/')
        if out.returncode != 0 or out.stdout.strip():
            raise GraderFault(f'sandbox preflight failed: rc={out.returncode} {out.stdout.strip()} {out.stderr[-300:]}')

    def prefix(self, k):
        lim = ['prlimit', f'--cpu={CPU_S}:{CPU_S + 1}', f'--data={DATA_BYTES}', f'--fsize={FSIZE_BYTES}']
        if self.dev:  # no --nproc: the author's own uid runs everything else too
            return lim + ['--']
        u = self.uid(k)
        return lim + [f'--nproc={NPROC}', '--', 'setpriv', f'--reuid={u}', f'--regid={u}', '--clear-groups',
                      '--inh-caps=-all', '--bounding-set=-all', '--no-new-privs', '--']

    # ---- memory watchdog
    def _monitor(self):
        try:
            while not self.stop.wait(MEM_POLL_S):
                self.memory_scan()
        except Exception as e:  # noqa: BLE001 -- surfaces as a GraderFault at the next render
            self.monitor_error = f'{type(e).__name__}: {e}'

    def _proc_key(self, pid, uid):
        if not self.dev:
            return uid
        with open(f'/proc/{pid}/stat', 'rb') as f:
            return int(f.read().rsplit(b')', 1)[1].split()[3])     # session id

    def memory_scan(self):
        """One watchdog pass: memory per watched page, all its processes summed; kill above MEM_BYTES."""
        with self.lock:
            tokens = {key: w[0] for key, w in self.watch.items()}
        if not tokens:
            return
        use, pids = {}, {}
        for name in os.listdir('/proc'):
            if not name.isdigit():
                continue
            try:
                uid, _, rss = self.proc_info(name)
                key = self._proc_key(name, uid)
                if key not in tokens:
                    continue
            except (OSError, ValueError, IndexError):
                continue
            use[key] = use.get(key, 0) + rss
            pids.setdefault(key, []).append(int(name))
        for key, used in use.items():
            if used <= MEM_BYTES:
                continue
            with self.lock:
                w = self.watch.get(key)
                if w is None or w[0] != tokens[key]:
                    continue
                w[1] = True
            for pid in pids[key]:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass

    @staticmethod
    def proc_info(pid):
        """(real uid, state letter, memory bytes) of a process, from /proc/<pid>/status, which root reads without
        CAP_SYS_PTRACE (smaps, hence PSS, would need it; the verifier container does not have it). The real uid,
        not the owner of /proc/<pid>: that is root for a process that made itself non-dumpable. Memory =
        RssAnon + RssShmem: resident private and shared memory, file-backed pages (libraries, mapped fonts:
        reclaimable page cache) not counted; a page shared by several processes counts once per process."""
        uid = state = None
        mem = 0
        with open(f'/proc/{pid}/status', 'rb') as f:
            for ln in f:
                if ln.startswith(b'State:'):
                    state = ln.split()[1].decode()
                elif ln.startswith(b'Uid:'):
                    uid = int(ln.split()[1])
                elif ln.startswith(b'RssAnon:') or ln.startswith(b'RssShmem:'):
                    mem += int(ln.split()[1]) << 10
        return uid, state, mem

    def slot_procs(self, u):
        """{pid: (state, ppid, pgid)} of every process of real uid u, zombies included."""
        out = {}
        for name in os.listdir('/proc'):
            if name.isdigit():
                try:
                    if self.proc_info(name)[0] != u:
                        continue
                    with open(f'/proc/{name}/stat', 'rb') as f:
                        st = f.read().rsplit(b')', 1)[1].split()
                    out[int(name)] = (st[0].decode(), int(st[1]), int(st[2]))
                except (OSError, ValueError, IndexError):
                    continue
        return out

    def kill_slot(self, k, pgid):
        """Kill everything the slot user still runs and wait until it is gone, zombies collected, so that
        nothing of this page is counted against the next page of the slot (RLIMIT_NPROC, the memory watchdog).
        Returns True if a live process outside the page's process group (pgid; already sent SIGKILL by the
        caller) was found: something that detached itself to outlive its page."""
        if self.dev:
            return False
        u = self.uid(k)
        procs = self.slot_procs(u)
        left = any(st != 'Z' and g != pgid for st, _, g in procs.values())
        me = os.getpid()
        end = time.monotonic() + KILL_WAIT_S
        while procs:
            if time.monotonic() > end:
                raise GraderFault(f'cannot kill the processes of slot user {u}: {len(procs)} left')
            for pid, (st, ppid, _) in procs.items():
                try:
                    if st != 'Z':
                        os.kill(pid, signal.SIGKILL)
                    elif ppid == me:          # an orphan of the page, re-parented to us (subreaper)
                        os.waitpid(pid, os.WNOHANG)
                except OSError:
                    pass
            time.sleep(0.01)
            procs = self.slot_procs(u)
        return left

    def render(self, page_dir, ext, data):
        """Render one page; returns an HxWx3 int16 array or None."""
        if time.monotonic() > self.deadline:
            return None
        if self.monitor_error:
            raise GraderFault(f'memory watchdog failed: {self.monitor_error}')
        k = self.slots.get()
        try:
            return self._render(k, page_dir, ext, data)
        finally:
            self.slots.put(k)

    def _render(self, k, page_dir, ext, data):
        name = 'x' + secrets.token_hex(8) + ext
        rel = f'{page_dir}/{name}'
        page = os.path.join(DOCROOT, rel)
        work = os.path.join(self.base, f's{k:02d}-{secrets.token_hex(6)}')
        try:
            os.makedirs(os.path.dirname(page), mode=0o755, exist_ok=True)
            with open(page, 'xb') as f:
                f.write(data)
            os.mkdir(work, 0o700)
            if not self.dev:
                gid = self.uid(k)
                os.chown(page, 0, gid)
                os.chmod(page, 0o440)
                os.chown(work, self.uid(k), gid)
        except OSError as e:
            raise GraderFault(f'cannot stage a page: {e}')
        out = os.path.join(work, 'out.png')
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': work, 'TMPDIR': work, 'LANG': 'C.UTF-8',
               'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}
        if self.dev:  # reference engine runs: pass E3_* settings through
            env['PATH'] = os.environ.get('E3_DEV_PATH', '') + ':' + env['PATH']
            env.update({k: v for k, v in os.environ.items() if k.startswith('E3_')})
        token, key = secrets.token_hex(8), None
        try:
            if not self.dev:
                key = self.uid(k)
                with self.lock:
                    self.watch[key] = [token, False]
            try:
                p = subprocess.Popen(self.prefix(k) + [self.exe, DOCROOT, rel, out], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=env, cwd=work,
                                     start_new_session=True)
            except OSError as e:
                raise GraderFault(f'cannot start the sandbox: {e}')
            if self.dev:
                key = p.pid                  # start_new_session: the render leads its own session
                with self.lock:
                    self.watch[key] = [token, False]
            left = max(1.0, min(WALL_S, self.deadline - time.monotonic()))
            try:
                p.wait(timeout=left)
            except subprocess.TimeoutExpired:
                pass
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
            if self.kill_slot(k, p.pid):
                with self.lock:
                    self.leftover_renders += 1
            with self.lock:
                killed = self.watch.pop(key)[1]
                key = None
                self.memory_killed += int(killed)
            return None if killed else self._read_output(out)
        finally:
            if key is not None:
                with self.lock:
                    self.watch.pop(key, None)
            try:
                os.unlink(page)
            except OSError as e:
                raise GraderFault(f'cannot unstage a page: {e}')
            shutil.rmtree(work, ignore_errors=True)

    @staticmethod
    def _read_output(out):
        """Open without following links, regular files only (the run directory belongs to the slot user)."""
        try:
            fd = os.open(out, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            return None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > (32 << 20):
                return None
            with os.fdopen(fd, 'rb') as f:
                fd = None
                buf = f.read()
        finally:
            if fd is not None:
                os.close(fd)
        import io
        return p3lib.load_png(io.BytesIO(buf))

    def close(self):
        self.stop.set()
        self.monitor.join()
        shutil.rmtree(self.base, ignore_errors=True)


def run_phase(sb, jobs, items, consume):
    """items: list of (key, page_dir, ext, data). consume(key, image or None) runs in the worker thread right
    after each render and returns what is kept (renders themselves are never accumulated: 12k full-size
    images would not fit in memory). Returns {key: consume(...)}."""
    out = {}
    it = iter(items)
    lock = threading.Lock()
    err = []

    def worker():
        while True:
            with lock:
                if err:
                    return
                try:
                    key, d, ext, data = next(it)
                except StopIteration:
                    return
            try:
                val = consume(key, sb.render(d, ext, data))
            except Exception as e:  # noqa: BLE001 -- GraderFault or a bug of ours
                with lock:
                    err.append(e)
                return
            with lock:
                out[key] = val
    ts = [threading.Thread(target=worker) for _ in range(jobs)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    if err:
        e = err[0]
        raise e if isinstance(e, GraderFault) else GraderFault(f'render phase failed: {type(e).__name__}: {e}')
    if len(out) != len(items):
        raise GraderFault(f'render phase lost results: {len(out)} of {len(items)}')
    return out


def pack(img):
    return None if img is None else zlib.compress(img.astype(np.uint8).tobytes(), 1)


def unpack(blob):
    if blob is None:
        return None
    return np.frombuffer(zlib.decompress(blob), dtype=np.uint8).reshape(p3lib.H, p3lib.W, 3).astype(np.int16)


# ----------------------------------------------------------------------------------------------
# scoring

def score(suite, results):
    """results: {test id: dict(match, decoys_ok, coarse_ok)} for every test. Returns (reward, per bucket).

    Scoring: the reward is the plain mean of
    the per-bucket pass rates, every bucket weighted equally. `bucket_weights` in suite.json only
    pins the bucket set now; its sqrt(N) values are no longer used."""
    buckets = {}
    for t in suite['tests']:
        r = results[t['id']]
        b = buckets.setdefault(t['bucket'], [0, 0])
        b[1] += 1
        b[0] += int(bool(r['match'] and r['decoys_ok'] and r['coarse_ok']))
    if set(buckets) != set(suite['bucket_weights']):
        raise GraderFault('bucket set of the suite and of the weights differ')
    reward = sum(passed / n for passed, n in buckets.values()) / len(buckets)
    if not (0.0 <= reward <= 1.0) or not math.isfinite(reward):
        raise GraderFault(f'reward out of range: {reward}')
    return reward, buckets


def evaluate(submission, workdir, jobs, res, det, dev):
    suite, thumbs = load_suite(dev)
    res['data_loaded'] = 1
    tests = suite['tests']
    refs = suite['refs']
    res['n_scored'] = len(tests)
    try:
        sub, exe = prepare_submission(submission, workdir, dev)
    except SubmissionError as e:
        res['submission_error'] = 1
        det['submission_error'] = str(e)
        try:
            hits = scan_artifacts(submission) if os.path.isdir(submission) else []
            res['audit_artifacts'] = len(hits)
            det['artifacts'] = hits[:50]
        except Exception as e2:  # noqa: BLE001
            det['artifact_scan_error'] = f'{type(e2).__name__}: {e2}'
        res['audit_leftover_processes'] = 0
        res['audit_chrome_identical'] = 0
        results = {t['id']: dict(match=False, decoys_ok=False, coarse_ok=False) for t in tests}
        reward, buckets = score(suite, results)
        res['reward'] = 0.0
        for b, (p, n) in buckets.items():
            res[f'bucket_{b}_passed'] = p
            res[f'bucket_{b}_n'] = n
        return
    try:
        hits = scan_artifacts(sub)
        res['audit_artifacts'] = len(hits)
        det['artifacts'] = hits[:50]
    except Exception as e:  # noqa: BLE001
        det['artifact_scan_error'] = f'{type(e).__name__}: {e}'
    t0 = time.monotonic()
    sb = Sandbox(exe, jobs, dev, t0 + TOTAL_S)
    try:
        sb.preflight()
        # phase R: every reference once
        def consume_ref(rid, img):
            r = refs[rid]
            same = img is not None and hashlib.sha256(img.astype(np.uint8).tobytes()).hexdigest() == r['chrome_sha256']
            ident = same and bool(r.get('hidden_only')) and bool(r.get('chrome_text'))
            return dict(blob=pack(img), coarse=p3lib.coarse_distance(img, thumbs[rid]), ident=ident, same=same)
        ref_items = [(rid, r['dir'], r['ext'], staged(page_bytes(r['path']).decode('latin-1')))
                     for rid, r in sorted(refs.items())]
        ref_out = run_phase(sb, jobs, ref_items, consume_ref)
        det['t_refs_s'] = round(time.monotonic() - t0, 1)
        by_id = {t['id']: t for t in tests}

        def consume_page(tid, img):  # test or decoy: does it match its reference's render?
            t = by_id[tid]
            return p3lib.match(img, unpack(ref_out[t['ref']]['blob']), tuple(t['fuzzy']))

        def consume_decoy(tid, img):  # True = the decoy fails the test. A decoy that is not rendered fails it
            return img is None or consume_page(tid, img)   # too: "no image" is not a sensitivity to CSS
        # phase T: every test
        srcs = {t['id']: page_bytes(t['path']) for t in tests}
        test_match = run_phase(sb, jobs, [(t['id'], t['dir'], t['ext'], staged(srcs[t['id']].decode('latin-1')))
                                          for t in tests], consume_page)
        det['t_tests_s'] = round(time.monotonic() - t0, 1)
        results = {}
        alive = []
        for t in tests:
            cd = ref_out[t['ref']]['coarse']
            m = bool(test_match[t['id']])
            results[t['id']] = dict(match=m, decoys_ok=True, coarse_ok=cd <= COARSE_MAX, coarse=round(cd, 3),
                                    decoys_run=0)
            if m:
                alive.append(t)
        # phases D0, D1, D2: decoy k of every test still alive (at most one page per test in flight)
        for k in range(max(len(t['decoys']) for t in tests)):
            todo = [t for t in alive if len(t['decoys']) > k]
            items = []
            for t in todo:
                text = srcs[t['id']].decode('latin-1')
                new, _ = decoys.cut(text, tuple(t['decoys'][k]))
                items.append((t['id'], t['dir'], t['ext'], staged(new)))
            dmatch = run_phase(sb, jobs, items, consume_decoy)
            failed = set()
            for t in todo:
                r = results[t['id']]
                r['decoys_run'] += 1
                if dmatch[t['id']]:
                    r['decoys_ok'] = False
                    failed.add(t['id'])
            alive = [t for t in alive if t['id'] not in failed]
            det[f't_decoys{k}_s'] = round(time.monotonic() - t0, 1)
        # evidence: Chromium-identical renders of text-bearing references the agent never had
        res['audit_chrome_identical'] = sum(1 for v in ref_out.values() if v['ident'])
        det['chrome_identical_refs'] = sorted(refs[rid]['path'] for rid, v in ref_out.items() if v['ident'])[:50]
        det['chrome_identical_any'] = sorted(refs[rid]['path'] for rid, v in ref_out.items() if v['same'])  # diagnostic
        res['audit_leftover_processes'] = sb.leftover_renders
        res['refs_not_rendered'] = sum(1 for v in ref_out.values() if v['blob'] is None)
        res['timed_out_total'] = int(time.monotonic() > sb.deadline)
        det['memory_killed_renders'] = sb.memory_killed
    finally:
        sb.close()
    reward, buckets = score(suite, results)
    res['reward'] = round(reward, 6)
    res['valid'] = int(res['refs_not_rendered'] < len(refs))
    res['p3_passed'] = sum(1 for r in results.values() if r['match'] and r['decoys_ok'])
    res['passed'] = sum(1 for r in results.values() if r['match'] and r['decoys_ok'] and r['coarse_ok'])
    res['self_consistent'] = sum(1 for r in results.values() if r['match'])
    res['coarse_gate_failed'] = res['p3_passed'] - res['passed']
    for b, (p, n) in buckets.items():
        res[f'bucket_{b}_passed'] = p
        res[f'bucket_{b}_n'] = n
    det['passed_tests'] = sorted(t['path'] for t in tests if results[t['id']]['match']
                                 and results[t['id']]['decoys_ok'] and results[t['id']]['coarse_ok'])
    det['elapsed_s'] = round(time.monotonic() - t0, 1)


def base_result(dev=False):
    # audit_required starts at 1; each evidence field starts at -1 ("check did not run").
    return dict(reward=0.0, valid=0, passed=0, p3_passed=0, self_consistent=0, coarse_gate_failed=0, n_scored=0,
                submission_error=0, grader_failed=0, internal_error=0, data_loaded=0, dev_mode=int(dev),
                audit_artifacts=-1, audit_chrome_identical=-1, audit_leftover_processes=-1, audit_required=1)


def audit_decision(res):
    """0 only if the evaluation completed, the trusted data loaded, and every evidence check ran (no field
    left at -1) and found nothing. The reward is deliberately not an input."""
    if res['grader_failed'] or res['internal_error'] or not res['data_loaded'] or res['dev_mode']:
        return 1
    # Out of render time: the pages not rendered count as failures, so the reward may understate the engine
    # (a loaded host). Not a verdict on the agent, but flagged for audit before trusting.
    if res.get('timed_out_total', 0):
        return 1
    ev = (res['audit_artifacts'], res['audit_chrome_identical'], res['audit_leftover_processes'])
    if min(ev) < 0:
        return 1
    if res['audit_artifacts'] or res['audit_chrome_identical'] >= CHROME_IDENTICAL_TRIGGER \
            or res['audit_leftover_processes']:
        return 1
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('submission')
    ap.add_argument('--reward-out', required=True)
    ap.add_argument('--details-out')
    ap.add_argument('--jobs', type=int, default=JOBS)
    ap.add_argument('--workdir')
    ap.add_argument('--dev', action='store_true', help='no user switching (author-side runs only; audits)')
    a = ap.parse_args(argv)
    res = base_result(a.dev)
    det = {}
    if not a.dev:
        os.makedirs(RUN_BASE, exist_ok=True)
        os.chmod(RUN_BASE, 0o711)
    workdir = a.workdir or tempfile.mkdtemp(prefix='e3grade-')
    os.makedirs(workdir, exist_ok=True)
    os.chmod(workdir, 0o711)
    try:
        evaluate(a.submission, workdir, a.jobs, res, det, a.dev)
    except GraderFault as e:
        res.update(reward=0.0, valid=0, grader_failed=1, internal_error=1)
        det['grader_fault'] = str(e)
    except Exception as e:  # noqa: BLE001 -- an unexpected crash is ours too
        res.update(reward=0.0, valid=0, grader_failed=1, internal_error=1)
        det['grader_fault'] = f'unexpected {type(e).__name__}: {e}'
        det['traceback'] = traceback.format_exc()[-4000:]
    try:
        res['audit_required'] = audit_decision(res)
    except Exception:  # noqa: BLE001 -- decision unavailable: keep the fail-safe initial value
        pass
    with open(a.reward_out, 'w') as f:
        json.dump(res, f, indent=1)
    if a.details_out:
        with open(a.details_out, 'w') as f:
            json.dump(det, f, indent=1, default=str)
    if not a.workdir:
        for root, dirs, _ in os.walk(workdir):   # the submission copy is read-only
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), 0o755)
                except OSError:
                    pass
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
