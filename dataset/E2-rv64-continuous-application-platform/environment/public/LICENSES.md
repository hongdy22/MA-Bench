The Debian Linux kernel and modules are GPL-2.0-only with per-file exceptions;
BusyBox is GPL-2.0-only. Their Debian copyright files are in `licenses/`.
OpenSBI is BSD-2-Clause with component notices. RISC-V manuals are CC-BY-4.0.
The virtio specification carries OASIS's document license. QEMU interface
specifications are distributed under QEMU's GPL-2.0-or-later and the included
COPYING/COPYING.LIB notices. SOURCES.json identifies the exact official source
and binary distributions, including corresponding source package checksums.
Public startup scripts, examples and freestanding guest sources are benchmark
authoring material under MIT. The emulator implementation is not supplied.

The authored SQLite ledger workload and net-ledger network application are MIT;
their notices, source and rebuild scripts are in guest-apps/. SQLite 3.46.1 is
public domain as stated in its complete amalgamation source. The shipped static
RISC-V application binaries link the GNU C library and GCC runtime libraries;
the compiler/runtime package copyright notices are retained under
/usr/share/doc in the public toolchain image. Source and build recipes permit
relinking the guest applications with replacement runtime libraries.
