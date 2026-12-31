ENTRY(_start)
SECTIONS { . = 0x80000000; .text : { *(.text.init) *(.text*) } .rodata : { *(.rodata*) } .data : { *(.sdata*) *(.data*) } .bss : { *(.sbss*) *(.bss*) *(COMMON) } }
