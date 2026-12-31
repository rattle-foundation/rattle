// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

// Large results where the adapter's frame is a page or more: a result of 8192 bytes, and one of 64 bytes beside an
// argument of 4096 bytes. One of 64 bytes alone has a small frame.

#include <stdint.h>
#include <stdio.h>
#define MS __attribute__((ms_abi))

typedef struct { uint64_t w[8]; } Mid;
typedef struct { uint64_t w[512]; } Page;
typedef struct { uint64_t w[1024]; } Big;

MS Mid make_mid(uint64_t seed) { Mid r; for (int i = 0; i < 8; i++) r.w[i] = seed + i; return r; }
MS Big make_big(uint64_t seed) { Big r; for (int i = 0; i < 1024; i++) r.w[i] = seed + i; return r; }
MS Mid make_mid_beside(Page page, uint64_t seed) {
    Mid r;
    for (int i = 0; i < 8; i++) r.w[i] = seed + page.w[64 * i] + page.w[511 - i];
    return r;
}

MS Big r_make_big(uint64_t);
MS Mid r_make_mid_beside(Page, uint64_t);

uint64_t call_large(void) {
    uint64_t failures = 0;
    Big big = r_make_big(5);
    for (int i = 0; i < 1024; i++)
        if (big.w[i] != 5 + (uint64_t)i) { printf("C: r_make_big: word %d is wrong\n", i); failures++; break; }
    Page page;
    for (int i = 0; i < 512; i++) page.w[i] = 3 * i;
    Mid mid = r_make_mid_beside(page, 9);
    for (int i = 0; i < 8; i++)
        if (mid.w[i] != 9 + page.w[64 * i] + page.w[511 - i]) { printf("C: r_make_mid_beside: word %d is wrong\n", i); failures++; break; }
    return failures;
}
