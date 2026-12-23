// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
//
// Native macOS system call wrappers for Rattle programs on arm64 macOS.
//
// Unlike shim.c, which emulates a Linux x86-64 personality over libSystem, these wrappers call
// libSystem directly with minimal overhead. Each function takes Rattle's arguments (already in
// the right order for AAPCS64) and returns >= 0 or minus a Linux errno, as the shim does.
//
// The shim's overhead is:
//   1. A handler table lookup by syscall number
//   2. Thread-local storage for the current syscall number (for logging)
//   3. A generic six-argument dispatch through a function pointer
//
// Here, each call is a direct C function that the linker resolves to libSystem. The routine in
// native_routines.rt emits `bl _rattle_native_read` instead of loading a number and calling the
// dispatcher.
//
// CONVENTIONS
//
// Every wrapper takes the same arguments as the Linux syscall (cast from long) and returns >= 0
// or minus a Linux errno. The errno conversion reuses shim.h's rattle_linux_errno.

#define _DARWIN_C_SOURCE 1

// Every wrapper takes (long a0..a5) for a uniform ABI; most use fewer than six.
#pragma GCC diagnostic ignored "-Wunused-parameter"

#include "shim.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/stdio.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <sys/times.h>
#include <sys/uio.h>
#include <sys/utsname.h>
#include <termios.h>
#include <unistd.h>

// The answer of a libSystem call that returns -1 and sets errno.
static long native_fail(void) { return -(long)rattle_linux_errno(errno); }
static long native_answer(long result) { return __builtin_expect(result >= 0, 1) ? result : native_fail(); }

// Forward declarations for helpers used by both Tier 1 and Phase 3F.
static int native_vector_count(long count);
static long native_empty_list(int fd);

// -------------------------------------------------------------------------------------
// Tier 1: Direct pass-through to libSystem (30 syscalls, 1-3 lines each).
// These have identical signatures and semantics on Linux and macOS.
// -------------------------------------------------------------------------------------

// --- I/O ---

long rattle_native_read(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(read((int)a0, (void *)(uintptr_t)a1, (size_t)a2));
}

long rattle_native_write(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(write((int)a0, (const void *)(uintptr_t)a1, (size_t)a2));
}

long rattle_native_close(long a0, long a1, long a2, long a3, long a4, long a5) {
    return close((int)a0) < 0 && errno != EINTR ? native_fail() : 0;
}

long rattle_native_fsync(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fsync((int)a0));
}

long rattle_native_fdatasync(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fdatasync((int)a0));
}

long rattle_native_sync(long a0, long a1, long a2, long a3, long a4, long a5) {
    sync();
    return 0;
}

long rattle_native_dup(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(dup((int)a0));
}

long rattle_native_dup2(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(dup2((int)a0, (int)a1));
}

long rattle_native_pipe(long a0, long a1, long a2, long a3, long a4, long a5) {
    int fds[2];
    if (pipe(fds) < 0) return native_fail();
    int *out = (int *)(uintptr_t)a0;
    out[0] = fds[0];
    out[1] = fds[1];
    return 0;
}

long rattle_native_lseek(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(lseek((int)a0, (off_t)a1, (int)a2));
}

long rattle_native_pread64(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(pread((int)a0, (void *)(uintptr_t)a1, (size_t)a2, (off_t)a3));
}

long rattle_native_pwrite64(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(pwrite((int)a0, (const void *)(uintptr_t)a1, (size_t)a2, (off_t)a3));
}

long rattle_native_readv(long a0, long a1, long a2, long a3, long a4, long a5) {
    int n = native_vector_count(a2);
    if (n == 0) return native_empty_list((int)a0);
    return n < 0 ? -22L : native_answer(readv((int)a0, (const struct iovec *)(uintptr_t)a1, n));
}

long rattle_native_writev(long a0, long a1, long a2, long a3, long a4, long a5) {
    int n = native_vector_count(a2);
    if (n == 0) return native_empty_list((int)a0);
    return n < 0 ? -22L : native_answer(writev((int)a0, (const struct iovec *)(uintptr_t)a1, n));
}

long rattle_native_flock(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(flock((int)a0, (int)a1));
}

// --- Process identity ---

long rattle_native_getpid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return getpid();
}

long rattle_native_getuid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return getuid();
}

long rattle_native_geteuid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return geteuid();
}

long rattle_native_getgid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return getgid();
}

long rattle_native_getegid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return getegid();
}

long rattle_native_getppid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return getppid();
}

long rattle_native_getpgrp(long a0, long a1, long a2, long a3, long a4, long a5) {
    return getpgrp();
}

long rattle_native_setsid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(setsid());
}

long rattle_native_getpgid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getpgid((int)a0));
}

long rattle_native_getsid(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getsid((int)a0));
}

long rattle_native_getgroups(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getgroups((int)a0, (gid_t *)(uintptr_t)a1));
}

long rattle_native_gettid(long a0, long a1, long a2, long a3, long a4, long a5) {
    // macOS has no gettid; the shim returns getpid() (single-threaded view).
    return getpid();
}

long rattle_native_getresuid(long a0, long a1, long a2, long a3, long a4, long a5) {
    // macOS has no getresuid; return the same uid for all three.
    uid_t u = getuid();
    uid_t *ruid = (uid_t *)(uintptr_t)a0;
    uid_t *euid = (uid_t *)(uintptr_t)a1;
    uid_t *suid = (uid_t *)(uintptr_t)a2;
    *ruid = u; *euid = u; *suid = u;
    return 0;
}

long rattle_native_getresgid(long a0, long a1, long a2, long a3, long a4, long a5) {
    gid_t g = getgid();
    gid_t *rgid = (gid_t *)(uintptr_t)a0;
    gid_t *egid = (gid_t *)(uintptr_t)a1;
    gid_t *sgid = (gid_t *)(uintptr_t)a2;
    *rgid = g; *egid = g; *sgid = g;
    return 0;
}

// --- Filesystem navigation ---

long rattle_native_chdir(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(chdir((const char *)(uintptr_t)a0));
}

long rattle_native_fchdir(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fchdir((int)a0));
}

long rattle_native_getcwd(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (!getcwd((char *)(uintptr_t)a0, (size_t)a1)) return native_fail();
    // Linux returns the length including the NUL.
    size_t len = strlen((char *)(uintptr_t)a0) + 1;
    return (long)len;
}

long rattle_native_umask(long a0, long a1, long a2, long a3, long a4, long a5) {
    return umask((mode_t)a0);
}

// --- Timing ---

long rattle_native_nanosleep(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct timespec req, rem;
    const struct timespec *p = (const struct timespec *)(uintptr_t)a0;
    req.tv_sec = p->tv_sec;
    req.tv_nsec = p->tv_nsec;
    struct timespec *outp = a1 ? (struct timespec *)(uintptr_t)a1 : NULL;
    if (nanosleep(&req, outp ? &rem : NULL) < 0) return native_fail();
    if (outp) *outp = rem;
    return 0;
}

long rattle_native_sched_yield(long a0, long a1, long a2, long a3, long a4, long a5) {
    sched_yield();
    return 0;
}

// --- Resource limits ---

long rattle_native_getrlimit(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getrlimit((int)a0, (struct rlimit *)(uintptr_t)a1));
}

long rattle_native_getrusage(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getrusage((int)a0, (struct rusage *)(uintptr_t)a1));
}

// --- System info ---

long rattle_native_uname(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(uname((struct utsname *)(uintptr_t)a0));
}

// --- Exit ---

long rattle_native_exit_group(long a0, long a1, long a2, long a3, long a4, long a5) {
    _exit((int)a0);
    // unreachable
    return 0;
}

// -------------------------------------------------------------------------------------
// Tier 2A: Files & naming (29 syscalls). These need Linux→macOS flag and constant
// translation: AT_FDCWD, O_* flags, AT_* flags, mode masking.
// -------------------------------------------------------------------------------------

// --- Helpers for Tier 2 ---

// A directory descriptor: Linux's AT_FDCWD is -100, Darwin's is -2.
// Darwin's -2 is not a descriptor on Linux, so map it to -1 (EBADF).
static int native_at_fd(long a) {
    int fd = (int)a;
    if (fd == -100) return AT_FDCWD;        // Linux AT_FDCWD → Darwin AT_FDCWD
    if (fd == AT_FDCWD) return -1;           // Darwin's -2 → invalid on Linux
    return fd;
}

// Linux O_* flag values (octal, as in asm-generic/fcntl.h).
enum {
    LO_ACCMODE = 03, LO_CREAT = 0100, LO_EXCL = 0200, LO_NOCTTY = 0400, LO_TRUNC = 01000,
    LO_APPEND = 02000, LO_NONBLOCK = 04000, LO_DSYNC = 010000, LO_ASYNC = 020000,
    LO_DIRECT = 040000, LO_LARGEFILE = 0100000, LO_DIRECTORY = 0200000, LO_NOFOLLOW = 0400000,
    LO_NOATIME = 01000000, LO_CLOEXEC = 02000000, LO_SYNC_BIT = 04000000, LO_PATH = 010000000,
    LO_TMPFILE_BIT = 020000000,
};

// Linux AT_* flag values.
enum {
    LAT_SYMLINK_NOFOLLOW = 0x100, LAT_REMOVEDIR = 0x200, LAT_EACCESS = 0x200,
    LAT_SYMLINK_FOLLOW = 0x400, LAT_NO_AUTOMOUNT = 0x800, LAT_EMPTY_PATH = 0x1000,
};

// Linux errno constants (must match shim.c's L_* enum).
enum {
    LN_EPERM = 1, LN_ENOENT = 2, LN_EIO = 5, LN_EDOM = 33,
    LN_EFAULT = 14, LN_EINVAL = 22, LN_ENOTTY = 25, LN_ESRCH = 3,
    LN_EOPNOTSUPP = 95, LN_ENOPROTOOPT = 92,
};

// Convert Linux O_* flags to Darwin O_* flags. Returns -1 and sets *error on failure.
static int native_open_flags(unsigned l, int *error) {
    if (l & LO_TMPFILE_BIT) {
        *error = LN_EOPNOTSUPP;
        return -1;
    }
    int d = (int)(l & LO_ACCMODE);
    if ((l & LO_ACCMODE) == 3) d = O_RDWR;     // Linux's 3 = ioctl-only → O_RDWR
    if (l & LO_CREAT)     d |= O_CREAT;
    if (l & LO_EXCL)      d |= O_EXCL;
    if (l & LO_NOCTTY)    d |= O_NOCTTY;
    if (l & LO_TRUNC)     d |= O_TRUNC;
    if (l & LO_APPEND)    d |= O_APPEND;
    if (l & LO_NONBLOCK)  d |= O_NONBLOCK;
    if (l & LO_SYNC_BIT)  d |= O_SYNC;
    else if (l & LO_DSYNC) d |= O_DSYNC;
    if (l & LO_ASYNC)     d |= O_ASYNC;
    if (l & LO_DIRECTORY) d |= O_DIRECTORY;
    if (l & LO_NOFOLLOW)  d |= O_NOFOLLOW;
    if (l & LO_CLOEXEC)   d |= O_CLOEXEC;
    if (l & LO_PATH) {
        // O_PATH: a descriptor for naming only. Darwin has no equivalent; open read-only.
        d &= O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
        // O_SYMLINK is a Darwin extension: open the symlink itself instead of its target.
        // When the caller wants O_NOFOLLOW on a non-directory, use O_SYMLINK so that the
        // descriptor refers to the link (the closest macOS equivalent of Linux's O_PATH).
        if (d & O_NOFOLLOW && !(d & O_DIRECTORY)) d = (d & ~O_NOFOLLOW) | O_SYMLINK;
    }
    return d;
}

// Shared open implementation: convert flags, open, optionally set F_NOCACHE for O_DIRECT.
static long native_open_at(int directory, const char *path, unsigned linux_flags, unsigned mode) {
    int error = 0;
    int flags = native_open_flags(linux_flags, &error);
    if (flags < 0) return -(long)error;
    int fd = openat(directory, path, flags, (mode_t)(mode & 07777));
    if (fd < 0) return native_fail();
    if (linux_flags & LO_DIRECT) fcntl(fd, F_NOCACHE, 1);
    return fd;
}

// Shared access implementation: convert flags, call faccessat.
static long native_access_at(long directory, long path, long mode, unsigned flags) {
    if ((unsigned)mode & ~7u) return -(long)LN_EINVAL;
    if (flags & ~(unsigned)(LAT_EACCESS | LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH))
        return -(long)LN_EINVAL;
    int d = (flags & LAT_EACCESS ? AT_EACCESS : 0) |
            (flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0);
    if (flags & LAT_EMPTY_PATH) {
        const char *p = (const char *)(uintptr_t)path;
        if (!p || !p[0]) return -(long)LN_EINVAL;    // Can't emulate AT_EMPTY_PATH
    }
    return native_answer(faccessat(native_at_fd(directory),
                                   (const char *)(uintptr_t)path, (int)mode, d));
}

// --- File open ---

long rattle_native_open(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_open_at(AT_FDCWD, (const char *)(uintptr_t)a0, (unsigned)a1, (unsigned)a2);
}

long rattle_native_openat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_open_at(native_at_fd(a0), (const char *)(uintptr_t)a1, (unsigned)a2, (unsigned)a3);
}

// --- File rename ---

long rattle_native_rename(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(rename((const char *)(uintptr_t)a0, (const char *)(uintptr_t)a1));
}

long rattle_native_renameat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(renameat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                  native_at_fd(a2), (const char *)(uintptr_t)a3));
}

long rattle_native_renameat2(long a0, long a1, long a2, long a3, long a4, long a5) {
    enum { NOREPLACE = 1, EXCHANGE = 2, WHITEOUT = 4 };
    unsigned flags = (unsigned)a4;
    if (flags & ~7u || (flags & NOREPLACE && flags & EXCHANGE)) return -(long)LN_EINVAL;
    if (flags & WHITEOUT) return -(long)LN_EINVAL;
    unsigned d = (flags & NOREPLACE ? RENAME_EXCL : 0) | (flags & EXCHANGE ? RENAME_SWAP : 0);
    if (!d) return native_answer(renameat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                          native_at_fd(a2), (const char *)(uintptr_t)a3));
    return native_answer(renameatx_np(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                      native_at_fd(a2), (const char *)(uintptr_t)a3, d));
}

// --- File deletion ---

long rattle_native_unlink(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(unlink((const char *)(uintptr_t)a0));
}

long rattle_native_unlinkat(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned flags = (unsigned)a2;
    if (flags & ~(unsigned)LAT_REMOVEDIR) return -(long)LN_EINVAL;
    return native_answer(unlinkat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                  flags & LAT_REMOVEDIR ? AT_REMOVEDIR : 0));
}

// --- Directory operations ---

long rattle_native_mkdir(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(mkdir((const char *)(uintptr_t)a0, (mode_t)((unsigned)a1 & 07777)));
}

long rattle_native_mkdirat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(mkdirat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                 (mode_t)((unsigned)a2 & 07777)));
}

long rattle_native_rmdir(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(rmdir((const char *)(uintptr_t)a0));
}

// --- Hard links ---

long rattle_native_link(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(linkat(AT_FDCWD, (const char *)(uintptr_t)a0,
                                AT_FDCWD, (const char *)(uintptr_t)a1, 0));
}

long rattle_native_linkat(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned flags = (unsigned)a4;
    if (flags & ~(unsigned)(LAT_SYMLINK_FOLLOW | LAT_EMPTY_PATH)) return -(long)LN_EINVAL;
    if (flags & LAT_EMPTY_PATH) return -(long)LN_ENOENT;   // Can't emulate
    return native_answer(linkat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                native_at_fd(a2), (const char *)(uintptr_t)a3,
                                flags & LAT_SYMLINK_FOLLOW ? AT_SYMLINK_FOLLOW : 0));
}

// --- Symbolic links ---

long rattle_native_symlink(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(symlink((const char *)(uintptr_t)a0, (const char *)(uintptr_t)a1));
}

long rattle_native_symlinkat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(symlinkat((const char *)(uintptr_t)a0, native_at_fd(a1),
                                   (const char *)(uintptr_t)a2));
}

long rattle_native_readlink(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a2 <= 0) return -(long)LN_EINVAL;
    return native_answer(readlink((const char *)(uintptr_t)a0,
                                  (char *)(uintptr_t)a1, (size_t)a2));
}

long rattle_native_readlinkat(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a3 <= 0) return -(long)LN_EINVAL;
    return native_answer(readlinkat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                    (char *)(uintptr_t)a2, (size_t)a3));
}

// --- File permissions ---

long rattle_native_chmod(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(chmod((const char *)(uintptr_t)a0, (mode_t)((unsigned)a1 & 07777)));
}

long rattle_native_fchmod(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fchmod((int)a0, (mode_t)((unsigned)a1 & 07777)));
}

long rattle_native_fchmodat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fchmodat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                  (mode_t)((unsigned)a2 & 07777), 0));
}

long rattle_native_fchmodat2(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned flags = (unsigned)a3;
    if (flags & ~(unsigned)(LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH)) return -(long)LN_EINVAL;
    if (flags & LAT_EMPTY_PATH) {
        const char *p = (const char *)(uintptr_t)a1;
        if (!p || !p[0]) return rattle_native_fchmod(a0, a2, 0, 0, 0, 0);
    }
    return native_answer(fchmodat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                  (mode_t)((unsigned)a2 & 07777),
                                  flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0));
}

// --- File ownership ---

long rattle_native_chown(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(chown((const char *)(uintptr_t)a0, (uid_t)(unsigned)a1, (gid_t)(unsigned)a2));
}

long rattle_native_fchown(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fchown((int)a0, (uid_t)(unsigned)a1, (gid_t)(unsigned)a2));
}

long rattle_native_lchown(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(lchown((const char *)(uintptr_t)a0, (uid_t)(unsigned)a1, (gid_t)(unsigned)a2));
}

long rattle_native_fchownat(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned flags = (unsigned)a4;
    if (flags & ~(unsigned)(LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH)) return -(long)LN_EINVAL;
    if (flags & LAT_EMPTY_PATH) {
        const char *p = (const char *)(uintptr_t)a1;
        if (!p || !p[0]) {
            int fd = (int)a0;
            if (fd == -100) return native_answer(chown(".", (uid_t)(unsigned)a2, (gid_t)(unsigned)a3));
            return native_answer(fchown(fd, (uid_t)(unsigned)a2, (gid_t)(unsigned)a3));
        }
    }
    return native_answer(fchownat(native_at_fd(a0), (const char *)(uintptr_t)a1,
                                  (uid_t)(unsigned)a2, (gid_t)(unsigned)a3,
                                  flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0));
}

// --- File truncation ---

long rattle_native_truncate(long a0, long a1, long a2, long a3, long a4, long a5) {
    return a1 < 0 ? -(long)LN_EINVAL
                   : native_answer(truncate((const char *)(uintptr_t)a0, (off_t)a1));
}

long rattle_native_ftruncate(long a0, long a1, long a2, long a3, long a4, long a5) {
    return a1 < 0 ? -(long)LN_EINVAL
                   : native_answer(ftruncate((int)a0, (off_t)a1));
}

// --- File access ---

long rattle_native_access(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_access_at(-100, a0, a1, 0);
}

long rattle_native_faccessat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_access_at(a0, a1, a2, 0);
}

long rattle_native_faccessat2(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_access_at(a0, a1, a2, (unsigned)a3);
}

// -------------------------------------------------------------------------------------
// Tier 2B: Extended attributes (12 syscalls).
// macOS xattr API has an extra `position` arg and uses option flags (XATTR_NOFOLLOW)
// instead of separate l* functions. Linux XATTR_CREATE=1, XATTR_REPLACE=2 map to
// Darwin's XATTR_CREATE and XATTR_REPLACE.
// -------------------------------------------------------------------------------------

#include <sys/xattr.h>

// Convert Linux xattr flags (XATTR_CREATE=1, XATTR_REPLACE=2) to Darwin flags.
static int native_xattr_flags(unsigned l, int *d) {
    if (l & ~3u) return LN_EINVAL;
    *d = (l & 1 ? XATTR_CREATE : 0) | (l & 2 ? XATTR_REPLACE : 0);
    return 0;
}

// --- get ---

long rattle_native_getxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getxattr((const char *)(uintptr_t)a0, (const char *)(uintptr_t)a1,
                                  (void *)(uintptr_t)a2, (size_t)a3, 0, 0));
}

long rattle_native_lgetxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(getxattr((const char *)(uintptr_t)a0, (const char *)(uintptr_t)a1,
                                  (void *)(uintptr_t)a2, (size_t)a3, 0, XATTR_NOFOLLOW));
}

long rattle_native_fgetxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fgetxattr((int)a0, (const char *)(uintptr_t)a1,
                                   (void *)(uintptr_t)a2, (size_t)a3, 0, 0));
}

// --- set ---

long rattle_native_setxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    int d;
    if (native_xattr_flags((unsigned)a4, &d)) return -(long)LN_EINVAL;
    return native_answer(setxattr((const char *)(uintptr_t)a0, (const char *)(uintptr_t)a1,
                                  (const void *)(uintptr_t)a2, (size_t)a3, 0, d));
}

long rattle_native_lsetxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    int d;
    if (native_xattr_flags((unsigned)a4, &d)) return -(long)LN_EINVAL;
    return native_answer(setxattr((const char *)(uintptr_t)a0, (const char *)(uintptr_t)a1,
                                  (const void *)(uintptr_t)a2, (size_t)a3, 0, d | XATTR_NOFOLLOW));
}

long rattle_native_fsetxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    int d;
    if (native_xattr_flags((unsigned)a4, &d)) return -(long)LN_EINVAL;
    return native_answer(fsetxattr((int)a0, (const char *)(uintptr_t)a1,
                                   (const void *)(uintptr_t)a2, (size_t)a3, 0, d));
}

// --- list ---

long rattle_native_listxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(listxattr((const char *)(uintptr_t)a0,
                                   (char *)(uintptr_t)a1, (size_t)a2, 0));
}

long rattle_native_llistxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(listxattr((const char *)(uintptr_t)a0,
                                   (char *)(uintptr_t)a1, (size_t)a2, XATTR_NOFOLLOW));
}

long rattle_native_flistxattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(flistxattr((int)a0, (char *)(uintptr_t)a1, (size_t)a2, 0));
}

// --- remove ---

long rattle_native_removexattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(removexattr((const char *)(uintptr_t)a0,
                                     (const char *)(uintptr_t)a1, 0));
}

long rattle_native_lremovexattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(removexattr((const char *)(uintptr_t)a0,
                                     (const char *)(uintptr_t)a1, XATTR_NOFOLLOW));
}

long rattle_native_fremovexattr(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(fremovexattr((int)a0, (const char *)(uintptr_t)a1, 0));
}

// -------------------------------------------------------------------------------------
// Tier 2D: Timing (7 syscalls).
// Linux and macOS differ in clock IDs, timeval struct layout, and lack of
// clock_nanosleep on macOS. Linux's struct timeval has int64_t for both fields;
// Darwin's tv_usec is int32_t.
// -------------------------------------------------------------------------------------

#include <mach/mach_time.h>

// Linux clock IDs → Darwin clockid_t.
static int native_clock_from_lx(int id, clockid_t *d) {
    switch (id) {
    case 0:  *d = CLOCK_REALTIME;             return 0; // CLOCK_REALTIME
    case 1:  *d = CLOCK_UPTIME_RAW;           return 0; // CLOCK_MONOTONIC
    case 2:  *d = CLOCK_PROCESS_CPUTIME_ID;   return 0; // CLOCK_PROCESS_CPUTIME_ID
    case 3:  *d = CLOCK_THREAD_CPUTIME_ID;    return 0; // CLOCK_THREAD_CPUTIME_ID
    case 4:  *d = CLOCK_MONOTONIC_RAW;        return 0; // CLOCK_MONOTONIC_RAW
    case 5:  *d = CLOCK_REALTIME;             return 0; // CLOCK_REALTIME_COARSE
    case 6:  *d = CLOCK_UPTIME_RAW_APPROX;    return 0; // CLOCK_MONOTONIC_COARSE
    case 7:  *d = CLOCK_MONOTONIC;            return 0; // CLOCK_BOOTTIME
    case 8:  *d = CLOCK_REALTIME;             return 0; // CLOCK_REALTIME_ALARM
    case 9:  *d = CLOCK_MONOTONIC;            return 0; // CLOCK_BOOTTIME_ALARM
    case 11: *d = CLOCK_REALTIME;             return 0; // CLOCK_TAI (without leap seconds)
    default: return LN_EINVAL;
    }
}

// Linux's struct timeval: { int64_t tv_sec; int64_t tv_usec; }
// Darwin's struct timeval: { time_t tv_sec; suseconds_t tv_usec; } (32-bit tv_usec on some)
struct lx_timeval { int64_t seconds, microseconds; };

static void native_timeval_to_lx(const struct timeval *t, void *out) {
    struct lx_timeval l = { t->tv_sec, t->tv_usec };
    memcpy(out, &l, sizeof l);
}

static uint64_t native_ns_of(const struct timespec *t) {
    return (uint64_t)t->tv_sec * 1000000000ull + (uint64_t)t->tv_nsec;
}

// --- clock_gettime ---

long rattle_native_clock_gettime(long a0, long a1, long a2, long a3, long a4, long a5) {
    clockid_t d;
    if (native_clock_from_lx((int)a0, &d)) return -(long)LN_EINVAL;
    struct timespec t;
    if (clock_gettime(d, &t) < 0) return native_fail();
    void *out = (void *)(uintptr_t)a1;
    if (!out) return -(long)LN_EFAULT;
    memcpy(out, &t, sizeof t);
    return 0;
}

// --- clock_getres ---

long rattle_native_clock_getres(long a0, long a1, long a2, long a3, long a4, long a5) {
    clockid_t d;
    if (native_clock_from_lx((int)a0, &d)) return -(long)LN_EINVAL;
    struct timespec t;
    if (clock_getres(d, &t) < 0) return native_fail();
    if (a1) memcpy((void *)(uintptr_t)a1, &t, sizeof t);
    return 0;
}

// --- clock_settime ---

long rattle_native_clock_settime(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((int)a0 != 0) return -(long)LN_EINVAL;  // Only CLOCK_REALTIME
    struct timespec t;
    memcpy(&t, (const void *)(uintptr_t)a1, sizeof t);
    return native_answer(clock_settime(CLOCK_REALTIME, &t));
}

// --- clock_nanosleep ---
// Darwin has no clock_nanosleep. For relative sleeps, use nanosleep.
// For absolute sleeps (flag bit 0 = TIMER_ABSTIME), busy-loop until the clock reaches the time.

long rattle_native_clock_nanosleep(long a0, long a1, long a2, long a3, long a4, long a5) {
    clockid_t d;
    int id = (int)a0;
    // Linux rejects CLOCK_PROCESS_CPUTIME_ID (2) and CLOCK_THREAD_CPUTIME_ID (3)
    if (id == 2 || id == 3 || native_clock_from_lx(id, &d)) return -(long)LN_EINVAL;
    if (!a2) return -14;  // -EFAULT
    struct timespec t;
    memcpy(&t, (const void *)(uintptr_t)a2, sizeof t);
    if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -(long)LN_EINVAL;

    if (!((int)a1 & 1)) {
        // Relative sleep
        struct timespec left;
        if (nanosleep(&t, &left) == 0) return 0;
        long result = native_fail();
        if (a3 && errno == EINTR) memcpy((void *)(uintptr_t)a3, &left, sizeof left);
        return result;
    }
    // Absolute sleep: loop until clock >= target
    for (;;) {
        struct timespec now;
        clock_gettime(d, &now);
        if (native_ns_of(&now) >= native_ns_of(&t)) return 0;
        uint64_t left = native_ns_of(&t) - native_ns_of(&now);
        struct timespec wait = { (time_t)(left / 1000000000), (long)(left % 1000000000) };
        if (nanosleep(&wait, NULL) < 0 && errno == EINTR) return -4;  // -L_EINTR
    }
}

// --- gettimeofday ---

long rattle_native_gettimeofday(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct timeval t;
    gettimeofday(&t, NULL);
    if (a0) native_timeval_to_lx(&t, (void *)(uintptr_t)a0);
    if (a1) memset((void *)(uintptr_t)a1, 0, 8);  // struct timezone: no offset, no DST
    return 0;
}

// --- time ---

long rattle_native_time(long a0, long a1, long a2, long a3, long a4, long a5) {
    time_t now = time(NULL);
    if (a0) memcpy((void *)(uintptr_t)a0, &now, 8);
    return (long)now;
}

// --- times ---
// struct tms is four longs on both platforms; answer counts ticks of 1/100 s.

long rattle_native_times(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct tms t;
    clock_t ticks = times(&t);
    if (a0) memcpy((void *)(uintptr_t)a0, &t, sizeof t);
    return (long)ticks;
}

// -------------------------------------------------------------------------------------
// Tier 2F: Misc (3 syscalls). dup3, syncfs, chroot.
// -------------------------------------------------------------------------------------

// --- dup3 ---
// Like dup2, but: (1) a0==a1 is EINVAL, (2) supports O_CLOEXEC flag in a2.

long rattle_native_dup3(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((int)a0 == (int)a1 || (unsigned)a2 & ~(unsigned)LO_CLOEXEC) return -(long)LN_EINVAL;
    int fd = dup2((int)a0, (int)a1);
    if (fd < 0) return native_fail();
    if ((unsigned)a2 & LO_CLOEXEC) fcntl(fd, F_SETFD, FD_CLOEXEC);
    return fd;
}

// --- syncfs ---
// Sync all data for the filesystem containing the given fd. macOS has no syncfs;
// we validate the fd then call sync() (whole-system sync), same as the shim.

long rattle_native_syncfs(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (fcntl((int)a0, F_GETFD) < 0) return native_fail();
    sync();
    return 0;
}

// --- chroot ---

long rattle_native_chroot(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(chroot((const char *)(uintptr_t)a0));
}

// -------------------------------------------------------------------------------------
// Tier 2E: Polling (4 syscalls). poll, ppoll, select, pselect6.
// ppoll and pselect6 need Linux→Darwin signal set conversion.
// select needs Linux timeval (both fields int64_t) → Darwin timeval conversion.
// -------------------------------------------------------------------------------------

#include <pthread.h>
#include <sys/select.h>

// Linux signal number → Darwin signal number. Returns 0 for signals Darwin lacks
// (SIGSTKFLT=16, SIGPWR=30, real-time signals 32-64).
static int native_signal_from_lx(int s) {
    switch (s) {
    case 1: return SIGHUP;    case 2: return SIGINT;    case 3: return SIGQUIT;
    case 4: return SIGILL;    case 5: return SIGTRAP;   case 6: return SIGABRT;
    case 7: return SIGBUS;    case 8: return SIGFPE;    case 9: return SIGKILL;
    case 10: return SIGUSR1;  case 11: return SIGSEGV;  case 12: return SIGUSR2;
    case 13: return SIGPIPE;  case 14: return SIGALRM;  case 15: return SIGTERM;
    case 17: return SIGCHLD;  case 18: return SIGCONT;  case 19: return SIGSTOP;
    case 20: return SIGTSTP;  case 21: return SIGTTIN;  case 22: return SIGTTOU;
    case 23: return SIGURG;   case 24: return SIGXCPU;  case 25: return SIGXFSZ;
    case 26: return SIGVTALRM; case 27: return SIGPROF; case 28: return SIGWINCH;
    case 29: return SIGIO;    case 31: return SIGSYS;
    default: return 0;
    }
}

// Convert a Linux 64-bit signal set to a Darwin sigset_t.
static sigset_t native_sigset_from_lx(uint64_t set) {
    sigset_t out;
    sigemptyset(&out);
    for (int l = 1; l <= 64; l++) {
        int d = l < 32 ? native_signal_from_lx(l) : 0;
        if ((set >> (l - 1)) & 1 && d) sigaddset(&out, d);
    }
    return out;
}

// Apply a Linux signal mask (pointer to uint64_t at `mask`, size `size`), save old mask.
// Returns 0 on success, or a Linux errno on failure.
static int native_with_mask(long mask, long size, sigset_t *old) {
    if (!mask) return 0;
    if (size != 8) return LN_EINVAL;
    uint64_t l;
    memcpy(&l, (const void *)(uintptr_t)mask, 8);
    sigset_t d = native_sigset_from_lx(l);
    pthread_sigmask(SIG_SETMASK, &d, old);
    return 0;
}

// Convert a Linux timeval (two int64_t) to a Darwin timeval. Returns 0 or LN_EINVAL.
static int native_timeval_from_lx(long p, struct timeval *out) {
    struct lx_timeval t;
    memcpy(&t, (const void *)(uintptr_t)p, sizeof t);
    if (t.microseconds < 0 || t.microseconds >= 1000000) return LN_EINVAL;
    out->tv_sec = t.seconds;
    out->tv_usec = (suseconds_t)t.microseconds;
    return 0;
}

// --- poll ---

long rattle_native_poll(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((unsigned long)a1 > (unsigned long)getdtablesize() * 4) return -(long)LN_EINVAL;
    return native_answer(poll((struct pollfd *)(uintptr_t)a0, (nfds_t)a1, (int)a2));
}

// --- ppoll ---
// Convert timespec to millisecond timeout for poll(); handle optional signal mask.

long rattle_native_ppoll(long a0, long a1, long a2, long a3, long a4, long a5) {
    int timeout = -1;
    if (a2) {
        struct timespec t;
        memcpy(&t, (const void *)(uintptr_t)a2, sizeof t);
        if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -(long)LN_EINVAL;
        uint64_t ms = (uint64_t)t.tv_sec * 1000 + ((uint64_t)t.tv_nsec + 999999) / 1000000;
        timeout = ms > INT_MAX ? INT_MAX : (int)ms;
    }
    sigset_t old;
    int error = native_with_mask(a3, a4, &old);
    if (error) return -(long)error;
    long result = native_answer(poll((struct pollfd *)(uintptr_t)a0, (nfds_t)a1, timeout));
    if (a3) pthread_sigmask(SIG_SETMASK, &old, NULL);
    return result;
}

// --- select ---
// fd_set is the same array of bits (FD_SETSIZE=1024) on both platforms.

long rattle_native_select(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a0 < 0 || a0 > FD_SETSIZE) return -(long)LN_EINVAL;
    struct timeval t, *tp = NULL;
    if (a4) {
        int error = native_timeval_from_lx(a4, &t);
        if (error) return -(long)error;
        tp = &t;
    }
    return native_answer(select((int)a0, (fd_set *)(uintptr_t)a1, (fd_set *)(uintptr_t)a2,
                                (fd_set *)(uintptr_t)a3, tp));
}

// --- pselect6 ---
// The sixth argument (a5) is a pointer to { uint64_t sigmask_ptr, uint64_t sigmask_size }.

long rattle_native_pselect6(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a0 < 0 || a0 > FD_SETSIZE) return -(long)LN_EINVAL;
    struct timespec t, *tp = NULL;
    if (a4) {
        memcpy(&t, (const void *)(uintptr_t)a4, sizeof t);
        if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -(long)LN_EINVAL;
        tp = &t;
    }
    sigset_t d, *dp = NULL;
    if (a5) {
        uint64_t pair[2];
        memcpy(pair, (const void *)(uintptr_t)a5, sizeof pair);
        if (pair[0]) {
            if (pair[1] != 8) return -(long)LN_EINVAL;
            uint64_t l;
            memcpy(&l, (const void *)(uintptr_t)pair[0], 8);
            d = native_sigset_from_lx(l);
            dp = &d;
        }
    }
    return native_answer(pselect((int)a0, (fd_set *)(uintptr_t)a1, (fd_set *)(uintptr_t)a2,
                                 (fd_set *)(uintptr_t)a3, tp, dp));
}

// -------------------------------------------------------------------------------------
// Tier 2C: Network (14 syscalls). Linux and macOS differ in:
//   - Address families: Linux AF_INET6 = 10, Darwin = 30
//   - Socket type flags: Linux packs NONBLOCK/CLOEXEC in upper bits
//   - sockaddr layout: Linux u16 family, Darwin len+u8 family
//   - MSG_ flags: different bit values
//   - struct msghdr: Linux x86-64 is 56 bytes with u64 sizes, Darwin is native
// -------------------------------------------------------------------------------------

#include <sys/socket.h>
#include <sys/un.h>
#include <netinet/in.h>

// Linux address families.
enum { LAF_UNSPEC = 0, LAF_UNIX = 1, LAF_INET = 2, LAF_INET6 = 10 };
// Linux socket flags packed in type word.
enum { LSOCK_NONBLOCK = 04000, LSOCK_CLOEXEC = 02000000 };
// Linux errno constants for networking (LN_EFAULT already defined above).
enum {
    LN_EAFNOSUPPORT = 97, LN_ENAMETOOLONG = 36, LN_EMSGSIZE = 90,
    LN_ENOBUFS = 105,
};

static int native_family_from_lx(int l) {
    switch (l) {
    case LAF_UNSPEC: return AF_UNSPEC;
    case LAF_UNIX:   return AF_UNIX;
    case LAF_INET:   return AF_INET;
    case LAF_INET6:  return AF_INET6;
    default: return -1;
    }
}

static int native_family_to_lx(int d) {
    switch (d) {
    case AF_UNIX:  return LAF_UNIX;
    case AF_INET:  return LAF_INET;
    case AF_INET6: return LAF_INET6;
    default: return LAF_UNSPEC;
    }
}

// Convert a Linux sockaddr to a Darwin sockaddr_storage. Returns 0 or a Linux errno.
static int native_address_from_lx(long p, long size, struct sockaddr_storage *d, socklen_t *d_size) {
    memset(d, 0, sizeof *d);
    if (size < 2 || size > 128) return LN_EINVAL;
    const unsigned char *b = (const unsigned char *)(uintptr_t)p;
    uint16_t family;
    memcpy(&family, b, 2);
    switch (family) {
    case LAF_UNSPEC: {
        d->ss_family = AF_UNSPEC;
        d->ss_len = sizeof(struct sockaddr_in);
        *d_size = sizeof(struct sockaddr_in);
        return 0;
    }
    case LAF_INET: {
        if (size < 16) return LN_EINVAL;
        struct sockaddr_in *in = (struct sockaddr_in *)d;
        in->sin_len = sizeof *in;
        in->sin_family = AF_INET;
        memcpy(&in->sin_port, b + 2, 2);
        memcpy(&in->sin_addr, b + 4, 4);
        *d_size = sizeof *in;
        return 0;
    }
    case LAF_INET6: {
        if (size < 24) return LN_EINVAL;
        struct sockaddr_in6 *in = (struct sockaddr_in6 *)d;
        in->sin6_len = sizeof *in;
        in->sin6_family = AF_INET6;
        memcpy(&in->sin6_port, b + 2, 2);
        memcpy(&in->sin6_flowinfo, b + 4, 4);
        memcpy(&in->sin6_addr, b + 8, 16);
        if (size >= 28) memcpy(&in->sin6_scope_id, b + 24, 4);
        *d_size = sizeof *in;
        return 0;
    }
    case LAF_UNIX: {
        struct sockaddr_un *un = (struct sockaddr_un *)d;
        size_t room = (size_t)size - 2;
        if (!room || !b[2]) return LN_EINVAL;  // abstract/unnamed not supported
        size_t length = strnlen((const char *)b + 2, room);
        if (length >= sizeof un->sun_path) return LN_ENAMETOOLONG;
        un->sun_family = AF_UNIX;
        memcpy(un->sun_path, b + 2, length);
        un->sun_len = (unsigned char)(offsetof(struct sockaddr_un, sun_path) + length + 1);
        *d_size = un->sun_len;
        return 0;
    }
    default: return LN_EAFNOSUPPORT;
    }
}

// Write a Darwin address as a Linux sockaddr at `p`, capped at the u32 at `size_p`.
static void native_address_to_lx(const struct sockaddr_storage *d, socklen_t d_size,
                                  long p, long size_p) {
    if (!p || !size_p) return;
    unsigned char b[128];
    memset(b, 0, sizeof b);
    uint32_t size = 2;
    uint16_t family = (uint16_t)native_family_to_lx(d_size >= 2 ? d->ss_family : AF_UNSPEC);
    memcpy(b, &family, 2);
    if (d_size >= 2) {
        switch (d->ss_family) {
        case AF_INET: {
            const struct sockaddr_in *in = (const struct sockaddr_in *)d;
            memcpy(b + 2, &in->sin_port, 2);
            memcpy(b + 4, &in->sin_addr, 4);
            size = 16;
            break;
        }
        case AF_INET6: {
            const struct sockaddr_in6 *in = (const struct sockaddr_in6 *)d;
            memcpy(b + 2, &in->sin6_port, 2);
            memcpy(b + 4, &in->sin6_flowinfo, 4);
            memcpy(b + 8, &in->sin6_addr, 16);
            memcpy(b + 24, &in->sin6_scope_id, 4);
            size = 28;
            break;
        }
        case AF_UNIX: {
            const struct sockaddr_un *un = (const struct sockaddr_un *)d;
            size_t room = d_size > offsetof(struct sockaddr_un, sun_path)
                              ? d_size - offsetof(struct sockaddr_un, sun_path) : 0;
            size_t length = strnlen(un->sun_path,
                                    room < sizeof un->sun_path ? room : sizeof un->sun_path);
            memcpy(b + 2, un->sun_path, length);
            size = length ? (uint32_t)(2 + length + 1) : 2;
            break;
        }
        default: break;
        }
    }
    uint32_t room;
    memcpy(&room, (const void *)(uintptr_t)size_p, 4);
    memcpy((void *)(uintptr_t)p, b, room < size ? room : size);
    memcpy((void *)(uintptr_t)size_p, &size, 4);
}

static int native_set_descriptor_flags(int fd, unsigned linux_flags) {
    if (linux_flags & LSOCK_CLOEXEC && fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) return -1;
    if (linux_flags & LSOCK_NONBLOCK) {
        int flags = fcntl(fd, F_GETFL);
        if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) return -1;
    }
    return 0;
}

static int native_type_from_lx(unsigned l, unsigned *flags) {
    *flags = l & ~0xfu;
    if (*flags & ~(unsigned)(LSOCK_NONBLOCK | LSOCK_CLOEXEC)) return -1;
    switch (l & 0xf) {
    case 1: return SOCK_STREAM;
    case 2: return SOCK_DGRAM;
    case 3: return SOCK_RAW;
    case 5: return SOCK_SEQPACKET;
    default: return -1;
    }
}

// Linux MSG_ flag bits → Darwin MSG_ flag bits.
static int native_msg_flags_from_lx(unsigned l) {
    enum { MOOB = 1, MPEEK = 2, MDONTROUTE = 4, MCTRUNC = 8, MTRUNC = 0x20, MDONTWAIT = 0x40,
           MEOR = 0x80, MWAITALL = 0x100, MNOSIGNAL = 0x4000, MMORE = 0x8000,
           MCMSG_CLOEXEC = 0x40000000 };
    int d = 0;
    if (l & MOOB) d |= MSG_OOB;
    if (l & MPEEK) d |= MSG_PEEK;
    if (l & MDONTROUTE) d |= MSG_DONTROUTE;
    if (l & MTRUNC) d |= MSG_TRUNC;
    if (l & MDONTWAIT) d |= MSG_DONTWAIT;
    if (l & MEOR) d |= MSG_EOR;
    if (l & MWAITALL) d |= MSG_WAITALL;
    if (l & MNOSIGNAL) d |= MSG_NOSIGNAL;
    if (l & ~(unsigned)(MOOB | MPEEK | MDONTROUTE | MCTRUNC | MTRUNC | MDONTWAIT | MEOR |
                        MWAITALL | MNOSIGNAL | MMORE | MCMSG_CLOEXEC))
        return -1;
    return d;
}

static unsigned native_msg_flags_to_lx(int d) {
    unsigned l = 0;
    if (d & MSG_OOB)    l |= 1;
    if (d & MSG_EOR)    l |= 0x80;
    if (d & MSG_TRUNC)  l |= 0x20;
    if (d & MSG_CTRUNC) l |= 8;
    return l;
}

// --- socket ---

long rattle_native_socket(long a0, long a1, long a2, long a3, long a4, long a5) {
    int family = native_family_from_lx((int)a0);
    if (family <= 0) return -(long)LN_EAFNOSUPPORT;
    unsigned flags;
    int type = native_type_from_lx((unsigned)a1, &flags);
    if (type < 0) return -(long)LN_EINVAL;
    int fd = socket(family, type, (int)a2);
    if (fd < 0) return native_fail();
    if (native_set_descriptor_flags(fd, flags) < 0) {
        long result = native_fail();
        close(fd);
        return result;
    }
    return fd;
}

// --- socketpair ---

long rattle_native_socketpair(long a0, long a1, long a2, long a3, long a4, long a5) {
    int family = native_family_from_lx((int)a0);
    if (family <= 0) return -(long)LN_EAFNOSUPPORT;
    unsigned flags;
    int type = native_type_from_lx((unsigned)a1, &flags);
    if (type < 0) return -(long)LN_EINVAL;
    int fds[2];
    if (socketpair(family, type, (int)a2, fds) < 0) return native_fail();
    native_set_descriptor_flags(fds[0], flags);
    native_set_descriptor_flags(fds[1], flags);
    memcpy((void *)(uintptr_t)a3, fds, sizeof fds);
    return 0;
}

// --- bind ---

long rattle_native_bind(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct sockaddr_storage d;
    socklen_t size;
    int error = native_address_from_lx(a1, a2, &d, &size);
    if (error) return -(long)error;
    return native_answer(bind((int)a0, (struct sockaddr *)&d, size));
}

// --- connect ---

long rattle_native_connect(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct sockaddr_storage d;
    socklen_t size;
    int error = native_address_from_lx(a1, a2, &d, &size);
    if (error) return -(long)error;
    return native_answer(connect((int)a0, (struct sockaddr *)&d, size));
}

// --- listen ---

long rattle_native_listen(long a0, long a1, long a2, long a3, long a4, long a5) {
    int backlog = (int)a1;
    if (backlog < 0 || backlog > SOMAXCONN) backlog = SOMAXCONN;
    return native_answer(listen((int)a0, backlog));
}

// --- accept / accept4 ---

static long native_accept_with(long fd, long address, long size_p, unsigned flags) {
    if (flags & ~(unsigned)(LSOCK_NONBLOCK | LSOCK_CLOEXEC)) return -(long)LN_EINVAL;
    struct sockaddr_storage d;
    socklen_t size = sizeof d;
    int got = accept((int)fd, (struct sockaddr *)&d, &size);
    if (got < 0) return native_fail();
    if (native_set_descriptor_flags(got, flags) < 0) {
        long result = native_fail();
        close(got);
        return result;
    }
    if (address) native_address_to_lx(&d, size, address, size_p);
    return got;
}

long rattle_native_accept(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_accept_with(a0, a1, a2, 0);
}

long rattle_native_accept4(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_accept_with(a0, a1, a2, (unsigned)a3);
}

// --- shutdown ---

long rattle_native_shutdown(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_answer(shutdown((int)a0, (int)a1));
}

// --- getsockname / getpeername ---

static long native_name_with(int (*get)(int, struct sockaddr *restrict, socklen_t *restrict),
                              long fd, long p, long size_p) {
    struct sockaddr_storage d;
    socklen_t size = sizeof d;
    memset(&d, 0, sizeof d);
    if (get((int)fd, (struct sockaddr *)&d, &size) < 0) return native_fail();
    native_address_to_lx(&d, size, p, size_p);
    return 0;
}

long rattle_native_getsockname(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_name_with(getsockname, a0, a1, a2);
}

long rattle_native_getpeername(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_name_with(getpeername, a0, a1, a2);
}

// --- sendto ---

long rattle_native_sendto(long a0, long a1, long a2, long a3, long a4, long a5) {
    int flags = native_msg_flags_from_lx((unsigned)a3);
    if (flags < 0) return -(long)LN_EOPNOTSUPP;
    if (!a4) return native_answer(sendto((int)a0, (const void *)(uintptr_t)a1,
                                         (size_t)a2, flags, NULL, 0));
    struct sockaddr_storage d;
    socklen_t size;
    int error = native_address_from_lx(a4, a5, &d, &size);
    if (error) return -(long)error;
    return native_answer(sendto((int)a0, (const void *)(uintptr_t)a1, (size_t)a2,
                                flags, (struct sockaddr *)&d, size));
}

// --- recvfrom ---

long rattle_native_recvfrom(long a0, long a1, long a2, long a3, long a4, long a5) {
    int flags = native_msg_flags_from_lx((unsigned)a3);
    if (flags < 0) return -(long)LN_EOPNOTSUPP;
    struct sockaddr_storage d;
    socklen_t size = sizeof d;
    memset(&d, 0, sizeof d);
    ssize_t got = recvfrom((int)a0, (void *)(uintptr_t)a1, (size_t)a2, flags,
                           a4 ? (struct sockaddr *)&d : NULL, a4 ? &size : NULL);
    if (got < 0) return native_fail();
    if (a4) native_address_to_lx(&d, size, a4, a5);
    return got;
}

// --- sendmsg / recvmsg ---

// Linux x86-64's struct msghdr (56 bytes) with u64 sizes.
struct native_lx_msghdr {
    uint64_t name;
    uint32_t name_size, padding;
    uint64_t iov, iov_count, control, control_size;
    int32_t flags, padding2;
};

#ifndef IOV_MAX
#define IOV_MAX 1024
#endif

#define NLX_CMSG_ALIGN(n) (((n) + 7) & ~(size_t)7)

long rattle_native_sendmsg(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct native_lx_msghdr l;
    memcpy(&l, (const void *)(uintptr_t)a1, sizeof l);
    int flags = native_msg_flags_from_lx((unsigned)a2);
    if (flags < 0) return -(long)LN_EOPNOTSUPP;
    if (l.iov_count > IOV_MAX) return -(long)LN_EMSGSIZE;
    struct msghdr d;
    memset(&d, 0, sizeof d);
    struct sockaddr_storage address;
    if (l.name) {
        socklen_t size;
        int error = native_address_from_lx((long)l.name, l.name_size, &address, &size);
        if (error) return -(long)error;
        d.msg_name = &address;
        d.msg_namelen = size;
    }
    struct iovec none = {NULL, 0};
    d.msg_iov = l.iov_count ? (struct iovec *)(uintptr_t)l.iov : &none;
    d.msg_iovlen = l.iov_count ? (int)l.iov_count : 1;
    unsigned char control[1024];
    size_t out = 0;
    for (size_t in = 0; l.control && in + 16 <= l.control_size;) {
        uint64_t length;
        int32_t level, type;
        memcpy(&length, (const void *)(uintptr_t)(l.control + in), 8);
        memcpy(&level, (const void *)(uintptr_t)(l.control + in + 8), 4);
        memcpy(&type, (const void *)(uintptr_t)(l.control + in + 12), 4);
        if (length < 16 || in + length > l.control_size) return -(long)LN_EINVAL;
        if (level != 1 || type != 1) return -(long)LN_EINVAL;  // only SCM_RIGHTS
        size_t data = (size_t)length - 16;
        size_t space = CMSG_SPACE(data);
        if (out + space > sizeof control) return -(long)LN_ENOBUFS;
        struct cmsghdr *c = (struct cmsghdr *)(void *)(control + out);
        c->cmsg_len = (socklen_t)CMSG_LEN(data);
        c->cmsg_level = SOL_SOCKET;
        c->cmsg_type = SCM_RIGHTS;
        memcpy(CMSG_DATA(c), (const void *)(uintptr_t)(l.control + in + 16), data);
        out += space;
        in += NLX_CMSG_ALIGN((size_t)length);
    }
    if (out) {
        d.msg_control = control;
        d.msg_controllen = (socklen_t)out;
    }
    return native_answer(sendmsg((int)a0, &d, flags));
}

long rattle_native_recvmsg(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct native_lx_msghdr l;
    memcpy(&l, (const void *)(uintptr_t)a1, sizeof l);
    unsigned linux_flags = (unsigned)a2;
    int flags = native_msg_flags_from_lx(linux_flags);
    if (flags < 0) return -(long)LN_EOPNOTSUPP;
    if (l.iov_count > IOV_MAX) return -(long)LN_EMSGSIZE;
    struct msghdr d;
    memset(&d, 0, sizeof d);
    struct sockaddr_storage address;
    memset(&address, 0, sizeof address);
    if (l.name) {
        d.msg_name = &address;
        d.msg_namelen = sizeof address;
    }
    struct iovec *list = l.iov_count ? (struct iovec *)(uintptr_t)l.iov : NULL;
    size_t room = 0;
    for (uint64_t i = 0; i < l.iov_count; i++) room += list[i].iov_len;
    unsigned char spare[1];
    struct iovec one = {spare, 0};
    int type = 0;
    socklen_t type_size = sizeof type;
    int is_spare = room == 0 && !(getsockopt((int)a0, SOL_SOCKET, SO_TYPE, &type, &type_size) == 0 &&
                                  type == SOCK_STREAM);
    if (is_spare) one.iov_len = 1;
    int is_own = is_spare || l.iov_count == 0;
    d.msg_iov = is_own ? &one : list;
    d.msg_iovlen = is_own ? 1 : (int)l.iov_count;
    unsigned char control[2048];
    d.msg_control = control;
    d.msg_controllen = sizeof control;
    if (!l.control) l.control_size = 0;
    ssize_t got = recvmsg((int)a0, &d, flags);
    if (got < 0) return native_fail();
    if (is_spare) {
        if (got > 0) d.msg_flags |= MSG_TRUNC;
        got = 0;
    }
    if (l.name) {
        uint32_t sz = l.name_size;
        native_address_to_lx(&address, d.msg_namelen, (long)l.name, (long)(uintptr_t)&sz);
        l.name_size = sz;
    }
    unsigned out_flags = native_msg_flags_to_lx(d.msg_flags) & ~8u;
    size_t out = 0;
    if (d.msg_control && d.msg_controllen) {
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&d); c; c = CMSG_NXTHDR(&d, c)) {
            if (c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS) continue;
            if (flags & MSG_PEEK) {
                out_flags |= 8;
                continue;
            }
            size_t data = c->cmsg_len - CMSG_LEN(0);
            int *fds = (int *)(void *)CMSG_DATA(c);
            unsigned char *end = control + d.msg_controllen;
            size_t present = (unsigned char *)fds <= end ? (size_t)(end - (unsigned char *)fds) : 0;
            if (data > present) data = present;
            data = data / 4 * 4;
            size_t cr = out + 16 <= l.control_size ? (size_t)l.control_size - out - 16 : 0;
            size_t fit = data <= cr ? data : cr / 4 * 4;
            for (size_t i = fit / 4; i < data / 4; i++) close(fds[i]);
            if (fit < data) out_flags |= 8;
            if (!fit) continue;
            if (linux_flags & 0x40000000) {
                for (size_t i = 0; i < fit / 4; i++) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
            }
            uint64_t length = 16 + fit;
            int32_t lev = 1, typ = 1;
            memcpy((void *)(uintptr_t)(l.control + out), &length, 8);
            memcpy((void *)(uintptr_t)(l.control + out + 8), &lev, 4);
            memcpy((void *)(uintptr_t)(l.control + out + 12), &typ, 4);
            memcpy((void *)(uintptr_t)(l.control + out + 16), fds, fit);
            out += NLX_CMSG_ALIGN((size_t)length);
            if (out > l.control_size) out = l.control_size;
        }
    }
    if (d.msg_flags & MSG_CTRUNC) out_flags |= 8;
    l.control_size = out;
    l.flags = (int32_t)out_flags;
    memcpy((void *)(uintptr_t)a1, &l, sizeof l);
    return got;
}

// -------------------------------------------------------------------------------------
// Phase 3A: stat/fstat/lstat/newfstatat/statfs/fstatfs — struct repacking.
// Linux x86-64's struct stat is 144 bytes; Darwin's is different.
// -------------------------------------------------------------------------------------

// Linux x86-64 struct stat layout (144 bytes).
struct native_lx_stat {
    uint64_t device;        // 0
    uint64_t inode;         // 8
    uint64_t links;         // 16
    uint32_t mode;          // 24
    uint32_t owner;         // 28
    uint32_t group;         // 32
    uint32_t padding;       // 36
    uint64_t special;       // 40
    int64_t  size;          // 48
    int64_t  block_size;    // 56
    int64_t  blocks;        // 64
    int64_t  accessed[2];   // 72
    int64_t  modified[2];   // 88
    int64_t  changed[2];    // 104
    int64_t  reserved[3];   // 120
};

_Static_assert(sizeof(struct native_lx_stat) == 144, "x86-64 struct stat");

// Linux's encoding of a device number, as glibc's makedev makes it.
static uint64_t native_device_to_lx(dev_t d) {
    uint64_t maj = (uint64_t)major(d), min = (uint64_t)minor(d);
    return (maj & 0xfffff000ull) << 32 | (maj & 0xfffull) << 8 |
           (min & 0xffffff00ull) << 12 | (min & 0xffull);
}

static dev_t native_device_from_lx(uint64_t l) {
    uint32_t maj = (uint32_t)((l >> 8) & 0xfff) | (uint32_t)((l >> 32) & ~0xfffull);
    uint32_t min = (uint32_t)(l & 0xff) | (uint32_t)((l >> 12) & ~0xffull);
    return makedev(maj, min);
}

static void native_stat_to_lx(const struct stat *s, void *out) {
    struct native_lx_stat l;
    memset(&l, 0, sizeof l);
    l.device     = native_device_to_lx(s->st_dev);
    l.inode      = s->st_ino;
    l.links      = s->st_nlink;
    l.mode       = s->st_mode;
    l.owner      = s->st_uid;
    l.group      = s->st_gid;
    l.special    = native_device_to_lx(s->st_rdev);
    l.size       = s->st_size;
    l.block_size = s->st_blksize;
    l.blocks     = s->st_blocks;
    l.accessed[0] = s->st_atimespec.tv_sec;
    l.accessed[1] = s->st_atimespec.tv_nsec;
    l.modified[0] = s->st_mtimespec.tv_sec;
    l.modified[1] = s->st_mtimespec.tv_nsec;
    l.changed[0]  = s->st_ctimespec.tv_sec;
    l.changed[1]  = s->st_ctimespec.tv_nsec;
    memcpy(out, &l, sizeof l);
}

static long native_status_answer(int result, const struct stat *s, long out) {
    if (result < 0) return native_fail();
    native_stat_to_lx(s, (void *)(uintptr_t)out);
    return 0;
}

// Linux AT_ flags for newfstatat.
enum {
    NLAT_SYMLINK_NOFOLLOW = 0x100,
    NLAT_NO_AUTOMOUNT = 0x800,
    NLAT_EMPTY_PATH = 0x1000,
};

long rattle_native_stat(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct stat s;
    return native_status_answer(stat((const char *)(uintptr_t)a0, &s), &s, a1);
}

long rattle_native_lstat(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct stat s;
    return native_status_answer(lstat((const char *)(uintptr_t)a0, &s), &s, a1);
}

long rattle_native_fstat(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct stat s;
    return native_status_answer(fstat((int)a0, &s), &s, a1);
}

long rattle_native_newfstatat(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned flags = (unsigned)a3;
    if (flags & ~(NLAT_SYMLINK_NOFOLLOW | NLAT_NO_AUTOMOUNT | NLAT_EMPTY_PATH))
        return -(long)LN_EINVAL;
    struct stat s;
    const char *path = (const char *)(uintptr_t)a1;
    if ((flags & NLAT_EMPTY_PATH) && path && !path[0]) {
        int fd = (int)a0;
        return native_status_answer(fd == -100 ? stat(".", &s) : fstat(fd, &s), &s, a2);
    }
    int d = (flags & NLAT_SYMLINK_NOFOLLOW) ? AT_SYMLINK_NOFOLLOW : 0;
    return native_status_answer(fstatat(native_at_fd(a0), path, &s, d), &s, a2);
}

// Linux x86-64 struct statfs (120 bytes).
struct native_lx_statfs {
    int64_t type, block_size, blocks, free_blocks, available, files, free_files;
    int32_t id[2];
    int64_t name_bytes, fragment_size, flags, spare[4];
};

_Static_assert(sizeof(struct native_lx_statfs) == 120, "x86-64 struct statfs");

static long native_statfs_answer(int result, const struct statfs *s, long out) {
    if (result < 0) return native_fail();
    struct native_lx_statfs l;
    memset(&l, 0, sizeof l);
    l.type          = s->f_type;
    l.block_size    = s->f_bsize;
    l.blocks        = (int64_t)s->f_blocks;
    l.free_blocks   = (int64_t)s->f_bfree;
    l.available     = (int64_t)s->f_bavail;
    l.files         = (int64_t)s->f_files;
    l.free_files    = (int64_t)s->f_ffree;
    l.id[0]         = s->f_fsid.val[0];
    l.id[1]         = s->f_fsid.val[1];
    l.name_bytes    = 255;
    l.fragment_size = s->f_bsize;
    uint32_t f = s->f_flags;
    l.flags = (f & MNT_RDONLY ? 1 : 0) | (f & MNT_NOSUID ? 2 : 0) | (f & MNT_NODEV ? 4 : 0) |
              (f & MNT_NOEXEC ? 8 : 0) | (f & MNT_SYNCHRONOUS ? 16 : 0) |
              (f & MNT_NOATIME ? 1024 : 0) | 32 /* ST_VALID */;
    memcpy((void *)(uintptr_t)out, &l, sizeof l);
    return 0;
}

long rattle_native_statfs(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct statfs s;
    return native_statfs_answer(statfs((const char *)(uintptr_t)a0, &s), &s, a1);
}

long rattle_native_fstatfs(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct statfs s;
    return native_statfs_answer(fstatfs((int)a0, &s), &s, a1);
}

// -------------------------------------------------------------------------------------
// Phase 3B: fcntl — sub-command dispatch with flock struct translation.
// -------------------------------------------------------------------------------------

// Linux x86-64 struct flock: type, whence (shorts), padding, start, length, pid, padding2.
struct native_lx_flock {
    int16_t type, whence;
    int32_t padding;
    int64_t start, length;
    int32_t pid;
    int32_t padding2;
};

_Static_assert(sizeof(struct native_lx_flock) == 32, "x86-64 struct flock");

static int native_flock_from_lx(long p, struct flock *d) {
    struct native_lx_flock l;
    memcpy(&l, (const void *)(uintptr_t)p, sizeof l);
    memset(d, 0, sizeof *d);
    switch (l.type) {
    case 0: d->l_type = F_RDLCK; break;
    case 1: d->l_type = F_WRLCK; break;
    case 2: d->l_type = F_UNLCK; break;
    default: return LN_EINVAL;
    }
    if (l.whence < 0 || l.whence > 2) return LN_EINVAL;
    d->l_whence = l.whence;
    d->l_start = l.start;
    d->l_len = l.length;
    d->l_pid = l.pid;
    return 0;
}

static void native_flock_to_lx(const struct flock *d, long p) {
    struct native_lx_flock l;
    memset(&l, 0, sizeof l);
    l.type = d->l_type == F_RDLCK ? 0 : d->l_type == F_WRLCK ? 1 : 2;
    l.whence = d->l_whence;
    l.start = d->l_start;
    l.length = d->l_len;
    l.pid = d->l_pid;
    memcpy((void *)(uintptr_t)p, &l, sizeof l);
}

static long native_lock(int fd, int command, long p, int writes_back) {
    struct flock d;
    int error = native_flock_from_lx(p, &d);
    if (error) return -(long)error;
    if (fcntl(fd, command, &d) < 0) return native_fail();
    if (writes_back) native_flock_to_lx(&d, p);
    return 0;
}

// Linux O_ flag enums needed by fcntl F_GETFL/F_SETFL.
enum {
    NLO_APPEND   = 02000,
    NLO_NONBLOCK = 04000,
    NLO_DSYNC    = 010000,
    NLO_ASYNC    = 020000,
    NLO_DIRECT   = 040000,
    NLO_LARGEFILE = 0100000,
    NLO_SYNC_BIT = 04000000,
};

static int native_open_flags_to_lx(int d) {
    int l = d & O_ACCMODE;
    if (d & O_APPEND)   l |= NLO_APPEND;
    if (d & O_NONBLOCK) l |= NLO_NONBLOCK;
    if (d & O_ASYNC)    l |= NLO_ASYNC;
    if (d & O_SYNC)     l |= NLO_SYNC_BIT | NLO_DSYNC;
    else if (d & O_DSYNC) l |= NLO_DSYNC;
    return l | NLO_LARGEFILE;
}

long rattle_native_fcntl(long a0, long a1, long a2, long a3, long a4, long a5) {
    int fd = (int)a0, command = (int)a1;
    switch (command) {
    case 0:    // F_DUPFD
        return a2 < 0 || a2 > INT_MAX ? -(long)LN_EINVAL : native_answer(fcntl(fd, F_DUPFD, (int)a2));
    case 1030: // F_DUPFD_CLOEXEC
        return a2 < 0 || a2 > INT_MAX ? -(long)LN_EINVAL : native_answer(fcntl(fd, F_DUPFD_CLOEXEC, (int)a2));
    case 1:    // F_GETFD
        return native_answer(fcntl(fd, F_GETFD));
    case 2:    // F_SETFD
        return native_answer(fcntl(fd, F_SETFD, (int)a2 & FD_CLOEXEC));
    case 3: {  // F_GETFL
        int d = fcntl(fd, F_GETFL);
        return d < 0 ? native_fail() : native_open_flags_to_lx(d);
    }
    case 4: {  // F_SETFL
        unsigned l = (unsigned)a2;
        int d = (l & NLO_APPEND ? O_APPEND : 0) | (l & NLO_NONBLOCK ? O_NONBLOCK : 0) |
                (l & NLO_ASYNC ? O_ASYNC : 0);
        if (fcntl(fd, F_SETFL, d) < 0) return native_fail();
        if (l & NLO_DIRECT) fcntl(fd, F_NOCACHE, 1);
        return 0;
    }
    case 5:  return native_lock(fd, F_GETLK, a2, 1);
    case 6:  return native_lock(fd, F_SETLK, a2, 0);
    case 7:  return native_lock(fd, F_SETLKW, a2, 0);
    case 36: return native_lock(fd, F_OFD_GETLK, a2, 1);
    case 37: return native_lock(fd, F_OFD_SETLK, a2, 0);
    case 38: return native_lock(fd, F_OFD_SETLKW, a2, 0);
    case 8:  return native_answer(fcntl(fd, F_SETOWN, (int)a2));
    case 9:  return native_answer(fcntl(fd, F_GETOWN));
    case 1031: // F_SETPIPE_SZ — not supported on Darwin
    case 1032: // F_GETPIPE_SZ
    case 1033: // F_ADD_SEALS — no memfd on Darwin
    case 1034: // F_GET_SEALS
        return -(long)LN_EINVAL;
    default:
        return -(long)LN_EINVAL;
    }
}

// -------------------------------------------------------------------------------------
// Phase 3C: ioctl sub-commands + pipe2.
// -------------------------------------------------------------------------------------

// Darwin's TIOCOUTQ is only for terminals; sockets use SO_NWRITE.
static long native_count_unsent(int fd, long out) {
    socklen_t size = sizeof(int);
    if (getsockopt(fd, SOL_SOCKET, SO_NWRITE, (void *)(uintptr_t)out, &size) == 0) return 0;
    return errno == ENOTSOCK ? native_answer(ioctl(fd, TIOCOUTQ, (void *)(uintptr_t)out)) : native_fail();
}

long rattle_native_ioctl(long a0, long a1, long a2, long a3, long a4, long a5) {
    int fd = (int)a0;
    switch ((unsigned)a1) {
    case 0x5401: { // TCGETS: Linux kernel struct termios (36 bytes).
        struct termios t;
        if (tcgetattr(fd, &t) < 0) return native_fail();
        memset((void *)(uintptr_t)a2, 0, 36);
        return 0;
    }
    case 0x5413: return native_answer(ioctl(fd, TIOCGWINSZ, (void *)(uintptr_t)a2));
    case 0x541b: return native_answer(ioctl(fd, FIONREAD, (void *)(uintptr_t)a2));
    case 0x5411: return native_count_unsent(fd, a2);
    case 0x5421: return native_answer(ioctl(fd, FIONBIO, (void *)(uintptr_t)a2));
    case 0x40049409: return -(long)LN_EOPNOTSUPP; // FICLONE
    default: return -(long)LN_ENOTTY;
    }
}

long rattle_native_pipe2(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned flags = (unsigned)a1;
    if (flags & ~(LO_CLOEXEC | LO_NONBLOCK | LO_DIRECT)) return -(long)LN_EINVAL;
    if (flags & LO_DIRECT) return -(long)LN_EINVAL; // O_DIRECT pipes not supported on Darwin.
    int fds[2];
    if (pipe(fds) < 0) return native_fail();
    for (int i = 0; i < 2; i++) {
        if (flags & LO_CLOEXEC)  fcntl(fds[i], F_SETFD, FD_CLOEXEC);
        if (flags & LO_NONBLOCK) fcntl(fds[i], F_SETFL, O_NONBLOCK);
    }
    memcpy((void *)(uintptr_t)a0, fds, sizeof fds);
    return 0;
}

// -------------------------------------------------------------------------------------
// Phase 3D: setsockopt / getsockopt — option-specific translation.
// -------------------------------------------------------------------------------------

enum { NATIVE_VALUE_INT, NATIVE_VALUE_BOOL, NATIVE_VALUE_U8, NATIVE_VALUE_TIME,
       NATIVE_VALUE_LINGER, NATIVE_VALUE_ERROR, NATIVE_VALUE_RAW, NATIVE_VALUE_CREDENTIALS };

struct native_socket_option { int linux_level, linux_option, level, option, value; };

static const struct native_socket_option native_sockopts[] = {
    {1,  2,  SOL_SOCKET,   SO_REUSEADDR,  NATIVE_VALUE_BOOL},
    {1,  3,  SOL_SOCKET,   SO_TYPE,       NATIVE_VALUE_INT},
    {1,  4,  SOL_SOCKET,   SO_ERROR,      NATIVE_VALUE_ERROR},
    {1,  6,  SOL_SOCKET,   SO_BROADCAST,  NATIVE_VALUE_BOOL},
    {1,  7,  SOL_SOCKET,   SO_SNDBUF,     NATIVE_VALUE_INT},
    {1,  8,  SOL_SOCKET,   SO_RCVBUF,     NATIVE_VALUE_INT},
    {1,  9,  SOL_SOCKET,   SO_KEEPALIVE,  NATIVE_VALUE_BOOL},
    {1,  13, SOL_SOCKET,   SO_LINGER_SEC, NATIVE_VALUE_LINGER},
    {1,  15, SOL_SOCKET,   SO_REUSEPORT,  NATIVE_VALUE_BOOL},
    {1,  17, SOL_LOCAL,    LOCAL_PEERPID,  NATIVE_VALUE_CREDENTIALS},
    {1,  20, SOL_SOCKET,   SO_RCVTIMEO,   NATIVE_VALUE_TIME},
    {1,  21, SOL_SOCKET,   SO_SNDTIMEO,   NATIVE_VALUE_TIME},
    {6,  1,  IPPROTO_TCP,  TCP_NODELAY,   NATIVE_VALUE_BOOL},
    {6,  4,  IPPROTO_TCP,  TCP_KEEPALIVE, NATIVE_VALUE_INT},
    {6,  5,  IPPROTO_TCP,  TCP_KEEPINTVL, NATIVE_VALUE_INT},
    {6,  6,  IPPROTO_TCP,  TCP_KEEPCNT,   NATIVE_VALUE_INT},
    {0,  2,  IPPROTO_IP,   IP_TTL,        NATIVE_VALUE_INT},
    {0,  33, IPPROTO_IP,   IP_MULTICAST_TTL,  NATIVE_VALUE_U8},
    {0,  34, IPPROTO_IP,   IP_MULTICAST_LOOP, NATIVE_VALUE_U8},
    {0,  35, IPPROTO_IP,   IP_ADD_MEMBERSHIP, NATIVE_VALUE_RAW},
    {0,  36, IPPROTO_IP,   IP_DROP_MEMBERSHIP,NATIVE_VALUE_RAW},
    {41, 16, IPPROTO_IPV6, IPV6_UNICAST_HOPS,   NATIVE_VALUE_INT},
    {41, 18, IPPROTO_IPV6, IPV6_MULTICAST_HOPS, NATIVE_VALUE_INT},
    {41, 19, IPPROTO_IPV6, IPV6_MULTICAST_LOOP, NATIVE_VALUE_BOOL},
    {41, 20, IPPROTO_IPV6, IPV6_JOIN_GROUP,      NATIVE_VALUE_RAW},
    {41, 21, IPPROTO_IPV6, IPV6_LEAVE_GROUP,     NATIVE_VALUE_RAW},
    {41, 26, IPPROTO_IPV6, IPV6_V6ONLY,          NATIVE_VALUE_BOOL},
};

static const struct native_socket_option *native_find_option(int level, int option) {
    for (size_t i = 0; i < sizeof native_sockopts / sizeof *native_sockopts; i++) {
        if (native_sockopts[i].linux_level == level && native_sockopts[i].linux_option == option)
            return &native_sockopts[i];
    }
    return NULL;
}

// Linux timeval (two int64_t) → Darwin timeval conversion for sockopt.
static int native_sockopt_timeval_from_lx(long p, struct timeval *out) {
    struct { int64_t seconds, microseconds; } t;
    memcpy(&t, (const void *)(uintptr_t)p, sizeof t);
    if (t.microseconds < 0 || t.microseconds >= 1000000) return LN_EINVAL;
    out->tv_sec = t.seconds;
    out->tv_usec = (suseconds_t)t.microseconds;
    return 0;
}

static void native_sockopt_timeval_to_lx(const struct timeval *t, void *out) {
    int64_t pair[2] = { t->tv_sec, t->tv_usec };
    memcpy(out, pair, 16);
}

long rattle_native_setsockopt(long a0, long a1, long a2, long a3, long a4, long a5) {
    const struct native_socket_option *o = native_find_option((int)a1, (int)a2);
    if (!o) return -(long)LN_ENOPROTOOPT;
    int fd = (int)a0;
    size_t size = (size_t)(unsigned)a4;
    const void *value = (const void *)(uintptr_t)a3;
    switch (o->value) {
    case NATIVE_VALUE_INT:
    case NATIVE_VALUE_BOOL:
    case NATIVE_VALUE_U8: {
        int v;
        if (size >= 4) memcpy(&v, value, 4);
        else if (size >= 1) v = *(const unsigned char *)value;
        else return -(long)LN_EINVAL;
        if (o->value == NATIVE_VALUE_U8) {
            unsigned char b = (unsigned char)v;
            return native_answer(setsockopt(fd, o->level, o->option, &b, 1));
        }
        return native_answer(setsockopt(fd, o->level, o->option, &v, sizeof v));
    }
    case NATIVE_VALUE_TIME: {
        if (size < 16) return -(long)LN_EINVAL;
        struct timeval t;
        int error = native_sockopt_timeval_from_lx(a3, &t);
        if (error) return -(long)LN_EDOM;
        return native_answer(setsockopt(fd, o->level, o->option, &t, sizeof t));
    }
    case NATIVE_VALUE_LINGER:
    case NATIVE_VALUE_RAW:
        return native_answer(setsockopt(fd, o->level, o->option, value, (socklen_t)size));
    default: return -(long)LN_ENOPROTOOPT; // SO_TYPE, SO_ERROR, SO_PEERCRED can't be set.
    }
}

long rattle_native_getsockopt(long a0, long a1, long a2, long a3, long a4, long a5) {
    const struct native_socket_option *o = native_find_option((int)a1, (int)a2);
    if (!o) return -(long)LN_ENOPROTOOPT;
    int fd = (int)a0;
    uint32_t room;
    memcpy(&room, (const void *)(uintptr_t)a4, 4);
    unsigned char out[32];
    memset(out, 0, sizeof out);
    uint32_t size = 0;
    switch (o->value) {
    case NATIVE_VALUE_INT:
    case NATIVE_VALUE_BOOL:
    case NATIVE_VALUE_U8:
    case NATIVE_VALUE_ERROR: {
        int v = 0;
        socklen_t got = sizeof v;
        if (getsockopt(fd, o->level, o->option, &v, &got) < 0) return native_fail();
        if (got == 1) v = *(unsigned char *)&v;
        if (o->value == NATIVE_VALUE_ERROR) v = rattle_linux_errno(v);
        if (o->value == NATIVE_VALUE_BOOL)  v = v != 0;
        memcpy(out, &v, 4);
        size = 4;
        break;
    }
    case NATIVE_VALUE_TIME: {
        struct timeval t = {0, 0};
        socklen_t got = sizeof t;
        if (getsockopt(fd, o->level, o->option, &t, &got) < 0) return native_fail();
        native_sockopt_timeval_to_lx(&t, out);
        size = 16;
        break;
    }
    case NATIVE_VALUE_LINGER: {
        struct linger v = {0, 0};
        socklen_t got = sizeof v;
        if (getsockopt(fd, o->level, o->option, &v, &got) < 0) return native_fail();
        memcpy(out, &v, 8);
        size = 8;
        break;
    }
    case NATIVE_VALUE_CREDENTIALS: {
        pid_t pid = 0;
        socklen_t got = sizeof pid;
        if (getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &got) < 0) return native_fail();
        uid_t uid;
        gid_t gid;
        if (getpeereid(fd, &uid, &gid) < 0) return native_fail();
        int32_t credentials[3] = {pid, (int32_t)uid, (int32_t)gid};
        memcpy(out, credentials, 12);
        size = 12;
        break;
    }
    default: {
        socklen_t got = sizeof out;
        if (getsockopt(fd, o->level, o->option, out, &got) < 0) return native_fail();
        size = got;
        break;
    }
    }
    memcpy((void *)(uintptr_t)a3, out, room < size ? room : size);
    memcpy((void *)(uintptr_t)a4, &size, 4);
    return 0;
}

// -------------------------------------------------------------------------------------
// Phase 3E: getdents64 — directory entry struct translation.
// Darwin's struct dirent: d_ino(u64,0), d_seekoff(u64,8), d_reclen(u16,16),
//   d_namlen(u16,18), d_type(u8,20), d_name(21).
// Linux's struct linux_dirent64: d_ino(u64,0), d_off(i64,8), d_reclen(u16,16),
//   d_type(u8,18), d_name(19), padded to 8 bytes.
// -------------------------------------------------------------------------------------

extern ssize_t __getdirentries64(int, char *, size_t, off_t *);

long rattle_native_getdents64(long a0, long a1, long a2, long a3, long a4, long a5) {
    int fd = (int)a0;
    char *buffer = (char *)(uintptr_t)a1;
    size_t buf_size = (size_t)(unsigned)a2;
    off_t base = 0;
    off_t start = lseek(fd, 0, SEEK_CUR);
    // Validate fd before touching buffer.
    if (fcntl(fd, F_GETFD) < 0) return native_fail();
    if (buf_size > 0 && !buffer) return -(long)LN_EFAULT;
    if (buf_size >= 18) memset(buffer + 16, 0, 2);
    ssize_t got = __getdirentries64(fd, buffer, buf_size, &base);
    if (got < 0) return native_fail();
    // Check for the macOS 15 quirk: answer the buffer's size but no record.
    uint16_t first = 0;
    if (got >= 18) memcpy(&first, buffer + 16, 2);
    if (got > 0 && (got < 21 || first < 21 || first > got)) {
        lseek(fd, start, SEEK_SET);
        got = 0;
    }
    if (got == 0 && buf_size < 2048) {
        char probe[2048];
        ssize_t more = __getdirentries64(fd, probe, sizeof probe, &base);
        if (more != 0) {
            lseek(fd, start, SEEK_SET);
            return more < 0 ? native_fail() : -(long)LN_EINVAL;
        }
        return 0;
    }
    // Repack Darwin dirents → Linux dirents in-place (Linux's are never longer).
    size_t in = 0, out = 0;
    while (in + 21 <= (size_t)got) {
        uint64_t inode, offset;
        uint16_t length, name_length;
        uint8_t type;
        memcpy(&inode, buffer + in, 8);
        memcpy(&offset, buffer + in + 8, 8);
        memcpy(&length, buffer + in + 16, 2);
        memcpy(&name_length, buffer + in + 18, 2);
        type = (uint8_t)buffer[in + 20];
        if (length < 21 || in + length > (size_t)got) return -(long)LN_EIO;
        size_t record = (19 + (size_t)name_length + 1 + 7) & ~(size_t)7;
        char *name = buffer + in + 21;
        char *to = buffer + out;
        memmove(to + 19, name, name_length);
        memset(to + 19 + name_length, 0, record - 19 - name_length);
        memcpy(to, &inode, 8);
        memcpy(to + 8, &offset, 8);
        uint16_t record16 = (uint16_t)record;
        memcpy(to + 16, &record16, 2);
        to[18] = (char)type;
        in += length;
        out += record;
    }
    return (long)out;
}

// -------------------------------------------------------------------------------------
// Phase 3F: Vectored I/O with offset — preadv, pwritev, preadv2, pwritev2.
// -------------------------------------------------------------------------------------

static int native_vector_count(long count) {
    return count < 0 || count > IOV_MAX ? -1 : (int)count;
}

// Linux answers 0 for readv/writev with an empty iov list; Darwin says EINVAL.
static long native_empty_list(int fd) { return fcntl(fd, F_GETFD) < 0 ? native_fail() : 0; }

long rattle_native_preadv(long a0, long a1, long a2, long a3, long a4, long a5) {
    int n = native_vector_count(a2);
    if (n == 0) return native_empty_list((int)a0);
    return n < 0 ? -(long)LN_EINVAL : native_answer(preadv((int)a0, (const struct iovec *)(uintptr_t)a1, n, (off_t)a3));
}

long rattle_native_pwritev(long a0, long a1, long a2, long a3, long a4, long a5) {
    int n = native_vector_count(a2);
    if (n == 0) return native_empty_list((int)a0);
    return n < 0 ? -(long)LN_EINVAL : native_answer(pwritev((int)a0, (const struct iovec *)(uintptr_t)a1, n, (off_t)a3));
}

enum { NRWF_HIPRI = 1, NRWF_DSYNC = 2, NRWF_SYNC = 4, NRWF_NOWAIT = 8, NRWF_APPEND = 16 };

// preadv2(fd, iov, count, offset, offset_high, flags): offset -1 uses the file position.
long rattle_native_preadv2(long a0, long a1, long a2, long a3, long a4, long a5) {
    int n = native_vector_count(a2);
    if (n < 0) return -(long)LN_EINVAL;
    if ((int)a5 & ~NRWF_HIPRI) return -(long)LN_EOPNOTSUPP;
    if (n == 0) return native_empty_list((int)a0);
    return native_answer(a3 == -1 ? readv((int)a0, (const struct iovec *)(uintptr_t)a1, n)
                                  : preadv((int)a0, (const struct iovec *)(uintptr_t)a1, n, a3));
}

long rattle_native_pwritev2(long a0, long a1, long a2, long a3, long a4, long a5) {
    int n = native_vector_count(a2);
    if (n < 0) return -(long)LN_EINVAL;
    int flags = (int)a5;
    if (flags & ~(NRWF_HIPRI | NRWF_DSYNC | NRWF_SYNC | NRWF_APPEND)) return -(long)LN_EOPNOTSUPP;
    if (n == 0) return native_empty_list((int)a0);
    long offset = a3;
    if (flags & NRWF_APPEND) {
        if (offset == -1) {
            if (lseek((int)a0, 0, SEEK_END) < 0) return native_fail();
        } else {
            struct stat st;
            if (fstat((int)a0, &st) < 0) return native_fail();
            offset = st.st_size;
        }
    }
    long result = native_answer(offset == -1 ? writev((int)a0, (const struct iovec *)(uintptr_t)a1, n)
                                             : pwritev((int)a0, (const struct iovec *)(uintptr_t)a1, n, offset));
    if (result >= 0 && (flags & NRWF_SYNC))  fsync((int)a0);
    else if (result >= 0 && (flags & NRWF_DSYNC)) fdatasync((int)a0);
    return result;
}

// -------------------------------------------------------------------------------------
// Phase 3G: File operations — openat2, close_range, sendfile, copy_file_range,
//           fallocate, mknod, mknodat, fadvise64, readahead.
// -------------------------------------------------------------------------------------

// Linux O_ flags needed for openat2.
enum {
    NLO_CREAT      = 0100,
    NLO_EXCL       = 0200,
    NLO_NOCTTY     = 0400,
    NLO_TRUNC      = 01000,
    NLO_DIRECTORY  = 0200000,
    NLO_NOFOLLOW   = 0400000,
    NLO_CLOEXEC    = 02000000,
    NLO_PATH       = 010000000,
    NLO_TMPFILE_BIT = 020000000,
};

static int native_open_flags_from_lx(unsigned l, int *error) {
    if (l & NLO_TMPFILE_BIT) { *error = LN_EOPNOTSUPP; return -1; }
    int d = (int)(l & 03);
    if ((l & 03) == 3) d = O_RDWR;
    if (l & NLO_CREAT)     d |= O_CREAT;
    if (l & NLO_EXCL)      d |= O_EXCL;
    if (l & NLO_NOCTTY)    d |= O_NOCTTY;
    if (l & NLO_TRUNC)     d |= O_TRUNC;
    if (l & NLO_APPEND)    d |= O_APPEND;
    if (l & NLO_NONBLOCK)  d |= O_NONBLOCK;
    if (l & NLO_SYNC_BIT)  d |= O_SYNC;
    else if (l & NLO_DSYNC) d |= O_DSYNC;
    if (l & NLO_ASYNC)     d |= O_ASYNC;
    if (l & NLO_DIRECTORY) d |= O_DIRECTORY;
    if (l & NLO_NOFOLLOW)  d |= O_NOFOLLOW;
    if (l & NLO_CLOEXEC)   d |= O_CLOEXEC;
    if (l & NLO_PATH) {
        d &= O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
        if ((d & O_NOFOLLOW) && !(d & O_DIRECTORY)) d = (d & ~O_NOFOLLOW) | O_SYMLINK;
    }
    return d;
}

long rattle_native_openat2(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((unsigned long)a3 < 24) return -(long)LN_EINVAL;
    uint64_t how[3];
    memcpy(how, (const void *)(uintptr_t)a2, sizeof how);
    enum { NO_XDEV = 1, NO_MAGICLINKS = 2, NO_SYMLINKS = 4, BENEATH = 8, IN_ROOT = 16, CACHED = 32 };
    if (how[0] >> 32 || how[1] >> 12) return -(long)LN_EINVAL;
    if ((how[2] & (NO_XDEV | IN_ROOT | CACHED)) || how[2] >> 6)
        return -(long)LN_EINVAL;
    int error = 0;
    int flags = native_open_flags_from_lx((unsigned)how[0], &error);
    if (flags < 0) return -(long)error;
    if (how[2] & BENEATH)     flags |= O_RESOLVE_BENEATH;
    if (how[2] & NO_SYMLINKS) flags |= O_NOFOLLOW_ANY;
    int fd = openat(native_at_fd(a0), (const char *)(uintptr_t)a1, flags, (mode_t)how[1]);
    return native_answer(fd);
}

long rattle_native_close_range(long a0, long a1, long a2, long a3, long a4, long a5) {
    unsigned first = (unsigned)a0, last = (unsigned)a1, flags = (unsigned)a2;
    if (first > last || (flags & ~6u)) return -(long)LN_EINVAL;
    if (!(flags & 4)) return -(long)LN_EINVAL; // Only CLOSE_RANGE_CLOEXEC supported.
    unsigned limit = (unsigned)getdtablesize();
    for (unsigned fd = first; fd <= last && fd < limit; fd++) fcntl((int)fd, F_SETFD, FD_CLOEXEC);
    return 0;
}

// Copy between file descriptors using read+write (Darwin's sendfile only writes to sockets).
static long native_copy_bytes(int from, int64_t *from_offset, int to, int64_t *to_offset, size_t size) {
    char buffer[16384];
    size_t total = 0;
    if (size > 0x7ffff000) size = 0x7ffff000;
    while (total < size) {
        size_t want = size - total < sizeof buffer ? size - total : sizeof buffer;
        ssize_t got = from_offset ? pread(from, buffer, want, *from_offset) : read(from, buffer, want);
        if (got < 0) return total ? (long)total : native_fail();
        if (got == 0) break;
        ssize_t put = 0;
        while (put < got) {
            ssize_t n = to_offset ? pwrite(to, buffer + put, (size_t)(got - put), *to_offset + put)
                                  : write(to, buffer + put, (size_t)(got - put));
            if (n < 0) {
                long done = (long)(total + (size_t)put);
                if (from_offset) *from_offset += put;
                if (to_offset)   *to_offset += put;
                if (!from_offset && got > put) lseek(from, put - got, SEEK_CUR);
                return done ? done : native_fail();
            }
            put += n;
        }
        if (from_offset) *from_offset += got;
        if (to_offset)   *to_offset += got;
        total += (size_t)got;
        if ((size_t)got < want) break;
    }
    return (long)total;
}

long rattle_native_sendfile(long a0, long a1, long a2, long a3, long a4, long a5) {
    int64_t offset, *at = NULL;
    if (a2) {
        memcpy(&offset, (const void *)(uintptr_t)a2, 8);
        at = &offset;
    }
    long result = native_copy_bytes((int)a1, at, (int)a0, NULL, (size_t)a3);
    if (at) memcpy((void *)(uintptr_t)a2, &offset, 8);
    return result;
}

long rattle_native_copy_file_range(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((unsigned)a5) return -(long)LN_EINVAL;
    int64_t in_off, out_off;
    if (a1) memcpy(&in_off, (const void *)(uintptr_t)a1, 8);
    if (a3) memcpy(&out_off, (const void *)(uintptr_t)a3, 8);
    long result = native_copy_bytes((int)a0, a1 ? &in_off : NULL, (int)a2, a3 ? &out_off : NULL, (size_t)a4);
    if (a1) memcpy((void *)(uintptr_t)a1, &in_off, 8);
    if (a3) memcpy((void *)(uintptr_t)a3, &out_off, 8);
    return result;
}

long rattle_native_fallocate(long a0, long a1, long a2, long a3, long a4, long a5) {
    int fd = (int)a0;
    if ((int)a1) return -(long)LN_EOPNOTSUPP; // Only mode 0 supported.
    if (a2 < 0 || a3 <= 0) return -(long)LN_EINVAL;
    struct stat s;
    if (fstat(fd, &s) < 0) return native_fail();
    off_t end = (off_t)a2 + (off_t)a3;
    if (end <= s.st_size) return 0;
    fstore_t store = {F_ALLOCATECONTIG, F_PEOFPOSMODE, 0, end - s.st_size, 0};
    if (fcntl(fd, F_PREALLOCATE, &store) < 0) {
        store.fst_flags = F_ALLOCATEALL;
        if (fcntl(fd, F_PREALLOCATE, &store) < 0 && errno != ENOTSUP) return native_fail();
    }
    return native_answer(ftruncate(fd, end));
}

static long native_make_node(int directory, const char *path, unsigned mode, uint64_t device) {
    switch (mode & S_IFMT) {
    case 0:
    case S_IFREG: {
        int fd = openat(directory, path, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, (mode_t)(mode & 07777));
        if (fd < 0) return native_fail();
        close(fd);
        return 0;
    }
    case S_IFIFO: return native_answer(mkfifoat(directory, path, (mode_t)(mode & 07777)));
    case S_IFCHR:
    case S_IFBLK:
    case S_IFSOCK:
        return native_answer(mknodat(directory, path, (mode_t)mode, native_device_from_lx(device)));
    default: return -(long)LN_EINVAL;
    }
}

long rattle_native_mknod(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_make_node(AT_FDCWD, (const char *)(uintptr_t)a0, (unsigned)a1, (uint64_t)(unsigned)a2);
}

long rattle_native_mknodat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_make_node(native_at_fd(a0), (const char *)(uintptr_t)a1, (unsigned)a2, (uint64_t)(unsigned)a3);
}

long rattle_native_fadvise64(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (fcntl((int)a0, F_GETFD) < 0) return native_fail();
    if ((unsigned)a3 > 5 || a2 < 0) return -(long)LN_EINVAL;
    if ((unsigned)a3 == 3 /* WILLNEED */ && a2 > 0 && a2 <= INT_MAX) {
        struct radvisory advice = {(off_t)a1, (int)a2};
        fcntl((int)a0, F_RDADVISE, &advice);
    }
    return 0;
}

long rattle_native_readahead(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (fcntl((int)a0, F_GETFD) < 0) return native_fail();
    if (a2 > 0) {
        struct radvisory advice = {(off_t)a1, a2 > INT_MAX ? INT_MAX : (int)a2};
        fcntl((int)a0, F_RDADVISE, &advice);
    }
    return 0;
}

// -------------------------------------------------------------------------------------
// Phase 3H: Time setting — utimensat, utimes, futimesat, utime, settimeofday.
// -------------------------------------------------------------------------------------

enum { NATIVE_UTIME_NOW = 0x3fffffff, NATIVE_UTIME_OMIT = 0x3ffffffe };

static int native_times_from_lx(long p, struct timespec out[2]) {
    if (!p) {
        out[0].tv_sec = out[1].tv_sec = 0;
        out[0].tv_nsec = out[1].tv_nsec = UTIME_NOW;
        return 0;
    }
    int64_t t[4];
    memcpy(t, (const void *)(uintptr_t)p, sizeof t);
    for (int i = 0; i < 2; i++) {
        int64_t seconds = t[2 * i], nanoseconds = t[2 * i + 1];
        out[i].tv_sec = seconds;
        if (nanoseconds == NATIVE_UTIME_NOW)       out[i].tv_nsec = UTIME_NOW;
        else if (nanoseconds == NATIVE_UTIME_OMIT) out[i].tv_nsec = UTIME_OMIT;
        else if (nanoseconds < 0 || nanoseconds >= 1000000000) return LN_EINVAL;
        else out[i].tv_nsec = nanoseconds;
    }
    return 0;
}

long rattle_native_utimensat(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct timespec t[2];
    int error = native_times_from_lx(a2, t);
    if (error) return -(long)error;
    unsigned flags = (unsigned)a3;
    if (flags & ~(NLAT_SYMLINK_NOFOLLOW | NLAT_EMPTY_PATH)) return -(long)LN_EINVAL;
    const char *path = (const char *)(uintptr_t)a1;
    if (!path || ((flags & NLAT_EMPTY_PATH) && !path[0])) {
        int fd = (int)a0;
        if (fd == -100) return native_answer(utimensat(AT_FDCWD, ".", t, 0));
        return native_answer(futimens(fd, t));
    }
    return native_answer(utimensat(native_at_fd(a0), path, t,
                                   (flags & NLAT_SYMLINK_NOFOLLOW) ? AT_SYMLINK_NOFOLLOW : 0));
}

static long native_utimes_at(int directory, const char *path, long times_ptr) {
    struct timespec t[2];
    if (!times_ptr) {
        t[0].tv_sec = t[1].tv_sec = 0;
        t[0].tv_nsec = t[1].tv_nsec = UTIME_NOW;
    } else {
        for (int i = 0; i < 2; i++) {
            struct timeval v;
            int error = native_sockopt_timeval_from_lx(times_ptr + 16 * i, &v);
            if (error) return -(long)error;
            t[i].tv_sec = v.tv_sec;
            t[i].tv_nsec = v.tv_usec * 1000;
        }
    }
    if (!path) return native_answer(futimens(directory, t));
    return native_answer(utimensat(directory, path, t, 0));
}

long rattle_native_utimes(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_utimes_at(AT_FDCWD, (const char *)(uintptr_t)a0, a1);
}

long rattle_native_futimesat(long a0, long a1, long a2, long a3, long a4, long a5) {
    return native_utimes_at(a1 ? native_at_fd(a0) : (int)a0, (const char *)(uintptr_t)a1, a2);
}

long rattle_native_utime(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct timespec t[2];
    if (!a1) {
        t[0].tv_sec = t[1].tv_sec = 0;
        t[0].tv_nsec = t[1].tv_nsec = UTIME_NOW;
    } else {
        // Linux struct utimbuf: actime, modtime — both time_t (8 bytes on x86-64).
        int64_t times[2];
        memcpy(times, (const void *)(uintptr_t)a1, sizeof times);
        t[0].tv_sec = times[0]; t[0].tv_nsec = 0;
        t[1].tv_sec = times[1]; t[1].tv_nsec = 0;
    }
    return native_answer(utimensat(AT_FDCWD, (const char *)(uintptr_t)a0, t, 0));
}

long rattle_native_settimeofday(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (!a0) return 0;
    struct timeval t;
    int error = native_sockopt_timeval_from_lx(a0, &t);
    if (error) return -(long)error;
    return native_answer(settimeofday(&t, NULL));
}

// -------------------------------------------------------------------------------------
// Phase 3I: Signals — rt_sigaction, rt_sigprocmask.
// -------------------------------------------------------------------------------------

// signal_to_lx: Darwin signal number → Linux signal number.
static int native_signal_to_lx(int s) {
    for (int l = 1; l < 32; l++) {
        if (native_signal_from_lx(l) == s) return l;
    }
    return 0;
}

static uint64_t native_sigset_to_lx(const sigset_t *set) {
    uint64_t out = 0;
    for (int d = 1; d < NSIG; d++) {
        int l = native_signal_to_lx(d);
        if (l && sigismember(set, d) == 1) out |= 1ull << (l - 1);
    }
    return out;
}

long rattle_native_rt_sigaction(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a3 != 8) return -(long)LN_EINVAL;
    int l = (int)a0, d = (l > 0 && l < 32) ? native_signal_from_lx(l) : 0;
    if (!d) return (l > 0 && l <= 64) ? -(long)LN_EINVAL : -(long)LN_EINVAL;
    struct sigaction fresh, old;
    if (a1) {
        uint64_t action[4];
        memcpy(action, (const void *)(uintptr_t)a1, sizeof action);
        if (d == SIGKILL || d == SIGSTOP) return -(long)LN_EINVAL;
        if (action[0] > 1) return -(long)LN_EINVAL; // Only SIG_DFL (0) and SIG_IGN (1).
        memset(&fresh, 0, sizeof fresh);
        fresh.sa_handler = action[0] ? SIG_IGN : SIG_DFL;
        fresh.sa_mask = native_sigset_from_lx(action[3]);
    }
    if (sigaction(d, a1 ? &fresh : NULL, &old) < 0) return native_fail();
    if (a2) {
        uint64_t action[4] = {(uint64_t)(uintptr_t)old.sa_handler, 0, 0,
                              native_sigset_to_lx(&old.sa_mask)};
        memcpy((void *)(uintptr_t)a2, action, sizeof action);
    }
    return 0;
}

// Whether memory is readable. Used by rt_sigprocmask to tell EFAULT from EINVAL.
static int native_is_readable(const void *start, size_t size) {
    mach_vm_address_t at = (mach_vm_address_t)(uintptr_t)start;
    mach_vm_address_t end = at + (size ? size : 1);
    while (at < end) {
        mach_vm_address_t region = at;
        mach_vm_size_t region_size = 0;
        vm_region_basic_info_data_64_t info;
        mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
        mach_port_t object = MACH_PORT_NULL;
        kern_return_t result = mach_vm_region(mach_task_self(), &region, &region_size,
                                              VM_REGION_BASIC_INFO_64, (vm_region_info_t)&info,
                                              &count, &object);
        if (result != KERN_SUCCESS || region > at || !(info.protection & VM_PROT_READ)) return 0;
        at = region + region_size;
    }
    return 1;
}

long rattle_native_rt_sigprocmask(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a3 != 8) return -(long)LN_EINVAL;
    sigset_t fresh, old;
    int how = 0;
    if (a1) {
        if (!native_is_readable((const void *)(uintptr_t)a1, 8)) return -(long)LN_EFAULT;
        uint64_t l;
        memcpy(&l, (const void *)(uintptr_t)a1, 8);
        fresh = native_sigset_from_lx(l);
        switch ((int)a0) {
        case 0: how = SIG_BLOCK; break;
        case 1: how = SIG_UNBLOCK; break;
        case 2: how = SIG_SETMASK; break;
        default: return -(long)LN_EINVAL;
        }
    }
    int error = pthread_sigmask(how, a1 ? &fresh : NULL, &old);
    if (error) return -(long)rattle_linux_errno(error);
    if (a2) {
        uint64_t l = native_sigset_to_lx(&old);
        memcpy((void *)(uintptr_t)a2, &l, 8);
    }
    return 0;
}

// -------------------------------------------------------------------------------------
// Phase 3J: Process/system — sysinfo, getrandom, prctl, prlimit64, getpriority,
//           setpriority, sethostname, sched_*, exit.
// -------------------------------------------------------------------------------------

// Linux x86-64 struct sysinfo (112 bytes).
struct native_lx_sysinfo {
    int64_t  uptime;
    uint64_t loads[3];
    uint64_t total_memory, free_memory, shared_memory, buffer_memory, total_swap, free_swap;
    uint16_t processes, padding[3];
    uint64_t total_high, free_high;
    uint32_t unit;
    uint32_t padding2;
};

_Static_assert(sizeof(struct native_lx_sysinfo) == 112, "x86-64 struct sysinfo");

static size_t native_page_bytes(void) {
    static size_t bytes;
    if (!bytes) bytes = (size_t)getpagesize();
    return bytes;
}

long rattle_native_sysinfo(long a0, long a1, long a2, long a3, long a4, long a5) {
    struct native_lx_sysinfo s;
    memset(&s, 0, sizeof s);
    struct timeval boot;
    size_t size = sizeof boot;
    int mib[2] = {CTL_KERN, KERN_BOOTTIME};
    if (sysctl(mib, 2, &boot, &size, NULL, 0) == 0) s.uptime = time(NULL) - boot.tv_sec;
    double loads[3];
    if (getloadavg(loads, 3) == 3) {
        for (int i = 0; i < 3; i++) s.loads[i] = (uint64_t)(loads[i] * 65536.0);
    }
    uint64_t memory = 0;
    size = sizeof memory;
    sysctlbyname("hw.memsize", &memory, &size, NULL, 0);
    s.total_memory = memory;
    vm_statistics64_data_t vm;
    mach_msg_type_number_t count = HOST_VM_INFO64_COUNT;
    if (host_statistics64(mach_host_self(), HOST_VM_INFO64, (host_info64_t)&vm, &count) == KERN_SUCCESS)
        s.free_memory = (uint64_t)vm.free_count * native_page_bytes();
    struct xsw_usage swap;
    size = sizeof swap;
    if (sysctlbyname("vm.swapusage", &swap, &size, NULL, 0) == 0) {
        s.total_swap = swap.xsu_total;
        s.free_swap  = swap.xsu_avail;
    }
    s.processes = 1;
    s.unit = 1;
    memcpy((void *)(uintptr_t)a0, &s, sizeof s);
    return 0;
}

long rattle_native_getrandom(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((unsigned)a2 & ~7u) return -(long)LN_EINVAL;
    unsigned char *buffer = (unsigned char *)(uintptr_t)a0;
    size_t requested = (size_t)a1;
    if (requested > 0x1ffffff) requested = 0x1ffffff;
    for (size_t done = 0; done < requested;) {
        size_t chunk = requested - done < 256 ? requested - done : 256;
        if (getentropy(buffer + done, chunk) < 0) return done ? (long)done : native_fail();
        done += chunk;
    }
    return (long)requested;
}

long rattle_native_prctl(long a0, long a1, long a2, long a3, long a4, long a5) {
    switch ((int)a0) {
    case 15: { // PR_SET_NAME
        char name[16];
        strncpy(name, (const char *)(uintptr_t)a1, 15);
        name[15] = 0;
        int error = pthread_setname_np(name);
        return error ? -(long)rattle_linux_errno(error) : 0;
    }
    case 16: { // PR_GET_NAME
        char name[16] = {0};
        int error = pthread_getname_np(pthread_self(), name, sizeof name);
        if (error) return -(long)rattle_linux_errno(error);
        memcpy((void *)(uintptr_t)a1, name, sizeof name);
        return 0;
    }
    case 3: return 1; // PR_GET_DUMPABLE: Darwin lets a process's owner debug it.
    default: return -(long)LN_EINVAL;
    }
}

// Linux resource number → Darwin resource number.
static int native_resource_from_lx(int r) {
    switch (r) {
    case 0: return RLIMIT_CPU;
    case 1: return RLIMIT_FSIZE;
    case 2: return RLIMIT_DATA;
    case 3: return RLIMIT_STACK;
    case 4: return RLIMIT_CORE;
    case 5: return RLIMIT_RSS;
    case 6: return RLIMIT_NPROC;
    case 7: return RLIMIT_NOFILE;
    case 8: return RLIMIT_MEMLOCK;
    case 9: return RLIMIT_AS;
    default: return -1;
    }
}

static uint64_t native_limit_to_lx(rlim_t d) { return d >= RLIM_INFINITY ? ~0ull : (uint64_t)d; }
static rlim_t native_limit_from_lx(uint64_t l) { return l >= RLIM_INFINITY ? RLIM_INFINITY : (rlim_t)l; }

static long native_limits(int resource, long new_limit, long old_limit) {
    int d = native_resource_from_lx(resource);
    if (d < 0) {
        if (resource >= 10 && resource <= 15) return -(long)LN_EINVAL;
        return -(long)LN_EINVAL;
    }
    struct rlimit old;
    if (getrlimit(d, &old) < 0) return native_fail();
    if (new_limit) {
        uint64_t l[2];
        memcpy(l, (const void *)(uintptr_t)new_limit, sizeof l);
        if (l[0] > l[1]) return -(long)LN_EINVAL;
        struct rlimit fresh = {native_limit_from_lx(l[0]), native_limit_from_lx(l[1])};
        if (setrlimit(d, &fresh) < 0) return native_fail();
    }
    if (old_limit) {
        uint64_t l[2] = {native_limit_to_lx(old.rlim_cur), native_limit_to_lx(old.rlim_max)};
        memcpy((void *)(uintptr_t)old_limit, l, sizeof l);
    }
    return 0;
}

long rattle_native_prlimit64(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a0 != 0 && (int)a0 != getpid()) return -(long)LN_EPERM;
    return native_limits((int)a1, a2, a3);
}

long rattle_native_getpriority(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((unsigned)a0 > 2) return -(long)LN_EINVAL;
    errno = 0;
    int nice = getpriority((int)a0, (id_t)(unsigned)a1);
    if (nice == -1 && errno) return native_fail();
    return 20 - nice;
}

long rattle_native_setpriority(long a0, long a1, long a2, long a3, long a4, long a5) {
    if ((unsigned)a0 > 2) return -(long)LN_EINVAL;
    return native_answer(setpriority((int)a0, (id_t)(unsigned)a1, (int)a2));
}

long rattle_native_sethostname(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a1 < 0 || a1 > 64) return -(long)LN_EINVAL;
    return native_answer(sethostname((const char *)(uintptr_t)a0, (int)a1));
}

static int native_active_cpus(void) {
    int count = 0;
    size_t size = sizeof count;
    if (sysctlbyname("hw.activecpu", &count, &size, NULL, 0) < 0 || count < 1) count = 1;
    return count;
}

long rattle_native_sched_getaffinity(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a0 != 0 && (int)a0 != getpid()) return -(long)LN_ESRCH;
    int cpus = native_active_cpus();
    size_t bytes = (size_t)((cpus + 63) / 64) * 8, sz = (size_t)a1;
    if (sz < bytes || (sz & 7)) return -(long)LN_EINVAL;
    unsigned char *mask = (unsigned char *)(uintptr_t)a2;
    memset(mask, 0, bytes);
    for (int i = 0; i < cpus; i++) mask[i / 8] |= (unsigned char)(1 << (i % 8));
    return (long)bytes;
}

long rattle_native_sched_getscheduler(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a0 < 0) return -(long)LN_EINVAL;
    return a0 == 0 || (int)a0 == getpid() || kill((int)a0, 0) == 0 ? 0 : -(long)LN_ESRCH;
}

long rattle_native_sched_getparam(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (a0 < 0 || !a1) return -(long)LN_EINVAL;
    memset((void *)(uintptr_t)a1, 0, 4);
    return 0;
}

long rattle_native_sched_get_priority_max(long a0, long a1, long a2, long a3, long a4, long a5) {
    switch ((int)a0) {
    case 0: case 3: case 5: return 0;   // OTHER, BATCH, IDLE
    case 1: case 2:         return 99;  // FIFO, RR
    default: return -(long)LN_EINVAL;
    }
}

long rattle_native_sched_get_priority_min(long a0, long a1, long a2, long a3, long a4, long a5) {
    switch ((int)a0) {
    case 0: case 3: case 5: return 0;
    case 1: case 2:         return 1;
    default: return -(long)LN_EINVAL;
    }
}

long rattle_native_exit(long a0, long a1, long a2, long a3, long a4, long a5) {
    if (pthread_main_np()) _exit((int)a0 & 0xff);
    pthread_exit(NULL);
    // unreachable
    return 0;
}
