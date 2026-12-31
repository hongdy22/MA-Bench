#!/usr/bin/env python3
"""Infrastructure probe, independent of every submission; any failure is unscored."""
import argparse,json,os,subprocess
from pathlib import Path

RUSTC="/usr/local/rustup/toolchains/1.85.1-x86_64-unknown-linux-gnu/bin/rustc"
TARGETS={
    "x86_64":("x86_64-unknown-linux-gnu","/usr/bin/cc",[]),
    "aarch64":("aarch64-unknown-linux-gnu","/usr/bin/aarch64-linux-gnu-gcc-12",
               ["/usr/bin/qemu-aarch64-static","-R","2147483648","-L","/usr/aarch64-linux-gnu"]),
}
def main():
    ap=argparse.ArgumentParser();ap.add_argument("output",type=Path);args=ap.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parent;records=[]
    for arch,(target,cc,prefix) in TARGETS.items():
        out=args.output/arch;out.mkdir(exist_ok=True)
        commands=[
          [RUSTC,"--edition=2021","--crate-type=staticlib","--target",target,
           "-C","panic=abort","-C","opt-level=2",str(root/"probe.rs"),"-o",str(out/"probe.a")],
          [cc,str(root/"probe.c"),str(out/"probe.a"),"-lpthread","-ldl","-lm","-o",str(out/"probe")],
          prefix+[str(out/"probe")]]
        for argv in commands:
            r=subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90)
            records.append(dict(arch=arch,argv=argv,exit=r.returncode,
                                stdout=r.stdout.decode(errors="replace"),stderr=r.stderr.decode(errors="replace")))
            (args.output/"probe.json").write_text(json.dumps(records,indent=2)+"\n")
            if r.returncode:raise RuntimeError("unscored toolchain infrastructure failure: "+arch)
        if r.stdout!=b"native-c-rust-abi-ok\n":raise RuntimeError("unscored ABI probe mismatch: "+arch)
    print("both targets executed the known-good mixed integer/FP/stack C-to-Rust probe")
if __name__=="__main__":main()
