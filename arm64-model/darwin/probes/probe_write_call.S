// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// probe_write_call.S — Direct Apple silicon ARM64 ABI and stack-depth harness around
// `_write` and `___error`.
//
// Verifies X19–X29, SP, and caller-stack canaries ([SP + 0..15]), and fills 64 KiB
// below SP ([SP - 65536, SP - 1]) with a position-dependent byte pattern before each
// call to measure the exact lowest byte changed below SP.
//
// Note: Apple's arm64 assembler treats `;` as a comment delimiter, so every instruction
// is placed on its own line. Never reads or writes X18.
//
// struct probe_abi_out layout (208 bytes):
//   offset   0.. 95: uint64_t before_regs[12]   (X19..X29, SP)
//   offset  96..191: uint64_t after_regs[12]    (X19..X29, SP)
//   offset 192:      uint64_t caller_stack_ok   (1 = intact, 0 = clobbered)
//   offset 200:      uint64_t stack_used_bytes  (0..65536; 65536 = window saturated)

.text

// uint64_t probe_call_write(int fd, const void *buf, size_t len, struct probe_abi_out *out)
.align 2
.globl _probe_call_write
_probe_call_write:
    sub  sp, sp, #160
    stp  x29, x30, [sp, #144]
    add  x29, sp, #144
    stp  x19, x20, [sp, #64]
    stp  x21, x22, [sp, #80]
    stp  x23, x24, [sp, #96]
    stp  x25, x26, [sp, #112]
    stp  x27, x28, [sp, #128]

    // Save `out` pointer above the caller-stack canary slot [sp, #0..15].
    str  x3, [sp, #16]

    // Write caller-stack canary qwords at [sp, #0] and [sp, #8].
    movz x9, #0x1122, lsl #48
    movk x9, #0x3344, lsl #32
    movk x9, #0x5566, lsl #16
    movk x9, #0x7788
    movz x10, #0x8877, lsl #48
    movk x10, #0x6655, lsl #32
    movk x10, #0x4433, lsl #16
    movk x10, #0x2211
    stp  x9, x10, [sp, #0]

    // Load distinct 64-bit canaries into X19..X28 (each movk on its own line).
    movz x19, #0x1919, lsl #48
    movk x19, #0x1919
    movz x20, #0x2020, lsl #48
    movk x20, #0x2020
    movz x21, #0x2121, lsl #48
    movk x21, #0x2121
    movz x22, #0x2222, lsl #48
    movk x22, #0x2222
    movz x23, #0x2323, lsl #48
    movk x23, #0x2323
    movz x24, #0x2424, lsl #48
    movk x24, #0x2424
    movz x25, #0x2525, lsl #48
    movk x25, #0x2525
    movz x26, #0x2626, lsl #48
    movk x26, #0x2626
    movz x27, #0x2727, lsl #48
    movk x27, #0x2727
    movz x28, #0x2828, lsl #48
    movk x28, #0x2828

    // Snapshot X19..X29 and SP into out->before_regs[0..11].
    ldr  x11, [sp, #16]
    stp  x19, x20, [x11, #0]
    stp  x21, x22, [x11, #16]
    stp  x23, x24, [x11, #32]
    stp  x25, x26, [x11, #48]
    stp  x27, x28, [x11, #64]
    mov  x12, sp
    stp  x29, x12, [x11, #80]

    // Fill [sp - 65536, sp - 1] downward (d = 1..65536) with byte = (d ^ 0xA5) & 0xFF
    // without touching SP, X0..X2, or X19..X29.
    movz x9, #0xa5
    mov  x11, #1
    movz x12, #1, lsl #16
1:
    eor  x13, x11, x9
    sub  x14, sp, x11
    strb w13, [x14]
    add  x11, x11, #1
    cmp  x11, x12
    b.le 1b

    // Invoke libSystem's _write(X0=fd, X1=buf, X2=len).
    bl   _write

    // Save raw 64-bit return value X0 in x10.
    mov  x10, x0

    // Scan from d = 65536 (lowest address sp - 65536) up toward sp - 1 to find the
    // lowest byte changed below SP.
    movz x9, #0xa5
    movz x11, #1, lsl #16
    mov  x15, #0
2:
    eor  x13, x11, x9
    uxtb w13, w13
    sub  x14, sp, x11
    ldrb w12, [x14]
    cmp  w12, w13
    b.ne 3f
    subs x11, x11, #1
    b.ne 2b
    b    4f
3:
    mov  x15, x11
4:
    // Store stack_used_bytes and snapshot X19..X29 and SP into out->after_regs[0..11].
    ldr  x11, [sp, #16]
    str  x15, [x11, #200]
    stp  x19, x20, [x11, #96]
    stp  x21, x22, [x11, #112]
    stp  x23, x24, [x11, #128]
    stp  x25, x26, [x11, #144]
    stp  x27, x28, [x11, #160]
    mov  x12, sp
    stp  x29, x12, [x11, #176]

    // Verify caller-stack canaries at [sp, #0..15].
    ldp  x12, x13, [sp, #0]
    movz x9, #0x1122, lsl #48
    movk x9, #0x3344, lsl #32
    movk x9, #0x5566, lsl #16
    movk x9, #0x7788
    movz x14, #0x8877, lsl #48
    movk x14, #0x6655, lsl #32
    movk x14, #0x4433, lsl #16
    movk x14, #0x2211
    mov  x15, #0
    cmp  x12, x9
    b.ne 5f
    cmp  x13, x14
    b.ne 5f
    mov  x15, #1
5:
    str  x15, [x11, #192]

    // Restore caller's registers and return raw X0.
    ldp  x19, x20, [sp, #64]
    ldp  x21, x22, [sp, #80]
    ldp  x23, x24, [sp, #96]
    ldp  x25, x26, [sp, #112]
    ldp  x27, x28, [sp, #128]
    ldp  x29, x30, [sp, #144]
    add  sp, sp, #160
    mov  x0, x10
    ret

// uint64_t probe_call_error(struct probe_abi_out *out)
// Same ABI and 64 KiB stack-depth harness around `bl ___error`.
.align 2
.globl _probe_call_error
_probe_call_error:
    sub  sp, sp, #160
    stp  x29, x30, [sp, #144]
    add  x29, sp, #144
    stp  x19, x20, [sp, #64]
    stp  x21, x22, [sp, #80]
    stp  x23, x24, [sp, #96]
    stp  x25, x26, [sp, #112]
    stp  x27, x28, [sp, #128]

    str  x0, [sp, #16]

    movz x9, #0x1122, lsl #48
    movk x9, #0x3344, lsl #32
    movk x9, #0x5566, lsl #16
    movk x9, #0x7788
    movz x10, #0x8877, lsl #48
    movk x10, #0x6655, lsl #32
    movk x10, #0x4433, lsl #16
    movk x10, #0x2211
    stp  x9, x10, [sp, #0]

    movz x19, #0x1919, lsl #48
    movk x19, #0x1919
    movz x20, #0x2020, lsl #48
    movk x20, #0x2020
    movz x21, #0x2121, lsl #48
    movk x21, #0x2121
    movz x22, #0x2222, lsl #48
    movk x22, #0x2222
    movz x23, #0x2323, lsl #48
    movk x23, #0x2323
    movz x24, #0x2424, lsl #48
    movk x24, #0x2424
    movz x25, #0x2525, lsl #48
    movk x25, #0x2525
    movz x26, #0x2626, lsl #48
    movk x26, #0x2626
    movz x27, #0x2727, lsl #48
    movk x27, #0x2727
    movz x28, #0x2828, lsl #48
    movk x28, #0x2828

    ldr  x11, [sp, #16]
    stp  x19, x20, [x11, #0]
    stp  x21, x22, [x11, #16]
    stp  x23, x24, [x11, #32]
    stp  x25, x26, [x11, #48]
    stp  x27, x28, [x11, #64]
    mov  x12, sp
    stp  x29, x12, [x11, #80]

    movz x9, #0xa5
    mov  x11, #1
    movz x12, #1, lsl #16
6:
    eor  x13, x11, x9
    sub  x14, sp, x11
    strb w13, [x14]
    add  x11, x11, #1
    cmp  x11, x12
    b.le 6b

    bl   ___error

    mov  x10, x0

    movz x9, #0xa5
    movz x11, #1, lsl #16
    mov  x15, #0
7:
    eor  x13, x11, x9
    uxtb w13, w13
    sub  x14, sp, x11
    ldrb w12, [x14]
    cmp  w12, w13
    b.ne 8f
    subs x11, x11, #1
    b.ne 7b
    b    9f
8:
    mov  x15, x11
9:
    ldr  x11, [sp, #16]
    str  x15, [x11, #200]
    stp  x19, x20, [x11, #96]
    stp  x21, x22, [x11, #112]
    stp  x23, x24, [x11, #128]
    stp  x25, x26, [x11, #144]
    stp  x27, x28, [x11, #160]
    mov  x12, sp
    stp  x29, x12, [x11, #176]

    ldp  x12, x13, [sp, #0]
    movz x9, #0x1122, lsl #48
    movk x9, #0x3344, lsl #32
    movk x9, #0x5566, lsl #16
    movk x9, #0x7788
    movz x14, #0x8877, lsl #48
    movk x14, #0x6655, lsl #32
    movk x14, #0x4433, lsl #16
    movk x14, #0x2211
    mov  x15, #0
    cmp  x12, x9
    b.ne 10f
    cmp  x13, x14
    b.ne 10f
    mov  x15, #1
10:
    str  x15, [x11, #192]

    ldp  x19, x20, [sp, #64]
    ldp  x21, x22, [sp, #80]
    ldp  x23, x24, [sp, #96]
    ldp  x25, x26, [sp, #112]
    ldp  x27, x28, [sp, #128]
    ldp  x29, x30, [sp, #144]
    add  sp, sp, #160
    mov  x0, x10
    ret
