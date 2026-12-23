// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// A Linux x86-64 personality over libSystem. See shim.h for the entry points.
//
// THE SYSTEM CALLS THAT RATTLE MAKES
//
// Found with `grep system_call`, `SYS_` and `linux::call` over library/ and
// compiler/backend/runtime/src (December 2026):
//
//  - std declares 293 `#[system_call]` wrappers in library/std/src/os/linux.rt (generated from
//    logic/linux/signatures) and 24 in library/std/src/intrinsics.rt, 301 names in all. Their
//    Linux numbers are the table in compiler/backend/runtime/src/calls.rt: 301 names on 212
//    numbers. tests/run.sh checks that the shim knows each of them.
//  - core (library/third_party/rust/core/src/panicking.rt) declares `report`, which the runtime
//    makes as pwritev2(2, iov, 1, -1, 0, 0) (runtime/src/report.rt).
//  - os, heap and global make no system call. They use the runtime's routines (map, unmap,
//    remap, wait, wake, spawn) through intrinsics.
//  - The runtime itself (runtime/src/linux.rt) makes mmap 9, munmap 11, rt_sigaction 13,
//    rt_sigprocmask 14, sched_yield 24, mremap 25, madvise 28, clone 56, exit 60, getrlimit 97,
//    sysinfo 99, futex 202, clock_gettime 228, exit_group 231 and pwritev2 328.
//
// Of those, std's own modules (fs, io, net, thread, time, env, process, signal, os/fd, os/unix)
// and third_party/rust/std call these wrappers; the rest are only there for a program to call:
//   accept accept4 access bind chdir chmod chown clock_gettime close connect copy_file_range
//   exit_group fchmod fchown fcntl_dupfd_cloexec fdatasync flock fstat fsync ftruncate getcwd
//   getdents64 getpeername getpid getrandom getsockname getsockopt_{broadcast,error,
//   ip_multicast_loop,ip_multicast_ttl,ip_ttl,ipv6_multicast_loop,nodelay,rcvtimeo,sndtimeo}
//   getuid ioctl_fionbio ioctl_tcgets lchown linkat listen lseek lstat mkdir mkdirat nanosleep
//   newfstatat open openat pipe2 poll pread64 preadv preadv2 pwrite64 pwritev pwritev2 read
//   readlink readv recvfrom recvfrom_no_address recvmsg renameat2 rmdir rt_sigprocmask_block
//   sched_getaffinity sendmsg sendto setsockopt_{broadcast,ip_add_membership,
//   ip_drop_membership,ip_multicast_loop,ip_multicast_ttl,ip_ttl,ipv6_add_membership,
//   ipv6_drop_membership,ipv6_multicast_loop,nodelay,rcvtimeo,reuseaddr,sndtimeo} shutdown
//   signalfd4 socket socketpair splice statx symlink truncate unlinkat utimensat write writev
//
// HOW EACH NUMBER IS ANSWERED (E = emulated with Linux semantics, P = partly, with the
// refused requests logged, N = always ENOSYS, logged)
//
//  Files       E read write open openat close lseek pread64 pwrite64 readv writev preadv pwritev
//              P preadv2 pwritev2 (flags: only HIPRI, DSYNC, SYNC)  E dup dup2 dup3
//              P close_range (only CLOSE_RANGE_CLOEXEC)  P openat2 (resolve: BENEATH,
//              NO_SYMLINKS, NO_MAGICLINKS)  E sendfile copy_file_range (by read and write)
//              N splice tee
//  Status      E stat fstat lstat newfstatat (x86-64 `struct stat`, 144 bytes)  N statx (std
//              falls back on ENOSYS)  E statfs fstatfs  E access faccessat faccessat2
//              E readlink readlinkat getcwd
//  Names       E rename renameat renameat2 (NOREPLACE, EXCHANGE) unlink unlinkat mkdir mkdirat
//              rmdir link linkat symlink symlinkat mknod mknodat truncate ftruncate
//              P fallocate (mode 0)  E chmod fchmod fchmodat fchmodat2 chown fchown lchown
//              fchownat utime utimes futimesat utimensat chdir fchdir chroot umask
//  Directories E getdents64 (__getdirentries64, repacked as linux_dirent64)  N getdents
//  Sync        E fsync fdatasync sync syncfs  E fadvise64 readahead (advice only)
//              N sync_file_range
//  Attributes  E getxattr lgetxattr fgetxattr setxattr lsetxattr fsetxattr listxattr
//              llistxattr flistxattr removexattr lremovexattr fremovexattr
//              N getxattrat setxattrat listxattrat removexattrat file_getattr file_setattr
//              name_to_handle_at cachestat
//  Control     P fcntl (DUPFD, DUPFD_CLOEXEC, GETFD, SETFD, GETFL, SETFL, GETLK, SETLK,
//              SETLKW, OFD_*, GETOWN, SETOWN)  E flock  P ioctl (TCGETS, TIOCGWINSZ,
//              FIONREAD, TIOCOUTQ, FIONBIO)  E pipe pipe2 poll ppoll select pselect6
//  Memory      N mmap munmap madvise mremap: no Rattle program on macOS makes them here. std
//              has none, and the runtime maps its pages and stacks with mmap in threads.c
//              (P5.2 removed these handlers).
//  Waiting     N futex: std has none, and the runtime waits and wakes with __ulock in threads.c
//              (P5.2 removed the handler)  E sched_yield
//              E nanosleep clock_nanosleep
//  Clocks      E clock_gettime clock_getres (REALTIME, MONOTONIC, PROCESS_CPUTIME_ID,
//              THREAD_CPUTIME_ID, MONOTONIC_RAW, REALTIME_COARSE, MONOTONIC_COARSE, BOOTTIME)
//              E gettimeofday time times getrusage  E settimeofday clock_settime (need root)
//              N adjtimex clock_adjtime
//  Identity    E getuid geteuid getgid getegid getresuid getresgid getgroups getpid gettid
//              getppid getpgrp getpgid getsid setsid getpriority setpriority uname sethostname
//              N setdomainname capget capset
//  Scheduling  E sched_getaffinity (hw.activecpu) sched_getparam sched_getscheduler
//              sched_get_priority_max sched_get_priority_min  N sched_getattr
//              sched_rr_get_interval getcpu ioprio_get
//  Limits      E getrlimit prlimit64 (own process) sysinfo
//  Random      E getrandom (getentropy, 256 bytes at a time)
//  Signals     P rt_sigaction (SIG_DFL and SIG_IGN only)  E rt_sigprocmask  N signalfd4 (std::signal
//              uses sys/macos/signals.rt, a kqueue, instead)
//  Process     E exit_group  P exit (pthread_exit)  P prctl (SET_NAME, GET_NAME,
//              GET_DUMPABLE)  N clone (threads come from P3.8's pthread spawn)
//  Sockets     E socket socketpair bind connect listen accept accept4 shutdown getsockname
//              getpeername sendto recvfrom sendmsg recvmsg (SCM_RIGHTS only)  P setsockopt
//              getsockopt (the options in sockopts[] below; others ENOPROTOOPT)
//              AF_UNIX (no abstract names), AF_INET, AF_INET6 only.
//  Linux-only  N epoll_create epoll_create1 epoll_ctl epoll_wait epoll_pwait epoll_pwait2
//              inotify_init inotify_init1 inotify_add_watch inotify_rm_watch eventfd eventfd2
//              timerfd_create timerfd_settime timerfd_gettime memfd_create pidfd_open
//              landlock_* keyctl kcmp syslog quotactl quotactl_fd lsm_get_self_attr
//              lsm_list_modules statmount listmount semop semtimedop semctl msgget msgsnd
//              msgrcv msgctl mq_open mq_unlink mq_timedsend mq_timedreceive mq_getsetattr
//
// CONVENTIONS
//
// Every handler takes six longs in Linux's order and returns >= 0 or minus a Linux errno. An
// argument that Linux reads as a u32 or int is cast here, so a dirty upper half doesn't matter.
// A pointer that the shim itself reads or writes, such as a `struct stat`, must be valid: a bad
// one faults instead of giving EFAULT.

#define _DARWIN_C_SOURCE 1

#include "shim.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/param.h>
#include <sys/random.h>
#include <sys/resource.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <sys/times.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <sys/un.h>
#include <sys/utsname.h>
#include <sys/xattr.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

// Private libSystem calls, which Rust's std and libc++ use too.
extern ssize_t __getdirentries64(int fd, void *buffer, size_t size, off_t *base);
extern int __ulock_wait2(uint32_t operation, void *address, uint64_t value, uint64_t timeout_ns,
                         uint64_t value2);
extern int __ulock_wake(uint32_t operation, void *address, uint64_t wake_value);
extern int fdatasync(int fd);

#define UL_COMPARE_AND_WAIT 1
#define UL_COMPARE_AND_WAIT_SHARED 3
#define ULF_WAKE_ALL 0x100
#define ULF_NO_ERRNO 0x01000000

// ---------------------------------------------------------------------------------------------
// Linux's numbers. Each is Linux x86-64's, so that none can be confused with Darwin's macro.

enum {
    L_EPERM = 1, L_ENOENT = 2, L_ESRCH = 3, L_EINTR = 4, L_EIO = 5, L_ENXIO = 6, L_E2BIG = 7,
    L_ENOEXEC = 8, L_EBADF = 9, L_ECHILD = 10, L_EAGAIN = 11, L_ENOMEM = 12, L_EACCES = 13,
    L_EFAULT = 14, L_ENOTBLK = 15, L_EBUSY = 16, L_EEXIST = 17, L_EXDEV = 18, L_ENODEV = 19,
    L_ENOTDIR = 20, L_EISDIR = 21, L_EINVAL = 22, L_ENFILE = 23, L_EMFILE = 24, L_ENOTTY = 25,
    L_ETXTBSY = 26, L_EFBIG = 27, L_ENOSPC = 28, L_ESPIPE = 29, L_EROFS = 30, L_EMLINK = 31,
    L_EPIPE = 32, L_EDOM = 33, L_ERANGE = 34, L_EDEADLK = 35, L_ENAMETOOLONG = 36,
    L_ENOLCK = 37, L_ENOSYS = 38, L_ENOTEMPTY = 39, L_ELOOP = 40, L_ENOMSG = 42, L_EIDRM = 43,
    L_ENOSTR = 60, L_ENODATA = 61, L_ETIME = 62, L_ENOSR = 63, L_EREMOTE = 66, L_ENOLINK = 67,
    L_EPROTO = 71, L_EMULTIHOP = 72, L_EBADMSG = 74, L_EOVERFLOW = 75, L_EILSEQ = 84,
    L_EUSERS = 87, L_ENOTSOCK = 88, L_EDESTADDRREQ = 89, L_EMSGSIZE = 90, L_EPROTOTYPE = 91,
    L_ENOPROTOOPT = 92, L_EPROTONOSUPPORT = 93, L_ESOCKTNOSUPPORT = 94, L_EOPNOTSUPP = 95,
    L_EPFNOSUPPORT = 96, L_EAFNOSUPPORT = 97, L_EADDRINUSE = 98, L_EADDRNOTAVAIL = 99,
    L_ENETDOWN = 100, L_ENETUNREACH = 101, L_ENETRESET = 102, L_ECONNABORTED = 103,
    L_ECONNRESET = 104, L_ENOBUFS = 105, L_EISCONN = 106, L_ENOTCONN = 107, L_ESHUTDOWN = 108,
    L_ETOOMANYREFS = 109, L_ETIMEDOUT = 110, L_ECONNREFUSED = 111, L_EHOSTDOWN = 112,
    L_EHOSTUNREACH = 113, L_EALREADY = 114, L_EINPROGRESS = 115, L_ESTALE = 116,
    L_EDQUOT = 122, L_ECANCELED = 125, L_EOWNERDEAD = 130, L_ENOTRECOVERABLE = 131,
};

int rattle_linux_errno(int e) {
    switch (e) {
    case 0: return 0;
    case EPERM: return L_EPERM;
    case ENOENT: return L_ENOENT;
    case ESRCH: return L_ESRCH;
    case EINTR: return L_EINTR;
    case EIO: return L_EIO;
    case ENXIO: return L_ENXIO;
    case E2BIG: return L_E2BIG;
    case ENOEXEC: return L_ENOEXEC;
    case EBADF: return L_EBADF;
    case ECHILD: return L_ECHILD;
    case EDEADLK: return L_EDEADLK;
    case ENOMEM: return L_ENOMEM;
    case EACCES: return L_EACCES;
    case EFAULT: return L_EFAULT;
    case ENOTBLK: return L_ENOTBLK;
    case EBUSY: return L_EBUSY;
    case EEXIST: return L_EEXIST;
    case EXDEV: return L_EXDEV;
    case ENODEV: return L_ENODEV;
    case ENOTDIR: return L_ENOTDIR;
    case EISDIR: return L_EISDIR;
    case EINVAL: return L_EINVAL;
    case ENFILE: return L_ENFILE;
    case EMFILE: return L_EMFILE;
    case ENOTTY: return L_ENOTTY;
    case ETXTBSY: return L_ETXTBSY;
    case EFBIG: return L_EFBIG;
    case ENOSPC: return L_ENOSPC;
    case ESPIPE: return L_ESPIPE;
    case EROFS: return L_EROFS;
    case EMLINK: return L_EMLINK;
    case EPIPE: return L_EPIPE;
    case EDOM: return L_EDOM;
    case ERANGE: return L_ERANGE;
    case EAGAIN: return L_EAGAIN;
    case EINPROGRESS: return L_EINPROGRESS;
    case EALREADY: return L_EALREADY;
    case ENOTSOCK: return L_ENOTSOCK;
    case EDESTADDRREQ: return L_EDESTADDRREQ;
    case EMSGSIZE: return L_EMSGSIZE;
    case EPROTOTYPE: return L_EPROTOTYPE;
    case ENOPROTOOPT: return L_ENOPROTOOPT;
    case EPROTONOSUPPORT: return L_EPROTONOSUPPORT;
    case ESOCKTNOSUPPORT: return L_ESOCKTNOSUPPORT;
    case ENOTSUP: return L_EOPNOTSUPP;
    case EOPNOTSUPP: return L_EOPNOTSUPP;
    case EPFNOSUPPORT: return L_EPFNOSUPPORT;
    case EAFNOSUPPORT: return L_EAFNOSUPPORT;
    case EADDRINUSE: return L_EADDRINUSE;
    case EADDRNOTAVAIL: return L_EADDRNOTAVAIL;
    case ENETDOWN: return L_ENETDOWN;
    case ENETUNREACH: return L_ENETUNREACH;
    case ENETRESET: return L_ENETRESET;
    case ECONNABORTED: return L_ECONNABORTED;
    case ECONNRESET: return L_ECONNRESET;
    case ENOBUFS: return L_ENOBUFS;
    case EISCONN: return L_EISCONN;
    case ENOTCONN: return L_ENOTCONN;
    case ESHUTDOWN: return L_ESHUTDOWN;
    case ETOOMANYREFS: return L_ETOOMANYREFS;
    case ETIMEDOUT: return L_ETIMEDOUT;
    case ECONNREFUSED: return L_ECONNREFUSED;
    case ELOOP: return L_ELOOP;
    case ENAMETOOLONG: return L_ENAMETOOLONG;
    case EHOSTDOWN: return L_EHOSTDOWN;
    case EHOSTUNREACH: return L_EHOSTUNREACH;
    case ENOTEMPTY: return L_ENOTEMPTY;
    case EPROCLIM: return L_EAGAIN;
    case EUSERS: return L_EUSERS;
    case EDQUOT: return L_EDQUOT;
    case ESTALE: return L_ESTALE;
    case EREMOTE: return L_EREMOTE;
    case ENOLCK: return L_ENOLCK;
    case ENOSYS: return L_ENOSYS;
    case EOVERFLOW: return L_EOVERFLOW;
    case ECANCELED: return L_ECANCELED;
    case EIDRM: return L_EIDRM;
    case ENOMSG: return L_ENOMSG;
    case EILSEQ: return L_EILSEQ;
    case ENOATTR: return L_ENODATA;  // Linux's xattr calls say ENODATA.
    case EBADMSG: return L_EBADMSG;
    case EMULTIHOP: return L_EMULTIHOP;
    case ENODATA: return L_ENODATA;
    case ENOLINK: return L_ENOLINK;
    case ENOSR: return L_ENOSR;
    case ENOSTR: return L_ENOSTR;
    case EPROTO: return L_EPROTO;
    case ETIME: return L_ETIME;
    case ENOTRECOVERABLE: return L_ENOTRECOVERABLE;
    case EOWNERDEAD: return L_EOWNERDEAD;
    case EBADEXEC: case EBADARCH: case ESHLIBVERS: case EBADMACHO: return L_ENOEXEC;
    case EAUTH: case ENEEDAUTH: return L_EACCES;
    case ENOPOLICY: return L_EPERM;
#ifdef ENOTCAPABLE  /* only in the macOS 26 SDK and later */
    case ENOTCAPABLE: return L_EPERM;
#endif
    case EQFULL: return L_ENOBUFS;
    case EFTYPE: return L_EINVAL;
    default: return L_EIO;  // EBADRPC, ERPCMISMATCH, EPROG*, EPROCUNAVAIL, EPWROFF, EDEVERR
    }
}

// ---------------------------------------------------------------------------------------------
// Helpers.

#define ARGS long a0, long a1, long a2, long a3, long a4, long a5
#define HANDLER(name) static long sys_##name(ARGS)
#define PTR(x) ((void *)(uintptr_t)(x))
#define STR(x) ((const char *)(uintptr_t)(x))
#define INT(x) ((int)(x))
#define UINT(x) ((unsigned)(x))

typedef long (*handler)(ARGS);

static long fail(void) { return -(long)rattle_linux_errno(errno); }

// The answer of a libSystem call that returns -1 and sets errno.
static long answer(long result) { return result < 0 ? fail() : result; }

static int log_level(void) {
    static _Atomic int level = -1;
    int v = level;
    if (__builtin_expect(v >= 0, 1)) return v;
    const char *text = getenv("RATTLE_SHIM_LOG");
    v = text ? atoi(text) : 0;
    level = v;
    return v;
}

static void say(const char *format, ...) __attribute__((format(printf, 1, 2)));

static void say(const char *format, ...) {
    int saved = errno;
    char text[512];
    va_list list;
    va_start(list, format);
    int size = vsnprintf(text, sizeof text, format, list);
    va_end(list);
    if (size > (int)sizeof text - 1) size = sizeof text - 1;
    if (size > 0) {
        ssize_t ignored = write(2, text, (size_t)size);
        (void)ignored;
    }
    errno = saved;
}

static long current_number(void);

// The call can't be made at all.
static long enosys(const char *what) {
    if (log_level() >= 1) {
        long number = current_number();
        const char *name = rattle_linux_call_name(number);
        say("rattle-shim: ENOSYS %s (%ld)%s%s\n", name ? name : "unknown", number,
            what ? ": " : "", what ? what : "");
    }
    return -L_ENOSYS;
}

// The call exists, but the shim can't emulate this request, so it answers what Linux would for
// a request that the kernel doesn't support.
static long refuse(int linux_errno, const char *what) {
    if (log_level() >= 1) {
        long number = current_number();
        const char *name = rattle_linux_call_name(number);
        say("rattle-shim: unsupported %s (%ld): %s -> -%d\n", name ? name : "unknown", number,
            what, linux_errno);
    }
    return -linux_errno;
}

// A directory descriptor: Linux's AT_FDCWD is -100, and Darwin's -2 is no descriptor in Linux.
static int at_fd(long a) {
    int fd = INT(a);
    if (fd == -100) return AT_FDCWD;
    if (fd == AT_FDCWD) return -1;  // EBADF, as on Linux.
    return fd;
}

static size_t page_bytes(void) {
    static size_t bytes;
    if (!bytes) bytes = (size_t)getpagesize();
    return bytes;
}

// Whether `[address, address + size)` is readable memory, so that a call can say EFAULT where
// Linux would.
static int is_readable(const void *start, size_t size) {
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

static uint64_t ns_of(const struct timespec *t) {
    return (uint64_t)t->tv_sec * 1000000000ull + (uint64_t)t->tv_nsec;
}

// Linux's x86-64 `struct timeval` has a long for the microseconds, Darwin's an int.
struct lx_timeval { int64_t seconds, microseconds; };

static int timeval_from_lx(long p, struct timeval *out) {
    struct lx_timeval t;
    memcpy(&t, PTR(p), sizeof t);
    if (t.microseconds < 0 || t.microseconds >= 1000000) return L_EINVAL;
    out->tv_sec = t.seconds;
    out->tv_usec = (suseconds_t)t.microseconds;
    return 0;
}

static void timeval_to_lx(const struct timeval *t, void *out) {
    struct lx_timeval l = {t->tv_sec, t->tv_usec};
    memcpy(out, &l, sizeof l);
}

// Linux's signal numbers, as Darwin numbers them. 0 is one that Darwin lacks: SIGSTKFLT, SIGPWR
// and the real-time ones.
static int signal_from_lx(int s) {
    switch (s) {
    case 1: return SIGHUP;
    case 2: return SIGINT;
    case 3: return SIGQUIT;
    case 4: return SIGILL;
    case 5: return SIGTRAP;
    case 6: return SIGABRT;
    case 7: return SIGBUS;
    case 8: return SIGFPE;
    case 9: return SIGKILL;
    case 10: return SIGUSR1;
    case 11: return SIGSEGV;
    case 12: return SIGUSR2;
    case 13: return SIGPIPE;
    case 14: return SIGALRM;
    case 15: return SIGTERM;
    case 17: return SIGCHLD;
    case 18: return SIGCONT;
    case 19: return SIGSTOP;
    case 20: return SIGTSTP;
    case 21: return SIGTTIN;
    case 22: return SIGTTOU;
    case 23: return SIGURG;
    case 24: return SIGXCPU;
    case 25: return SIGXFSZ;
    case 26: return SIGVTALRM;
    case 27: return SIGPROF;
    case 28: return SIGWINCH;
    case 29: return SIGIO;
    case 31: return SIGSYS;
    default: return 0;
    }
}

static int signal_to_lx(int s) {
    for (int l = 1; l < 32; l++) {
        if (signal_from_lx(l) == s) return l;
    }
    return 0;
}

static sigset_t sigset_from_lx(uint64_t set) {
    sigset_t out;
    sigemptyset(&out);
    for (int l = 1; l <= 64; l++) {
        int d = l < 32 ? signal_from_lx(l) : 0;
        if ((set >> (l - 1)) & 1 && d) sigaddset(&out, d);
    }
    return out;
}

static uint64_t sigset_to_lx(const sigset_t *set) {
    uint64_t out = 0;
    for (int d = 1; d < NSIG; d++) {
        int l = signal_to_lx(d);
        if (l && sigismember(set, d) == 1) out |= 1ull << (l - 1);
    }
    return out;
}

// ---------------------------------------------------------------------------------------------
// Opening files.

enum {
    LO_ACCMODE = 03, LO_CREAT = 0100, LO_EXCL = 0200, LO_NOCTTY = 0400, LO_TRUNC = 01000,
    LO_APPEND = 02000, LO_NONBLOCK = 04000, LO_DSYNC = 010000, LO_ASYNC = 020000,
    LO_DIRECT = 040000, LO_LARGEFILE = 0100000, LO_DIRECTORY = 0200000, LO_NOFOLLOW = 0400000,
    LO_NOATIME = 01000000, LO_CLOEXEC = 02000000, LO_SYNC_BIT = 04000000, LO_PATH = 010000000,
    LO_TMPFILE_BIT = 020000000,
};

// Darwin's flags for Linux's, or -1 with *error set.
static int open_flags_from_lx(unsigned l, int *error) {
    if (l & LO_TMPFILE_BIT) {
        *error = L_EOPNOTSUPP;
        return -1;
    }
    int d = (int)(l & LO_ACCMODE);
    if ((l & LO_ACCMODE) == 3) d = O_RDWR;  // Linux's 3 asks for ioctl access only.
    if (l & LO_CREAT) d |= O_CREAT;
    if (l & LO_EXCL) d |= O_EXCL;
    if (l & LO_NOCTTY) d |= O_NOCTTY;
    if (l & LO_TRUNC) d |= O_TRUNC;
    if (l & LO_APPEND) d |= O_APPEND;
    if (l & LO_NONBLOCK) d |= O_NONBLOCK;
    if (l & LO_SYNC_BIT) d |= O_SYNC;
    else if (l & LO_DSYNC) d |= O_DSYNC;
    if (l & LO_ASYNC) d |= O_ASYNC;
    if (l & LO_DIRECTORY) d |= O_DIRECTORY;
    if (l & LO_NOFOLLOW) d |= O_NOFOLLOW;
    if (l & LO_CLOEXEC) d |= O_CLOEXEC;
    if (l & LO_PATH) {
        // A descriptor only for naming the file. Darwin has none, so it opens it for reading,
        // and a link itself if Linux would.
        d &= O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
        if (d & O_NOFOLLOW && !(d & O_DIRECTORY)) d = (d & ~O_NOFOLLOW) | O_SYMLINK;
    }
    return d;
}

static int open_flags_to_lx(int d) {
    int l = d & O_ACCMODE;
    if (d & O_APPEND) l |= LO_APPEND;
    if (d & O_NONBLOCK) l |= LO_NONBLOCK;
    if (d & O_ASYNC) l |= LO_ASYNC;
    if (d & O_SYNC) l |= LO_SYNC_BIT | LO_DSYNC;
    else if (d & O_DSYNC) l |= LO_DSYNC;
    return l | LO_LARGEFILE;
}

static long open_at(int directory, const char *path, unsigned linux_flags, unsigned mode) {
    int error = 0;
    int flags = open_flags_from_lx(linux_flags, &error);
    if (flags < 0) return refuse(error, "O_TMPFILE");
    int fd = openat(directory, path, flags, (mode_t)(mode & 07777));
    if (fd < 0) return fail();
    if (linux_flags & LO_DIRECT) fcntl(fd, F_NOCACHE, 1);
    return fd;
}

HANDLER(open) { return open_at(AT_FDCWD, STR(a0), UINT(a1), UINT(a2)); }
HANDLER(openat) { return open_at(at_fd(a0), STR(a1), UINT(a2), UINT(a3)); }

// `struct open_how`: flags, mode and resolve, each a u64.
HANDLER(openat2) {
    if ((unsigned long)a3 < 24) return -L_EINVAL;
    uint64_t how[3];
    memcpy(how, PTR(a2), sizeof how);
    enum { NO_XDEV = 1, NO_MAGICLINKS = 2, NO_SYMLINKS = 4, BENEATH = 8, IN_ROOT = 16,
           CACHED = 32 };
    if (how[0] >> 32 || how[1] >> 12) return -L_EINVAL;
    if (how[2] & (NO_XDEV | IN_ROOT | CACHED) || how[2] >> 6)
        return refuse(L_EINVAL, "resolve flags beyond BENEATH, NO_SYMLINKS and NO_MAGICLINKS");
    int error = 0;
    int flags = open_flags_from_lx((unsigned)how[0], &error);
    if (flags < 0) return refuse(error, "O_TMPFILE");
    if (how[2] & BENEATH) flags |= O_RESOLVE_BENEATH;
    if (how[2] & NO_SYMLINKS) flags |= O_NOFOLLOW_ANY;
    int fd = openat(at_fd(a0), STR(a1), flags, (mode_t)how[1]);
    return answer(fd);
}

HANDLER(close) { return close(INT(a0)) < 0 && errno != EINTR ? fail() : 0; }

HANDLER(read) { return answer(read(INT(a0), PTR(a1), (size_t)a2)); }
HANDLER(write) { return answer(write(INT(a0), PTR(a1), (size_t)a2)); }
HANDLER(pread64) { return answer(pread(INT(a0), PTR(a1), (size_t)a2, (off_t)a3)); }
HANDLER(pwrite64) { return answer(pwrite(INT(a0), PTR(a1), (size_t)a2, (off_t)a3)); }

static int vector_count(long count) {
    return count < 0 || count > IOV_MAX ? -1 : (int)count;
}

// Linux answers a list of no buffers with 0 (EBADF for a closed descriptor); Darwin says EINVAL.
static long empty_list(int fd) { return fcntl(fd, F_GETFD) < 0 ? fail() : 0; }

HANDLER(readv) {
    int n = vector_count(a2);
    if (n == 0) return empty_list(INT(a0));
    return n < 0 ? -L_EINVAL : answer(readv(INT(a0), PTR(a1), n));
}

HANDLER(writev) {
    int n = vector_count(a2);
    if (n == 0) return empty_list(INT(a0));
    return n < 0 ? -L_EINVAL : answer(writev(INT(a0), PTR(a1), n));
}

HANDLER(preadv) {
    int n = vector_count(a2);
    if (n == 0) return empty_list(INT(a0));
    return n < 0 ? -L_EINVAL : answer(preadv(INT(a0), PTR(a1), n, (off_t)a3));
}

HANDLER(pwritev) {
    int n = vector_count(a2);
    if (n == 0) return empty_list(INT(a0));
    return n < 0 ? -L_EINVAL : answer(pwritev(INT(a0), PTR(a1), n, (off_t)a3));
}

enum { RWF_HIPRI = 1, RWF_DSYNC = 2, RWF_SYNC = 4, RWF_NOWAIT = 8, RWF_APPEND = 16 };

// `(fd, iov, count, offset, offset_high, flags)`. An offset of -1 is the file's own.
HANDLER(preadv2) {
    int n = vector_count(a2);
    if (n < 0) return -L_EINVAL;
    if (INT(a5) & ~RWF_HIPRI) return refuse(L_EOPNOTSUPP, "preadv2 flags");
    if (n == 0) return empty_list(INT(a0));
    return answer(a3 == -1 ? readv(INT(a0), PTR(a1), n) : preadv(INT(a0), PTR(a1), n, a3));
}

HANDLER(pwritev2) {
    int n = vector_count(a2);
    if (n < 0) return -L_EINVAL;
    int flags = INT(a5);
    if (flags & ~(RWF_HIPRI | RWF_DSYNC | RWF_SYNC | RWF_APPEND)) return refuse(L_EOPNOTSUPP, "pwritev2 flags");
    if (n == 0) return empty_list(INT(a0));
    long offset = a3;
    if (flags & RWF_APPEND) {
        // As O_APPEND for this call: from the position, moved to the end, for offset -1; else at the
        // end's offset, and the position stays, as on Linux. Not atomic against another writer.
        if (offset == -1) {
            if (lseek(INT(a0), 0, SEEK_END) < 0) return fail();
        } else {
            struct stat st;
            if (fstat(INT(a0), &st) < 0) return fail();
            offset = st.st_size;
        }
    }
    long result = answer(offset == -1 ? writev(INT(a0), PTR(a1), n)
                                      : pwritev(INT(a0), PTR(a1), n, offset));
    if (result >= 0 && flags & RWF_SYNC) fsync(INT(a0));
    else if (result >= 0 && flags & RWF_DSYNC) fdatasync(INT(a0));
    return result;
}

HANDLER(lseek) {
    int whence = INT(a2);
    switch (whence) {
    case 0: whence = SEEK_SET; break;
    case 1: whence = SEEK_CUR; break;
    case 2: whence = SEEK_END; break;
    case 3: whence = SEEK_DATA; break;
    case 4: whence = SEEK_HOLE; break;
    default: return -L_EINVAL;
    }
    return answer(lseek(INT(a0), (off_t)a1, whence));
}

HANDLER(dup) { return answer(dup(INT(a0))); }

HANDLER(dup2) {
    // Linux checks that the old one is open even when the two are the same.
    if (INT(a0) == INT(a1)) return fcntl(INT(a0), F_GETFD) < 0 ? fail() : INT(a1);
    return answer(dup2(INT(a0), INT(a1)));
}

HANDLER(dup3) {
    if (INT(a0) == INT(a1) || UINT(a2) & ~LO_CLOEXEC) return -L_EINVAL;
    int fd = dup2(INT(a0), INT(a1));
    if (fd < 0) return fail();
    if (UINT(a2) & LO_CLOEXEC) fcntl(fd, F_SETFD, FD_CLOEXEC);
    return fd;
}

// Only CLOSE_RANGE_CLOEXEC (4), perhaps with CLOSE_RANGE_UNSHARE (2), which Rattle uses.
HANDLER(close_range) {
    unsigned first = UINT(a0), last = UINT(a1), flags = UINT(a2);
    if (first > last || flags & ~6u) return -L_EINVAL;
    if (!(flags & 4)) return refuse(L_EINVAL, "close_range without CLOSE_RANGE_CLOEXEC");
    unsigned limit = (unsigned)getdtablesize();
    for (unsigned fd = first; fd <= last && fd < limit; fd++) fcntl((int)fd, F_SETFD, FD_CLOEXEC);
    return 0;
}

// Copies with read and write, since Darwin's sendfile only writes to sockets.
static long copy_bytes(int from, int64_t *from_offset, int to, int64_t *to_offset, size_t size) {
    char buffer[16384];
    size_t total = 0;
    if (size > 0x7ffff000) size = 0x7ffff000;
    while (total < size) {
        size_t want = size - total < sizeof buffer ? size - total : sizeof buffer;
        ssize_t got = from_offset ? pread(from, buffer, want, *from_offset) : read(from, buffer, want);
        if (got < 0) return total ? (long)total : fail();
        if (got == 0) break;
        ssize_t put = 0;
        while (put < got) {
            ssize_t n = to_offset ? pwrite(to, buffer + put, (size_t)(got - put), *to_offset + put)
                                  : write(to, buffer + put, (size_t)(got - put));
            if (n < 0) {
                long done = (long)(total + (size_t)put);
                if (from_offset) *from_offset += put;
                if (to_offset) *to_offset += put;
                if (!from_offset && got > put) lseek(from, put - got, SEEK_CUR);
                return done ? done : fail();
            }
            put += n;
        }
        if (from_offset) *from_offset += got;
        if (to_offset) *to_offset += got;
        total += (size_t)got;
        if ((size_t)got < want) break;
    }
    return (long)total;
}

HANDLER(sendfile) {
    int64_t offset, *at = NULL;
    if (a2) {
        memcpy(&offset, PTR(a2), 8);
        at = &offset;
    }
    long result = copy_bytes(INT(a1), at, INT(a0), NULL, (size_t)a3);
    if (at) memcpy(PTR(a2), &offset, 8);
    return result;
}

HANDLER(copy_file_range) {
    if (UINT(a5)) return -L_EINVAL;
    int64_t in, out;
    if (a1) memcpy(&in, PTR(a1), 8);
    if (a3) memcpy(&out, PTR(a3), 8);
    long result = copy_bytes(INT(a0), a1 ? &in : NULL, INT(a2), a3 ? &out : NULL, (size_t)a4);
    if (a1) memcpy(PTR(a1), &in, 8);
    if (a3) memcpy(PTR(a3), &out, 8);
    return result;
}

// ---------------------------------------------------------------------------------------------
// Status: Linux x86-64's `struct stat`, which std/src/fs/status.rt reads.

struct lx_stat {
    uint64_t device;        // 0
    uint64_t inode;         // 8
    uint64_t links;         // 16
    uint32_t mode;          // 24
    uint32_t owner;         // 28
    uint32_t group;         // 32
    uint32_t padding;       // 36
    uint64_t special;       // 40
    int64_t size;           // 48
    int64_t block_size;     // 56
    int64_t blocks;         // 64
    int64_t accessed[2];    // 72
    int64_t modified[2];    // 88
    int64_t changed[2];     // 104
    int64_t reserved[3];    // 120
};

_Static_assert(sizeof(struct lx_stat) == 144, "x86-64 struct stat");

// Linux's encoding of a device number, as glibc's makedev makes it.
static uint64_t device_to_lx(dev_t d) {
    uint64_t major = (uint64_t)major(d), minor = (uint64_t)minor(d);
    return (major & 0xfffff000ull) << 32 | (major & 0xfffull) << 8 |
           (minor & 0xffffff00ull) << 12 | (minor & 0xffull);
}

static dev_t device_from_lx(uint64_t l) {
    uint32_t major = (uint32_t)((l >> 8) & 0xfff) | (uint32_t)((l >> 32) & ~0xfffull);
    uint32_t minor = (uint32_t)(l & 0xff) | (uint32_t)((l >> 12) & ~0xffull);
    return makedev(major, minor);
}

static void stat_to_lx(const struct stat *s, void *out) {
    struct lx_stat l;
    memset(&l, 0, sizeof l);
    l.device = device_to_lx(s->st_dev);
    l.inode = s->st_ino;
    l.links = s->st_nlink;
    l.mode = s->st_mode;
    l.owner = s->st_uid;
    l.group = s->st_gid;
    l.special = device_to_lx(s->st_rdev);
    l.size = s->st_size;
    l.block_size = s->st_blksize;
    l.blocks = s->st_blocks;
    l.accessed[0] = s->st_atimespec.tv_sec;
    l.accessed[1] = s->st_atimespec.tv_nsec;
    l.modified[0] = s->st_mtimespec.tv_sec;
    l.modified[1] = s->st_mtimespec.tv_nsec;
    l.changed[0] = s->st_ctimespec.tv_sec;
    l.changed[1] = s->st_ctimespec.tv_nsec;
    memcpy(out, &l, sizeof l);
}

static long status_answer(int result, const struct stat *s, long out) {
    if (result < 0) return fail();
    stat_to_lx(s, PTR(out));
    return 0;
}

enum { LAT_SYMLINK_NOFOLLOW = 0x100, LAT_REMOVEDIR = 0x200, LAT_EACCESS = 0x200,
       LAT_SYMLINK_FOLLOW = 0x400, LAT_NO_AUTOMOUNT = 0x800, LAT_EMPTY_PATH = 0x1000 };

HANDLER(stat) {
    struct stat s;
    return status_answer(stat(STR(a0), &s), &s, a1);
}

HANDLER(lstat) {
    struct stat s;
    return status_answer(lstat(STR(a0), &s), &s, a1);
}

HANDLER(fstat) {
    struct stat s;
    return status_answer(fstat(INT(a0), &s), &s, a1);
}

HANDLER(newfstatat) {
    unsigned flags = UINT(a3);
    if (flags & ~(LAT_SYMLINK_NOFOLLOW | LAT_NO_AUTOMOUNT | LAT_EMPTY_PATH)) return -L_EINVAL;
    struct stat s;
    const char *path = STR(a1);
    if (flags & LAT_EMPTY_PATH && path && !path[0]) {
        int fd = INT(a0);
        return status_answer(fd == -100 ? stat(".", &s) : fstat(fd, &s), &s, a2);
    }
    int d = flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0;
    return status_answer(fstatat(at_fd(a0), path, &s, d), &s, a2);
}

// std (fs/extended.rt) takes ENOSYS as "no statx" and falls back on newfstatat.
HANDLER(statx) { return enosys("std falls back on newfstatat"); }

// Linux x86-64's `struct statfs`.
struct lx_statfs {
    int64_t type, block_size, blocks, free, available, files, free_files;
    int32_t id[2];
    int64_t name_bytes, fragment_size, flags, spare[4];
};

_Static_assert(sizeof(struct lx_statfs) == 120, "x86-64 struct statfs");

static long statfs_answer(int result, const struct statfs *s, long out) {
    if (result < 0) return fail();
    struct lx_statfs l;
    memset(&l, 0, sizeof l);
    l.type = s->f_type;
    l.block_size = s->f_bsize;
    l.blocks = (int64_t)s->f_blocks;
    l.free = (int64_t)s->f_bfree;
    l.available = (int64_t)s->f_bavail;
    l.files = (int64_t)s->f_files;
    l.free_files = (int64_t)s->f_ffree;
    l.id[0] = s->f_fsid.val[0];
    l.id[1] = s->f_fsid.val[1];
    l.name_bytes = 255;
    l.fragment_size = s->f_bsize;
    uint32_t f = s->f_flags;
    l.flags = (f & MNT_RDONLY ? 1 : 0) | (f & MNT_NOSUID ? 2 : 0) | (f & MNT_NODEV ? 4 : 0) |
              (f & MNT_NOEXEC ? 8 : 0) | (f & MNT_SYNCHRONOUS ? 16 : 0) |
              (f & MNT_NOATIME ? 1024 : 0) | 32 /* ST_VALID */;
    memcpy(PTR(out), &l, sizeof l);
    return 0;
}

HANDLER(statfs) {
    struct statfs s;
    return statfs_answer(statfs(STR(a0), &s), &s, a1);
}

HANDLER(fstatfs) {
    struct statfs s;
    return statfs_answer(fstatfs(INT(a0), &s), &s, a1);
}

static long access_at(long directory, long path, long mode, unsigned flags) {
    if (UINT(mode) & ~7u) return -L_EINVAL;
    if (flags & ~(LAT_EACCESS | LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH)) return -L_EINVAL;
    int d = (flags & LAT_EACCESS ? AT_EACCESS : 0) |
            (flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0);
    if (flags & LAT_EMPTY_PATH && !STR(path)[0])
        return refuse(L_EINVAL, "faccessat2 with AT_EMPTY_PATH");
    return answer(faccessat(at_fd(directory), STR(path), INT(mode), d));
}

HANDLER(access) { return access_at(-100, a0, a1, 0); }
HANDLER(faccessat) { return access_at(a0, a1, a2, 0); }
HANDLER(faccessat2) { return access_at(a0, a1, a2, UINT(a3)); }

HANDLER(readlink) {
    if (a2 <= 0) return -L_EINVAL;
    return answer(readlink(STR(a0), PTR(a1), (size_t)a2));
}

HANDLER(readlinkat) {
    if (a3 <= 0) return -L_EINVAL;
    return answer(readlinkat(at_fd(a0), STR(a1), PTR(a2), (size_t)a3));
}

// Linux's call answers the length with its zero.
HANDLER(getcwd) {
    if (!a0 || a1 <= 0) return -L_ERANGE;
    if (!getcwd(PTR(a0), (size_t)a1)) return fail();
    return (long)strlen(STR(a0)) + 1;
}

// ---------------------------------------------------------------------------------------------
// Names.

HANDLER(rename) { return answer(rename(STR(a0), STR(a1))); }
HANDLER(renameat) { return answer(renameat(at_fd(a0), STR(a1), at_fd(a2), STR(a3))); }

HANDLER(renameat2) {
    enum { NOREPLACE = 1, EXCHANGE = 2, WHITEOUT = 4 };
    unsigned flags = UINT(a4);
    if (flags & ~7u || (flags & NOREPLACE && flags & EXCHANGE)) return -L_EINVAL;
    if (flags & WHITEOUT) return refuse(L_EINVAL, "RENAME_WHITEOUT");
    unsigned d = (flags & NOREPLACE ? RENAME_EXCL : 0) | (flags & EXCHANGE ? RENAME_SWAP : 0);
    if (!d) return answer(renameat(at_fd(a0), STR(a1), at_fd(a2), STR(a3)));
    return answer(renameatx_np(at_fd(a0), STR(a1), at_fd(a2), STR(a3), d));
}

HANDLER(unlink) { return answer(unlink(STR(a0))); }

HANDLER(unlinkat) {
    unsigned flags = UINT(a2);
    if (flags & ~LAT_REMOVEDIR) return -L_EINVAL;
    return answer(unlinkat(at_fd(a0), STR(a1), flags & LAT_REMOVEDIR ? AT_REMOVEDIR : 0));
}

HANDLER(mkdir) { return answer(mkdir(STR(a0), (mode_t)(UINT(a1) & 07777))); }
HANDLER(mkdirat) { return answer(mkdirat(at_fd(a0), STR(a1), (mode_t)(UINT(a2) & 07777))); }
HANDLER(rmdir) { return answer(rmdir(STR(a0))); }
HANDLER(link) { return answer(linkat(AT_FDCWD, STR(a0), AT_FDCWD, STR(a1), 0)); }

HANDLER(linkat) {
    unsigned flags = UINT(a4);
    if (flags & ~(LAT_SYMLINK_FOLLOW | LAT_EMPTY_PATH)) return -L_EINVAL;
    if (flags & LAT_EMPTY_PATH) return refuse(L_ENOENT, "linkat with AT_EMPTY_PATH");
    return answer(linkat(at_fd(a0), STR(a1), at_fd(a2), STR(a3),
                         flags & LAT_SYMLINK_FOLLOW ? AT_SYMLINK_FOLLOW : 0));
}

HANDLER(symlink) { return answer(symlink(STR(a0), STR(a1))); }
HANDLER(symlinkat) { return answer(symlinkat(STR(a0), at_fd(a1), STR(a2))); }

static long make_node(int directory, const char *path, unsigned mode, uint64_t device) {
    switch (mode & S_IFMT) {
    case 0:
    case S_IFREG: {
        int fd = openat(directory, path, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC,
                        (mode_t)(mode & 07777));
        if (fd < 0) return fail();
        close(fd);
        return 0;
    }
    case S_IFIFO: return answer(mkfifoat(directory, path, (mode_t)(mode & 07777)));
    case S_IFCHR:
    case S_IFBLK:
    case S_IFSOCK:
        return answer(mknodat(directory, path, (mode_t)mode, device_from_lx(device)));
    default: return -L_EINVAL;
    }
}

HANDLER(mknod) { return make_node(AT_FDCWD, STR(a0), UINT(a1), (uint64_t)UINT(a2)); }
HANDLER(mknodat) { return make_node(at_fd(a0), STR(a1), UINT(a2), (uint64_t)UINT(a3)); }

HANDLER(truncate) { return a1 < 0 ? -L_EINVAL : answer(truncate(STR(a0), (off_t)a1)); }
HANDLER(ftruncate) { return a1 < 0 ? -L_EINVAL : answer(ftruncate(INT(a0), (off_t)a1)); }

// Only mode 0: reserve the space and grow the file to cover it.
HANDLER(fallocate) {
    int fd = INT(a0);
    if (INT(a1)) return refuse(L_EOPNOTSUPP, "fallocate mode");
    if (a2 < 0 || a3 <= 0) return -L_EINVAL;
    struct stat s;
    if (fstat(fd, &s) < 0) return fail();
    off_t end = (off_t)a2 + (off_t)a3;
    if (end <= s.st_size) return 0;
    fstore_t store = {F_ALLOCATECONTIG, F_PEOFPOSMODE, 0, end - s.st_size, 0};
    if (fcntl(fd, F_PREALLOCATE, &store) < 0) {
        store.fst_flags = F_ALLOCATEALL;
        if (fcntl(fd, F_PREALLOCATE, &store) < 0 && errno != ENOTSUP) return fail();
    }
    return answer(ftruncate(fd, end));
}

HANDLER(chmod) { return answer(chmod(STR(a0), (mode_t)(UINT(a1) & 07777))); }
HANDLER(fchmod) { return answer(fchmod(INT(a0), (mode_t)(UINT(a1) & 07777))); }

HANDLER(fchmodat) {
    return answer(fchmodat(at_fd(a0), STR(a1), (mode_t)(UINT(a2) & 07777), 0));
}

HANDLER(fchmodat2) {
    unsigned flags = UINT(a3);
    if (flags & ~(LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH)) return -L_EINVAL;
    if (flags & LAT_EMPTY_PATH && !STR(a1)[0]) return sys_fchmod(a0, a2, 0, 0, 0, 0);
    return answer(fchmodat(at_fd(a0), STR(a1), (mode_t)(UINT(a2) & 07777),
                           flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0));
}

HANDLER(chown) { return answer(chown(STR(a0), (uid_t)UINT(a1), (gid_t)UINT(a2))); }
HANDLER(fchown) { return answer(fchown(INT(a0), (uid_t)UINT(a1), (gid_t)UINT(a2))); }
HANDLER(lchown) { return answer(lchown(STR(a0), (uid_t)UINT(a1), (gid_t)UINT(a2))); }

HANDLER(fchownat) {
    unsigned flags = UINT(a4);
    if (flags & ~(LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH)) return -L_EINVAL;
    if (flags & LAT_EMPTY_PATH && !STR(a1)[0]) {
        int fd = INT(a0);
        if (fd == -100) return answer(chown(".", (uid_t)UINT(a2), (gid_t)UINT(a3)));
        return answer(fchown(fd, (uid_t)UINT(a2), (gid_t)UINT(a3)));
    }
    return answer(fchownat(at_fd(a0), STR(a1), (uid_t)UINT(a2), (gid_t)UINT(a3),
                           flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0));
}

// Linux's UTIME_NOW and UTIME_OMIT are nanosecond values.
enum { LUTIME_NOW = 0x3fffffff, LUTIME_OMIT = 0x3ffffffe };

static int times_from_lx(long p, struct timespec out[2]) {
    if (!p) {
        out[0].tv_sec = out[1].tv_sec = 0;
        out[0].tv_nsec = out[1].tv_nsec = UTIME_NOW;
        return 0;
    }
    int64_t t[4];
    memcpy(t, PTR(p), sizeof t);
    for (int i = 0; i < 2; i++) {
        int64_t seconds = t[2 * i], nanoseconds = t[2 * i + 1];
        out[i].tv_sec = seconds;
        if (nanoseconds == LUTIME_NOW) out[i].tv_nsec = UTIME_NOW;
        else if (nanoseconds == LUTIME_OMIT) out[i].tv_nsec = UTIME_OMIT;
        else if (nanoseconds < 0 || nanoseconds >= 1000000000) return L_EINVAL;
        else out[i].tv_nsec = nanoseconds;
    }
    return 0;
}

HANDLER(utimensat) {
    struct timespec t[2];
    int error = times_from_lx(a2, t);
    if (error) return -error;
    unsigned flags = UINT(a3);
    if (flags & ~(LAT_SYMLINK_NOFOLLOW | LAT_EMPTY_PATH)) return -L_EINVAL;
    const char *path = STR(a1);
    if (!path || (flags & LAT_EMPTY_PATH && !path[0])) {
        int fd = INT(a0);
        if (fd == -100) return answer(utimensat(AT_FDCWD, ".", t, 0));
        return answer(futimens(fd, t));
    }
    return answer(utimensat(at_fd(a0), path, t,
                            flags & LAT_SYMLINK_NOFOLLOW ? AT_SYMLINK_NOFOLLOW : 0));
}

static long utimes_at(int directory, const char *path, long times) {
    struct timespec t[2];
    if (!times) {
        t[0].tv_sec = t[1].tv_sec = 0;
        t[0].tv_nsec = t[1].tv_nsec = UTIME_NOW;
    } else {
        for (int i = 0; i < 2; i++) {
            struct timeval v;
            int error = timeval_from_lx(times + 16 * i, &v);
            if (error) return -error;
            t[i].tv_sec = v.tv_sec;
            t[i].tv_nsec = v.tv_usec * 1000;
        }
    }
    if (!path) return answer(futimens(directory, t));
    return answer(utimensat(directory, path, t, 0));
}

HANDLER(utimes) { return utimes_at(AT_FDCWD, STR(a0), a1); }
HANDLER(futimesat) { return utimes_at(a1 ? at_fd(a0) : INT(a0), STR(a1), a2); }

// `struct utimbuf`: two longs, seconds only.
HANDLER(utime) {
    struct timespec t[2];
    if (!a1) {
        t[0].tv_sec = t[1].tv_sec = 0;
        t[0].tv_nsec = t[1].tv_nsec = UTIME_NOW;
    } else {
        int64_t seconds[2];
        memcpy(seconds, PTR(a1), sizeof seconds);
        t[0].tv_sec = seconds[0];
        t[1].tv_sec = seconds[1];
        t[0].tv_nsec = t[1].tv_nsec = 0;
    }
    return answer(utimensat(AT_FDCWD, STR(a0), t, 0));
}

HANDLER(chdir) { return answer(chdir(STR(a0))); }
HANDLER(fchdir) { return answer(fchdir(INT(a0))); }
HANDLER(chroot) { return answer(chroot(STR(a0))); }
HANDLER(umask) { return (long)umask((mode_t)(UINT(a0) & 0777)); }

// ---------------------------------------------------------------------------------------------
// Directories: Darwin's entries repacked as `struct linux_dirent64`, in place.
//
// Darwin's `struct dirent` (64-bit inodes): d_ino u64 at 0, d_seekoff u64 at 8, d_reclen u16 at
// 16, d_namlen u16 at 18, d_type u8 at 20, d_name at 21. Linux's: d_ino u64 at 0, d_off i64 at
// 8, d_reclen u16 at 16, d_type u8 at 18, d_name at 19, each record a multiple of 8 bytes. A
// Linux record is never longer than Darwin's for the same name, so the copy can run forward
// through the caller's own buffer. The d_type values are the same.

HANDLER(getdents64) {
    int fd = INT(a0);
    char *buffer = PTR(a1);
    size_t size = (size_t)UINT(a2);
    off_t base = 0;
    off_t start = lseek(fd, 0, SEEK_CUR);
    // The first record's d_reclen is cleared below, to see if one came (macOS 15, see after the
    // call). Before writing to the buffer, answer what Linux answers without touching it: EBADF for a
    // closed descriptor, EFAULT for NULL. (Another bad pointer faults here, as elsewhere in the shim.)
    if (fcntl(fd, F_GETFD) < 0) return fail();
    if (size > 0 && !buffer) return -L_EFAULT;
    if (size >= 18) memset(buffer + 16, 0, 2);
    ssize_t got = __getdirentries64(fd, buffer, size, &base);
    if (got < 0) return fail();
    uint16_t first = 0;
    if (got >= 18) memcpy(&first, buffer + 16, 2);
    if (got > 0 && (got < 21 || first < 21 || first > got)) {
        // macOS 15 answers a buffer too small for the next entry with the buffer's size, writes no
        // record and moves the position on (seen on GitHub's macos-15 runners; macOS 26 answers 0).
        // Treat it as "nothing fitted", from where the call started.
        lseek(fd, start, SEEK_SET);
        got = 0;
    }
    if (got == 0 && size < 2048) {
        // Darwin also answers 0 when the next entry doesn't fit, where Linux says EINVAL. A
        // buffer of 2048 holds any entry, so if that finds one, go back and say EINVAL.
        char probe[2048];
        ssize_t more = __getdirentries64(fd, probe, sizeof probe, &base);
        if (more != 0) {
            lseek(fd, start, SEEK_SET);
            return more < 0 ? fail() : -L_EINVAL;
        }
        return 0;
    }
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
        if (length < 21 || in + length > (size_t)got) return -L_EIO;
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

// The old call's `struct linux_dirent` puts the type in the record's last byte. std doesn't use it.
HANDLER(getdents) { return enosys("std uses getdents64"); }

// ---------------------------------------------------------------------------------------------
// Syncing and advice.

HANDLER(fsync) { return answer(fsync(INT(a0))); }
HANDLER(fdatasync) { return answer(fdatasync(INT(a0))); }

HANDLER(sync) {
    sync();
    return 0;
}

HANDLER(syncfs) {
    if (fcntl(INT(a0), F_GETFD) < 0) return fail();
    sync();
    return 0;
}

HANDLER(sync_file_range) { return enosys(NULL); }

HANDLER(fadvise64) {
    if (fcntl(INT(a0), F_GETFD) < 0) return fail();
    if (UINT(a3) > 5 || a2 < 0) return -L_EINVAL;
    if (UINT(a3) == 3 /* WILLNEED */ && a2 > 0 && a2 <= INT_MAX) {
        struct radvisory advice = {(off_t)a1, (int)a2};
        fcntl(INT(a0), F_RDADVISE, &advice);
    }
    return 0;
}

HANDLER(readahead) {
    if (fcntl(INT(a0), F_GETFD) < 0) return fail();
    if (a2 > 0) {
        struct radvisory advice = {(off_t)a1, a2 > INT_MAX ? INT_MAX : (int)a2};
        fcntl(INT(a0), F_RDADVISE, &advice);
    }
    return 0;
}

// ---------------------------------------------------------------------------------------------
// Extended attributes: Darwin's calls take a position and options too.

static int xattr_flags_from_lx(unsigned l, int *d) {
    if (l & ~3u) return L_EINVAL;
    *d = (l & 1 ? XATTR_CREATE : 0) | (l & 2 ? XATTR_REPLACE : 0);
    return 0;
}

HANDLER(getxattr) { return answer(getxattr(STR(a0), STR(a1), PTR(a2), (size_t)a3, 0, 0)); }

HANDLER(lgetxattr) {
    return answer(getxattr(STR(a0), STR(a1), PTR(a2), (size_t)a3, 0, XATTR_NOFOLLOW));
}

HANDLER(fgetxattr) { return answer(fgetxattr(INT(a0), STR(a1), PTR(a2), (size_t)a3, 0, 0)); }

HANDLER(setxattr) {
    int d;
    if (xattr_flags_from_lx(UINT(a4), &d)) return -L_EINVAL;
    return answer(setxattr(STR(a0), STR(a1), PTR(a2), (size_t)a3, 0, d));
}

HANDLER(lsetxattr) {
    int d;
    if (xattr_flags_from_lx(UINT(a4), &d)) return -L_EINVAL;
    return answer(setxattr(STR(a0), STR(a1), PTR(a2), (size_t)a3, 0, d | XATTR_NOFOLLOW));
}

HANDLER(fsetxattr) {
    int d;
    if (xattr_flags_from_lx(UINT(a4), &d)) return -L_EINVAL;
    return answer(fsetxattr(INT(a0), STR(a1), PTR(a2), (size_t)a3, 0, d));
}

HANDLER(listxattr) { return answer(listxattr(STR(a0), PTR(a1), (size_t)a2, 0)); }
HANDLER(llistxattr) { return answer(listxattr(STR(a0), PTR(a1), (size_t)a2, XATTR_NOFOLLOW)); }
HANDLER(flistxattr) { return answer(flistxattr(INT(a0), PTR(a1), (size_t)a2, 0)); }
HANDLER(removexattr) { return answer(removexattr(STR(a0), STR(a1), 0)); }
HANDLER(lremovexattr) { return answer(removexattr(STR(a0), STR(a1), XATTR_NOFOLLOW)); }
HANDLER(fremovexattr) { return answer(fremovexattr(INT(a0), STR(a1), 0)); }

// ---------------------------------------------------------------------------------------------
// Control: fcntl, flock, ioctl, pipes, poll and select.

// Linux x86-64's `struct flock`: type and whence (shorts), then start, length and pid.
struct lx_flock { int16_t type, whence; int32_t padding; int64_t start, length; int32_t pid;
                  int32_t padding2; };

_Static_assert(sizeof(struct lx_flock) == 32, "x86-64 struct flock");

static int flock_from_lx(long p, struct flock *d) {
    struct lx_flock l;
    memcpy(&l, PTR(p), sizeof l);
    memset(d, 0, sizeof *d);
    switch (l.type) {
    case 0: d->l_type = F_RDLCK; break;
    case 1: d->l_type = F_WRLCK; break;
    case 2: d->l_type = F_UNLCK; break;
    default: return L_EINVAL;
    }
    if (l.whence < 0 || l.whence > 2) return L_EINVAL;
    d->l_whence = l.whence;  // SEEK_SET, SEEK_CUR and SEEK_END are the same.
    d->l_start = l.start;
    d->l_len = l.length;
    d->l_pid = l.pid;
    return 0;
}

static void flock_to_lx(const struct flock *d, long p) {
    struct lx_flock l;
    memset(&l, 0, sizeof l);
    l.type = d->l_type == F_RDLCK ? 0 : d->l_type == F_WRLCK ? 1 : 2;
    l.whence = d->l_whence;
    l.start = d->l_start;
    l.length = d->l_len;
    l.pid = d->l_pid;
    memcpy(PTR(p), &l, sizeof l);
}

static long lock(int fd, int command, long p, int writes_back) {
    struct flock d;
    int error = flock_from_lx(p, &d);
    if (error) return -error;
    if (fcntl(fd, command, &d) < 0) return fail();
    if (writes_back) flock_to_lx(&d, p);
    return 0;
}

HANDLER(fcntl) {
    int fd = INT(a0), command = INT(a1);
    switch (command) {
    case 0: return a2 < 0 || a2 > INT_MAX ? -L_EINVAL : answer(fcntl(fd, F_DUPFD, INT(a2)));
    case 1030: return a2 < 0 || a2 > INT_MAX ? -L_EINVAL : answer(fcntl(fd, F_DUPFD_CLOEXEC, INT(a2)));
    case 1: return answer(fcntl(fd, F_GETFD));
    case 2: return answer(fcntl(fd, F_SETFD, INT(a2) & FD_CLOEXEC));
    case 3: {
        int d = fcntl(fd, F_GETFL);
        return d < 0 ? fail() : open_flags_to_lx(d);
    }
    case 4: {
        unsigned l = UINT(a2);
        int d = (l & LO_APPEND ? O_APPEND : 0) | (l & LO_NONBLOCK ? O_NONBLOCK : 0) |
                (l & LO_ASYNC ? O_ASYNC : 0);
        if (fcntl(fd, F_SETFL, d) < 0) return fail();
        if (l & LO_DIRECT) fcntl(fd, F_NOCACHE, 1);
        return 0;
    }
    case 5: return lock(fd, F_GETLK, a2, 1);
    case 6: return lock(fd, F_SETLK, a2, 0);
    case 7: return lock(fd, F_SETLKW, a2, 0);
    case 36: return lock(fd, F_OFD_GETLK, a2, 1);
    case 37: return lock(fd, F_OFD_SETLK, a2, 0);
    case 38: return lock(fd, F_OFD_SETLKW, a2, 0);
    case 8: return answer(fcntl(fd, F_SETOWN, INT(a2)));
    case 9: return answer(fcntl(fd, F_GETOWN));
    case 1031:
    case 1032: return refuse(L_EINVAL, "F_SETPIPE_SZ and F_GETPIPE_SZ");
    case 1033:
    case 1034: return refuse(L_EINVAL, "file seals (no memfd on Darwin)");
    default: return refuse(L_EINVAL, "fcntl command");
    }
}

// LOCK_SH 1, EX 2, NB 4 and UN 8 are the same. Unlike Linux's, Darwin's flock locks and fcntl
// locks on one file conflict with each other.
HANDLER(flock) { return answer(flock(INT(a0), INT(a1))); }

// Darwin's TIOCOUTQ is only for terminals, and a socket has SO_NWRITE instead.
static long count_unsent(int fd, long out) {
    socklen_t size = sizeof(int);
    if (getsockopt(fd, SOL_SOCKET, SO_NWRITE, PTR(out), &size) == 0) return 0;
    return errno == ENOTSOCK ? answer(ioctl(fd, TIOCOUTQ, PTR(out))) : fail();
}

HANDLER(ioctl) {
    int fd = INT(a0);
    switch (UINT(a1)) {
    case 0x5401: {  // TCGETS: a kernel `struct termios` of 36 bytes.
        struct termios t;
        if (tcgetattr(fd, &t) < 0) return fail();
        memset(PTR(a2), 0, 36);
        return 0;
    }
    case 0x5413: return answer(ioctl(fd, TIOCGWINSZ, PTR(a2)));  // Same `struct winsize`.
    case 0x541b: return answer(ioctl(fd, FIONREAD, PTR(a2)));
    case 0x5411: return count_unsent(fd, a2);
    case 0x5421: return answer(ioctl(fd, FIONBIO, PTR(a2)));
    case 0x40049409: return refuse(L_EOPNOTSUPP, "FICLONE");
    default: return refuse(L_ENOTTY, "ioctl request");
    }
}

static long make_pipe(long out, unsigned flags) {
    if (flags & ~(LO_CLOEXEC | LO_NONBLOCK | LO_DIRECT)) return -L_EINVAL;
    if (flags & LO_DIRECT) return refuse(L_EINVAL, "O_DIRECT pipes");
    int fds[2];
    if (pipe(fds) < 0) return fail();
    for (int i = 0; i < 2; i++) {
        if (flags & LO_CLOEXEC) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
        if (flags & LO_NONBLOCK) fcntl(fds[i], F_SETFL, O_NONBLOCK);
    }
    memcpy(PTR(out), fds, sizeof fds);
    return 0;
}

HANDLER(pipe) { return make_pipe(a0, 0); }
HANDLER(pipe2) { return make_pipe(a0, UINT(a1)); }

// `struct pollfd` and the POLL bits that matter are the same. POLLRDHUP (0x2000) is Linux's.
HANDLER(poll) {
    if ((unsigned long)a1 > (unsigned long)getdtablesize() * 4) return -L_EINVAL;
    return answer(poll(PTR(a0), (nfds_t)a1, INT(a2)));
}

static int with_mask(long mask, long size, sigset_t *old) {
    if (!mask) return 0;
    if (size != 8) return L_EINVAL;
    uint64_t l;
    memcpy(&l, PTR(mask), 8);
    sigset_t d = sigset_from_lx(l);
    pthread_sigmask(SIG_SETMASK, &d, old);
    return 0;
}

HANDLER(ppoll) {
    int timeout = -1;
    if (a2) {
        struct timespec t;
        memcpy(&t, PTR(a2), sizeof t);
        if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -L_EINVAL;
        uint64_t ms = (uint64_t)t.tv_sec * 1000 + ((uint64_t)t.tv_nsec + 999999) / 1000000;
        timeout = ms > INT_MAX ? INT_MAX : (int)ms;
    }
    sigset_t old;
    int error = with_mask(a3, a4, &old);
    if (error) return -error;
    long result = answer(poll(PTR(a0), (nfds_t)a1, timeout));
    if (a3) pthread_sigmask(SIG_SETMASK, &old, NULL);
    return result;
}

// `fd_set` is the same array of bits, of FD_SETSIZE (1024) on both.
HANDLER(select) {
    if (a0 < 0 || a0 > FD_SETSIZE) return -L_EINVAL;
    struct timeval t, *tp = NULL;
    if (a4) {
        int error = timeval_from_lx(a4, &t);
        if (error) return -error;
        tp = &t;
    }
    return answer(select(INT(a0), PTR(a1), PTR(a2), PTR(a3), tp));
}

// The sixth argument points at a sigset pointer and its size.
HANDLER(pselect6) {
    if (a0 < 0 || a0 > FD_SETSIZE) return -L_EINVAL;
    struct timespec t, *tp = NULL;
    if (a4) {
        memcpy(&t, PTR(a4), sizeof t);
        if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -L_EINVAL;
        tp = &t;
    }
    sigset_t d, *dp = NULL;
    if (a5) {
        uint64_t pair[2];
        memcpy(pair, PTR(a5), sizeof pair);
        if (pair[0]) {
            if (pair[1] != 8) return -L_EINVAL;
            uint64_t l;
            memcpy(&l, PTR(pair[0]), 8);
            d = sigset_from_lx(l);
            dp = &d;
        }
    }
    return answer(pselect(INT(a0), PTR(a1), PTR(a2), PTR(a3), tp, dp));
}

// ---------------------------------------------------------------------------------------------
// Waiting.

HANDLER(sched_yield) {
    sched_yield();
    return 0;
}

HANDLER(nanosleep) {
    struct timespec t, left;
    if (!a0) return -L_EFAULT;  // Linux's answer; Darwin's nanosleep would fault
    memcpy(&t, PTR(a0), sizeof t);
    if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -L_EINVAL;
    if (nanosleep(&t, &left) < 0) {
        long result = fail();
        if (a1 && errno == EINTR) memcpy(PTR(a1), &left, sizeof left);
        return result;
    }
    return 0;
}

// ---------------------------------------------------------------------------------------------
// Clocks. Linux's ids are 0 REALTIME, 1 MONOTONIC, 2 PROCESS_CPUTIME_ID, 3 THREAD_CPUTIME_ID,
// 4 MONOTONIC_RAW, 5 REALTIME_COARSE, 6 MONOTONIC_COARSE and 7 BOOTTIME. Linux's MONOTONIC stops
// while the machine sleeps, which on Darwin is CLOCK_UPTIME_RAW (and what Rust's Instant uses);
// Darwin's CLOCK_MONOTONIC counts sleep, so it is Linux's BOOTTIME.

static int clock_from_lx(int id, clockid_t *d) {
    switch (id) {
    case 0: *d = CLOCK_REALTIME; return 0;
    case 1: *d = CLOCK_UPTIME_RAW; return 0;
    case 2: *d = CLOCK_PROCESS_CPUTIME_ID; return 0;
    case 3: *d = CLOCK_THREAD_CPUTIME_ID; return 0;
    case 4: *d = CLOCK_MONOTONIC_RAW; return 0;
    case 5: *d = CLOCK_REALTIME; return 0;
    case 6: *d = CLOCK_UPTIME_RAW_APPROX; return 0;
    case 7: *d = CLOCK_MONOTONIC; return 0;
    case 8: *d = CLOCK_REALTIME; return 0;   // REALTIME_ALARM
    case 9: *d = CLOCK_MONOTONIC; return 0;  // BOOTTIME_ALARM
    case 11: *d = CLOCK_REALTIME; return 0;  // TAI, without the leap seconds
    default: return L_EINVAL;
    }
}

HANDLER(clock_gettime) {
    clockid_t d;
    if (clock_from_lx(INT(a0), &d)) return -L_EINVAL;
    struct timespec t;
    if (clock_gettime(d, &t) < 0) return fail();
    memcpy(PTR(a1), &t, sizeof t);
    return 0;
}

HANDLER(clock_getres) {
    clockid_t d;
    if (clock_from_lx(INT(a0), &d)) return -L_EINVAL;
    struct timespec t;
    if (clock_getres(d, &t) < 0) return fail();
    if (a1) memcpy(PTR(a1), &t, sizeof t);
    return 0;
}

HANDLER(clock_settime) {
    if (INT(a0) != 0) return -L_EINVAL;
    struct timespec t;
    memcpy(&t, PTR(a1), sizeof t);
    return answer(clock_settime(CLOCK_REALTIME, &t));
}

// Darwin has no clock_nanosleep: a relative sleep is nanosleep, and an absolute one sleeps
// until the clock reads the time.
HANDLER(clock_nanosleep) {
    clockid_t d;
    int id = INT(a0);
    if (id == 2 || id == 3 || clock_from_lx(id, &d)) return -L_EINVAL;
    struct timespec t;
    if (!a2) return -L_EFAULT;
    memcpy(&t, PTR(a2), sizeof t);
    if (t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000) return -L_EINVAL;
    if (!(INT(a1) & 1)) {
        struct timespec left;
        if (nanosleep(&t, &left) == 0) return 0;
        long result = fail();
        if (a3 && errno == EINTR) memcpy(PTR(a3), &left, sizeof left);
        return result;
    }
    for (;;) {
        struct timespec now;
        clock_gettime(d, &now);
        if (ns_of(&now) >= ns_of(&t)) return 0;
        uint64_t left = ns_of(&t) - ns_of(&now);
        struct timespec wait = {(time_t)(left / 1000000000), (long)(left % 1000000000)};
        if (nanosleep(&wait, NULL) < 0 && errno == EINTR) return -L_EINTR;
    }
}

HANDLER(gettimeofday) {
    struct timeval t;
    gettimeofday(&t, NULL);
    if (a0) timeval_to_lx(&t, PTR(a0));
    if (a1) memset(PTR(a1), 0, 8);  // `struct timezone`: no offset, no DST.
    return 0;
}

HANDLER(settimeofday) {
    if (!a0) return 0;
    struct timeval t;
    int error = timeval_from_lx(a0, &t);
    if (error) return -error;
    return answer(settimeofday(&t, NULL));
}

HANDLER(time) {
    time_t now = time(NULL);
    if (a0) memcpy(PTR(a0), &now, 8);
    return (long)now;
}

// `struct tms` is four longs on both, and the answer counts ticks of 1/100 s on both.
HANDLER(times) {
    struct tms t;
    clock_t ticks = times(&t);
    if (a0) memcpy(PTR(a0), &t, sizeof t);
    return (long)ticks;
}

// Linux's `struct rusage`: two `struct timeval` with long microseconds, then 14 longs. Darwin's
// is the same but for the microseconds, and it counts ru_maxrss in bytes, not KiB.
HANDLER(getrusage) {
    int who;
    switch (INT(a0)) {
    case 0: who = RUSAGE_SELF; break;
    case -1: who = RUSAGE_CHILDREN; break;
    case 1: return refuse(L_EINVAL, "RUSAGE_THREAD");
    default: return -L_EINVAL;
    }
    struct rusage u;
    if (getrusage(who, &u) < 0) return fail();
    _Static_assert(sizeof u == 144, "struct rusage");
    unsigned char out[144];
    timeval_to_lx(&u.ru_utime, out);
    timeval_to_lx(&u.ru_stime, out + 16);
    long rest[14] = {u.ru_maxrss / 1024, u.ru_ixrss, u.ru_idrss, u.ru_isrss, u.ru_minflt,
                     u.ru_majflt, u.ru_nswap, u.ru_inblock, u.ru_oublock, u.ru_msgsnd,
                     u.ru_msgrcv, u.ru_nsignals, u.ru_nvcsw, u.ru_nivcsw};
    memcpy(out + 32, rest, sizeof rest);
    memcpy(PTR(a1), out, sizeof out);
    return 0;
}

// ---------------------------------------------------------------------------------------------
// Identity.

HANDLER(getuid) { return getuid(); }
HANDLER(geteuid) { return geteuid(); }
HANDLER(getgid) { return getgid(); }
HANDLER(getegid) { return getegid(); }
HANDLER(getpid) { return getpid(); }
HANDLER(getppid) { return getppid(); }
HANDLER(getpgrp) { return getpgrp(); }
HANDLER(getpgid) { return answer(getpgid(INT(a0))); }
HANDLER(getsid) { return answer(getsid(INT(a0))); }
HANDLER(setsid) { return answer(setsid()); }

// Darwin keeps no saved ids that a process can read, so the saved one is the effective one.
HANDLER(getresuid) {
    uint32_t ids[3] = {getuid(), geteuid(), geteuid()};
    memcpy(PTR(a0), &ids[0], 4);
    memcpy(PTR(a1), &ids[1], 4);
    memcpy(PTR(a2), &ids[2], 4);
    return 0;
}

HANDLER(getresgid) {
    uint32_t ids[3] = {getgid(), getegid(), getegid()};
    memcpy(PTR(a0), &ids[0], 4);
    memcpy(PTR(a1), &ids[1], 4);
    memcpy(PTR(a2), &ids[2], 4);
    return 0;
}

HANDLER(getgroups) {
    if (a0 < 0) return -L_EINVAL;
    return answer(getgroups(INT(a0), PTR(a1)));
}

// The main thread's id is the process's, as on Linux.
HANDLER(gettid) {
    if (pthread_main_np()) return getpid();
    uint64_t id = 0;
    pthread_threadid_np(NULL, &id);
    return (long)(id & 0x3fffffff) | 0x40000000;
}

// Linux's call answers 20 minus the nice value, so that no answer is negative.
HANDLER(getpriority) {
    if (UINT(a0) > 2) return -L_EINVAL;
    errno = 0;
    int nice = getpriority(INT(a0), (id_t)UINT(a1));
    if (nice == -1 && errno) return fail();
    return 20 - nice;
}

HANDLER(setpriority) {
    if (UINT(a0) > 2) return -L_EINVAL;
    return answer(setpriority(INT(a0), (id_t)UINT(a1), INT(a2)));
}

// `struct new_utsname`: six fields of 65 bytes.
HANDLER(uname) {
    struct utsname u;
    if (uname(&u) < 0) return fail();
    char out[6][65];
    memset(out, 0, sizeof out);
    const char *fields[5] = {u.sysname, u.nodename, u.release, u.version, u.machine};
    for (int i = 0; i < 5; i++) { strncpy(out[i], fields[i], 64); out[i][64] = '\0'; }
    strncpy(out[5], "(none)", 64); out[5][64] = '\0';
    memcpy(PTR(a0), out, sizeof out);
    return 0;
}

HANDLER(sethostname) {
    if (a1 < 0 || a1 > 64) return -L_EINVAL;
    return answer(sethostname(STR(a0), INT(a1)));
}

// ---------------------------------------------------------------------------------------------
// Scheduling. Darwin has one policy for Rattle's threads, which Linux calls SCHED_OTHER (0).

static int active_cpus(void) {
    int count = 0;
    size_t size = sizeof count;
    if (sysctlbyname("hw.activecpu", &count, &size, NULL, 0) < 0 || count < 1) count = 1;
    return count;
}

// A mask with a bit for each active CPU. It answers the bytes of Linux's mask, in longs.
HANDLER(sched_getaffinity) {
    if (a0 != 0 && INT(a0) != getpid()) return -L_ESRCH;
    int cpus = active_cpus();
    size_t bytes = (size_t)((cpus + 63) / 64) * 8, size = (size_t)a1;
    if (size < bytes || size & 7) return -L_EINVAL;
    unsigned char *mask = PTR(a2);
    memset(mask, 0, bytes);
    for (int i = 0; i < cpus; i++) mask[i / 8] |= (unsigned char)(1 << (i % 8));
    return (long)bytes;
}

HANDLER(sched_getscheduler) {
    if (a0 < 0) return -L_EINVAL;
    return a0 == 0 || INT(a0) == getpid() || kill(INT(a0), 0) == 0 ? 0 : -L_ESRCH;
}

HANDLER(sched_getparam) {
    if (a0 < 0 || !a1) return -L_EINVAL;
    memset(PTR(a1), 0, 4);
    return 0;
}

HANDLER(sched_get_priority_max) {
    switch (INT(a0)) {
    case 0: case 3: case 5: return 0;  // OTHER, BATCH, IDLE
    case 1: case 2: return 99;         // FIFO, RR
    default: return -L_EINVAL;
    }
}

HANDLER(sched_get_priority_min) {
    switch (INT(a0)) {
    case 0: case 3: case 5: return 0;
    case 1: case 2: return 1;
    default: return -L_EINVAL;
    }
}

// ---------------------------------------------------------------------------------------------
// Limits.

// Linux's resources 0-9 as Darwin numbers them, or -1.
static int resource_from_lx(int r) {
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

static uint64_t limit_to_lx(rlim_t d) { return d >= RLIM_INFINITY ? ~0ull : (uint64_t)d; }
static rlim_t limit_from_lx(uint64_t l) { return l >= RLIM_INFINITY ? RLIM_INFINITY : (rlim_t)l; }

static long limits(int resource, long new_limit, long old_limit) {
    int d = resource_from_lx(resource);
    if (d < 0) {
        if (resource >= 10 && resource <= 15)
            return refuse(L_EINVAL, "Linux's own resource (LOCKS, SIGPENDING, MSGQUEUE, NICE, RTPRIO, RTTIME)");
        return -L_EINVAL;
    }
    struct rlimit old;
    if (getrlimit(d, &old) < 0) return fail();
    if (new_limit) {
        uint64_t l[2];
        memcpy(l, PTR(new_limit), sizeof l);
        if (l[0] > l[1]) return -L_EINVAL;
        struct rlimit fresh = {limit_from_lx(l[0]), limit_from_lx(l[1])};
        if (setrlimit(d, &fresh) < 0) return fail();
    }
    if (old_limit) {
        uint64_t l[2] = {limit_to_lx(old.rlim_cur), limit_to_lx(old.rlim_max)};
        memcpy(PTR(old_limit), l, sizeof l);
    }
    return 0;
}

HANDLER(getrlimit) { return limits(INT(a0), 0, a1); }

HANDLER(prlimit64) {
    if (a0 != 0 && INT(a0) != getpid()) return refuse(L_EPERM, "prlimit64 of another process");
    return limits(INT(a1), a2, a3);
}

// Linux x86-64's `struct sysinfo`, 112 bytes; the runtime reads totalram (32) and totalswap (64).
struct lx_sysinfo {
    int64_t uptime;
    uint64_t loads[3];
    uint64_t total_memory, free_memory, shared_memory, buffer_memory, total_swap, free_swap;
    uint16_t processes, padding[3];
    uint64_t total_high, free_high;
    uint32_t unit;
    uint32_t padding2;
};

_Static_assert(sizeof(struct lx_sysinfo) == 112, "x86-64 struct sysinfo");

HANDLER(sysinfo) {
    struct lx_sysinfo s;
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
    if (host_statistics64(mach_host_self(), HOST_VM_INFO64, (host_info64_t)&vm, &count) ==
        KERN_SUCCESS)
        s.free_memory = (uint64_t)vm.free_count * page_bytes();
    struct xsw_usage swap;
    size = sizeof swap;
    if (sysctlbyname("vm.swapusage", &swap, &size, NULL, 0) == 0) {
        s.total_swap = swap.xsu_total;
        s.free_swap = swap.xsu_avail;
    }
    s.processes = 1;
    s.unit = 1;
    memcpy(PTR(a0), &s, sizeof s);
    return 0;
}

// ---------------------------------------------------------------------------------------------
// Random bytes. getentropy gives at most 256 bytes a call.

HANDLER(getrandom) {
    if (UINT(a2) & ~7u) return -L_EINVAL;  // NONBLOCK 1, RANDOM 2, INSECURE 4
    unsigned char *buffer = PTR(a0);
    size_t size = (size_t)a1;
    if (size > 0x1ffffff) size = 0x1ffffff;  // Linux's most for one call.
    for (size_t done = 0; done < size;) {
        size_t chunk = size - done < 256 ? size - done : 256;
        if (getentropy(buffer + done, chunk) < 0) return done ? (long)done : fail();
        done += chunk;
    }
    return (long)size;
}

// ---------------------------------------------------------------------------------------------
// Signals. Linux's `struct sigaction` for rt_sigaction: handler, flags (u64), restorer, mask.

HANDLER(rt_sigaction) {
    if (a3 != 8) return -L_EINVAL;
    int l = INT(a0), d = l > 0 && l < 32 ? signal_from_lx(l) : 0;
    if (!d) return l > 0 && l <= 64 ? refuse(L_EINVAL, "signal that Darwin lacks") : -L_EINVAL;
    struct sigaction fresh, old;
    if (a1) {
        uint64_t action[4];
        memcpy(action, PTR(a1), sizeof action);
        if (d == SIGKILL || d == SIGSTOP) return -L_EINVAL;
        if (action[0] > 1) return refuse(L_EINVAL, "a handler other than SIG_DFL or SIG_IGN");
        memset(&fresh, 0, sizeof fresh);
        fresh.sa_handler = action[0] ? SIG_IGN : SIG_DFL;
        fresh.sa_mask = sigset_from_lx(action[3]);
    }
    if (sigaction(d, a1 ? &fresh : NULL, &old) < 0) return fail();
    if (a2) {
        uint64_t action[4] = {(uint64_t)(uintptr_t)old.sa_handler, 0, 0,
                              sigset_to_lx(&old.sa_mask)};
        memcpy(PTR(a2), action, sizeof action);
    }
    return 0;
}

// Linux reads the set before it looks at `how`, so a bad `how` with a readable set answers
// EINVAL and an unreadable one EFAULT. The runtime's start relies on that to probe its stack.
HANDLER(rt_sigprocmask) {
    if (a3 != 8) return -L_EINVAL;
    sigset_t fresh, old;
    int how = 0;
    if (a1) {
        if (!is_readable(PTR(a1), 8)) return -L_EFAULT;
        uint64_t l;
        memcpy(&l, PTR(a1), 8);
        fresh = sigset_from_lx(l);
        switch (INT(a0)) {
        case 0: how = SIG_BLOCK; break;
        case 1: how = SIG_UNBLOCK; break;
        case 2: how = SIG_SETMASK; break;
        default: return -L_EINVAL;
        }
    }
    int error = pthread_sigmask(how, a1 ? &fresh : NULL, &old);
    if (error) return -rattle_linux_errno(error);
    if (a2) {
        uint64_t l = sigset_to_lx(&old);
        memcpy(PTR(a2), &l, 8);
    }
    return 0;
}

// ---------------------------------------------------------------------------------------------
// Process.

HANDLER(exit_group) { _exit(INT(a0) & 0xff); }

// Ends the calling thread. Linux's raw thread exit can't run C code after it; this one runs the
// thread's pthread cleanup, which a Rattle thread from P3.8's spawn has none of.
HANDLER(exit) {
    if (pthread_main_np()) _exit(INT(a0) & 0xff);
    pthread_exit(NULL);
}

HANDLER(clone) { return enosys("threads come from the runtime's pthread spawn"); }

HANDLER(prctl) {
    switch (INT(a0)) {
    case 15: {  // PR_SET_NAME: at most 15 bytes and a zero.
        char name[16];
        strncpy(name, STR(a1), 15);
        name[15] = 0;
        int error = pthread_setname_np(name);
        return error ? -rattle_linux_errno(error) : 0;
    }
    case 16: {  // PR_GET_NAME
        char name[16] = {0};
        int error = pthread_getname_np(pthread_self(), name, sizeof name);
        if (error) return -rattle_linux_errno(error);
        memcpy(PTR(a1), name, sizeof name);
        return 0;
    }
    case 3: return 1;  // PR_GET_DUMPABLE: Darwin lets a process's owner debug it.
    default: return refuse(L_EINVAL, "prctl option beyond SET_NAME, GET_NAME and GET_DUMPABLE");
    }
}

// ---------------------------------------------------------------------------------------------
// Sockets. Linux's addresses start with a u16 family, Darwin's with a length byte and a family
// byte. Linux's AF_INET6 is 10, Darwin's 30.

enum { LAF_UNSPEC = 0, LAF_UNIX = 1, LAF_INET = 2, LAF_INET6 = 10 };
enum { LSOCK_NONBLOCK = 04000, LSOCK_CLOEXEC = 02000000 };

static int family_from_lx(int l) {
    switch (l) {
    case LAF_UNSPEC: return AF_UNSPEC;
    case LAF_UNIX: return AF_UNIX;
    case LAF_INET: return AF_INET;
    case LAF_INET6: return AF_INET6;
    default: return -1;
    }
}

static int family_to_lx(int d) {
    switch (d) {
    case AF_UNIX: return LAF_UNIX;
    case AF_INET: return LAF_INET;
    case AF_INET6: return LAF_INET6;
    default: return LAF_UNSPEC;
    }
}

// Darwin's address for a Linux one, or a positive Linux errno.
static int address_from_lx(long p, long size, struct sockaddr_storage *d, socklen_t *d_size) {
    memset(d, 0, sizeof *d);
    if (size < 2 || size > 128) return L_EINVAL;
    const unsigned char *b = PTR(p);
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
        if (size < 16) return L_EINVAL;
        struct sockaddr_in *in = (struct sockaddr_in *)d;
        in->sin_len = sizeof *in;
        in->sin_family = AF_INET;
        memcpy(&in->sin_port, b + 2, 2);
        memcpy(&in->sin_addr, b + 4, 4);
        *d_size = sizeof *in;
        return 0;
    }
    case LAF_INET6: {
        if (size < 24) return L_EINVAL;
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
        if (!room || !b[2]) {
            refuse(L_EINVAL, "abstract or unnamed AF_UNIX address");
            return L_EINVAL;
        }
        size_t length = strnlen((const char *)b + 2, room);
        if (length >= sizeof un->sun_path) return L_ENAMETOOLONG;
        un->sun_family = AF_UNIX;
        memcpy(un->sun_path, b + 2, length);
        un->sun_len = (unsigned char)(offsetof(struct sockaddr_un, sun_path) + length + 1);
        *d_size = un->sun_len;
        return 0;
    }
    default: return L_EAFNOSUPPORT;
    }
}

// Writes a Darwin address as Linux's at `p`, at most the u32 at `size_p` of it, and puts its
// whole size there, as Linux does.
static void address_to_lx(const struct sockaddr_storage *d, socklen_t d_size, long p, long size_p) {
    if (!p || !size_p) return;
    unsigned char b[128];
    memset(b, 0, sizeof b);
    uint32_t size = 2;
    uint16_t family = (uint16_t)family_to_lx(d_size >= 2 ? d->ss_family : AF_UNSPEC);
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
            size_t length = strnlen(un->sun_path, room < sizeof un->sun_path ? room : sizeof un->sun_path);
            memcpy(b + 2, un->sun_path, length);
            size = length ? (uint32_t)(2 + length + 1) : 2;
            break;
        }
        default: break;
        }
    }
    uint32_t room;
    memcpy(&room, PTR(size_p), 4);
    memcpy(PTR(p), b, room < size ? room : size);
    memcpy(PTR(size_p), &size, 4);
}

static int set_descriptor_flags(int fd, unsigned linux_flags) {
    if (linux_flags & LSOCK_CLOEXEC && fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) return -1;
    if (linux_flags & LSOCK_NONBLOCK) {
        int flags = fcntl(fd, F_GETFL);
        if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) return -1;
    }
    return 0;
}

static int type_from_lx(unsigned l, unsigned *flags) {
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

HANDLER(socket) {
    int family = family_from_lx(INT(a0));
    if (family <= 0) return refuse(L_EAFNOSUPPORT, "address family beyond UNIX, INET and INET6");
    unsigned flags;
    int type = type_from_lx(UINT(a1), &flags);
    if (type < 0) return -L_EINVAL;
    int fd = socket(family, type, INT(a2));
    if (fd < 0) return fail();
    if (set_descriptor_flags(fd, flags) < 0) {
        long result = fail();
        close(fd);
        return result;
    }
    return fd;
}

HANDLER(socketpair) {
    int family = family_from_lx(INT(a0));
    if (family <= 0) return -L_EAFNOSUPPORT;
    unsigned flags;
    int type = type_from_lx(UINT(a1), &flags);
    if (type < 0) return -L_EINVAL;
    int fds[2];
    if (socketpair(family, type, INT(a2), fds) < 0) return fail();
    set_descriptor_flags(fds[0], flags);
    set_descriptor_flags(fds[1], flags);
    memcpy(PTR(a3), fds, sizeof fds);
    return 0;
}

HANDLER(bind) {
    struct sockaddr_storage d;
    socklen_t size;
    int error = address_from_lx(a1, a2, &d, &size);
    if (error) return -error;
    return answer(bind(INT(a0), (struct sockaddr *)&d, size));
}

HANDLER(connect) {
    struct sockaddr_storage d;
    socklen_t size;
    int error = address_from_lx(a1, a2, &d, &size);
    if (error) return -error;
    return answer(connect(INT(a0), (struct sockaddr *)&d, size));
}

HANDLER(listen) {
    int backlog = INT(a1);
    if (backlog < 0 || backlog > SOMAXCONN) backlog = SOMAXCONN;
    return answer(listen(INT(a0), backlog));
}

static long accept_with(long fd, long address, long size_p, unsigned flags) {
    if (flags & ~(unsigned)(LSOCK_NONBLOCK | LSOCK_CLOEXEC)) return -L_EINVAL;
    struct sockaddr_storage d;
    socklen_t size = sizeof d;
    int got = accept(INT(fd), (struct sockaddr *)&d, &size);
    if (got < 0) return fail();
    if (set_descriptor_flags(got, flags) < 0) {
        long result = fail();
        close(got);
        return result;
    }
    address_to_lx(&d, size, address, size_p);
    return got;
}

HANDLER(accept) { return accept_with(a0, a1, a2, 0); }
HANDLER(accept4) { return accept_with(a0, a1, a2, UINT(a3)); }

HANDLER(shutdown) { return answer(shutdown(INT(a0), INT(a1))); }  // SHUT_RD 0, WR 1, RDWR 2.

static long name_with(int (*get)(int, struct sockaddr *, socklen_t *), long fd, long p, long size_p) {
    struct sockaddr_storage d;
    socklen_t size = sizeof d;
    memset(&d, 0, sizeof d);
    if (get(INT(fd), (struct sockaddr *)&d, &size) < 0) return fail();
    address_to_lx(&d, size, p, size_p);
    return 0;
}

HANDLER(getsockname) { return name_with(getsockname, a0, a1, a2); }
HANDLER(getpeername) { return name_with(getpeername, a0, a1, a2); }

// Linux's MSG_ bits as Darwin's, or -1 for one that Darwin lacks.
static int message_flags_from_lx(unsigned l) {
    enum { OOB = 1, PEEK = 2, DONTROUTE = 4, CTRUNC = 8, TRUNC = 0x20, DONTWAIT = 0x40,
           EOR = 0x80, WAITALL = 0x100, NOSIGNAL = 0x4000, MORE = 0x8000,
           CMSG_CLOEXEC = 0x40000000 };
    int d = 0;
    if (l & OOB) d |= MSG_OOB;
    if (l & PEEK) d |= MSG_PEEK;
    if (l & DONTROUTE) d |= MSG_DONTROUTE;
    if (l & TRUNC) d |= MSG_TRUNC;
    if (l & DONTWAIT) d |= MSG_DONTWAIT;
    if (l & EOR) d |= MSG_EOR;
    if (l & WAITALL) d |= MSG_WAITALL;
    if (l & NOSIGNAL) d |= MSG_NOSIGNAL;
    if (l & ~(unsigned)(OOB | PEEK | DONTROUTE | CTRUNC | TRUNC | DONTWAIT | EOR | WAITALL |
                        NOSIGNAL | MORE | CMSG_CLOEXEC))
        return -1;
    return d;
}

static unsigned message_flags_to_lx(int d) {
    unsigned l = 0;
    if (d & MSG_OOB) l |= 1;
    if (d & MSG_EOR) l |= 0x80;
    if (d & MSG_TRUNC) l |= 0x20;
    if (d & MSG_CTRUNC) l |= 8;
    return l;
}

HANDLER(sendto) {
    int flags = message_flags_from_lx(UINT(a3));
    if (flags < 0) return refuse(L_EOPNOTSUPP, "MSG_ flag");
    if (!a4) return answer(sendto(INT(a0), PTR(a1), (size_t)a2, flags, NULL, 0));
    struct sockaddr_storage d;
    socklen_t size;
    int error = address_from_lx(a4, a5, &d, &size);
    if (error) return -error;
    return answer(sendto(INT(a0), PTR(a1), (size_t)a2, flags, (struct sockaddr *)&d, size));
}

HANDLER(recvfrom) {
    int flags = message_flags_from_lx(UINT(a3));
    if (flags < 0) return refuse(L_EOPNOTSUPP, "MSG_ flag");
    struct sockaddr_storage d;
    socklen_t size = sizeof d;
    memset(&d, 0, sizeof d);
    ssize_t got = recvfrom(INT(a0), PTR(a1), (size_t)a2, flags, a4 ? (struct sockaddr *)&d : NULL,
                           a4 ? &size : NULL);
    if (got < 0) return fail();
    if (a4) address_to_lx(&d, size, a4, a5);
    return got;
}

// Linux x86-64's `struct msghdr`, 56 bytes, and `struct cmsghdr`, a u64 length, a level and a
// type, with data aligned to 8. Only SCM_RIGHTS crosses; Linux's SOL_SOCKET is 1.
struct lx_msghdr {
    uint64_t name;
    uint32_t name_size, padding;
    uint64_t iov, iov_count, control, control_size;
    int32_t flags, padding2;
};

_Static_assert(sizeof(struct lx_msghdr) == 56, "x86-64 struct msghdr");

#define LX_CMSG_ALIGN(n) (((n) + 7) & ~(size_t)7)

HANDLER(sendmsg) {
    struct lx_msghdr l;
    memcpy(&l, PTR(a1), sizeof l);
    int flags = message_flags_from_lx(UINT(a2));
    if (flags < 0) return refuse(L_EOPNOTSUPP, "MSG_ flag");
    if (l.iov_count > IOV_MAX) return -L_EMSGSIZE;
    struct msghdr d;
    memset(&d, 0, sizeof d);
    struct sockaddr_storage address;
    if (l.name) {
        socklen_t size;
        int error = address_from_lx((long)l.name, l.name_size, &address, &size);
        if (error) return -error;
        d.msg_name = &address;
        d.msg_namelen = size;
    }
    // Linux takes a list of no buffers; Darwin says EMSGSIZE, so it gets one empty buffer instead.
    struct iovec none = {NULL, 0};
    d.msg_iov = l.iov_count ? PTR(l.iov) : &none;
    d.msg_iovlen = l.iov_count ? (int)l.iov_count : 1;
    unsigned char control[1024];
    size_t out = 0;
    for (size_t in = 0; l.control && in + 16 <= l.control_size;) {
        uint64_t length;
        int32_t level, type;
        memcpy(&length, PTR(l.control + in), 8);
        memcpy(&level, PTR(l.control + in + 8), 4);
        memcpy(&type, PTR(l.control + in + 12), 4);
        if (length < 16 || in + length > l.control_size) return -L_EINVAL;
        if (level != 1 || type != 1) return refuse(L_EINVAL, "control message beyond SCM_RIGHTS");
        size_t data = (size_t)length - 16;
        size_t space = CMSG_SPACE(data);
        if (out + space > sizeof control) return -L_ENOBUFS;
        struct cmsghdr *c = (struct cmsghdr *)(void *)(control + out);
        c->cmsg_len = (socklen_t)CMSG_LEN(data);
        c->cmsg_level = SOL_SOCKET;
        c->cmsg_type = SCM_RIGHTS;
        memcpy(CMSG_DATA(c), PTR(l.control + in + 16), data);
        out += space;
        in += LX_CMSG_ALIGN((size_t)length);
    }
    if (out) {
        d.msg_control = control;
        d.msg_controllen = (socklen_t)out;
    }
    return answer(sendmsg(INT(a0), &d, flags));
}

HANDLER(recvmsg) {
    struct lx_msghdr l;
    memcpy(&l, PTR(a1), sizeof l);
    unsigned linux_flags = UINT(a2);
    int flags = message_flags_from_lx(linux_flags);
    if (flags < 0) return refuse(L_EOPNOTSUPP, "MSG_ flag");
    if (l.iov_count > IOV_MAX) return -L_EMSGSIZE;
    struct msghdr d;
    memset(&d, 0, sizeof d);
    struct sockaddr_storage address;
    memset(&address, 0, sizeof address);
    if (l.name) {
        d.msg_name = &address;
        d.msg_namelen = sizeof address;
    }
    // Linux takes a list of no buffers; Darwin says EMSGSIZE. And where the buffers hold no bytes, Darwin's
    // recvmsg of a datagram socket answers 0 at once, where Linux waits for a datagram (or says EAGAIN) and
    // takes it, cut (MSG_TRUNC). So such a receive gets one byte of room here, which it then doesn't count.
    struct iovec *list = l.iov_count ? PTR(l.iov) : NULL;
    size_t room = 0;
    for (uint64_t i = 0; i < l.iov_count; i++) room += list[i].iov_len;
    unsigned char spare[1];
    struct iovec one = {spare, 0};
    int type = 0;
    socklen_t type_size = sizeof type;
    int is_spare = room == 0 && !(getsockopt(INT(a0), SOL_SOCKET, SO_TYPE, &type, &type_size) == 0 &&
                                  type == SOCK_STREAM);
    if (is_spare) one.iov_len = 1;
    int is_own = is_spare || l.iov_count == 0;
    d.msg_iov = is_own ? &one : list;
    d.msg_iovlen = is_own ? 1 : (int)l.iov_count;
    // Darwin opens every descriptor it is sent here, even those that don't fit in the control buffer or
    // come where there is none. So it always gets room for the 254 that one message can carry, and the
    // loop below closes those that the caller has no room for.
    unsigned char control[2048];
    d.msg_control = control;
    d.msg_controllen = sizeof control;
    if (!l.control) l.control_size = 0;
    ssize_t got = recvmsg(INT(a0), &d, flags);
    if (got < 0) return fail();
    if (is_spare) {
        if (got > 0) d.msg_flags |= MSG_TRUNC;
        got = 0;
    }
    if (l.name) {
        uint32_t size = l.name_size;
        address_to_lx(&address, d.msg_namelen, (long)l.name, (long)&size);
        l.name_size = size;
    }
    unsigned out_flags = message_flags_to_lx(d.msg_flags) & ~8u;
    size_t out = 0;
    if (d.msg_control && d.msg_controllen) {
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&d); c; c = CMSG_NXTHDR(&d, c)) {
            if (c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS) continue;
            // Darwin does not install peeked rights. Report truncated control
            // data and leave the real descriptors queued for a consuming read.
            if (flags & MSG_PEEK) {
                out_flags |= 8;  // MSG_CTRUNC
                continue;
            }
            size_t data = c->cmsg_len - CMSG_LEN(0);
            int *fds = (int *)(void *)CMSG_DATA(c);
            // cmsg_len is the untruncated length, but on truncation the kernel writes only
            // msg_controllen bytes and sets MSG_CTRUNC, so clamp to the descriptors actually in
            // the buffer (whole ints). Otherwise the close loop and the copy below read past it.
            unsigned char *end = control + d.msg_controllen;
            size_t present = (unsigned char *)fds <= end ? (size_t)(end - (unsigned char *)fds) : 0;
            if (data > present) data = present;
            data = data / 4 * 4;
            size_t room = out + 16 <= l.control_size ? (size_t)l.control_size - out - 16 : 0;
            size_t fit = data <= room ? data : room / 4 * 4;
            for (size_t i = fit / 4; i < data / 4; i++) close(fds[i]);
            if (fit < data) out_flags |= 8;  // MSG_CTRUNC
            if (!fit) continue;
            if (linux_flags & 0x40000000) {
                for (size_t i = 0; i < fit / 4; i++) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
            }
            uint64_t length = 16 + fit;
            int32_t level = 1, type = 1;
            memcpy(PTR(l.control + out), &length, 8);
            memcpy(PTR(l.control + out + 8), &level, 4);
            memcpy(PTR(l.control + out + 12), &type, 4);
            memcpy(PTR(l.control + out + 16), fds, fit);
            out += LX_CMSG_ALIGN((size_t)length);
            if (out > l.control_size) out = l.control_size;
        }
    }
    if (d.msg_flags & MSG_CTRUNC) out_flags |= 8;
    l.control_size = out;
    l.flags = (int32_t)out_flags;
    memcpy(PTR(a1), &l, sizeof l);
    return got;
}

// Socket options. Each Linux (level, option) and how its value crosses.
enum { VALUE_INT, VALUE_BOOL, VALUE_U8, VALUE_TIME, VALUE_LINGER, VALUE_ERROR, VALUE_RAW, VALUE_CREDENTIALS };

struct socket_option { int linux_level, linux_option, level, option, value; };

static const struct socket_option sockopts[] = {
    {1, 2, SOL_SOCKET, SO_REUSEADDR, VALUE_BOOL},
    {1, 3, SOL_SOCKET, SO_TYPE, VALUE_INT},
    {1, 4, SOL_SOCKET, SO_ERROR, VALUE_ERROR},
    {1, 6, SOL_SOCKET, SO_BROADCAST, VALUE_BOOL},
    {1, 7, SOL_SOCKET, SO_SNDBUF, VALUE_INT},
    {1, 8, SOL_SOCKET, SO_RCVBUF, VALUE_INT},
    {1, 9, SOL_SOCKET, SO_KEEPALIVE, VALUE_BOOL},
    {1, 13, SOL_SOCKET, SO_LINGER_SEC, VALUE_LINGER},
    {1, 15, SOL_SOCKET, SO_REUSEPORT, VALUE_BOOL},
    {1, 17, SOL_LOCAL, LOCAL_PEERPID, VALUE_CREDENTIALS},
    {1, 20, SOL_SOCKET, SO_RCVTIMEO, VALUE_TIME},
    {1, 21, SOL_SOCKET, SO_SNDTIMEO, VALUE_TIME},
    {6, 1, IPPROTO_TCP, TCP_NODELAY, VALUE_BOOL},
    {6, 4, IPPROTO_TCP, TCP_KEEPALIVE, VALUE_INT},
    {6, 5, IPPROTO_TCP, TCP_KEEPINTVL, VALUE_INT},
    {6, 6, IPPROTO_TCP, TCP_KEEPCNT, VALUE_INT},
    {0, 2, IPPROTO_IP, IP_TTL, VALUE_INT},
    {0, 33, IPPROTO_IP, IP_MULTICAST_TTL, VALUE_U8},
    {0, 34, IPPROTO_IP, IP_MULTICAST_LOOP, VALUE_U8},
    {0, 35, IPPROTO_IP, IP_ADD_MEMBERSHIP, VALUE_RAW},   // `struct ip_mreq` is the same.
    {0, 36, IPPROTO_IP, IP_DROP_MEMBERSHIP, VALUE_RAW},
    {41, 16, IPPROTO_IPV6, IPV6_UNICAST_HOPS, VALUE_INT},
    {41, 18, IPPROTO_IPV6, IPV6_MULTICAST_HOPS, VALUE_INT},
    {41, 19, IPPROTO_IPV6, IPV6_MULTICAST_LOOP, VALUE_BOOL},
    {41, 20, IPPROTO_IPV6, IPV6_JOIN_GROUP, VALUE_RAW},  // `struct ipv6_mreq` is the same.
    {41, 21, IPPROTO_IPV6, IPV6_LEAVE_GROUP, VALUE_RAW},
    {41, 26, IPPROTO_IPV6, IPV6_V6ONLY, VALUE_BOOL},
};

static const struct socket_option *find_option(int level, int option) {
    for (size_t i = 0; i < sizeof sockopts / sizeof *sockopts; i++) {
        if (sockopts[i].linux_level == level && sockopts[i].linux_option == option)
            return &sockopts[i];
    }
    return NULL;
}

HANDLER(setsockopt) {
    const struct socket_option *o = find_option(INT(a1), INT(a2));
    if (!o) return refuse(L_ENOPROTOOPT, "socket option (TCP_INFO, QUICKACK, USER_TIMEOUT, RTO_*, ...)");
    int fd = INT(a0);
    size_t size = (size_t)UINT(a4);
    const void *value = PTR(a3);
    switch (o->value) {
    case VALUE_INT:
    case VALUE_BOOL:
    case VALUE_U8: {
        int v;
        if (size >= 4) memcpy(&v, value, 4);
        else if (size >= 1) v = *(const unsigned char *)value;
        else return -L_EINVAL;
        if (o->value == VALUE_U8) {
            unsigned char b = (unsigned char)v;
            return answer(setsockopt(fd, o->level, o->option, &b, 1));
        }
        return answer(setsockopt(fd, o->level, o->option, &v, sizeof v));
    }
    case VALUE_TIME: {
        if (size < 16) return -L_EINVAL;
        struct timeval t;
        int error = timeval_from_lx(a3, &t);
        if (error) return -L_EDOM;
        return answer(setsockopt(fd, o->level, o->option, &t, sizeof t));
    }
    case VALUE_LINGER:
    case VALUE_RAW:
        return answer(setsockopt(fd, o->level, o->option, value, (socklen_t)size));
    default: return -L_ENOPROTOOPT;  // SO_TYPE, SO_ERROR and SO_PEERCRED can't be set.
    }
}

HANDLER(getsockopt) {
    const struct socket_option *o = find_option(INT(a1), INT(a2));
    if (!o) return refuse(L_ENOPROTOOPT, "socket option (TCP_INFO, QUICKACK, USER_TIMEOUT, RTO_*, ...)");
    int fd = INT(a0);
    uint32_t room;
    memcpy(&room, PTR(a4), 4);
    unsigned char out[32];
    memset(out, 0, sizeof out);
    uint32_t size = 0;
    switch (o->value) {
    case VALUE_INT:
    case VALUE_BOOL:
    case VALUE_U8:
    case VALUE_ERROR: {
        int v = 0;
        socklen_t got = sizeof v;
        if (getsockopt(fd, o->level, o->option, &v, &got) < 0) return fail();
        if (got == 1) v = *(unsigned char *)&v;
        if (o->value == VALUE_ERROR) v = rattle_linux_errno(v);
        // Darwin may answer an on/off option with its flag bit (SO_REUSEPORT's 0x200); Linux with 1.
        if (o->value == VALUE_BOOL) v = v != 0;
        memcpy(out, &v, 4);
        size = 4;
        break;
    }
    case VALUE_TIME: {
        struct timeval t = {0, 0};
        socklen_t got = sizeof t;
        if (getsockopt(fd, o->level, o->option, &t, &got) < 0) return fail();
        timeval_to_lx(&t, out);
        size = 16;
        break;
    }
    case VALUE_LINGER: {
        struct linger v = {0, 0};
        socklen_t got = sizeof v;
        if (getsockopt(fd, o->level, o->option, &v, &got) < 0) return fail();
        memcpy(out, &v, 8);
        size = 8;
        break;
    }
    case VALUE_CREDENTIALS: {  // Linux's `struct ucred`: pid, uid, gid.
        pid_t pid = 0;
        socklen_t got = sizeof pid;
        if (getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &got) < 0) return fail();
        uid_t uid;
        gid_t gid;
        if (getpeereid(fd, &uid, &gid) < 0) return fail();
        int32_t credentials[3] = {pid, (int32_t)uid, (int32_t)gid};
        memcpy(out, credentials, 12);
        size = 12;
        break;
    }
    default: {
        socklen_t got = sizeof out;
        if (getsockopt(fd, o->level, o->option, out, &got) < 0) return fail();
        size = got;
        break;
    }
    }
    memcpy(PTR(a3), out, room < size ? room : size);
    memcpy(PTR(a4), &size, 4);
    return 0;
}

// ---------------------------------------------------------------------------------------------
// The dispatcher.

static const handler handlers[RATTLE_LINUX_SYS_LIMIT] = {
#define ENTRY(name) [RATTLE_LINUX_SYS_##name] = sys_##name,
    ENTRY(read) ENTRY(write) ENTRY(open) ENTRY(close) ENTRY(stat) ENTRY(fstat) ENTRY(lstat)
    ENTRY(poll) ENTRY(lseek) ENTRY(rt_sigaction) ENTRY(rt_sigprocmask)
    ENTRY(ioctl) ENTRY(pread64) ENTRY(pwrite64) ENTRY(readv) ENTRY(writev) ENTRY(access)
    ENTRY(pipe) ENTRY(select) ENTRY(sched_yield) ENTRY(dup)
    ENTRY(dup2) ENTRY(nanosleep) ENTRY(getpid) ENTRY(sendfile) ENTRY(socket) ENTRY(connect)
    ENTRY(accept) ENTRY(sendto) ENTRY(recvfrom) ENTRY(sendmsg) ENTRY(recvmsg) ENTRY(shutdown)
    ENTRY(bind) ENTRY(listen) ENTRY(getsockname) ENTRY(getpeername) ENTRY(socketpair)
    ENTRY(setsockopt) ENTRY(getsockopt) ENTRY(clone) ENTRY(exit) ENTRY(uname) ENTRY(fcntl)
    ENTRY(flock) ENTRY(fsync) ENTRY(fdatasync) ENTRY(truncate) ENTRY(ftruncate) ENTRY(getdents)
    ENTRY(getcwd) ENTRY(chdir) ENTRY(fchdir) ENTRY(rename) ENTRY(mkdir) ENTRY(rmdir) ENTRY(link)
    ENTRY(unlink) ENTRY(symlink) ENTRY(readlink) ENTRY(chmod) ENTRY(fchmod) ENTRY(chown)
    ENTRY(fchown) ENTRY(lchown) ENTRY(umask) ENTRY(gettimeofday) ENTRY(getrlimit)
    ENTRY(getrusage) ENTRY(sysinfo) ENTRY(times) ENTRY(getuid) ENTRY(getgid) ENTRY(geteuid)
    ENTRY(getegid) ENTRY(getppid) ENTRY(getpgrp) ENTRY(setsid) ENTRY(getgroups)
    ENTRY(getresuid) ENTRY(getresgid) ENTRY(getpgid) ENTRY(getsid) ENTRY(utime) ENTRY(mknod)
    ENTRY(statfs) ENTRY(fstatfs) ENTRY(getpriority) ENTRY(setpriority) ENTRY(sched_getparam)
    ENTRY(sched_getscheduler) ENTRY(sched_get_priority_max) ENTRY(sched_get_priority_min)
    ENTRY(prctl) ENTRY(chroot) ENTRY(sync) ENTRY(settimeofday) ENTRY(sethostname) ENTRY(gettid)
    ENTRY(readahead) ENTRY(setxattr) ENTRY(lsetxattr) ENTRY(fsetxattr) ENTRY(getxattr)
    ENTRY(lgetxattr) ENTRY(fgetxattr) ENTRY(listxattr) ENTRY(llistxattr) ENTRY(flistxattr)
    ENTRY(removexattr) ENTRY(lremovexattr) ENTRY(fremovexattr) ENTRY(time)
    ENTRY(sched_getaffinity) ENTRY(getdents64) ENTRY(fadvise64) ENTRY(clock_settime)
    ENTRY(clock_gettime) ENTRY(clock_getres) ENTRY(clock_nanosleep) ENTRY(exit_group)
    ENTRY(utimes) ENTRY(openat) ENTRY(mkdirat) ENTRY(mknodat) ENTRY(fchownat) ENTRY(futimesat)
    ENTRY(newfstatat) ENTRY(unlinkat) ENTRY(renameat) ENTRY(linkat) ENTRY(symlinkat)
    ENTRY(readlinkat) ENTRY(fchmodat) ENTRY(faccessat) ENTRY(pselect6) ENTRY(ppoll)
    ENTRY(sync_file_range) ENTRY(utimensat) ENTRY(fallocate) ENTRY(accept4) ENTRY(dup3)
    ENTRY(pipe2) ENTRY(preadv) ENTRY(pwritev) ENTRY(prlimit64) ENTRY(syncfs) ENTRY(renameat2)
    ENTRY(getrandom) ENTRY(copy_file_range) ENTRY(preadv2) ENTRY(pwritev2) ENTRY(statx)
    ENTRY(close_range) ENTRY(openat2) ENTRY(faccessat2) ENTRY(fchmodat2)
#undef ENTRY
};

// The handlers that only answer ENOSYS, which rattle_linux_call_support counts as absent.
static int always_enosys(long number) {
    return number == RATTLE_LINUX_SYS_statx || number == RATTLE_LINUX_SYS_getdents ||
           number == RATTLE_LINUX_SYS_clone || number == RATTLE_LINUX_SYS_sync_file_range;
}

static const char *const names[RATTLE_LINUX_SYS_LIMIT] = {
#define NAME(number, name) [number] = #name,
    RATTLE_LINUX_CALLS(NAME)
#undef NAME
};

const char *rattle_linux_call_name(long number) {
    return number >= 0 && number < RATTLE_LINUX_SYS_LIMIT ? names[number] : NULL;
}

int rattle_linux_call_support(long number) {
    if (!rattle_linux_call_name(number)) return -1;
    return handlers[number] && !always_enosys(number) ? 1 : 0;
}

static _Thread_local long current;

static long current_number(void) { return current; }

long rattle_linux_call(long a0, long a1, long a2, long a3, long a4, long a5, long number) {
    long saved = current;
    current = number;
    handler h = number >= 0 && number < RATTLE_LINUX_SYS_LIMIT ? handlers[number] : NULL;
    long result = h ? h(a0, a1, a2, a3, a4, a5) : enosys(NULL);
    if (log_level() >= 2) {
        const char *name = rattle_linux_call_name(number);
        say("rattle-shim: %s(%#lx, %#lx, %#lx, %#lx, %#lx, %#lx) = %ld\n",
            name ? name : "unknown", a0, a1, a2, a3, a4, a5, result);
    }
    current = saved;
    return result;
}
