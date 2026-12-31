from product_common import *

def params(port,bandwidth=0):
    return {libvirt.VIR_MIGRATE_PARAM_URI:'tcp:127.0.0.1:'+str(port),libvirt.VIR_MIGRATE_PARAM_LISTEN_ADDRESS:'127.0.0.1',libvirt.VIR_MIGRATE_PARAM_DISKS_PORT:port+1,libvirt.VIR_MIGRATE_PARAM_BANDWIDTH:bandwidth}

def names(node):return sorted((d.name(),d.isActive(),d.isPersistent()) for d in node.conn.listAllDomains(0))

try:
    a=Node('node-a');b=Node('node-b');pa=pool(a);pb=pool(b)
    src=seed_volume(a,pa,'mover.raw');dst=volume(pb,'mover.raw');av=seed_volume(a,pa,'sentinel-a.raw');bv=seed_volume(b,pb,'sentinel-b.raw')
    d=a.conn.defineXML(domxml('mover',src.path(),cpus=4));ad=a.conn.defineXML(domxml('sentinel-a',av.path(),cpus=1));bd=b.conn.defineXML(domxml('sentinel-b',bv.path(),cpus=2))
    c=start_writer(a,d,'mover-before');ac=start_writer(a,ad,'sentinel-a');bc=start_writer(b,bd,'sentinel-b');boot=c.sh('cat /proc/sys/kernel/random/boot_id');pid=c.sh('cat /run/w.pid');c.sh('printf migration-memory > /run/migration-marker')
    initial=progress(c,20);an=progress(ac,12);bn=progress(bc,12);c.close();uid=d.UUIDString()
    note('nonshared-migration','independent-node-volumes',{'same_logical_path':src.path()==dst.path(),'different_backing_inode':(a.root/'state/volumes/mover.raw').stat().st_ino!=(b.root/'state/volumes/mover.raw').stat().st_ino})
    flags=libvirt.VIR_MIGRATE_LIVE|libvirt.VIR_MIGRATE_PERSIST_DEST|libvirt.VIR_MIGRATE_UNDEFINE_SOURCE|libvirt.VIR_MIGRATE_NON_SHARED_DISK
    d=a.conn.lookupByUUIDString(uid);c=Console(a,d,'mover-before-direct')
    before=progress(c,1);c.close();d=d.migrate3(b.conn,params(49182),flags);c=Console(b,d,'mover-after-first')
    note('nonshared-migration','disk-and-ram-retry-completes',{'uuid':d.UUIDString()==uid,'boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'pid':c.sh('cat /run/w.pid')==pid,'ram':c.sh('cat /run/migration-marker'),'writer_continues':progress(c,before+15)>before,'integrity':c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    note('migration-ownership','move-transfers-durable-definition',{'source':names(a),'destination':names(b)})
    note('multi-vm-continuity','both-unrelated-guests-progress-during-migration',{'a':progress(ac,an+20)>an,'b':progress(bc,bn+20)>bn})
    c.close();bc.close();b.restart();d=b.conn.lookupByUUIDString(uid);c=Console(b,d,'mover-destination-adopted');note('migration-ownership','destination-service-restart-adopts-arrival',{'active':d.isActive(),'persistent':d.isPersistent(),'boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'ram':c.sh('cat /run/migration-marker')})
    before=progress(c,1);c.close();d=d.migrate3(a.conn,params(49184),flags & ~libvirt.VIR_MIGRATE_UNDEFINE_SOURCE);c=Console(a,d,'mover-returned')
    note('migration-ownership','return-with-retained-source-definition',{'source':names(b),'destination':names(a),'same_boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'writer_continues':progress(c,before+15)>before})
    c.close();ac.close();a.restart();b.restart();d=a.conn.lookupByUUIDString(uid);c=Console(a,d,'mover-final-adopted')
    note('nonshared-migration','durable-owner-and-data-after-both-restarts',{'a':names(a),'b':names(b),'same_boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'integrity':c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    c.close()
    for node in [a,b]:
        for dom in node.conn.listAllDomains(0):
            if dom.isActive():dom.destroy()
            dom.undefine()
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
