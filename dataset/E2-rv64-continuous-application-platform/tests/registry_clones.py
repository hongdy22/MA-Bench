from product_common import *

try:
    a=Node('node-a');p=pool(a);va=volume(p,'alpha.raw',8*1024**2)
    payload=hashlib.shake_256(b'managed-volume-ranges').digest(256*1024+37)
    upload(a,va,payload,4096)
    clone=p.createXMLFrom('<volume><name>clone.raw</name><capacity>8388608</capacity><target><format type="raw"/></target></volume>',va,0)
    note('volume-clones','initial-content',hashlib.sha256(download(a,clone,len(payload),4096)).hexdigest())
    upload(a,va,b'changed-source',4096);note('volume-clones','independent-after-source-write',hashlib.sha256(download(a,clone,len(payload),4096)).hexdigest());assert download(a,clone,len(payload),4096)==payload
    result={'passed':True,'observations':OBS}
except BaseException as e:result={'passed':False,'observations':OBS,'error':repr(e),'traceback':traceback.format_exc()}
finally:finish(result)
raise SystemExit(0 if result['passed'] else 1)
