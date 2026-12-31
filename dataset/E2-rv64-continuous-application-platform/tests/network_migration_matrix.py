from network_common import *
def migration_params(port,destxml,bandwidth=0):
    return {libvirt.VIR_MIGRATE_PARAM_URI:'tcp:127.0.0.1:'+str(port),libvirt.VIR_MIGRATE_PARAM_LISTEN_ADDRESS:'127.0.0.1',libvirt.VIR_MIGRATE_PARAM_DISKS_PORT:port+1,libvirt.VIR_MIGRATE_PARAM_BANDWIDTH:bandwidth,libvirt.VIR_MIGRATE_PARAM_DEST_XML:destxml}

def destination_xml(dom,port):
    tree=ET.fromstring(dom.XMLDesc(libvirt.VIR_DOMAIN_XML_MIGRATABLE));tree.find('devices/interface/source/local').set('port',str(port));return ET.tostring(tree,encoding='unicode')

def workflow():
    x=Lab();a=x.ca;b=x.cb;server(b);sent=sentinel(x);dest=volume(x.pa,'server.raw');sid=identity(b);uid=x.db.UUIDString()
    client(a,'10.71.1.2',701,count=10000,size=257,seed=571,delay=25,background=True,deadline=900);wait_state(a,'client',lambda z:z['completed']>=8);cut=hold_client(a);original,s=ledger(b,{701:(257,571)},label='migration-original');b.sh('printf migration-service-memory > /run/migration-marker')
    note('network-migration','active-service-has-independent-destination-storage',{'source_payload_valid':s['valid_full_payload_chain'],'acknowledged_sequence':s['clients']=={'701':cut},'same_logical_volume_path':x.vb.path()==dest.path(),'different_backing_inode':(x.a.root/'state/volumes/server.raw').stat().st_ino!=(x.b.root/'state/volumes/server.raw').stat().st_ino,'client_and_server_running':bool(x.da.isActive() and x.db.isActive())})
    flags=libvirt.VIR_MIGRATE_LIVE|libvirt.VIR_MIGRATE_PERSIST_DEST|libvirt.VIR_MIGRATE_UNDEFINE_SOURCE|libvirt.VIR_MIGRATE_NON_SHARED_DISK
    text=destination_xml(x.db,55222);otherbefore=app_state(sent['ca'],'sentinel')['completed'];release_client(a);before_wire=x.links[0].mark();x.links[0].authorize(1,55222);b.close();d=x.db.migrate3(x.a.conn,migration_params(56102,text),flags);x.links[0].move(1,55222);b=Console(x.a,d,'server-migrated');x.consoles.append(b);after=wait_state(a,'client',lambda z:z['completed']>=cut+8);hold_client(a);migrated,s=ledger(b,{701:(257,571)},label='migration-destination');otherafter=wait_state(sent['ca'],'sentinel',lambda z:z['completed']>=otherbefore+8);probe(a,'10.71.1.2',name='migration-udp')
    note('network-migration','live-nonshared-move-reconnects-application',{'identity':same_identity(b,sid),'same_uuid':d.UUIDString()==uid,'ram_marker':b.sh('cat /run/migration-marker')=='migration-service-memory','disk_prefix_kept':migrated.startswith(original),'full_payloads_valid':s['valid_full_payload_chain'],'reply_matches_migrated_disk':ack_check(a,'client',s['rows']),'client_progress':after['completed']>cut,'independent_guests_progress':otherafter['completed']>otherbefore,'destination_endpoint_sent_real_frames':x.links[0].source_frames[55222]>0,'external_network':x.links[0].observations(since=before_wire)})
    note('network-migration','source-loses-owner-and-destination-definition-persists',{'source_definition_absent':not any(q.UUIDString()==uid for q in x.b.conn.listAllDomains(0)),'destination_active_persistent':bool(d.isActive() and d.isPersistent()),'destination_network_endpoint':ET.fromstring(d.XMLDesc(0)).find('devices/interface/source/local').get('port')=='55222'})
    for c in [a,b,sent['ca'],sent['cb']]:c.close()
    x.a.restart();x.b.restart();a=x.reopen('a','client-migration-adopted');d=x.a.conn.lookupByUUIDString(uid);b=Console(x.a,d,'server-migration-adopted');x.consoles.append(b);reopen_sentinel(x,sent);before=app_state(a,'client')['completed'];release_client(a);wait_state(a,'client',lambda z:z['completed']>=before+8);n=hold_client(a);adopted,last=ledger(b,{701:(257,571)},label='migration-adopted')
    note('network-migration','destination-adopts-live-network-service-after-restart',{'identity':same_identity(b,sid),'destination_stays_owner':bool(d.isActive() and d.isPersistent()),'source_stays_absent':not any(q.UUIDString()==uid for q in x.b.conn.listAllDomains(0)),'verified_data_prefix':adopted.startswith(migrated),'payloads_valid':last['valid_full_payload_chain'],'sequence_continues':last['clients']['701']>s['clients']['701'],'wire':x.links[0].observations()})
    # The cancellation mechanism is exercised only after ordinary transfer and
    # adoption have already produced their independent observations.
    text=destination_xml(d,55232);x.links[0].authorize(1,55232);release_client(a);b.close();executor=concurrent.futures.ThreadPoolExecutor(max_workers=1);future=executor.submit(d.migrate3,x.b.conn,migration_params(56104,text,1),flags)
    other=libvirt.open(x.a.uri);CONNS.append(other);control=other.lookupByUUIDString(uid);end=time.monotonic()+120;seen=[]
    while time.monotonic()<end:
        ji=control.jobInfo();seen.append(ji)
        if ji[0] in [libvirt.VIR_DOMAIN_JOB_BOUNDED,libvirt.VIR_DOMAIN_JOB_UNBOUNDED]:break
        if future.done():raise RuntimeError('network migration finished before cancellation observation')
        time.sleep(.02)
    else:raise RuntimeError('network migration job absent')
    control.abortJob();cancelled=attempt(lambda:future.result(timeout=120));executor.shutdown();TRANS.append({'migration_cancel_observations':seen,'result':cancelled});d=x.a.conn.lookupByUUIDString(uid);b=Console(x.a,d,'server-return-cancelled');x.consoles.append(b);wait_state(a,'client',lambda z:z['completed']>=n+8);hold_client(a);after_cancel,s=ledger(b,{701:(257,571)},label='migration-return-cancelled')
    note('network-migration','cancelled-transfer-retains-serving-source',{'operation_cancelled':'error_code' in cancelled,'source_active_and_persistent':bool(d.isActive() and d.isPersistent()),'destination_not_owner':not any(q.UUIDString()==uid and q.isActive() for q in x.b.conn.listAllDomains(0)),'identity':same_identity(b,sid),'ram_marker':b.sh('cat /run/migration-marker')=='migration-service-memory','durable_prefix_kept':after_cancel.startswith(adopted),'continued_sequence':s['clients']['701']>n,'payloads_valid':s['valid_full_payload_chain'],'actual_replies_match_disk':ack_check(a,'client',s['rows'])})
    return x
execute(workflow)
