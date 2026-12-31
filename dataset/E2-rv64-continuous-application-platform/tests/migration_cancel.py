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
    flags=libvirt.VIR_MIGRATE_LIVE|libvirt.VIR_MIGRATE_PERSIST_DEST|libvirt.VIR_MIGRATE_UNDEFINE_SOURCE|libvirt.VIR_MIGRATE_NON_SHARED_DISK
    worker=concurrent.futures.ThreadPoolExecutor(max_workers=1);future=worker.submit(d.migrate3,b.conn,params(49180,1),flags)
    other=libvirt.open(a.uri);CONNS.append(other);control=other.lookupByUUIDString(uid);end=time.monotonic()+30;job_seen=[]
    while time.monotonic()<end:
        ji=control.jobInfo();job_seen.append(ji)
        if ji[0] in [libvirt.VIR_DOMAIN_JOB_BOUNDED,libvirt.VIR_DOMAIN_JOB_UNBOUNDED]:break
        if future.done():raise RuntimeError('migration completed before cancellation was requested')
        time.sleep(.02)
    else:raise RuntimeError('migration job never became active')
    control.abortJob();cancelled=attempt(lambda:future.result(timeout=45));worker.shutdown();TRANS.append({'cancel_job_observations':job_seen,'cancel_result':cancelled})
    d=a.conn.lookupByUUIDString(uid);c=Console(a,d,'mover-cancelled')
    note('migration-cancel','abort-retains-running-source',{'migration_rejected':'error_code' in cancelled,'source_active':d.isActive(),'source_persistent':d.isPersistent(),'destination_names':names(b),'boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'pid':c.sh('cat /run/w.pid')==pid,'writer_continues':progress(c,initial+15)>initial,'integrity':c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    before=progress(c,1);c.close();d=d.migrate3(b.conn,params(49182),flags);c=Console(b,d,'mover-after-retry')
    note('migration-cancel','retry-after-cancellation',{'same_boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'same_pid':c.sh('cat /run/w.pid')==pid,'writer_progress':progress(c,before+15)>before,'integrity':c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    c.close();ac.close();bc.close()
    for node in [a,b]:
        for dom in node.conn.listAllDomains(0):
            if dom.isActive():dom.destroy()
            dom.undefine()
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
