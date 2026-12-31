# Stable Rust and the native C ABI

The unchanged 3.46.1 `sqlite3.h` is the client ABI, including all variadic and
`va_list` entry points. `bridge.c` implements only their calling convention.
Do not define those eleven public names in Rust. Implement the fixed-signature
`sqlite_rust_*` hooks declared in `bridge.c` with `extern "C"` and `#[no_mangle]`.
Each hook receives an opaque argument cursor as its last argument. Read it with
the exported `sqlite_rust_arg_*` functions using the actual promoted C type.
The cursor may only be used synchronously inside the hook. Never store it.

`int`, `unsigned int`, `long`, `unsigned long`, `long long`, `unsigned long long`,
`double`, object pointers, log and SQL-log callbacks, void callbacks and integer
callbacks have separate getters. Both targets are LP64. Function pointers use
their exact function-pointer getter. Object pointers in a variadic call must
have the documented pointer type. The fixed bridge is provided and immutable;
no submitted C implementation is built.

Rust performs option validation and dispatch, formatting (including SQLite's
extended conversions), memory allocation/ownership, string building, error
reporting and every database operation. The bridge supplies no fallback engine.
If a hook is absent, its API reports misuse or a null result; that allows an
incomplete implementation to compile without pretending that it is complete.

The shared library links the entire Rust static archive and this fixed object.
Native static clients link with `--whole-archive libsqlite3.a --no-whole-archive`
so weak hook references do not discard Rust code. Ordinary nonvariadic exports
use their exact `sqlite3.h` calling conventions. CLI compilation uses the Rust
rlib and bridge object. No submitted build script is executed.
