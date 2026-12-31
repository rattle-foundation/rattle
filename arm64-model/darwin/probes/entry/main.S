// SPDX-License-Identifier: Apache-2.0
.text
.p2align 2
.globl _main
_main:
#ifdef REPORT_MISALIGNED_SP
    sub x3, sp, #8
#else
    mov x3, sp
#endif
    mov x10, x19
    mov x11, x20
    mov x12, x27
Lprefix:
    adr x27, Lprefix
    movz x9, #(ENTRY_OFFSET & 0xffff)
    movk x9, #(ENTRY_OFFSET >> 16), lsl #16
    sub x27, x27, x9
    mov x19, x1
    mov x20, x2
    mov x4, x19
    mov x5, x20
    mov x6, x27
    adr x7, Lprefix
    mov x19, x10
    mov x20, x11
    mov x27, x12
    b _inspect_entry
