#!/usr/bin/python3
"""Only configure and exec the official libvirt daemon; no API answers here."""
import argparse,json,os,pathlib
p=argparse.ArgumentParser();p.add_argument('--state');p.add_argument('--socket');a=p.parse_args()
r=pathlib.Path(a.state)
for d in ['home','run','config/libvirt','cache','data','tmp','volumes']:(r/d).mkdir(parents=True,exist_ok=True)
config=r/'libvirtd.conf'
config.write_text('auth_unix_rw = "none"\nlog_level = 3\nlog_filters = \"1:qemu.qemu_process 1:util.vircommand 1:util.virprocess 1:util.virerror\"\nunix_sock_dir = '+json.dumps(str(pathlib.Path(a.socket).parent))+'\nhost_uuid = '+json.dumps((r/'host-uuid').read_text().strip())+'\n')
(r/'config/libvirt/qemu.conf').write_text('security_driver = "none"\nlock_manager = "nop"\n')
os.execv('/usr/sbin/libvirtd',['libvirtd','--config',str(config),'--pid-file',str(r/'service.pid')])
