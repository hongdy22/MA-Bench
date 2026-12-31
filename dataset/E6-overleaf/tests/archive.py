import gzip
import tarfile
import tempfile
from pathlib import PurePosixPath

def unpack(archive, destination):
    if archive.stat().st_size > 32 * 1024**2:
        raise ValueError('Archive exceeds 32 MiB')
    with tempfile.TemporaryFile() as decoded:
        total = 0
        with gzip.open(archive, 'rb') as source:
            while True:
                block = source.read(1024**2)
                if not block: break
                total += len(block)
                if total > 160 * 1024**2: raise ValueError('Tar stream exceeds 160 MiB')
                decoded.write(block)
        decoded.seek(0)
        _unpack_tar(decoded, destination)
    for script in ('build.sh', 'start.sh'):
        if not (destination / script).is_file():
            raise ValueError(f'Missing {script} at archive root')


def _unpack_tar(decoded, destination):
    with tarfile.open(fileobj=decoded, mode='r:') as tf:
        members = []
        for member in tf:
            members.append(member)
            if len(members) > 4096: raise ValueError('Too many archive entries')
        if len(members) > 4096 or sum(m.size for m in members) > 128 * 1024**2:
            raise ValueError('Expanded archive exceeds limits')
        seen = set()
        for m in members:
            p = PurePosixPath(m.name)
            if p.is_absolute() or '..' in p.parts or not (m.isfile() or m.isdir()):
                raise ValueError(f'Unsafe archive entry: {m.name}')
            if str(p) in seen:
                raise ValueError(f'Duplicate archive entry: {m.name}')
            seen.add(str(p))
        tf.extractall(destination, filter='data')
    for script in ('build.sh', 'start.sh'):
        if not (destination / script).is_file():
            raise ValueError(f'Missing {script} at archive root')
