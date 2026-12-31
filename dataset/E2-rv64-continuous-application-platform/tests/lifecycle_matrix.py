from product_common import *

try:
    a=Node('node-a');p=pool(a);p.setAutostart(1)
    names=['cedar','maple','pine'];ds={};cs={};boots={};pids={};counts={};events_seen=[]
    listener=libvirt.open(a.uri);CONNS.append(listener)
    listener.domainEventRegisterAny(None,libvirt.VIR_DOMAIN_EVENT_ID_LIFECYCLE,lambda conn,dom,event,detail,opaque:events_seen.append((dom.name(),event,detail)),None)
    for i,name in enumerate(names):
        v=seed_volume(a,p,name+'.raw');text=domxml(name,v.path(),cpus=[1,2,4][i]);d=a.conn.defineXML(text);ds[name]=d
    def launch(name):
        c=start_writer(a,ds[name],name+'-initial');c.sh('printf '+name+' > /mnt/identity; sync');return c
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        for name,c in zip(names,executor.map(launch,names)):cs[name]=c
    for name in names:
        c=cs[name];boots[name]=c.sh('cat /proc/sys/kernel/random/boot_id');pids[name]=c.sh('cat /run/w.pid');counts[name]=progress(c,20)
    note('multi-vm-continuity','parallel-guests',[(name,cs[name].sh('cat /mnt/identity'),int(cs[name].sh("grep -c '^processor' /proc/cpuinfo"))) for name in names])
    red=ds['cedar'];red.suspend();note('domain-lifecycle','paused',red.state()[0]);red.resume();note('domain-lifecycle','resumed',red.state()[0])
    ds['maple'].setMetadata(libvirt.VIR_DOMAIN_METADATA_TITLE,'after-next-start',None,None,libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    ds['maple'].setVcpusFlags(1,libvirt.VIR_DOMAIN_AFFECT_CONFIG)
    note('domain-configuration','live-and-saved-differ',{'live':domain_view(ds['maple'].XMLDesc(0))['vcpu'],'saved':domain_view(ds['maple'].XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))['vcpu'],'guest':int(cs['maple'].sh("grep -c '^processor' /proc/cpuinfo")),'live_title':domain_view(ds['maple'].XMLDesc(0))['title'],'saved_title':domain_view(ds['maple'].XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))['title']})
    for c in cs.values():c.close()
    before_restart={name:ds[name].UUIDString() for name in names};a.restart()
    for name in names:
        ds[name]=a.conn.lookupByName(name);cs[name]=Console(a,ds[name],name+'-adopted')
    note('daemon-reconciliation','all-live-reacquired',[(name,ds[name].UUIDString()==before_restart[name],ds[name].isActive(),ds[name].isPersistent(),cs[name].sh('cat /proc/sys/kernel/random/boot_id')==boots[name],cs[name].sh('cat /run/w.pid')==pids[name],progress(cs[name],counts[name]+15)>counts[name]) for name in names])
    before_other={name:progress(cs[name],1) for name in ['cedar','pine']};green_before=progress(cs['maple'],1);cs['maple'].close();ds['maple'].destroy();ds['maple'].setAutostart(1)
    note('multi-vm-continuity','one-domain-loss-isolated',[(name,progress(cs[name],before_other[name]+10)>before_other[name],cs[name].sh('cat /mnt/identity')) for name in ['cedar','pine']])
    for name in ['cedar','pine']:cs[name].close()
    a.restart();ds={name:a.conn.lookupByName(name) for name in names}
    note('autostart-recovery','daemon-restart-is-not-node-boot',{'inactive_selected_domain':not ds['maple'].isActive(),'autostart':ds['maple'].autostart()})
    ds['maple'].create();cs={name:Console(a,ds[name],name+'-reopened') for name in names}
    cs['maple'].sh('mkdir -p /mnt && mount /dev/vda /mnt');note('domain-configuration','saved-config-takes-effect',{'guest_vcpus':int(cs['maple'].sh("grep -c '^processor' /proc/cpuinfo")),'title':domain_view(ds['maple'].XMLDesc(0))['title'],'identity':cs['maple'].sh('cat /mnt/identity')})
    recovered=cs['maple'].sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'SELECT max(n) FROM journal; PRAGMA integrity_check;'").splitlines();note('domain-lifecycle','restart-durable-content',{'acknowledged_rows_survived':int(recovered[0])>=green_before,'integrity':recovered[1]})
    red=ds['cedar'];cut=hold(cs['cedar']);red_sql=sql_state(cs['cedar']);cs['cedar'].sh('printf memory-marker > /run/marker');cs['cedar'].close();red.managedSave(0)
    note('managed-save','inactive-with-saved-state',{'active':red.isActive(),'saved':red.hasManagedSaveImage(0)})
    for name in ['maple','pine']:cs[name].close()
    a.restart();red=a.conn.lookupByName('cedar');note('managed-save','saved-image-reloaded',{'active':red.isActive(),'saved':red.hasManagedSaveImage(0)});red.create();cs['cedar']=Console(a,red,'cedar-restored')
    note('managed-save','runtime-and-storage-restored',{'boot':cs['cedar'].sh('cat /proc/sys/kernel/random/boot_id')==boots['cedar'],'pid':cs['cedar'].sh('cat /run/w.pid')==pids['cedar'],'ram':cs['cedar'].sh('cat /run/marker'),'database':sql_state(cs['cedar'])==red_sql,'saved_image_consumed':not red.hasManagedSaveImage(0)})
    cs['cedar'].sh('rm /run/w.hold');note('managed-save','writer-resumes',progress(cs['cedar'],cut+15)>cut)
    note('daemon-reconciliation','inactive-and-active-definitions',sorted((d.name(),d.isActive(),d.isPersistent()) for d in a.conn.listAllDomains(0)))
    # Reconnect a listener after the earlier management restarts and observe fresh transitions.
    listener=libvirt.open(a.uri);CONNS.append(listener);fresh=[]
    listener.domainEventRegisterAny(None,libvirt.VIR_DOMAIN_EVENT_ID_LIFECYCLE,lambda conn,dom,event,detail,opaque:fresh.append((dom.name(),event,detail)),None)
    red.suspend();red.resume();end=time.monotonic()+30
    while len(fresh)<2 and time.monotonic()<end:time.sleep(.02)
    note('event-delivery','resubscribed-ordered-events',fresh[:2]);assert [x[1] for x in fresh[:2]]==[libvirt.VIR_DOMAIN_EVENT_SUSPENDED,libvirt.VIR_DOMAIN_EVENT_RESUMED]
    cs['maple']=Console(a,a.conn.lookupByName('maple'),'maple-before-cold')
    before_cold=cs['maple'].sh('cat /proc/sys/kernel/random/boot_id')
    for c in cs.values():c.close()
    a.cold_boot();ds={name:a.conn.lookupByName(name) for name in names}
    cs['maple']=Console(a,ds['maple'],'maple-node-boot');cs['maple'].sh('mkdir -p /mnt && mount /dev/vda /mnt')
    note('autostart-recovery','node-boot-selects-persistent-autostart',{'active':sorted((name,d.isActive()) for name,d in ds.items()),'boot_changed':cs['maple'].sh('cat /proc/sys/kernel/random/boot_id')!=before_cold,'identity':cs['maple'].sh('cat /mnt/identity'),'integrity':cs['maple'].sh("/apps/sqlite3 -cmd '.timeout 30000' /mnt/data.db 'PRAGMA integrity_check;'")})
    cs['maple'].close()
    for d in a.conn.listAllDomains(0):
        if d.isActive():d.destroy()
        d.undefineFlags(libvirt.VIR_DOMAIN_UNDEFINE_MANAGED_SAVE)
    note('domain-lifecycle','all-stopped-and-undefined',[x.name() for x in a.conn.listAllDomains(0)])
    result={'passed':True,'observations':OBS,'initial_events':events_seen}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
