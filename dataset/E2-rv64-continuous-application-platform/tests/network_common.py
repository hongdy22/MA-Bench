"""Actual Ethernet relay and Linux guest application observations."""
from product_common import *
import base64,collections,socket,struct,threading

RELAYS=[]
class Link:
    """Unprivileged UDP Ethernet wire, also retaining every raw frame as pcap."""
    def __init__(self,label,port,a,b,subnet):
        self.label=label;self.port=port;self.ends=[a,b];self.authorized={a:0,b:1};self.source_frames=collections.Counter();self.subnet=subnet;self.running=True
        self.lock=threading.Lock();self.frames=[];self.unknown=0;self.dropped=0;self.cut=False
        self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.sock.bind(('127.0.0.1',port));self.sock.settimeout(.1)
        self.file=(ROOT/(label+'.pcap')).open('wb');self.file.write(struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,65535,1));self.file.flush()
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start();RELAYS.append(self)
    def run(self):
        while self.running:
            try:frame,addr=self.sock.recvfrom(65535)
            except socket.timeout:continue
            except OSError:break
            with self.lock:
                if addr[1] not in self.authorized:self.unknown+=1;continue
                side=self.authorized[addr[1]];self.source_frames[addr[1]]+=1;stamp=time.time();sec=int(stamp)
                self.file.write(struct.pack('<IIII',sec,int((stamp-sec)*1e6),len(frame),len(frame))+frame);self.file.flush()
                if sum(len(x[1]) for x in self.frames)+len(frame)>32*1024**2:
                    self.running=False;break
                self.frames.append((side,frame))
                if self.cut:self.dropped+=1;continue
                remote=self.ends[1-side]
            self.sock.sendto(frame,('127.0.0.1',remote))
    def authorize(self,side,port):
        with self.lock:self.authorized[port]=side
        TRANS.append({'wire':self.label,'authorized_migration_endpoint':port,'side':side})
    def move(self,side,port):
        with self.lock:self.authorized[port]=side;self.ends[side]=port
        TRANS.append({'wire':self.label,'new_endpoints':self.ends[:]})
    def mark(self):
        with self.lock:return len(self.frames)
    def observations(self,since=0,require_udp=True):
        with self.lock:frames=list(self.frames[since:]);unknown=self.unknown
        types=collections.Counter();sides=set();bad=0;requests=0;replies=0;tcpbytes=[0,0];udpbytes=[0,0];streams=collections.defaultdict(list)
        for side,frame in frames:
            sides.add(side)
            if len(frame)<14:bad+=1;continue
            eth=struct.unpack('>H',frame[12:14])[0]
            if eth==0x806:types['arp']+=1
            if eth!=0x800:continue
            if len(frame)<34:bad+=1;continue
            ihl=(frame[14]&15)*4;protocol=frame[23]
            src=socket.inet_ntoa(frame[26:30]);dst=socket.inet_ntoa(frame[30:34])
            if not src.startswith(self.subnet+'.') or not dst.startswith(self.subnet+'.'):bad+=1
            if protocol==6 and len(frame)>=14+ihl+20:
                types['tcp']+=1;at=14+ihl;off=(frame[at+12]>>4)*4;data=frame[at+off:];tcpbytes[side]+=len(data)
                ports=struct.unpack('>HH',frame[at:at+4]);seq=struct.unpack('>I',frame[at+4:at+8])[0]
                if data:streams[(src,dst,*ports)].append((seq,data))
            if protocol==17 and len(frame)>=14+ihl+8:types['udp']+=1;udpbytes[side]+=len(frame)-(14+ihl+8)
        for segments in streams.values():
            chunks=[];expected=None
            for seq,data in sorted(segments):
                if expected is None or seq>expected:
                    if chunks:
                        merged=b''.join(chunks);requests+=merged.count(b'NLD1');replies+=merged.count(b'NLR1')
                    chunks=[data];expected=seq+len(data)
                elif seq+len(data)>expected:chunks.append(data[expected-seq:]);expected=seq+len(data)
            merged=b''.join(chunks);requests+=merged.count(b'NLD1');replies+=merged.count(b'NLR1')
        raw={'frame_count' :len(frames),'protocol_counts':dict(types),'tcp_payload_bytes':tcpbytes,'udp_payload_bytes':udpbytes,'unknown_endpoints':unknown,'wrong_subnet_or_short':bad,'requests':requests,'replies':replies,'source_endpoint_frames':dict(self.source_frames)}
        (ROOT/(self.label+'-wire.json')).write_text(json.dumps(raw,indent=2)+'\n')
        result={'both_directions':sides=={0,1},'only_expected_endpoints':unknown==0,'only_expected_subnet':bad==0,'tcp_request_observed':requests>0,'tcp_reply_observed':replies>0,'tcp_payload_both_directions':all(x>0 for x in tcpbytes)}
        if require_udp:result['udp_payload_both_directions']=all(x>0 for x in udpbytes)
        return result
    def close(self):
        self.running=False;self.thread.join(timeout=2);self.sock.close();self.file.close()

def netxml(mac,local,remote,state='up'):
    return f'<interface type="udp"><mac address="{mac}"/><source address="127.0.0.1" port="{remote}"><local address="127.0.0.1" port="{local}"/></source><model type="virtio"/><link state="{state}"/><address type="virtio-mmio"/></interface>'

def network_xml(name,disk,nics,fmt='raw',cpus=2):
    return domxml(name,disk,fmt=fmt,cpus=cpus).replace('</devices>',''.join(netxml(*x) for x in nics)+'</devices>')

def link_state(dom,mac,state):
    root=ET.fromstring(dom.XMLDesc(0));nic=next(x for x in root.findall('devices/interface') if x.find('mac').get('address').lower()==mac.lower())
    link=nic.find('link')
    if link is None:link=ET.SubElement(nic,'link')
    link.set('state',state);dom.updateDeviceFlags(ET.tostring(nic,encoding='unicode'),libvirt.VIR_DOMAIN_AFFECT_LIVE|libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    live=ET.fromstring(dom.XMLDesc(0));config=ET.fromstring(dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
    def linked(r):
        n=next(x for x in r.findall('devices/interface') if x.find('mac').get('address').lower()==mac.lower())
        q=n.find('link');return 'up' if q is None else q.get('state')
    return linked(live)==state and linked(config)==state

def configure(c,addresses):
    c.sh('ip link set lo up')
    for ip,mac in addresses:
        found=c.sh("for f in /sys/class/net/*/address; do if [ \"$(cat \"$f\")\" = \""+mac.lower()+"\" ]; then basename \"$(dirname \"$f\")\"; fi; done")
        if not found or '\n' in found or not all(ch.isalnum() or ch in '_-.' for ch in found):raise RuntimeError('guest NIC MAC discovery failed '+repr(found))
        c.sh(f'ip link set {found} mtu 1500 up; ip addr add {ip}/24 dev {found}')
        got=c.sh(f'cat /sys/class/net/{found}/address; cat /sys/class/net/{found}/mtu')
        if got.lower().splitlines()!=[mac.lower(),'1500']:raise RuntimeError('guest NIC identity mismatch '+got)

def ping_ready(c,ip,timeout=120):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        out=c.sh('ping -c 1 -W 3 '+ip+' || true')
        if '1 packets received' in out:return True
        time.sleep(.1)
    raise RuntimeError('guest ping did not become reachable '+ip)

def app_state(c,name='server'):
    return json.loads(c.sh('cat /run/'+name+'.json'))

def wait_state(c,name,predicate,timeout=120):
    end=time.monotonic()+timeout;last=None
    while time.monotonic()<end:
        text=c.sh('cat /run/'+name+'.json 2>/dev/null || true')
        if text:
            last=json.loads(text)
            if predicate(last):return last
        time.sleep(.1)
    raise RuntimeError('application did not reach requested state '+name+' '+repr(last))

def server(c,ip='0.0.0.0',tcp=7100,udp=7101,name='server',ledger='/mnt/ledger'):
    c.sh(f'/apps/net-ledger serve {ledger} {ip} {tcp} {udp} /run/{name}.json > /run/{name}.log 2>&1 & echo $! >/run/{name}.pid')
    return wait_state(c,name,lambda x:x['role']=='server')

def client(c,ip,cid,count=8,size=1024,seed=931,first=1,name='client',tcp=7100,delay=0,background=False,deadline=240):
    cmd=f'/apps/net-ledger client {ip} {tcp} {cid} {first} {count} {size} {seed} /run/{name}.json {delay} {deadline}'
    if background:
        c.sh(cmd+f' >/run/{name}.log 2>&1 & echo $! >/run/{name}.pid');return wait_state(c,name,lambda x:True)
    c.sh(cmd);return app_state(c,name)

def probe(c,ip,size=1200,seed=982,name='udp',port=7101,count=4):
    c.sh(f'/apps/net-ledger udp {ip} {port} {count} {size} {seed} /run/{name}.json')
    state=app_state(c,name);want=hashlib.sha256(b''.join(payload(size,seed,0,i) for i in range(1,count+1))).hexdigest()
    return {'all_datagrams':state['received']==state['sent']==count,'exact_bytes':state['bytes']==count*size,'exact_payload_sha256':state['sha256']==want}

def payload(n,seed,cid,seq):
    mask=(1<<64)-1;x=(seed^(cid*0x9e3779b97f4a7c15)^(seq*0xd1b54a32d192ed03))&mask;out=bytearray()
    for unused in range(n):
        x^=x>>12;x^=(x<<25)&mask;x^=x>>27;out.append(((x*0x2545f4914f6cdd1d)&mask)>>56)
    return bytes(out)

def ledger_bytes(c,path='/mnt/ledger'):
    c.sh('sync');raw=base64.b64decode(c.sh('base64 '+path),validate=False)
    return raw

def inspect_ledger(raw,specs):
    at=0;chain=bytes(32);rows=[];last={};ok=True;total=0
    while at<len(raw):
        if len(raw)-at<96:raise RuntimeError('short actual ledger header')
        magic,size,cid,seq,commit=struct.unpack_from('>4sIQQQ',raw,at)
        if size<1 or size>65536 or at+96+size>len(raw):raise RuntimeError('invalid actual ledger extent')
        digest=raw[at+32:at+64];stored=raw[at+64:at+96];body=raw[at+96:at+96+size]
        expected=specs.get(cid)
        ok=ok and magic==b'NLF1' and expected is not None and size==expected[0] and body==payload(size,expected[1],cid,seq)
        ok=ok and seq==last.get(cid,0)+1 and commit==len(rows)+1 and digest==hashlib.sha256(body).digest()
        chain=hashlib.sha256(chain+struct.pack('>QQI',cid,seq,size)+digest).digest();ok=ok and stored==chain
        last[cid]=seq;rows.append((cid,seq,commit,digest.hex(),chain.hex()));at+=96+size;total+=size
    return {'valid_full_payload_chain':bool(ok),'commits':len(rows),'payload_bytes':total,'clients':{str(k):v for k,v in sorted(last.items())},'sha256':hashlib.sha256(raw).hexdigest(),'rows':rows}

def ledger(c,specs,path='/mnt/ledger',label='ledger'):
    raw=ledger_bytes(c,path);(ROOT/(label+'.bin')).write_bytes(raw);state=inspect_ledger(raw,specs)
    (ROOT/(label+'.json')).write_text(json.dumps(state,indent=2)+'\n');return raw,state

def ack_check(c,name,rows):
    ack=c.sh('cat /run/'+name+'.json.acks').splitlines();table={(cid,seq):(commit,digest,chain) for cid,seq,commit,digest,chain in rows};state=app_state(c,name);cid=state['client'];ok=True
    for line in ack:
        seq,commit,status,digest,ch,nonce=line.split();ok=ok and table.get((cid,int(seq)))==(int(commit),digest,ch) and int(status) in [0,1]
    return bool(ok and len(ack)==state['completed'])

def hold_client(c,name='client'):
    c.sh('touch /run/'+name+'.json.hold');end=time.monotonic()+120
    while time.monotonic()<end:
        value=c.sh('cat /run/'+name+'.json.held 2>/dev/null || true')
        if value:return int(value)
        time.sleep(.1)
    raise RuntimeError('client did not drain and hold')

def release_client(c,name='client'):
    c.sh('rm -f /run/'+name+'.json.hold')

def identity(c,name='server'):
    state=app_state(c,name)
    return {'boot':c.sh('cat /proc/sys/kernel/random/boot_id'),'pid':state['pid'],'ram_nonce':state['ram_nonce']}

def same_identity(c,want,name='server'):
    got=identity(c,name);return {'same_boot':got['boot']==want['boot'],'same_pid':got['pid']==want['pid'],'same_ram_nonce':got['ram_nonce']==want['ram_nonce']}

class Lab:
    def __init__(self,dual=False,fmt='raw',base=55200):
        self.a=Node('node-a');self.b=Node('node-b');self.pa=pool(self.a);self.pb=pool(self.b);self.nodes=[self.a,self.b]
        self.va=seed_volume(self.a,self.pa,'client.'+fmt,fmt=fmt);self.vb=seed_volume(self.b,self.pb,'server.'+fmt,fmt=fmt)
        self.links=[Link('wire-main',base,base+1,base+2,'10.71.1')];self.maca=['52:54:00:71:01:01'];self.macb=['52:54:00:71:01:02']
        na=[(self.maca[0],base+1,base)];nb=[(self.macb[0],base+2,base)]
        if dual:
            self.links.append(Link('wire-second',base+10,base+11,base+12,'10.71.2'));self.maca.append('52:54:00:71:02:01');self.macb.append('52:54:00:71:02:02');na.append((self.maca[1],base+11,base+10));nb.append((self.macb[1],base+12,base+10))
        self.da=self.a.conn.defineXML(network_xml('network-client',self.va.path(),na,fmt=fmt));self.db=self.b.conn.defineXML(network_xml('network-server',self.vb.path(),nb,fmt=fmt))
        self.da.create();self.db.create();self.ca=Console(self.a,self.da,'client');self.cb=Console(self.b,self.db,'server');self.consoles=[self.ca,self.cb]
        configure(self.ca,[(f'10.71.{i+1}.1',mac) for i,mac in enumerate(self.maca)]);configure(self.cb,[(f'10.71.{i+1}.2',mac) for i,mac in enumerate(self.macb)])
        self.ca.sh('mkdir -p /mnt; mount /dev/vda /mnt');self.cb.sh('mkdir -p /mnt; mount /dev/vda /mnt')
    def reopen(self,side,label):
        node=self.a if side=='a' else self.b;dom=node.conn.lookupByName('network-client' if side=='a' else 'network-server');c=Console(node,dom,label);self.consoles.append(c)
        if side=='a':self.da=dom;self.ca=c
        else:self.db=dom;self.cb=c
        return c
    def close(self):
        for c in self.consoles:
            try:c.close()
            except BaseException:pass
        for node in self.nodes:
            try:
                for d in node.conn.listAllDomains(0):
                    if d.isActive():d.destroy()
                    try:d.undefineFlags(libvirt.VIR_DOMAIN_UNDEFINE_SNAPSHOTS_METADATA|libvirt.VIR_DOMAIN_UNDEFINE_CHECKPOINTS_METADATA|libvirt.VIR_DOMAIN_UNDEFINE_MANAGED_SAVE)
                    except libvirt.libvirtError:d.undefine()
            except BaseException as e:TRANS.append({'cleanup_error':repr(e)})

def network_finish(result,lab=None):
    if lab:lab.close()
    for r in RELAYS:r.close()
    finish(result)

def execute(fn):
    lab=None
    try:
        lab=fn()
        def healthy(value):
            if type(value) is bool:return value
            if isinstance(value,dict):return all(healthy(v) for v in value.values())
            if isinstance(value,list):return all(healthy(v) for v in value)
            return True
        result={'passed':healthy(OBS),'observations':OBS}
        if not result['passed']:result['error']='one or more application semantic predicates are false'
    except BaseException as exc:result={'passed':False,'observations':OBS,'error':repr(exc),'traceback':traceback.format_exc()}
    finally:network_finish(result,lab)
    raise SystemExit(0 if result['passed'] else 1)

def sentinel(x,base=55300):
    wire=Link('wire-sentinel',base,base+1,base+2,'10.72.1')
    va=seed_volume(x.a,x.pa,'sentinel-client.raw');vb=seed_volume(x.b,x.pb,'sentinel-server.raw')
    da=x.a.conn.defineXML(network_xml('sentinel-client',va.path(),[('52:54:00:72:01:01',base+1,base)],cpus=1));db=x.b.conn.defineXML(network_xml('sentinel-server',vb.path(),[('52:54:00:72:01:02',base+2,base)],cpus=1));da.create();db.create()
    ca=Console(x.a,da,'sentinel-client');cb=Console(x.b,db,'sentinel-server');x.consoles.extend([ca,cb])
    configure(ca,[('10.72.1.1','52:54:00:72:01:01')]);configure(cb,[('10.72.1.2','52:54:00:72:01:02')]);cb.sh('mkdir -p /mnt; mount /dev/vda /mnt');server(cb)
    client(ca,'10.72.1.2',901,count=10000,size=64,seed=901,name='sentinel',delay=25,background=True,deadline=900)
    return {'da':da,'db':db,'ca':ca,'cb':cb,'wire':wire}

def reopen_sentinel(x,s):
    s['da']=x.a.conn.lookupByName('sentinel-client');s['db']=x.b.conn.lookupByName('sentinel-server');s['ca']=Console(x.a,s['da'],'sentinel-client-adopted');s['cb']=Console(x.b,s['db'],'sentinel-server-adopted');x.consoles.extend([s['ca'],s['cb']])
