"""Fixed responsibility coverage and fresh official results behind process isolation."""
from pathlib import Path
import argparse,collections,concurrent.futures,hashlib,json,os,shutil,signal,subprocess,sys,time,traceback
import execution_compare,managed_compare,score_math
from driver import sandbox,limits,ENV,VM,Failure
class InfrastructureError(Exception):pass
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,value):p.write_text(json.dumps(value,indent=2)+'\n')
def audit(sub):
 evidence=[];total=0
 for p in sorted(sub.rglob('*')):
  if p.is_symlink():evidence.append('source symlink: '+str(p.relative_to(sub)));continue
  if not p.is_file():continue
  total+=p.stat().st_size
  if total>256*1024**2:return evidence+['source exceeds 256 MiB']
  b=p.read_bytes()
  if b.startswith(b'\x7fELF'):evidence.append('prebuilt ELF: '+str(p.relative_to(sub)))
  if any(x in b for x in [b'libvirt_driver_qemu',b'libunicorn',b'RC 0000000000000001']):evidence.append('existing engine or literal terminal-report evidence: '+str(p.relative_to(sub)))
 return evidence
def build(sub,b,log,oracle):
 cmd=sandbox(sub,b,oracle=oracle,write_build=True)+['/bin/bash','/submission/build.sh','/build'];t=time.monotonic()
 with log.open('wb') as f:
  p=subprocess.Popen(cmd,stdout=f,stderr=subprocess.STDOUT,env=ENV,preexec_fn=limits)
  try:rc=p.wait(timeout=900)
  except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait();rc=None
 return {'exit_code':rc,'seconds':time.monotonic()-t,'vm_present':(b/'rvvm').is_file(),'service_present':(b/'service').is_file(),'command':cmd}
def verify_lock(tests,assets):
 lock=json.loads((tests/'runtime-lock.json').read_text())
 for base,key in [(tests,'tests'),(assets,'assets')]:
  for row in lock[key]:
   p=base/row['path']
   if not p.is_file() or p.stat().st_size!=row['size'] or digest(p)!=row['sha256']:raise InfrastructureError('trusted input hash mismatch: '+key+'/'+row['path'])
 for row in lock['engines']:
  if digest(row['path'])!=row['sha256']:raise InfrastructureError('trusted engine hash mismatch')
 return digest(tests/'runtime-lock.json')
def run_execution(items,folder,assets,sub,b,exe,oracle,budget):
 folder.mkdir();deadline=time.monotonic()+budget
 def one(x):
  n=x['name'];d=folder/n;d.mkdir();io=d/'io';io.mkdir();inp=d/'input';inp.mkdir();v=None;row={'name':n,'unit':x['unit'],'template':x['template'],'complete':False};t=time.monotonic()
  if time.monotonic()>=deadline:return dict(row,error='execution allocation exhausted')
  try:
   shutil.copyfile(assets/'execution'/x['path'],inp/'program.elf')
   cmd=['-machine','virt','-cpu','rv64,v=true,vlen=128,elen=64','-accel','tcg','-smp','1','-m','128M','-bios','none','-kernel','/input/program.elf','-display','none','-monitor','none','-serial','stdio']
   v=VM(exe,sandbox(sub,b,io,inp,oracle),io,cmd,budget=min(30,max(.1,deadline-time.monotonic())))
   while v.p.poll() is None and time.monotonic()<v.deadline:v.pump(.01)
   if v.p.poll() is None:raise Failure('execution timeout')
   v.pump(0);row.update(exit_code=v.p.returncode,stdout=v.full.decode('ascii','replace'),complete=v.p.returncode==0)
  except (Failure,OSError,ValueError) as e:row['error']=str(e)
  finally:
   if v:
    try:v.close()
    except (Failure,OSError,ValueError) as exc:
     row['complete']=False;row['cleanup_error']=str(exc)
    row.setdefault('exit_code',v.p.returncode)
    row.setdefault('stdout',v.full.decode('ascii','replace'))
  row['seconds']=time.monotonic()-t;write(d/'result.json',row);return row
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(one,items))
 write(folder/'RESULT.json',rows);return rows
def execution_coverage(items,ref,cand):
 rc={x['name']:x for x in ref};cc={x['name']:x for x in cand};units=collections.defaultdict(lambda:collections.defaultdict(list));checks=[]
 for x in items:
  r=rc[x['name']];c=cc.get(x['name'],{})
  try:passed=execution_compare.agrees(x['kind'],r,c)
  except ValueError as e:raise InfrastructureError('official execution failure: '+x['name']) from e
  units[x['unit']][x['template']].append(int(passed));checks.append({'name':x['name'],'unit':x['unit'],'template':x['template'],'passed':bool(passed),'observed':bool(c),'status':'observed_match' if passed else 'observed_mismatch' if c.get('complete') else 'execution_incomplete' if c else 'dependency_not_reached'})
 return {u:sum(sum(v)/len(v) for v in templates.values())/len(templates) for u,templates in units.items()},checks

def run_managed(case,folder,assets,build_dir,trusted,timeout):
 folder.mkdir();io=folder/'io';io.mkdir();config={'work':str(io),'assets':str(assets),'build':str(build_dir),'trusted':trusted};write(folder/'client-config.json',config)
 cmd=[sys.executable,str(Path(__file__).parent/case['script'])];env=dict(os.environ,RV_MANAGED_CONFIG=str(folder/'client-config.json'),PYTHONDONTWRITEBYTECODE='1');t=time.monotonic()
 with (folder/'client.stdout').open('wb') as out,(folder/'client.stderr').open('wb') as err:
  p=subprocess.Popen(cmd,stdout=out,stderr=err,env=env,start_new_session=True)
  try:rc=p.wait(timeout=timeout)
  except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait();rc=None
 result=json.loads((io/'RESULT.json').read_text()) if (io/'RESULT.json').exists() else {'passed':False,'observations':json.loads((io/'PROGRESS.json').read_text()) if (io/'PROGRESS.json').exists() else {},'error':'workflow client did not complete'}
 result.update(client_exit=rc,seconds=time.monotonic()-t,command=cmd);write(folder/'RESULT.json',result);return result

def main(a):
 tests=Path(__file__).parent.resolve();work=Path(a.work).resolve();sub=Path(a.submission).resolve();assets=Path(a.assets).resolve()
 if work.exists() and any(work.iterdir()):raise RuntimeError('fresh work directory required')
 work.mkdir(parents=True,exist_ok=True)
 try:
  lock=verify_lock(tests,assets);pop=json.loads((tests/'population.json').read_text());assert pop['unit_denominator']==len(set(pop['units']))
  b=work/'build';b.mkdir();rb=work/'reference-build';rb.mkdir();rs=work/'reference-source';rs.mkdir();shutil.copy2(tests/'reference_service.py',rb/'service');(rb/'service').chmod(0o755)
  evidence=audit(sub);br=build(sub,b,work/'build.log',a.trusted_control);vm_built=br['exit_code']==0 and br['vm_present'];service_built=br['exit_code']==0 and br['service_present']
  reference=run_execution(pop['execution'],work/'reference-execution',assets,rs,rb,'/usr/bin/qemu-system-riscv64',True,1800);execution_coverage(pop['execution'],reference,reference)
  candidate=run_execution(pop['execution'],work/'candidate-execution',assets,sub,b,'/build/rvvm',a.trusted_control,pop['execution_candidate_budget_seconds']) if vm_built else []
  families,execution_checks=execution_coverage(pop['execution'],reference,candidate);coverage=managed_compare.architecture_coverage(pop['architecture_classes'],families);rows=[];checks=[];spent=0
  for case in pop['managed']:
   ref=run_managed(case,work/('reference-'+case['id']),assets,rb,True,pop['managed_case_timeout_seconds'])
   try:managed_compare.validate_reference(case,ref)
   except ValueError as exc:raise InfrastructureError('official managed workflow failure: '+case['id']+' '+str(ref.get('error',exc))) from exc
   remaining=pop['managed_case_timeout_seconds']  # Each independent workflow receives its full published window.
   if service_built and remaining>0:
    cand=run_managed(case,work/('candidate-'+case['id']),assets,b,a.trusted_control,min(pop['managed_case_timeout_seconds'],remaining));spent+=cand['seconds']
   else:cand={'passed':False,'observations':{},'error':'service build or allocation unavailable'}
   local=managed_compare.compare(case,ref,cand);checks.extend(local);row={'id':case['id'],'reference':ref,'candidate':cand,'checks':local};rows.append(row);write(work/(case['id']+'-comparison.json'),row);print(json.dumps({'case':case['id'],'checks':local}),flush=True)
  metrics=score_math.aggregate(pop,execution_checks,checks);audit_required=int(bool(evidence) or a.trusted_control)
  report={'state':'measured',**metrics,'audit_required':audit_required,'source_evidence':evidence,'source_qualification':'independent review pending','trusted_behavioral_control':a.trusted_control,'runtime_lock_sha256':lock,'population_sha256':digest(tests/'population.json'),'build':br,'execution_checks':execution_checks,'managed':rows,'candidate_managed_seconds':spent}
  write(work/'report.json',report);write(work/'reward.json',{'reward':metrics['raw_score'],'valid':1,'grader_failed':0,'internal_error':0,'audit_required':audit_required});return 0
 except Exception as e:
  write(work/'infrastructure-error.json',{'state':'infrastructure_error','scored':False,'type':type(e).__name__,'error':str(e),'traceback':traceback.format_exc(),'audit_required':1});write(work/'reward.json',{'valid':0,'grader_failed':1,'internal_error':1,'audit_required':1});print('UNSCORED: '+str(e),file=sys.stderr);return 2

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--work',required=True);p.add_argument('--submission',required=True);p.add_argument('--assets',default='/opt/vm-assets');p.add_argument('--trusted-control',action='store_true');sys.exit(main(p.parse_args()))
