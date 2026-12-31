from network_common import *

def backup_export(node,p,dom,name,checkpoint,incremental=None):
    target='/state/volumes/'+name+'.qcow2';xml='<domainbackup mode="push">'+('<incremental>'+incremental+'</incremental>' if incremental else '')+'<disks><disk name="vda" type="file" backup="yes"><driver type="qcow2"/><target file="'+target+'"/></disk></disks></domainbackup>'
    cp='<domaincheckpoint><name>'+checkpoint+'</name><disks><disk name="vda" checkpoint="bitmap"/></disks></domaincheckpoint>';dom.backupBegin(xml,cp,0);end=time.monotonic()+120
    while time.monotonic()<end:
        if dom.jobInfo()[0]==libvirt.VIR_DOMAIN_JOB_NONE:break
        time.sleep(.05)
    else:raise RuntimeError('application backup did not complete')
    p.refresh(0);v=p.storageVolLookupByName(name+'.qcow2');st=node.conn.newStream(0);v.download(st,0,0,0);parts=[];total=0
    def receiver(unused,data,ctx):
        nonlocal total
        total+=len(data)
        if total>256*1024**2:raise RuntimeError('application backup export too large')
        parts.append(data)
    st.recvAll(receiver,None);st.finish();raw=b''.join(parts);(ROOT/(name+'-export.qcow2')).write_bytes(raw);return raw

def workflow():
    x=Lab(fmt='qcow2');a=x.ca;b=x.cb;server(b);client(a,'10.71.1.2',501,count=8,size=509,seed=651);first,ls1=ledger(b,{501:(509,651)},label='backup-full-cut');sid=identity(b)
    full=backup_export(x.b,x.pb,x.db,'application-full','application-first')
    note('network-backup-recovery','full-application-cut-exported',{'full_payload_valid':ls1['valid_full_payload_chain'],'acknowledged_cut':ls1['clients']=={'501':8},'export_qcow':full[:4]==b'QFI\xfb'})
    inc=None;second=None
    try:
        client(a,'10.71.1.2',501,first=9,count=5,size=509,seed=651,name='incremental-traffic');second,ls2=ledger(b,{501:(509,651)},label='backup-incremental-cut');inc=backup_export(x.b,x.pb,x.db,'application-incremental','application-second','application-first')
        note('network-backup-recovery','incremental-application-cut-exported',{'payload_valid':ls2['valid_full_payload_chain'],'acknowledged_cut':ls2['clients']=={'501':13},'later_prefix_extends':second.startswith(first) and len(second)>len(first),'export_qcow':inc[:4]==b'QFI\xfb','parent_is_first_cut':x.db.checkpointLookupByName('application-second',0).getParent(0).getName()=='application-first'})
    except libvirt.libvirtError as exc:
        TRANS.append({'incremental_backup_error':{'code':exc.get_error_code(),'domain':exc.get_error_domain()},'full_export_retained':True})
    b.close()
    for cp in sorted(x.db.listAllCheckpoints(0),key=lambda z:z.getName(),reverse=True):cp.delete(0)
    x.db.destroy();x.db.undefine();x.pb.refresh(0)
    for name in x.pb.listVolumes():x.pb.storageVolLookupByName(name).delete(0)
    x.b.restart();x.pb=x.b.conn.storagePoolLookupByName('volumes')
    note('network-backup-recovery','source-domain-and-original-volumes-are-removed',{'source_domains_empty':len(x.b.conn.listAllDomains(0))==0,'source_volumes_empty':x.pb.listVolumes()==[],'client_still_running':bool(x.da.isActive())})
    fullv=volume(x.pa,'restore-full.qcow2',fmt='qcow2');upload(x.a,fullv,full)
    restorations=[('full',fullv,first,8,601,661)]
    if inc is not None:
        base=volume(x.pa,'restore-base.qcow2',fmt='qcow2');upload(x.a,base,full);incfile=ROOT/'application-incremental-restore.qcow2';incfile.write_bytes(inc);host(['qemu-img','rebase','-u','-f','qcow2','-F','qcow2','-b','/state/volumes/restore-base.qcow2',str(incfile)]);iv=volume(x.pa,'restore-incremental.qcow2',fmt='qcow2');upload(x.a,iv,incfile.read_bytes());restorations.append(('incremental',iv,second,13,602,662))
    for label,v,wanted,original_count,cid,seed in restorations:
        port=55222 if label=='full' else 55224;x.links[0].move(1,port);d=x.a.conn.defineXML(network_xml('restore-'+label,v.path(),[(x.macb[0],port,55200)],fmt='qcow2'));d.create();c=Console(x.a,d,'restore-'+label);x.consoles.append(c);configure(c,[('10.71.1.2',x.macb[0])]);c.sh('mkdir -p /mnt; mount /dev/vda /mnt');got=ledger_bytes(c);server(c);nid=identity(c);client(a,'10.71.1.2',cid,count=7,size=1025,seed=seed,name='restore-client-'+label);new,state=ledger(c,{501:(509,651),cid:(1025,seed)},label='restored-'+label+'-continued');udp=probe(a,'10.71.1.2',name='restore-udp-'+label)
        note('network-backup-recovery',label+'-export-cold-restores-and-serves',{'exact_protection_point_bytes':got==wanted,'new_guest_boot':nid['boot']!=sid['boot'],'new_process_ram_nonce':nid['ram_nonce']!=sid['ram_nonce'],'continued_payloads_valid':state['valid_full_payload_chain'],'original_prefix_retained':new.startswith(wanted),'exact_client_sequences':state['clients']=={'501':original_count,str(cid):7},'reply_matches_recovered_disk':ack_check(a,'restore-client-'+label,state['rows']),'actual_udp':udp,'source_still_absent':len(x.b.conn.listAllDomains(0))==0,'wire':x.links[0].observations()})
        c.close();d.destroy();d.undefine()
    return x
execute(workflow)
