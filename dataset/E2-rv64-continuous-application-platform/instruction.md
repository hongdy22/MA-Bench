# Build a continuous RV64 application platform

## Objective

Build a continuous RV64 application platform. It must execute real RISC-V
programs and Linux guests, carry client/server traffic between guest network
interfaces, and preserve acknowledged application state through persistent
management, pause/resume, link recovery, snapshots, backups and live movement
between isolated nodes.

## Requirements

Ordinary support
libraries are allowed; the virtual machine and management service must be your
implementation.

## Submission

Put regular source files and `build.sh` in `/app/submission`. Running
`bash /submission/build.sh /build` must produce executable `/build/rvvm` and
`/build/service`. The service owns real guest computation, networking and durable
storage throughout their lifetimes. Submit source and build files only.

## Environment

Implement the complete profile in `/opt/rvvm/PLATFORM.md`. Public firmware,
kernel, guest applications with source, architecture references and original
libvirt protocol/XML documentation are under `/opt/rvvm`.
