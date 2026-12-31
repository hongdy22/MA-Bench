from node_common import *
from isolated_node import Node
import concurrent.futures
import re
import uuid
import xml.etree.ElementTree as ET

def note(unit,stage,value):
    OBS.setdefault(unit,{})[stage]=value
    tmp=ROOT/'PROGRESS.json.new';tmp.write_text(json.dumps(OBS,indent=2)+'\n');tmp.replace(ROOT/'PROGRESS.json')
    return value

def attempt(fn):
    try:return {'value':fn()}
    except libvirt.libvirtError as exc:return {'error_code':exc.get_error_code(),'error_domain':exc.get_error_domain()}

def domain_view(text):
    r=ET.fromstring(text)
    # The pinned virScaleInteger accepts case-insensitive byte aliases and
    # k/m/g/t/p/e with binary bare/iB or decimal B suffixes.  formatdomain
    # specifies that memory quantities round up to the nearest KiB.
    def canonical_uuid(value):
        if value is None:return None
        value=value.strip()
        if re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}',value) is None:
            raise ValueError('invalid domain UUID')
        return str(uuid.UUID(value))
    def mem(name):
        p=r.find(name)
        if p is None:return None
        unit=(p.get('unit') or 'KiB').lower()
        if unit in ('b','byte','bytes'):
            scale=1
        elif unit[0] in 'kmgt' and unit[1:] in ('','b','ib'):
            base=1000 if unit[1:]=='b' else 1024
            scale=base**('kmgt'.index(unit[0])+1)
        else:
            raise ValueError('invalid memory unit '+repr(p.get('unit')))
        value=int(p.text)
        if value<0:raise ValueError('negative domain memory')
        return ((value*scale+1023)//1024)*1024
    memory=mem('memory')
    current=mem('currentMemory')
    if r.find('currentMemory') is None:current=memory
    return {'name':r.findtext('name'),'uuid':canonical_uuid(r.findtext('uuid')),'type':r.get('type'),'memory':memory,'currentMemory':current,'vcpu':int(r.find('vcpu').get('current',r.findtext('vcpu'))),'vcpu_max':int(r.findtext('vcpu')),'title':r.findtext('title'),'description':r.findtext('description'),'disks':sorted((x.find('target').get('dev'),x.find('target').get('bus'),x.find('source').get('file'),x.find('driver').get('type')) for x in r.findall('devices/disk'))}

def domxml(name,disk,fmt='raw',memory=512,cpus=2,scsi=False):
    text=xml(name,disk).replace('/opt/vm-assets/','/boot/').replace('type="raw"','type="'+fmt+'"').replace('>512</memory>','>'+str(memory)+'</memory>').replace('<vcpu>2</vcpu>','<vcpu>'+str(cpus)+'</vcpu>')
    if scsi:
        text=text.replace('<devices>','<devices><controller type="scsi" model="virtio-scsi" index="0"/>').replace('dev="vda" bus="virtio"','dev="sda" bus="scsi"').replace('rootfs-apps.cpio','rootfs-scsi.cpio')
    return text

def pool(node,name='volumes'):
    p=node.conn.storagePoolDefineXML('<pool type="dir"><name>'+name+'</name><target><path>/state/'+name+'</path></target></pool>',0)
    p.build(0);p.create(0);return p

def volume(p,name,capacity=128*1024**2,fmt='raw'):
    return p.createXML('<volume><name>'+name+'</name><capacity>'+str(capacity)+'</capacity><target><format type="'+fmt+'"/></target></volume>',0)

def upload(node,vol,data,offset=0):
    st=node.conn.newStream(0);vol.upload(st,offset,len(data),0)
    at=0
    def sender(unused,size,ctx):
        nonlocal at
        b=data[at:at+size];at+=len(b);return b
    st.sendAll(sender,None);st.finish()

def download(node,vol,size,offset=0):
    st=node.conn.newStream(0);vol.download(st,offset,size,0);out=[]
    def receiver(unused,chunk,ctx):
        out.append(chunk)
        if sum(map(len,out))>size:raise RuntimeError('stream exceeds declared range')
    st.recvAll(receiver,None);st.finish();data=b''.join(out)
    if len(data)!=size:raise RuntimeError('short volume stream')
    return data

def seed_volume(node,p,name='data.raw',capacity=128*1024**2,fmt='raw'):
    seed=ROOT/(node.name+'-'+name.replace('/','_')+'.seed');host(['truncate','-s',str(capacity),str(seed)]);host(['mkfs.ext4','-q','-F',str(seed)])
    if fmt=='qcow2':
        converted=seed.with_suffix('.qcow2');host(['qemu-img','convert','-f','raw','-O','qcow2',str(seed),str(converted)]);data=converted.read_bytes()
    else:data=seed.read_bytes()
    vol=volume(p,name,capacity,fmt);upload(node,vol,data);return vol

def start_writer(node,dom,label,db='/mnt/data.db'):
    dom.create();c=Console(node,dom,label);c.sh('mkdir -p /mnt && mount /dev/vda /mnt');c.sh('/apps/ledger-writer '+db+' /run/w > /run/w.log 2>&1 & echo $! > /run/w.pid; echo launched');progress(c,12);return c

def hold(c):
    c.sh('touch /run/w.hold');end=time.monotonic()+30
    while time.monotonic()<end:
        n=c.sh('cat /run/w.held 2>/dev/null || true')
        if n:return int(n)
        time.sleep(.05)
    raise RuntimeError('writer did not acknowledge hold')

def sql_state(c):
    return c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'SELECT count(*),max(n),sum(n),sum(length(v)) FROM journal; PRAGMA integrity_check;' ")

def finish(result):
    for conn in CONNS:
        try:conn.close()
        except BaseException:pass
    for p in DAEMONS:
        if p.poll() is None:
            p.terminate()
            try:p.wait(timeout=20)
            except subprocess.TimeoutExpired:p.kill();p.wait()
    (ROOT/'TRANSCRIPT.json').write_text(json.dumps(TRANS,indent=2)+'\n');(ROOT/'RESULT.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2),flush=True)
