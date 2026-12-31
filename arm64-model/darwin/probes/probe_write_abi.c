// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// probe_write_abi.c — Probe P3: checks callee-saved X19–X29, SP, image `.data`, caller stack,
// `___error()` address/stability/preservation, and exact lowest byte changed below SP (stack
// depth used) across real `_write` and `___error` calls.
// Non-blocking, non-faulting, bounded execution time.
//
// Build & run on Apple silicon macOS:
//   clang -arch arm64 -O2 probe_write_call.S probe_write_abi.c -o probe_write_abi && ./probe_write_abi

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define PROBE_STACK_WINDOW 65536ULL

struct probe_abi_out {
    uint64_t before_regs[12];
    uint64_t after_regs[12];
    uint64_t caller_stack_ok;
    uint64_t stack_used_bytes;
};

extern uint64_t probe_call_write(int fd, const void *buf, size_t len, struct probe_abi_out *out);
extern uint64_t probe_call_error(struct probe_abi_out *out);

// Canary data placed in the Mach-O image's writable __DATA segment (below the main stack).
static volatile uint64_t g_image_canary[4] = {
    0x0123456789abcdefULL,
    0xfedcba9876543210ULL,
    0xdeadbeefcafebabeULL,
    0xa5a5a5a55a5a5a5aULL,
};

static int image_canary_intact(void) {
    return g_image_canary[0] == 0x0123456789abcdefULL &&
           g_image_canary[1] == 0xfedcba9876543210ULL &&
           g_image_canary[2] == 0xdeadbeefcafebabeULL &&
           g_image_canary[3] == 0xa5a5a5a55a5a5a5aULL;
}

static int regs_match(const uint64_t *a, const uint64_t *b, int count) {
    for (int i = 0; i < count; i++) {
        if (a[i] != b[i]) return 0;
    }
    return 1;
}

int main(void) {
    struct probe_abi_out out_e1, out_wfail, out_e2, out_e3, out_wok;
    memset(&out_e1, 0, sizeof(out_e1));
    memset(&out_wfail, 0, sizeof(out_wfail));
    memset(&out_e2, 0, sizeof(out_e2));
    memset(&out_e3, 0, sizeof(out_e3));
    memset(&out_wok, 0, sizeof(out_wok));

    // 1. Call ___error() before _write to capture initial errno pointer.
    uint64_t err_ptr_1 = probe_call_error(&out_e1);
    size_t pt_stack = pthread_get_stacksize_np(pthread_self());
    void *pt_top = pthread_get_stackaddr_np(pthread_self());
    uintptr_t stack_hi = (uintptr_t)pt_top;
    uintptr_t stack_lo = stack_hi - pt_stack;
    int outside_stack = ((uintptr_t)err_ptr_1 + 4 <= stack_lo) || ((uintptr_t)err_ptr_1 >= stack_hi);

    // 2. Call failing _write(-1, "x", 1) — non-blocking EBADF.
    const char msg[2] = { 'x', '\0' };
    uint64_t write_fail_x0 = probe_call_write(-1, msg, 1, &out_wfail);
    int w_regs_ok = regs_match(out_wfail.before_regs, out_wfail.after_regs, 11);
    int w_sp_ok = (out_wfail.before_regs[11] == out_wfail.after_regs[11]);
    int w_img_ok = image_canary_intact();
    int w_stk_ok = (out_wfail.caller_stack_ok == 1);

    // 3. Call ___error() immediately after failing _write.
    uint64_t err_ptr_2 = probe_call_error(&out_e2);
    int err_after_write = err_ptr_2 ? *(int *)(uintptr_t)err_ptr_2 : -1;
    int e_regs_ok = regs_match(out_e2.before_regs, out_e2.after_regs, 11);
    int e_sp_ok = (out_e2.before_regs[11] == out_e2.after_regs[11]);
    int e_img_ok = image_canary_intact();
    int e_stk_ok = (out_e2.caller_stack_ok == 1);

    // 4. Call ___error() a third time to verify it does not modify *___error().
    uint64_t err_ptr_3 = probe_call_error(&out_e3);
    int err_after_third = err_ptr_3 ? *(int *)(uintptr_t)err_ptr_3 : -1;
    int cell_unchanged = (err_after_write == EBADF && err_after_third == EBADF);

    // 5. Also verify a succeeding _write on an O_NONBLOCK pipe preserves frame & returns 2.
    int pfd[2];
    int ok_pipe = (pipe(pfd) == 0);
    int write_ok_x0 = -1, write_ok_frame = 0;
    if (ok_pipe) {
        int fl = fcntl(pfd[1], F_GETFL);
        if (fl >= 0) fcntl(pfd[1], F_SETFL, fl | O_NONBLOCK);
        write_ok_x0 = (int)probe_call_write(pfd[1], "hi", 2, &out_wok);
        write_ok_frame = regs_match(out_wok.before_regs, out_wok.after_regs, 11) &&
                         (out_wok.before_regs[11] == out_wok.after_regs[11]) &&
                         image_canary_intact() && (out_wok.caller_stack_ok == 1);
        close(pfd[0]);
        close(pfd[1]);
    }

    printf("W1_WRITE_CALLEE_SAVED_OK=%d\n", w_regs_ok);
    printf("W2_WRITE_SP_UNCHANGED=%d\n", w_sp_ok);
    printf("W3_WRITE_IMAGE_DATA_UNCHANGED=%d IMAGE_BELOW_STACK=%d\n",
           w_img_ok, ((uintptr_t)&g_image_canary[0] < stack_lo));
    printf("W4_WRITE_CALLER_STACK_UNCHANGED=%d\n", w_stk_ok);
    printf("W5_WRITE_FAIL_X0=0x%016llx ERRNO=%d (EBADF=%d)\n",
           (unsigned long long)write_fail_x0, err_after_write, EBADF);
    printf("W6_ERRNO_PTR=0x%016llx STABLE=%d ALIGN4=%d ABOVE_PAGEZERO=%d OUTSIDE_STACK=%d\n",
           (unsigned long long)err_ptr_2,
           (err_ptr_1 != 0 && err_ptr_1 == err_ptr_2 && err_ptr_2 == err_ptr_3),
           (err_ptr_2 != 0 && (err_ptr_2 % 4 == 0)),
           (err_ptr_2 >= 0x100000000ULL),
           outside_stack);
    printf("W7_ERROR_FN_PRESERVES_ALL=%d CELL_UNCHANGED=%d\n",
           (e_regs_ok && e_sp_ok && e_img_ok && e_stk_ok), cell_unchanged);
    printf("W8_WRITE_OK_X0=%d FRAME_OK=%d OK_STACK_BYTES=%llu\n",
           write_ok_x0, write_ok_frame, (unsigned long long)out_wok.stack_used_bytes);
    printf("W9_WRITE_FAIL_STACK_BYTES=%llu WINDOW=%llu\n",
           (unsigned long long)out_wfail.stack_used_bytes,
           (unsigned long long)PROBE_STACK_WINDOW);
    printf("W10_ERROR_FN_STACK_BYTES=%llu WINDOW=%llu\n",
           (unsigned long long)out_e2.stack_used_bytes,
           (unsigned long long)PROBE_STACK_WINDOW);
    fflush(stdout);
    return 0;
}
