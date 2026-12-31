typedef unsigned long u64;
static volatile u64 slots[4];
static u64 values[256];
static u64 mix(u64 x){x^=x>>30;x*=0xbf58476d1ce4e5b9UL;x^=x>>27;x*=0x94d049bb133111ebUL;return x^(x>>31);}
static void tx(char c){volatile unsigned char*u=(void*)0x10000000;while(!(u[5]&32)){}u[0]=c;}
static void text(const char*s){while(*s)tx(*s++);}
static void value(const char*name,u64 x){text(name);tx(' ');for(int n=60;n>=0;n-=4)tx("0123456789abcdef"[(x>>n)&15]);tx('\n');}
void main(u64 hart){
 slots[hart]=mix(hart+SEED)|1;
 if(hart)return;
 u64 s=0;for(int h=0;h<HARTS;h++){while(!slots[h]){}s^=slots[h];}
 value("arithmetic",s);
 for(int n=0;n<256;n++)values[n]=mix(n+s);
 for(int n=255;n>=0;n--)s=mix(s^values[n]);
 value("memory",s);text("READY\n");
 volatile unsigned char*u=(void*)0x10000000;u64 hash=14695981039346656037UL;
 for(;;){while(!(u[5]&1)){}unsigned char c=u[0];if(c=='\n')break;hash=(hash^c)*1099511628211UL;}
 value("console",hash);text("DONE\n");*(volatile unsigned*)0x100000=0x5555;for(;;){}
}
