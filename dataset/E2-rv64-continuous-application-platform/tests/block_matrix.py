from product_common import *

def block_path(d):
    return ET.fromstring(d.XMLDesc(0)).find("devices/disk/target[@dev='vda']/../source").get('file')

def backing_paths(text):
    # Follow the semantic backingStore parent/child chain.  XML child order is
    # insignificant, so do not infer chain order from a descendant list.
    root=ET.fromstring(text)
    disk=root.find("devices/disk/target[@dev='vda']/..")
    node=None if disk is None else disk.find('backingStore')
    result=[]
    while node is not None:
        source=node.find('source')
        if source is not None and source.get('file') is not None:
            result.append(source.get('file'))
        node=node.find('backingStore')
    return result

def external(d,name):
    path='/state/volumes/'+name+'.qcow2'
    d.snapshotCreateXML('<domainsnapshot><name>'+name+'</name><memory snapshot="no"/><disks><disk name="vda" snapshot="external" type="file"><driver type="qcow2"/><source file="'+path+'"/></disk></disks></domainsnapshot>',libvirt.VIR_DOMAIN_SNAPSHOT_CREATE_DISK_ONLY|libvirt.VIR_DOMAIN_SNAPSHOT_CREATE_NO_METADATA|libvirt.VIR_DOMAIN_SNAPSHOT_CREATE_ATOMIC)
    return path

def wait_block(d,mirror=False):
    end=time.monotonic()+60;seen=[]
    while time.monotonic()<end:
        x=d.blockJobInfo('vda',0);seen.append(x)
        if not x or mirror and x['cur']==x['end'] and x['end']>0:
            TRANS.append({'block_job_observations':seen});return x
        time.sleep(.05)
    raise RuntimeError('block job did not finish or reach pivot readiness')

try:
    a=Node('node-a');p=pool(a);v=seed_volume(a,p,'base.qcow2',fmt='qcow2');d=a.conn.defineXML(domxml('volume-worker',v.path(),fmt='qcow2'));c=start_writer(a,d,'block-start')
    boot=c.sh('cat /proc/sys/kernel/random/boot_id');pid=c.sh('cat /run/w.pid');n=progress(c,20)
    first=external(d,'first');progress(c,n+15);second=external(d,'second');c.sh('printf external-generation > /mnt/generation; sync')
    note('external-snapshots','live-overlay-graph',{'active':block_path(d),'snapshot_metadata':d.snapshotListNames(0),'backing_paths':backing_paths(d.XMLDesc(0)),'guest_marker':c.sh('cat /mnt/generation')})
    c.close();a.restart();d=a.conn.lookupByName('volume-worker');c=Console(a,d,'block-adopted')
    note('external-snapshots','graph-and-guest-after-restart',{'active':block_path(d),'boot_preserved':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'marker':c.sh('cat /mnt/generation'),'writer_advanced':progress(c,n+25)>n})
    n=progress(c,1);d.blockPull('vda',0,0);wait_block(d)
    graph=ET.fromstring(d.XMLDesc(0)).find('devices/disk/backingStore')
    note('block-consolidation','pull-flattens-running-layer',{'active':block_path(d),'has_backing':graph is not None and graph.find('source') is not None,'writer_advanced':progress(c,n+10)>n,'marker':c.sh('cat /mnt/generation')})
    target='/state/volumes/pivot.qcow2';n=progress(c,1)
    d.blockCopy('vda','<disk type="file"><driver type="qcow2"/><source file="'+target+'"/></disk>',{},libvirt.VIR_DOMAIN_BLOCK_COPY_TRANSIENT_JOB);ready=wait_block(d,True);d.blockJobAbort('vda',libvirt.VIR_DOMAIN_BLOCK_JOB_ABORT_PIVOT)
    note('block-copy','mirror-pivot-retains-live-service',{'active':block_path(d),'job_finished':not d.blockJobInfo('vda',0),'ready_full':ready['cur']==ready['end'],'pid':c.sh('cat /run/w.pid')==pid,'writer_advanced':progress(c,n+10)>n})
    top=external(d,'commit-top');n=progress(c,1);d.blockCommit('vda',target,None,0,libvirt.VIR_DOMAIN_BLOCK_COMMIT_ACTIVE);wait_block(d,True);d.blockJobAbort('vda',libvirt.VIR_DOMAIN_BLOCK_JOB_ABORT_PIVOT)
    note('block-consolidation','active-commit-pivot',{'active':block_path(d),'job_finished':not d.blockJobInfo('vda',0),'writer_advanced':progress(c,n+10)>n,'marker':c.sh('cat /mnt/generation')})
    old=int(c.sh('cat /sys/class/block/vda/size'));d.blockResize('vda',192*1024,0);end=time.monotonic()+30
    while time.monotonic()<end:
        new=int(c.sh('cat /sys/class/block/vda/size'))
        if new==192*2048:break
        time.sleep(.05)
    c.sh('printf volume-tail-persist | dd of=/dev/vda bs=1 seek=190000000 conv=notrunc 2>/dev/null; sync')
    note('volume-resize','online-capacity-and-tail',{'old_sectors':old,'new_sectors':new,'tail':c.sh('dd if=/dev/vda bs=1 skip=190000000 count=19 2>/dev/null'),'filesystem_integrity':c.sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    cut=hold(c);state=sql_state(c);c.sh('sync');c.close();d.destroy();d.create();c=Console(a,d,'block-cold-boot');c.sh('mkdir -p /mnt && mount /dev/vda /mnt')
    note('volume-resize','cold-reopen-final-volume',{'active':block_path(d),'capacity':int(c.sh('cat /sys/class/block/vda/size')),'tail':c.sh('dd if=/dev/vda bs=1 skip=190000000 count=19 2>/dev/null'),'exact_database':sql_state(c)==state,'marker':c.sh('cat /mnt/generation')})
    c.close();d.destroy();d.undefine();result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
