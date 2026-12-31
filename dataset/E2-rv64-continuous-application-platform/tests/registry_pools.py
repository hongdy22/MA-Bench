from product_common import *

try:
    a=Node('node-a');p=pool(a);p.setAutostart(1)
    note('pool-lifecycle','active-persistent-autostart',[p.isActive(),p.isPersistent(),p.autostart(),sorted(x.name() for x in a.conn.listAllStoragePools(0))])
    a.restart();p=a.conn.storagePoolLookupByName('volumes')
    note('pool-lifecycle','restart-reopen',{'active':p.isActive(),'autostart':p.autostart(),'volumes':sorted(x.name() for x in p.listAllVolumes(0))})
    p.destroy();note('pool-lifecycle','inactive-definition',[p.isActive(),p.isPersistent()])
    p.undefine();note('pool-lifecycle','undefined',sorted(x.name() for x in a.conn.listAllStoragePools(0)))
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
