from product_common import *

try:
    a=Node('node-a')
    names=['red','green','blue'];doms=[]
    for i,name in enumerate(names):
        uid=str(uuid.uuid5(uuid.NAMESPACE_URL,'managed-domain/'+name))
        text=domxml(name,'/state/volumes/application.raw',memory=[128,256,512][i],cpus=[1,2,4][i]).replace('<name>'+name+'</name>','<name>'+name+'</name><uuid>'+uid+'</uuid>')
        doms.append(a.conn.defineXML(text))
    note('domain-registry','durable-identities',sorted((d.name(),d.UUIDString(),d.isPersistent(),d.isActive()) for d in a.conn.listAllDomains(0)))
    d=doms[0]
    view=domain_view(d.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE));note('domain-configuration','defined-profile',view)
    d.rename('red-renamed',0);note('domain-registry','rename-retains-uuid',{'name':a.conn.lookupByUUIDString(d.UUIDString()).name(),'old':attempt(lambda:a.conn.lookupByName('red').name())})
    a.restart()
    note('domain-registry','restart-list',sorted((d.name(),d.UUIDString(),d.isPersistent(),d.isActive()) for d in a.conn.listAllDomains(0)))
    d=a.conn.lookupByName('red-renamed')
    d.undefine();note('domain-registry','undefine-only-selected',sorted(d.name() for d in a.conn.listAllDomains(0)))
    for d in a.conn.listAllDomains(0):d.undefine()
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
