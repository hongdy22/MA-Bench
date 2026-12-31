from product_common import *

try:
    a=Node('node-a');p=pool(a)
    va=volume(p,'alpha.raw',8*1024**2);vb=volume(p,'beta.raw',8*1024**2)
    payload=hashlib.shake_256(b'managed-volume-ranges').digest(256*1024+37)
    upload(a,va,payload,4096);actual=download(a,va,len(payload),4096)
    note('volume-streams','offset-range',{'bytes':len(actual),'sha256':hashlib.sha256(actual).hexdigest()});assert actual==payload
    upload(a,vb,payload[::-1],1048576)
    sessions=[libvirt.open(a.uri) for _ in range(3)];CONNS.extend(sessions)
    def client_job(i):
        c=sessions[i];q=c.storagePoolLookupByName('volumes');v=q.storageVolLookupByName('alpha.raw' if i%2==0 else 'beta.raw');offset=4096 if i%2==0 else 1048576
        st=c.newStream(0);v.download(st,offset,len(payload),0);out=[];st.recvAll(lambda unused,b,ctx:out.append(b),None);st.finish();return hashlib.sha256(b''.join(out)).hexdigest()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:values=list(executor.map(client_job,range(3)))
    note('concurrent-clients','independent-streams',values);assert values==[hashlib.sha256(payload).hexdigest(),hashlib.sha256(payload[::-1]).hexdigest(),hashlib.sha256(payload).hexdigest()]
    upload(a,va,b'changed-source',4096)
    va.resize(12*1024**2,0);note('volume-provisioning','resize-and-preserve',{'capacity':va.info()[1],'preserved':download(a,va,14,4096).decode(),'tail':hashlib.sha256(download(a,va,4096,11*1024**2)).hexdigest()})
    removable=volume(p,'removable.raw',8*1024**2);removed=removable.name();removable.delete(0)
    note('volume-provisioning','delete-and-enumerate',{'volumes':sorted(x.name() for x in p.listAllVolumes(0)),'missing':attempt(lambda:p.storageVolLookupByName(removed).name())})
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
