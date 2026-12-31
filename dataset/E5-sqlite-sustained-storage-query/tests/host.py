"""Isolated application clients. Root never loads submitted executable code."""
import gzip,hashlib,json,os,pathlib,selectors,signal,stat,subprocess,time
from security import offline
ENV={'PATH':'/usr/local/cargo/bin:/usr/bin:/bin','LC_ALL':'C','TZ':'UTC','PYTHONDONTWRITEBYTECODE':'1','CARGO_NET_OFFLINE':'true'}
class Failure(Exception):pass
class Infrastructure(Exception):pass
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def prefix(arch):return [] if arch=='x86_64' else ['/usr/bin/qemu-aarch64-static','-R','2147483648','-L','/usr/aarch64-linux-gnu']
def launch(argv,uid):return ['/usr/bin/python3','-I','/opt/launch.py',str(uid),*map(str,argv)]
def kill(p):
 try:os.killpg(p.pid,signal.SIGKILL)
 except ProcessLookupError:pass
 p.wait()
def write(p,obj):
 p=pathlib.Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n')
def owned(p,uid):
 p=pathlib.Path(p);p.mkdir(parents=True,exist_ok=True);os.chown(p,uid,uid);p.chmod(0o700);return p
def execute(argv,cwd,uid,logs,timeout=180,input=b''):
 logs=pathlib.Path(logs);logs.mkdir(parents=True,exist_ok=True);start=time.monotonic()
 with (logs/'stdin').open('wb') as f:f.write(input)
 with (logs/'stdout').open('wb') as out,(logs/'stderr').open('wb') as err:
  p=subprocess.Popen(launch(argv,uid),cwd=cwd,env={**ENV,'HOME':str(cwd),'TMPDIR':str(cwd)},stdin=subprocess.PIPE,stdout=out,stderr=err,start_new_session=True)
  timed=False
  try:p.communicate(input,timeout=timeout)
  except subprocess.TimeoutExpired:timed=True;kill(p)
  finally:
   if p.poll() is None:kill(p)
 r={'argv':list(map(str,argv)),'uid':uid,'exit':p.returncode,'timeout':timed,'seconds':time.monotonic()-start,'stdout_sha256':sha(logs/'stdout'),'stderr_sha256':sha(logs/'stderr')};write(logs/'process.json',r);return r

class Connection:
 def __init__(self,lib,arch,cwd,uid,logs,file='main.db',flags=6):
  self.logs=pathlib.Path(logs);self.logs.mkdir(parents=True,exist_ok=True);self.uid=uid;self.pending=False;self.stopped=False;self.sequence=0
  self.argv=prefix(arch)+['/opt/service-rpc-'+arch,str(lib)];self.trace=[]
  self.err=(self.logs/'stderr').open('wb');self.out=gzip.open(self.logs/'stdout.gz','wb');self.inp=gzip.open(self.logs/'stdin.gz','wb')
  self.start=time.monotonic();self.p=subprocess.Popen(launch(self.argv,uid),cwd=cwd,env={**ENV,'HOME':str(cwd),'TMPDIR':str(cwd)},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.err,start_new_session=True)
  try:
   if self.send('O '+str(flags)+' '+file.encode().hex())!={'open':0}:raise Failure('database open failed')
  except BaseException:self.stop();raise
 def begin(self,line):
  if self.pending:raise Infrastructure('concurrent request on a single native client')
  self.pending=True;self.request_start=time.monotonic();b=(line+'\n').encode();self.inp.write(b);self.inp.flush()
  try:self.p.stdin.write(b);self.p.stdin.flush()
  except BrokenPipeError:raise Failure('native client pipe closed')
 def receive(self,timeout=180):
  sel=selectors.DefaultSelector();sel.register(self.p.stdout,selectors.EVENT_READ);buf=bytearray();deadline=self.request_start+timeout
  try:
   while time.monotonic()<deadline:
    if not sel.select(max(0,deadline-time.monotonic())):break
    b=os.read(self.p.stdout.fileno(),65536)
    if not b:raise Failure('native client exited: '+str(self.p.poll()))
    self.out.write(b);buf.extend(b)
    if len(buf)>64*1024**2:raise Failure('64 MiB observation limit exceeded')
    if buf.endswith(b'\n'):
     try:r=json.loads(buf)
     except ValueError:raise Failure('invalid native observation')
     self.sequence+=1;self.trace.append({'sequence':self.sequence,'seconds':time.monotonic()-self.request_start,'bytes':len(buf),'sha256':hashlib.sha256(buf).hexdigest()});self.pending=False;self.out.flush();return r
   raise Failure('180-second operation wall limit')
  finally:sel.close()
 def send(self,line):self.begin(line);return self.receive()
 def sql(self,sql):
  r=self.send('S '+sql.encode().hex())
  if r.get('code')!=0:raise Failure('SQL status '+str(r.get('code'))+' '+sql[:160])
  return r
 def batch(self,sql,n,seed,span,chunk=0,begin=False):
  line=f'B {sql.encode().hex()} {n} {seed} {span} {chunk}'
  if begin:self.begin(line);return None
  r=self.send(line);self.check_batch(r,n);return r
 def check_batch(self,r,n):
  if r.get('batch_code')!=0 or r.get('done')!=n:raise Failure('batch operation failed '+str(r)[:200])
 def cmd(self,line,key=None,code=0):
  r=self.send(line)
  if key is not None and r.get(key)!=code:raise Failure('API operation '+line[:60]+' '+str(r))
  return r
 def stop(self,crash=False):
  if self.stopped:return
  self.stopped=True
  kill(self.p)
  self.out.close();self.inp.close();self.err.close()
  write(self.logs/'process.json',{'argv':self.argv,'uid':self.uid,'pid':self.p.pid,'exit':self.p.returncode,'abrupt':crash,'wall_seconds':time.monotonic()-self.start,'requests':self.trace,'stdout_gzip_sha256':sha(self.logs/'stdout.gz'),'stderr_sha256':sha(self.logs/'stderr')})
 def close(self):
  try:
   r=self.send('X')
   if r!={'close':0}:raise Failure('close failed')
   self.p.stdin.close()
   try:self.p.wait(timeout=5)
   except subprocess.TimeoutExpired:raise Failure('native process failed to exit after close')
   if self.p.returncode:raise Failure('native process exit after close')
  finally:self.stop()
