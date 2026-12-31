"""Cross-component workflows proposed for the Overleaf CE corpus.

Each case uses only the public HTTP, realtime and ZIP/PDF surfaces.  The
advanced_cases.json registry is stored separately from the core suite.
"""

from base import FIXTURE


class AdvancedMixin:
    def advanced_case(self, scenario):
        self._expanded_projects = []
        self._created_tags = []
        self._project_create_serial = 0
        problem = None
        try:
            getattr(self, '_advanced_' + scenario)()
        except Exception as exc:
            problem = exc
            raise
        finally:
            cleanup = []
            for tag in reversed(self._created_tags):
                try:
                    self.api('DELETE', '/tag/' + tag, expected=(204,))
                except Exception as exc:
                    cleanup.append(f'tag {tag}: {exc}')
            for pid in reversed(self._expanded_projects):
                try:
                    self.api('DELETE', '/Project/' + pid, expected=(200, 404, 410))
                except Exception as exc:
                    cleanup.append(f'project {pid}: {exc}')
            if cleanup and problem is None:
                raise AssertionError('Cleanup: ' + '; '.join(cleanup))

    def _advanced_clone_share_isolation(self):
        marker = self.label('source')
        source = self._ep({'main.tex': self.tex(marker).encode()})
        source_doc = self.root_state(source)['rootDoc_id']
        self._eshare(source, level='readAndWrite')
        source_edit = self.tex('Shared source ' + marker)
        self.set_doc(source, source_doc, source_edit, actor='collaborator')
        assert self.export(source)['main.tex'] == source_edit.encode()

        response = self.api('POST', '/Project/' + source + '/clone',
                            json={'projectName': self.label('copy')}).json()
        target = str(response['project_id'])
        self._expanded_projects.append(target)
        assert self.export(target)['main.tex'] == source_edit.encode()
        # Sharing a source does not implicitly give the collaborator access to
        # the owner's private copy.
        self.api('GET', f'/project/{target}/entities', actor='collaborator',
                 expected=(403,))
        self.api('POST', f'/project/{target}/doc', actor='collaborator',
                 expected=(403,), json={'name': 'denied.tex',
                                          'parent_folder_id': self.root_state(target)['rootFolder'][0]['_id']})
        assert 'denied.tex' not in self.export(target)

        self._eshare(target, level='readAndWrite')
        target_doc = self.root_state(target)['rootDoc_id']
        target_edit = self.tex('Independent copy ' + marker)
        self.set_doc(target, target_doc, target_edit, actor='collaborator')
        assert self.export(target)['main.tex'] == target_edit.encode()
        assert self.export(source)['main.tex'] == source_edit.encode()
        assert 'Independent copy ' + marker in self.pdf_text(self.compile(target))
        assert 'Shared source ' + marker in self.pdf_text(self.compile(source))

        source_member = next(m for m in self.root_state(source)['members']
                             if m['email'] == FIXTURE['collaborator']['email'])
        self.api('DELETE', f'/project/{source}/users/{source_member["_id"]}',
                 expected=(204,))
        self.api('POST', f'/project/{source}/settings/admin', expected=(204,),
                 json={'publicAccessLevel': 'private'})
        self.api('GET', f'/project/{source}/entities', actor='collaborator',
                 expected=(403,))
        assert self.api('GET', f'/project/{target}/entities',
                        actor='collaborator').json()['project_id'] == target
        assert self.export(target)['main.tex'] == target_edit.encode()
        assert self.export(source)['main.tex'] == source_edit.encode()

    def _advanced_tag_archive_restore_clone(self):
        source = self._ep({'main.tex': self.tex(self.label('tagged')).encode()})
        copy = str(self.api('POST', '/Project/' + source + '/clone',
                            json={'projectName': self.label('copy')}).json()['project_id'])
        self._expanded_projects.append(copy)
        tag = self._etag(self.label('classification'))
        tid = str(tag['_id'])
        self.api('POST', f'/tag/{tid}/project/{source}', expected=(204,))
        selected = {x['id'] for x in self._elist({'tag': tag['name']})}
        assert source in selected and copy not in selected
        self.api('POST', '/Project/' + source + '/archive')
        archived = {x['id'] for x in self._elist({'tag': tag['name'], 'archived': True})}
        assert source in archived and copy not in archived
        self.api('DELETE', '/Project/' + source + '/archive')
        restored = {x['id'] for x in self._elist({'tag': tag['name']})}
        assert source in restored and copy not in restored
        self.api('POST', f'/tag/{tid}/project/{copy}', expected=(204,))
        assert {source, copy} <= {x['id'] for x in self._elist({'tag': tag['name']})}
        self.api('DELETE', f'/tag/{tid}/project/{source}', expected=(204,))
        assert source not in {x['id'] for x in self._elist({'tag': tag['name']})}
        assert copy in {x['id'] for x in self._elist({'tag': tag['name']})}
        assert self.export(source) == self.export(copy)

    def _advanced_realtime_two_connections(self):
        from suite import Realtime

        pid = self._ep({'main.tex': self.tex(self.label('concurrent')).encode()})
        doc = self.root_state(pid)['rootDoc_id']
        self._eshare(pid, level='readAndWrite')
        owner = Realtime(self, pid, 'owner')
        collaborator = Realtime(self, pid, 'collaborator')
        try:
            owner_lines, owner_version, *_ = owner.call('joinDoc', doc, -1, {})
            collab_lines, collab_version, *_ = collaborator.call('joinDoc', doc, -1, {})
            assert owner_lines == collab_lines and owner_version == collab_version
            original = '\n'.join(owner_lines)
            insert_at = original.index('\\begin{document}\n') + len('\\begin{document}\n')
            owner_text = 'OWNER-' + self.label('a') + '\n'
            owner.call('applyOtUpdate', doc, {'v': owner_version,
                                              'op': [{'p': insert_at, 'i': owner_text}]})
            self._advanced_wait_ot(owner)
            # The second connection is already joined.  Its edit must observe
            # the owner's committed version and preserve that earlier prefix.
            refreshed, next_version, *_ = collaborator.call('joinDoc', doc, -1, {})
            assert '\n'.join(refreshed) == original[:insert_at] + owner_text + original[insert_at:]
            assert next_version > collab_version
            collab_text = 'COLLAB-' + self.label('b') + '\n'
            collaborator.call('applyOtUpdate', doc, {'v': next_version,
                                                     'op': [{'p': insert_at + len(owner_text),
                                                             'i': collab_text}]})
            self._advanced_wait_ot(collaborator)
            expected = original[:insert_at] + owner_text + collab_text + original[insert_at:]
        finally:
            collaborator.close()
            owner.close()
        assert self.read_doc(pid, doc) == expected
        assert self.export(pid)['main.tex'] == expected.encode()
        assert self.label('a') in self.pdf_text(self.compile(pid))
        assert self.label('b') in self.pdf_text(self.compile(pid))

    def _advanced_ui_edit_clone_compile(self):
        source = self._ep({'main.tex': self.tex('Before UI edit').encode()})
        marker = 'Browser cloned ' + self.label('content')
        edited = self.tex(marker)
        self.browser('edit_document', pid=source, content=edited,
                     account=FIXTURE['owner'])

        import time
        deadline = time.monotonic() + 30
        source_doc = self.root_state(source)['rootDoc_id']
        while self.read_doc(source, source_doc).rstrip('\n') != edited.rstrip('\n'):
            assert time.monotonic() < deadline, 'Browser edit not persisted'
            time.sleep(.5)
        assert self.export(source)['main.tex'].decode().rstrip('\n') == edited.rstrip('\n')

        copied = self.api('POST', '/Project/' + source + '/clone',
                          json={'projectName': self.label('browser-copy')}).json()
        target = str(copied['project_id'])
        self._expanded_projects.append(target)
        assert self.export(target)['main.tex'].decode().rstrip('\n') == edited.rstrip('\n')
        assert marker in self.pdf_text(self.compile(target))

        changed = self.tex('Only source changed ' + self.label('later'))
        self.set_doc(source, source_doc, changed)
        assert self.export(source)['main.tex'].decode().rstrip('\n') == changed.rstrip('\n')
        assert self.export(target)['main.tex'].decode().rstrip('\n') == edited.rstrip('\n')
        assert marker in self.pdf_text(self.compile(target))

    @staticmethod
    def _advanced_wait_ot(client):
        import json
        import time

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            packet = client.read()
            if packet.startswith('5:::') and json.loads(packet[4:])['name'] == 'otUpdateApplied':
                return
        raise TimeoutError('OT update not applied')
