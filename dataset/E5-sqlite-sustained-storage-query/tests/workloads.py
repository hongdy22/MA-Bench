"""Application lifecycles over real SQLite APIs/files. All expected values come from official runs."""
import hashlib,json,os,pathlib,shutil,signal,stat,time
from host import Connection,Failure,Infrastructure,execute,prefix,write

def canonical(v):
 if isinstance(v,dict):return {k:canonical(x) for k,x in v.items() if k!='columns'}
 if isinstance(v,list):return [canonical(x) for x in v]
 return v

def digest(v):return hashlib.sha256(json.dumps(canonical(v),sort_keys=True,separators=(',',':')).encode()).hexdigest()

class Service:
 def __init__(self,case,artifacts,truth,root,logs,uid):
  self.case=case;self.artifacts=artifacts;self.truth=truth;self.root=pathlib.Path(root);self.logs=pathlib.Path(logs);self.uid=uid;self.peer_uid=2002 if uid==2002 else 2003
  self.arch=case['arch'];self.n=case['rows'];self.seed=case['seed'];self.obs=[];self.live=[];self.seq=0;self.tables={};self.results=[]
  self.root.mkdir(parents=True);os.chown(self.root,uid,uid);self.root.chmod(0o700 if uid==2002 else 0o777);self.logs.mkdir(parents=True)
 def permit(self):
  for p in self.root.iterdir():
   if p.is_symlink():raise Failure('application file is a symlink')
   if p.is_file():
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
     if not stat.S_ISREG(os.fstat(fd).st_mode):raise Failure('nonregular application file')
     os.fchmod(fd,0o666)
    finally:os.close(fd)
 def connect(self,file='main.db',foreign=False,old=False,arch=None,flags=6):
  self.permit();arch=arch or self.arch
  lib=self.truth[('3450300' if old else '3460100',arch)]['library'] if foreign else self.artifacts.get(arch,{}).get('library')
  if not lib:raise Failure('missing library '+arch)
  self.seq+=1;c=Connection(lib,arch,self.root,self.peer_uid if foreign else self.uid,self.logs/f'process-{self.seq:04d}',file,flags);self.live.append(c);return c
 def close(self,c):
  try:c.close()
  finally:
   if c in self.live:self.live.remove(c)
 def crash(self,c):c.stop(crash=True);self.live.remove(c)
 def cleanup(self):
  for c in self.live:c.stop(crash=True)
  self.live=[]
 def close_all(self):
  for c in self.live[:]:self.close(c)
 def observe(self,v):self.obs.append(canonical(v));return v
 def sql(self,c,q):return self.observe(c.sql(q))
 def batch(self,c,q,n=None,span=None,chunk=0,seed=None):return self.observe(c.batch(q,n or 2048,self.seed if seed is None else seed,span or self.n,chunk))
 def command(self,c,line,key=None,code=0):return self.observe(c.cmd(line,key,code))
 def setup(self,c,wal=False):c.sql('PRAGMA synchronous=FULL; PRAGMA cache_size=-8192; PRAGMA busy_timeout=0');self.sql(c,'PRAGMA journal_mode='+('WAL' if wal else 'DELETE'))
 def run_external(self,argv,uid=None,input=b''):
  self.seq+=1;rec=execute(argv,self.root,uid or self.uid,self.logs/f'external-{self.seq:04d}',input=input)
  if rec['exit'] or rec['timeout']:raise Failure('native utility failed '+str(rec))
  return (self.logs/f'external-{self.seq:04d}'/'stdout').read_bytes()
 def cli(self,file,script,foreign=False):
  source=self.truth[('3460100',self.arch)] if foreign else self.artifacts.get(self.arch,{})
  if 'cli' not in source:raise Failure('missing CLI')
  self.permit();return self.run_external(prefix(self.arch)+[source['cli'],file],self.peer_uid if foreign else self.uid,script.encode())
 def copy(self,source,dest):
  self.permit()
  for name in [source,dest]:
   p=self.root/name
   if p.is_symlink():raise Failure('unsafe copy path')
  shutil.copyfile(self.root/source,self.root/dest);os.chmod(self.root/dest,0o666)
 def backup(self,c,dest):
  self.command(c,'A '+dest.encode().hex(),'backup_start');self.command(c,'H -1','backup_step',101);self.command(c,'J','backup_finish')
 def extension(self,c):self.command(c,'V '+('/opt/service-extension-'+self.arch+'.so').encode().hex(),'extension')
 def snapshot(self):
  result=[]
  for file,tables in sorted(self.tables.items()):
   c=self.connect(file,foreign=True,flags=1)
   for table,key in tables:
    r=c.sql('SELECT * FROM '+table+' ORDER BY '+key);result.append({'file':file,'table':table,'rows_sha256':digest(r),'rows':sum(len(s['rows']) for s in r['statements'])})
   r=c.sql('PRAGMA integrity_check');result.append({'file':file,'integrity':canonical(r)})
   self.close(c)
  return result
 def seed_item(self,foreign=False):
  c=self.connect(foreign=foreign);self.setup(c)
  self.sql(c,'CREATE TABLE item(id INTEGER PRIMARY KEY,label TEXT,amount INTEGER,body BLOB); CREATE INDEX amount_index ON item(amount,id)')
  self.batch(c,"INSERT INTO item VALUES(?2+1,printf('item-%08d',?2+1),(?2*37)%100003,CAST(printf('%0128d',?1) AS BLOB))",self.n,chunk=1024)
  self.tables={'main.db':[('item','id')]};self.close(c)
 def resume_rbu(self,vacuum=False):
  outputs=[]
  for budget in [7,29,-1]:
   c=self.connect(':memory:');r=c.cmd(f'R {int(vacuum)} {budget}');self.close(c)
   if r.get('rbu') not in (0,101) or r.get('close') not in (0,101):raise Failure('RBU failed '+str(r))
   outputs.append(r)
   # Reader access is required while the operation is paused. The engine may
   # legally complete more work per step, so intermediate rows are not fixed.
   peer=self.connect(foreign=True,flags=1);peer.sql('SELECT count(*),sum(amount) FROM item');self.close(peer)
   if r['rbu']==101:break
  if outputs[-1]['rbu']!=101:raise Failure('RBU did not finish')
  self.observe({'maintenance_complete':True})

 def ledger(self,stage):
  if stage==0:
   c=self.connect();self.setup(c,True)
   self.sql(c,'CREATE TABLE account(id INTEGER PRIMARY KEY,tenant INTEGER,balance INTEGER,revision INTEGER,payload TEXT); CREATE INDEX tenant_balance ON account(tenant,balance,id)')
   self.batch(c,"INSERT INTO account VALUES(?2+1,(?2+1)%97,10000,0,printf('%0128d',?1))",self.n,chunk=1024);self.tables={'main.db':[('account','id')]}
  elif stage==1:
   c=self.connect();self.batch(c,'SELECT id,balance,payload FROM account WHERE tenant=?1%97 AND balance>=10000 ORDER BY balance,id LIMIT 8',4096)
  elif stage==2:
   w=self.connect();r=self.connect();self.sql(r,'BEGIN; SELECT sum(balance),sum(revision) FROM account')
   w.batch('UPDATE account SET balance=balance+(?2%17)-8,revision=revision+1 WHERE id=?1 RETURNING id,balance',2048,self.seed,self.n,1,begin=True)
   self.sql(r,'SELECT sum(balance),sum(revision) FROM account')
   out=w.receive();w.check_batch(out,2048);self.observe(out)
   self.sql(r,'SELECT sum(balance),sum(revision) FROM account; COMMIT; SELECT sum(balance),sum(revision) FROM account');self.close(r)
  elif stage==3:
   c=self.connect();self.sql(c,'ALTER TABLE account RENAME COLUMN revision TO rev; ALTER TABLE account ADD COLUMN risk INTEGER NOT NULL DEFAULT 0; CREATE VIEW tenant_total AS SELECT tenant,sum(balance) AS total FROM account GROUP BY tenant; CREATE TABLE audit(id INTEGER PRIMARY KEY,n INTEGER); INSERT INTO audit VALUES(1,0); CREATE TRIGGER changed AFTER UPDATE ON account BEGIN UPDATE audit SET n=n+1 WHERE id=1; END')
   self.batch(c,'UPDATE account SET risk=(?2%5),rev=rev+1 WHERE id=?1 RETURNING id,risk',1024,chunk=16);self.sql(c,'SELECT * FROM tenant_total ORDER BY tenant');self.tables['main.db'].append(('audit','id'))
  elif stage==4:
   c=self.connect();self.sql(c,'BEGIN; UPDATE account SET balance=balance+13 WHERE id=1; COMMIT; BEGIN IMMEDIATE; UPDATE account SET balance=-900 WHERE id<=256; CREATE TABLE doomed(x); INSERT INTO doomed VALUES(9)');self.crash(c)
   peer=self.connect(foreign=True);self.sql(peer,"SELECT count(*) FROM sqlite_schema WHERE name='doomed'; SELECT id,balance FROM account WHERE id<=3 ORDER BY id; UPDATE account SET balance=balance+3 WHERE id=2");self.close(peer)
   c=self.connect();self.batch(c,'UPDATE account SET balance=balance+1 WHERE id=?1',256,chunk=1)
  else:
   c=self.connect(arch='aarch64' if self.arch=='x86_64' else 'x86_64');self.batch(c,'SELECT id,balance,rev,risk FROM account WHERE id=?1',2048);self.batch(c,'UPDATE account SET rev=rev+1 WHERE id=?1',256,chunk=16)

 def catalog(self,stage):
  if stage==0:self.seed_item()
  elif stage==1:
   c=self.connect();self.sql(c,"CREATE INDEX label_expr ON item(lower(label),amount) WHERE amount>50000; ANALYZE")
   self.batch(c,'SELECT id,amount FROM item WHERE amount BETWEEN ?1 AND ?1+50 ORDER BY amount,id LIMIT 12',4096)
  elif stage==2:
   c=self.connect();self.sql(c,"ALTER TABLE item ADD COLUMN revision INTEGER NOT NULL DEFAULT 0; CREATE VIEW offer AS SELECT id,lower(label) AS name,amount FROM item WHERE amount>50000; CREATE INDEX revisions ON item(revision,id)")
   self.batch(c,'UPDATE item SET revision=0 WHERE id=?2+1',self.n,chunk=1024)
   self.batch(c,"UPDATE item SET revision=revision+1,label='offer-'||id WHERE id=?1",2048,chunk=32)
   self.sql(c,'SELECT count(*),sum(amount) FROM offer')
  elif stage==3:
   # A published RBU package is normal input data, produced through the same
   # pinned official ABI in each branch, with no expected-answer material.
   p=self.connect('update.db',foreign=True);p.sql("CREATE TABLE data_item(id INTEGER,label TEXT,amount INTEGER,body BLOB,revision INTEGER,rbu_control)");p.batch("INSERT INTO data_item VALUES(?2+1,'deployed-'||(?2+1),?2*13,NULL,NULL,'.xx..')",4096,0,4096,1024);self.close(p)
   self.resume_rbu()
   c=self.connect();self.batch(c,'SELECT id,amount,revision FROM item WHERE amount BETWEEN ?1 AND ?1+50 ORDER BY amount,id LIMIT 12',2048)
  elif stage==4:
   c=self.connect();self.sql(c,'DELETE FROM item WHERE id%7=0');self.close(c);self.resume_rbu(True)
   c=self.connect();self.batch(c,'SELECT id,amount FROM item WHERE id=?1',2048)
  else:
   self.observe({'stdout':self.cli('main.db','.bail on\n.mode list\nSELECT count(*),sum(amount),sum(revision) FROM item;\n').hex()})
   c=self.connect();self.batch(c,'UPDATE item SET revision=revision+1 WHERE id=?1',1024,chunk=32)

 def replica(self,stage):
  if stage==0:
   c=self.connect();self.setup(c);self.sql(c,'CREATE TABLE document(id INTEGER PRIMARY KEY,tenant INTEGER,revision INTEGER,payload TEXT); CREATE INDEX tenant_doc ON document(tenant,id)')
   self.batch(c,"INSERT INTO document VALUES(?2+1,(?2+1)%61,0,printf('%0128d',?1))",self.n,chunk=1024);self.tables={'main.db':[('document','id')]}
  elif stage==1:
   c=self.connect();self.backup(c,'replica.db');self.tables['replica.db']=[('document','id')]
  elif stage==2:
   c=self.connect();self.command(c,'C','session_start');self.batch(c,"UPDATE document SET revision=revision+1,payload='outgoing-'||id WHERE id=?1",2048,chunk=32);self.command(c,'G '+b'out.change'.hex(),'session_save');self.close(c)
   peer=self.connect('replica.db',foreign=True);self.command(peer,'P '+b'out.change'.hex()+' 0','session_apply');self.close(peer)
  elif stage==3:
   peer=self.connect('replica.db',foreign=True);peer.cmd('C','session_start');peer.batch("UPDATE document SET revision=revision+5,payload='incoming-'||id WHERE id=?1",2048,self.seed,self.n,32);peer.cmd('G '+b'in.change'.hex(),'session_save');self.close(peer)
   c=self.connect();self.batch(c,"UPDATE document SET revision=revision+2,payload='local-'||id WHERE id=?1",512,chunk=32);self.command(c,'P '+b'in.change'.hex()+' 0','session_apply')
  elif stage==4:
   c=self.connect();self.command(c,'C','session_start');self.batch(c,"UPDATE document SET revision=revision+1,payload=payload||'-r' WHERE id=?1",1024,chunk=32);self.command(c,'G '+b'replay.change'.hex(),'session_save');self.command(c,'P '+b'replay.change'.hex()+' 1','session_apply');self.command(c,'P '+b'replay.change'.hex()+' 0','session_apply');self.close(c)
   peer=self.connect('replica.db',foreign=True);self.command(peer,'P '+b'replay.change'.hex()+' 0','session_apply');self.close(peer)
  else:
   c=self.connect();self.setup(c,True);self.sql(c,"BEGIN; UPDATE document SET revision=revision+1 WHERE id=1; COMMIT; BEGIN; DELETE FROM document WHERE id<=100");self.crash(c)
   c=self.connect();self.command(c,'C','session_start');self.batch(c,'UPDATE document SET revision=revision+1 WHERE id=?1',512,chunk=16);self.command(c,'G '+b'continued.change'.hex(),'session_save');self.close(c)
   peer=self.connect('replica.db',foreign=True);self.command(peer,'P '+b'continued.change'.hex()+' 0','session_apply');self.close(peer)

 def backup_duty(self,stage):
  if stage==0:
   c=self.connect();self.setup(c,True);self.sql(c,'CREATE TABLE archive(id INTEGER PRIMARY KEY,category INTEGER,revision INTEGER,body BLOB); CREATE INDEX archive_category ON archive(category,id)')
   self.batch(c,"INSERT INTO archive VALUES(?2+1,(?2+1)%47,0,CAST(printf('%0512d',?1) AS BLOB))",self.n,chunk=1024);self.tables={'main.db':[('archive','id')]}
  elif stage==1:
   c=self.connect();self.command(c,'A '+b'backup.db'.hex(),'backup_start');self.command(c,'H 1','backup_step',0)
   w=self.connect();self.batch(w,'UPDATE archive SET revision=revision+1 WHERE id=?1',512,chunk=16);self.close(w)
   self.command(c,'H -1','backup_step',101);self.command(c,'J','backup_finish');self.tables['backup.db']=[('archive','id')]
  elif stage==2:
   c=self.connect();self.sql(c,'DELETE FROM archive WHERE id%3=0; PRAGMA wal_checkpoint(TRUNCATE); VACUUM');self.batch(c,'SELECT id,revision FROM archive WHERE category=?1%47 ORDER BY id LIMIT 8',2048)
  elif stage==3:
   c=self.connect();self.batch(c,"INSERT INTO archive VALUES(?2+100000,(?2+1)%47,0,CAST(printf('%0512d',?1) AS BLOB))",4096,chunk=1024);self.close(c);self.copy('backup.db','abandoned.db')
   c=self.connect();self.command(c,'A '+b'abandoned.db'.hex(),'backup_start');self.command(c,'H 1','backup_step',0);self.command(c,'J','backup_finish');self.tables['abandoned.db']=[('archive','id')]
  elif stage==4:
   c=self.connect('backup.db');self.backup(c,'restored.db');self.close(c)
   c=self.connect('restored.db');self.batch(c,'UPDATE archive SET revision=revision+1 WHERE id=?1',1024,chunk=1);self.tables['restored.db']=[('archive','id')]
  else:
   c=self.connect('restored.db');self.sql(c,'BEGIN; UPDATE archive SET revision=revision+11 WHERE id=1; COMMIT; BEGIN; DELETE FROM archive');self.crash(c)
   c=self.connect('restored.db',foreign=True,old=True);self.sql(c,'SELECT id,revision,length(body) FROM archive WHERE id<=3 ORDER BY id');self.close(c)
   c=self.connect('restored.db');self.batch(c,'UPDATE archive SET revision=revision+1 WHERE id=?1',512,chunk=16)

 def extension_duty(self,stage):
  if stage==0:
   c=self.connect();self.setup(c,True);self.sql(c,'CREATE TABLE document(id INTEGER PRIMARY KEY,category INTEGER,amount INTEGER,body TEXT); CREATE INDEX category_doc ON document(category,id)')
   self.batch(c,"INSERT INTO document VALUES(?2+1,(?2+1)%31,?2*3,'token'||((?2+1)%31)||' service payload '||printf('%064d',?1))",self.n,chunk=1024);self.tables={'main.db':[('document','id')]}
  elif stage==1:
   c=self.connect();self.extension(c);self.sql(c,'CREATE TABLE fees(id INTEGER PRIMARY KEY,fee INTEGER); INSERT INTO fees SELECT d.id,business_fee(d.amount) FROM service_input(1024) s JOIN document d ON d.id=s.value; SELECT weighted_total(amount,category) FROM document')
   self.batch(c,'SELECT id,business_fee(amount) FROM document WHERE category=?1%31 ORDER BY id LIMIT 8',2048);self.tables['main.db'].append(('fees','id'))
  elif stage==2:
   c=self.connect();self.sql(c,"CREATE VIRTUAL TABLE search USING fts5(body); INSERT INTO search(rowid,body) SELECT id,body FROM document; CREATE VIRTUAL TABLE region USING rtree(id,x0,x1,y0,y1); INSERT INTO region SELECT id,category,category+1,id%97,id%97+1 FROM document")
   self.batch(c,"SELECT rowid,body FROM search WHERE search MATCH 'token'||(?1%31) ORDER BY rowid LIMIT 8",2048)
   self.batch(c,'SELECT id FROM region WHERE x0<=?1%31 AND x1>=?1%31 AND y0<=50 AND y1>=50 ORDER BY id LIMIT 8',2048)
   self.tables['main.db'] += [('search','rowid'),('region','id')]
  elif stage==3:
   c=self.connect();self.sql(c,'CREATE TRIGGER document_update AFTER UPDATE OF body ON document BEGIN UPDATE search SET body=new.body WHERE rowid=new.id; END')
   self.batch(c,"UPDATE document SET body='changed token'||(id%31)||' updated' WHERE id=?1",2048,chunk=16)
   self.batch(c,"SELECT rowid FROM search WHERE search MATCH 'changed AND token'||(?1%31) ORDER BY rowid LIMIT 8",2048)
  elif stage==4:
   c=self.connect();self.extension(c);r=self.connect();self.sql(r,'BEGIN; SELECT count(*) FROM search WHERE search MATCH \'changed\'')
   self.batch(c,"UPDATE document SET body='restored token'||(id%31) WHERE id=?1",512,chunk=16);self.sql(r,'SELECT count(*) FROM search WHERE search MATCH \'changed\'; COMMIT');self.close(r)
   self.sql(c,'SELECT d.category,weighted_total(d.amount,s.value) FROM service_input(64) s JOIN document d ON d.id=s.value GROUP BY d.category ORDER BY d.category')
  else:
   c=self.connect();self.extension(c);self.sql(c,"ALTER TABLE document ADD COLUMN tags TEXT NOT NULL DEFAULT '{}'; UPDATE document SET tags=json_object('tenant',category,'fee',business_fee(amount)) WHERE id<=1024")
   self.sql(c,"SELECT category,sum(json_extract(tags,'$.fee')),rank() OVER(ORDER BY sum(amount)) FROM document WHERE id<=1024 GROUP BY category ORDER BY category")
   self.batch(c,"SELECT id,json_extract(tags,'$.tenant') FROM document WHERE id=?1",2048)

 def recovery(self,stage):
  if stage==0:
   self.seed_item(foreign=True);c=self.connect();self.batch(c,'UPDATE item SET amount=amount+1 WHERE id=?1',1024,chunk=16)
  elif stage==1:
   c=self.connect();self.sql(c,'PRAGMA cache_size=4; BEGIN; UPDATE item SET amount=amount+7 WHERE id=1; COMMIT; BEGIN; UPDATE item SET body=zeroblob(4096),amount=-1 WHERE id<=512');self.crash(c)
   peer=self.connect(foreign=True);self.sql(peer,'SELECT count(*),sum(amount) FROM item; UPDATE item SET amount=amount+3 WHERE id=2');self.close(peer)
   c=self.connect();self.batch(c,'UPDATE item SET amount=amount+1 WHERE id=?1',512,chunk=1)
  elif stage==2:
   c=self.connect();self.setup(c,True);self.close(c)
   r=self.connect();self.sql(r,'BEGIN; SELECT sum(amount) FROM item')
   peer=self.connect(foreign=True,old=True);self.sql(peer,'BEGIN IMMEDIATE; UPDATE item SET amount=amount+11 WHERE id%29=0; COMMIT');self.close(peer)
   self.sql(r,'SELECT sum(amount) FROM item; COMMIT; SELECT sum(amount) FROM item');self.close(r)
   c=self.connect();self.batch(c,'UPDATE item SET amount=amount+1 WHERE id=?1',512,chunk=16);self.close(c)
  elif stage==3:
   # Damage only an auxiliary index root; all logical table bytes survive.
   peer=self.connect(foreign=True);peer.sql('PRAGMA wal_checkpoint(TRUNCATE); PRAGMA journal_mode=DELETE');r=peer.sql("SELECT rootpage FROM sqlite_schema WHERE name='amount_index'");self.close(peer)
   page=r['statements'][0]['rows'][0][0][1];p=self.root/'main.db';fd=os.open(p,os.O_RDWR|os.O_NOFOLLOW)
   try:
    h=os.pread(fd,100,0);size=int.from_bytes(h[16:18],'big');size=65536 if size==1 else size
    if page<=1 or size not in (512,1024,2048,4096,8192,16384,32768,65536):raise Failure('invalid file format for controlled index damage')
    os.pwrite(fd,b'\0'*size,(page-1)*size)
   finally:os.close(fd)
   c=self.connect();self.command(c,'F','recover');self.close(c);self.tables={'recovered.db':[('item','id')]}
   c=self.connect('recovered.db');self.batch(c,'UPDATE item SET amount=amount+1 WHERE id=?1',512,chunk=16)
  elif stage==4:
   script=self.cli('recovered.db','.bail on\n.dump\n');self.cli('archive.db','.bail on\n'+script.decode(),foreign=True);self.tables['archive.db']=[('item','id')]
   c=self.connect('archive.db');self.batch(c,'UPDATE item SET amount=amount+1 WHERE id=?1',512,chunk=16)
  else:
   self.copy('archive.db','target.db');c=self.connect('archive.db');self.batch(c,"UPDATE item SET amount=amount+1,label='released-'||id WHERE id=?1",1024,chunk=32);self.close(c)
   exe=self.artifacts.get(self.arch,{}).get('sqldiff')
   if not exe:raise Failure('missing sqldiff')
   patch=self.run_external(prefix(self.arch)+[exe,'--transaction','target.db','archive.db']);self.cli('target.db','.bail on\n'+patch.decode(),foreign=True);self.tables['target.db']=[('item','id')]
   c=self.connect('target.db');self.batch(c,'SELECT id,amount FROM item WHERE amount BETWEEN ?1 AND ?1+60 ORDER BY amount,id LIMIT 12',2048)

 def run(self):
  failed=False
  method=getattr(self,{'backup':'backup_duty','extension':'extension_duty'}.get(self.case['duty'],self.case['duty']))
  for i,name in enumerate(self.case['milestones']):
   rec={'id':self.case['id']+'/'+name,'index':i,'complete':False,'seconds':None,'observation_sha256':None,'state':None,'error':None}
   if failed:rec['error']='uncompleted dependency';self.results.append(rec);continue
   self.obs=[]
   def expired(a,b):raise Failure('public 180-second lifecycle milestone deadline')
   old=signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,180)
   started=time.monotonic()
   try:
    method(i);self.close_all();elapsed=time.monotonic()-started
    rec.update(seconds=elapsed,observation_sha256=digest(self.obs));write(self.logs/f'milestone-{i}-observations.json',self.obs)
    # Independent pinned client verifies every logical row and integrity after
    # timing; readback overhead is never called candidate business throughput.
    rec['state']=self.snapshot();rec['complete']=True
   except (Failure,UnicodeError) as e:rec['error']=str(e);rec['seconds']=time.monotonic()-started;failed=True
   finally:
    signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,old);self.cleanup()
   self.results.append(rec);write(self.logs/f'milestone-{i}.json',rec)
  write(self.logs/'lifecycle.json',{'case':self.case,'uid':self.uid,'results':self.results});return self.results
