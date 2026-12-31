# Guest SQLite workload

`ledger-writer DATABASE STATUS_PREFIX` is a public ordinary Linux guest program.
It creates `journal(n INTEGER PRIMARY KEY, v BLOB NOT NULL)`, opens the next
sequence after the largest stored row, and commits one reproducible full payload
per transaction. SQLite 3.46.1 uses the DELETE journal and synchronous=EXTRA, including the parent-directory synchronization after journal
unlink. The completed commit is durable before its cut is published.
The `STATUS_PREFIX.progress` file is atomically published after each successful
commit. Creating `STATUS_PREFIX.hold` asks the writer to stop at a completed
transaction; `STATUS_PREFIX.held` records that exact cut. Removing hold resumes
the same process. These status files reside in the guest's RAM filesystem.

The source and pinned SQLite amalgamation are here. Run
`build-sqlite-workload.sh OUTDIR` with the supplied RISC-V compiler; outputs are
static RISC-V Linux `ledger-writer` and `sqlite3` binaries. The workload is a new
source-visible v6 guest application, not the opaque predecessor helper. All
final platform controls run this exact new workload.

SQLite source is public domain (see its source header); the authored workload
uses the MIT license in this directory. The VM and management core must still
be implemented by the submission; host-side execution of this workload cannot
substitute for guest execution.
