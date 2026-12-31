import json,os,pathlib,select,subprocess,time,uuid,shutil
import libvirt
from node_common import ROOT,TRANS,CONNS,DAEMONS,CONFIG
from isolation import engine_masks

class Node:
    def __init__(self,name):
        self.name=name;self.root=ROOT/name;self.seq=0
        for x in ['state','control']:(self.root/x).mkdir(parents=True,exist_ok=True)
        if not (self.root/'state/host-uuid').exists():(self.root/'state/host-uuid').write_text(str(uuid.uuid4())+'\n')
        for p in [self.root,*self.root.rglob('*')]:os.chown(p,2200,2200)
        build=pathlib.Path(CONFIG['build'])
        boot=ROOT/'boot-inputs';boot.mkdir(exist_ok=True)
        for filename in ['Image','fw_dynamic.bin','rootfs-apps.cpio','rootfs-scsi.cpio']:
            target=boot/filename
            if not target.exists():shutil.copyfile(pathlib.Path(CONFIG['assets'])/filename,target)
        for d in ['home','run','config','cache','data','tmp']:
            p=self.root/'state'/d;p.mkdir(exist_ok=True);os.chown(p,2200,2200)
        env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/state/home','XDG_RUNTIME_DIR':'/state/run','XDG_CONFIG_HOME':'/state/config','XDG_CACHE_HOME':'/state/cache','XDG_DATA_HOME':'/state/data','TMPDIR':'/state/tmp','LC_ALL':'C'}
        cmd=['bwrap','--unshare-user','--uid','2200','--gid','2200','--unshare-pid','--unshare-ipc','--unshare-uts','--die-with-parent','--cap-drop','ALL','--ro-bind','/usr','/usr','--symlink','usr/bin','/bin','--symlink','usr/sbin','/sbin','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--proc','/proc','--ro-bind','/sys/devices/system/cpu','/sys/devices/system/cpu','--ro-bind','/sys/devices/system/node','/sys/devices/system/node','--dev','/dev','--tmpfs','/tmp','--tmpfs','/var/lock','--tmpfs','/etc','--ro-bind','/etc/passwd','/etc/passwd','--ro-bind','/etc/group','/etc/group','--ro-bind','/etc/alternatives','/etc/alternatives','--bind',str(self.root/'state'),'/state','--bind',str(self.root/'control'),'/control','--ro-bind',str(build),'/build','--ro-bind',str(boot),'/boot','--ro-bind',str(pathlib.Path(__file__).with_name('node_supervisor.py')),'/supervisor.py','--chdir','/state','/usr/bin/python3','/supervisor.py']
        if not CONFIG['trusted']:
            cmd[-2:-2]=engine_masks()
        (self.root/'command.json').write_text(json.dumps(cmd,indent=2)+'\n')
        self.cmd=cmd;self.env=env;self.boot_seq=0;self.uri='qemu+unix:///session?socket='+str(self.root/'control/libvirt-sock');self.launch_namespace();self.start()
    def launch_namespace(self):
        self.boot_seq+=1;log=(self.root/('namespace-'+str(self.boot_seq)+'.log')).open('wb')
        self.supervisor=subprocess.Popen(self.cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,env=self.env,user=2200,group=2200,extra_groups=[])
        DAEMONS.append(self.supervisor)
    def cold_boot(self):
        self.conn.close();self.supervisor.terminate();self.supervisor.wait(timeout=20)
        runtime=self.root/'state/run';shutil.move(str(runtime),str(self.root/('runtime-before-cold-'+str(self.boot_seq))))
        runtime.mkdir();os.chown(runtime,2200,2200)
        self.launch_namespace();self.start()
    def control(self,op):
        self.supervisor.stdin.write((json.dumps({'op':op})+'\n').encode());self.supervisor.stdin.flush()
        ready,_,_=select.select([self.supervisor.stdout],[],[],20)
        if not ready:raise RuntimeError('node supervisor timeout')
        line=self.supervisor.stdout.readline()
        if not line:raise RuntimeError('node namespace closed '+str(self.supervisor.poll()))
        x=json.loads(line);TRANS.append({'node':self.name,'supervisor':op,'response':x})
        if 'error' in x:raise RuntimeError(x['error'])
        return x['return']
    def start(self):
        self.seq+=1;self.pid=self.control('start')['pid'];end=time.monotonic()+60
        while time.monotonic()<end:
            try:self.conn=libvirt.open(self.uri);CONNS.append(self.conn);return
            except libvirt.libvirtError:
                if self.control('status')['exit'] is not None:raise RuntimeError('node service exited before opening its socket')
                time.sleep(.05)
        raise RuntimeError('node service not ready')
    def restart(self):
        self.conn.close();self.control('stop');self.start()
