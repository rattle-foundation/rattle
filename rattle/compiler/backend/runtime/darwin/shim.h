// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// A Linux x86-64 personality over libSystem, for Rattle programs on arm64 macOS.
//
// Rattle's std and runtime make Linux x86-64 system calls: Linux numbers, Linux flag values,
// Linux struct layouts, and an answer from -4095 to -1 that is minus a Linux errno. On macOS each
// call goes here instead. The shim does the work with libSystem and answers as Linux would. See
// shim.c for the list of calls and how each is answered.
//
// One entry point, rattle_linux_call, a `#[system_call]` routine's convention. Under the port's
// register map (rdi rsi rdx rcx r8 r9 rax r10 -> x0 x1 x2 x3 x4 x5 x6 x7) the arguments are in
// rdi, rsi, rdx, rcx, r8 and r9 (x0-x5), and the number is in rax (x6). A stub is
// `mov x6, #number; b _rattle_linux_call`. (P5.2 removed rattle_linux_syscall, the kernel's
// convention for the runtime's own `linux::call`: the macOS runtime makes its calls in threads.c,
// so nothing called it.)
//
// It follows AAPCS64, so they clobber x0-x18 and x30 as any C function does. A stub must save
// what the x86 routine contract promised to keep.
//
// Set RATTLE_SHIM_LOG=1 to log, on standard error, every call that is answered with ENOSYS and
// every request that the shim refuses only because it can't emulate it. RATTLE_SHIM_LOG=2 also
// traces every call and its answer.

#ifndef RATTLE_DARWIN_SHIM_H
#define RATTLE_DARWIN_SHIM_H

#ifdef __cplusplus
extern "C" {
#endif

// Every Linux x86-64 system call that Rattle's std, core and runtime can make: the numbers in
// compiler/backend/runtime/src/calls.rt (which std's os/linux.rt and intrinsics.rt name) and the
// SYS_ constants in compiler/backend/runtime/src/linux.rt. Several std names share one number,
// such as the 28 `setsockopt_*` names for 54; the shim tells them apart by their arguments.
#define RATTLE_LINUX_CALLS(X) \
    X(0, read) X(1, write) X(2, open) X(3, close) X(4, stat) X(5, fstat) X(6, lstat) X(7, poll) \
    X(8, lseek) X(9, mmap) X(11, munmap) X(13, rt_sigaction) X(14, rt_sigprocmask) X(16, ioctl) \
    X(17, pread64) X(18, pwrite64) X(19, readv) X(20, writev) X(21, access) X(22, pipe) \
    X(23, select) X(24, sched_yield) X(25, mremap) X(28, madvise) X(32, dup) X(33, dup2) \
    X(35, nanosleep) X(39, getpid) X(40, sendfile) X(41, socket) X(42, connect) X(43, accept) \
    X(44, sendto) X(45, recvfrom) X(46, sendmsg) X(47, recvmsg) X(48, shutdown) X(49, bind) \
    X(50, listen) X(51, getsockname) X(52, getpeername) X(53, socketpair) X(54, setsockopt) \
    X(55, getsockopt) X(56, clone) X(60, exit) X(63, uname) X(65, semop) X(66, semctl) \
    X(68, msgget) X(69, msgsnd) X(70, msgrcv) X(71, msgctl) X(72, fcntl) X(73, flock) \
    X(74, fsync) X(75, fdatasync) X(76, truncate) X(77, ftruncate) X(78, getdents) \
    X(79, getcwd) X(80, chdir) X(81, fchdir) X(82, rename) X(83, mkdir) X(84, rmdir) \
    X(86, link) X(87, unlink) X(88, symlink) X(89, readlink) X(90, chmod) X(91, fchmod) \
    X(92, chown) X(93, fchown) X(94, lchown) X(95, umask) X(96, gettimeofday) \
    X(97, getrlimit) X(98, getrusage) X(99, sysinfo) X(100, times) X(102, getuid) \
    X(103, syslog) X(104, getgid) X(107, geteuid) X(108, getegid) X(110, getppid) \
    X(111, getpgrp) X(112, setsid) X(115, getgroups) X(118, getresuid) X(120, getresgid) \
    X(121, getpgid) X(124, getsid) X(125, capget) X(126, capset) X(132, utime) X(133, mknod) \
    X(137, statfs) X(138, fstatfs) X(140, getpriority) X(141, setpriority) \
    X(143, sched_getparam) X(145, sched_getscheduler) X(146, sched_get_priority_max) \
    X(147, sched_get_priority_min) X(148, sched_rr_get_interval) X(157, prctl) \
    X(159, adjtimex) X(161, chroot) X(162, sync) X(164, settimeofday) X(170, sethostname) \
    X(171, setdomainname) X(179, quotactl) X(186, gettid) X(187, readahead) X(188, setxattr) \
    X(189, lsetxattr) X(190, fsetxattr) X(191, getxattr) X(192, lgetxattr) X(193, fgetxattr) \
    X(194, listxattr) X(195, llistxattr) X(196, flistxattr) X(197, removexattr) \
    X(198, lremovexattr) X(199, fremovexattr) X(201, time) X(202, futex) \
    X(204, sched_getaffinity) X(213, epoll_create) X(217, getdents64) X(220, semtimedop) \
    X(221, fadvise64) X(227, clock_settime) X(228, clock_gettime) X(229, clock_getres) \
    X(230, clock_nanosleep) X(231, exit_group) X(232, epoll_wait) X(233, epoll_ctl) \
    X(235, utimes) X(240, mq_open) X(241, mq_unlink) X(242, mq_timedsend) \
    X(243, mq_timedreceive) X(245, mq_getsetattr) X(250, keyctl) X(252, ioprio_get) \
    X(253, inotify_init) X(254, inotify_add_watch) X(255, inotify_rm_watch) X(257, openat) \
    X(258, mkdirat) X(259, mknodat) X(260, fchownat) X(261, futimesat) X(262, newfstatat) \
    X(263, unlinkat) X(264, renameat) X(265, linkat) X(266, symlinkat) X(267, readlinkat) \
    X(268, fchmodat) X(269, faccessat) X(270, pselect6) X(271, ppoll) X(275, splice) \
    X(276, tee) X(277, sync_file_range) X(280, utimensat) X(281, epoll_pwait) \
    X(283, timerfd_create) X(284, eventfd) X(285, fallocate) X(286, timerfd_settime) \
    X(287, timerfd_gettime) X(288, accept4) X(289, signalfd4) X(290, eventfd2) \
    X(291, epoll_create1) X(292, dup3) X(293, pipe2) X(294, inotify_init1) X(295, preadv) \
    X(296, pwritev) X(302, prlimit64) X(303, name_to_handle_at) X(305, clock_adjtime) \
    X(306, syncfs) X(309, getcpu) X(312, kcmp) X(315, sched_getattr) X(316, renameat2) \
    X(318, getrandom) X(319, memfd_create) X(326, copy_file_range) X(327, preadv2) \
    X(328, pwritev2) X(332, statx) X(434, pidfd_open) X(436, close_range) X(437, openat2) \
    X(439, faccessat2) X(441, epoll_pwait2) X(443, quotactl_fd) \
    X(444, landlock_create_ruleset) X(445, landlock_add_rule) X(446, landlock_restrict_self) \
    X(451, cachestat) X(452, fchmodat2) X(457, statmount) X(458, listmount) \
    X(459, lsm_get_self_attr) X(461, lsm_list_modules) X(463, setxattrat) X(464, getxattrat) \
    X(465, listxattrat) X(466, removexattrat) X(468, file_getattr) X(469, file_setattr)

enum {
#define RATTLE_LINUX_ENUM(number, name) RATTLE_LINUX_SYS_##name = number,
    RATTLE_LINUX_CALLS(RATTLE_LINUX_ENUM)
#undef RATTLE_LINUX_ENUM
    RATTLE_LINUX_SYS_LIMIT = 512
};

// The `#[system_call]` routine's convention: the number comes last, in x6.
long rattle_linux_call(long a0, long a1, long a2, long a3, long a4, long a5, long number);

// The name of a Linux system call, or NULL if the shim doesn't know the number.
const char *rattle_linux_call_name(long number);

// 1 if the shim emulates the call (perhaps only some of its requests), 0 if it always answers
// ENOSYS, and -1 if it doesn't know the number (and so also answers ENOSYS).
int rattle_linux_call_support(long number);

// The Linux errno for a Darwin errno. It is positive; a call's answer is minus it.
int rattle_linux_errno(int darwin_errno);

#ifdef __cplusplus
}
#endif

#endif
