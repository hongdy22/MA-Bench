"""Verify the official pinned QEMU/libvirt packages before installation."""
import hashlib
import json
from pathlib import Path

root = Path('/opt/engine-packages')
for row in json.loads((root / 'LOCK.json').read_text())['packages']:
    path = root / row['file']
    if path.stat().st_size != row['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
        raise RuntimeError('package checksum mismatch: ' + row['file'])
