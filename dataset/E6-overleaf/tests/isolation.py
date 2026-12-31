"""Fixed-operation supervisor protocol; no candidate-controlled shell commands.

Root owns final scores. The suite runs as tester; browser runs as browser.
These Unix identities reduce exposure but do not constitute a VM boundary.
"""
import ctypes
import json
import os
import pwd
import re
import resource
import signal
import socket
import subprocess
import traceback
from pathlib import Path

LIMIT = 4 * 1024 * 1024


def send(stream, value):
    data = json.dumps(value).encode() + b'\n'
    if len(data) > LIMIT:
        raise ValueError('Supervisor message too large')
    stream.write(data)
    stream.flush()


def receive(stream):
    data = stream.readline(LIMIT + 1)
    if not data or len(data) > LIMIT or not data.endswith(b'\n'):
        raise RuntimeError('Invalid supervisor message')
    return json.loads(data)


def drop_privileges():
    account = pwd.getpwnam('tester')
    os.setgroups([])
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    if ctypes.CDLL(None, use_errno=True).prctl(38, 1, 0, 0, 0) != 0:
        raise RuntimeError('Cannot enable no_new_privs')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128 * 1024**2, 128 * 1024**2))
    # verify.py's case deadline (a timestamp, not a secret) must survive the environment reset
    deadline = os.environ.get('BENCH_VERIFIER_DEADLINE')
    os.environ.clear()
    os.environ.update(PATH='/usr/local/bin:/usr/bin:/bin', HOME=account.pw_dir,
                      TMPDIR=account.pw_dir + '/tmp', LANG='C.UTF-8', TZ='UTC',
                      PYTHONDONTWRITEBYTECODE='1')
    if deadline:
        os.environ['BENCH_VERIFIER_DEADLINE'] = deadline
    import tempfile
    tempfile.tempdir = os.environ['TMPDIR']
    os.chdir(account.pw_dir)


def browser_probe(kind, params):
    if not isinstance(kind,str) or not re.fullmatch(r'[a-z_]+',kind):
        raise ValueError('Invalid browser case')
    directory = Path('/logs/verifier/browser')
    directory.mkdir(mode=0o700, exist_ok=True)
    account = pwd.getpwnam('browser')
    os.chown(directory,account.pw_uid,account.pw_gid)
    with Path('/logs/verifier/browser.log').open('ab') as log:
        result=subprocess.run(['setpriv','--reuid=browser','--regid=browser','--clear-groups',
          '--no-new-privs','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all',
          # RLIMIT_NPROC counts the host UID across unrelated verifier runs.
          # Docker's per-container pids_limit bounds this browser instead.
          'prlimit','--fsize=67108864:67108864','--core=0:0','--',
          'python3','-I','/opt/browser-private/browser_cases.py'],
          input=json.dumps({'base':'http://127.0.0.1:8080','kind':kind,'params':params,
                            'output':str(directory)}).encode(),stdout=log,stderr=subprocess.STDOUT,
          timeout=150,cwd='/home/browser',env={'PATH':'/usr/local/bin:/usr/bin:/bin',
          'HOME':'/home/browser','TMPDIR':'/home/browser/tmp','PLAYWRIGHT_BROWSERS_PATH':'/opt/browsers'})
    if result.returncode:
        raise AssertionError('Browser probe failed; see browser.log')


def validate_results(results, names):
    if not isinstance(results, list) or len(results) != len(names):
        raise RuntimeError('Incomplete suite results')
    if [r.get('case') for r in results] != list(names):
        raise RuntimeError('Unexpected suite case IDs')
    if any(type(r.get('passed')) is not bool for r in results):
        raise RuntimeError('Invalid suite result type')
    return results


def run_suite(suite, candidate, names):
    parent, child = socket.socketpair()
    parent.settimeout(7100)
    pid = os.fork()
    if pid == 0:
        parent.close()
        # Do not retain root's open candidate log descriptor in the test worker.
        if candidate.log:
            candidate.log.close()
        stream = child.makefile('rwb')
        try:
            drop_privileges()

            def rpc(operation, **args):
                send(stream, {'op': operation, **args})
                response = receive(stream)
                if response != {'ok': True}:
                    raise RuntimeError(response.get('error', 'Supervisor failed'))

            suite.progress = lambda case: rpc('progress', case=case)
            suite.restart = lambda: rpc('restart')
            suite.browser_check = lambda kind, **params: rpc('browser', kind=kind, params=params)
            send(stream, {'op': 'results', 'results': suite.run()})
            os._exit(0)
        except BaseException:
            send(stream, {'op': 'error', 'error': traceback.format_exc()})
            os._exit(1)
    child.close()
    restarts = browsers = 0
    try:
        with parent, parent.makefile('rwb') as stream:
            while True:
                message = receive(stream)
                op = message.get('op')
                if op == 'results':
                    return validate_results(message['results'], names)
                if op == 'error':
                    raise RuntimeError(message['error'])
                try:
                    if op == 'progress' and message.get('case') in names:
                        pass
                    elif op == 'restart' and restarts < len(names):
                        restarts += 1
                        candidate.restart()
                    elif op == 'browser' and browsers < len(names):
                        browsers += 1
                        try:
                            browser_probe(message['kind'], message['params'])
                        finally:
                            subprocess.run(['pkill', '-KILL', '-u', 'browser'], check=False)
                    else:
                        raise RuntimeError('Unexpected supervisor operation')
                    send(stream, {'ok': True})
                except Exception as exc:
                    send(stream, {'error': f'{type(exc).__name__}: {exc}'})
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
        for user in ('tester', 'browser'):
            subprocess.run(['pkill', '-KILL', '-u', user], check=False)
