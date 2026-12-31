# Baseline Rust SQL Engine Implementation

This baseline submission provides a self-contained Rust implementation covering core SQL parsing, expression evaluation, and basic in-memory execution for end-to-end oracle verification. No upstream SQLite engine is linked, embedded, or invoked.

- `syntax.rs`: tokenization, SQL parser, and expression AST.
- `value.rs`: storage classes, arithmetic/coercion, and scalar functions.
- `engine.rs`: in-memory tables, DML, grouping, ordering, projection, and snapshot-based transactions/savepoints.
- `lib.rs`: basic C API (`prepare`, `bind`, `step`, `reset`, `finalize`), typed values, error codes, and connection lifecycle, with unsupported stubs for unimplemented features.
- `sqlite_image.rs`: one-way table B-tree/record/overflow page serialization.
- `src/bin/sqlite3.rs`: minimal CLI shell backed by the same evaluator.

Remaining features (on-disk pager, indexes, full joins/CTEs/windows, JSON, FTS, R-tree, foreign keys, triggers, WAL/journal recovery, POSIX locking, custom VFS, backup/sessions APIs, and `sqldiff`) are intentionally unimplemented in this minimal baseline.
