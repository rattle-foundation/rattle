// SPDX-License-Identifier: Apache-2.0
.text
.p2align 2
.globl _exit_sequence
_exit_sequence:
    // The full image offset is subtracted by the C caller.
    mov x27,x1
    .long 0xd2880010
    .long 0xf2a06e30
    .long 0x8b100370
    .long 0xf9400210
    .long 0xd63f0200
    .long 0xd4200000
