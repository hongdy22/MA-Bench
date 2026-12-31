#!/usr/bin/python3
"""Independent partial libvirt remote server: persistent definitions and raw storage.

This program implements wire-level XDR itself and uses no libvirt server or client
binding. It rejects guest lifecycle operations: there is no Linux emulator here.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import threading
import traceback
import uuid
import xml.etree.ElementTree as ET


def u32(v): return struct.pack('>I', v & 0xffffffff)
def u64(v): return struct.pack('>Q', v & 0xffffffffffffffff)
def string(v):
    b = str(v).encode()
    return u32(len(b)) + b + bytes((-len(b)) % 4)
def optional(v): return u32(0) if v is None else u32(1) + string(v)
def array(items):
    items = list(items)
    return u32(len(items)) + b''.join(items)


class Reader:
    def __init__(self, data): self.data, self.at = data, 0
    def take(self, n):
        if n < 0 or self.at + n > len(self.data): raise ValueError('short XDR object')
        b = self.data[self.at:self.at+n]; self.at += n
        return b
    def u32(self): return struct.unpack('>I', self.take(4))[0]
    def u64(self): return struct.unpack('>Q', self.take(8))[0]
    def string(self):
        n = self.u32()
        if n > 4194304: raise ValueError('oversized string')
        b = self.take(n); self.take((-n) % 4)
        return b.decode()
    def optional(self): return self.string() if self.u32() else None
    def dom(self): return {'name':self.string(), 'uuid':str(uuid.UUID(bytes=self.take(16))), 'id':self.u32()}
    def pool(self): return {'name':self.string(), 'uuid':str(uuid.UUID(bytes=self.take(16)))}
    def vol(self): return {'pool':self.string(), 'name':self.string(), 'path':self.string()}


class APIError(Exception):
    def __init__(self, message, code=55, domain=10):
        super().__init__(message); self.code, self.domain = code, domain
    def encode(self):
        return u32(self.code)+u32(self.domain)+optional(str(self))+u32(2)+u32(0)*7


def domwire(d): return string(d['name']) + uuid.UUID(d['uuid']).bytes + u32(-1)
def poolwire(p): return string(p['name']) + uuid.UUID(p['uuid']).bytes
def volwire(v): return string(v['pool']) + string(v['name']) + string(v['path'])
def xml_text(root): return ET.tostring(root, encoding='unicode')
def setchild(root, key, text):
    node = root.find(key)
    if text is None:
        if node is not None: root.remove(node)
        return
    if node is None: node = ET.SubElement(root, key)
    node.text = text


class Store:
    def __init__(self, state):
        self.state = Path(state); self.state.mkdir(parents=True, exist_ok=True)
        self.file = self.state/'resources.json'; self.lock = threading.RLock()
        self.data = json.loads(self.file.read_text()) if self.file.exists() else {'domains':{}, 'pools':{}}
    def commit(self):
        tmp = self.file.with_suffix('.new')
        with tmp.open('w') as f:
            json.dump(self.data, f, sort_keys=True); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, self.file)
        fd = os.open(self.state, os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    def domain(self, ref):
        d = self.data['domains'].get(ref['uuid'])
        if d is None: raise APIError('domain does not exist', 42, 10)
        return d
    def pool(self, ref):
        for p in self.data['pools'].values():
            if p['uuid'] == ref['uuid']: return p
        raise APIError('storage pool does not exist', 49, 18)
    def volume(self, ref):
        p = self.data['pools'].get(ref['pool'])
        if p is not None:
            v = p['volumes'].get(ref['name'])
            if v is not None and v['path'] == ref['path'] and Path(v['path']).is_file(): return v
        raise APIError('storage volume does not exist', 50, 18)
    def safe_path(self, text):
        p = Path(text).resolve()
        if not p.is_relative_to(self.state.resolve()): raise APIError('storage path outside state', 8, 18)
        return p


class Peer:
    def __init__(self, conn, store): self.conn, self.store, self.streams = conn, store, {}
    def send(self, header, body=b'', msgtype=1, status=0):
        prog, version, proc, _, serial, _ = header
        packet = struct.pack('>IIIIII', prog, version, proc, msgtype, serial, status) + body
        self.conn.sendall(u32(4+len(packet))+packet)
    def read_exact(self, n):
        result = bytearray()
        while len(result) < n:
            b = self.conn.recv(n-len(result))
            if not b: raise EOFError()
            result.extend(b)
        return bytes(result)
    def serve(self):
        try:
            while True:
                n = struct.unpack('>I', self.read_exact(4))[0]
                if not 28 <= n <= 33554436: raise ValueError('invalid RPC frame')
                packet = self.read_exact(n-4); h = struct.unpack('>IIIIII', packet[:24]); body = packet[24:]
                if h[3] == 3:
                    self.stream(h, body); continue
                if h[3] != 0: raise ValueError('unsupported RPC frame type')
                try:
                    with self.store.lock: response, transfer = self.call(h, Reader(body))
                    self.send(h, response)
                    if transfer is not None: self.download(h, transfer)
                except APIError as e: self.send(h, e.encode(), status=1)
                except (ValueError, OSError, KeyError, ET.ParseError) as e:
                    self.send(h, APIError(str(e), 8, 10).encode(), status=1)
        except (EOFError, ConnectionError, OSError): pass
        except BaseException: traceback.print_exc()
        finally:
            for item in self.streams.values(): item['file'].close()
            self.conn.close()
    def stream(self, h, body):
        key = (h[2], h[4]); item = self.streams.get(key)
        if item is None:
            if h[5] == 0: self.send(h, msgtype=3)
            return
        if h[5] == 2:
            if item['direction'] != 'upload': return
            if len(body) > item['remaining']:
                self.send(h, APIError('upload exceeds declared length', 8, 18).encode(), msgtype=3, status=1)
                return
            item['file'].write(body); item['remaining'] -= len(body)
        else:
            f = item['file']
            if item['direction'] == 'upload' and h[5] == 0:
                f.flush(); os.fsync(f.fileno())
                if item['remaining']:
                    f.close(); del self.streams[key]
                    self.send(h, APIError('upload ended before declared length', 8, 18).encode(), msgtype=3, status=1)
                    return
            f.close(); del self.streams[key]
            self.send(h, msgtype=3, status=0)
    def download(self, h, item):
        remaining = item['remaining']
        while remaining:
            b = item['file'].read(min(65536, remaining))
            if not b: break
            self.send(h, b, msgtype=3, status=2); remaining -= len(b)
        # A zero length continuation is the end of stream data; finish is explicit.
        self.send(h, b'', msgtype=3, status=2)
    def call(self, h, r):
        p = h[2]; db = self.store.data; s = self.store
        def reply(b=b''): return b, None
        def changed(b=b''): s.commit(); return reply(b)
        if p == 66: return reply(array([u32(0)]))
        if p in (1, 2, 360, 361): return reply()
        if p == 3: return reply(string('QEMU'))
        if p == 4: return reply(u64(8002002))
        if p == 157: return reply(u64(10000000))
        if p == 110: return reply(string('qemu:///session'))
        if p == 59: return reply(string(socket.gethostname()))
        if p in (60, 149): return reply(u32(0))
        if p == 5: return reply(u32(4))
        if p in (11, 350):
            text = r.string(); root = ET.fromstring(text)
            if root.tag != 'domain' or root.get('type') != 'qemu': raise APIError('unsupported domain type', 8)
            name = root.findtext('name'); identity = root.findtext('uuid') or str(uuid.uuid4())
            if not name: raise APIError('domain name required', 8)
            uuid.UUID(identity)
            if any(d['name'] == name and d['uuid'] != identity for d in db['domains'].values()): raise APIError('duplicate domain name', 9)
            setchild(root, 'uuid', identity)
            if root.find('currentMemory') is None:
                mem = root.find('memory')
                if mem is not None: child = copy.deepcopy(mem); child.tag = 'currentMemory'; root.append(child)
            d = db['domains'].setdefault(identity, {'autostart':0})
            d.update(name=name, uuid=identity, xml=xml_text(root)); return changed(domwire(d))
        if p in (23, 24):
            key = r.string() if p == 23 else str(uuid.UUID(bytes=r.take(16)))
            for d in db['domains'].values():
                if d['name' if p == 23 else 'uuid'] == key: return reply(domwire(d))
            raise APIError('domain does not exist', 42, 10)
        if p == 22: raise APIError('no running domain', 42, 10)
        if p == 273:
            need, flags = r.u32(), r.u32(); values = list(db['domains'].values())
            if flags & 1 and not flags & 2: values = []
            if flags & 8 and not flags & 4: values = []
            return reply(array(domwire(d) for d in values) + u32(len(values)))
        if p == 25: return reply(u32(len(db['domains'])))
        if p == 21: return reply(array(string(d['name']) for d in list(db['domains'].values())[:r.u32()]))
        if p == 51: return reply(u32(0))
        if p == 37: return reply(u32(0))
        if p in (14,15,16,17,18,19,29,35,150,151,183,199,200,202,212,231,264,265,358):
            d = s.domain(r.dom()); root = ET.fromstring(d['xml'])
            if p == 14: return reply(string(d['xml']))
            if p in (150,183,202): return reply(u32(0))
            if p == 151: return reply(u32(1))
            if p == 212: return reply(u32(5)+u32(0))
            if p == 19: return reply(string('hvm'))
            if p in (17,16):
                mem = root.find('memory'); factor = {'MiB':1024,'GiB':1048576,'bytes':1/1024}.get(mem.get('unit','KiB'),1)
                memory = int(int(mem.text)*factor)
                if p == 17: return reply(u64(memory))
                return reply(u32(5)+u64(memory)+u64(memory)+u32(int(root.find('vcpu').get('current',root.findtext('vcpu'))))+u64(0))
            if p == 18: return reply(u32(int(root.findtext('vcpu'))))
            if p == 15: return reply(u32(d['autostart']))
            if p == 29: d['autostart'] = int(bool(r.u32())); return changed()
            if p in (35,231): del db['domains'][d['uuid']]; return changed()
            if p == 358:
                name = r.optional(); r.u32()
                if not name: raise APIError('new name required', 8)
                if any(q['name'] == name for q in db['domains'].values()): raise APIError('duplicate domain name', 9)
                d['name'] = name; setchild(root,'name',name); d['xml'] = xml_text(root); return changed(u32(0))
            if p == 199:
                count, flags = r.u32(), r.u32()
                if flags & 1: raise APIError('domain is not running', 55)
                v = root.find('vcpu')
                if count < 1 or (not flags & 4 and count > int(v.text)): raise APIError('invalid vCPU count', 8)
                if flags & 4: v.text = str(count)
                else: v.set('current',str(count))
                d['xml']=xml_text(root); return changed()
            if p == 200:
                flags=r.u32(); v=root.find('vcpu')
                if flags & 1: raise APIError('domain is not running',55)
                return reply(u32(int(v.text if flags & 4 else v.get('current',v.text))))
            typ = r.u32()
            if p == 264:
                value,key,uri,flags=r.optional(),r.optional(),r.optional(),r.u32()
                if flags & 1: raise APIError('domain is not running',55)
                if typ in (0,1): setchild(root, 'description' if typ==0 else 'title',value)
                elif typ == 2:
                    if not uri or not key: raise APIError('namespace required',8)
                    if value is not None: parsed=ET.fromstring(value)
                    metadata=root.find('metadata')
                    if metadata is None: metadata=ET.SubElement(root,'metadata')
                    for node in list(metadata):
                        if node.tag.startswith('{'+uri+'}'): metadata.remove(node)
                    if value is not None: metadata.append(parsed)
                else: raise APIError('unknown metadata type',8)
                d['xml']=xml_text(root); return changed()
            uri,flags=r.optional(),r.u32()
            if flags & 1: raise APIError('domain is not running',55)
            if typ in (0,1): value=root.findtext('description' if typ==0 else 'title')
            elif typ==2:
                metadata=root.find('metadata'); value=None
                for node in list(metadata) if metadata is not None else []:
                    if node.tag.startswith('{'+str(uri)+'}'): value=xml_text(node); break
            else: raise APIError('unknown metadata type',8)
            if value is None: raise APIError('metadata not found',80)
            return reply(string(value))
        if p in (76,77):
            root=ET.fromstring(r.string()); r.u32(); name=root.findtext('name'); path=s.safe_path(root.findtext('target/path') or '')
            if root.get('type')!='dir' or not name: raise APIError('only directory pools supported',8,18)
            old=db['pools'].get(name); identity=root.findtext('uuid') or (old['uuid'] if old else str(uuid.uuid4()));setchild(root,'uuid',identity)
            pool={'name':name,'uuid':identity,'xml':xml_text(root),'path':str(path),'active':p==76,'autostart':0,'persistent':p==77,'volumes':old['volumes'] if old else {}}
            db['pools'][name]=pool; return changed(poolwire(pool))
        if p in (84,85,391):
            key = str(uuid.UUID(bytes=r.take(16))) if p==85 else r.string()
            for pool in db['pools'].values():
                if pool[{84:'name',85:'uuid',391:'path'}[p]]==key: return reply(poolwire(pool))
            raise APIError('storage pool does not exist',49,18)
        if p==281:
            need,flags=r.u32(),r.u32(); pools=list(db['pools'].values())
            if flags&1 and not flags&2:pools=[x for x in pools if x['active']]
            if flags&2 and not flags&1:pools=[x for x in pools if not x['active']]
            return reply(array(poolwire(x) for x in pools)+u32(len(pools)))
        if p in (71,72,73,74):
            pools=[x for x in db['pools'].values() if bool(x['active'])==(p in (71,72))]
            return reply(u32(len(pools)) if p in (71,73) else array(string(x['name']) for x in pools[:r.u32()]))
        if p in (78,79,80,82,83,87,88,89,90,91,92,93,95,125,154,155,282):
            pool=s.pool(r.pool())
            if p==79: s.safe_path(pool['path']).mkdir(parents=True,exist_ok=True);return reply()
            if p==78: s.safe_path(pool['path']).mkdir(parents=True,exist_ok=True);pool['active']=True;return changed()
            if p==80: pool['active']=False;return changed()
            if p==82:
                if pool['active']:raise APIError('pool is active',55,18)
                del db['pools'][pool['name']];return changed()
            if p==83:return reply()
            if p==88:return reply(string(pool['xml']))
            if p==89:return reply(u32(pool['autostart']))
            if p==90:pool['autostart']=int(bool(r.u32()));return changed()
            if p in (154,155):return reply(u32(int(pool['active' if p==154 else 'persistent'])))
            if p==87:
                stat=os.statvfs(pool['path']);capacity=stat.f_blocks*stat.f_frsize;free=stat.f_bavail*stat.f_frsize
                return reply(u32(2 if pool['active'] else 0)+u64(capacity)+u64(capacity-free)+u64(free))
            if p==91:return reply(u32(len(pool['volumes'])))
            if p==92:return reply(array(string(x) for x in list(pool['volumes'])[:r.u32()]))
            if p==282:
                vols=list(pool['volumes'].values());return reply(array(volwire(x) for x in vols)+u32(len(vols)))
            if p==95:
                name=r.string();v=pool['volumes'].get(name)
                if v is None:raise APIError('storage volume does not exist',50,18)
                return reply(volwire(v))
            root=ET.fromstring(r.string());name=root.findtext('name');src=s.volume(r.vol()) if p==125 else None;r.u32()
            if not name or Path(name).name!=name:raise APIError('invalid volume name',8,18)
            if name in pool['volumes']:raise APIError('volume exists',9,18)
            fmt=root.find('target/format');fmt=fmt.get('type','raw') if fmt is not None else 'raw'
            if fmt!='raw':raise APIError('only raw volumes are implemented',3,18)
            cap=root.find('capacity');factor={'KiB':1024,'MiB':1048576,'GiB':1073741824}.get(cap.get('unit','bytes'),1);size=int(cap.text)*factor
            path=s.safe_path(str(Path(pool['path'])/name));path.parent.mkdir(parents=True,exist_ok=True)
            if src:shutil.copyfile(src['path'],path)
            with path.open('r+b' if src else 'xb') as f:f.truncate(size);f.flush();os.fsync(f.fileno())
            v={'name':name,'pool':pool['name'],'path':str(path),'format':'raw'};pool['volumes'][name]=v;return changed(volwire(v))
        if p in (96,97):
            key=r.string()
            for pool in db['pools'].values():
                for v in pool['volumes'].values():
                    if v['path']==key:return reply(volwire(v))
            raise APIError('storage volume does not exist',50,18)
        if p in (94,98,99,100,208,209,260,378):
            v=s.volume(r.vol());path=s.safe_path(v['path'])
            if p==100:return reply(string(str(path)))
            if p in (98,378):st=path.stat();return reply(u32(0)+u64(st.st_size)+u64(st.st_blocks*512))
            if p==99:
                root=ET.Element('volume',type='file');setchild(root,'name',v['name']);setchild(root,'key',str(path));setchild(root,'capacity',str(path.stat().st_size));target=ET.SubElement(root,'target');setchild(target,'path',str(path));ET.SubElement(target,'format',type='raw');return reply(string(xml_text(root)))
            if p==94:path.unlink();del db['pools'][v['pool']]['volumes'][v['name']];return changed()
            if p==260:
                capacity,flags=r.u64(),r.u32();old=path.stat().st_size
                if flags&2:capacity+=old
                if capacity<old and not flags&4:raise APIError('shrinking requires flag',8,18)
                with path.open('r+b') as f:f.truncate(capacity);f.flush();os.fsync(f.fileno())
                return reply()
            offset,length,flags=r.u64(),r.u64(),r.u32()
            if flags:raise APIError('stream flags unsupported',3,18)
            size=path.stat().st_size
            if offset>size or (length and offset+length>size):raise APIError('stream range exceeds capacity',8,18)
            length=length or size-offset
            f=path.open('r+b' if p==208 else 'rb');f.seek(offset)
            item={'file':f,'remaining':length,'direction':'upload' if p==208 else 'download'};self.streams[(p,h[4])]=item
            return b'',item if p==209 else None
        # Explicit unsupported result, including all operations requiring Linux.
        raise APIError('procedure not implemented by partial service',3,10)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--state',required=True);parser.add_argument('--socket',required=True);args=parser.parse_args()
    store=Store(args.state);address=Path(args.socket);address.parent.mkdir(parents=True,exist_ok=True)
    address.unlink(missing_ok=True)
    server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);server.bind(str(address));server.listen(32)
    while True:
        conn,_=server.accept();threading.Thread(target=Peer(conn,store).serve,daemon=True).start()


if __name__=='__main__':main()
