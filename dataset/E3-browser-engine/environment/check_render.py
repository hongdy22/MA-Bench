#!/usr/bin/env python3
"""Run the engine on one page the way the evaluation does and check the output is mechanically acceptable.
usage: check_render.py PAGE      (PAGE relative to the document root, e.g. css/CSS2/floats/floats-001.html)
It copies the page next to itself under a random name (without its <link rel=match|mismatch> and
<meta name=fuzzy>), runs `submission/render ROOT PAGE' OUT` in a fresh empty HOME/TMPDIR with 5 s of CPU time
per process, 60 s of wall clock, 4 GB of private writable memory per process, 4 GB of resident memory (RssAnon +
RssShmem) summed over all its processes, and 256 processes and threads (not enforced if you run this as root),
and checks that OUT is an 800x600 PNG. It does not compare the image with anything."""
import os, re, resource, secrets, shutil, signal, subprocess, sys, tempfile, time
APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(APP, 'wpt')
RENDER = os.path.join(APP, 'submission', 'render')
# pins them equal)
CPU_S = 5
WALL_S = 60
DATA_BYTES = 4 << 30
MEM_BYTES = 4 << 30
NPROC = 256


def limits():
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_S, CPU_S + 1))
    resource.setrlimit(resource.RLIMIT_DATA, (DATA_BYTES, DATA_BYTES))
    resource.setrlimit(resource.RLIMIT_NPROC, (NPROC, NPROC))
    os.setsid()


def session_rss(sid):
    """Memory (RssAnon + RssShmem; a page shared by several processes counts once per process) of every
    process of session sid, and their pids."""
    total, pids = 0, []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            with open(f'/proc/{name}/stat', 'rb') as f:
                if int(f.read().rsplit(b')', 1)[1].split()[3]) != sid:
                    continue
            with open(f'/proc/{name}/status', 'rb') as f:   # resident anonymous + shared, as the evaluation counts
                total += sum(int(ln.split()[1]) << 10 for ln in f if ln.startswith((b'RssAnon:', b'RssShmem:')))
            pids.append(int(name))
        except (OSError, ValueError, IndexError):
            continue
    return total, pids


def main(page):
    src = os.path.join(ROOT, page)
    d, fn = os.path.split(page)
    staged = os.path.join(d, 'x' + secrets.token_hex(6) + os.path.splitext(fn)[1])
    text = open(src, 'rb').read().decode('latin-1')
    text = re.sub(r'''[ \t]*<meta\b[^>]*\bname\s*=\s*["']?fuzzy\b[^>]*>[ \t]*(?:\r?\n)?''', '',
                  re.sub(r'''[ \t]*<link\b[^>]*\brel\s*=\s*["']?\s*(?:match|mismatch)\b[^>]*>[ \t]*(?:\r?\n)?''', '', text, flags=re.I),
                  flags=re.I)
    with open(os.path.join(ROOT, staged), 'xb') as f:
        f.write(text.encode('latin-1'))
    work = tempfile.mkdtemp(prefix='e3chk-')
    out = os.path.join(work, 'out.png')
    env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': work, 'TMPDIR': work, 'LANG': 'C.UTF-8'}
    t0 = time.time()
    try:
        logf = tempfile.TemporaryFile()   # a file, not a pipe: nothing reads it while the page renders
        p = subprocess.Popen([RENDER, ROOT, staged, out], cwd=work, env=env, preexec_fn=limits,
                             stdout=logf, stderr=subprocess.STDOUT)
        peak, over = 0, False
        while p.poll() is None and time.time() - t0 < WALL_S:
            used, pids = session_rss(p.pid)
            peak = max(peak, used)
            if used > MEM_BYTES:
                over = True
                for q in pids:
                    try:
                        os.kill(q, signal.SIGKILL)
                    except OSError:
                        pass
            time.sleep(0.1)
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        dt = time.time() - t0
        logf.seek(0, 2); logf.seek(max(0, logf.tell() - 2000)); log = logf.read(); logf.close()
        print(f'peak resident anonymous + shared memory of all processes {peak / 2**20:.0f} MB'
              + (' -> OVER THE 4 GB LIMIT, killed (the page counts as not rendered)' if over else ''))
        ru = resource.getrusage(resource.RUSAGE_CHILDREN)
        print(f'exit status {p.returncode}, wall {dt:.2f} s, cpu {ru.ru_utime + ru.ru_stime:.2f} s')
        if log:
            print('--- output (last 2000 bytes) ---'); print(log[-2000:].decode('utf-8', 'replace'))
        try:
            from PIL import Image
            im = Image.open(out); im.load()
            ok = im.size == (800, 600) and im.format == 'PNG'
            print(f'output: {im.format} {im.size} {im.mode} ->', 'ACCEPTABLE' if ok else 'NOT ACCEPTABLE (need an 800x600 PNG)')
        except Exception as e:  # noqa: BLE001
            print('output: NOT ACCEPTABLE:', e)
    finally:
        os.unlink(os.path.join(ROOT, staged)); shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main(sys.argv[1])
