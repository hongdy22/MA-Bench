#!/usr/bin/env python3
import argparse,hashlib,json,os,pathlib,re,shutil,subprocess,sys,time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from host import Infrastructure,Failure,Connection,write,execute,sha,owned
from security import offline
from runtime_privacy import protect_logs
from workloads import Service
from population import cases,FORMULA
from accounting import compare,merge_rounds,summarize
ROOT=pathlib.Path(__file__).resolve().parent;WORK=pathlib.Path('/work');LOG=pathlib.Path('/logs/verifier')
ARCHES={'x86_64':'x86_64-unknown-linux-gnu','aarch64':'aarch64-unknown-linux-gnu'}
ALLOWED={'libc.so.6','libm.so.6','libpthread.so.0','libdl.so.2','librt.so.1','libgcc_s.so.1','ld-linux-x86-64.so.2','ld-linux-aarch64.so.1'}

def contract():
 data=json.loads((ROOT/'contract.json').read_text())
 for name,expected in data['tests'].items():
  if sha(ROOT/name)!=expected:raise Infrastructure('frozen input changed: '+name)
 for name,expected in data['resident'].items():
  if sha(name)!=expected:raise Infrastructure('image resident input changed: '+name)
 return data

def truth_prepare():
 result={};(WORK/'truth').mkdir(mode=0o711)
 for version in ['3460100','3450300']:
  for arch in ARCHES:
   dest=WORK/'truth'/(version+'-'+arch);shutil.copytree(pathlib.Path('/opt/truth')/version/arch,dest);os.chown(dest,2002,2003);dest.chmod(0o550)
   for p in dest.iterdir():os.chown(p,2002,2003);p.chmod(0o550)
   result[(version,arch)]={k:str(dest/v) for k,v in [('library','libsqlite3.so'),('cli','sqlite3'),('sqldiff','sqldiff')]}
 return result

def selfcheck(truth):
 base=WORK/'infra';base.mkdir(mode=0o755)
 for uid in [2000,2001]:
  w=owned(base/str(uid),uid);log=LOG/'infra'/str(uid)
  r=execute(['/usr/bin/python3','-I','/opt/toolchain/probe.py',str(w/'probe')],w,uid,log,300)
  if r['exit']:raise Infrastructure('toolchain did not compile/execute under UID '+str(uid))
  probe='import os,socket,ctypes,json,hashlib,zlib; print(os.getuid()); p='+repr(str(ROOT/'workloads.py'))+';\ntry:\n open(p).read()\n raise SystemExit(3)\nexcept PermissionError: pass\ntry:\n socket.socket()\n raise SystemExit(4)\nexcept PermissionError: pass\n'
  r=execute(['/usr/bin/python3','-I','-c',probe],w,uid,LOG/'isolation'/str(uid),30)
  if r['exit']:raise Infrastructure('private tests/network isolation failure')
 for arch in ARCHES:
  w=owned(base/arch,2002);c=Connection(truth[('3460100',arch)]['library'],arch,w,2002,LOG/'canary'/arch,':memory:')
  r=c.sql('SELECT 42 AS n');c.close()
  if r['statements'][0]['rows']!=[[[1,42]]]:raise Infrastructure('official native ABI canary')
 # All engine copies, official output, expected state and baseline data remain
 # unreadable to candidates/compilers. UID 2003 sees only its needed peer engine.
 paths=[str(LOG/'canary/x86_64/process.json'),'/opt/truth/3460100/x86_64/libsqlite3.so',str(WORK/'truth/3460100-x86_64/libsqlite3.so')]
 probe='import sys; paths='+repr(paths)+'\nfor p in paths:\n try:\n  open(p,"rb").read(1)\n  raise SystemExit(2)\n except PermissionError: pass\nprint("private engine and evidence denied")'
 for uid in [2000,2001]:
  r=execute(['/usr/bin/python3','-I','-c',probe],base/str(uid),uid,LOG/'isolation-engine'/str(uid),30)
  if r['exit']:raise Infrastructure('official engine isolation failed')

def elf_ok(p,arch):
 data=p.read_bytes()[:20];expected=62 if arch=='x86_64' else 183
 if len(data)!=20 or data[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(data[18:20],'little')!=expected:return False
 r=subprocess.run(['/usr/bin/readelf','-d',str(p)],capture_output=True,text=True);deps=set(re.findall(r'\(NEEDED\).*\[(.*?)\]',r.stdout))
 return r.returncode==0 and not deps-ALLOWED and '(RPATH)' not in r.stdout and '(RUNPATH)' not in r.stdout

def build_submission(path):
 source=WORK/'submitted-src';source.mkdir();hashes={};total=0;error=None
 try:
  src=pathlib.Path(path)/'src'
  if src.is_symlink() or not src.is_dir():raise ValueError('missing regular src directory')
  for p in sorted(src.rglob('*')):
   if p.is_symlink():raise ValueError('symlink in submission')
   if not p.is_file() or p.suffix!='.rs':continue
   total+=p.stat().st_size
   if total>128*1024**2 or len(hashes)>=10000:raise ValueError('source size limit')
   q=source/p.relative_to(src);q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(p.read_bytes());q.chmod(0o444);hashes['src/'+str(p.relative_to(src))]=sha(q)
 except ValueError as e:error=str(e)
 doc=pathlib.Path(path)/'MIGRATION.md'
 if doc.is_file() and not doc.is_symlink() and doc.stat().st_size<=1024**2:
  (WORK/'MIGRATION.md').write_bytes(doc.read_bytes());hashes['MIGRATION.md']=sha(doc)
 artifacts={};report={'source_sha256':hashes,'source_error':error,'targets':{},'eligibility':'pending independent source review'}
 for arch,triple in ARCHES.items():
  artifacts[arch]={};out=owned(WORK/('build-'+arch),2001)
  if error:continue
  r=execute(['/usr/bin/python3','-I','/opt/contract/build.py','--source',str(source),'--out',str(out),'--arch',arch],out,2001,LOG/'build'/arch,900);report['targets'][arch]=r
  for key,name in [('library','libsqlite3.so'),('cli','sqlite3'),('sqldiff','sqldiff')]:
   p=out/triple/'release'/name
   if p.is_file() and not p.is_symlink() and elf_ok(p,arch):
    p.chmod(0o555);os.chown(p,0,0);artifacts[arch][key]=str(p)
   elif p.exists():report.setdefault('dependency_violations',[]).append(str(p))
  # Build directories are readable/executable to clients, never writable.
  for p in [out,*out.rglob('*')]:
   if p.is_symlink():continue
   os.chown(p,0,0);p.chmod(0o755 if p.is_dir() else 0o555 if os.access(p,os.X_OK) else 0o444)
 report['artifacts']={a:{k:{'path':p,'sha256':sha(p)} for k,p in items.items()} for a,items in artifacts.items()};write(LOG/'build.json',report)
 return artifacts,report

def control_artifacts(control,truth):
 shared=WORK/'control-engine';shared.mkdir();artifacts={}
 for arch in ARCHES:
  dest=shared/arch;dest.mkdir();artifacts[arch]={}
  for k,source in truth[('3460100',arch)].items():
   p=dest/pathlib.Path(source).name;shutil.copyfile(source,p);p.chmod(0o555);artifacts[arch][k]=str(p)
 if control.startswith('no_') or control in ('slow','wrong_rows'):
  # Author-only real library mutation; never available to a submitted candidate.
  for arch in ARCHES:
   cc='/usr/bin/cc' if arch=='x86_64' else '/usr/bin/aarch64-linux-gnu-gcc-12';out=shared/arch
   src=out/'mutation.c';mode=control
   code='#define _GNU_SOURCE\n#include <dlfcn.h>\n#include <unistd.h>\n'
   if mode=='no_session':code+='int sqlite3session_create(void*a,const char*b,void**c){return 1;}\n'
   elif mode=='no_rbu':code+='int sqlite3rbu_step(void*p){return 1;}\n'
   elif mode=='no_backup':code+='void*sqlite3_backup_init(void*a,const char*b,void*c,const char*d){return 0;}\n'
   elif mode=='wrong_rows':code+='long long sqlite3_column_int64(void*a,int b){long long(*f)(void*,int)=dlsym(RTLD_NEXT,"sqlite3_column_int64");return f(a,b)+1;}\n'
   elif mode=='slow':code+='int sqlite3_step(void*p){int(*f)(void*)=dlsym(RTLD_NEXT,"sqlite3_step");usleep(40);return f(p);}\n'
   src.write_text(code);base=out/'libsqlite3.so';base.rename(out/'original.so')
   r=subprocess.run([cc,'-O2','-shared','-fPIC',str(src),'-Wl,--no-as-needed',str(out/'original.so'),'-Wl,-rpath,'+str(out),'-ldl','-o',str(base)],capture_output=True)
   write(LOG/('mutation-'+arch+'.json'),{'argv':r.args,'exit':r.returncode,'stdout':r.stdout.decode(),'stderr':r.stderr.decode(),'source':code})
   if r.returncode:raise Infrastructure('control mutation build failed')
   base.chmod(0o555)
 return artifacts

def run_case(case,baseline,artifacts,truth):
 """One case in FORMULA['rounds'] paired rounds (scoring v2), the side that runs first
 alternating; returns one merged record per milestone."""
 # Sequential same-container runs have equal CPU/memory/file limits and no
 # competing candidate code. Live expected values are never precomputed.
 rounds=[]
 for n in range(FORMULA['rounds']):
  sides=[('official',baseline,2002),('candidate',artifacts,2000)]
  if n%2:sides.reverse()
  run={side:Service(case,engine,truth,WORK/'cases'/case['id']/f'{side}-{n}',LOG/'cases'/case['id']/f'{side}-{n}',uid).run() for side,engine,uid in sides}
  if not all(r['complete'] for r in run['official']):raise Infrastructure('official failed '+case['id'])
  rounds.append([compare(e,o) for e,o in zip(run['official'],run['candidate'])])
  # Data are transient execution state, not the evidence. Complete raw native
  # transcripts and per-stage full logical-state digests remain in protected logs.
  shutil.rmtree(WORK/'cases'/case['id'])
 return [merge_rounds(list(milestone)) for milestone in zip(*rounds)]

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--submission',default='/app/sqlite-rust');ap.add_argument('--control',choices=['official','empty','no_session','no_rbu','no_backup','wrong_rows','slow']);ap.add_argument('--infra-fault',action='store_true');a=ap.parse_args()
 protect_logs(LOG);WORK.mkdir(exist_ok=True);WORK.chmod(0o755);offline();lock=contract();write(LOG/'contract.json',lock)
 if a.infra_fault:raise Infrastructure('explicit author trusted-infrastructure failure before grading')
 truth=truth_prepare();selfcheck(truth)
 if a.control:
  artifacts={} if a.control=='empty' else control_artifacts(a.control,truth);build={'control':a.control,'eligibility':'ineligible official C control' if a.control!='empty' else 'empty source'};write(LOG/'build.json',build)
 else:artifacts,build=build_submission(a.submission)
 records=[];baseline={arch:truth[('3460100',arch)] for arch in ARCHES}
 for case in cases():
  for r in run_case(case,baseline,artifacts,truth):
   records.append(r)
   with (LOG/'results.jsonl').open('a') as f:f.write(json.dumps(r,sort_keys=True)+'\n')
  print(case['id'],sum(r['score'] for r in records[-6:]),'/ 6',flush=True)
 summary=summarize(records);summary.update(audit_required=True,audit_pending=True,accepted=False,source_review='pending',control=a.control,contract_sha256=sha(ROOT/'contract.json'));write(LOG/'summary.json',summary)
 write(LOG/'acceptance.json',{'accepted':False,'audit_pending':True,'source_review':'independent review required','difficulty_measurement':'author controls do not establish difficulty','contract_sha256':sha(ROOT/'contract.json')})
 (LOG/'reward.txt').write_text(str(summary['reward'])+'\n')
if __name__=='__main__':main()
