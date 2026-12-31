"""Standard QEMU CLI/QMP and serial console client. No emulation lives here."""
import json,os,selectors,socket,subprocess,time,uuid,signal,resource
from pathlib import Path
class Failure(Exception):pass
SCENARIO=None
class Observations(dict):
 def __setitem__(self,key,value):
  super().__setitem__(key,value)
  if SCENARIO is not None:
   p=Path(SCENARIO['progress']);tmp=p.with_suffix('.new');tmp.write_text(json.dumps(self,indent=2)+'\n');tmp.replace(p)
def publish_result(result):
 if SCENARIO is not None:Path(SCENARIO['result']).write_text(json.dumps(result,indent=2)+'\n')

def sandbox(submission,build,io=None,inp=None,oracle=False,write_build=False):
 c=['bwrap','--unshare-user','--uid','0','--gid','0','--unshare-pid','--unshare-net','--unshare-ipc','--unshare-uts','--die-with-parent','--new-session','--cap-drop','ALL','--ro-bind','/usr','/usr','--symlink','usr/bin','/bin','--symlink','usr/sbin','/sbin','--symlink','usr/lib','/lib']
 if Path('/usr/lib64').exists():c+=['--symlink','usr/lib64','/lib64']
 c+=['--tmpfs','/etc','--ro-bind','/etc/alternatives','/etc/alternatives','--tmpfs','/tmp','--proc','/proc','--dev','/dev','--ro-bind',str(submission),'/submission',('--bind' if write_build else '--ro-bind'),str(build),'/build','--chdir','/build']
 if not oracle:
  from isolation import engine_masks
  c+=engine_masks()
 if io:c+=['--bind',str(io),'/io']
 if inp:c+=['--ro-bind',str(inp),'/input']
 return c

def limits():
 os.setsid();resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3));resource.setrlimit(resource.RLIMIT_FSIZE,(4*1024**3,4*1024**3));resource.setrlimit(resource.RLIMIT_NOFILE,(512,512))
ENV={'PATH':'/usr/bin:/bin','HOME':'/tmp','TMPDIR':'/tmp','LC_ALL':'C'}
def shell_request(cmd,start,end):
 # Workflow commands are simple command lists; each operation must succeed.
 chain=cmd
 return "printf '\\n"+start+"\\n'; set -o pipefail; { "+chain+"; }; _rc=$?; printf '\\n"+end+"%s\\n' \"$_rc\"\n"

class VM:
 def __init__(self,exe,prefix,io,args,name='vm',budget=180):
  self.io=io;self.name=name;self.deadline=time.monotonic()+budget;self.buf=b'';self.full=b'';self.qbuf=b'';self.q=None;self.qid=0;self.events=[]
  if SCENARIO is not None:
   exe=SCENARIO['exe'];prefix=sandbox(Path(SCENARIO['source']),Path(SCENARIO['build']),io,Path(SCENARIO['input']),SCENARIO['oracle']);self.deadline=time.monotonic()+1800
  self.cmd=prefix+[exe]+args
  (io/(name+'-command.json')).write_text(json.dumps(self.cmd))
  self.p=subprocess.Popen(self.cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=ENV,preexec_fn=limits)
  os.set_blocking(self.p.stdout.fileno(),False);os.set_blocking(self.p.stderr.fileno(),False)
  self.err=b''
 def pump(self,seconds=.01):
  for f,key in [(self.p.stdout,'out'),(self.p.stderr,'err')]:
   try:d=os.read(f.fileno(),65536)
   except BlockingIOError:d=b''
   if d:
    if key=='out':self.buf+=d;self.full+=d
    else:self.err+=d
  if len(self.full)+len(self.err)>8*1024**2:raise Failure('VM console exceeds 8 MiB')
  if seconds:time.sleep(seconds)
 def until(self,needle,timeout=None):
  end=min(self.deadline,time.monotonic()+(timeout or 180))
  while time.monotonic()<end:
   if needle in self.buf:
    pos=self.buf.index(needle)+len(needle);out=self.buf[:pos];self.buf=self.buf[pos:];return out
   self.pump()
   if self.p.poll() is not None:
    self.pump(0)
    if needle not in self.buf:raise Failure('VM exited before console response: '+str(self.p.returncode))
  raise Failure('VM console timeout')
 def send(self,data):
  try:self.p.stdin.write(data);self.p.stdin.flush()
  except (BrokenPipeError,OSError) as e:raise Failure('closed VM stdin') from e
 def ready(self):self.until(b'LINUX_READY');self.until(b'vm# ')
 def sh(self,cmd,timeout=60):
  token=uuid.uuid4().hex[:12];a=('__B'+token+'__').encode();b=('__E'+token+'__').encode()
  self.send(shell_request(cmd,a.decode(),b.decode()).encode())
  self.until(a+b'\r\n',timeout);data=self.until(b,timeout)[:-len(b)];rc=self.until(b'\n',timeout).strip()
  if rc!=b'0':raise Failure('guest command failed: '+cmd+' => '+rc.decode(errors='replace')+' '+data.decode(errors='replace'))
  return data.replace(b'\r\n',b'\n').strip().decode('utf-8','replace')
 def qconnect(self,timeout=15):
  end=min(self.deadline,time.monotonic()+timeout)
  while time.monotonic()<end:
   try:
    self.q=socket.socket(socket.AF_UNIX);self.q.settimeout(.1);self.q.connect(str(self.io/(self.name+'.qmp')));break
   except OSError:self.pump(.02)
  else:raise Failure('QMP connection timeout')
  greeting=self.qread(end)
  if not isinstance(greeting.get('QMP'),dict):raise Failure('QMP greeting missing')
  self.qmp('qmp_capabilities')
 def qread(self,end):
  while time.monotonic()<end:
   if b'\n' in self.qbuf:
    line,self.qbuf=self.qbuf.split(b'\n',1)
    try:value=json.loads(line)
    except (ValueError,TypeError):raise Failure('invalid QMP JSON')
    if not isinstance(value,dict):raise Failure('QMP message must be an object')
    return value
   try:d=self.q.recv(65536)
   except socket.timeout:self.pump(0);continue
   if not d:raise Failure('QMP closed')
   self.qbuf+=d
   if len(self.qbuf)>1024**2:raise Failure('QMP line bound')
  raise Failure('QMP response timeout')
 def qmp(self,execute,args=None):
  self.qid+=1;req={'execute':execute,'id':self.qid}
  if args is not None:req['arguments']=args
  self.q.sendall(json.dumps(req).encode()+b'\n')
  end=min(self.deadline,time.monotonic()+30)
  while True:
   r=self.qread(end)
   if 'event' in r:self.events.append(r);continue
   if r.get('id')!=self.qid:raise Failure('QMP ID mismatch')
   if 'error' in r:raise Failure('QMP error: '+json.dumps(r['error']))
   if 'return' not in r:raise Failure('QMP return missing')
   value=r['return']
   return value
 def close(self):
  if self.p.poll() is None:
   try:os.killpg(self.p.pid,signal.SIGKILL)
   except ProcessLookupError:pass
  self.p.wait();self.pump(0)
  if self.q:self.q.close()
  (self.io/(self.name+'-serial.log')).write_bytes(self.full);(self.io/(self.name+'-stderr.log')).write_bytes(self.err)
  (self.io/(self.name+'-process.json')).write_text(json.dumps({'exit_code':self.p.returncode,'command':self.cmd}))

def args(name='vm',smp=2,mem=512,extra=None,bare=None):
 a=['-machine','virt','-cpu','rv64,v=true,vlen=128,elen=64','-accel','tcg','-smp',str(smp),'-m',str(mem)+'M','-display','none','-monitor','none','-serial','stdio']
 if bare:a+=['-bios','none','-kernel','/input/'+bare]
 else:a+=['-bios','/input/fw_dynamic.bin','-kernel','/input/Image','-initrd','/input/rootfs.cpio','-append','console=ttyS0 rdinit=/init loglevel=3 nokaslr']
 a+=['-qmp','unix:/io/'+name+'.qmp,server=on,wait=off']
 return a+(extra or [])
