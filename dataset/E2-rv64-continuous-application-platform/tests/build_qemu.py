"""Rebuild the official Ubuntu QEMU source plus the four recorded timer backports."""
import hashlib
import json
import subprocess
from pathlib import Path

root = Path('/opt/qemu-source')
lock = json.loads((root / 'LOCK.json').read_text())
for row in lock['files']:
    if hashlib.sha256((root / row['file']).read_bytes()).hexdigest() != row['sha256']:
        raise RuntimeError('QEMU source checksum mismatch: ' + row['file'])
backport = json.loads((root / 'TIMER-BACKPORT.json').read_text())
patch = root / 'qemu-8.2.2-ubuntu1.18-timer-backport.patch'
if hashlib.sha256(patch.read_bytes()).hexdigest() != backport['patch_sha256']:
    raise RuntimeError('timer patch checksum mismatch')
source = Path('/source')
subprocess.run(['dpkg-source', '--no-check', '-x', str(root / 'qemu_8.2.2+ds-0ubuntu1.18.dsc'), str(source)], check=True)
for row in backport['files']:
    if hashlib.sha256((source / row['path']).read_bytes()).hexdigest() != row['before_sha256']:
        raise RuntimeError('distro patchset differs: ' + row['path'])
subprocess.run(['patch', '-p1', '-i', str(patch)], cwd=source, check=True)
for row in backport['files']:
    if hashlib.sha256((source / row['path']).read_bytes()).hexdigest() != row['after_sha256']:
        raise RuntimeError('backport differs: ' + row['path'])
build = Path('/build')
build.mkdir()
args = [str(source / 'configure'), '--target-list=riscv64-softmmu', '--without-default-features',
        '--enable-tcg', '--enable-slirp', '--enable-fdt', '--enable-pixman', '--disable-docs',
        '--disable-guest-agent', '--disable-tools', '--disable-user', '--disable-werror',
        '--disable-debug-info', '--disable-download', '--disable-install-blobs',
        '--prefix=/usr', '--datadir=/usr/share/qemu']
subprocess.run(args, cwd=build, check=True)
subprocess.run(['ninja', '-j8', 'qemu-system-riscv64'], cwd=build, check=True)
(build / 'BUILD.json').write_text(json.dumps({'configure': args, 'source': lock,
    'timer_backport': backport, 'binary_sha256': hashlib.sha256((build / 'qemu-system-riscv64').read_bytes()).hexdigest()}, indent=2) + '\n')
