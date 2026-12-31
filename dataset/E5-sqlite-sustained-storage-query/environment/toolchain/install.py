#!/usr/bin/env python3
"""Offline image construction only; every installed artifact is hash pinned."""
import hashlib,json,subprocess,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
lock=json.loads((ROOT/"LOCK.json").read_text())
for entry in lock["files"]:
    path=ROOT/"vendor"/entry["file"]
    if path.stat().st_size!=entry["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest()!=entry["sha256"]:
        raise SystemExit("toolchain checksum mismatch: "+path.name)
    if path.suffix==".deb":
        subprocess.run(["dpkg-deb","-x",str(path),"/"],check=True)
    else:
        with tarfile.open(path) as archive:
            prefix="rust-std-1.85.1-aarch64-unknown-linux-gnu/rust-std-aarch64-unknown-linux-gnu/"
            target=Path("/usr/local/rustup/toolchains/1.85.1-x86_64-unknown-linux-gnu")
            for member in archive.getmembers():
                if member.isfile() and member.name.startswith(prefix):
                    rel=Path(member.name[len(prefix):])
                    if ".." in rel.parts:raise SystemExit("unsafe toolchain archive")
                    dest=target/rel;dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes(archive.extractfile(member).read());dest.chmod(member.mode)
print("installed pinned Rust std, GCC cross compiler, glibc sysroot and QEMU-user")
