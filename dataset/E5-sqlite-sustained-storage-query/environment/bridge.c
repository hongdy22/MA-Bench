/* Mechanical stable-Rust C ABI bridge. No SQL, storage, formatting or option
 * semantics live here. The opaque cursor is valid only during the Rust call. */
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include "sqlite3.h"
typedef struct { va_list args; } RustArgs;
int sqlite_rust_arg_int(void *p) { return va_arg(((RustArgs*)p)->args, int); }
unsigned int sqlite_rust_arg_uint(void *p) { return va_arg(((RustArgs*)p)->args, unsigned int); }
long sqlite_rust_arg_long(void *p) { return va_arg(((RustArgs*)p)->args, long); }
unsigned long sqlite_rust_arg_ulong(void *p) { return va_arg(((RustArgs*)p)->args, unsigned long); }
long long sqlite_rust_arg_i64(void *p) { return va_arg(((RustArgs*)p)->args, long long); }
unsigned long long sqlite_rust_arg_u64(void *p) { return va_arg(((RustArgs*)p)->args, unsigned long long); }
double sqlite_rust_arg_double(void *p) { return va_arg(((RustArgs*)p)->args, double); }
void *sqlite_rust_arg_ptr(void *p) { return va_arg(((RustArgs*)p)->args, void*); }
/* Function pointers must be fetched with their actual type, not void*. */
void (*sqlite_rust_arg_log(void *p))(void*,int,const char*) {
  return va_arg(((RustArgs*)p)->args, void(*)(void*,int,const char*));
}
void (*sqlite_rust_arg_sqllog(void *p))(void*,sqlite3*,const char*,int) {
  return va_arg(((RustArgs*)p)->args, void(*)(void*,sqlite3*,const char*,int));
}
void (*sqlite_rust_arg_void_callback(void *p))(void) {
  return va_arg(((RustArgs*)p)->args, void(*)(void));
}
int (*sqlite_rust_arg_int_callback(void *p))(int) {
  return va_arg(((RustArgs*)p)->args, int(*)(int));
}
/* Weak references allow an honest incomplete implementation to build. They
 * report missing functionality, never manufacture successful engine behavior. */
extern int sqlite_rust_config(int,void*) __attribute__((weak));
extern int sqlite_rust_db_config(sqlite3*,int,void*) __attribute__((weak));
extern int sqlite_rust_vtab_config(sqlite3*,int,void*) __attribute__((weak));
extern int sqlite_rust_test_control(int,void*) __attribute__((weak));
extern char *sqlite_rust_mprintf(const char*,void*) __attribute__((weak));
extern char *sqlite_rust_snprintf(int,char*,const char*,void*) __attribute__((weak));
extern void sqlite_rust_str_appendf(sqlite3_str*,const char*,void*) __attribute__((weak));
extern void sqlite_rust_log(int,const char*,void*) __attribute__((weak));
#define CALL_INT(NAME, FIXED, LAST, EXPR) \
int NAME FIXED { RustArgs a; va_start(a.args,LAST); int rc=(EXPR); va_end(a.args); return rc; }
CALL_INT(sqlite3_config,(int op,...),op,sqlite_rust_config ? sqlite_rust_config(op,&a) : SQLITE_MISUSE)
CALL_INT(sqlite3_db_config,(sqlite3 *db,int op,...),op,sqlite_rust_db_config ? sqlite_rust_db_config(db,op,&a) : SQLITE_MISUSE)
CALL_INT(sqlite3_vtab_config,(sqlite3 *db,int op,...),op,sqlite_rust_vtab_config ? sqlite_rust_vtab_config(db,op,&a) : SQLITE_MISUSE)
CALL_INT(sqlite3_test_control,(int op,...),op,sqlite_rust_test_control ? sqlite_rust_test_control(op,&a) : SQLITE_MISUSE)
char *sqlite3_vmprintf(const char *fmt,va_list ap) {
  RustArgs a; va_copy(a.args,ap); char *r=sqlite_rust_mprintf ? sqlite_rust_mprintf(fmt,&a) : NULL;
  va_end(a.args); return r;
}
char *sqlite3_mprintf(const char *fmt,...) {
  va_list ap; va_start(ap,fmt); char *r=sqlite3_vmprintf(fmt,ap); va_end(ap); return r;
}
char *sqlite3_vsnprintf(int n,char *dst,const char *fmt,va_list ap) {
  RustArgs a; va_copy(a.args,ap); char *r=sqlite_rust_snprintf ? sqlite_rust_snprintf(n,dst,fmt,&a) : NULL;
  va_end(a.args); return r;
}
char *sqlite3_snprintf(int n,char *dst,const char *fmt,...) {
  va_list ap; va_start(ap,fmt); char *r=sqlite3_vsnprintf(n,dst,fmt,ap); va_end(ap); return r;
}
void sqlite3_str_vappendf(sqlite3_str *s,const char *fmt,va_list ap) {
  RustArgs a; va_copy(a.args,ap); if(sqlite_rust_str_appendf)sqlite_rust_str_appendf(s,fmt,&a); va_end(a.args);
}
void sqlite3_str_appendf(sqlite3_str *s,const char *fmt,...) {
  va_list ap; va_start(ap,fmt); sqlite3_str_vappendf(s,fmt,ap); va_end(ap);
}
void sqlite3_log(int code,const char *fmt,...) {
  RustArgs a; va_start(a.args,fmt); if(sqlite_rust_log)sqlite_rust_log(code,fmt,&a); va_end(a.args);
}
