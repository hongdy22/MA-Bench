"""Overleaf CE 5.5.4 public HTTP, realtime, compilation and UI workflows."""
import io,json,re,time,zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
import websocket
from pypdf import PdfReader
from base import BaseSuite,FIXTURE,cli
from expanded_cases import ExpandedMixin
from matrix_cases import MatrixMixin
from advanced_cases import AdvancedMixin

CASES=(json.loads(Path(__file__).with_name('cases.json').read_text())+
       json.loads(Path(__file__).with_name('advanced_cases.json').read_text()))
CASE_NAMES=tuple(c['id'] for c in CASES)

class Tokens(HTMLParser):
    def __init__(self,text):
        super().__init__();self.token=None;self.feed(text)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='meta' and a.get('name')=='ol-csrfToken':self.token=a['content']
        if tag=='input' and a.get('name')=='_csrf':self.token=a['value']

class Realtime:
    def __init__(self,s,pid,actor='owner'):
        s.login(actor);query='?projectId='+pid
        handshake=s.request('GET','/socket.io/1/'+query,actor).text
        sid=handshake.split(':')[0]
        assert re.fullmatch(r'[a-zA-Z0-9_-]+',sid),handshake[:100]
        cookie='; '.join(k+'='+v for k,v in s.session(actor).cookies.items())
        self.ws=websocket.create_connection(s.base.replace('http://','ws://').replace('https://','wss://')+'/socket.io/1/websocket/'+sid+query,
             cookie=cookie,origin=s.base,timeout=30,http_no_proxy=['reference','127.0.0.1','localhost'])
        self.counter=0;self.events=[]
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            packet=self.read()
            if packet.startswith('5:::'):
                event=json.loads(packet[4:])
                if event['name']=='joinProjectResponse':
                    self.project=event['args'][0]['project'];return
                if event['name']=='connectionRejected':raise AssertionError(str(event))
        raise TimeoutError('No realtime project state')
    def read(self):
        packet=self.ws.recv()
        if len(packet)>4*1024**2:raise ValueError('Oversized realtime frame')
        if packet=='2::':self.ws.send('2::')
        return packet
    def call(self,name,*args):
        self.counter+=1;prefix='6:::'+str(self.counter)+'+'
        self.ws.send('5:'+str(self.counter)+'+::'+json.dumps({'name':name,'args':args}))
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            packet=self.read()
            if packet == prefix[:-1]:return []
            if packet.startswith(prefix):
                result=json.loads(packet[len(prefix):]);assert result[0] is None,result
                return result[1:]
            if packet.startswith('5:::'):self.events.append(json.loads(packet[4:]))
        raise TimeoutError('Realtime acknowledgement missing')
    def close(self):self.ws.close()

class Suite(AdvancedMixin,MatrixMixin,ExpandedMixin,BaseSuite):
    cases=CASES
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.tokens={}
    def login(self,actor='owner'):
        if actor in self.tokens:return
        try:
            page=self.request('GET','/login',actor)
            token=Tokens(page.text).token;assert token
            account=FIXTURE[actor]
            response=self.request('POST','/login',actor,headers={'Accept':'application/json','X-Requested-With':'XMLHttpRequest'},json={'_csrf':token,'email':account['email'],'password':account['password']})
            assert response.json().get('redir')=='/project',response.text[:300]
            page=self.request('GET','/project',actor);self.tokens[actor]=Tokens(page.text).token
            assert self.tokens[actor]
        except BaseException:
            # A half-finished login can leave this actor's cookies authenticated without a CSRF
            # token; drop the session so the next case starts from a fresh login, not this state.
            self.sessions.pop(actor,None);self.tokens.pop(actor,None)
            raise
    def api(self,method,path,actor='owner',expected=(200,),**kwargs):
        self.login(actor)
        headers=kwargs.pop('headers',{});headers['X-CSRF-Token']=self.tokens[actor]
        return self.request(method,path,actor,expected,headers=headers,**kwargs)
    def project(self,template='blank'):
        name=self.label('project');p=self.api('POST','/project/new',json={'projectName':name,'template':template}).json()
        return str(p['project_id']),name
    def zip_project(self,files):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            for name,content in files.items():z.writestr(name,content)
        name=self.label()+'.zip';deadline=time.monotonic()+90
        baseline={str(p['_id']) for p in self.api('GET','/user/projects').json()['projects']}
        while True:
            response=self.api('POST','/project/new/upload',expected=(200,429),
                data={'name':name},files={'qqfile':('project.zip',buf.getvalue(),'application/zip')})
            if response.status_code==200:
                result=response.json();assert result['success'];return str(result['project_id'])
            assert response.text.startswith('Rate limit reached')
            assert time.monotonic()<deadline,'ZIP project upload rate limit did not clear'
            current={str(p['_id']) for p in self.api('GET','/user/projects').json()['projects']}
            assert current==baseline,'Rejected ZIP upload had a project side effect'
            time.sleep(2)
    def export(self,pid):
        response=self.api('GET','/project/'+pid+'/download/zip')
        z=zipfile.ZipFile(io.BytesIO(response.content))
        assert len(z.infolist())<1000 and sum(x.file_size for x in z.infolist())<16*1024**2
        return {n:z.read(n) for n in z.namelist() if not n.endswith('/')}
    def entities(self,pid):return self.api('GET','/project/'+pid+'/entities').json()['entities']
    def compile(self,pid):
        deadline=time.monotonic()+30
        while True:
            result=self.api('POST','/project/'+pid+'/compile',json={'stopOnFirstError':True},timeout=120).json()
            if result['status']!='too-recently-compiled':return result
            if time.monotonic()>deadline:raise TimeoutError('Compile cooldown did not clear')
            time.sleep(.5)
    def pdf_text(self,result):
        assert result['status']=='success',str(result)[:600]
        pdf=next(x for x in result['outputFiles'] if x['path']=='output.pdf')
        url=pdf['url'];path=urlsplit(url).path+('?' + urlsplit(url).query if urlsplit(url).query else '')
        response=self.api('GET',path);assert response.content.startswith(b'%PDF-')
        reader=PdfReader(io.BytesIO(response.content));assert len(reader.pages)>=1
        return '\n'.join(p.extract_text() or '' for p in reader.pages)
    def tex(self,body):return '\\documentclass{article}\n\\begin{document}\n'+body+'\n\\end{document}\n'
    def set_doc(self,pid,doc,content,actor='owner'):
        client=Realtime(self,pid,actor)
        try:
            lines,version,*_=client.call('joinDoc',doc,-1,{})
            old='\n'.join(lines);op=[]
            if old:op.append({'p':0,'d':old})
            if content:op.append({'p':0,'i':content})
            client.call('applyOtUpdate',doc,{'v':version,'op':op})
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                packet=client.read()
                if packet.startswith('5:::') and json.loads(packet[4:])['name']=='otUpdateApplied':break
            else:raise TimeoutError('Edit was not applied')
        finally:client.close()
    def read_doc(self,pid,doc,actor='owner'):
        client=Realtime(self,pid,actor)
        try:
            lines,version,*_=client.call('joinDoc',doc,-1,{})
            assert version>=0
            return '\n'.join(lines)
        finally:client.close()
    def root_state(self,pid):
        c=Realtime(self,pid)
        try:return c.project
        finally:c.close()
    def authentication(self):
        for actor in FIXTURE:self.login(actor)
        self.request('GET','/project',actor='anonymous',expected=(302,))
        page=self.request('GET','/login',actor='wrong');token=Tokens(page.text).token
        self.request('POST','/login',actor='wrong',expected=(401,),headers={'Accept':'application/json','X-Requested-With':'XMLHttpRequest'},json={'_csrf':token,'email':FIXTURE['owner']['email'],'password':'incorrect'})
    def project_lifecycle(self,template):
        pid,name=self.project(template)
        projects=self.api('GET','/user/projects').json()['projects']
        assert any(str(x['_id'])==pid and x['name']==name for x in projects)
        renamed=self.label('renamed');self.api('POST','/project/'+pid+'/settings',expected=(204,),json={'name':renamed})
        assert self.root_state(pid)['name']==renamed
        self.api('DELETE','/project/'+pid)
    def zip_roundtrip(self,variant):
        files={'main.tex':self.tex('Roundtrip '+self.label()).encode()}
        files.update({'nested':{'chapters/part.tex':b'Nested chapter\n'},'unicode':{'notes/café.txt':'中文 notes\n'.encode()},'binary':{'asset.bin':bytes(range(256))*4}}[variant])
        pid=self.zip_project(files);exported=self.export(pid)
        for name,content in files.items():assert exported[name]==content,(name,exported.get(name))
        paths={x['path'].lstrip('/') for x in self.entities(pid)};assert set(files)<=paths
    def compile_content(self,variant):
        marker='Benchmark '+self.label('token')
        if variant=='multifile':files={'main.tex':self.tex('\\input{chapter}'),'chapter.tex':marker+'\n'}
        elif variant=='math':files={'main.tex':self.tex(marker+' $x^2 + y^2 = z^2$')}
        else:files={'main.tex':self.tex(marker)}
        pid=self.zip_project(files);text=self.pdf_text(self.compile(pid));assert marker in text,text
    def file_tree(self,variant):
        pid,_=self.project();state=self.root_state(pid);root=state['rootFolder'][0]['_id']
        folder=self.api('POST','/project/'+pid+'/folder',json={'name':'chapters','parent_folder_id':root}).json()
        name='café.tex' if variant=='unicode' else 'part.tex'
        doc=self.api('POST','/project/'+pid+'/doc',json={'name':name,'parent_folder_id':folder['_id']}).json()
        content='File tree '+self.label();self.set_doc(pid,doc['_id'],content)
        assert self.export(pid)['chapters/'+name].decode()==content
        self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/rename',expected=(204,),json={'name':'renamed.tex'})
        assert 'chapters/renamed.tex' in self.export(pid)
        self.api('DELETE',f'/project/{pid}/folder/{folder["_id"]}',expected=(204,))
        assert all(not x['path'].lstrip('/').startswith('chapters/') for x in self.entities(pid))
    def compile_recovery(self):
        pid=self.zip_project({'main.tex':self.tex('\\UndefinedBenchmarkCommand')})
        bad=self.compile(pid);assert bad['status']=='stopped-on-first-error',bad
        state=self.root_state(pid);doc=state['rootDoc_id'];marker='Recovered '+self.label()
        self.set_doc(pid,doc,self.tex(marker))
        assert marker in self.pdf_text(self.compile(pid))
    def collaborative_compile_recovery(self,variant):
        failures={
            'unknown_command':'\\UndefinedBenchmarkCommand',
            'missing_input':'\\input{missing-benchmark-file}',
            'bad_environment':'\\begin{undefinedbenchmark}X\\end{undefinedbenchmark}',
        }
        pid=self.zip_project({'main.tex':self.tex(failures[variant]).encode()})
        doc=self.root_state(pid)['rootDoc_id']
        assert self.compile(pid)['status']=='stopped-on-first-error'
        self._eshare(pid)
        marker='Collaborative repair '+self.label()
        repaired=self.tex(marker)
        self.set_doc(pid,doc,repaired,actor='collaborator')
        assert self.export(pid)['main.tex']==repaired.encode()
        assert marker in self.pdf_text(self.compile(pid))
        member=next(m for m in self.root_state(pid)['members']
                    if m['email']==FIXTURE['collaborator']['email'])
        self.api('DELETE',f'/project/{pid}/users/{member["_id"]}',expected=(204,))
        self.api('POST',f'/project/{pid}/settings/admin',expected=(204,),
                 json={'publicAccessLevel':'private'})
        self.api('GET',f'/project/{pid}/entities',actor='collaborator',expected=(403,))
        assert self.export(pid)['main.tex']==repaired.encode()
    def private_project(self):
        pid=self.zip_project({'main.tex':self.tex('Private '+self.label())})
        self.api('GET','/project/'+pid+'/entities',actor='outsider',expected=(403,))
        self.api('GET','/project/'+pid+'/download/zip',actor='outsider',expected=(403,))
        self.api('POST','/project/'+pid+'/settings',actor='outsider',expected=(403,),json={'name':'stolen'})
        assert 'main.tex' in self.export(pid)
    def realtime_reconnect(self):
        pid,_=self.project();state=self.root_state(pid);doc=state['rootDoc_id']
        marker='Realtime '+self.label();self.set_doc(pid,doc,self.tex(marker))
        b=Realtime(self,pid)
        try:
            lines,version,*_=b.call('joinDoc',doc,-1,{})
            assert marker in '\n'.join(lines);assert version>0
        finally:b.close()
        assert marker in self.export(pid)['main.tex'].decode()
        assert marker in self.pdf_text(self.compile(pid))
    def collaborator_revoke(self):
        pid,_=self.project();state=self.root_state(pid);doc=state['rootDoc_id']
        self.api('POST','/project/'+pid+'/settings/admin',expected=(204,),json={'publicAccessLevel':'tokenBased'})
        tokens=self.api('GET','/project/'+pid+'/tokens').json()
        granted=self.api('POST','/'+tokens['readAndWrite']+'/grant',actor='collaborator',json={'confirmedByUser':True,'tokenHashPrefix':tokens['readAndWriteHashPrefix']}).json()
        assert granted['redirect']=='/project/'+pid
        marker='Collaborator '+self.label();self.set_doc(pid,doc,self.tex(marker),actor='collaborator')
        assert marker in self.export(pid)['main.tex'].decode();assert marker in self.pdf_text(self.compile(pid))
        state=self.root_state(pid)
        member=next(m for m in state['members'] if m['email']==FIXTURE['collaborator']['email'])
        self.api('DELETE','/project/'+pid+'/users/'+member['_id'],expected=(204,))
        self.api('POST','/project/'+pid+'/settings/admin',expected=(204,),json={'publicAccessLevel':'private'})
        self.api('GET','/project/'+pid+'/entities',actor='collaborator',expected=(403,))
        self.api('POST','/project/'+pid+'/doc',actor='collaborator',expected=(403,),json={'name':'denied.tex','parent_folder_id':state['rootFolder'][0]['_id']})
        assert marker in self.export(pid)['main.tex'].decode()

    def ui_project(self,variant):
        pid,name=self.project('blank');self.browser('project_visible',pid=pid,name=name,account=FIXTURE['owner'])
    def ui_edit(self):
        pid,_=self.project();marker='Browser '+self.label();content=self.tex(marker)
        self.browser('edit_document',pid=pid,content=content,account=FIXTURE['owner'])
        deadline=time.monotonic()+20
        while True:
            if marker in self.export(pid)['main.tex'].decode():break
            if time.monotonic()>deadline:raise AssertionError('UI edit not persisted to ZIP')
            time.sleep(.5)
        assert marker in self.pdf_text(self.compile(pid))
    def restart_persistence(self):
        marker='Durable '+self.label();pid=self.zip_project({'main.tex':self.tex(marker)})
        assert marker in self.pdf_text(self.compile(pid));self.restart();self.sessions.clear();self.tokens.clear()
        assert marker in self.export(pid)['main.tex'].decode();assert marker in self.pdf_text(self.compile(pid))

if __name__=='__main__':cli(Suite)
