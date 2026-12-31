"""Seal rebuilt engines at image build; verify all repository and boot inputs first."""
import hashlib
import json
from pathlib import Path

tests = Path('/tests')
path = tests / 'runtime-lock.json'
lock = json.loads(path.read_text())
lock['repository_lock_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
for base, key in [(tests, 'tests'), (Path('/opt/vm-assets'), 'assets')]:
    for row in lock[key]:
        file = base / row['path']
        if not file.is_file() or file.stat().st_size != row['size'] or hashlib.sha256(file.read_bytes()).hexdigest() != row['sha256']:
            raise RuntimeError('repository input differs: ' + key + '/' + row['path'])
for row in lock['engines']:
    file = Path(row['path'])
    row.update(size=file.stat().st_size, mode=oct(file.stat().st_mode & 0o777),
               sha256=hashlib.sha256(file.read_bytes()).hexdigest())
lock['build_record_sha256'] = hashlib.sha256(Path('/opt/qemu-build.json').read_bytes()).hexdigest()
lock['status'] = 'sealed during public-base image build; runtime lock verified before scoring'
path.write_text(json.dumps(lock, indent=2) + '\n')
