#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Transparent example Ethernet segment over an unprivileged UDP socket.

stdin commands: authorize SIDE PORT, move SIDE PORT, stop. SIDE is 0 or 1.
The wire forwards complete datagrams without interpreting their contents.
"""
import argparse,json,selectors,socket,sys
p=argparse.ArgumentParser();p.add_argument('--port',type=int,required=True);p.add_argument('--left',type=int,required=True);p.add_argument('--right',type=int,required=True);a=p.parse_args()
ends=[a.left,a.right];authorized={a.left:0,a.right:1};s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('127.0.0.1',a.port));sel=selectors.DefaultSelector();sel.register(s,selectors.EVENT_READ);sel.register(sys.stdin,selectors.EVENT_READ)
while True:
 for key,unused in sel.select():
  if key.fileobj is s:
   data,peer=s.recvfrom(65535)
   if peer[0]=='127.0.0.1' and peer[1] in authorized:s.sendto(data,('127.0.0.1',ends[1-authorized[peer[1]]]))
  else:
   line=sys.stdin.readline()
   if not line or line.strip()=='stop':s.close();raise SystemExit(0)
   try:
    command,side,port=line.split();side=int(side);port=int(port)
    if command not in ['authorize','move'] or side not in [0,1] or not 1024<=port<=65535:raise ValueError('invalid command')
    authorized[port]=side
    if command=='move':ends[side]=port
    print(json.dumps({'ok':True,'destinations':ends}),flush=True)
   except ValueError as exc:print(json.dumps({'error':str(exc)}),flush=True)
