.option norvc
.section .text.init
.globl _start
_start:
 csrr a0,mhartid
 la sp,stacks
 addi t0,a0,1
 slli t0,t0,14
 add sp,sp,t0
 call main
1: wfi
 j 1b
.section .bss
.balign 16
stacks: .skip 65536
