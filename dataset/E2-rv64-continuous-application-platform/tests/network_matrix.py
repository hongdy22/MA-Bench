from network_common import *

def _xml_has_mac(text,wanted):
    # Compare the parsed semantic MAC value. XML case, escaping and attribute
    # ordering are representational details under the public contract.
    target=wanted.strip().lower()
    root=ET.fromstring(text)
    for interface in root.findall('devices/interface'):
        mac=interface.find('mac')
        if mac is not None and (mac.get('address') or '').strip().lower()==target:
            return True
    return False

def workflow():
    x=Lab(dual=True);a=x.ca;b=x.cb
    note('network-dataplane','guest-device-and-link-discovery',{'two_guests':True,'each_has_two_nics':len(ET.fromstring(x.da.XMLDesc(0)).findall('devices/interface'))==len(ET.fromstring(x.db.XMLDesc(0)).findall('devices/interface'))==2,'ping_a_to_b':ping_ready(a,'10.71.1.2'),'ping_b_to_a':ping_ready(b,'10.71.1.1')})
    server(b,ip='10.71.1.2');spec={};states=[]
    for i,size in enumerate([1,64,1024,4096,16384,65536]):
        cid=100+i;spec[cid]=(size,931+i);s=client(a,'10.71.1.2',cid,count=2,size=size,seed=931+i,name='tcp'+str(i));states.append(s)
    raw,s=ledger(b,spec,label='dataplane');note('network-dataplane','tcp-durable-request-reply',{'payloads_and_sequence':s['valid_full_payload_chain'],'exact_commits':s['commits']==12,'all_reply_digests_match_disk':all(ack_check(a,'tcp'+str(i),s['rows']) for i in range(6)),'all_clients_completed':all(z['completed']==2 and z['finished'] for z in states),'exact_tcp_byte_counts':all(z['tx_bytes']==2*(64+size) and z['rx_bytes']==256 for z,size in zip(states,[1,64,1024,4096,16384,65536]))})
    probes=[probe(a,'10.71.1.2',size=n,name='udp'+str(n)) for n in [1,64,512,1200]]
    note('network-dataplane','udp-content-and-external-ethernet',{'udp':probes,'wire':x.links[0].observations()})
    server(b,ip='10.71.2.2',tcp=7200,udp=7201,name='second',ledger='/mnt/second')
    client(a,'10.71.1.2',201,count=30,size=257,seed=781,name='parallel1',delay=5,background=True);client(a,'10.71.2.2',202,count=30,size=1200,seed=782,name='parallel2',tcp=7200,delay=5,background=True)
    s1=wait_state(a,'parallel1',lambda z:z['finished']);s2=wait_state(a,'parallel2',lambda z:z['finished']);probe(a,'10.71.2.2',port=7201,name='secondudp')
    spec[201]=(257,781);r1,l1=ledger(b,spec,label='parallel-main');r2,l2=ledger(b,{202:(1200,782)},path='/mnt/second',label='parallel-second')
    note('network-topology','two-independent-links-concurrent-flows',{'both_finished':s1['completed']==s2['completed']==30,'main_exact_clients':l1['clients']=={**{str(100+i):2 for i in range(6)},'201':30},'second_exact_clients':l2['clients']=={'202':30},'separate_payloads_valid':l1['valid_full_payload_chain'] and l2['valid_full_payload_chain'],'distinct_ledger_bytes':r1!=r2,'second_wire':x.links[1].observations()})
    configured=link_state(x.da,x.maca[0],'down');before=x.links[0].mark();main=app_state(b)['commits']
    ss=client(a,'10.71.2.2',202,first=31,count=7,size=1200,seed=782,name='isolated',tcp=7200);p=probe(a,'10.71.2.2',port=7201,name='isoudp')
    note('network-topology','one-link-down-other-link-remains-isolated',{'link_config_and_live_down':configured,'other_completed':ss['completed']==7,'blocked_service_unchanged':app_state(b)['commits']==main,'other_datagrams':p,'no_cross_link_frames':x.links[0].observations(since=before,require_udp=False)['only_expected_subnet']})
    link_state(x.da,x.maca[0],'up');x.ca.close();x.cb.close();x.a.restart();x.b.restart();a=x.reopen('a','client-adopted');b=x.reopen('b','server-adopted')
    c1=client(a,'10.71.1.2',201,first=31,count=3,size=257,seed=781,name='persist1');c2=client(a,'10.71.2.2',202,first=38,count=3,size=1200,seed=782,name='persist2',tcp=7200)
    note('network-topology','persistent-endpoints-after-daemon-restart',{'both_links_continue':c1['completed']==c2['completed']==3,'same_main_mac':_xml_has_mac(x.da.XMLDesc(0),x.maca[0]),'same_second_mac':_xml_has_mac(x.da.XMLDesc(0),x.maca[1]),'main_wire':x.links[0].observations(),'second_wire':x.links[1].observations()})
    return x
execute(workflow)
