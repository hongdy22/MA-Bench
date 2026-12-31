"""Trusted offline supervisor. Original truth is root-only, candidate runs unprivileged."""
import collections,gzip,hashlib,json,os,pwd,signal,subprocess,sys,tempfile,time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# supervise writes audit_required=1 until trusted completion.
from audit import CandidateFailure, check_boundary, check_submission_material, supervise
sys.path.insert(0,str(Path(__file__).parent))
from archive import unpack
from compare import equal
HERE=Path(__file__).parent
OUT=Path('/logs/verifier')
ROOT=Path('/app/candidate')
# test.sh kills verify.py after 86320 s; stop starting scenes 15 min before that so the run still
# ends in a score (unrun cases fail, denominator unchanged) instead of the grader_failed default.
BUDGET_SECONDS=86320-900
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def admission():
 policy=json.loads((HERE/'policy.json').read_text());p=HERE/'corpus/accepted.json.gz';m=json.loads((HERE/'corpus/manifest.json').read_text())
 data=gzip.decompress(p.read_bytes())
 if hashlib.sha256(data).hexdigest()!=m['sha256']:raise ValueError('Corpus digest mismatch')
 rows=json.loads(data)
 if len(rows)<policy['minimum_cases']:raise ValueError('At least 3000 accepted hidden cases required for root task')
 if len({r['scene']['id'] for r in rows})!=len(rows):raise ValueError('Duplicate case IDs')
 if m.get('original_repetitions',0)<3 or not m.get('semantic_mutants_rejected'):raise ValueError('Missing original/mutation evidence')
 if any(r.get('accepted') is not True for r in rows):raise ValueError('Unaccepted cases')
 return rows
ENV={'PATH':'/usr/local/bin:/usr/bin:/bin','HOME':'/home/candidate','TMPDIR':'/home/candidate/tmp','LANG':'C.UTF-8','TZ':'UTC'}
def run(script,data,timeout):
 prefix=['setpriv','--reuid=candidate','--regid=candidate','--clear-groups','--no-new-privs','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','prlimit','--nofile=128:128','--fsize=4194304:4194304','--core=0:0','--']
 with tempfile.TemporaryFile() as out,tempfile.TemporaryFile() as err:
  p=subprocess.Popen(prefix+['bash',script],cwd=ROOT,env=ENV,stdin=subprocess.PIPE,stdout=out,stderr=err,start_new_session=True)
  try:
   p.communicate(data,timeout=timeout)
   if p.returncode:raise CandidateFailure('Candidate exited unsuccessfully')
   out.seek(0);payload=out.read(4194305)
   if len(payload)>4194304:raise CandidateFailure('Output too large')
   return payload
  except subprocess.TimeoutExpired as exc:
   raise CandidateFailure('Candidate timeout') from exc
  finally:
   subprocess.run(['pkill','-KILL','-u','candidate'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   try:os.killpg(p.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   p.wait()
def main():
 deadline=time.time()+BUDGET_SECONDS
 os.umask(0o077)
 for p,mode in [(Path('/logs'),0o755),(OUT,0o700),(Path('/app'),0o755)]:
  p.mkdir(parents=True,exist_ok=True)
  if p.is_symlink():raise RuntimeError('Untrusted output directory')
  os.chown(p,0,0);p.chmod(mode)
 for p in OUT.iterdir():
  if p.name in ('reward.txt','results.json'):p.unlink()
 check_boundary(HERE,OUT)
 try:rows=admission()
 except Exception as e:
  (OUT/'infrastructure-error.txt').write_text(str(e));raise
 ROOT.mkdir(mode=0o755);error=None
 try:
  try:unpack(Path('/app/submission.tar.gz'),ROOT)
  except (FileNotFoundError,ValueError,EOFError,__import__('tarfile').TarError) as exc:raise CandidateFailure(str(exc)) from exc
  check_submission_material(ROOT,HERE)
  u=pwd.getpwnam('candidate')
  for p in [ROOT,*ROOT.rglob('*')]:os.chown(p,u.pw_uid,u.pw_gid)
  run('build.sh',b'',600)
 except CandidateFailure as e:error=type(e).__name__
 groups=collections.defaultdict(list);results=[];not_run=0
 for r in rows:
  passed=False;reason=error
  if not error and time.time()+30>deadline:reason='NotRun';not_run+=1
  elif not error:
   try:
    payload=run('start.sh',(canonical(r['scene'])+'\n').encode(),20)
    actual=json.loads(payload)
    passed=equal(actual,r['expected']);reason=None if passed else 'state_mismatch'
   except (CandidateFailure,ValueError,UnicodeError,RecursionError) as e:reason=type(e).__name__
  groups[r['family']].append(passed);results.append({'id':r['scene']['id'],'passed':passed,'reason':reason})
 rate={k:sum(v)/len(v) for k,v in groups.items()};reward=sum(rate.values())/len(rate)
 (OUT/'results.json').write_text(json.dumps({'cases':results,'families':rate,'not_run':not_run},indent=2))
 (OUT/'reward.json').write_text(json.dumps({'reward':reward,'passed':sum(r['passed'] for r in results),'total':len(results),'not_run':not_run}))
if __name__=='__main__':
 try:supervise(main,OUT)
 finally:
  # Harbor reads host bind-mounted scores before cleanup/chown.
  # Release read access only after all candidate descendants are dead.
  subprocess.run(['pkill','-KILL','-u','candidate'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  if OUT.is_dir() and not OUT.is_symlink():
   for path in OUT.iterdir():
    if path.is_file() and not path.is_symlink():path.chmod(0o644)
   OUT.chmod(0o755)

