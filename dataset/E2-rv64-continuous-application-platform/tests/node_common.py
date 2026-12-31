import hashlib
import json
import os
import pathlib
import signal
import subprocess
import threading
import time
import traceback
import uuid
import libvirt

CONFIG=json.loads(pathlib.Path(os.environ['RV_MANAGED_CONFIG']).read_text())
ROOT=pathlib.Path(CONFIG['work'])
TRANS=[]
OBS={}
DAEMONS=[]
CONNS=[]

def record(key,value):
    OBS[key]=value
    tmp=ROOT/'PROGRESS.json.new';tmp.write_text(json.dumps(OBS,indent=2)+'\n');tmp.replace(ROOT/'PROGRESS.json')

def host(args):
    p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    TRANS.append({'host':args,'exit':p.returncode,'stdout':p.stdout.decode(errors='replace'),'stderr':p.stderr.decode(errors='replace')})
    p.check_returncode()
    return p.stdout

libvirt.registerErrorHandler(lambda ctx,e: TRANS.append({'libvirt_error':e}),None)
libvirt.virEventRegisterDefaultImpl()
def events():
    while True:libvirt.virEventRunDefaultImpl()
threading.Thread(target=events,daemon=True).start()

class Console:
    def __init__(self,node,dom,label):
        self.stream=node.conn.newStream(libvirt.VIR_STREAM_NONBLOCK)
        dom.openConsole(None,self.stream,libvirt.VIR_DOMAIN_CONSOLE_FORCE)
        self.buf=b'';self.full=b'';self.label=label
        self.send(b'\n')
        self.until(b'vm# ',300)
    def pump(self):
        x=self.stream.recv(65536)
        if isinstance(x,bytes):
            if not x:raise RuntimeError('console ended')
            self.buf+=x;self.full+=x
            if len(self.full)>16*1024**2:raise RuntimeError('console exceeds 16 MiB')
            (ROOT/(self.label+'.serial')).write_bytes(self.full)
        elif x!=-2:raise RuntimeError('unexpected console result '+repr(x))
    def until(self,needle,timeout=120):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if needle in self.buf:
                at=self.buf.index(needle)+len(needle);data=self.buf[:at];self.buf=self.buf[at:];return data
            self.pump();time.sleep(.01)
        raise RuntimeError('console timeout '+repr(needle))
    def send(self,data):
        while data:
            n=self.stream.send(data)
            if n==-2:time.sleep(.01)
            else:data=data[n:]
    def sh(self,cmd):
        tag=uuid.uuid4().hex[:12];a=('__BEGIN'+tag+'__').encode();b=('__END'+tag+'__').encode()
        self.send(b"printf '\\n"+a+b"\\n'; set -o pipefail; { "+cmd.encode()+b"; }; _rc=$?; printf '\\n"+b+b"%s\\n' \"$_rc\"\n")
        self.until(a+b'\r\n');out=self.until(b)[:-len(b)];rc=self.until(b'\n').strip()
        out=out.replace(b'\r\n',b'\n').strip().decode(errors='replace')
        TRANS.append({'console':self.label,'command':cmd,'exit':rc.decode(),'stdout':out})
        if rc!=b'0':raise RuntimeError('guest command failed '+repr((cmd,rc,out)))
        return out
    def close(self):
        try:self.stream.abort()
        except libvirt.libvirtError:pass

def xml(name,disk):
    return f'''<domain type="qemu"><name>{name}</name><memory unit="MiB">512</memory><vcpu>2</vcpu>
<os><type arch="riscv64" machine="virt">hvm</type><loader type="rom">/opt/vm-assets/fw_dynamic.bin</loader><kernel>/opt/vm-assets/Image</kernel><initrd>/opt/vm-assets/rootfs-apps.cpio</initrd><cmdline>console=ttyS0 rdinit=/init loglevel=3 nokaslr</cmdline></os>
<devices><emulator>/usr/bin/qemu-system-riscv64</emulator><disk type="file" device="disk"><driver name="qemu" type="raw" cache="writeback"/><source file="{disk}"/><target dev="vda" bus="virtio"/></disk><serial type="pty"><target port="0"/></serial><console type="pty"><target type="serial" port="0"/></console></devices></domain>'''

def progress(console,minimum):
    end=time.monotonic()+30
    while time.monotonic()<end:
        n=console.sh('cat /run/w.progress 2>/dev/null || true')
        if n and int(n)>=minimum:return int(n)
        time.sleep(.1)
    raise RuntimeError('writer stalled')

