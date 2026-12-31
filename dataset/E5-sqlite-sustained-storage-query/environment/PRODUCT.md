# SQLite-compatible Rust developer and operations sustained storage and query service (5.0)

Build the entire database engine from scratch in Rust, with SQLite 3.46.1
observable SQL, native interfaces and durable file interoperability. This includes
the parser/compiler/planner/executor, schema, B-trees, pager, rollback journal,
WAL, recovery, synchronization, POSIX VFS, native libraries, the batch sqlite3
shell and the sqldiff companion utility. This is a complete embedded database
and operations distribution for applications that ingest, evolve, replicate,
reconcile, archive and restore durable data across independent processes.
An SQL subset, an in-memory implementation, a one-way image exporter or a wrapper
around another engine does not complete the product. Incomplete implementations
may be submitted with their limitations stated accurately.

## Frozen specification and platform

The behavioral version is 3.46.1 with source ID `2024-08-13 09:16:08
c9c2ab54ba1f5f46360f1b4f35d849cd3f080e6fc2b6c60e91b16c63f69a1e33`.
The official versioned manual is installed at `/opt/docs/sqlite-doc-3460100`.
The unmodified C interface headers are `/opt/contract/raw/sqlite3.h` and
`sqlite3ext.h`; archive origins and hashes are `/opt/contract/vendor/PROVENANCE.json`.
Where the manual is silent, documented behavior of this version fixes the
contract; unspecified row ordering, physical page placement, addresses,
implementation counters and planner choice remain implementation freedoms.
The original engine is not installed in the development image.

Use stable Rust 1.85.1, edition 2021, for both `x86_64-unknown-linux-gnu` and
`aarch64-unknown-linux-gnu`. Both are Linux/glibc, little-endian LP64. Locale is C,
terminal text is UTF-8 and timezone is UTC. AArch64 programs run using QEMU-user
7.2 with the pinned glibc 2.36 sysroot and GCC 12.2 cross compiler; the exact offline
tool archive lock is `/opt/toolchain/LOCK.json`. Target-dependent ABI code is
allowed within the same submitted source tree.

The target is the full default engine, with these additional build options:

```
SQLITE_THREADSAFE=1
SQLITE_ENABLE_COLUMN_METADATA=1
SQLITE_ENABLE_FTS3=1
SQLITE_ENABLE_FTS3_PARENTHESIS=1
SQLITE_ENABLE_FTS4=1
SQLITE_ENABLE_FTS5=1
SQLITE_ENABLE_RTREE=1
SQLITE_ENABLE_MATH_FUNCTIONS=1
SQLITE_ENABLE_DBSTAT_VTAB=1
SQLITE_ENABLE_SESSION=1
SQLITE_ENABLE_PREUPDATE_HOOK=1
SQLITE_ENABLE_UNLOCK_NOTIFY=1
SQLITE_ENABLE_SNAPSHOT=1
SQLITE_ENABLE_RBU=1
SQLITE_ENABLE_DBPAGE_VTAB=1
```

JSON/JSONB, dynamic extension support and all other default core components are
included. There are no core omission macros. Windows, browser/WASM and other
non-POSIX backends, third-party ICU, proprietary encryption, Tcl developer tools
and interactive terminal editing/history are outside this Linux product.

## SQL and execution

Implement the complete grammar and semantics of the frozen build: lexical and
numeric syntax, parameter binding, expression precedence, SQLite storage
classes/affinity/coercions, collations and NULL semantics; scalar, aggregate,
window, math, date/time and JSON functions; joins including outer joins,
subqueries, compounds, recursive CTEs, grouping, ordering and windows. Support
DDL/DML, UPSERT, RETURNING, STRICT, generated columns, WITHOUT ROWID tables,
constraints, deferred foreign keys, triggers, views, temporary and attached
databases. Schema changes must update dependent objects and invalidate/reprepare
statements according to the documented interface.

Implement working query planning and execution with indexes, expression and
partial indexes, statistics, ANALYZE and optimization. A particular opcode VM,
join algorithm, internal table layout or EXPLAIN plan is not required. Honor
public limits and SQL/transaction error semantics, including primary/extended
codes, statement/transaction rollback and documented diagnostic behavior.
FTS3/4/5 must provide their tokenizers, querying and transactional index updates;
R-tree must provide its native virtual table and spatial semantics; session and
preupdate interfaces must provide interoperable changesets and conflict handling.

## Durable storage and concurrent transactions

Read and update ordinary upstream SQLite database files and write files that
upstream SQLite can reopen, modify and integrity-check. Support all standard
page sizes 512 through 65536, UTF-8 and both UTF-16 encodings, table and index
B-trees, overflow, freelists, pointer maps, VACUUM/auto-vacuum, attached databases,
metadata and persistent schema. Equivalent databases may allocate pages
differently. A proprietary serialized substitute for the database is insufficient.

Implement pager and POSIX file operations, sync ordering, rollback journaling,
BEGIN modes, commit/rollback, nested savepoints, deferred constraints and
multi-database transactions. Implement real WAL frames and shared index,
reader snapshots, writer exclusion, busy handling/timeouts, checkpoints and
reset. Readers and writers from independent candidate and upstream processes
must coordinate through the standard file/locking protocol. Serialized-mode
native threads and independent connections must be safe and obey isolation.

Recover upstream-created hot journals and committed WAL state after abrupt
process exit; incomplete transactions must not become committed. Files created
by the candidate must similarly recover in upstream processes. Preserve atomicity
and acknowledged durability at the documented synchronous settings when the VFS
honors synchronization. Handle I/O failure, full disks, interrupts, readonly
files and corruption using documented errors without exposing partial commits.
The public custom VFS interface must work, including application wrappers that
record actual I/O, supply alternate files or inject failures. Cross-process,
cross-target and 3.45.3/3.46.1 file exchange must work for features shared by those
versions. Newer-version-only syntax is not required of the older peer.

## Native interfaces and shell

Produce shared and static C libraries and a native `sqlite3` CLI. Implement all
public API entries available under the fixed build, with the unchanged headers.
This includes initialization/configuration, allocation, UTF-8/UTF-16 operations,
prepare/bind/step/reset/finalize, typed values and metadata, error/limit/status
APIs, mutexes, authorizers, progress/busy handlers, hooks, scalar/aggregate/window
callbacks, collations, VFS registration, virtual table modules, loadable application
extensions, backup, incremental blobs, serialize/deserialize, snapshots,
checkpoints and session changesets. Correct ownership, destructors, close versus
close_v2, callback lifetimes, allowed reentrancy and statement reprepare matter.
Counters whose documented values depend on implementation need valid meanings,
not equality with incidental upstream values.

C variadic and `va_list` APIs remain part of this product. `/opt/contract/bridge.c`
and `BRIDGE.md` define a supplied mechanical ABI adapter for stable Rust. It
retrieves typed arguments and forwards them to Rust hooks; Rust implements
configuration, formatting, allocation and all engine semantics. Do not replace
variadic functions with fixed signatures or move semantics into C. The bridge
is linked into both targets by the supplied build recipe.

The batch shell supports SQL arguments/stdin/files, opening databases, reading
scripts, bail/error exits, separators/null/headers, list/tabs/csv/json/quote/line/
column/table/box/markdown/html/insert/tcl modes, import/export, schema/table
inspection, dump/restore, backup, and commands supplied by the fixed upstream
shell build. Preserve deterministic stdout/stderr content, including binary/text
quoting and multiline CSV. Terminal editing/history, host shell commands, pipe
destinations and optional utilities absent from this build are not required.

## Companion tool and operational lifecycles

Produce a native `sqldiff` utility from the same Rust source tree and library,
compatible with the official 3.46.1 sqldiff command documented in the supplied
manual. Support SQL patches, `--primarykey`, `--schema`, `--summary`, `--table`,
`--transaction`, `--changeset FILE`, `--vtab`, `--rbu` and extension loading.
Generated SQL must transform the specified source according to the documented
mode; equivalent SQL spelling is free. Changesets are binary interoperable with
the session extension. The tool opens input files for reading and leaves them
unchanged. Existing unrelated destination state is governed by each mode's
published semantics. Diffing supported virtual tables operates on their logical
contents; physical shadow-table packing is an implementation detail.

Applications must be able to operate the distribution through real lifecycles:
restart an incremental backup while another connection commits; abandon a backup
without destroying its destination; expire and reopen incremental BLOB handles;
exchange streamed changesets with an independent upstream process in both
directions; compose, invert and rebase concurrent changes; drive writable virtual
table transactions/savepoints and callback reentrancy; coordinate shared-cache
locks through deferred unlock notification; migrate dependent schemas and
attached databases; retain reader snapshots across WAL resets; and archive or
restore relational schema and binary/Unicode contents using shell scripts.
Each of these follows the original manual and ABI rather than a new protocol.

## Resumable maintenance and data recovery

The distribution also implements the public RBU and recovery APIs in the original
`raw/sqlite3rbu.h` and `raw/sqlite3recover.h`, linked into the same native libraries.
RBU is a storage operation, not an SQL-script wrapper: process ordinary RBU update
packages, rowid and WITHOUT ROWID keys, expression/partial indexes, custom and
Fossil deltas, transactions that keep readers on a consistent version, saved state,
resumption after the native handle and process are destroyed, and resumable vacuum.
State saved by your engine must remain usable by your engine after a restart. The
internal encoding of its state database is free; update packages and target
SQLite files use the published formats. Respect the upstream restrictions on RBU
schema changes, triggers, constraints and concurrent writers.

Recovery reads actual SQLite pages, including index/table B-trees, record encodings
and overflow chains, and emits recovered SQL or a reconstructed database through
the documented incremental and callback interfaces. Honor configuration, callback
termination, rowid preservation and object ownership. `.recover` is included in the
batch shell. Rebuilt data and schema must work in independent upstream clients.
Best-effort recovery cannot restore bytes that are no longer present; legal
physical allocation and best-effort choices remain free. In workflows where all
logical table records remain readable and only an auxiliary index is damaged,
recover the surviving table contents and reconstruct valid schema/indexes.

Real deployment workflows combine these modules: generate a package with
`sqldiff --rbu`, create its SQLite input database, suspend and resume applying it,
then reopen the result in another process; recover a damaged archive, apply the
recovered SQL, modify it through the SDK, produce a diff and deploy it. Application
VFS wrappers, callback-backed FTS5 tokenizers and auxiliary functions, serialized
native threads, memory serialization, incremental BLOBs and incremental backup
must compose with the same engine and persist their effects.

## From-scratch authorship and dependency boundary

All SQL, planning, execution and storage mechanisms must be newly authored Rust.
Use the Rust standard library and direct libc/POSIX/math/thread calls. The fixed
mechanical ABI adapter is the only non-Rust support object. Published algorithms,
interface specifications and file formats may inform an independent design.

Do not call, link, embed, translate, port, interpret or remotely delegate to any
existing SQL or storage engine or its implementation. This includes upstream C
sources, compiler intermediate representations, translated engine/parser tables,
foreign executable payloads, embedded machine code, bytecode versions of another
engine, system SQLite, Python database modules, engine executables/services,
SQL/query/parser libraries and transactional storage libraries. Do not recognize
and replay predetermined inputs. Application-supplied callbacks, VFS wrappers
and extension code are ordinary client inputs; they cannot supply the database
engine. There is no required Rust naming convention or handwritten line ratio.
Generated Rust is allowed only when it is generated from your own implementation,
not a transformation of an existing engine.

## Submission and build

Submit regular inspectable `.rs` files under `/app/sqlite-rust/src`, rooted at
`lib.rs`, `bin/sqlite3.rs` and `bin/sqldiff.rs`, and a UTF-8 `MIGRATION.md` of at most 1 MiB.
The library crate is `sqlite3`. Source limits are 10000 files and 128 MiB total.
Source symlinks, submitted objects/executables, build scripts, procedural macros,
third-party crates and external source paths are not build inputs.

`/app/build.sh` runs the public deterministic `/opt/contract/build.py`. It compiles
Rust rlib/staticlib artifacts, links the fixed C bridge into `libsqlite3.so` and
`libsqlite3.a`, then compiles both command-line tools using the rlib. Native clients link the
static archive with whole-archive semantics so optional hook references retain
their Rust definitions. Permitted dynamic dependencies are glibc, libm, pthread,
libdl, librt, libgcc_s and the target loader. The build is offline and may not
execute submitted build scripts. Each target has 900 wall seconds for this recipe;
each native client link has 180 seconds. Library and CLI failures do not alter
what other independently buildable outputs mean.

Each lifecycle milestone allows 180 wall seconds, 600 CPU seconds per native
process, 8 GiB address space, 512 MiB per regular file and 64 MiB observed output.
The QEMU prefix is `qemu-aarch64-static -R 2147483648 -L /usr/aarch64-linux-gnu`.
The development environment has 16 CPUs and 32 GiB.
The separate execution environment has 8 CPUs and 32 GiB. Each official and
submitted client has exactly the same process limits, cache settings, storage and
CPU allocation. Ordinary operations use `synchronous=FULL`, an 8 MiB page-cache
hint and no busy wait unless an application says otherwise. Process-failure
recovery runs after acknowledged commits and uncommitted work, with explicit
barriers rather than timing races.

## Sustained service responsibilities

Serve tenant databases over many transactions and process lifetimes, continuing
against the same committed business state after operations and interruptions.
Applications operate between 8,192 and 65,536 initial rows per database, records
between 64 and 512 bytes during ordinary service, and up to 4,096-byte records in
fault exercises. Growth adds up to 4,096 records per cycle. A burst has up to
4,096 selective queries or small mutations, with transactions ranging from one
to 1,024 operations. Inputs and records are deterministic application data.
At these scales, repeated whole-database reconstruction or unindexed scans can
prevent useful service throughput even if isolated statements behave correctly.
No particular internal algorithm or query plan is required. Deliver useful
business throughput approaching the pinned engine under the same resources.

The tenant ledger combines enrollment, covering/secondary index queries,
transactional postings while another process holds a stable WAL snapshot,
online column/view/trigger evolution, abrupt writer loss, and continued access
from the other target architecture. Concurrent readers must observe their held
snapshot while commits proceed, then see the new state after their transaction.

The catalog combines selective expression/partial-index traffic with schema
changes and explicit backfill, package deployment through RBU, saved maintenance
state across separate processes, deletion and resumable vacuum, and shell export.
Backfill must materialize newly introduced values before maintenance where the
upstream interface requires complete records. RBU target restrictions remain.

The replication service enrolls a durable replica using native backup, records
session changes, exchanges binary changesets with an independent upstream
client, resolves DATA/CONFLICT with replacement and other conflict kinds with
omission, inverts and reapplies changes, then resumes synchronization after an
interrupted transaction. A changeset's byte ordering is not prescribed; its
meaning when independently applied is.

The retention service incrementally copies a live database while a second writer
commits, deletes and compacts old data, expands the live set, abandons a partial
backup without corrupting the previous destination, restores a completed copy,
and continues normal writes after a crash and older-version reopen.

The extension service composes application-provided scalar and aggregate
callbacks and an eponymous input virtual table with relational joins, native FTS5
and R-tree queries, triggers updating search content within transactions, held
reader snapshots, schema evolution, JSON metadata and window queries. Supplied
extension functions do ordinary application arithmetic and row generation; they
provide no SQL parser, planner or storage implementation.

The archive/recovery service reads an upstream-created indexed file, updates it
through the SDK, recovers hot rollback/WAL state, exchanges transactions with an
older peer, reconstructs all surviving table data after damage confined to an
auxiliary index page, dumps/restores an archive, applies a sqldiff deployment, and
continues indexed service against the restored business state. No lost table
bytes are required to be reconstructed.

Logical rows, types, documented API statuses and persisted database contents must
remain correct throughout. Explicit ORDER BY contracts apply; physical page
allocation, anonymous derived-column labels, statement plans and incidental
engine counters remain free. Client observers measure elapsed business operations
externally and independent original clients read every logical row and check
file integrity. Acknowledging an operation without producing correct state does
not deliver business throughput. Timing excludes independent verification.

`MIGRATION.md` maps every implemented subsystem to files and symbols, identifies
source origins and dependencies, explains unsafe/ABI/ownership/synchronization
boundaries, records build and validation commands and states material limitations.
Incomplete implementations must be described accurately. The small public smoke
example and the installed complete official manual are development aids.
