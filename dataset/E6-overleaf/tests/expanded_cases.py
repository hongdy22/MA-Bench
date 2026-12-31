"""Extended CE 5.5.4 public-behavior workflows.

Every case creates its own project. Source paths in the author inventory are
discovery aids; the oracle here only uses public HTTP, Socket.IO and downloads.
"""
import time
from urllib.parse import quote


class ExpandedMixin:
    def _cleanup_tag(self, tag):
        def state():
            row=next((row for row in self.api('GET','/tag').json()
                      if str(row['_id'])==tag),None)
            if row is None:return None
            return row['name'],row.get('color'),tuple(sorted(row['project_ids']))
        before=state()
        deadline=time.monotonic()+90
        while True:
            response=self.api('DELETE','/tag/'+tag,expected=(204,429))
            if response.status_code==204:
                assert state() is None,'Tag cleanup left an observable tag'
                return
            assert response.text.startswith('Rate limit reached')
            assert state()==before,'Rejected tag cleanup had a side effect'
            assert time.monotonic()<deadline,'Tag cleanup rate limit did not clear'
            time.sleep(2)

    def expanded_case(self, scenario, variant):
        self._expanded_projects=[]
        self._created_tags=[]
        self._project_create_serial=0
        problem=None
        try:
            getattr(self,'_expanded_'+scenario)(variant)
        except Exception as exc:
            problem=exc
            raise
        finally:
            cleanup=[]
            for tag in reversed(self._created_tags):
                try:self._cleanup_tag(tag)
                except Exception as exc:cleanup.append(f'tag {tag}: {exc}')
            for pid in reversed(self._expanded_projects):
                try:
                    # Owner removal is independent of an archive/trash category.
                    response=self.api('DELETE','/Project/'+pid,expected=(200,404,410))
                    assert response.status_code in (200,404,410)
                except Exception as exc:cleanup.append(f'project {pid}: {exc}')
            if cleanup and problem is None:raise AssertionError('Cleanup: '+'; '.join(cleanup))

    def _ep(self,files=None,template='blank'):
        if files is not None:
            pid=self.zip_project(files)
        else:
            # CE limits ordinary project creation to 20 requests per minute.
            # Only its explicit, side-effect-free rate-limit response is retried.
            self._project_create_serial+=1
            name=self.label('project')+' '+str(self._project_create_serial)
            deadline=time.monotonic()+90
            while True:
                response=self.api('POST','/project/new',expected=(200,429),
                    json={'projectName':name,'template':template})
                if response.status_code==200:
                    pid=str(response.json()['project_id']);break
                assert response.text.startswith('Rate limit reached')
                assert time.monotonic()<deadline,'Project creation rate limit did not clear'
                assert all(x['name']!=name for x in self.api('GET','/user/projects').json()['projects'])
                time.sleep(2)
        self._expanded_projects.append(pid)
        return pid

    def _elist(self,filters=None,actor='owner'):
        deadline=time.monotonic()+90
        while True:
            response=self.api('POST','/api/project',actor=actor,expected=(200,429),
                json={'filters':filters or {},'sort':{'by':'title','order':'asc'},
                    'page':{'size':1000}})
            if response.status_code==200:return response.json()['projects']
            assert response.text.startswith('Rate limit reached')
            assert time.monotonic()<deadline,'Project list rate limit did not clear'
            time.sleep(2)

    def _ein(self,pid,filters=None,actor='owner'):
        return next((x for x in self._elist(filters,actor) if x['id']==pid),None)

    def _etext(self,pid,path='main.tex'):
        return self.export(pid)[path].decode('utf-8')

    def _edoc(self,pid,name,parent=None):
        root=parent or self.root_state(pid)['rootFolder'][0]['_id']
        return self.api('POST','/project/'+pid+'/doc',json={'name':name,'parent_folder_id':root}).json()

    def _efolder(self,pid,name,parent=None):
        root=parent or self.root_state(pid)['rootFolder'][0]['_id']
        return self.api('POST','/project/'+pid+'/folder',json={'name':name,'parent_folder_id':root}).json()

    def _etag(self,name=None,color='#e53935'):
        name=name or self.label('tag')
        baseline={str(row['_id']) for row in self.api('GET','/tag').json()}
        deadline=time.monotonic()+90
        while True:
            response=self.api('POST','/tag',expected=(200,429),json={'name':name,'color':color})
            if response.status_code==200:
                tag=response.json()
                break
            assert response.text.startswith('Rate limit reached')
            assert time.monotonic()<deadline,'Tag creation rate limit did not clear'
            assert {str(row['_id']) for row in self.api('GET','/tag').json()}==baseline, \
                'Rejected tag creation had a side effect'
            time.sleep(2)
        self._created_tags.append(str(tag['_id']))
        return tag

    def _expanded_clone(self,variant):
        marker=self.label('clone')
        extras={'plain':{},'nested':{'chapters/part.tex':b'Nested clone\n'},
            'unicode':{'notes/café.txt':'审核 clone\n'.encode()},
            'binary':{'fig.bin':bytes(range(256))},
            'multifile':{'chapter.tex':('Chapter '+marker+'\n').encode()}}
        files={'main.tex':self.tex(marker).encode(),**extras[variant]}
        source=self._ep(files)
        copy_name=self.label('copy')
        cloned=self.api('POST','/Project/'+source+'/clone',json={'projectName':copy_name}).json()
        target=str(cloned['project_id']);self._expanded_projects.append(target)
        assert target!=source and cloned['name']==copy_name
        assert self.export(target)==files and self.export(source)==files
        assert self._ein(target)['name']==copy_name
        doc=self.root_state(source)['rootDoc_id'];self.set_doc(source,doc,self.tex('Source changed '+marker))
        assert 'Source changed' in self._etext(source)
        assert self.export(target)==files, 'Copy must not alias source content'
        self.api('POST','/Project/'+source+'/clone',actor='outsider',expected=(403,),
            json={'projectName':self.label('denied')})
        assert self.export(target)==files

    def _expanded_archive(self,variant):
        pid=self._ep({'main.tex':self.tex(self.label('archive')).encode()})
        if variant=='restore_unicode':
            renamed='审核 '+self.label('archived')
            self.api('POST',f'/project/{pid}/settings',expected=(204,),json={'name':renamed})
            assert self._ein(pid)['name']==renamed
        assert self._ein(pid)['archived'] is False
        self.api('POST','/Project/'+pid+'/archive')
        assert self._ein(pid)['archived'] is True
        assert all(str(x['_id'])!=pid for x in self.api('GET','/user/projects').json()['projects'])
        assert self._ein(pid,{'archived':True})['id']==pid
        assert 'main.tex' in self.export(pid)
        if variant in ('restore','restore_unicode','repeat'):
            self.api('DELETE','/Project/'+pid+'/archive')
            assert self._ein(pid)['archived'] is False
            assert any(str(x['_id'])==pid for x in self.api('GET','/user/projects').json()['projects'])
            assert self._ein(pid,{'archived':True}) is None
            if variant=='restore_unicode':assert self._ein(pid)['name']==renamed
        if variant=='repeat':
            self.api('POST','/Project/'+pid+'/archive')
            assert self._ein(pid)['archived'] is True

    def _expanded_trash(self,variant):
        pid=self._ep({'main.tex':self.tex(self.label('trash')).encode()})
        self.api('POST','/project/'+pid+'/trash')
        assert self._ein(pid)['trashed'] is True
        assert self._ein(pid,{'trashed':True})['id']==pid
        assert all(str(x['_id'])!=pid for x in self.api('GET','/user/projects').json()['projects'])
        if variant in ('restore','restore_content','repeat'):
            self.api('DELETE','/project/'+pid+'/trash')
            assert self._ein(pid)['trashed'] is False
            assert self._ein(pid,{'trashed':True}) is None
            assert any(str(x['_id'])==pid for x in self.api('GET','/user/projects').json()['projects'])
        if variant=='restore_content':assert 'main.tex' in self.export(pid)
        if variant=='repeat':
            self.api('POST','/project/'+pid+'/trash')
            assert self._ein(pid)['trashed'] is True

    def _expanded_project_search(self,variant):
        key=self.label('search');target=self._ep();control=self._ep()
        self.api('POST','/project/'+target+'/settings',expected=(204,),json={'name':'Target '+key})
        self.api('POST','/project/'+control+'/settings',expected=(204,),json={'name':'Control '+key})
        if variant=='casefold':query=key.upper()
        elif variant=='absent':query=key+'missing'
        else:query=key
        matches=self._elist({'search':query})
        ids={x['id'] for x in matches}
        if variant=='absent':assert target not in ids and control not in ids
        else:assert target in ids and control in ids
        assert self._ein(target)['name']=='Target '+key
        assert self._ein(control)['name']=='Control '+key
        if variant=='archive':
            self.api('POST','/Project/'+target+'/archive')
            assert self._ein(target,{'search':key,'archived':True})['id']==target
            assert self._ein(control,{'search':key,'archived':True}) is None
        if variant=='trash':
            self.api('POST','/project/'+target+'/trash')
            assert self._ein(target,{'search':key,'trashed':True})['id']==target
            assert self._ein(control,{'search':key,'trashed':True}) is None

    def _expanded_doc_create(self,variant):
        pid=self._ep();root=self.root_state(pid)['rootFolder'][0]['_id']
        folder=None
        if variant in ('nested','unicode_nested','two_siblings'):
            folder=self._efolder(pid,'chapters')['_id']
        name='café.tex' if variant.startswith('unicode') else 'chapter.tex'
        doc=self._edoc(pid,name,folder)
        content='New document '+self.label()
        self.set_doc(pid,doc['_id'],content)
        path=('chapters/' if folder else '')+name
        assert self._etext(pid,path)==content
        assert any(x['path'].lstrip('/')==path for x in self.entities(pid))
        if variant=='two_siblings':
            other=self._edoc(pid,'second.tex',folder)
            self.set_doc(pid,other['_id'],'Sibling '+self.label())
            assert self._etext(pid,'chapters/second.tex').startswith('Sibling ')
            assert self._etext(pid,path)==content
        assert self.root_state(pid)['rootFolder'][0]['_id']==root

    def _expanded_doc_rename(self,variant):
        pid=self._ep();folder=None
        if variant in ('nested','unicode_nested'):folder=self._efolder(pid,'chapters')['_id']
        doc=self._edoc(pid,'before.tex',folder);marker=self.label('renamed')
        self.set_doc(pid,doc['_id'],marker)
        new='café.tex' if variant.startswith('unicode') else 'after.tex'
        self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/rename',expected=(204,),json={'name':new})
        before=('chapters/' if folder else '')+'before.tex'
        after=('chapters/' if folder else '')+new
        exported=self.export(pid)
        assert before not in exported and exported[after].decode()==marker
        assert any(x['path'].lstrip('/')==after for x in self.entities(pid))

    def _expanded_doc_move(self,variant):
        pid=self._ep();a=self._efolder(pid,'a');b=self._efolder(pid,'b')
        parent=a['_id'] if variant in ('a_to_b','a_to_root') else None
        doc=self._edoc(pid,'move.tex',parent);marker=self.label('move')
        self.set_doc(pid,doc['_id'],marker)
        target=b['_id'] if variant in ('a_to_b','root_to_b') else self.root_state(pid)['rootFolder'][0]['_id']
        self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/move',expected=(204,),json={'folder_id':target})
        old=('a/' if parent else '')+'move.tex';new=('b/' if target==b['_id'] else '')+'move.tex'
        exported=self.export(pid)
        assert old not in exported and exported[new].decode()==marker
        assert any(x['path'].lstrip('/')==new for x in self.entities(pid))

    def _expanded_folder_move(self,variant):
        pid=self._ep();root=self.root_state(pid)['rootFolder'][0]['_id']
        a=self._efolder(pid,'a');b=self._efolder(pid,'b')
        child=self._efolder(pid,'child',a['_id']);doc=self._edoc(pid,'leaf.tex',child['_id'])
        marker=self.label('leaf');self.set_doc(pid,doc['_id'],marker)
        target=b['_id'] if variant=='to_sibling' else root
        self.api('POST',f'/project/{pid}/folder/{child["_id"]}/move',expected=(204,),json={'folder_id':target})
        after=('b/' if target==b['_id'] else '')+'child/leaf.tex'
        exported=self.export(pid)
        assert 'a/child/leaf.tex' not in exported and exported[after].decode()==marker

    def _expanded_entity_delete(self,variant):
        pid=self._ep();folder=self._efolder(pid,'gone')
        parent=self._efolder(pid,'nested',folder['_id'])['_id'] if variant=='folder_nested' else folder['_id']
        doc=self._edoc(pid,'inside.tex',parent)
        self.set_doc(pid,doc['_id'],'Delete witness '+self.label())
        keep=self._edoc(pid,'keep.tex');self.set_doc(pid,keep['_id'],'Keep witness')
        if variant in ('folder','folder_nested'):
            self.api('DELETE',f'/project/{pid}/folder/{folder["_id"]}',expected=(204,))
            assert not any(x['path'].lstrip('/').startswith('gone/') for x in self.entities(pid))
        else:
            self.api('DELETE',f'/project/{pid}/doc/{doc["_id"]}',expected=(204,))
            assert 'gone/inside.tex' not in self.export(pid)
        assert self._etext(pid,'keep.tex')=='Keep witness'

    def _expanded_invalid_name(self,variant):
        pid=self._ep();root=self.root_state(pid)['rootFolder'][0]['_id']
        before=self.export(pid)
        name='' if variant.startswith('empty') else 'x'*150
        kind='folder' if variant.endswith('folder') else 'doc'
        self.api('POST',f'/project/{pid}/{kind}',expected=(400,),
            json={'name':name,'parent_folder_id':root})
        assert self.export(pid)==before

    def _expanded_zip_delta(self,variant):
        marker=self.label('zip');files={'main.tex':self.tex(marker).encode(),
            'chapters/one.tex':b'One\n','asset.bin':bytes(range(64))}
        pid=self._ep(files);assert self.export(pid)==files
        if variant=='rename':
            state=self.root_state(pid);folder=next(x for x in state['rootFolder'][0]['folders'] if x['name']=='chapters')
            doc=folder['docs'][0]
            self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/rename',expected=(204,),json={'name':'two.tex'})
            assert self.export(pid)=={**{k:v for k,v in files.items() if k!='chapters/one.tex'},'chapters/two.tex':b'One\n'}
        elif variant=='delete':
            state=self.root_state(pid);folder=next(x for x in state['rootFolder'][0]['folders'] if x['name']=='chapters')
            self.api('DELETE',f'/project/{pid}/folder/{folder["_id"]}',expected=(204,))
            assert self.export(pid)=={k:v for k,v in files.items() if not k.startswith('chapters/')}
        else:
            assert self.export(pid)['asset.bin']==bytes(range(64))

    def _expanded_chat(self,variant):
        pid=self._ep();path='/project/'+pid+'/messages'
        assert self.api('GET',path).json()==[]
        if variant=='outsider_denied':
            self.api('GET',path,actor='outsider',expected=(403,))
            self.api('POST',path,actor='outsider',expected=(403,),json={'content':'Denied','client_id':self.label()})
            assert self.api('GET',path).json()==[]
            return
        first='Hello '+self.label('chat')
        self.api('POST',path,expected=(204,),json={'content':first,'client_id':self.label('client')})
        messages=self.api('GET',path).json()
        assert len(messages)==1 and messages[0]['content']==first
        assert messages[0]['user']['email']==self.fixture_actor_email('owner')
        if variant in ('two_messages','pagination'):
            second='Second '+self.label('chat')
            self.api('POST',path,expected=(204,),json={'content':second,'client_id':self.label('second')})
            messages=self.api('GET',path).json()
            assert [m['content'] for m in messages]==[second,first]
            if variant=='pagination':
                limited=self.api('GET',path+'?limit=1').json()
                assert len(limited)==1 and limited[0]['content']==second

    def fixture_actor_email(self,actor):
        from base import FIXTURE
        return FIXTURE[actor]['email']

    def _expanded_tags(self,variant):
        pid=self._ep();name=self.label('tag');tag=self._etag(name)
        tag_id=str(tag['_id'])
        assert any(x['_id']==tag_id and x['name']==name for x in self.api('GET','/tag').json())
        self.api('POST',f'/tag/{tag_id}/project/{pid}',expected=(204,))
        attached=next(x for x in self.api('GET','/tag').json() if x['_id']==tag_id)
        assert pid in attached['project_ids']
        assert self._ein(pid,{'tag':name})['id']==pid
        if variant in ('rename','rename_unicode'):
            new=('审核 ' if variant.endswith('unicode') else 'Renamed ')+self.label()
            self.api('POST',f'/tag/{tag_id}/rename',expected=(204,),json={'name':new})
            assert self._ein(pid,{'tag':new})['id']==pid
            assert self._ein(pid,{'tag':name}) is None
        if variant=='remove':
            self.api('DELETE',f'/tag/{tag_id}/project/{pid}',expected=(204,))
            assert self._ein(pid,{'tag':name}) is None
            assert self._ein(pid) is not None
        if variant=='color':
            self.api('POST',f'/tag/{tag_id}/edit',expected=(204,),json={'name':name,'color':'#3366ff'})
            assert next(x for x in self.api('GET','/tag').json() if x['_id']==tag_id)['color']=='#3366ff'

    def _expanded_compile(self,variant):
        marker=self.label('compile')
        if variant=='error_recovery':
            pid=self._ep({'main.tex':self.tex('\\UndefinedBenchmarkCommand').encode()})
            assert self.compile(pid)['status']=='stopped-on-first-error'
            self.set_doc(pid,self.root_state(pid)['rootDoc_id'],self.tex(marker))
        elif variant=='multifile':
            pid=self._ep({'main.tex':self.tex('\\input{part}').encode(),'part.tex':marker.encode()})
        else:
            body=marker+' $x^2+y^2=z^2$' if variant=='math' else marker
            pid=self._ep({'main.tex':self.tex(body).encode()})
        result=self.compile(pid);assert marker in self.pdf_text(result)
        if variant=='repeat':assert marker in self.pdf_text(self.compile(pid))
        assert marker.encode() in self.export(pid)['main.tex'] or variant=='multifile'

    def _expanded_project_rename(self,variant):
        pid=self._ep();old=self._ein(pid)['name']
        new=('审核 ' if variant.startswith('unicode') else 'Renamed ')+self.label('project')
        self.api('POST','/project/'+pid+'/settings',expected=(204,),json={'name':new})
        assert self.root_state(pid)['name']==new
        assert self._ein(pid)['name']==new
        assert self._ein(pid,{'search':new})['id']==pid
        assert not any(x['id']==pid and x['name']==old for x in self._elist())
        if variant=='rename_twice':
            newer='Second '+self.label('project')
            self.api('POST','/project/'+pid+'/settings',expected=(204,),json={'name':newer})
            assert self.root_state(pid)['name']==newer
            assert self._ein(pid,{'search':new}) is None
        if variant=='clone_after':
            cloned=self.api('POST','/Project/'+pid+'/clone',json={'projectName':'Copy '+new}).json()
            cid=str(cloned['project_id']);self._expanded_projects.append(cid)
            assert self._ein(cid)['name']=='Copy '+new
            assert self.export(cid)==self.export(pid)

    def _expanded_project_delete_restore(self,variant):
        assert variant=='delete'
        marker=self.label('durable');pid=self._ep({'main.tex':self.tex(marker).encode()})
        assert marker.encode() in self.export(pid)['main.tex']
        self.api('DELETE','/Project/'+pid)
        self._expanded_projects.remove(pid)
        assert self._ein(pid) is None
        assert all(str(x['_id'])!=pid for x in self.api('GET','/user/projects').json()['projects'])

    def _expanded_folder_rename(self,variant):
        pid=self._ep();root=self.root_state(pid)['rootFolder'][0]['_id']
        parent=self._efolder(pid,'parent')['_id'] if variant in ('nested','unicode_nested') else root
        folder=self._efolder(pid,'before',parent)
        doc=self._edoc(pid,'part.tex',folder['_id']);marker=self.label('folder')
        self.set_doc(pid,doc['_id'],marker)
        new='café' if variant.startswith('unicode') else 'after'
        self.api('POST',f'/project/{pid}/folder/{folder["_id"]}/rename',expected=(204,),json={'name':new})
        prefix=('parent/' if parent!=root else '')
        old=prefix+'before/part.tex';after=prefix+new+'/part.tex'
        exported=self.export(pid)
        assert old not in exported and exported[after].decode()==marker
        assert any(x['path'].lstrip('/')==after for x in self.entities(pid))

    def _expanded_file_denial(self,variant):
        pid=self._ep();root=self.root_state(pid)['rootFolder'][0]['_id']
        folder=self._efolder(pid,'source')
        doc=self._edoc(pid,'protected.tex',folder['_id'])
        self.set_doc(pid,doc['_id'],'Protected '+self.label())
        before=self.export(pid)
        if variant=='create':
            self.api('POST',f'/project/{pid}/doc',actor='outsider',expected=(403,),
                json={'name':'denied.tex','parent_folder_id':root})
        elif variant=='rename':
            self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/rename',actor='outsider',expected=(403,),
                json={'name':'denied.tex'})
        elif variant=='move':
            self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/move',actor='outsider',expected=(403,),
                json={'folder_id':root})
        elif variant=='delete':
            self.api('DELETE',f'/project/{pid}/doc/{doc["_id"]}',actor='outsider',expected=(403,))
        assert self.export(pid)==before
        # Valid owner counterpart proves the object and endpoint remain usable.
        self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/rename',expected=(204,),
            json={'name':'owner-renamed.tex'})
        assert 'source/owner-renamed.tex' in self.export(pid)

    def _expanded_tags_bulk(self,variant):
        a=self._ep();b=self._ep();c=self._ep()
        tag=self._etag(self.label('bulk'));tid=str(tag['_id'])
        self.api('POST',f'/tag/{tid}/projects',expected=(204,),json={'projectIds':[a,b]})
        selected={x['id'] for x in self._elist({'tag':tag['name']})}
        assert {a,b}<=selected and c not in selected
        assert not any(x['name']==tag['name'] for x in self.api('GET','/tag',actor='outsider').json())
        if variant in ('remove_one','remove_both','reattach'):
            self.api('POST',f'/tag/{tid}/projects/remove',expected=(204,),json={'projectIds':[a]})
            selected={x['id'] for x in self._elist({'tag':tag['name']})}
            assert a not in selected and b in selected
        if variant=='remove_both':
            self.api('DELETE',f'/tag/{tid}/project/{b}',expected=(204,))
            assert not {a,b,c}&{x['id'] for x in self._elist({'tag':tag['name']})}
        if variant=='reattach':
            self.api('POST',f'/tag/{tid}/project/{a}',expected=(204,))
            assert {a,b}<={x['id'] for x in self._elist({'tag':tag['name']})}

    def _expanded_realtime_versions(self,variant):
        pid=self._ep();doc=self.root_state(pid)['rootDoc_id']
        initial=self.export(pid)['main.tex']
        first='First '+self.label();second='Second '+self.label()
        self.set_doc(pid,doc,first)
        assert self._etext(pid)==first
        if variant in ('two_updates','reconnect','compile_after'):
            self.set_doc(pid,doc,second)
            assert self._etext(pid)==second and first not in self._etext(pid)
        if variant=='reconnect':
            from suite import Realtime
            client=Realtime(self,pid)
            try:
                lines,version,*_=client.call('joinDoc',doc,-1,{})
                assert '\n'.join(lines)==second and version>=2
            finally:client.close()
        if variant=='compile_after':
            self.set_doc(pid,doc,self.tex(second))
            assert second in self.pdf_text(self.compile(pid))
        assert initial!=self.export(pid)['main.tex']

    def _expanded_ui_project_create(self,variant):
        from base import FIXTURE
        name=('审核 ' if variant.startswith('unicode') else 'Browser ')+self.label('project')
        template='example' if variant.endswith('example') else 'blank'
        self.browser('ui_new_project',name=name,template=template,account=FIXTURE['owner'])
        matches=[x for x in self._elist({'search':name}) if x['name']==name]
        assert len(matches)==1
        pid=matches[0]['id'];self._expanded_projects.append(pid)
        assert 'main.tex' in self.export(pid)
        assert self.root_state(pid)['name']==name

    def _expanded_ui_project_state(self,variant):
        from base import FIXTURE
        pid=self._ep({'main.tex':self.tex(self.label('state')).encode()})
        name=self._ein(pid)['name']
        kind='ui_archive' if variant.startswith('archive') else 'ui_trash'
        self.browser(kind,pid=pid,name=name,account=FIXTURE['owner'])
        field='archived' if kind=='ui_archive' else 'trashed'
        assert self._ein(pid)[field] is True
        assert self._ein(pid,{field:True})['id']==pid
        assert all(str(x['_id'])!=pid for x in self.api('GET','/user/projects').json()['projects'])
        if variant.endswith('restore'):
            self.api('DELETE',('/Project/'+pid+'/archive') if field=='archived' else ('/project/'+pid+'/trash'))
            assert self._ein(pid)[field] is False
            assert 'main.tex' in self.export(pid)

    def _expanded_ui_file_create(self,variant):
        from base import FIXTURE
        pid=self._ep();is_folder=variant.startswith('folder')
        name=('café' if is_folder else 'café.tex') if variant.endswith('unicode') else ('chapters' if is_folder else 'chapter.tex')
        self.browser('ui_new_folder' if is_folder else 'ui_new_file',
            pid=pid,name=name,account=FIXTURE['owner'])
        state=self.root_state(pid)['rootFolder'][0]
        if is_folder:
            assert any(x['name']==name for x in state['folders'])
            assert name not in self.export(pid)
        else:
            assert any(x['name']==name for x in state['docs'])
            assert self.export(pid)[name]==b''

    def _expanded_ui_file_rename(self,variant):
        from base import FIXTURE
        pid=self._ep();old='before.tex';new='café.tex' if variant=='unicode' else 'after.tex'
        doc=self._edoc(pid,old);marker=self.label('ui-rename')
        self.set_doc(pid,doc['_id'],marker)
        self.browser('ui_rename_file',pid=pid,old=old,name=new,account=FIXTURE['owner'])
        exported=self.export(pid)
        assert old not in exported and exported[new].decode()==marker
        assert any(x['path'].lstrip('/')==new for x in self.entities(pid))

    def _expanded_ui_file_delete(self,variant):
        from base import FIXTURE
        pid=self._ep();name='gone.tex';doc=self._edoc(pid,name)
        self.set_doc(pid,doc['_id'],'Delete '+self.label())
        assert name in self.export(pid)
        self.browser('ui_delete_file',pid=pid,name=name,account=FIXTURE['owner'])
        assert name not in self.export(pid)
        assert all(x['path'].lstrip('/')!=name for x in self.entities(pid))

    def _expanded_ui_chat(self,variant):
        from base import FIXTURE
        pid=self._ep();message=('审核 ' if variant=='unicode' else 'Browser chat ')+self.label()
        self.browser('ui_chat',pid=pid,message=message,account=FIXTURE['owner'])
        messages=self.api('GET','/project/'+pid+'/messages').json()
        assert any(x['content']==message and x['user']['email']==FIXTURE['owner']['email'] for x in messages)

    def _expanded_ui_compile(self,variant):
        from base import FIXTURE
        marker=self.label('ui-pdf')
        files={'main.tex':self.tex('\\input{part}').encode(),'part.tex':marker.encode()} if variant=='multifile' else {'main.tex':self.tex(marker).encode()}
        pid=self._ep(files)
        self.browser('ui_compile',pid=pid,account=FIXTURE['owner'])
        assert marker in self.pdf_text(self.compile(pid))
        assert self.export(pid)==files

    def _expanded_ui_share(self,variant):
        from base import FIXTURE
        pid=self._ep();self.browser('ui_share',pid=pid,account=FIXTURE['owner'])
        tokens=self.api('GET','/project/'+pid+'/tokens').json()
        assert tokens['readAndWrite'] and tokens['readAndWriteHashPrefix']
        if variant=='collaborator_grant':
            grant=self.api('POST','/'+tokens['readAndWrite']+'/grant',actor='collaborator',
                json={'confirmedByUser':True,'tokenHashPrefix':tokens['readAndWriteHashPrefix']}).json()
            assert grant['redirect']=='/project/'+pid
            assert self.api('GET','/project/'+pid+'/entities',actor='collaborator').json()['project_id']==pid

    def _eshare(self,pid,actor='collaborator',level='readAndWrite'):
        self.api('POST',f'/project/{pid}/settings/admin',expected=(204,),
            json={'publicAccessLevel':'tokenBased'})
        tokens=self.api('GET',f'/project/{pid}/tokens').json()
        token=tokens[level]
        prefix=tokens[level+'HashPrefix']
        grant_path=('/read/' if level=='readOnly' else '/')+token+'/grant'
        granted=self.api('POST',grant_path,actor=actor,
            json={'confirmedByUser':True,'tokenHashPrefix':prefix}).json()
        assert granted['redirect']=='/project/'+pid
        return tokens

    def _expanded_access_matrix(self,variant):
        marker=self.label('private');pid=self._ep({'main.tex':self.tex(marker).encode()})
        path=f'/project/{pid}'
        before=self.export(pid)
        if variant=='entities':self.api('GET',path+'/entities',actor='outsider',expected=(403,))
        elif variant=='download':self.api('GET',path+'/download/zip',actor='outsider',expected=(403,))
        elif variant=='clone':self.api('POST',path+'/clone',actor='outsider',expected=(403,),json={'projectName':self.label('bad-copy')})
        elif variant=='compile':self.api('POST',path+'/compile',actor='outsider',expected=(403,),json={'stopOnFirstError':True})
        elif variant=='chat':self.api('POST',path+'/messages',actor='outsider',expected=(403,),json={'content':'No access','client_id':self.label()})
        elif variant=='settings':self.api('POST',path+'/settings',actor='outsider',expected=(403,),json={'name':'Stolen'})
        assert self.export(pid)==before
        assert self._ein(pid)['name']==self.root_state(pid)['name']
        assert marker in self.pdf_text(self.compile(pid))

    def _expanded_shared_edit(self,variant):
        pid=self._ep();state=self.root_state(pid);doc=state['rootDoc_id']
        self._eshare(pid)
        assert self.api('GET',f'/project/{pid}/entities',actor='collaborator').json()['project_id']==pid
        marker='Shared '+self.label()
        if variant in ('edit','edit_compile','revoke','private'):
            self.set_doc(pid,doc,self.tex(marker),actor='collaborator')
            assert marker in self._etext(pid)
        if variant=='create_doc':
            root=state['rootFolder'][0]['_id']
            new=self.api('POST',f'/project/{pid}/doc',actor='collaborator',
                json={'name':'shared.tex','parent_folder_id':root}).json()
            self.set_doc(pid,new['_id'],marker,actor='collaborator')
            assert self._etext(pid,'shared.tex')==marker
        if variant=='edit_compile':assert marker in self.pdf_text(self.compile(pid))
        if variant in ('revoke','private'):
            member=next(m for m in self.root_state(pid)['members'] if m['email']==self.fixture_actor_email('collaborator'))
            self.api('DELETE',f'/project/{pid}/users/{member["_id"]}',expected=(204,))
            self.api('POST',f'/project/{pid}/settings/admin',expected=(204,),json={'publicAccessLevel':'private'})
            self.api('GET',f'/project/{pid}/entities',actor='collaborator',expected=(403,))
            self.api('POST',f'/project/{pid}/doc',actor='collaborator',expected=(403,),
                json={'name':'denied.tex','parent_folder_id':state['rootFolder'][0]['_id']})
            assert marker in self._etext(pid)
            if variant=='private':
                self.api('GET',f'/project/{pid}/download/zip',actor='collaborator',expected=(403,))
                self.api('POST',f'/Project/{pid}/clone',actor='collaborator',expected=(403,),
                    json={'projectName':self.label('denied-copy')})
                assert marker in self._etext(pid)

    def _expanded_shared_readonly(self,variant):
        pid=self._ep({'main.tex':self.tex(self.label('readonly')).encode()})
        state=self.root_state(pid);root=state['rootFolder'][0]['_id']
        self._eshare(pid,level='readOnly')
        assert self.api('GET',f'/project/{pid}/entities',actor='collaborator').json()['project_id']==pid
        assert self.api('GET',f'/project/{pid}/download/zip',actor='collaborator').content[:2]==b'PK'
        before=self.export(pid)
        if variant=='create_doc':
            self.api('POST',f'/project/{pid}/doc',actor='collaborator',expected=(403,),
                json={'name':'denied.tex','parent_folder_id':root})
        elif variant=='create_folder':
            self.api('POST',f'/project/{pid}/folder',actor='collaborator',expected=(403,),
                json={'name':'denied','parent_folder_id':root})
        elif variant=='rename':
            self.api('POST',f'/project/{pid}/doc/{state["rootDoc_id"]}/rename',actor='collaborator',expected=(403,),
                json={'name':'denied.tex'})
        elif variant=='settings':
            self.api('POST',f'/project/{pid}/settings',actor='collaborator',expected=(403,),
                json={'name':'denied'})
        assert self.export(pid)==before

    def _expanded_collab_chat(self,variant):
        pid=self._ep();self._eshare(pid)
        path=f'/project/{pid}/messages'
        first='Owner '+self.label();second=('审核 ' if variant=='unicode' else 'Collaborator ')+self.label()
        self.api('POST',path,expected=(204,),json={'content':first,'client_id':self.label('owner')})
        self.api('POST',path,actor='collaborator',expected=(204,),
            json={'content':second,'client_id':self.label('collab')})
        owner=self.api('GET',path).json();collaborator=self.api('GET',path,actor='collaborator').json()
        assert [x['content'] for x in owner[:2]]==[second,first]
        assert [x['content'] for x in collaborator[:2]]==[second,first]
        assert owner[0]['user']['email']==self.fixture_actor_email('collaborator')
        if variant=='revoke':
            member=next(m for m in self.root_state(pid)['members'] if m['email']==self.fixture_actor_email('collaborator'))
            self.api('DELETE',f'/project/{pid}/users/{member["_id"]}',expected=(204,))
            self.api('POST',f'/project/{pid}/settings/admin',expected=(204,),json={'publicAccessLevel':'private'})
            self.api('GET',path,actor='collaborator',expected=(403,))
            self.api('POST',path,actor='collaborator',expected=(403,),json={'content':'Denied','client_id':self.label()})
            assert [x['content'] for x in self.api('GET',path).json()[:2]]==[second,first]
        if variant=='limit':
            assert self.api('GET',path+'?limit=1').json()[0]['content']==second

    def _expanded_compile_failure(self,variant):
        failures={
            'unknown_command':'\\UndefinedBenchmarkCommand',
            'missing_input':'\\input{missing-benchmark-file}',
            'bad_environment':'\\begin{undefinedbenchmark}X\\end{undefinedbenchmark}',
            'bad_math':'$x^2',
        }
        pid=self._ep({'main.tex':self.tex(failures[variant]).encode()})
        before=self.export(pid)['main.tex']
        bad=self.compile(pid)
        assert bad['status']=='stopped-on-first-error'
        assert self.export(pid)['main.tex']==before
        marker='Recovered '+self.label()
        self.set_doc(pid,self.root_state(pid)['rootDoc_id'],self.tex(marker))
        assert marker in self.pdf_text(self.compile(pid))

    def _expanded_tag_filter(self,variant):
        target=self._ep();control=self._ep()
        tag=self._etag(self.label('filter'));tid=str(tag['_id'])
        self.api('POST',f'/tag/{tid}/project/{target}',expected=(204,))
        assert self._ein(target,{'tag':tag['name']})['id']==target
        assert self._ein(control,{'tag':tag['name']}) is None
        if variant=='search_combo':
            name=self._ein(target)['name']
            assert self._ein(target,{'tag':tag['name'],'search':name})['id']==target
            assert self._ein(control,{'tag':tag['name'],'search':name}) is None
        elif variant=='archive_combo':
            self.api('POST',f'/Project/{target}/archive')
            assert self._ein(target,{'tag':tag['name'],'archived':True})['id']==target
            assert self._ein(control,{'tag':tag['name'],'archived':True}) is None
        elif variant=='trash_combo':
            self.api('POST',f'/project/{target}/trash')
            assert self._ein(target,{'tag':tag['name'],'trashed':True})['id']==target
            assert self._ein(control,{'tag':tag['name'],'trashed':True}) is None
        elif variant=='remove_tag':
            self.api('DELETE',f'/tag/{tid}/project/{target}',expected=(204,))
            assert self._ein(target,{'tag':tag['name']}) is None
            assert self._ein(target) is not None

    def _expanded_ui_edit(self,variant):
        from base import FIXTURE
        pid=self._ep();marker=self.label('ui-edit')
        if variant=='math':body=marker+' $x^2+y^2=z^2$'
        elif variant=='section':body='\\section{'+marker+'} Section body'
        elif variant=='multiline':body=marker+'\\par Second paragraph'
        else:body=marker
        content=self.tex(body)
        self.browser('edit_document',pid=pid,content=content,account=FIXTURE['owner'])
        deadline=time.monotonic()+30
        while marker not in self._etext(pid):
            assert time.monotonic()<deadline,'UI edit did not persist'
            time.sleep(.5)
        actual=self._etext(pid)
        assert actual.rstrip('\n')==content.rstrip('\n') and actual.endswith('\n'),(repr(actual[:200]),repr(content[:200]))
        pdf=self.pdf_text(self.compile(pid))
        assert marker in pdf,(marker,pdf[:300])
        if variant=='second_edit':
            newer=self.tex('Second '+marker)
            self.browser('edit_document',pid=pid,content=newer,account=FIXTURE['owner'])
            deadline=time.monotonic()+30
            while self._etext(pid).rstrip('\n')!=newer.rstrip('\n'):
                assert time.monotonic()<deadline,'Second UI edit did not persist'
                time.sleep(.5)
            assert 'Second '+marker in self.pdf_text(self.compile(pid))

    def _expanded_zip_clone_delta(self,variant):
        marker=self.label('copy-delta')
        files={'main.tex':self.tex(marker).encode(),'chapters/part.tex':b'Part one\n',
            'asset.bin':bytes(range(128))}
        source=self._ep(files)
        cloned=self.api('POST',f'/Project/{source}/clone',json={'projectName':self.label('copy')}).json()
        target=str(cloned['project_id']);self._expanded_projects.append(target)
        assert self.export(target)==files
        if variant=='source_edit':
            self.set_doc(source,self.root_state(source)['rootDoc_id'],self.tex('Source '+marker))
            assert self.export(target)==files
        elif variant=='clone_edit':
            self.set_doc(target,self.root_state(target)['rootDoc_id'],self.tex('Clone '+marker))
            assert self.export(source)==files
        elif variant=='clone_rename':
            state=self.root_state(target);folder=next(x for x in state['rootFolder'][0]['folders'] if x['name']=='chapters')
            doc=folder['docs'][0]
            self.api('POST',f'/project/{target}/doc/{doc["_id"]}/rename',expected=(204,),json={'name':'changed.tex'})
            assert 'chapters/changed.tex' in self.export(target)
            assert self.export(source)==files
        elif variant=='source_delete':
            state=self.root_state(source);folder=next(x for x in state['rootFolder'][0]['folders'] if x['name']=='chapters')
            self.api('DELETE',f'/project/{source}/folder/{folder["_id"]}',expected=(204,))
            assert self.export(target)==files
        elif variant=='binary_identity':
            assert self.export(source)['asset.bin']==self.export(target)['asset.bin']==bytes(range(128))

    def _expanded_project_filter_combo(self,variant):
        key=self.label('combo');target=self._ep();control=self._ep()
        self.api('POST',f'/project/{target}/settings',expected=(204,),json={'name':'Target '+key})
        self.api('POST',f'/project/{control}/settings',expected=(204,),json={'name':'Control '+key})
        filters={'search':key}
        if variant=='casefold':filters['search']=key.upper()
        if variant=='archived':
            self.api('POST',f'/Project/{target}/archive');filters['archived']=True
        if variant=='trashed':
            self.api('POST',f'/project/{target}/trash');filters['trashed']=True
        if variant=='tag':
            tag=self._etag(self.label('combo-tag'));self.api('POST',f'/tag/{tag["_id"]}/project/{target}',expected=(204,))
            filters['tag']=tag['name']
        matches={x['id'] for x in self._elist(filters)}
        assert target in matches
        if variant in ('archived','trashed','tag'):assert control not in matches
        else:assert control in matches
        assert self._ein(target)['name']=='Target '+key

    def _expanded_file_move_edit(self,variant):
        pid=self._ep();a=self._efolder(pid,'a');b=self._efolder(pid,'b')
        doc=self._edoc(pid,'part.tex',a['_id'])
        first='Before '+self.label();self.set_doc(pid,doc['_id'],first)
        self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/move',expected=(204,),json={'folder_id':b['_id']})
        second='After '+self.label();self.set_doc(pid,doc['_id'],second)
        exported=self.export(pid)
        assert 'a/part.tex' not in exported and exported['b/part.tex'].decode()==second
        if variant=='rename_after':
            self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/rename',expected=(204,),json={'name':'renamed.tex'})
            assert 'b/part.tex' not in self.export(pid) and self._etext(pid,'b/renamed.tex')==second
        if variant=='move_back':
            self.api('POST',f'/project/{pid}/doc/{doc["_id"]}/move',expected=(204,),
                json={'folder_id':a['_id']})
            assert self._etext(pid,'a/part.tex')==second
        if variant=='compile_after':
            self.set_doc(pid,self.root_state(pid)['rootDoc_id'],self.tex('\\input{b/part}'))
            # The moved doc content is plain text and appears in compiled PDF.
            assert second in self.pdf_text(self.compile(pid))

    def _expanded_tag_boundary(self,variant):
        pid=self._ep();name=self.label('boundary')
        before=self.api('GET','/tag').json()
        if variant=='create_empty':
            self.api('POST','/tag',expected=(400,),json={'name':''})
            assert self.api('GET','/tag').json()==before
            return
        tag=self._etag(name);tid=str(tag['_id'])
        if variant=='rename_empty':
            self.api('POST',f'/tag/{tid}/rename',expected=(400,),json={'name':''})
            assert next(x for x in self.api('GET','/tag').json() if x['_id']==tid)['name']==name
        elif variant=='edit_empty':
            self.api('POST',f'/tag/{tid}/edit',expected=(400,),json={'name':'','color':'#008800'})
            current=next(x for x in self.api('GET','/tag').json() if x['_id']==tid)
            assert current['name']==name and current['color']==tag['color']
        elif variant=='delete_attached':
            self.api('POST',f'/tag/{tid}/project/{pid}',expected=(204,))
            assert self._ein(pid,{'tag':name})['id']==pid
            self.api('DELETE',f'/tag/{tid}',expected=(204,));self._created_tags.remove(tid)
            assert all(x['_id']!=tid for x in self.api('GET','/tag').json())
            assert self._ein(pid,{'tag':name}) is None and self._ein(pid) is not None
        elif variant=='user_isolation':
            outsider=self.api('POST','/tag',actor='outsider',json={'name':name,'color':'#008800'}).json()
            try:
                assert outsider['_id']!=tid
                assert all(x['_id']!=tid for x in self.api('GET','/tag',actor='outsider').json())
                assert all(x['_id']!=outsider['_id'] for x in self.api('GET','/tag').json())
            finally:self.api('DELETE',f'/tag/{outsider["_id"]}',actor='outsider',expected=(204,))
        assert self._ein(pid) is not None
