// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
//
// Native macOS system call wrappers. Each has the same six-argument signature as the shim's
// handlers and returns >= 0 or minus a Linux errno.
//
// Unlike the shim (rattle_linux_call), there is no dispatch table: each call is a named C
// function that the linker resolves directly. The routine in native_routines.rt emits
// `bl _rattle_native_read` instead of loading a Linux syscall number into x6 and calling
// the dispatcher.

#ifndef RATTLE_DARWIN_NATIVE_CALLS_H
#define RATTLE_DARWIN_NATIVE_CALLS_H

// API version: bump the minor for additive changes, the major for breaking changes.
#define RATTLE_NATIVE_API_VERSION_MAJOR 1
#define RATTLE_NATIVE_API_VERSION_MINOR 0

#ifdef __cplusplus
extern "C" {
#endif

// The common signature: six longs in, one long out (>= 0 or minus Linux errno).
#define RATTLE_NATIVE_ARGS long a0, long a1, long a2, long a3, long a4, long a5

// --- Tier 1: I/O ---
long rattle_native_read(RATTLE_NATIVE_ARGS);
long rattle_native_write(RATTLE_NATIVE_ARGS);
long rattle_native_close(RATTLE_NATIVE_ARGS);
long rattle_native_fsync(RATTLE_NATIVE_ARGS);
long rattle_native_fdatasync(RATTLE_NATIVE_ARGS);
long rattle_native_sync(RATTLE_NATIVE_ARGS);
long rattle_native_dup(RATTLE_NATIVE_ARGS);
long rattle_native_dup2(RATTLE_NATIVE_ARGS);
long rattle_native_pipe(RATTLE_NATIVE_ARGS);
long rattle_native_lseek(RATTLE_NATIVE_ARGS);
long rattle_native_pread64(RATTLE_NATIVE_ARGS);
long rattle_native_pwrite64(RATTLE_NATIVE_ARGS);
long rattle_native_readv(RATTLE_NATIVE_ARGS);
long rattle_native_writev(RATTLE_NATIVE_ARGS);
long rattle_native_flock(RATTLE_NATIVE_ARGS);

// --- Tier 1: Process identity ---
long rattle_native_getpid(RATTLE_NATIVE_ARGS);
long rattle_native_getuid(RATTLE_NATIVE_ARGS);
long rattle_native_geteuid(RATTLE_NATIVE_ARGS);
long rattle_native_getgid(RATTLE_NATIVE_ARGS);
long rattle_native_getegid(RATTLE_NATIVE_ARGS);
long rattle_native_getppid(RATTLE_NATIVE_ARGS);
long rattle_native_getpgrp(RATTLE_NATIVE_ARGS);
long rattle_native_setsid(RATTLE_NATIVE_ARGS);
long rattle_native_getpgid(RATTLE_NATIVE_ARGS);
long rattle_native_getsid(RATTLE_NATIVE_ARGS);
long rattle_native_getgroups(RATTLE_NATIVE_ARGS);
long rattle_native_gettid(RATTLE_NATIVE_ARGS);
long rattle_native_getresuid(RATTLE_NATIVE_ARGS);
long rattle_native_getresgid(RATTLE_NATIVE_ARGS);

// --- Tier 1: Filesystem navigation ---
long rattle_native_chdir(RATTLE_NATIVE_ARGS);
long rattle_native_fchdir(RATTLE_NATIVE_ARGS);
long rattle_native_getcwd(RATTLE_NATIVE_ARGS);
long rattle_native_umask(RATTLE_NATIVE_ARGS);

// --- Tier 1: Timing ---
long rattle_native_nanosleep(RATTLE_NATIVE_ARGS);
long rattle_native_sched_yield(RATTLE_NATIVE_ARGS);

// --- Tier 1: Resources ---
long rattle_native_getrlimit(RATTLE_NATIVE_ARGS);
long rattle_native_getrusage(RATTLE_NATIVE_ARGS);

// --- Tier 1: System ---
long rattle_native_uname(RATTLE_NATIVE_ARGS);
long rattle_native_exit_group(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File open ---
long rattle_native_open(RATTLE_NATIVE_ARGS);
long rattle_native_openat(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File rename ---
long rattle_native_rename(RATTLE_NATIVE_ARGS);
long rattle_native_renameat(RATTLE_NATIVE_ARGS);
long rattle_native_renameat2(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File deletion ---
long rattle_native_unlink(RATTLE_NATIVE_ARGS);
long rattle_native_unlinkat(RATTLE_NATIVE_ARGS);

// --- Tier 2A: Directory operations ---
long rattle_native_mkdir(RATTLE_NATIVE_ARGS);
long rattle_native_mkdirat(RATTLE_NATIVE_ARGS);
long rattle_native_rmdir(RATTLE_NATIVE_ARGS);

// --- Tier 2A: Hard links ---
long rattle_native_link(RATTLE_NATIVE_ARGS);
long rattle_native_linkat(RATTLE_NATIVE_ARGS);

// --- Tier 2A: Symbolic links ---
long rattle_native_symlink(RATTLE_NATIVE_ARGS);
long rattle_native_symlinkat(RATTLE_NATIVE_ARGS);
long rattle_native_readlink(RATTLE_NATIVE_ARGS);
long rattle_native_readlinkat(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File permissions ---
long rattle_native_chmod(RATTLE_NATIVE_ARGS);
long rattle_native_fchmod(RATTLE_NATIVE_ARGS);
long rattle_native_fchmodat(RATTLE_NATIVE_ARGS);
long rattle_native_fchmodat2(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File ownership ---
long rattle_native_chown(RATTLE_NATIVE_ARGS);
long rattle_native_fchown(RATTLE_NATIVE_ARGS);
long rattle_native_lchown(RATTLE_NATIVE_ARGS);
long rattle_native_fchownat(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File truncation ---
long rattle_native_truncate(RATTLE_NATIVE_ARGS);
long rattle_native_ftruncate(RATTLE_NATIVE_ARGS);

// --- Tier 2A: File access ---
long rattle_native_access(RATTLE_NATIVE_ARGS);
long rattle_native_faccessat(RATTLE_NATIVE_ARGS);
long rattle_native_faccessat2(RATTLE_NATIVE_ARGS);

// --- Tier 2B: Extended attributes ---
long rattle_native_getxattr(RATTLE_NATIVE_ARGS);
long rattle_native_lgetxattr(RATTLE_NATIVE_ARGS);
long rattle_native_fgetxattr(RATTLE_NATIVE_ARGS);
long rattle_native_setxattr(RATTLE_NATIVE_ARGS);
long rattle_native_lsetxattr(RATTLE_NATIVE_ARGS);
long rattle_native_fsetxattr(RATTLE_NATIVE_ARGS);
long rattle_native_listxattr(RATTLE_NATIVE_ARGS);
long rattle_native_llistxattr(RATTLE_NATIVE_ARGS);
long rattle_native_flistxattr(RATTLE_NATIVE_ARGS);
long rattle_native_removexattr(RATTLE_NATIVE_ARGS);
long rattle_native_lremovexattr(RATTLE_NATIVE_ARGS);
long rattle_native_fremovexattr(RATTLE_NATIVE_ARGS);

// --- Tier 2D: Timing ---
long rattle_native_clock_gettime(RATTLE_NATIVE_ARGS);
long rattle_native_clock_getres(RATTLE_NATIVE_ARGS);
long rattle_native_clock_settime(RATTLE_NATIVE_ARGS);
long rattle_native_clock_nanosleep(RATTLE_NATIVE_ARGS);
long rattle_native_gettimeofday(RATTLE_NATIVE_ARGS);
long rattle_native_time(RATTLE_NATIVE_ARGS);
long rattle_native_times(RATTLE_NATIVE_ARGS);

// --- Tier 2F: Misc ---
long rattle_native_dup3(RATTLE_NATIVE_ARGS);
long rattle_native_syncfs(RATTLE_NATIVE_ARGS);
long rattle_native_chroot(RATTLE_NATIVE_ARGS);

// --- Tier 2E: Polling ---
long rattle_native_poll(RATTLE_NATIVE_ARGS);
long rattle_native_ppoll(RATTLE_NATIVE_ARGS);
long rattle_native_select(RATTLE_NATIVE_ARGS);
long rattle_native_pselect6(RATTLE_NATIVE_ARGS);

// --- Tier 2C: Network ---
long rattle_native_socket(RATTLE_NATIVE_ARGS);
long rattle_native_socketpair(RATTLE_NATIVE_ARGS);
long rattle_native_bind(RATTLE_NATIVE_ARGS);
long rattle_native_connect(RATTLE_NATIVE_ARGS);
long rattle_native_listen(RATTLE_NATIVE_ARGS);
long rattle_native_accept(RATTLE_NATIVE_ARGS);
long rattle_native_accept4(RATTLE_NATIVE_ARGS);
long rattle_native_shutdown(RATTLE_NATIVE_ARGS);
long rattle_native_getsockname(RATTLE_NATIVE_ARGS);
long rattle_native_getpeername(RATTLE_NATIVE_ARGS);
long rattle_native_sendto(RATTLE_NATIVE_ARGS);
long rattle_native_recvfrom(RATTLE_NATIVE_ARGS);
long rattle_native_sendmsg(RATTLE_NATIVE_ARGS);
long rattle_native_recvmsg(RATTLE_NATIVE_ARGS);

// --- Phase 3A: stat struct repacking ---
long rattle_native_stat(RATTLE_NATIVE_ARGS);
long rattle_native_lstat(RATTLE_NATIVE_ARGS);
long rattle_native_fstat(RATTLE_NATIVE_ARGS);
long rattle_native_newfstatat(RATTLE_NATIVE_ARGS);
long rattle_native_statfs(RATTLE_NATIVE_ARGS);
long rattle_native_fstatfs(RATTLE_NATIVE_ARGS);

// --- Phase 3B: fcntl ---
long rattle_native_fcntl(RATTLE_NATIVE_ARGS);

// --- Phase 3C: ioctl + pipe2 ---
long rattle_native_ioctl(RATTLE_NATIVE_ARGS);
long rattle_native_pipe2(RATTLE_NATIVE_ARGS);

// --- Phase 3D: setsockopt / getsockopt ---
long rattle_native_setsockopt(RATTLE_NATIVE_ARGS);
long rattle_native_getsockopt(RATTLE_NATIVE_ARGS);

// --- Phase 3E: getdents64 ---
long rattle_native_getdents64(RATTLE_NATIVE_ARGS);

// --- Phase 3F: Vectored I/O with offset ---
long rattle_native_preadv(RATTLE_NATIVE_ARGS);
long rattle_native_pwritev(RATTLE_NATIVE_ARGS);
long rattle_native_preadv2(RATTLE_NATIVE_ARGS);
long rattle_native_pwritev2(RATTLE_NATIVE_ARGS);

// --- Phase 3G: File operations ---
long rattle_native_openat2(RATTLE_NATIVE_ARGS);
long rattle_native_close_range(RATTLE_NATIVE_ARGS);
long rattle_native_sendfile(RATTLE_NATIVE_ARGS);
long rattle_native_copy_file_range(RATTLE_NATIVE_ARGS);
long rattle_native_fallocate(RATTLE_NATIVE_ARGS);
long rattle_native_mknod(RATTLE_NATIVE_ARGS);
long rattle_native_mknodat(RATTLE_NATIVE_ARGS);
long rattle_native_fadvise64(RATTLE_NATIVE_ARGS);
long rattle_native_readahead(RATTLE_NATIVE_ARGS);

// --- Phase 3H: Time setting ---
long rattle_native_utimensat(RATTLE_NATIVE_ARGS);
long rattle_native_utimes(RATTLE_NATIVE_ARGS);
long rattle_native_futimesat(RATTLE_NATIVE_ARGS);
long rattle_native_utime(RATTLE_NATIVE_ARGS);
long rattle_native_settimeofday(RATTLE_NATIVE_ARGS);

// --- Phase 3I: Signals ---
long rattle_native_rt_sigaction(RATTLE_NATIVE_ARGS);
long rattle_native_rt_sigprocmask(RATTLE_NATIVE_ARGS);

// --- Phase 3J: Process / system ---
long rattle_native_sysinfo(RATTLE_NATIVE_ARGS);
long rattle_native_getrandom(RATTLE_NATIVE_ARGS);
long rattle_native_prctl(RATTLE_NATIVE_ARGS);
long rattle_native_prlimit64(RATTLE_NATIVE_ARGS);
long rattle_native_getpriority(RATTLE_NATIVE_ARGS);
long rattle_native_setpriority(RATTLE_NATIVE_ARGS);
long rattle_native_sethostname(RATTLE_NATIVE_ARGS);
long rattle_native_sched_getaffinity(RATTLE_NATIVE_ARGS);
long rattle_native_sched_getscheduler(RATTLE_NATIVE_ARGS);
long rattle_native_sched_getparam(RATTLE_NATIVE_ARGS);
long rattle_native_sched_get_priority_max(RATTLE_NATIVE_ARGS);
long rattle_native_sched_get_priority_min(RATTLE_NATIVE_ARGS);
long rattle_native_exit(RATTLE_NATIVE_ARGS);

#ifdef __cplusplus
}
#endif

#endif
