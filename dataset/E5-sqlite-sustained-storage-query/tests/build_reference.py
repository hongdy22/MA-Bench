"""Build both pinned SQLite versions and architectures from checked source archives."""
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

ROOT = Path('/tests')
WORK = Path('/build-tmp/upstream')
LOCK = json.loads((ROOT / 'vendor/PROVENANCE.json').read_text())
DEFS = ['-D' + define for define in LOCK['build_defines']]
COMMANDS = []


def run(args):
    subprocess.run(args, check=True)
    COMMANDS.append(args)


WORK.mkdir(parents=True)
for entry in LOCK['archives']:
    archive = ROOT / 'vendor' / entry['name']
    if hashlib.sha256(archive.read_bytes()).hexdigest() != entry['sha256']:
        raise RuntimeError('upstream archive hash mismatch: ' + entry['name'])
    with zipfile.ZipFile(archive) as zipped:
        if any('..' in Path(name).parts or name.startswith('/') for name in zipped.namelist()):
            raise RuntimeError('unsafe upstream archive')
        zipped.extractall(WORK)
upstream = ROOT / 'upstream'
upstream.mkdir()
source = WORK / 'sqlite-src-3460100'
for name, relative in [('sqlite3recover.c', 'ext/recover/sqlite3recover.c'),
                       ('dbdata.c', 'ext/recover/dbdata.c'), ('sqldiff.c', 'tool/sqldiff.c')]:
    (upstream / name).write_bytes((source / relative).read_bytes())

for version in ('3460100', '3450300'):
    amalgamation = WORK / ('sqlite-amalgamation-' + version)
    for arch, cc in [('x86_64', 'cc'), ('aarch64', 'aarch64-linux-gnu-gcc-12')]:
        output = Path('/opt/truth') / version / arch
        output.mkdir(parents=True)
        obj = str(output / 'sqlite3.o')
        run([cc, '-O2', '-fPIC', *DEFS, '-c', str(amalgamation / 'sqlite3.c'), '-o', obj])
        run(['ar', 'rcs', str(output / 'libsqlite3.a'), obj])
        run([cc, '-O2', *DEFS, str(amalgamation / 'shell.c'), obj, '-o', str(output / 'sqlite3'), '-lpthread', '-ldl', '-lm'])
        objects = [obj]
        if version == '3460100':
            for module in ('sqlite3recover', 'dbdata'):
                extra = str(output / (module + '.o'))
                run([cc, '-O2', '-fPIC', '-DSQLITE_CORE', *DEFS, '-I' + str(ROOT / 'raw'), '-c', str(upstream / (module + '.c')), '-o', extra])
                run(['ar', 'r', str(output / 'libsqlite3.a'), extra])
                objects.append(extra)
            run([cc, '-O2', *DEFS, '-I' + str(ROOT / 'raw'), str(upstream / 'sqldiff.c'), str(output / 'libsqlite3.a'), '-o', str(output / 'sqldiff'), '-lpthread', '-ldl', '-lm'])
        run([cc, '-shared', *objects, '-o', str(output / 'libsqlite3.so'), '-lpthread', '-ldl', '-lm'])
        for file in [*objects, str(output / 'libsqlite3.a')]:
            Path(file).unlink()

Path('/opt/truth/build.json').write_text(json.dumps({'commands': COMMANDS, 'source': LOCK}, indent=2) + '\n')
# Remove system-provided engines; only the private source build is used.
for base in ('/usr/lib', '/usr/local/lib', '/usr/bin', '/usr/local/bin'):
    for file in Path(base).rglob('*sqlite*'):
        if file.is_file() or file.is_symlink():
            file.unlink()
