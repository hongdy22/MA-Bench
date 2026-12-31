from pathlib import Path
import json,tempfile,subprocess
from driver import sandbox,ENV
with tempfile.TemporaryDirectory(prefix='rvvm-preflight-',dir='/work') as t:
 p=Path(t);sub=p/'source';b=p/'build';sub.mkdir();b.mkdir()
 (sub/'c.c').write_text('int main(void){return 0;}\n');(sub/'c.cpp').write_text('#include <vector>\n#include <openssl/ssl.h>\n#include <libelf.h>\n#include <libfdt.h>\n#include <zlib.h>\nint main(){std::vector<int>x{0};return !OpenSSL_version(0)||!elf_version(EV_CURRENT)||!zlibVersion()||fdt_check_header("invalid device tree header buffer")==0||x[0];}\n')
 code='''import pathlib,subprocess,json,os
assert not pathlib.Path('/tests').exists()
assert not pathlib.Path('/opt/vm-assets').exists()
assert not pathlib.Path('/work').exists()
assert len(pathlib.Path('/proc/net/route').read_text().splitlines())==1
cap=next(x for x in pathlib.Path('/proc/self/status').read_text().splitlines() if x.startswith('CapEff:'))
assert int(cap.split()[1],16)==0
for p in pathlib.Path('/usr/bin').glob('qemu*'):
 if p.is_file(): assert p.stat().st_size==0
for compiler,source in [('cc','c.c'),('c++','c.cpp')]:
 libs=['-lssl','-lcrypto','-lelf','-lfdt','-lz'] if source.endswith('cpp') else []
 subprocess.run([compiler,'/submission/'+source,'-o','/build/'+compiler.replace('+','p')]+libs,check=True)
 subprocess.run(['/build/'+compiler.replace('+','p')],check=True)
print(json.dumps({'cc':'compile_and_execute','c++':'compile_and_execute','private_files':'hidden','engine_binaries':'hidden','network_routes':0,'capabilities':0,'source_uid':pathlib.Path('/submission/c.c').stat().st_uid}))
'''
 r=subprocess.run(sandbox(sub,b,write_build=True)+['python3','-c',code],capture_output=True,text=True,env=ENV,timeout=60)
 if r.returncode:raise RuntimeError(r.stdout+r.stderr)
 print(r.stdout.strip())

# The long-lived node sandbox has a separate UID and PID/mount namespace.
# Execute a real probe there instead of inferring isolation from launch flags.
import os
from isolation import engine_masks
with tempfile.TemporaryDirectory(prefix='managed-preflight-',dir='/work') as t:
 p=Path(t);p.chmod(0o755);build=p/'build';build.mkdir();work=p/'managed';work.mkdir()
 masks=engine_masks();hidden=[]
 for i,arg in enumerate(masks):
  if arg=='--ro-bind' and masks[i+1]=='/dev/null':hidden.append(masks[i+2])
 code='''#!/usr/bin/python3
import hashlib,json,os,pathlib,subprocess
assert os.geteuid()==2200
for name in ['/tests','/work','/app/submission','/opt/vm-assets']:
 assert not pathlib.Path(name).exists(),name
for name in HIDDEN:
 assert pathlib.Path(name).stat().st_size==0,name
assert len(pathlib.Path('/proc/net/route').read_text().splitlines())==1
cap=next(x for x in pathlib.Path('/proc/self/status').read_text().splitlines() if x.startswith('CapEff:'))
assert int(cap.split()[1],16)==0
assert sorted(x.name for x in pathlib.Path('/boot').iterdir())==['Image','fw_dynamic.bin','rootfs-apps.cpio','rootfs-scsi.cpio']
boot_files=[{'path':str(x),'sha256':hashlib.sha256(x.read_bytes()).hexdigest(),'size':x.stat().st_size,'mode':oct(x.stat().st_mode&0o777)} for x in sorted(pathlib.Path('/boot').iterdir())]
assert not pathlib.Path('/boot/execution').exists() and not pathlib.Path('/boot/bare').exists()
pathlib.Path('/state/probe.c').write_text('int main(void){return 0;}\\n')
subprocess.run(['cc','/state/probe.c','-o','/state/probe'],check=True)
subprocess.run(['/state/probe'],check=True)
pathlib.Path('/control/probe.json').write_text(json.dumps({'node_uid':os.geteuid(),'compiler':'compile-and-execute','reference_engine_files_hidden':len(HIDDEN),'boot_files':boot_files,'private_architecture_inputs_readable':False,'private_files':'hidden','capabilities':0,'network_routes':0}))
'''.replace('HIDDEN',repr(hidden))
 (build/'service').write_text(code);(build/'service').chmod(0o755)
 cfg=p/'config.json';cfg.write_text(json.dumps({'work':str(work),'build':str(build),'assets':'/opt/vm-assets','trusted':False}));os.environ['RV_MANAGED_CONFIG']=str(cfg)
 from isolated_node import Node
 from node_common import DAEMONS
 try:
  try:Node('probe-node')
  except RuntimeError as exc:
   if str(exc)!='node service exited before opening its socket':raise
  result=json.loads((work/'probe-node/control/probe.json').read_text());print(json.dumps(result))
 finally:
  for proc in DAEMONS:
   if proc.poll() is None:proc.terminate();proc.wait(timeout=20)
