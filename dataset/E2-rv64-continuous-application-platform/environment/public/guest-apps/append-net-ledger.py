#!/usr/bin/env python3
"""Append the compiled public net-ledger application to a newc initramfs."""
import pathlib,sys
source,binary,target=map(pathlib.Path,sys.argv[1:])
b=source.read_bytes();at=0
while True:
 header=b[at:at+110]
 if header[:6] not in (b'070701',b'070702'):raise ValueError('expected newc archive')
 size=int(header[54:62],16);namesize=int(header[94:102],16)
 name=b[at+110:at+110+namesize-1]
 if name==b'TRAILER!!!':break
 at=(at+110+namesize+3)&~3;at=(at+size+3)&~3
out=bytearray(b)
out.extend(bytes((-len(out))%4))
def add(name,body,mode):
 n=name.encode()+b'\0';fields=[0,mode,0,0,1,0,len(body),0,0,0,0,len(n),0]
 out.extend(b'070701'+b''.join(f'{v:08x}'.encode() for v in fields));out.extend(n)
 out.extend(bytes((-len(out))%4));out.extend(body);out.extend(bytes((-len(out))%4))
add('apps',b'',0o40755)
add('apps/net-ledger',binary.read_bytes(),0o100755);add('TRAILER!!!',b'',0)
out.extend(bytes((-len(out))%512));target.write_bytes(out)
