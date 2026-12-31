"""Offline root supervisor; candidate, test clients and browser use separate UIDs."""
import importlib.util
import json
import os
import pwd
import shutil
import signal
import socket
import secrets
import subprocess
import sys
import tarfile
import time
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
# supervise writes audit_required=1 until trusted completion.
from audit import CandidateFailure, check_boundary, check_submission_material, supervise

ROOT = Path('/app/candidate')
DATA = Path('/app/candidate-data')
OUT = Path('/logs/verifier')
# test.sh kills verify.py after 7120 s; stop starting cases 10 min before that so the run still
# ends in a score (unrun cases fail, denominator unchanged) instead of the grader_failed default.
BUDGET_SECONDS = 7120 - 600


def load_suite():
    spec = importlib.util.spec_from_file_location('suite', Path(__file__).with_name('suite.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


from archive import unpack


class Candidate:
    def __init__(self, suite):
        self.suite = suite
        self.proc = None
        self.log = None
        self.env = {'PATH': os.environ['PATH'], 'HOME': '/home/candidate',
                    'PORT': '8080', 'SSH_PORT': '2222', 'DATA_DIR': str(DATA), 'LANG': 'C.UTF-8', 'TZ': 'UTC',
                    'PYTHONDONTWRITEBYTECODE': '1', 'TMPDIR': '/tmp'}

    def spawn(self, script, log):
        return subprocess.Popen(['setpriv', '--reuid=candidate', '--regid=candidate',
                                 '--clear-groups', '--no-new-privs', '--bounding-set=-all',
                                 '--inh-caps=-all', '--ambient-caps=-all',
                                 # Docker's per-verifier pids_limit bounds process count.
                                 # RLIMIT_NPROC is host-UID-wide and collides with other trials.
                                 'prlimit', '--nofile=512:512',
                                 '--fsize=134217728:134217728', '--core=0:0', '--',
                                 'bash', script],
                                cwd=ROOT, env=self.env, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)

    def build(self):
        with (OUT / 'build.log').open('wb') as log:
            p = self.spawn('build.sh', log)
            try:
                if p.wait(timeout=180) != 0:
                    raise CandidateFailure('Candidate build failed; see build.log')
            except subprocess.TimeoutExpired as exc:
                raise CandidateFailure('Candidate build timeout') from exc
            finally:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                subprocess.run(['pkill', '-KILL', '-u', 'candidate'], check=False)

    def start(self):
        self.log = (OUT / 'candidate.log').open('ab')
        self.proc = self.spawn('start.sh', self.log)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise CandidateFailure('Candidate exited before readiness')
            try:
                # Root never parses a response controlled by the candidate.
                with socket.create_connection(('127.0.0.1', 8080), timeout=1):
                    pass
                return
            except Exception:
                time.sleep(0.5)
        raise CandidateFailure('Candidate did not become ready in 90 seconds')

    def stop(self):
        if self.proc:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(timeout=10)
            self.proc = None
        # Kill daemonized descendants too; uid is dedicated to this fresh container.
        subprocess.run(['pkill', '-KILL', '-u', 'candidate'], check=False)
        if self.log:
            self.log.close()
            self.log = None

    def restart(self):
        self.stop()
        self.start()


def main():
    os.environ['BENCH_VERIFIER_DEADLINE'] = str(time.time() + BUDGET_SECONDS)
    OUT.mkdir(parents=True, exist_ok=True)
    OUT.parent.chmod(0o711)
    os.umask(0o077)
    OUT.chmod(0o711)
    sys.path.insert(0, str(Path(__file__).parent))
    check_boundary(Path(__file__).resolve().parent, OUT)
    module = load_suite()
    account = pwd.getpwnam('candidate')
    ROOT.mkdir(); DATA.mkdir()
    fixture = Path('/opt/benchmark/fixture.json')
    fixture.parent.mkdir(parents=True, exist_ok=True); fixture.parent.chmod(0o755)
    fixture.write_text(json.dumps(module.FIXTURE)); fixture.chmod(0o644)
    evidence = OUT / 'evidence'; evidence.mkdir(mode=0o700)
    shutil.chown(evidence, 'tester', 'tester')
    run_id = secrets.token_hex(6)
    (OUT / 'trial.json').write_text(json.dumps({'run_id': run_id}))
    suite = module.Suite('http://127.0.0.1:8080', evidence, run_id)
    candidate = Candidate(suite)
    results = []
    try:
        try:
            unpack(Path('/app/submission.tar.gz'), ROOT)
        except (FileNotFoundError, ValueError, tarfile.TarError, EOFError) as exc:
            raise CandidateFailure(str(exc)) from exc
        check_submission_material(ROOT, Path(__file__).resolve().parent)
        for root in (ROOT, DATA):
            shutil.chown(root, account.pw_uid, account.pw_gid)
            for entry in root.rglob('*'):
                shutil.chown(entry, account.pw_uid, account.pw_gid)
        candidate.build(); candidate.start()
        import isolation
        results = isolation.run_suite(suite, candidate, module.CASE_NAMES)
    except CandidateFailure as exc:
        (OUT / 'submission-error.txt').write_text(f'{type(exc).__name__}: {exc}\n')
    finally:
        candidate.stop()
    by_case = {r['case']: r['passed'] for r in results}
    families = {}
    for case in module.CASES:
        families.setdefault(case['family'], []).append(float(by_case.get(case['id'], False)))
    scores = {k: sum(v)/len(v) for k,v in families.items()}
    reward = sum(scores.values())/len(scores)
    not_run = sum(bool(r.get('not_run')) for r in results)
    (OUT / 'scores.json').write_text(json.dumps({'families':scores,'not_run':not_run,'results':results},indent=2))
    (OUT / 'reward.json').write_text(json.dumps({'reward':reward,'not_run':not_run})+'\n')
    # Candidate and workers are gone; Harbor's host user must read final output.
    (OUT / 'reward.json').chmod(0o644)
    (OUT / 'scores.json').chmod(0o644)
    print(json.dumps({'reward':reward,'passed':sum(by_case.values()),'total':len(module.CASES),'not_run':not_run}))

if __name__ == '__main__':
    supervise(main, OUT)
