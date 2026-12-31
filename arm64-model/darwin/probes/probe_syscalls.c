// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// probe_syscalls.c — Non-blocking, non-faulting Mac probe for libSystem.B.dylib ABI details.
//
// Build & run on Apple silicon macOS:
//   clang -arch arm64 -O2 probe_syscalls_call.S probe_syscalls.c -o probe_syscalls && ./probe_syscalls

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

// Inspect FULL 64-bit X0 returned on error (-1) from 32-bit int functions _close and _openat.
// Defined in probe_syscalls_call.S as ordinary Apple ARM64 functions so the C compiler's calling
// convention accounts for every caller-saved GPR and SIMD/FP register (V0–V7, V16–V31).
extern uint64_t raw_close_x0(int fd);
extern uint64_t raw_openat_x0(int dirfd, const char *path, int flags, uint64_t mode);

static int set_nonblock(int fd) {
    int fl = fcntl(fd, F_GETFL);
    if (fl < 0) return -1;
    return fcntl(fd, F_SETFL, fl | O_NONBLOCK);
}

// Run a zero-length (void *)1 probe in a forked child so even a hypothetical fault on __PAGEZERO
// cannot crash the parent probe runner.
static void run_addr1_len0_probe(const char *label, int is_write, int fd) {
    fflush(stdout);
    pid_t pid = fork();
    if (pid == 0) {
        errno = 0;
        ssize_t r = is_write ? write(fd, (const void *)1, 0) : read(fd, (void *)1, 0);
        int e = errno;
        printf("%s=RET(%zd) ERRNO=%d\n", label, r, e);
        fflush(stdout);
        _exit(0);
    }
    int status = 0;
    if (pid > 0 && waitpid(pid, &status, 0) == pid) {
        if (WIFSIGNALED(status)) {
            printf("%s=SIGNAL(%d)\n", label, WTERMSIG(status));
        }
    } else {
        printf("%s=FORK_ERR\n", label);
    }
}

int main(void) {
    // 1. Check full 64-bit X0 on error from _close(-1) and _openat(..., O_RDONLY, 0).
    errno = 0;
    uint64_t cx0 = raw_close_x0(-1);
    int cerr = errno;
    errno = 0;
    uint64_t ox0 = raw_openat_x0(AT_FDCWD, "/nonexistent_rattle_probe_path_459", O_RDONLY, 0);
    int oerr = errno;
    printf("S1_CLOSE_X0=0x%016llx ERRNO=%d (EBADF=%d)\n", (unsigned long long)cx0, cerr, EBADF);
    printf("S1_OPENAT_X0=0x%016llx ERRNO=%d (ENOENT=%d)\n", (unsigned long long)ox0, oerr, ENOENT);

    // 2. Non-blocking, non-faulting INT_MAX + 1 cap checks for read() and write().
    // Both pipe ends are O_NONBLOCK, and each oversized call receives an anonymous mmap
    // covering the entire requested length (INT_MAX + 1 = 2 GiB; untouched anonymous pages
    // consume no physical memory), so the kernel has a valid address range across the full
    // request even if it does not reject the length up front.
    int pfd[2];
    if (pipe(pfd) != 0 || set_nonblock(pfd[0]) != 0 || set_nonblock(pfd[1]) != 0) {
        perror("pipe/O_NONBLOCK");
        return 1;
    }

    char valid_buf[4096];
    memset(valid_buf, 'A', sizeof(valid_buf));
    const size_t over_len = (size_t)INT_MAX + 1ULL;

    // Read on EMPTY O_NONBLOCK pipe with nbyte = INT_MAX + 1 into a full-size writable mapping:
    errno = 0;
    void *r_buf = mmap(NULL, over_len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (r_buf == MAP_FAILED) {
        int mmap_err = errno;
        printf("S2_READ_GT_INTMAX=INCONCLUSIVE MMAP_ERRNO=%d\n", mmap_err);
    } else {
        errno = 0;
        ssize_t r_over = read(pfd[0], r_buf, over_len);
        int r_over_err = errno;
        printf("S2_READ_GT_INTMAX=%zd ERRNO=%d (EINVAL=%d EAGAIN=%d)\n",
               r_over, r_over_err, EINVAL, EAGAIN);
        munmap(r_buf, over_len);
    }

    // Fill O_NONBLOCK pipe until EAGAIN, then write from a full-size readable mapping:
    ssize_t fill_rc;
    int fill_err = 0;
    do {
        errno = 0;
        fill_rc = write(pfd[1], valid_buf, sizeof(valid_buf));
        if (fill_rc < 0) fill_err = errno;
    } while (fill_rc > 0);
    if (fill_rc != -1 || fill_err != EAGAIN) {
        printf("S2_WRITE_GT_INTMAX=INCONCLUSIVE FILL_RC=%zd FILL_ERRNO=%d (EAGAIN=%d)\n",
               fill_rc, fill_err, EAGAIN);
    } else {
        errno = 0;
        void *w_buf = mmap(NULL, over_len, PROT_READ, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (w_buf == MAP_FAILED) {
            int mmap_err = errno;
            printf("S2_WRITE_GT_INTMAX=INCONCLUSIVE MMAP_ERRNO=%d\n", mmap_err);
        } else {
            errno = 0;
            ssize_t w_over = write(pfd[1], w_buf, over_len);
            int w_over_err = errno;
            printf("S2_WRITE_GT_INTMAX=%zd ERRNO=%d (EINVAL=%d EAGAIN=%d)\n",
                   w_over, w_over_err, EINVAL, EAGAIN);
            munmap(w_buf, over_len);
        }
    }

    // Drain pipe so pfd[1] is writable again for S3.
    while (read(pfd[0], valid_buf, sizeof(valid_buf)) > 0) {
        // drain
    }

    // 3. Empty buffer at address 1 (Rattle MayLend convention) on O_NONBLOCK fds, fork-guarded.
    run_addr1_len0_probe("S3_WRITE_ADDR1_LEN0", 1, pfd[1]);
    run_addr1_len0_probe("S3_READ_ADDR1_LEN0", 0, pfd[0]);

    // 4. Broken pipe with SIGPIPE ignored -> EPIPE (O_NONBLOCK).
    signal(SIGPIPE, SIG_IGN);
    close(pfd[0]);
    errno = 0;
    ssize_t w_pipe = write(pfd[1], "a", 1);
    int w_pipe_err = errno;
    close(pfd[1]);
    printf("S4_WRITE_BROKEN_PIPE=%zd ERRNO=%d (EPIPE=%d)\n", w_pipe, w_pipe_err, EPIPE);

    // 5. Darwin flag/fd constants and ELAST.
    printf("S5_AT_FDCWD=%d O_CREAT=0x%x O_EXCL=0x%x O_TRUNC=0x%x O_APPEND=0x%x O_NONBLOCK=0x%x O_NOCTTY=0x%x O_NOFOLLOW=0x%x O_DIRECTORY=0x%x O_CLOEXEC=0x%x ELAST=%d\n",
           AT_FDCWD, O_CREAT, O_EXCL, O_TRUNC, O_APPEND, O_NONBLOCK, O_NOCTTY, O_NOFOLLOW, O_DIRECTORY, O_CLOEXEC, ELAST);

    // 6. Presence of $NOCANCEL symbols in libSystem.
    printf("S6_NOCANCEL_SYMS read=%d write=%d openat=%d close=%d\n",
           dlsym(RTLD_DEFAULT, "read$NOCANCEL") != NULL,
           dlsym(RTLD_DEFAULT, "write$NOCANCEL") != NULL,
           dlsym(RTLD_DEFAULT, "openat$NOCANCEL") != NULL,
           dlsym(RTLD_DEFAULT, "close$NOCANCEL") != NULL);
    return 0;
}
