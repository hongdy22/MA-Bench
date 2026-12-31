from product_common import *

def backup(d,name,checkpoint,incremental=None):
    path='/state/volumes/'+name+'.qcow2'
    xml='<domainbackup mode="push">'+('<incremental>'+incremental+'</incremental>' if incremental else '')+'<disks><disk name="vda" type="file" backup="yes"><driver type="qcow2"/><target file="'+path+'"/></disk></disks></domainbackup>'
    cp='<domaincheckpoint><name>'+checkpoint+'</name><disks><disk name="vda" checkpoint="bitmap"/></disks></domaincheckpoint>'
    d.backupBegin(xml,cp,0);end=time.monotonic()+60
    while time.monotonic()<end:
        info=d.jobInfo()
        if info[0]==libvirt.VIR_DOMAIN_JOB_NONE:return path
        time.sleep(.05)
    raise RuntimeError('backup incomplete')

def export(node,p,name):
    p.refresh(0);v=p.storageVolLookupByName(name);st=node.conn.newStream(0);v.download(st,0,0,0);parts=[];total=0
    def receiver(unused,data,ctx):
        nonlocal total
        total+=len(data)
        if total>256*1024**2:raise RuntimeError('backup export too large')
        parts.append(data)
    st.recvAll(receiver,None);st.finish();return b''.join(parts)

try:
    a=Node('node-a');b=Node('node-b');pa=pool(a);pb=pool(b);v=seed_volume(a,pa,'live.qcow2',fmt='qcow2');d=a.conn.defineXML(domxml('backup-source',v.path(),fmt='qcow2'));c=start_writer(a,d,'backup-source')
    boot=c.sh('cat /proc/sys/kernel/random/boot_id');first=hold(c);first_sql=sql_state(c);first_digest=c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'SELECT n,hex(v) FROM journal ORDER BY n;' | sha256sum").split()[0]
    backup(d,'full','first');full=export(a,pa,'full.qcow2')
    note('full-backup','online-cut-and-export',{'checkpoint_names':sorted(d.checkpointListAllNames(0)) if hasattr(d,'checkpointListAllNames') else sorted(x.getName() for x in d.listAllCheckpoints(0)),'nonempty':len(full)>65536,'qcow_magic':full[:4].hex(),'guest_cut_held':int(c.sh('cat /run/w.held'))==first})
    c.sh('rm /run/w.hold');progress(c,first+25);second=hold(c);second_sql=sql_state(c);second_digest=c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'SELECT n,hex(v) FROM journal ORDER BY n;' | sha256sum").split()[0]
    backup(d,'incremental','second','first');inc=export(a,pa,'incremental.qcow2');cp1=d.checkpointLookupByName('first',0);cp2=d.checkpointLookupByName('second',0)
    note('incremental-backup','second-cut-from-bitmap',{'advanced':second>first,'distinct_database':second_digest!=first_digest,'nonempty':len(inc)>65536,'qcow_magic':inc[:4].hex(),'parent':cp2.getParent(0).getName()})
    note('checkpoint-tree','persistent-chain',{'names':sorted(x.getName() for x in d.listAllCheckpoints(0)),'children':sorted(x.getName() for x in cp1.listAllChildren(0)),'parent':cp2.getParent(0).getName()})
    c.sh('rm /run/w.hold');c.close();a.restart();d=a.conn.lookupByName('backup-source');c=Console(a,d,'backup-adopted');cp1=d.checkpointLookupByName('first',0);cp2=d.checkpointLookupByName('second',0)
    note('checkpoint-tree','restart-retains-bitmaps-and-graph',{'names':sorted(x.getName() for x in d.listAllCheckpoints(0)),'parent':cp2.getParent(0).getName(),'writer_advanced':progress(c,second+15)>second})
    cp2.delete(0);note('checkpoint-tree','delete-child-retains-parent',{'names':sorted(x.getName() for x in d.listAllCheckpoints(0)),'children':[x.getName() for x in cp1.listAllChildren(0)]});cp1.delete(0)
    c.close();d.destroy();d.undefine();pa=a.conn.storagePoolLookupByName('volumes');pa.refresh(0)
    for name in ['live.qcow2','full.qcow2','incremental.qcow2']:pa.storageVolLookupByName(name).delete(0)
    note('independent-recovery','source-domain-and-all-original-volumes-removed',{'domains':len(a.conn.listAllDomains(0)),'volumes':sorted(pa.listVolumes())})
    fv=volume(pb,'full.qcow2',fmt='qcow2');upload(b,fv,full)
    base=volume(pb,'full-base.qcow2',fmt='qcow2');upload(b,base,full)
    incfile=ROOT/'incremental-export.qcow2';incfile.write_bytes(inc)
    # Restore client attaches the documented full backup as the incremental backing.
    host(['qemu-img','rebase','-u','-f','qcow2','-F','qcow2','-b','/state/volumes/full-base.qcow2',str(incfile)])
    iv=volume(pb,'incremental.qcow2',fmt='qcow2');upload(b,iv,incfile.read_bytes());b.restart()
    for name,wanted_sql,wanted_digest,unit in [('full',first_sql,first_digest,'full-backup'),('incremental',second_sql,second_digest,'incremental-backup')]:
        rd=b.conn.defineXML(domxml('restore-'+name,'/state/volumes/'+name+'.qcow2',fmt='qcow2'));rd.create();rc=Console(b,rd,'restored-'+name);rc.sh('mkdir -p /mnt && mount /dev/vda /mnt')
        note(unit,'independent-cold-restore',{'new_boot':rc.sh('cat /proc/sys/kernel/random/boot_id')!=boot,'exact_sql':sql_state(rc)==wanted_sql,'full_payload_sha256':rc.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'SELECT n,hex(v) FROM journal ORDER BY n;' | sha256sum").split()[0]==wanted_digest})
        assert OBS[unit]['independent-cold-restore']['exact_sql'] and OBS[unit]['independent-cold-restore']['full_payload_sha256'], 'restored backup differs from actual held guest data'
        rc.close();rd.destroy();rd.undefine()
    note('independent-recovery','separate-node-retains-restorable-exports',{'source_empty':not a.conn.listAllDomains(0),'restored_exports':sorted(b.conn.storagePoolLookupByName('volumes').listVolumes())})
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
