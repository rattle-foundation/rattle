#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that the ARM64 linker writes the same bytes however it was compiled itself. $RATTLE has it at O3, which this
# test assumes and can't see, and the last argument is the same linker at the dev level. An `as` whose number doesn't fit
# has no fixed value in a crate that is to be proved, as the linker's is, and ordinary builds skip its proofs. At O3,
# `-3 as u32` gave the bits of -1, so a function that saves X19 to X24 saved them on top of its caller's FP. It returned
# with the wrong FP, and its caller could fail when it used that. No ARM64 machine is needed.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
dev_linker=$(realpath -s "${@: -1}")
core=$(realpath -s "$(dirname "$0")/../../library/core/src/lib.rt")
mkdir -p "$1"
cd "$1"

# It has what the linker encodes with a negative number or with half of a wide one: saved registers, locals more
# than 256 bytes below FP, calls and loops that jump back, and constants of 128 bits.
cat > app.rt << 'END_OF_APP'
use core::hint::black_box;

const WIDE: u128 = 0xFEDC_BA98_7654_3210_8123_4567_89AB_CDEF;

#[inline(never)]
fn mix(a: u64, b: u64) -> u64 { a.rotate_left(7) ^ b }

#[inline(never)]
fn busy(n: u64) -> u64 {
    let mut a = n;
    let mut b = n ^ 1;
    let mut c = n ^ 2;
    let mut d = n ^ 3;
    let mut e = n ^ 4;
    let mut f = n ^ 5;
    let mut g = n ^ 6;
    let mut i = 0u64;
    while i < n {
        a = mix(a, b);
        b = mix(b, c);
        c = mix(c, d);
        d = mix(d, e);
        e = mix(e, f);
        f = mix(f, g);
        g = mix(g, a);
        i = i.wrapping_add(1);
    }
    a ^ b ^ c ^ d ^ e ^ f ^ g
}

#[inline(never)]
fn deep(n: u8) -> u8 {
    let mut large = [n; 600];
    let after = black_box(n);
    if let Some(first) = black_box(&mut large).get_mut(599) { *first = after.wrapping_add(1); }
    large.get(599).copied().unwrap_or(0)
}

#[inline(never)]
fn wide(x: u128) -> u8 {
    match x {
        0xFFFF_0000_0000_0000_FFFF_0000_0000_0001 => 1,
        WIDE => 2,
        _ => 3,
    }
}

fn main() -> u8 {
    if black_box(busy(black_box(9))) == 0 { return 1; }
    if deep(black_box(4)) != 5 { return 2; }
    if wide(black_box(WIDE)) != 2 { return 3; }
    0
}
END_OF_APP

names=(--library-crates core)
"$rattle" interface --crate-name core "${names[@]}" --output core.rti --codegen-output core.rtc "$core"
"$rattle" mir --crate-name core "${names[@]}" --output core.mir "$core"
"$rattle" mir --crate-name app "${names[@]}" --interface core.rti --codegen-interface core.rtc --output app.mir app.rt

for target in arm64-macos aarch64-linux; do
    "$rattle" arm64-link --unproved --target $target "${names[@]}" --crate-name app --output app.$target core.mir app.mir
done
"$dev_linker" app app.dev none core.mir app.mir
cmp app.arm64-macos app.dev

# A function keeps its caller's FP and LR at [FP, #0] to [FP, #16], where only `stp x29, x30, [sp, #-16]!` may write.
# This finds each STP, STUR and STR of 64 bits that has FP as its base and reaches into them.
for image in app.arm64-macos app.aarch64-linux app.dev; do
    size=$(($(wc -c < $image) / 4 * 4))
    head -c $size $image | od -An -v -t u4 -w4 | awk -v image=$image '
        int($1 / 32) % 32 != 29 { next }
        int($1 / 4194304) == 676 {
            offset = int($1 / 32768) % 128
            offset = 8 * (offset > 63 ? offset - 128 : offset)
            if (offset == -24 && $1 % 32 == 19) saves++
            if (offset > -16 && offset < 16) bad++
        }
        int($1 / 2097152) == 1984 && int($1 / 1024) % 4 == 0 {
            offset = int($1 / 4096) % 512
            offset = offset > 255 ? offset - 512 : offset
            if (offset > -8 && offset < 16) bad++
        }
        int($1 / 4194304) == 996 && int($1 / 1024) % 4096 < 2 { bad++ }
        END {
            if (bad) { print image ": " bad " stores overwrite the FP or LR of their caller"; exit 1 }
            if (!saves) { print image ": no function saves X19 and X20, so this test checks nothing"; exit 1 }
        }'
done
