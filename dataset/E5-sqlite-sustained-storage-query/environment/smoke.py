"""Small public CLI observations, not a complete validation suite."""
from pathlib import Path
import subprocess
for arch in ('x86_64','aarch64'):
    binary=Path('/app/sqlite-rust/target')/(arch+'-unknown-linux-gnu')/'release/sqlite3'
    prefix=[] if arch=='x86_64' else ['qemu-aarch64-static','-R','2147483648','-L','/usr/aarch64-linux-gnu']
    p=subprocess.run(prefix+[str(binary),':memory:',
        'CREATE TABLE account(id INTEGER PRIMARY KEY, amount INTEGER); INSERT INTO account VALUES(1,25),(2,41); SELECT sum(amount) FROM account;'],capture_output=True,text=True)
    print(arch,'exit',p.returncode,'stdout',repr(p.stdout),'stderr',repr(p.stderr))
