/* Native application protocol driver. This is not a SQL implementation.
 * It calls only the loaded public ABI and reports typed results. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <dlfcn.h>
#include <unistd.h>
#define SQLITE_ENABLE_SESSION 1
#include "sqlite3.h"
#include "sqlite3rbu.h"
#include "sqlite3recover.h"
static void *lib;
static sqlite3 *db;
static void *sym(const char *name){
  void *p=dlsym(lib,name);
  if(!p){printf("{\"error\":\"missing %s\"}\n",name);fflush(stdout);exit(3);}return p;
}
#define FN(name,ret,args) ret (*name)args = sym(#name)
static void hex(const void *v,int n){const unsigned char *p=v;putchar('"');for(int i=0;i<n;i++)printf("%02x",p[i]);putchar('"');}
static char *unhex(const char *p,int *n){
  size_t len=strlen(p); if(len%2)exit(4);char *r=calloc(len/2+1,1);
  for(size_t i=0;i<len;i+=2){
    unsigned char a=(unsigned char)p[i],b=(unsigned char)p[i+1];
    int hi=a>='0'&&a<='9'?a-'0':a>='a'&&a<='f'?a-'a'+10:a>='A'&&a<='F'?a-'A'+10:-1;
    int lo=b>='0'&&b<='9'?b-'0':b>='a'&&b<='f'?b-'a'+10:b>='A'&&b<='F'?b-'A'+10:-1;
    if(hi<0||lo<0)exit(4);r[i/2]=(char)((hi<<4)|lo);
  }
  *n=(int)(len/2);return r;
}
static void query(char *input){
  char *save;char *encoded=strtok_r(input," \n",&save);int n;
  if(!encoded)exit(4);char *sql=unhex(encoded,&n),*remaining=sql;
  FN(sqlite3_prepare_v2,int,(sqlite3*,const char*,int,sqlite3_stmt**,const char**));
  FN(sqlite3_step,int,(sqlite3_stmt*)); FN(sqlite3_finalize,int,(sqlite3_stmt*));
  FN(sqlite3_column_count,int,(sqlite3_stmt*)); FN(sqlite3_column_type,int,(sqlite3_stmt*,int));
  FN(sqlite3_column_name,const char*,(sqlite3_stmt*,int));
  FN(sqlite3_column_int64,sqlite3_int64,(sqlite3_stmt*,int));
  FN(sqlite3_column_double,double,(sqlite3_stmt*,int));
  FN(sqlite3_column_text,const unsigned char*,(sqlite3_stmt*,int));
  FN(sqlite3_column_blob,const void*,(sqlite3_stmt*,int));
  FN(sqlite3_column_bytes,int,(sqlite3_stmt*,int));
  printf("{\"statements\":[");int first=1,code=0;
  while(*remaining){
    sqlite3_stmt *st=NULL;const char *tail=NULL;
    int rc=sqlite3_prepare_v2(db,remaining,-1,&st,&tail);
    if(rc){code=rc;break;}if(tail<=remaining){code=21;break;}remaining=(char*)tail;if(!st)continue;
    char *token;int index=1;
    while((token=strtok_r(NULL," \n",&save))){
      int brc=0;
      if(token[0]=='N'){FN(sqlite3_bind_null,int,(sqlite3_stmt*,int));brc=sqlite3_bind_null(st,index);}
      else if(token[0]=='I'){FN(sqlite3_bind_int64,int,(sqlite3_stmt*,int,sqlite3_int64));brc=sqlite3_bind_int64(st,index,strtoll(token+1,NULL,10));}
      else if(token[0]=='F'){FN(sqlite3_bind_double,int,(sqlite3_stmt*,int,double));brc=sqlite3_bind_double(st,index,strtod(token+1,NULL));}
      else {int len;char *b=unhex(token+1,&len);
        if(token[0]=='T'){FN(sqlite3_bind_text,int,(sqlite3_stmt*,int,const char*,int,void(*)(void*)));brc=sqlite3_bind_text(st,index,b,len,SQLITE_TRANSIENT);}
        else {FN(sqlite3_bind_blob,int,(sqlite3_stmt*,int,const void*,int,void(*)(void*)));brc=sqlite3_bind_blob(st,index,b,len,SQLITE_TRANSIENT);}free(b);}
      if(brc){code=brc;break;}index++;
    }
    if(!first)putchar(',');first=0;
    printf("{\"columns\":[");int cols=sqlite3_column_count(st);
    for(int i=0;i<cols;i++){if(i)putchar(',');const char *c=sqlite3_column_name(st,i);hex(c,(int)strlen(c));}
    printf("],\"rows\":[");int row=0;
    while(!code && (rc=sqlite3_step(st))==SQLITE_ROW){
      if(row++)putchar(',');if(row>1000000)exit(5);putchar('[');
      for(int i=0;i<cols;i++){
        if(i)putchar(',');int t=sqlite3_column_type(st,i);printf("[%d,",t);
        if(t==SQLITE_INTEGER)printf("%lld",(long long)sqlite3_column_int64(st,i));
        else if(t==SQLITE_FLOAT){double d=sqlite3_column_double(st,i);uint64_t bits;memcpy(&bits,&d,8);printf("\"%016llx\"",(unsigned long long)bits);}
        else if(t==SQLITE_NULL)printf("null");
        else {const void *v=t==SQLITE_TEXT?(const void*)sqlite3_column_text(st,i):sqlite3_column_blob(st,i);int len=sqlite3_column_bytes(st,i);hex(v,len);}
        putchar(']');
      }putchar(']');
    }
    printf("],\"step\":%d}",rc);int fin=sqlite3_finalize(st);
    if(rc!=SQLITE_DONE)code=rc;else if(fin)code=fin;if(code)break;
  }
  if(code){FN(sqlite3_errmsg,const char*,(sqlite3*));fprintf(stderr,"sql: %s\n",sqlite3_errmsg(db));}
  printf("],\"code\":%d}\n",code);free(sql);fflush(stdout);
}

static void row(sqlite3_stmt *st){
  FN(sqlite3_column_count,int,(sqlite3_stmt*));FN(sqlite3_column_type,int,(sqlite3_stmt*,int));
  FN(sqlite3_column_int64,sqlite3_int64,(sqlite3_stmt*,int));FN(sqlite3_column_double,double,(sqlite3_stmt*,int));
  FN(sqlite3_column_text,const unsigned char*,(sqlite3_stmt*,int));FN(sqlite3_column_blob,const void*,(sqlite3_stmt*,int));FN(sqlite3_column_bytes,int,(sqlite3_stmt*,int));
  putchar('[');for(int i=0;i<sqlite3_column_count(st);i++){if(i)putchar(',');int t=sqlite3_column_type(st,i);printf("[%d,",t);
  if(t==SQLITE_INTEGER)printf("%lld",(long long)sqlite3_column_int64(st,i));
  else if(t==SQLITE_FLOAT){double d=sqlite3_column_double(st,i);uint64_t bits;memcpy(&bits,&d,8);printf("\"%016llx\"",(unsigned long long)bits);}
  else if(t==SQLITE_NULL)printf("null");else {const void*v=t==SQLITE_TEXT?(const void*)sqlite3_column_text(st,i):sqlite3_column_blob(st,i);hex(v,sqlite3_column_bytes(st,i));}putchar(']');}putchar(']');
}
static int execsql(const char *sql){FN(sqlite3_exec,int,(sqlite3*,const char*,int(*)(void*,int,char**,char**),void*,char**));return sqlite3_exec(db,sql,NULL,NULL,NULL);}
static void batch(char *args){
  char *save,*q=strtok_r(args," \n",&save);int n;char *sql=unhex(q,&n);
  int count=atoi(strtok_r(NULL," \n",&save)),seed=atoi(strtok_r(NULL," \n",&save)),span=atoi(strtok_r(NULL," \n",&save)),chunk=atoi(strtok_r(NULL," \n",&save));
  FN(sqlite3_prepare_v2,int,(sqlite3*,const char*,int,sqlite3_stmt**,const char**));FN(sqlite3_step,int,(sqlite3_stmt*));FN(sqlite3_reset,int,(sqlite3_stmt*));FN(sqlite3_finalize,int,(sqlite3_stmt*));FN(sqlite3_bind_int64,int,(sqlite3_stmt*,int,sqlite3_int64));FN(sqlite3_bind_parameter_count,int,(sqlite3_stmt*));
  sqlite3_stmt *st=NULL;int code=sqlite3_prepare_v2(db,sql,-1,&st,NULL),done=0,rows=0,rc=0;
  printf("{\"rows\":[");
  for(int i=0;!code&&i<count;i++){
    if(chunk&&i%chunk==0){code=execsql("BEGIN IMMEDIATE");if(code)break;}
    int params=sqlite3_bind_parameter_count(st);sqlite3_int64 key=((uint64_t)seed+(uint64_t)i*15485863u)%span+1;
    if(params>0)code=sqlite3_bind_int64(st,1,key);if(!code&&params>1)code=sqlite3_bind_int64(st,2,i);
    while(!code&&(rc=sqlite3_step(st))==SQLITE_ROW){if(rows++)putchar(',');row(st);}
    if(!code&&rc!=SQLITE_DONE)code=rc;
    int reset=sqlite3_reset(st);if(!code&&reset)code=reset;
    if(!code&&chunk&&(i%chunk==chunk-1||i==count-1))code=execsql("COMMIT");
    if(!code)done++;
  }
  if(st){int fin=sqlite3_finalize(st);if(!code&&fin)code=fin;}
  printf("],\"batch_code\":%d,\"done\":%d}\n",code,done);free(sql);fflush(stdout);
}
static sqlite3 *backup_db;static sqlite3_backup *backup;
static void backup_start(char *args){
  int n;args[strcspn(args,"\n")]=0;char *path=unhex(args,&n);
  FN(sqlite3_open_v2,int,(const char*,sqlite3**,int,const char*));FN(sqlite3_backup_init,sqlite3_backup*,(sqlite3*,const char*,sqlite3*,const char*));FN(sqlite3_errcode,int,(sqlite3*));
  int rc=sqlite3_open_v2(path,&backup_db,6,NULL);if(!rc){backup=sqlite3_backup_init(backup_db,"main",db,"main");if(!backup)rc=sqlite3_errcode(backup_db);}printf("{\"backup_start\":%d}\n",rc);free(path);fflush(stdout);
}
static void backup_step(int pages){FN(sqlite3_backup_step,int,(sqlite3_backup*,int));int rc=sqlite3_backup_step(backup,pages);printf("{\"backup_step\":%d}\n",rc);fflush(stdout);}
static void backup_finish(void){FN(sqlite3_backup_finish,int,(sqlite3_backup*));FN(sqlite3_close_v2,int,(sqlite3*));int rc=sqlite3_backup_finish(backup);backup=NULL;int c=sqlite3_close_v2(backup_db);backup_db=NULL;printf("{\"backup_finish\":%d,\"close\":%d}\n",rc,c);fflush(stdout);}
static sqlite3_session *session;
static void session_start(void){FN(sqlite3session_create,int,(sqlite3*,const char*,sqlite3_session**));FN(sqlite3session_attach,int,(sqlite3_session*,const char*));int rc=sqlite3session_create(db,"main",&session);if(!rc)rc=sqlite3session_attach(session,NULL);printf("{\"session_start\":%d}\n",rc);fflush(stdout);}
static void session_save(char *args){
 int n;args[strcspn(args,"\n")]=0;char *path=unhex(args,&n);void *data=NULL;int size=0;
 FN(sqlite3session_changeset,int,(sqlite3_session*,int*,void**));FN(sqlite3_free,void,(void*));FN(sqlite3session_delete,void,(sqlite3_session*));
 int rc=sqlite3session_changeset(session,&size,&data);if(!rc){FILE*f=fopen(path,"wb");if(!f||fwrite(data,1,size,f)!=(size_t)size)exit(8);fclose(f);}sqlite3_free(data);sqlite3session_delete(session);session=NULL;printf("{\"session_save\":%d}\n",rc);free(path);fflush(stdout);
}
static int conflicts;static int conflict(void *p,int type,sqlite3_changeset_iter *it){(void)p;(void)it;conflicts++;return type==SQLITE_CHANGESET_CONFLICT||type==SQLITE_CHANGESET_DATA?SQLITE_CHANGESET_REPLACE:SQLITE_CHANGESET_OMIT;}
static void session_apply(char *args){
 char *save,*p=strtok_r(args," \n",&save);int inv=atoi(strtok_r(NULL," \n",&save)),n;char *path=unhex(p,&n);FILE*f=fopen(path,"rb");if(!f)exit(8);fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);void *buf=malloc(size?size:1);if(fread(buf,1,size,f)!=(size_t)size)exit(8);fclose(f);
 FN(sqlite3changeset_apply,int,(sqlite3*,int,void*,int(*)(void*,const char*),int(*)(void*,int,sqlite3_changeset_iter*),void*));FN(sqlite3changeset_invert,int,(int,const void*,int*,void**));FN(sqlite3_free,void,(void*));
 int rc=0,sz=(int)size;void *data=buf;conflicts=0;if(inv)rc=sqlite3changeset_invert((int)size,buf,&sz,&data);if(!rc)rc=sqlite3changeset_apply(db,sz,data,NULL,conflict,NULL);if(inv)sqlite3_free(data);free(buf);free(path);printf("{\"session_apply\":%d,\"conflicts\":%d}\n",rc,conflicts);fflush(stdout);
}
static void rbu_run(char *args){
 int vacuum,budget;sscanf(args,"%d %d",&vacuum,&budget);
 FN(sqlite3rbu_open,sqlite3rbu*,(const char*,const char*,const char*));FN(sqlite3rbu_vacuum,sqlite3rbu*,(const char*,const char*));FN(sqlite3rbu_step,int,(sqlite3rbu*));FN(sqlite3rbu_savestate,int,(sqlite3rbu*));FN(sqlite3rbu_close,int,(sqlite3rbu*,char**));FN(sqlite3_free,void,(void*));
 sqlite3rbu*p=vacuum?sqlite3rbu_vacuum("main.db","vacuum-state.db"):sqlite3rbu_open("main.db","update.db","rbu-state.db");int rc=0,steps=0;
 while(rc==SQLITE_OK&&(budget<0||steps<budget)){rc=sqlite3rbu_step(p);steps++;}if(rc==SQLITE_OK)rc=sqlite3rbu_savestate(p);char *err=NULL;int close=sqlite3rbu_close(p,&err);if(err){fprintf(stderr,"rbu: %s\n",err);sqlite3_free(err);}printf("{\"rbu\":%d,\"close\":%d}\n",rc,close);fflush(stdout);
}
static void recover_run(void){
 FN(sqlite3_recover_init,sqlite3_recover*,(sqlite3*,const char*,const char*));FN(sqlite3_recover_run,int,(sqlite3_recover*));FN(sqlite3_recover_finish,int,(sqlite3_recover*));
 sqlite3_recover*r=sqlite3_recover_init(db,"main","recovered.db");int rc=sqlite3_recover_run(r);int fin=sqlite3_recover_finish(r);printf("{\"recover\":%d,\"finish\":%d}\n",rc,fin);fflush(stdout);
}
static void extension(char *args){
 int n;args[strcspn(args,"\n")]=0;char *path=unhex(args,&n);FN(sqlite3_enable_load_extension,int,(sqlite3*,int));FN(sqlite3_load_extension,int,(sqlite3*,const char*,const char*,char**));FN(sqlite3_free,void,(void*));
 char *error=NULL;int rc=sqlite3_enable_load_extension(db,1);if(!rc)rc=sqlite3_load_extension(db,path,"sqlite3_business_init",&error);if(error){fprintf(stderr,"extension: %s\n",error);sqlite3_free(error);}printf("{\"extension\":%d}\n",rc);free(path);fflush(stdout);
}

int main(int argc,char **argv){
  if(argc!=2)return 2;lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
  if(!lib){puts("{\"error\":\"cannot load library\"}");return 3;}
  char *line=NULL;size_t cap=0;
  while(getline(&line,&cap,stdin)>0){
    if(line[0]=='O'){
      char *p=strchr(line+2,' ');if(!p)return 4;*p++=0;int flags=atoi(line+2),n;char *nl=strchr(p,'\n');if(nl)*nl=0;char *file=unhex(p,&n);
      FN(sqlite3_open_v2,int,(const char*,sqlite3**,int,const char*));
      int rc=sqlite3_open_v2(file,&db,flags,NULL);printf("{\"open\":%d}\n",rc);free(file);fflush(stdout);
    }else if(line[0]=='S')query(line+2);
    else if(line[0]=='B')batch(line+2);
    else if(line[0]=='A')backup_start(line+2);
    else if(line[0]=='H')backup_step(atoi(line+2));
    else if(line[0]=='J')backup_finish();
    else if(line[0]=='C')session_start();
    else if(line[0]=='G')session_save(line+2);
    else if(line[0]=='P')session_apply(line+2);
    else if(line[0]=='R')rbu_run(line+2);
    else if(line[0]=='F')recover_run();
    else if(line[0]=='V')extension(line+2);
    else if(line[0]=='X'){
      FN(sqlite3_close_v2,int,(sqlite3*));int rc=sqlite3_close_v2(db);db=NULL;printf("{\"close\":%d}\n",rc);fflush(stdout);
    }else if(line[0]=='K'){
      FN(sqlite3_wal_checkpoint_v2,int,(sqlite3*,const char*,int,int*,int*));
      int log=-1,done=-1,rc=sqlite3_wal_checkpoint_v2(db,NULL,atoi(line+2),&log,&done);
      printf("{\"checkpoint\":%d,\"complete\":%s}\n",rc,(log==done)?"true":"false");fflush(stdout);
    }else if(line[0]=='D')_exit(0);else return 4;
  }
  free(line);return 0;
}
