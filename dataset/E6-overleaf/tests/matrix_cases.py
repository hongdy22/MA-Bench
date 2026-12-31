"""Combinatorial CE workflows with observable business dimensions.

Every matrix row is an isolated project, a concrete operation and an exact
public-state oracle.  The dimensions are protocol input classes, tree shape,
actor permission and transition, not run-specific seeds or titles.
"""


DOC_TEXT = {
    'ascii': 'Plain document content.\n',
    'cjk': '中文段落与日本語の行。\n',
    'emoji': 'Emoji 🧪 🌍 🚀 end.\n',
    'accent': 'Résumé café naïve piñata.\n',
    'lf_lines': 'First line\n\nThird line\n',
    'crlf_lines': 'First line\r\nSecond line\r\n',
    'tabs': 'first\tsecond\tthird\n',
    'markdown': '# Heading\n\n- [ ] pending\n- [x] done\n',
    'tex_source': '\\section{A section}\n$x^2+y^2=z^2$\n',
    'json_source': '{"enabled":true,"count":42,"items":[1,2]}\n',
    'empty': '',
    'long': ('0123456789abcdef\n' * 512),
}
DOC_TOPOLOGIES = ('root', 'child', 'grandchild', 'unicode_folder', 'sibling')
DOC_MUTATIONS = ('create', 'rename', 'move', 'delete', 'edit')
DOC_ACTORS = ('owner', 'editor', 'readonly', 'outsider')
ZIP_PAYLOADS = {
    'zero': b'', 'ascii': b'Portable bytes\n', 'lf': b'first\nsecond\n',
    'crlf': b'first\r\nsecond\r\n',
    'utf8_cjk': '中文文件\n'.encode(), 'utf8_emoji': 'Asset 🧪 🌍\n'.encode(),
    'nul_prefix': b'\x00abc\x00xyz', 'all_octets': bytes(range(256)),
    'png_signature': b'\x89PNG\r\n\x1a\n' + bytes(range(64)),
    'pdf_signature': b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n',
    'repeated_64k': bytes(range(256)) * 256,
    'high_bits': bytes(range(128, 256)) * 4,
}
ZIP_PATHS = {
    'root': 'asset.bin', 'child': 'images/asset.bin',
    'grandchild': 'images/raw/asset.bin',
    'unicode_folder': '资料/asset.bin', 'sibling': 'left/asset.bin',
}
ZIP_OPERATIONS = ('clone', 'rename', 'move', 'delete', 'source_rename', 'copy_delete')
FOLDER_TOPOLOGIES = ('root', 'nested', 'deep', 'unicode_parent', 'sibling')
FOLDER_OPERATIONS = ('rename', 'move', 'delete', 'rename_twice', 'move_back', 'delete_recreate')
COMPILER_FORMS = {
    'plain': '@MARK@',
    'section': '\\section{@MARK@} Section tail',
    'subsection': '\\section{Outer}\\subsection{@MARK@}',
    'macro': '\\newcommand{\\benchmarker}{@MARK@}\\benchmarker',
    'conditional': '\\ifnum 2>1 @MARK@\\else Wrong branch\\fi',
    'enumerate': '\\begin{enumerate}\\item @MARK@\\item Second item\\end{enumerate}',
    'itemize': '\\begin{itemize}\\item @MARK@\\item Second item\\end{itemize}',
    'tabular': '\\begin{tabular}{ll}Left & @MARK@\\\\ Next & Value\\end{tabular}',
    'verbatim': '\\begin{verbatim}\n@MARK@\n\\end{verbatim}',
    'math_text': '$x^2 + y^2 = z^2$\\par @MARK@',
}
COMPILER_TOPOLOGIES = ('inline', 'one_file', 'nested', 'two_file', 'deep')
COMPILER_OPERATIONS = ('build', 'error_recover', 'edit_rebuild', 'clone_build')
CHAT_CONTENT = {
    'ascii': 'Message @TOKEN@', 'cjk': '中文消息 @TOKEN@',
    'accent': 'Résumé café @TOKEN@', 'emoji': '🧪 🌍 @TOKEN@',
    'multiline': 'first line\nsecond line @TOKEN@',
    'markdown': '**bold** `code` @TOKEN@',
    'link': '[link](https://example.invalid/path) @TOKEN@',
    'html': '<b>literal</b> @TOKEN@',
    'crlf': 'first\r\nsecond @TOKEN@',
    'tabs': 'one\ttwo\t@TOKEN@',
    'punctuation': '"quotes" /? #& @TOKEN@',
    'long': '0123456789abcdef' * 256 + ' @TOKEN@',
}
CHAT_COUNTS = (1, 2, 3, 4)
CHAT_FETCHES = ('full', 'limit_one', 'limit_two')
TAG_NAMES = {
    'ascii': 'Research', 'cjk': '研究', 'accent': 'Café',
    'emoji': '🧪 Research', 'spaces': 'Two words',
    'hyphen': 'release-2026', 'mixed_case': 'CamelCase_2',
    'long': 'Label' + 'x' * 16,
}
TAG_ASSOCIATIONS = ('one', 'two', 'three', 'alternating', 'archived', 'trashed')
TAG_TRANSITIONS = ('attach', 'rename', 'detach', 'delete')
UI_FILE_NAMES = {
    'tex': 'chapter.tex', 'bib': 'sources.bib', 'image_ext': 'diagram.png',
    'markdown': 'notes.md', 'no_ext': 'README', 'spaces': 'draft notes.tex',
    'cjk': '章节.tex', 'accent': 'résumé.tex',
}
UI_FOLDER_NAMES = {
    'ascii': 'chapters', 'spaces': 'draft notes', 'cjk': '章节',
    'accent': 'résumé', 'hyphen': 'figures-2026', 'mixed': 'Part_Two',
}
UI_CONTENT_CLASSES = ('ascii', 'cjk', 'emoji', 'accent', 'lf_lines',
                      'crlf_lines', 'tabs', 'markdown', 'tex_source', 'json_source')
UI_CHAT_CLASSES = ('ascii', 'cjk', 'accent', 'emoji', 'multiline',
                   'markdown', 'html', 'tabs', 'punctuation')
UI_COMPILE_FORMS = ('plain', 'section', 'subsection', 'macro', 'conditional',
                    'enumerate', 'itemize', 'tabular', 'math_text')
UI_EDIT_FORMS = ('plain', 'section', 'subsection', 'macro', 'conditional',
                 'enumerate', 'itemize', 'math_text')


def stored_document_text(value):
    """The reference OT bridge normalizes CRLF and stores UTF-16 surrogates.

    Its ZIP encoder replaces each half of a non-BMP pair separately.  This is
    established by gold observation, not inferred from candidate output.
    """
    return ''.join('\ufffd\ufffd' if ord(ch) > 0xffff else ch
                   for ch in value.replace('\r\n', '\n'))


class MatrixMixin:
    def run(self):
        try:
            return super().run()
        finally:
            cleanup_errors = []
            for pid in getattr(self, '_matrix_shared_projects', {}).values():
                try:
                    self.api('DELETE', '/Project/' + pid, expected=(200, 404, 410))
                except Exception as exc:
                    cleanup_errors.append(f'shared project {pid}: {type(exc).__name__}: {exc}')
            for pid, _ in getattr(self, '_matrix_zip_templates', {}).values():
                try:
                    self.api('DELETE', '/Project/' + pid, expected=(200, 404, 410))
                except Exception as exc:
                    cleanup_errors.append(f'ZIP template {pid}: {type(exc).__name__}: {exc}')
            template = getattr(self, '_matrix_doc_template', None)
            if template is not None:
                try:
                    self.api('DELETE', '/Project/' + template, expected=(200, 404, 410))
                except Exception as exc:
                    cleanup_errors.append(f'doc template {template}: {type(exc).__name__}: {exc}')
            # BaseSuite records per-case traces before shared fixture cleanup.
            # Include these final public DELETEs in the retained run evidence.
            if getattr(self, 'trace', None) is not None:
                import json
                (self.output/'trace.json').write_text(json.dumps(self.trace, indent=2))
                if cleanup_errors:
                    (self.output/'cleanup_errors.json').write_text(
                        json.dumps(cleanup_errors, indent=2) + '\n')

    def matrix_case(self, scenario, **dimensions):
        self._matrix_scenario = scenario
        self._matrix_dimensions = dimensions
        self._matrix_resource_cleanup = []
        self._matrix_shared_case = False
        # Reuse the proven isolated-project/tag cleanup, including failure paths.
        problem = None
        try:
            return self.expanded_case('matrix_dispatch', None)
        except Exception as exc:
            problem = exc
            raise
        finally:
            if self._matrix_shared_case:
                errors = []
                for pid, kind, entity_id in reversed(self._matrix_resource_cleanup):
                    try:
                        self.api('DELETE', f'/project/{pid}/{kind}/{entity_id}',
                                 expected=(204, 404))
                    except Exception as exc:
                        errors.append(f'{kind}/{entity_id}: {exc}')
                if errors and problem is None:
                    raise AssertionError('Shared matrix cleanup: ' + '; '.join(errors))

    def _expanded_matrix_dispatch(self, _):
        getattr(self, '_matrix_' + self._matrix_scenario)(**self._matrix_dimensions)

    def _matrix_clone_doc_project(self):
        template = getattr(self, '_matrix_doc_template', None)
        if template is None:
            template = self.zip_project({'main.tex': self.tex('Main control').encode()})
            self._matrix_doc_template = template
        copied = self.api('POST', '/Project/' + template + '/clone',
                          json={'projectName': self.label('matrix-project')}).json()
        pid = str(copied['project_id'])
        assert pid != template
        self._expanded_projects.append(pid)
        assert self.export(pid)['main.tex'] == self.tex('Main control').encode()
        return pid

    def _matrix_shared_doc_project(self, actor):
        pool = getattr(self, '_matrix_shared_projects', None)
        if pool is None:
            pool = self._matrix_shared_projects = {}
        if actor not in pool:
            pid = self._matrix_clone_doc_project()
            self._expanded_projects.remove(pid)
            try:
                self._eshare(pid, level='readAndWrite' if actor == 'editor' else 'readOnly')
            except Exception:
                self._expanded_projects.append(pid)
                raise
            pool[actor] = pid
        self._matrix_shared_case = True
        return pool[actor]

    def _matrix_doc_location(self, pid, topology):
        root = self.root_state(pid)['rootFolder'][0]['_id']
        suffix = self.label('tree').split('-')[-1][:10]
        def folder(name, parent):
            created = self._efolder(pid, name + '-' + suffix, parent)
            self._matrix_resource_cleanup.append((pid, 'folder', created['_id']))
            return created['_id'], name + '-' + suffix + '/'
        if topology == 'root':
            return root, ''
        if topology == 'child':
            return folder('chapters', root)
        if topology == 'grandchild':
            parent, prefix = folder('chapters', root)
            child, nested = folder('part', parent)
            return child, prefix + nested
        if topology == 'unicode_folder':
            return folder('资料', root)
        if topology == 'sibling':
            folder('right', root)
            return folder('left', root)
        raise ValueError(topology)

    def _matrix_shared_state(self, pid, doc):
        rows = self.entities(pid)
        paths = sorted((row['path'].lstrip('/'), row.get('_id')) for row in rows)
        text = self.read_doc(pid, doc['_id']) if doc is not None else None
        root = self.root_state(pid)['rootDoc_id']
        return paths, text, self.read_doc(pid, root)

    def _matrix_doc(self, content, topology, operation, actor):
        assert content in DOC_TEXT and topology in DOC_TOPOLOGIES
        assert operation in DOC_MUTATIONS and actor in DOC_ACTORS
        assert operation != 'edit' or (actor in ('owner', 'editor') and content != 'emoji')
        pid = (self._matrix_shared_doc_project(actor)
               if actor in ('editor', 'readonly') else self._matrix_clone_doc_project())
        parent, prefix = self._matrix_doc_location(pid, topology)
        text = DOC_TEXT[content]
        suffix = self.label('doc').split('-')[-1][:10]
        name = 'chapter-' + suffix + '.tex'
        renamed = 'renamed-' + suffix + '.tex'
        old_path = prefix + name
        doc = None
        if operation != 'create':
            doc = self._edoc(pid, name, parent)
            self._matrix_resource_cleanup.append((pid, 'doc', doc['_id']))
            self.set_doc(pid, doc['_id'], text)
            actual = (self.read_doc(pid, doc['_id']) if self._matrix_shared_case
                      else self.export(pid)[old_path].decode())
            assert actual == stored_document_text(text), (
                content, repr(actual), repr(stored_document_text(text)))
        if actor == 'editor':
            request_actor = 'collaborator'
        elif actor == 'readonly':
            request_actor = 'collaborator'
        elif actor == 'outsider':
            request_actor = 'outsider'
        else:
            request_actor = 'owner'
        writable = actor in ('owner', 'editor')
        before = (self._matrix_shared_state(pid, doc) if self._matrix_shared_case
                  else self.export(pid))
        destination = None
        destination_prefix = None
        if operation == 'move':
            destination, destination_prefix = self._matrix_doc_destination(pid)
            before = (self._matrix_shared_state(pid, doc) if self._matrix_shared_case
                      else self.export(pid))

        def act(as_actor):
            nonlocal doc
            if operation == 'create':
                created = self.api('POST', f'/project/{pid}/doc', actor=as_actor,
                    expected=(200,) if as_actor in ('owner', 'collaborator') and
                    (as_actor == 'owner' or writable) else (403,),
                    json={'name': name, 'parent_folder_id': parent})
                if created.status_code == 200:
                    new_id = created.json()['_id']
                    doc = {'_id': new_id}
                    self._matrix_resource_cleanup.append((pid, 'doc', new_id))
                    self.set_doc(pid, new_id, text, actor=as_actor)
            elif operation == 'edit':
                self.set_doc(pid, doc['_id'], 'Edited: ' + text, actor=as_actor)
            elif operation == 'rename':
                self.api('POST', f'/project/{pid}/doc/{doc["_id"]}/rename', actor=as_actor,
                    expected=(204,) if as_actor == 'owner' or writable else (403,),
                    json={'name': renamed})
            elif operation == 'move':
                self.api('POST', f'/project/{pid}/doc/{doc["_id"]}/move', actor=as_actor,
                    expected=(204,) if as_actor == 'owner' or writable else (403,),
                    json={'folder_id': destination})
            elif operation == 'delete':
                self.api('DELETE', f'/project/{pid}/doc/{doc["_id"]}', actor=as_actor,
                    expected=(204,) if as_actor == 'owner' or writable else (403,))

        act(request_actor)
        if not writable:
            after_denial = (self._matrix_shared_state(pid, doc) if self._matrix_shared_case
                            else self.export(pid))
            assert after_denial == before, 'Denied action mutated project state'
            # Same exact operation succeeds for owner; the negative cannot pass
            # merely because this endpoint is permanently broken.
            act('owner')
        exported = None if self._matrix_shared_case else self.export(pid)
        paths = {entity['path'].lstrip('/') for entity in self.entities(pid)}
        if operation == 'delete':
            assert old_path not in paths and 'main.tex' in paths
            if exported is not None:assert old_path not in exported
        else:
            new_path = (destination_prefix + name if operation == 'move' else
                        prefix + renamed if operation == 'rename' else old_path)
            expected_text = stored_document_text('Edited: ' + text if operation == 'edit' else text)
            actual = (self.read_doc(pid, doc['_id']) if self._matrix_shared_case
                      else exported[new_path].decode())
            assert actual == expected_text, (content, operation, repr(actual), repr(expected_text))
            assert new_path in paths
            if operation in ('rename', 'move'):
                assert old_path not in paths
                if exported is not None:assert old_path not in exported
        if self._matrix_shared_case:
            assert self.read_doc(pid, self.root_state(pid)['rootDoc_id']) == self.tex('Main control')
        else:
            assert exported['main.tex'] == before['main.tex']

    def _matrix_doc_destination(self, pid):
        suffix = self.label('destination').split('-')[-1][:10]
        name = 'destination-' + suffix
        result = self._efolder(pid, name)
        self._matrix_resource_cleanup.append((pid, 'folder', result['_id']))
        return result['_id'], name + '/'

    def _matrix_zip_template(self, payload):
        pool = getattr(self, '_matrix_zip_templates', None)
        if pool is None:
            pool = self._matrix_zip_templates = {}
        if payload not in pool:
            data = ZIP_PAYLOADS[payload]
            files = {'main.tex': self.tex('ZIP control').encode(),
                     **{path: data for path in ZIP_PATHS.values()},
                     'right/control.txt': b'Surviving sibling\n'}
            pid = self.zip_project(files)
            pool[payload] = (pid, files)
            assert self.export(pid) == files
        return pool[payload]

    def _matrix_clone(self, pid):
        created = self.api('POST', '/Project/' + pid + '/clone',
                           json={'projectName': self.label('matrix-clone')}).json()
        other = str(created['project_id'])
        assert other != pid
        self._expanded_projects.append(other)
        return other

    def _matrix_zip(self, payload, topology, operation, actor):
        assert payload in ZIP_PAYLOADS and topology in ZIP_PATHS
        assert operation in ZIP_OPERATIONS and actor in ('owner', 'outsider')
        template, files = self._matrix_zip_template(payload)
        source = self._matrix_clone(template)
        copy = self._matrix_clone(source)
        assert self.export(source) == files and self.export(copy) == files
        path = ZIP_PATHS[topology]
        before_source = self.export(source)
        before_copy = self.export(copy)

        if operation == 'clone':
            if actor == 'outsider':
                self.api('POST', '/Project/' + source + '/clone', actor='outsider',
                         expected=(403,), json={'projectName': self.label('denied')})
            assert self.export(source) == before_source
            assert self.export(copy) == before_copy
            assert source != copy and source != template and copy != template
            return

        target = copy if operation in ('rename', 'copy_delete') else source
        assert path in {row['path'].lstrip('/') for row in self.entities(target)}
        tree = self.root_state(target)['rootFolder'][0]
        parts = path.split('/')
        for component in parts[:-1]:
            tree = next(folder for folder in tree['folders'] if folder['name'] == component)
        eid = next(file['_id'] for file in tree['fileRefs'] if file['name'] == parts[-1])
        if operation == 'move':
            folder = self._efolder(target, 'destination')
            destination = folder['_id']
            # Folder ZIP entries are ignored by export; the file map is unchanged.
            assert self.export(target) == (before_copy if target == copy else before_source)
        else:
            destination = None

        def act(as_actor):
            endpoint = f'/project/{target}/file/{eid}'
            expected = (204,) if as_actor == 'owner' else (403,)
            if operation in ('rename', 'source_rename'):
                self.api('POST', endpoint + '/rename', actor=as_actor, expected=expected,
                         json={'name': 'renamed.bin'})
            elif operation == 'move':
                self.api('POST', endpoint + '/move', actor=as_actor, expected=expected,
                         json={'folder_id': destination})
            else:
                self.api('DELETE', endpoint, actor=as_actor, expected=expected)

        if actor == 'outsider':
            act('outsider')
            assert self.export(source) == before_source
            assert self.export(copy) == before_copy
        act('owner')
        updated = dict(before_copy if target == copy else before_source)
        data = updated.pop(path)
        if operation in ('rename', 'source_rename'):
            parent = path.rsplit('/', 1)[0] + '/' if '/' in path else ''
            updated[parent + 'renamed.bin'] = data
        elif operation == 'move':
            updated['destination/asset.bin'] = data
        assert self.export(target) == updated
        if target == source:
            assert self.export(copy) == before_copy
        else:
            assert self.export(source) == before_source
        assert path not in {row['path'].lstrip('/') for row in self.entities(target)}

    def _matrix_folder(self, content, topology, operation, actor):
        assert content in DOC_TEXT and topology in FOLDER_TOPOLOGIES
        assert operation in FOLDER_OPERATIONS and actor in ('owner', 'outsider')
        pid = self._matrix_clone_doc_project()
        root = self.root_state(pid)['rootFolder'][0]['_id']
        parent = root
        prefix = ''
        if topology in ('nested', 'deep', 'sibling'):
            outer = self._efolder(pid, 'outer', root)
            parent = outer['_id']
            prefix = 'outer/'
        if topology == 'deep':
            middle = self._efolder(pid, 'middle', parent)
            parent = middle['_id']
            prefix += 'middle/'
        elif topology == 'unicode_parent':
            outer = self._efolder(pid, '资料', root)
            parent = outer['_id']
            prefix = '资料/'
        if topology == 'sibling':
            sibling = self._efolder(pid, 'sibling', parent)
            control = self._edoc(pid, 'control.tex', sibling['_id'])
            self.set_doc(pid, control['_id'], 'Surviving sibling\n')
        folder = self._efolder(pid, 'target', parent)
        doc = self._edoc(pid, 'leaf.tex', folder['_id'])
        self.set_doc(pid, doc['_id'], DOC_TEXT[content])
        old = prefix + 'target/leaf.tex'
        expected_content = stored_document_text(DOC_TEXT[content]).encode()
        before = self.export(pid)
        assert before[old] == expected_content
        destination = None
        if operation in ('move', 'move_back'):
            destination = self._efolder(pid, 'destination', root)['_id']
            assert self.export(pid) == before

        def transition(as_actor):
            endpoint = f'/project/{pid}/folder/{folder["_id"]}'
            status = (204,) if as_actor == 'owner' else (403,)
            if operation in ('rename', 'rename_twice'):
                self.api('POST', endpoint + '/rename', actor=as_actor,
                         expected=status, json={'name': 'after'})
                if as_actor == 'owner' and operation == 'rename_twice':
                    assert self.export(pid)[prefix + 'after/leaf.tex'] == expected_content
                    self.api('POST', endpoint + '/rename', expected=(204,),
                             json={'name': 'final'})
            elif operation in ('move', 'move_back'):
                self.api('POST', endpoint + '/move', actor=as_actor,
                         expected=status, json={'folder_id': destination})
                if as_actor == 'owner' and operation == 'move_back':
                    assert self.export(pid)['destination/target/leaf.tex'] == expected_content
                    self.api('POST', endpoint + '/move', expected=(204,),
                             json={'folder_id': root})
            else:
                self.api('DELETE', endpoint, actor=as_actor, expected=status)
                if as_actor == 'owner' and operation == 'delete_recreate':
                    recreated = self._efolder(pid, 'target', parent)
                    fresh = self._edoc(pid, 'newleaf.tex', recreated['_id'])
                    self.set_doc(pid, fresh['_id'], 'Recreated: ' + DOC_TEXT[content])

        if actor == 'outsider':
            transition('outsider')
            assert self.export(pid) == before
        transition('owner')
        after = self.export(pid)
        expected = dict(before)
        expected.pop(old)
        if operation == 'rename':
            new = prefix + 'after/leaf.tex'
            expected[new] = expected_content
        elif operation == 'rename_twice':
            new = prefix + 'final/leaf.tex'
            expected[new] = expected_content
        elif operation == 'move':
            new = 'destination/target/leaf.tex'
            expected[new] = expected_content
        elif operation == 'move_back':
            new = 'target/leaf.tex'
            expected[new] = expected_content
        elif operation == 'delete_recreate':
            new = prefix + 'target/newleaf.tex'
            expected[new] = stored_document_text('Recreated: ' + DOC_TEXT[content]).encode()
        assert after == expected, (operation, topology, content, set(after) ^ set(expected))
        paths = {row['path'].lstrip('/') for row in self.entities(pid)}
        assert old not in paths or (operation == 'move_back' and old == new)
        if operation not in ('delete',):
            assert new in paths

    def _matrix_compile_layout(self, pid, form, topology, marker):
        root_state = self.root_state(pid)
        main_id = root_state['rootDoc_id']
        body = COMPILER_FORMS[form].replace('@MARK@', marker)
        part_id = None
        part_path = None
        if topology == 'inline':
            main = self.tex(body)
        else:
            parent = root_state['rootFolder'][0]['_id']
            if topology in ('nested', 'deep'):
                folder = self._efolder(pid, 'chapters', parent)
                parent = folder['_id']
                part_path = 'chapters/'
                if topology == 'deep':
                    inner = self._efolder(pid, 'deep', parent)
                    parent = inner['_id']
                    part_path += 'deep/'
            else:
                part_path = ''
            part = self._edoc(pid, 'part.tex', parent)
            part_id = part['_id']
            self.set_doc(pid, part_id, body)
            part_path += 'part.tex'
            main_body = '\\input{' + part_path.removesuffix('.tex') + '}'
            if topology == 'two_file':
                tail = self._edoc(pid, 'tail.tex')
                self.set_doc(pid, tail['_id'], 'Tail witness ' + self.label('tail'))
                main_body += '\\input{tail}'
            main = self.tex(main_body)
        self.set_doc(pid, main_id, main)
        exported = self.export(pid)
        assert exported['main.tex'].decode() == main
        if part_path is not None:
            assert exported[part_path].decode() == body
        return main_id, part_id, part_path, body, exported

    def _matrix_compile(self, form, topology, operation, actor):
        assert form in COMPILER_FORMS and topology in COMPILER_TOPOLOGIES
        assert operation in COMPILER_OPERATIONS and actor in ('owner', 'outsider')
        pid = self._matrix_clone_doc_project()
        token = self.label('compile')
        old_marker = 'Before ' + token
        new_marker = 'After ' + token
        main_id, part_id, part_path, body, initial = self._matrix_compile_layout(
            pid, form, topology, old_marker)
        if actor == 'outsider':
            if operation == 'clone_build':
                self.api('POST', '/Project/' + pid + '/clone', actor='outsider',
                         expected=(403,), json={'projectName': self.label('denied')})
            else:
                self.api('POST', f'/project/{pid}/compile', actor='outsider',
                         expected=(403,), json={'stopOnFirstError': True})
            assert self.export(pid) == initial

        if operation == 'error_recover':
            self.set_doc(pid, main_id, self.tex('\\UndefinedBenchmarkCommand'))
            bad = self.compile(pid)
            assert bad['status'] == 'stopped-on-first-error'
            self.set_doc(pid, main_id, initial['main.tex'].decode())

        first = self.pdf_text(self.compile(pid))
        assert old_marker in first and 'Wrong branch' not in first
        if form in ('enumerate', 'itemize'):
            assert 'Second item' in first
        if form == 'subsection':assert 'Outer' in first
        if form == 'tabular':assert 'Left' in first and 'Value' in first
        if topology == 'two_file':assert 'Tail witness' in first

        if operation == 'edit_rebuild':
            replacement = COMPILER_FORMS[form].replace('@MARK@', new_marker)
            if part_id is not None:
                self.set_doc(pid, part_id, replacement)
            else:
                self.set_doc(pid, main_id, self.tex(replacement))
            second = self.pdf_text(self.compile(pid))
            assert new_marker in second and old_marker not in second
            after = self.export(pid)
            assert after[part_path if part_path else 'main.tex'].decode() == (
                replacement if part_id is not None else self.tex(replacement))
        elif operation == 'clone_build':
            copy = self._matrix_clone(pid)
            assert self.export(copy) == initial
            replacement = COMPILER_FORMS[form].replace('@MARK@', new_marker)
            if part_id is not None:
                self.set_doc(pid, part_id, replacement)
            else:
                self.set_doc(pid, main_id, self.tex(replacement))
            assert new_marker in self.pdf_text(self.compile(pid))
            cloned_text = self.pdf_text(self.compile(copy))
            assert old_marker in cloned_text and new_marker not in cloned_text
            assert self.export(copy) == initial
        else:
            assert self.export(pid) == initial

    def _matrix_chat(self, content, count, placement, fetch, actor):
        assert content in CHAT_CONTENT and count in CHAT_COUNTS
        assert placement in ('first', 'last') and fetch in CHAT_FETCHES
        assert actor in ('owner', 'outsider')
        assert count != 1 or (placement == 'first' and fetch == 'full')
        assert count != 2 or fetch != 'limit_two'
        pid = self._matrix_clone_doc_project()
        path = '/project/' + pid + '/messages'
        assert self.api('GET', path).json() == []
        token = self.label('chat')
        target = CHAT_CONTENT[content].replace('@TOKEN@', token)
        controls = ['Control ' + token + ' ' + str(index) for index in range(count - 1)]
        sent = ([target] + controls) if placement == 'first' else (controls + [target])
        if actor == 'outsider':
            self.api('POST', path, actor='outsider', expected=(403,),
                     json={'content': 'Denied ' + token, 'client_id': self.label('denied')})
            self.api('GET', path, actor='outsider', expected=(403,))
            assert self.api('GET', path).json() == []
        prior_sent = []
        for index, message in enumerate(sent):
            self._matrix_send_message(path, message,
                                      self.label('client') + '-' + str(index), prior_sent)
            prior_sent.append(message)
        expected = list(reversed(sent))
        full = self.api('GET', path).json()
        assert len(full) == count and [row['content'] for row in full] == expected
        assert all(row['user']['email'] == self.fixture_actor_email('owner') for row in full)
        if fetch != 'full':
            limit = 1 if fetch == 'limit_one' else 2
            page = self.api('GET', path + '?limit=' + str(limit)).json()
            assert len(page) == limit and [row['content'] for row in page] == expected[:limit]
        assert target in expected and expected.count(target) == 1

    def _matrix_send_message(self, path, message, client_id, prior_sent):
        import time
        deadline = time.monotonic() + 90
        while True:
            response = self.api('POST', path, expected=(204, 429),
                                json={'content': message, 'client_id': client_id})
            if response.status_code == 204:
                return
            assert response.text.startswith('Rate limit reached')
            assert [row['content'] for row in self.api('GET', path).json()] == \
                list(reversed(prior_sent)), 'Rejected chat post had a side effect'
            assert time.monotonic() < deadline, 'Chat posting rate limit did not clear'
            time.sleep(2)

    def _matrix_tag_write(self, method, path, tag_id, **kwargs):
        import time
        def state():
            row = next((row for row in self.api('GET', '/tag').json()
                        if str(row['_id']) == tag_id), None)
            if row is None:
                return None
            return (row['name'], row.get('color'), tuple(sorted(row['project_ids'])))

        before = state()
        deadline = time.monotonic() + 90
        while True:
            response = self.api(method, path, expected=(204, 429), **kwargs)
            if response.status_code == 204:
                return
            assert response.text.startswith('Rate limit reached')
            assert state() == before, 'Rejected tag write had a side effect'
            assert time.monotonic() < deadline, 'Tag write rate limit did not clear'
            time.sleep(2)

    def _matrix_tag(self, name_class, association, transition, channel):
        assert name_class in TAG_NAMES and association in TAG_ASSOCIATIONS
        assert transition in TAG_TRANSITIONS and channel in ('single', 'bulk')
        number = {'one': 1, 'two': 2, 'three': 3, 'alternating': 2,
                  'archived': 1, 'trashed': 1}[association]
        target = [self._matrix_clone_doc_project() for _ in range(number)]
        controls = [self._matrix_clone_doc_project()
                    for _ in range(2 if association == 'alternating' else 1)]
        tag_name = TAG_NAMES[name_class] + ' ' + self.label('tag')
        tag = self._etag(tag_name)
        tag_id = str(tag['_id'])
        if channel == 'single':
            for pid in target:
                self._matrix_tag_write('POST', f'/tag/{tag_id}/project/{pid}', tag_id)
        else:
            self._matrix_tag_write('POST', f'/tag/{tag_id}/projects', tag_id,
                                   json={'projectIds': target})

        def attached():
            found = next(row for row in self.api('GET', '/tag').json() if str(row['_id']) == tag_id)
            assert found['name'] == tag_name
            assert set(found['project_ids']) == set(target)
            assert not set(controls) & set(found['project_ids'])
            return found

        attached()
        assert all(str(row['_id']) != tag_id for row in self.api('GET', '/tag', actor='outsider').json())
        if association == 'archived':
            self.api('POST', '/Project/' + target[0] + '/archive')
            assert self._ein(target[0], {'archived': True})['id'] == target[0]
        elif association == 'trashed':
            self.api('POST', '/project/' + target[0] + '/trash')
            assert self._ein(target[0], {'trashed': True})['id'] == target[0]

        if transition == 'rename':
            new = 'Renamed ' + tag_name
            self._matrix_tag_write('POST', f'/tag/{tag_id}/rename', tag_id,
                                   json={'name': new})
            rows = self.api('GET', '/tag').json()
            assert any(str(row['_id']) == tag_id and row['name'] == new and
                       set(row['project_ids']) == set(target) for row in rows)
            assert not any(str(row['_id']) == tag_id and row['name'] == tag_name for row in rows)
        elif transition == 'detach':
            self._matrix_tag_write('DELETE', f'/tag/{tag_id}/project/{target[0]}', tag_id)
            rows = self.api('GET', '/tag').json()
            found = next(row for row in rows if str(row['_id']) == tag_id)
            assert set(found['project_ids']) == set(target[1:])
            assert target[0] not in found['project_ids']
        elif transition == 'delete':
            self._matrix_tag_write('DELETE', '/tag/' + tag_id, tag_id)
            self._created_tags.remove(tag_id)
            assert not any(str(row['_id']) == tag_id for row in self.api('GET', '/tag').json())
            for pid in target + controls:
                if pid == target[0] and association in ('archived', 'trashed'):
                    state = {'archived': True} if association == 'archived' else {'trashed': True}
                    assert self._ein(pid, state)['id'] == pid
                else:
                    assert 'main.tex' in self.export(pid)
        else:
            attached()

    def _matrix_ui(self, workflow, variant, context):
        """A browser write followed by independent public API/ZIP/PDF state."""
        from base import FIXTURE
        account = FIXTURE['owner']
        pid = self._matrix_clone_doc_project()
        before = self.export(pid)
        if workflow == 'create_file':
            assert context == 'root' and variant in UI_FILE_NAMES
            name = UI_FILE_NAMES[variant]
            self.browser('ui_new_file', pid=pid, name=name, account=account)
            after = self.export(pid)
            assert after == {**before, name: b''}
            assert any(row['path'].lstrip('/') == name for row in self.entities(pid))
        elif workflow == 'create_folder':
            assert context == 'root' and variant in UI_FOLDER_NAMES
            name = UI_FOLDER_NAMES[variant]
            self.browser('ui_new_folder', pid=pid, name=name, account=account)
            state = self.root_state(pid)['rootFolder'][0]
            assert sum(row['name'] == name for row in state['folders']) == 1
            assert self.export(pid) == before
        elif workflow == 'rename_file':
            assert variant in UI_CONTENT_CLASSES and context in ('ascii', 'unicode')
            name = 'before.tex'
            target = 'after.tex' if context == 'ascii' else '改名.tex'
            source = DOC_TEXT[variant]
            doc = self._edoc(pid, name)
            self.set_doc(pid, doc['_id'], source)
            baseline = self.export(pid)
            self.browser('ui_rename_file', pid=pid, old=name,
                         name=target, account=account)
            after = self.export(pid)
            assert name not in after and after[target] == baseline[name]
            assert {k: v for k, v in after.items() if k != target} == \
                {k: v for k, v in baseline.items() if k != name}
        elif workflow == 'delete_file':
            assert variant in UI_CONTENT_CLASSES and context in ('single', 'sibling')
            name = 'deleted.tex'
            doc = self._edoc(pid, name)
            self.set_doc(pid, doc['_id'], DOC_TEXT[variant])
            if context == 'sibling':
                sibling = self._edoc(pid, 'keep.tex')
                self.set_doc(pid, sibling['_id'], 'Keep sibling')
            baseline = self.export(pid)
            assert name in baseline
            self.browser('ui_delete_file', pid=pid, name=name, account=account)
            after = self.export(pid)
            assert after == {key: val for key, val in baseline.items() if key != name}
            assert all(row['path'].lstrip('/') != name for row in self.entities(pid))
        elif workflow == 'chat':
            assert variant in UI_CHAT_CLASSES and context in ('empty', 'one_prior', 'three_prior')
            path = '/project/' + pid + '/messages'
            token = self.label('ui-chat')
            prior_count = {'empty': 0, 'one_prior': 1, 'three_prior': 3}[context]
            prior = ['Prior ' + token + ' ' + str(i) for i in range(prior_count)]
            for i, message in enumerate(prior):
                self._matrix_send_message(path, message, token + '-' + str(i), prior[:i])
            message = CHAT_CONTENT[variant].replace('@TOKEN@', token)
            self.browser('ui_chat', pid=pid, message=message, account=account)
            rows = self.api('GET', path).json()
            assert [row['content'] for row in rows] == [message] + list(reversed(prior))
            assert all(row['user']['email'] == account['email'] for row in rows)
            assert self.export(pid) == before
        elif workflow == 'compile':
            assert variant in UI_COMPILE_FORMS and context in ('inline', 'part')
            marker = self.label('ui-pdf')
            source = COMPILER_FORMS[variant].replace('@MARK@', marker)
            main = self.root_state(pid)['rootFolder'][0]['docs'][0]['_id']
            if context == 'inline':
                self.set_doc(pid, main, self.tex(source))
            else:
                part = self._edoc(pid, 'part.tex')
                self.set_doc(pid, part['_id'], source)
                self.set_doc(pid, main, self.tex('\\input{part}'))
            baseline = self.export(pid)
            self.browser('ui_compile', pid=pid, account=account)
            assert marker in self.pdf_text(self.compile(pid))
            assert self.export(pid) == baseline
        elif workflow == 'edit':
            assert variant in UI_EDIT_FORMS and context in ('fresh', 'after_api_edit')
            main = self.root_state(pid)['rootFolder'][0]['docs'][0]['_id']
            if context == 'after_api_edit':
                self.set_doc(pid, main, self.tex('Old ' + self.label('old')))
            marker = self.label('ui-edit')
            content = self.tex(COMPILER_FORMS[variant].replace('@MARK@', marker))
            self.browser('edit_document', pid=pid, content=content, account=account)
            import time
            deadline = time.monotonic() + 30
            while marker not in self._etext(pid):
                assert time.monotonic() < deadline, 'Browser edit did not persist'
                time.sleep(.5)
            actual = self._etext(pid)
            assert actual.rstrip('\n') == content.rstrip('\n') and actual.endswith('\n'), \
                (repr(actual[:200]), repr(content[:200]))
            assert marker in self.pdf_text(self.compile(pid))
        elif workflow == 'project_state':
            assert variant in ('archive', 'trash') and context in ('plain', 'nested', 'multifile')
            if context == 'nested':
                folder = self._efolder(pid, 'chapters')
                self._edoc(pid, 'part.tex', folder['_id'])
            elif context == 'multifile':
                part = self._edoc(pid, 'notes.md')
                self.set_doc(pid, part['_id'], 'Secondary content')
            baseline = self.export(pid)
            name = self._ein(pid)['name']
            self.browser('ui_archive' if variant == 'archive' else 'ui_trash',
                         pid=pid, name=name, account=account)
            field = 'archived' if variant == 'archive' else 'trashed'
            assert self._ein(pid)[field] is True
            assert self._ein(pid, {field: True})['id'] == pid
            assert all(str(row['_id']) != pid for row in
                       self.api('GET', '/user/projects').json()['projects'])
            self.api('DELETE', '/Project/' + pid + '/archive' if field == 'archived'
                     else '/project/' + pid + '/trash')
            assert self._ein(pid)[field] is False
            assert self.export(pid) == baseline
        else:
            raise AssertionError('Unrecognized browser matrix workflow')
