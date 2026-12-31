/* Public guest workload for the RV64 continuous application profile.
 * SPDX-License-Identifier: MIT
 * SQLite, linked as an ordinary guest application library, is public domain.
 */
#define _POSIX_C_SOURCE 200809L
#include "sqlite/sqlite3.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
static volatile sig_atomic_t stopping;
static void stop(int sig){(void)sig;stopping=1;}
static void fatal(const char *s){perror(s);exit(2);}
static void sleep_ms(long ms){struct timespec t={ms/1000,(ms%1000)*1000000};while(nanosleep(&t,&t)<0&&errno==EINTR&&!stopping){}}
static void publish(const char *path,int64_t n){
 char tmp[1024],value[64];int len=snprintf(value,sizeof value,"%" PRId64 "\n",n);
 if(snprintf(tmp,sizeof tmp,"%s.new",path)>=(int)sizeof tmp){errno=ENAMETOOLONG;fatal("status path");}
 int fd=open(tmp,O_CREAT|O_TRUNC|O_WRONLY,0644);if(fd<0)fatal("status open");
 int at=0;while(at<len){ssize_t r=write(fd,value+at,(size_t)(len-at));if(r<0&&errno==EINTR)continue;if(r<=0)fatal("status write");at+=(int)r;}
 if(close(fd)<0||rename(tmp,path)<0)fatal("status publish");
}
static void sql(sqlite3 *db,const char *q){char *e=0;if(sqlite3_exec(db,q,0,0,&e)!=SQLITE_OK){fprintf(stderr,"sqlite: %s\n",e?e:sqlite3_errmsg(db));sqlite3_free(e);exit(3);}}
int main(int argc,char **argv){
 if(argc!=3){fprintf(stderr,"usage: ledger-writer DATABASE STATUS_PREFIX\n");return 2;}
 char progress[1024],hold[1024],held[1024];
 if(snprintf(progress,sizeof progress,"%s.progress",argv[2])>=(int)sizeof progress||snprintf(hold,sizeof hold,"%s.hold",argv[2])>=(int)sizeof hold||snprintf(held,sizeof held,"%s.held",argv[2])>=(int)sizeof held)return 2;
 signal(SIGTERM,stop);signal(SIGINT,stop);
 sqlite3 *db=0;if(sqlite3_open(argv[1],&db)!=SQLITE_OK)return 3;
 sqlite3_busy_timeout(db,30000);
 sql(db,"PRAGMA journal_mode=DELETE; PRAGMA synchronous=EXTRA; CREATE TABLE IF NOT EXISTS journal(n INTEGER PRIMARY KEY, v BLOB NOT NULL);");
 sqlite3_stmt *q=0;if(sqlite3_prepare_v2(db,"SELECT coalesce(max(n),0) FROM journal",-1,&q,0)!=SQLITE_OK)return 3;
 if(sqlite3_step(q)!=SQLITE_ROW)return 3;
 int64_t n=sqlite3_column_int64(q,0);sqlite3_finalize(q);publish(progress,n);
 if(sqlite3_prepare_v2(db,"INSERT INTO journal(n,v) VALUES(?1,?2)",-1,&q,0)!=SQLITE_OK)return 3;
 unsigned char payload[4096];
 while(!stopping){
  if(access(hold,F_OK)==0){publish(held,n);while(!stopping&&access(hold,F_OK)==0)sleep_ms(20);unlink(held);continue;}
  uint64_t r=(uint64_t)(n+1)^UINT64_C(0x91bc35460a787923);size_t size=257+(size_t)((n+1)%3839);
  for(size_t i=0;i<size;i++){r^=r>>12;r^=r<<25;r^=r>>27;payload[i]=(unsigned char)((r*UINT64_C(0x2545f4914f6cdd1d))>>56);}
  sql(db,"BEGIN IMMEDIATE");sqlite3_reset(q);sqlite3_clear_bindings(q);sqlite3_bind_int64(q,1,n+1);sqlite3_bind_blob(q,2,payload,(int)size,SQLITE_TRANSIENT);
  if(sqlite3_step(q)!=SQLITE_DONE){fprintf(stderr,"insert: %s\n",sqlite3_errmsg(db));return 3;}
  sql(db,"COMMIT");n++;publish(progress,n);sleep_ms(20);
 }
 sqlite3_finalize(q);sqlite3_close(db);return 0;
}
