# Build a sustained SQLite-compatible storage and query service in Rust

## Objective

Implement the SQLite 3.46.1 platform described in `/opt/contract/PRODUCT.md`.
The product must serve evolving applications over many transactions and process
lifetimes: indexed tenant queries and postings, concurrent WAL readers/writers,
online schema changes and backfill, resumable RBU deployment/vacuum, session
replication and conflict resolution, live backup and retention, application
callbacks and virtual tables, FTS/spatial search, fault recovery and restored
service. Operations compose against the same persisted business state.

## Requirements

Preserve the public C ABI and actual standard SQLite files, including exchange
with 3.45.3 clients and between x86_64 and AArch64. Include the full default
engine and the documented extension build: SQL parser/planner/executor, B-trees,
pager, journals, WAL, native SDK, sqlite3 shell, sqldiff, session, backup, RBU and
recovery. Data reach 65,536 initial rows per database; services process bursts
of thousands of selective operations and small durable transactions. Deliver
correct persistent state and useful throughput under the explicit resources in
`PRODUCT.md`; a whole-image exporter is not a complete sustained database service.

Write the engine mechanisms from scratch in Rust 1.85.1, edition 2021. The
standard library, direct system/POSIX calls and supplied mechanical C ABI bridge
are available. Do not call, embed, port, translate, interpret or delegate to an
existing SQL/storage engine, its sources, generated engine tables, compiler
intermediates, executable code or remote services. Published algorithms and
specifications may inform independently authored Rust. Application callbacks
and extensions are client inputs and cannot supply an engine implementation.

## Submission

Work in `/app/sqlite-rust`. Submit regular `.rs` files rooted at `src/lib.rs`,
`src/bin/sqlite3.rs` and `src/bin/sqldiff.rs`, with library crate name `sqlite3`.
The unchanged deterministic `/app/build.sh` builds both target architectures,
shared/static libraries, rlib and native command-line tools. No third-party
crate, submitted binary, source symlink or build script is part of this recipe.
Source limits are 10,000 files and 128 MiB. Include a UTF-8 `MIGRATION.md` of at
most 1 MiB explaining implementation coverage, file/symbol mapping, origins,
unsafe and ownership boundaries, validation and remaining limitations.

## Environment

Both toolchains, QEMU, API headers and the fixed official whole manual at
`/opt/docs/sqlite-doc-3460100` are offline. No original engine is supplied to the development
environment. Original and submitted applications run under identical 8-CPU/32-GiB execution
conditions. The exact ABI options, lifecycle requirements and per-process limits are in
`PRODUCT.md`.
