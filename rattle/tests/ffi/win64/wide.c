// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

// What Microsoft's convention does with 128-bit integers that it can carry: as arguments, by the address of a copy,
// and inside a struct, whose result comes back in memory.

#include <stdint.h>
#include <stdio.h>
#define MS __attribute__((ms_abi))

typedef unsigned __int128 u128;
typedef __int128 i128;
typedef struct { i128 x; } Wide;

MS uint64_t take_wide_integers(uint64_t a, u128 b, i128 c, uint64_t *out) {
    *out = a + (uint64_t)(b >> 64) + (uint64_t)(c >> 64);
    return (uint64_t)b + (uint64_t)c;
}
MS Wide make_wide_struct(uint64_t x, uint64_t *out) {
    *out = x + 1;
    Wide r = { (i128)(((u128)(uint64_t)-(int64_t)x << 64) | (x + 7)) };
    return r;
}

MS uint64_t r_take_wide_integers(uint64_t, u128, i128, uint64_t *);
MS Wide r_make_wide_struct(uint64_t, uint64_t *);

uint64_t call_wide(void) {
    uint64_t failures = 0, out = 0;
    u128 b = ((u128)3 << 64) | 4;
    i128 c = -(i128)b;
    if (r_take_wide_integers(5, b, c, &out) != (uint64_t)b + (uint64_t)c || out != 5 + 3 + (uint64_t)(c >> 64)) {
        printf("C: r_take_wide_integers: wrong\n");
        failures++;
    }
    Wide w = r_make_wide_struct(11, &out);
    if (out != 12 || (uint64_t)w.x != 18 || (uint64_t)(w.x >> 64) != (uint64_t)-11) {
        printf("C: r_make_wide_struct: wrong\n");
        failures++;
    }
    return failures;
}
