/* Application-owned scalar, aggregate and eponymous table: no SQL engine. */
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
#include <string.h>
#include <stdlib.h>
static void fee(sqlite3_context*c,int n,sqlite3_value**v){(void)n;if(sqlite3_value_type(v[0])==SQLITE_NULL){sqlite3_result_null(c);return;}sqlite3_int64 x=sqlite3_value_int64(v[0]);sqlite3_result_int64(c,(x*7+99)/100);}
static void sumstep(sqlite3_context*c,int n,sqlite3_value**v){(void)n;sqlite3_int64*p=sqlite3_aggregate_context(c,sizeof(*p));if(p)*p+=sqlite3_value_int64(v[0])*sqlite3_value_int64(v[1]);}
static void sumfinal(sqlite3_context*c){sqlite3_int64*p=sqlite3_aggregate_context(c,0);sqlite3_result_int64(c,p?*p:0);}
typedef struct {sqlite3_vtab base;} Tab;
typedef struct {sqlite3_vtab_cursor base;sqlite3_int64 n,stop;} Cur;
static int connectdb(sqlite3*d,void*a,int n,const char*const*v,sqlite3_vtab**out,char**err){(void)a;(void)n;(void)v;(void)err;int rc=sqlite3_declare_vtab(d,"CREATE TABLE x(value INTEGER, stop INTEGER HIDDEN)");if(rc)return rc;Tab*t=sqlite3_malloc(sizeof(*t));if(!t)return SQLITE_NOMEM;memset(t,0,sizeof(*t));*out=&t->base;return SQLITE_OK;}
static int best(sqlite3_vtab*v,sqlite3_index_info*i){(void)v;for(int k=0;k<i->nConstraint;k++)if(i->aConstraint[k].usable&&i->aConstraint[k].iColumn==1&&i->aConstraint[k].op==SQLITE_INDEX_CONSTRAINT_EQ){i->aConstraintUsage[k].argvIndex=1;i->aConstraintUsage[k].omit=1;i->idxNum=1;i->estimatedCost=64;i->estimatedRows=64;return SQLITE_OK;}i->estimatedCost=1e9;return SQLITE_OK;}
static int disc(sqlite3_vtab*v){sqlite3_free(v);return SQLITE_OK;}
static int openc(sqlite3_vtab*v,sqlite3_vtab_cursor**o){(void)v;Cur*c=sqlite3_malloc(sizeof(*c));if(!c)return SQLITE_NOMEM;memset(c,0,sizeof(*c));*o=&c->base;return SQLITE_OK;}
static int closec(sqlite3_vtab_cursor*c){sqlite3_free(c);return SQLITE_OK;}
static int filter(sqlite3_vtab_cursor*c,int idx,const char*s,int n,sqlite3_value**v){(void)s;(void)n;Cur*p=(Cur*)c;p->n=1;p->stop=idx?sqlite3_value_int64(v[0]):0;return SQLITE_OK;}
static int next(sqlite3_vtab_cursor*c){((Cur*)c)->n++;return SQLITE_OK;}
static int eof(sqlite3_vtab_cursor*c){Cur*p=(Cur*)c;return p->n>p->stop;}
static int column(sqlite3_vtab_cursor*c,sqlite3_context*x,int k){Cur*p=(Cur*)c;sqlite3_result_int64(x,k?p->stop:p->n);return SQLITE_OK;}
static int rowid(sqlite3_vtab_cursor*c,sqlite3_int64*r){*r=((Cur*)c)->n;return SQLITE_OK;}
static sqlite3_module mod={.iVersion=2,.xConnect=connectdb,.xBestIndex=best,.xDisconnect=disc,.xOpen=openc,.xClose=closec,.xFilter=filter,.xNext=next,.xEof=eof,.xColumn=column,.xRowid=rowid};
int sqlite3_business_init(sqlite3*d,char**error,const sqlite3_api_routines*api){(void)error;SQLITE_EXTENSION_INIT2(api);int rc=sqlite3_create_function_v2(d,"business_fee",1,SQLITE_UTF8|SQLITE_DETERMINISTIC,NULL,fee,NULL,NULL,NULL);if(!rc)rc=sqlite3_create_function_v2(d,"weighted_total",2,SQLITE_UTF8,NULL,NULL,sumstep,sumfinal,NULL);if(!rc)rc=sqlite3_create_module_v2(d,"service_input",&mod,NULL,NULL);return rc;}
