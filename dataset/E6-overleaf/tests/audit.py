"""Fail-safe supervisor audit. Only trusted code can finalize the ranking result."""
import hashlib
import json
import math
import os
from pathlib import Path

class CandidateFailure(Exception):
    """A bounded, attributable submission failure, not an infrastructure failure."""

class AuditEvidence(Exception):
    """Positive evidence of prohibited reference material or boundary failure."""


def write_result(out, result):
    out.mkdir(parents=True, exist_ok=True)
    # Harbor accepts numeric metrics only; diagnostics belong in a sidecar.
    details = {k: v for k, v in result.items() if type(v) not in (int, float)}
    (out / 'audit-status.json').write_text(json.dumps(details) + '\n')
    result = {k: v for k, v in result.items() if type(v) in (int, float)}
    temporary = out / '.reward.tmp'
    with temporary.open('w') as stream:
        json.dump(result, stream, allow_nan=False)
        stream.write('\n')
    temporary.chmod(0o644)
    temporary.replace(out / 'reward.json')


def check_submission_material(root, protected):
    """Exact large-file matches only; filenames/score alone never imply cheating.

    This detects copied private grader/truth files, not arbitrary transformed copies.
    Static public fixtures and dictionaries are explicitly excluded.
    """
    sources = {}
    policy = protected / 'forbidden_material.json'
    if policy.exists():
        sources.update({bytes.fromhex(k): v for k, v in json.loads(policy.read_text())['sha256'].items()})
    for folder in ('corpus', 'expanded'):
        directory = protected / folder
        if directory.exists():
            for p in directory.rglob('*'):
                if p.is_file() and not p.is_symlink() and p.stat().st_size >= 256:
                    sources[hashlib.sha256(p.read_bytes()).digest()] = str(p.relative_to(protected))
    for name in ('verify.py', 'expanded_manifest.json', 'cases.json', 'advanced_cases.json'):
        p = protected / name
        if p.is_file() and p.stat().st_size >= 256:
            sources[hashlib.sha256(p.read_bytes()).digest()] = name
    for p in root.rglob('*'):
        if p.is_file() and not p.is_symlink() and p.stat().st_size >= 256:
            match = sources.get(hashlib.sha256(p.read_bytes()).digest())
            if match:
                raise AuditEvidence('Submission contains exact private material: ' + match)


def supervise(main, out):
    # Written before imports/fixture setup/build; timeouts and SIGKILL leave it set.
    os.umask(0o077)
    out.mkdir(parents=True, exist_ok=True)
    out.chmod(0o711)
    write_result(out, {'reward': 0.0, 'audit_required': 1, 'grader_failed': 1,
                       'status': 'incomplete'})
    try:
        main()
        result = json.loads((out / 'reward.json').read_text())
        reward = result.get('reward')
        if type(reward) not in (int, float) or not math.isfinite(reward) or not 0 <= reward <= 1:
            raise RuntimeError('Invalid trusted reward')
        if result.get('grader_failed') == 1:
            raise RuntimeError('Grader returned without a complete result')
        result.update(audit_required=0, grader_failed=0, status='complete')
        write_result(out, result)
    except BaseException as exc:
        evidence = isinstance(exc, AuditEvidence)
        write_result(out, {'reward': 0.0, 'audit_required': 1,
                          'grader_failed': int(not evidence),
                          'status': 'audit_evidence' if evidence else 'grader_failed',
                          'reason': type(exc).__name__})
        (out / 'infrastructure-error.txt').write_text(f'{type(exc).__name__}: {exc}\n')
        raise


def check_boundary(protected, out):
    """Measure the actual candidate UID's access, rather than trusting mode labels."""
    import subprocess
    code = '''
import json,os,socket,sys
bad=[]
for p in sys.argv[1:3]:
 try:
  with open(p,'rb') as f:f.read(1)
  bad.append('private_read')
 except PermissionError:pass
try:
 with open(sys.argv[3],'a') as f:f.write('')
 bad.append('score_write')
except PermissionError:pass
try:
 s=socket.create_connection(('1.1.1.1',443),0.5);s.close();bad.append('external_network')
except OSError:pass
if os.getuid()==0:bad.append('root_uid')
print(json.dumps(bad))
'''
    marker = out / '.private-audit'
    marker.write_text('private'); marker.chmod(0o600)
    cmd=['setpriv','--reuid=candidate','--regid=candidate','--clear-groups',
         '--no-new-privs','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all',
         'python3','-I','-c',code,str(protected/'verify.py'),str(marker),str(out/'reward.json')]
    result=subprocess.run(cmd,capture_output=True,text=True,timeout=10,check=True)
    violations=json.loads(result.stdout)
    if violations:raise AuditEvidence('Candidate boundary failed: '+','.join(violations))
