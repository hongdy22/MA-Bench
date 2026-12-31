#!/usr/bin/env python3
"""Public deterministic recipe; no candidate build scripts or external crates."""
import argparse
import json
from pathlib import Path
import subprocess

TARGETS = {"x86_64": ("x86_64-unknown-linux-gnu", "cc"),
           "aarch64": ("aarch64-unknown-linux-gnu", "aarch64-linux-gnu-gcc-12")}

def build(source, out, arch, support):
    triple, cc = TARGETS[arch]
    source, out, support = map(lambda p: Path(p).resolve(), (source, out, support))
    out.mkdir(parents=True, exist_ok=True)
    records = []
    def run(args):
        p = subprocess.run(args, cwd=out, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        records.append({"argv": list(map(str,args)), "exit": p.returncode, "output": p.stdout})
        return p.returncode == 0
    run([cc, "-fPIC", "-O2", "-I"+str(support/"raw"), "-c", str(support/"bridge.c"), "-o", str(out/"bridge.o")])
    rust = ["/usr/local/rustup/toolchains/1.85.1-x86_64-unknown-linux-gnu/bin/rustc", "--edition=2021", "--target", triple, "-C", "linker="+cc,
            "-C", "opt-level=2", "-C", "panic=abort"]
    ok = run(rust + ["--crate-name", "sqlite3", "--crate-type=rlib,staticlib", str(source/"lib.rs"), "--out-dir", str(out)])
    if ok:
        run([cc, "-shared", "-Wl,-soname,libsqlite3.so.0", "-Wl,--whole-archive", str(out/"libsqlite3.a"),
             "-Wl,--no-whole-archive", str(out/"bridge.o"), "-o", str(out/"libsqlite3.so"), "-lpthread", "-ldl", "-lm"])
        run(["ar", "r", str(out/"libsqlite3.a"), str(out/"bridge.o")])
        for binary in ("sqlite3", "sqldiff"):
            run(rust + ["--crate-name", binary+"_cli", str(source/("bin/"+binary+".rs")), "--extern",
                        "sqlite3="+str(out/"libsqlite3.rlib"), "-C", "link-arg="+str(out/"bridge.o"), "-o", str(out/binary)])
    (out/"build-record.json").write_text(json.dumps(records, indent=2)+"\n")
    return records

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=Path("/app/sqlite-rust/src"))
    p.add_argument("--out",type=Path,default=Path("/app/sqlite-rust/target"))
    p.add_argument("--support",type=Path,default=Path("/opt/contract"))
    p.add_argument("--arch",choices=TARGETS)
    a=p.parse_args(); failed=False
    for arch in ([a.arch] if a.arch else TARGETS):
        for rec in build(a.source,a.out/TARGETS[arch][0]/"release",arch,a.support):
            print(rec["output"],end=""); failed |= rec["exit"]!=0
    raise SystemExit(int(failed))
