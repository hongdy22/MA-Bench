"""Remove installed execution/management engines from untrusted namespaces."""
import glob
from pathlib import Path

def engine_masks():
    patterns=['/usr/bin/qemu*','/usr/lib/qemu','/usr/share/qemu','/usr/lib/x86_64-linux-gnu/qemu',
              '/usr/sbin/libvirtd','/usr/sbin/virt*','/usr/bin/virsh','/usr/bin/virt-*',
              '/usr/libexec/libvirt*','/usr/libexec/virt*','/usr/lib/libvirt',
              '/usr/lib/x86_64-linux-gnu/libvirt*','/usr/share/libvirt',
              '/usr/lib/python3/dist-packages/libvirt*','/usr/lib/python3/dist-packages/*libvirt*']
    paths=sorted(set(x for pattern in patterns for x in glob.glob(pattern)),key=lambda x:(len(Path(x).parts),x))
    out=[];covered=[]
    for name in paths:
        p=Path(name)
        if any(p.is_relative_to(q) for q in covered):continue
        if p.is_dir():out+=['--tmpfs',name];covered.append(p)
        elif p.is_file():out+=['--ro-bind','/dev/null',name]
    return out
