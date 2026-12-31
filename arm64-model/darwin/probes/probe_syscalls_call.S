// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// probe_syscalls_call.S — Apple silicon ARM64 call wrappers around `_close` and `_openat`.
//
// Invoked from C (`probe_syscalls.c`) as ordinary external functions returning `uint64_t`
// so the C compiler's calling convention accounts for every caller-saved general-purpose
// register (X0–X17, X30), SIMD/FP register (V0–V7, V16–V31), flags, and memory, while
// returning the full raw 64-bit X0 untouched. Never reads or writes X18 or any callee-saved
// register.

.text

// uint64_t raw_close_x0(int fd)
.align 2
.globl _raw_close_x0
_raw_close_x0:
    stp  x29, x30, [sp, #-16]!
    mov  x29, sp
    bl   _close
    ldp  x29, x30, [sp], #16
    ret

// uint64_t raw_openat_x0(int dirfd, const char *path, int flags, uint64_t mode)
// On Apple ARM64, variadic arguments (`mode`) are passed on the stack at [SP + 0]
// with SP 16-byte aligned.
.align 2
.globl _raw_openat_x0
_raw_openat_x0:
    sub  sp, sp, #32
    stp  x29, x30, [sp, #16]
    add  x29, sp, #16
    str  x3, [sp, #0]
    bl   _openat
    ldp  x29, x30, [sp, #16]
    add  sp, sp, #32
    ret
