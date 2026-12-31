/* SPDX-License-Identifier: MIT
 * A small guest application for durable request/reply service over ordinary
 * IPv4 TCP, and exact UDP echo probes. It contains no virtual-machine code.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define MAX_PAYLOAD 65536u
#define MAX_CONN 32
#define REQ 64u
#define REP 128u
#define REC 96u
#define MAX_RECORDS 65536u

typedef struct { uint32_t h[8]; uint64_t bytes; unsigned char buf[64]; size_t used; } Sha;
static uint32_t rr(uint32_t x,int n){return (x>>n)|(x<<(32-n));}
static uint32_t be32(const unsigned char *p){return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3];}
static uint64_t be64(const unsigned char *p){return ((uint64_t)be32(p)<<32)|be32(p+4);}
static void put32(unsigned char *p,uint32_t x){p[0]=x>>24;p[1]=x>>16;p[2]=x>>8;p[3]=x;}
static void put64(unsigned char *p,uint64_t x){put32(p,x>>32);put32(p+4,x);}
static const uint32_t K[64]={
0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
static void block(Sha *s,const unsigned char *p){
 uint32_t w[64],a=s->h[0],b=s->h[1],c=s->h[2],d=s->h[3],e=s->h[4],f=s->h[5],g=s->h[6],h=s->h[7];
 for(int i=0;i<16;i++)w[i]=be32(p+4*i);
 for(int i=16;i<64;i++)w[i]=w[i-16]+(rr(w[i-15],7)^rr(w[i-15],18)^(w[i-15]>>3))+w[i-7]+(rr(w[i-2],17)^rr(w[i-2],19)^(w[i-2]>>10));
 for(int i=0;i<64;i++){uint32_t t1=h+(rr(e,6)^rr(e,11)^rr(e,25))+((e&f)^(~e&g))+K[i]+w[i],t2=(rr(a,2)^rr(a,13)^rr(a,22))+((a&b)^(a&c)^(b&c));h=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;}
 uint32_t v[8]={a,b,c,d,e,f,g,h};for(int i=0;i<8;i++)s->h[i]+=v[i];
}
static void init(Sha *s){memset(s,0,sizeof(*s));uint32_t h[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};memcpy(s->h,h,sizeof h);}
static void update(Sha *s,const void *v,size_t n){const unsigned char *p=v;s->bytes+=n;while(n){size_t m=64-s->used;if(m>n)m=n;memcpy(s->buf+s->used,p,m);s->used+=m;p+=m;n-=m;if(s->used==64){block(s,s->buf);s->used=0;}}}
static void final(Sha *s,unsigned char out[32]){uint64_t bits=s->bytes*8;unsigned char one=128,zero=0,b[8];update(s,&one,1);while(s->used!=56)update(s,&zero,1);put64(b,bits);update(s,b,8);for(int i=0;i<8;i++)put32(out+4*i,s->h[i]);}
static void hash(const void *p,size_t n,unsigned char out[32]){Sha s;init(&s);update(&s,p,n);final(&s,out);}
static void hex(const unsigned char *p,size_t n,char *out){static const char d[]="0123456789abcdef";for(size_t i=0;i<n;i++){out[2*i]=d[p[i]>>4];out[2*i+1]=d[p[i]&15];}out[2*n]=0;}
static void fatal(const char *s){perror(s);exit(2);}
static uint64_t num(const char *s){char *e;errno=0;unsigned long long n=strtoull(s,&e,0);if(errno||!s[0]||*e){fprintf(stderr,"invalid integer: %s\n",s);exit(2);}return n;}
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static int allwrite(int fd,const void *vp,size_t n){const unsigned char *p=vp;while(n){ssize_t m=write(fd,p,n);if(m<0&&errno==EINTR)continue;if(m<=0)return -1;p+=m;n-=m;}return 0;}
static int allread(int fd,void *vp,size_t n){unsigned char *p=vp;while(n){ssize_t m=read(fd,p,n);if(m<0&&errno==EINTR)continue;if(m<=0)return -1;p+=m;n-=m;}return 0;}
static void path(char *out,size_t n,const char *base,const char *suffix){if(snprintf(out,n,"%s%s",base,suffix)>=(int)n){errno=ENAMETOOLONG;fatal("path");}}
static FILE *atomic_open(const char *base,char *tmp){path(tmp,1024,base,".tmp");FILE *f=fopen(tmp,"w");if(!f)fatal("status open");return f;}
static void atomic_close(FILE *f,const char *tmp,const char *base){if(fclose(f)||rename(tmp,base))fatal("status write");}
static void random_bytes(unsigned char *p,size_t n){int fd=open("/dev/urandom",O_RDONLY);if(fd<0||allread(fd,p,n))fatal("urandom");close(fd);}
static void payload(unsigned char *p,size_t n,uint64_t seed,uint64_t client,uint64_t seq){uint64_t x=seed^(client*UINT64_C(0x9e3779b97f4a7c15))^(seq*UINT64_C(0xd1b54a32d192ed03));for(size_t i=0;i<n;i++){x^=x>>12;x^=x<<25;x^=x>>27;p[i]=(x*UINT64_C(0x2545f4914f6cdd1d))>>56;}}
static void chainhash(const unsigned char prev[32],uint64_t cid,uint64_t seq,uint32_t len,const unsigned char digest[32],unsigned char out[32]){unsigned char b[20];Sha s;put64(b,cid);put64(b+8,seq);put32(b+16,len);init(&s);update(&s,prev,32);update(&s,b,20);update(&s,digest,32);final(&s,out);}

typedef struct {uint64_t cid,seq,commit;uint32_t len;unsigned char digest[32],chain[32];} Entry;
static Entry *entries;static size_t count;static uint64_t bytes;static unsigned char chain[32];static int ledgerfd;
static Entry *lookup(uint64_t cid,uint64_t seq){for(size_t i=0;i<count;i++)if(entries[i].cid==cid&&entries[i].seq==seq)return &entries[i];return NULL;}
static uint64_t lastseq(uint64_t cid){uint64_t x=0;for(size_t i=0;i<count;i++)if(entries[i].cid==cid&&entries[i].seq>x)x=entries[i].seq;return x;}
static void openledger(const char *name,int writable){
 ledgerfd=open(name,(writable?O_RDWR|O_CREAT:O_RDONLY),0600);if(ledgerfd<0)fatal("ledger open");if(writable&&flock(ledgerfd,LOCK_EX|LOCK_NB))fatal("ledger lock");
 entries=calloc(MAX_RECORDS,sizeof(*entries));if(!entries)fatal("index");
 unsigned char h[REC],body[MAX_PAYLOAD],d[32],ch[32];off_t at=0;
 for(;;){ssize_t n=pread(ledgerfd,h,REC,at);if(n<0)fatal("ledger read");if(n==0)break;
  if(n!=REC){if(writable&&ftruncate(ledgerfd,at)==0)break;errno=EINVAL;fatal("partial ledger header");}
  uint32_t len=be32(h+4);if(memcmp(h,"NLF1",4)||len<1||len>MAX_PAYLOAD){errno=EINVAL;fatal("ledger header");}
  n=pread(ledgerfd,body,len,at+REC);if(n!=(ssize_t)len){if(n>=0&&writable&&ftruncate(ledgerfd,at)==0)break;errno=EINVAL;fatal("partial ledger body");}
  uint64_t cid=be64(h+8),seq=be64(h+16),commit=be64(h+24);hash(body,len,d);chainhash(chain,cid,seq,len,d,ch);
  if(count==MAX_RECORDS||seq!=lastseq(cid)+1||commit!=count+1||memcmp(d,h+32,32)||memcmp(ch,h+64,32)){errno=EINVAL;fatal("ledger integrity");}
  Entry *e=&entries[count++];e->cid=cid;e->seq=seq;e->commit=commit;e->len=len;memcpy(e->digest,d,32);memcpy(e->chain,ch,32);memcpy(chain,ch,32);bytes+=len;at+=REC+len;
 }
 if(writable){
  if(lseek(ledgerfd,at,SEEK_SET)!=at||fsync(ledgerfd))fatal("ledger recovery sync");
  char *parent=strdup(name);if(!parent)fatal("parent path");char *slash=strrchr(parent,'/');
  if(slash){if(slash==parent)slash[1]=0;else *slash=0;}else{free(parent);parent=strdup(".");if(!parent)fatal("parent path");}
  int dirfd=open(parent,O_RDONLY|O_DIRECTORY);if(dirfd<0||fsync(dirfd))fatal("ledger directory sync");close(dirfd);free(parent);
 }
}
static void summary(FILE *f){char h[65];hex(chain,32,h);fprintf(f,"\"commits\":%zu,\"payload_bytes\":%" PRIu64 ",\"chain\":\"%s\",\"clients\":{",count,bytes,h);int first=1;for(size_t i=0;i<count;i++){int seen=0;for(size_t j=0;j<i;j++)if(entries[j].cid==entries[i].cid)seen=1;if(!seen){fprintf(f,"%s\"%" PRIu64 "\":%" PRIu64,first?"":",",entries[i].cid,lastseq(entries[i].cid));first=0;}}fprintf(f,"}");}
static int append(uint64_t cid,uint64_t seq,uint32_t len,const unsigned char *body,const unsigned char digest[32],Entry **answer){
 Entry *old=lookup(cid,seq);if(old){*answer=old;return old->len==len&&!memcmp(old->digest,digest,32)?1:3;}
 if(seq!=lastseq(cid)+1)return 2;
 if(count==MAX_RECORDS)return 5;
 unsigned char h[REC];memcpy(h,"NLF1",4);put32(h+4,len);put64(h+8,cid);put64(h+16,seq);put64(h+24,count+1);memcpy(h+32,digest,32);chainhash(chain,cid,seq,len,digest,h+64);
 if(allwrite(ledgerfd,h,sizeof h)||allwrite(ledgerfd,body,len)||fsync(ledgerfd))fatal("ledger commit fsync");
 Entry *e=&entries[count++];e->cid=cid;e->seq=seq;e->commit=count;e->len=len;memcpy(e->digest,digest,32);memcpy(e->chain,h+64,32);memcpy(chain,h+64,32);bytes+=len;*answer=e;return 0;
}
static volatile sig_atomic_t quitting;
static void on_signal(int unused){(void)unused;quitting=1;}
static int address(struct sockaddr_in *a,const char *ip,int port){memset(a,0,sizeof(*a));a->sin_family=AF_INET;a->sin_port=htons(port);return inet_pton(AF_INET,ip,&a->sin_addr)==1?0:-1;}
static int bind_socket(const char *ip,int port,int type){int fd=socket(AF_INET,type|SOCK_NONBLOCK,0),one=1;struct sockaddr_in a;if(fd<0)fatal("socket");setsockopt(fd,SOL_SOCKET,SO_REUSEADDR,&one,sizeof one);if(address(&a,ip,port)||bind(fd,(void*)&a,sizeof a))fatal("bind");return fd;}
typedef struct {int fd;size_t got,want,sent;unsigned char in[REQ+MAX_PAYLOAD],out[REP];int replying;} Conn;
static uint64_t accepted,duplicates,rejected,udp_rx,udp_tx,tcp_rx,tcp_tx;static unsigned char nonce[16];
static void serverstate(const char *state){char tmp[1024],n[33];hex(nonce,16,n);FILE *f=atomic_open(state,tmp);fprintf(f,"{\"role\":\"server\",\"pid\":%d,\"ram_nonce\":\"%s\",",getpid(),n);summary(f);fprintf(f,",\"connections\":%" PRIu64 ",\"duplicates\":%" PRIu64 ",\"rejected\":%" PRIu64 ",\"tcp_rx_bytes\":%" PRIu64 ",\"tcp_tx_bytes\":%" PRIu64 ",\"udp_rx\":%" PRIu64 ",\"udp_tx\":%" PRIu64 "}\n",accepted,duplicates,rejected,tcp_rx,tcp_tx,udp_rx,udp_tx);atomic_close(f,tmp,state);}
static void request(Conn *c){unsigned char digest[32];uint64_t cid=be64(c->in+8),seq=be64(c->in+16);uint32_t len=be32(c->in+24);hash(c->in+REQ,len,digest);Entry *e=NULL;int status=memcmp(digest,c->in+32,32)?4:append(cid,seq,len,c->in+REQ,digest,&e);if(status==1)duplicates++;else if(status>1)rejected++;memset(c->out,0,REP);memcpy(c->out,"NLR1",4);put32(c->out+4,status);put64(c->out+8,e?e->commit:0);put64(c->out+16,seq);put32(c->out+24,len);memcpy(c->out+32,digest,32);if(e)memcpy(c->out+64,e->chain,32);memcpy(c->out+96,nonce,16);put64(c->out+112,count);c->replying=1;c->sent=0;}
static int serve(int argc,char **argv){
 if(argc!=7){fprintf(stderr,"usage: net-ledger serve LEDGER BIND_IP TCP_PORT UDP_PORT STATE_JSON\n");return 2;}
 openledger(argv[2],1);random_bytes(nonce,sizeof nonce);int listener=bind_socket(argv[3],num(argv[4]),SOCK_STREAM),udp=bind_socket(argv[3],num(argv[5]),SOCK_DGRAM);if(listen(listener,32))fatal("listen");
 Conn *cs=calloc(MAX_CONN,sizeof(*cs));if(!cs)fatal("connections");for(int i=0;i<MAX_CONN;i++)cs[i].fd=-1;signal(SIGTERM,on_signal);signal(SIGINT,on_signal);serverstate(argv[6]);
 while(!quitting){struct pollfd pf[MAX_CONN+2];pf[0]=(struct pollfd){listener,POLLIN,0};pf[1]=(struct pollfd){udp,POLLIN,0};for(int i=0;i<MAX_CONN;i++)pf[i+2]=(struct pollfd){cs[i].fd,cs[i].replying?POLLOUT:POLLIN,0};int r=poll(pf,MAX_CONN+2,100);if(r<0){if(errno==EINTR)continue;fatal("poll");}
  if(pf[0].revents&POLLIN){int fd;while((fd=accept4(listener,NULL,NULL,SOCK_NONBLOCK))>=0){int i;for(i=0;i<MAX_CONN&&cs[i].fd>=0;i++);if(i==MAX_CONN)close(fd);else{cs[i].fd=fd;cs[i].got=0;cs[i].want=REQ;cs[i].replying=0;accepted++;int one=1;setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&one,sizeof one);}}}
  if(pf[1].revents&POLLIN){unsigned char b[65536];struct sockaddr_in peer;socklen_t n=sizeof peer;ssize_t m=recvfrom(udp,b,sizeof b,0,(void*)&peer,&n);if(m>=0){udp_rx++;if(sendto(udp,b,m,0,(void*)&peer,n)==m)udp_tx++;}}
  for(int i=0;i<MAX_CONN;i++){Conn *c=&cs[i];if(c->fd<0)continue;int bad=0;
   if(pf[i+2].revents&POLLOUT){ssize_t n=send(c->fd,c->out+c->sent,REP-c->sent,MSG_NOSIGNAL);if(n>0){c->sent+=n;tcp_tx+=n;if(c->sent==REP){c->replying=0;c->got=0;c->want=REQ;}}else if(n<0&&errno!=EAGAIN&&errno!=EWOULDBLOCK)bad=1;}
   if(pf[i+2].revents&POLLIN){ssize_t n=read(c->fd,c->in+c->got,c->want-c->got);if(n>0){c->got+=n;tcp_rx+=n;if(c->got==REQ&&c->want==REQ){uint32_t len=be32(c->in+24);if(memcmp(c->in,"NLD1",4)||len<1||len>MAX_PAYLOAD)bad=1;else c->want=REQ+len;}if(!bad&&c->got==c->want)request(c);}else if(n==0||(errno!=EAGAIN&&errno!=EWOULDBLOCK))bad=1;}
   if(pf[i+2].revents&(POLLERR|POLLNVAL))bad=1;
   if(bad){close(c->fd);c->fd=-1;}
  }
  serverstate(argv[6]);
 }
 for(int i=0;i<MAX_CONN;i++){if(cs[i].fd>=0)close(cs[i].fd);}
 serverstate(argv[6]);close(listener);close(udp);close(ledgerfd);return 0;
}
static int connect_to(const char *ip,int port,int type){int fd=socket(AF_INET,type,0);if(fd<0)return -1;struct timeval tv={2,0};setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof tv);setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof tv);struct sockaddr_in a;if(address(&a,ip,port)||connect(fd,(void*)&a,sizeof a)){close(fd);return -1;}if(type==SOCK_STREAM){int one=1;setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&one,sizeof one);}return fd;}
static void clientstate(const char *state,uint64_t cid,uint64_t first,uint64_t done,uint64_t seq,uint64_t commit,uint64_t retries,uint64_t dups,uint64_t tx,uint64_t rx,const char *ram,const unsigned char *server_nonce,int finished){char tmp[1024],n[33];hex(server_nonce,16,n);FILE *f=atomic_open(state,tmp);fprintf(f,"{\"role\":\"client\",\"pid\":%d,\"ram_nonce\":\"%s\",\"server_nonce\":\"%s\",\"client\":%" PRIu64 ",\"first\":%" PRIu64 ",\"completed\":%" PRIu64 ",\"last_seq\":%" PRIu64 ",\"last_commit\":%" PRIu64 ",\"retries\":%" PRIu64 ",\"duplicates\":%" PRIu64 ",\"tx_bytes\":%" PRIu64 ",\"rx_bytes\":%" PRIu64 ",\"finished\":%s}\n",getpid(),ram,n,cid,first,done,seq,commit,retries,dups,tx,rx,finished?"true":"false");atomic_close(f,tmp,state);}
static int client(int argc,char **argv){
 if(argc<10||argc>12){fprintf(stderr,"usage: net-ledger client IP PORT CLIENT_ID FIRST COUNT SIZE SEED STATE_JSON [DELAY_MS [DEADLINE_SECONDS]]\n");return 2;}
 uint64_t cid=num(argv[4]),first=num(argv[5]),total=num(argv[6]),size=num(argv[7]),seed=num(argv[8]),delay=argc>10?num(argv[10]):0;double end=now()+(argc>11?num(argv[11]):120);if(!cid||!first||!total||size<1||size>MAX_PAYLOAD)return 2;
 const char *state=argv[9];char hold[1024],held[1024],acks[1024],ram[33];path(hold,sizeof hold,state,".hold");path(held,sizeof held,state,".held");path(acks,sizeof acks,state,".acks");FILE *ack=fopen(acks,"w");if(!ack)fatal("ack log");unsigned char id[16],sn[16]={0},requestbuf[REQ+MAX_PAYLOAD],reply[REP];random_bytes(id,16);hex(id,16,ram);int fd=-1;uint64_t done=0,retries=0,dups=0,commit=0,tx=0,rx=0;
 signal(SIGTERM,on_signal);signal(SIGINT,on_signal);clientstate(state,cid,first,0,first-1,0,0,0,0,0,ram,sn,0);
 while(done<total&&!quitting&&now()<end){
  if(access(hold,F_OK)==0){FILE *f=fopen(held,"w");if(!f)fatal("held");fprintf(f,"%" PRIu64 "\n",first+done-1);fclose(f);usleep(20000);continue;}unlink(held);
  uint64_t seq=first+done;memset(requestbuf,0,REQ);memcpy(requestbuf,"NLD1",4);put64(requestbuf+8,cid);put64(requestbuf+16,seq);put32(requestbuf+24,size);payload(requestbuf+REQ,size,seed,cid,seq);hash(requestbuf+REQ,size,requestbuf+32);
  if(fd<0)fd=connect_to(argv[2],num(argv[3]),SOCK_STREAM);
  if(fd<0||allwrite(fd,requestbuf,REQ+size)||allread(fd,reply,REP)){if(fd>=0)close(fd);fd=-1;retries++;clientstate(state,cid,first,done,first+done-1,commit,retries,dups,tx,rx,ram,sn,0);usleep(100000);continue;}
  tx+=REQ+size;rx+=REP;uint32_t status=be32(reply+4);
  if(memcmp(reply,"NLR1",4)||status>1||be64(reply+16)!=seq||be32(reply+24)!=size||memcmp(reply+32,requestbuf+32,32)){fprintf(stderr,"reply verification failed status=%u seq=%" PRIu64 "\n",status,seq);fclose(ack);if(fd>=0)close(fd);return 3;}
  commit=be64(reply+8);if(status==1)dups++;memcpy(sn,reply+96,16);char d[65],ch[65],nn[33];hex(reply+32,32,d);hex(reply+64,32,ch);hex(sn,16,nn);fprintf(ack,"%" PRIu64 " %" PRIu64 " %u %s %s %s\n",seq,commit,status,d,ch,nn);fflush(ack);done++;clientstate(state,cid,first,done,seq,commit,retries,dups,tx,rx,ram,sn,done==total);if(delay)usleep(delay*1000);
 }
 if(fd>=0)close(fd);
 fclose(ack);unlink(held);clientstate(state,cid,first,done,first+done-1,commit,retries,dups,tx,rx,ram,sn,done==total);return done==total?0:4;
}
static int udp_probe(int argc,char **argv){
 if(argc!=8){fprintf(stderr,"usage: net-ledger udp IP PORT COUNT SIZE SEED STATE_JSON\n");return 2;}uint64_t total=num(argv[4]),size=num(argv[5]),seed=num(argv[6]);if(!total||size<1||size>1200)return 2;unsigned char sent[1200],received[1200];int fd=connect_to(argv[2],num(argv[3]),SOCK_DGRAM);if(fd<0)fatal("udp connect");Sha sh;init(&sh);uint64_t ok=0;double end=now()+120;for(uint64_t i=1;i<=total;i++){payload(sent,size,seed,0,i);int matched=0;while(now()<end){if(send(fd,sent,size,0)!=(ssize_t)size)continue;ssize_t n=recv(fd,received,sizeof received,0);if(n==(ssize_t)size&&!memcmp(sent,received,size)){matched=1;break;}}if(!matched)break;update(&sh,received,size);ok++;}unsigned char d[32];char h[65],tmp[1024];final(&sh,d);hex(d,32,h);FILE *f=atomic_open(argv[7],tmp);fprintf(f,"{\"sent\":%" PRIu64 ",\"received\":%" PRIu64 ",\"size\":%" PRIu64 ",\"bytes\":%" PRIu64 ",\"sha256\":\"%s\"}\n",total,ok,size,ok*size,h);atomic_close(f,tmp,argv[7]);close(fd);return ok==total?0:4;
}
int main(int argc,char **argv){signal(SIGPIPE,SIG_IGN);if(argc>1&&!strcmp(argv[1],"serve"))return serve(argc,argv);if(argc>1&&!strcmp(argv[1],"client"))return client(argc,argv);if(argc>1&&!strcmp(argv[1],"udp"))return udp_probe(argc,argv);if(argc==3&&!strcmp(argv[1],"inspect")){openledger(argv[2],0);printf("{");summary(stdout);printf("}\n");close(ledgerfd);return 0;}if(argc==3&&!strcmp(argv[1],"sha256")){unsigned char d[32];char h[65];hash(argv[2],strlen(argv[2]),d);hex(d,32,h);puts(h);return 0;}fprintf(stderr,"net-ledger: serve | client | udp | inspect | sha256\n");return 2;}
