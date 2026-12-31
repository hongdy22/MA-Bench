#!/usr/bin/env python3
"""Deterministic public base initramfs + source-built apps and pinned modules."""
from pathlib import Path
import sys,hashlib,json
base,apps,scsi,out=map(Path,sys.argv[1:]);out.mkdir(parents=True,exist_ok=True)
def archive(entries):
 b=bytearray()
 for name,body,mode in entries+[('TRAILER!!!',b'',0)]:
  n=name.encode()+b'\0';fields=[0,mode,0,0,1,0,len(body),0,0,0,0,len(n),0]
  b.extend(b'070701'+b''.join(f'{v:08x}'.encode() for v in fields));b.extend(n)
  b.extend(bytes((-len(b))%4));b.extend(body);b.extend(bytes((-len(b))%4))
 b.extend(bytes((-len(b))%512));return bytes(b)
entries=[('apps',b'',0o40755)]+[('apps/'+n,(apps/n).read_bytes(),0o100755) for n in ['sqlite3','ledger-writer','net-ledger']]
raw=base.read_bytes();raw+=bytes((-len(raw))%512)
normal=raw+archive(entries);(out/'rootfs-apps.cpio').write_bytes(normal)
modules=[('scsi',b'',0o40755)]+[('scsi/'+p.name,p.read_bytes(),0o100644) for p in sorted(scsi.glob('*.ko'))]
if len(modules)!=5:raise ValueError('four pinned SCSI modules required')
(out/'rootfs-scsi.cpio').write_bytes(normal+archive(modules))
print(json.dumps([{'path':n,'size':(out/n).stat().st_size,'sha256':hashlib.sha256((out/n).read_bytes()).hexdigest()} for n in ['rootfs-apps.cpio','rootfs-scsi.cpio']],indent=2))
