from product_common import *

def load_scsi(c):
    c.sh('insmod /scsi/scsi_common.ko && insmod /scsi/scsi_mod.ko && insmod /scsi/sd_mod.ko && insmod /scsi/virtio_scsi.ko')

def await_device(c,present):
    end=time.monotonic()+30
    while time.monotonic()<end:
        out=c.sh('if test -b /dev/sdb; then echo present; else echo absent; fi')
        if (out=='present')==present:return out
        time.sleep(.05)
    raise RuntimeError('guest SCSI device state did not converge')

try:
    a=Node('node-a');p=pool(a);root=seed_volume(a,p,'root.raw');extra=seed_volume(a,p,'extra.raw')
    d=a.conn.defineXML(domxml('storage-client',root.path(),scsi=True));d.create();c=Console(a,d,'scsi-start');load_scsi(c);c.sh('mkdir -p /mnt && mount /dev/sda /mnt');c.sh('/apps/ledger-writer /mnt/data.db /run/w > /run/w.log 2>&1 & echo $! > /run/w.pid');n=progress(c,12);boot=c.sh('cat /proc/sys/kernel/random/boot_id')
    device='<disk type="file" device="disk"><driver name="qemu" type="raw"/><source file="'+extra.path()+'"/><target dev="sdb" bus="scsi"/></disk>'
    d.attachDeviceFlags(device,libvirt.VIR_DOMAIN_AFFECT_LIVE|libvirt.VIR_DOMAIN_AFFECT_CONFIG);c.sh('for f in /sys/class/scsi_host/host*/scan; do echo "- - -" > "$f"; done');await_device(c,True);c.sh('mkdir -p /extra && mount /dev/sdb /extra; printf attached-payload > /extra/value; sync')
    note('online-devices','hot-add-live-and-saved-graph',{'live':sorted(x[0] for x in domain_view(d.XMLDesc(0))['disks']),'saved':sorted(x[0] for x in domain_view(d.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))['disks']),'payload':c.sh('cat /extra/value'),'root_writer_advanced':progress(c,n+12)>n})
    c.sh('umount /extra; echo 1 > /sys/block/sdb/device/delete');d.detachDeviceFlags(device,libvirt.VIR_DOMAIN_AFFECT_LIVE);await_device(c,False)
    note('online-devices','live-only-detach-preserves-next-boot-config',{'live':sorted(x[0] for x in domain_view(d.XMLDesc(0))['disks']),'saved':sorted(x[0] for x in domain_view(d.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))['disks']),'same_boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'root_integrity':c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    cut=hold(c);state=sql_state(c);c.close();d.destroy();d.create();c=Console(a,d,'scsi-next-boot');load_scsi(c);await_device(c,True);c.sh('mkdir -p /mnt /extra; mount /dev/sda /mnt; mount /dev/sdb /extra')
    note('online-devices','cold-boot-applies-persistent-device',{'payload':c.sh('cat /extra/value'),'exact_root_database':sql_state(c)==state,'new_boot':c.sh('cat /proc/sys/kernel/random/boot_id')!=boot})
    c.sh('umount /extra; echo 1 > /sys/block/sdb/device/delete');d.detachDeviceFlags(device,libvirt.VIR_DOMAIN_AFFECT_LIVE|libvirt.VIR_DOMAIN_AFFECT_CONFIG);await_device(c,False);note('online-devices','final-removal-retains-volume',{'saved':sorted(x[0] for x in domain_view(d.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))['disks']),'volumes':sorted(p.listVolumes())})
    c.close();d.destroy();d.undefine();result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
