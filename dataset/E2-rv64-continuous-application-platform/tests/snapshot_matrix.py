from product_common import *

try:
    a=Node('node-a');p=pool(a);v=seed_volume(a,p,'system.qcow2',fmt='qcow2')
    d=a.conn.defineXML(domxml('history',v.path(),fmt='qcow2',cpus=4));c=start_writer(a,d,'history-initial')
    boot=c.sh('cat /proc/sys/kernel/random/boot_id');pid=c.sh('cat /run/w.pid')
    first=hold(c);first_sql=sql_state(c);c.sh('printf first-version > /run/version');c.close()
    s1=d.snapshotCreateXML('<domainsnapshot><name>first</name><description>committed base</description><memory snapshot="internal"/><disks><disk name="vda" snapshot="internal"/></disks></domainsnapshot>',0)
    note('internal-snapshots','first-state',{'current':d.snapshotCurrent(0).getName(),'names':sorted(d.snapshotListNames(0)),'memory':ET.fromstring(s1.getXMLDesc(0)).find('memory').get('snapshot')})
    c=Console(a,d,'history-after-first');c.sh('rm /run/w.hold');progress(c,first+20);second=hold(c);second_sql=sql_state(c);c.sh('printf second-version > /run/version');c.close()
    s2=d.snapshotCreateXML('<domainsnapshot><name>second</name><memory snapshot="internal"/><disks><disk name="vda" snapshot="internal"/></disks></domainsnapshot>',0)
    note('snapshot-tree','parent-and-current',{'names':sorted(d.snapshotListNames(0)),'children':sorted(s1.listChildrenNames(0)),'parent':s2.getParent(0).getName(),'current':d.snapshotCurrent(0).getName()})
    a.restart();d=a.conn.lookupByName('history');s1=d.snapshotLookupByName('first',0);s2=d.snapshotLookupByName('second',0)
    note('snapshot-tree','metadata-after-service-restart',{'names':sorted(d.snapshotListNames(0)),'children':sorted(s1.listChildrenNames(0)),'parent':s2.getParent(0).getName(),'current':d.snapshotCurrent(0).getName()})
    d.revertToSnapshot(s1,libvirt.VIR_DOMAIN_SNAPSHOT_REVERT_RUNNING);c=Console(a,d,'history-reverted-first')
    note('internal-snapshots','base-runtime-and-disk-restored',{'boot':c.sh('cat /proc/sys/kernel/random/boot_id')==boot,'pid':c.sh('cat /run/w.pid')==pid,'ram':c.sh('cat /run/version'),'exact_sql':sql_state(c)==first_sql,'held':int(c.sh('cat /run/w.held'))==first,'second_was_newer':second>first})
    c.sh('rm /run/w.hold');note('internal-snapshots','restored-writer-continues',progress(c,first+12)>first);hold(c);c.close()
    d.revertToSnapshot(s2,libvirt.VIR_DOMAIN_SNAPSHOT_REVERT_RUNNING);c=Console(a,d,'history-reverted-second')
    note('internal-snapshots','child-restores-independent-version',{'ram':c.sh('cat /run/version'),'exact_sql':sql_state(c)==second_sql,'held':int(c.sh('cat /run/w.held'))==second})
    c.close();s2.delete(0);note('snapshot-tree','delete-child-preserves-parent',{'names':sorted(d.snapshotListNames(0)),'children':s1.listChildrenNames(0)})
    d.destroy();s1.delete(0);d.undefine();p=a.conn.storagePoolLookupByName('volumes');p.refresh(0);v=p.storageVolLookupByName('system.qcow2');note('snapshot-tree','domain-detach-preserves-volume',{'domains':a.conn.listAllDomains(0)==[],'volume_capacity':v.info()[1]})
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
