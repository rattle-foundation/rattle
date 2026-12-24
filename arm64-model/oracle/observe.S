// SPDX-License-Identifier: Apache-2.0
// observe(x, y, record, function, nzcv). Test functions use x0, x1, FP,
// LR and SP only. Keep the record and recovery SP in x19 and x20.
.text
.p2align 2
#ifdef __APPLE__
.globl _observe
_observe:
#else
.globl observe
observe:
#endif
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    stp x19, x20, [sp, #-16]!
    mov x19, x2
    mov x20, sp
    adr x5, 1f
    stp x20, x29, [x19]
    str x5, [x19, #16]
    msr nzcv, x4
    blr x3
1:
    mrs x6, nzcv
    mov x5, sp
    stp x0, x1, [x19, #24]
    stp x5, x29, [x19, #40]
    stp x30, x6, [x19, #56]
    mov sp, x20
    ldp x19, x20, [sp], #16
    ldp x29, x30, [sp], #16
    ret
#ifndef __APPLE__
.section .note.GNU-stack,"",%progbits
#endif
