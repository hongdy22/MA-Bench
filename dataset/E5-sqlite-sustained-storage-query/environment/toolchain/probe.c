#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
struct mixed { uint64_t n; double x; };
extern struct mixed rust_callback(uint64_t,double,uint64_t,double,uint64_t,double,
                                  uint64_t,double,uint64_t,double,uint64_t,double,
                                  uint64_t,double,uint64_t,double,uint64_t,double);
int main(void){
  struct mixed v=rust_callback(1,0.5,2,1.5,3,2.5,4,3.5,5,4.5,6,5.5,7,6.5,8,7.5,9,8.5);
  if(sizeof(void*)!=8||sizeof(long)!=8||v.n!=45||v.x!=40.5)return 1;
  puts("native-c-rust-abi-ok");return 0;
}
