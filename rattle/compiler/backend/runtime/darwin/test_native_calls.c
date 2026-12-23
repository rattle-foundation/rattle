// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
//
// Standalone test for native_calls.c — verifies that each Tier 1–3 wrapper compiles,
// links against libSystem, and returns correct results.
//
// Build and run:
//   cc -Wall -Wextra -O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2 -I darwin \
//      -I /tmp/rattle-arm64/rattle/compiler/backend/runtime/darwin \
//      test_native_calls.c darwin/native_calls.c \
//      /tmp/rattle-arm64/rattle/compiler/backend/runtime/darwin/shim.c \
//      -o test_native_calls && ./test_native_calls
//
// The shim is linked only for rattle_linux_errno(), which native_calls.c uses.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <dirent.h>
#include <pthread.h>
#include <sched.h>

#include "native_calls.h"

static int tests_passed = 0;
static int tests_failed = 0;

#define CHECK(name, cond) do { \
    if (cond) { \
        tests_passed++; \
    } else { \
        tests_failed++; \
        fprintf(stderr, "FAIL: %s (line %d)\n", name, __LINE__); \
    } \
} while(0)

int main(void) {
    printf("=== Native macOS syscall wrappers — Tier 1–3 tests ===\n\n");

    // --- getpid ---
    {
        long r = rattle_native_getpid(0, 0, 0, 0, 0, 0);
        CHECK("getpid returns positive", r > 0);
        CHECK("getpid matches libc", r == (long)getpid());
    }

    // --- getuid/geteuid/getgid/getegid ---
    {
        long uid = rattle_native_getuid(0, 0, 0, 0, 0, 0);
        long euid = rattle_native_geteuid(0, 0, 0, 0, 0, 0);
        long gid = rattle_native_getgid(0, 0, 0, 0, 0, 0);
        long egid = rattle_native_getegid(0, 0, 0, 0, 0, 0);
        CHECK("getuid >= 0", uid >= 0);
        CHECK("geteuid >= 0", euid >= 0);
        CHECK("getgid >= 0", gid >= 0);
        CHECK("getegid >= 0", egid >= 0);
        CHECK("getuid matches libc", uid == (long)getuid());
        CHECK("geteuid matches libc", euid == (long)geteuid());
    }

    // --- getppid ---
    {
        long ppid = rattle_native_getppid(0, 0, 0, 0, 0, 0);
        CHECK("getppid > 0", ppid > 0);
        CHECK("getppid matches libc", ppid == (long)getppid());
    }

    // --- getpgrp ---
    {
        long pgrp = rattle_native_getpgrp(0, 0, 0, 0, 0, 0);
        CHECK("getpgrp > 0", pgrp > 0);
    }

    // --- gettid ---
    {
        long tid = rattle_native_gettid(0, 0, 0, 0, 0, 0);
        CHECK("gettid returns pid", tid == (long)getpid());
    }

    // --- getcwd ---
    {
        char buf[1024];
        long r = rattle_native_getcwd((long)(uintptr_t)buf, 1024, 0, 0, 0, 0);
        CHECK("getcwd succeeds", r > 0);
        CHECK("getcwd matches libc", strcmp(buf, getcwd(NULL, 0)) == 0);
    }

    // --- umask ---
    {
        long old = rattle_native_umask(022, 0, 0, 0, 0, 0);
        long restored = rattle_native_umask(old, 0, 0, 0, 0, 0);
        CHECK("umask returns previous", restored == 022);
    }

    // --- pipe + read + write + close ---
    {
        int fds[2];
        long r = rattle_native_pipe((long)(uintptr_t)fds, 0, 0, 0, 0, 0);
        CHECK("pipe succeeds", r == 0);
        CHECK("pipe fds valid", fds[0] >= 0 && fds[1] >= 0);

        const char *msg = "hello native";
        long written = rattle_native_write((long)fds[1], (long)(uintptr_t)msg, strlen(msg), 0, 0, 0);
        CHECK("write succeeds", written == (long)strlen(msg));

        char buf[64] = {0};
        long readn = rattle_native_read((long)fds[0], (long)(uintptr_t)buf, sizeof(buf), 0, 0, 0);
        CHECK("read succeeds", readn == (long)strlen(msg));
        CHECK("read data matches", memcmp(buf, msg, strlen(msg)) == 0);

        long c0 = rattle_native_close((long)fds[0], 0, 0, 0, 0, 0);
        long c1 = rattle_native_close((long)fds[1], 0, 0, 0, 0, 0);
        CHECK("close read end", c0 == 0);
        CHECK("close write end", c1 == 0);
    }

    // --- dup + dup2 ---
    {
        int fds[2];
        rattle_native_pipe((long)(uintptr_t)fds, 0, 0, 0, 0, 0);
        long d = rattle_native_dup((long)fds[0], 0, 0, 0, 0, 0);
        CHECK("dup succeeds", d >= 0 && d != fds[0]);
        rattle_native_close(d, 0, 0, 0, 0, 0);

        long d2 = rattle_native_dup2((long)fds[0], 100, 0, 0, 0, 0);
        CHECK("dup2 succeeds", d2 == 100);
        rattle_native_close(100, 0, 0, 0, 0, 0);
        rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        rattle_native_close(fds[1], 0, 0, 0, 0, 0);
    }

    // --- lseek ---
    {
        char path[] = "/tmp/rattle_native_test_XXXXXX";
        int fd = mkstemp(path);
        write(fd, "abcdefgh", 8);

        long pos = rattle_native_lseek((long)fd, 4, SEEK_SET, 0, 0, 0);
        CHECK("lseek succeeds", pos == 4);

        char c;
        read(fd, &c, 1);
        CHECK("lseek positioned correctly", c == 'e');

        close(fd);
        unlink(path);
    }

    // --- fsync ---
    {
        char path[] = "/tmp/rattle_native_fsync_XXXXXX";
        int fd = mkstemp(path);
        write(fd, "data", 4);
        long r = rattle_native_fsync((long)fd, 0, 0, 0, 0, 0);
        CHECK("fsync succeeds", r == 0);
        close(fd);
        unlink(path);
    }

    // --- sync (no error possible) ---
    {
        long r = rattle_native_sync(0, 0, 0, 0, 0, 0);
        CHECK("sync succeeds", r == 0);
    }

    // --- sched_yield ---
    {
        long r = rattle_native_sched_yield(0, 0, 0, 0, 0, 0);
        CHECK("sched_yield succeeds", r == 0);
    }

    // --- uname ---
    {
        struct utsname u;
        long r = rattle_native_uname((long)(uintptr_t)&u, 0, 0, 0, 0, 0);
        CHECK("uname succeeds", r == 0);
        CHECK("uname sysname is Darwin", strcmp(u.sysname, "Darwin") == 0);
    }

    // --- getrlimit ---
    {
        struct rlimit rl;
        long r = rattle_native_getrlimit(RLIMIT_NOFILE, (long)(uintptr_t)&rl, 0, 0, 0, 0);
        CHECK("getrlimit succeeds", r == 0);
        CHECK("rlim_cur > 0", rl.rlim_cur > 0);
    }

    // --- getrusage ---
    {
        struct rusage ru;
        long r = rattle_native_getrusage(0, (long)(uintptr_t)&ru, 0, 0, 0, 0);
        CHECK("getrusage succeeds", r == 0);
    }

    // --- close bad fd returns negative errno ---
    {
        long r = rattle_native_close(99999, 0, 0, 0, 0, 0);
        CHECK("close bad fd returns negative", r < 0);
        // Linux EBADF = 9
        CHECK("close bad fd returns -EBADF", r == -9);
    }

    // --- read bad fd returns negative errno ---
    {
        char buf[1];
        long r = rattle_native_read(99999, (long)(uintptr_t)buf, 1, 0, 0, 0);
        CHECK("read bad fd returns negative", r < 0);
        CHECK("read bad fd returns -EBADF", r == -9);
    }

    // =====================================================================
    // Tier 2A: Files & naming tests
    // =====================================================================

    printf("\n--- Tier 2A: Files & naming ---\n\n");

    // --- open + close ---
    {
        char path[] = "/tmp/rattle_native_open_XXXXXX";
        int tfd = mkstemp(path);
        close(tfd);
        // Linux O_RDONLY = 0, O_WRONLY = 1, O_RDWR = 2
        // Linux O_CREAT = 0100 = 64, O_TRUNC = 01000 = 512
        long fd = rattle_native_open((long)(uintptr_t)path, 2 /*O_RDWR*/, 0, 0, 0, 0);
        CHECK("open succeeds", fd >= 0);
        if (fd >= 0) rattle_native_close(fd, 0, 0, 0, 0, 0);
        unlink(path);
    }

    // --- open with O_CREAT ---
    {
        const char *path = "/tmp/rattle_native_open_creat_test";
        unlink(path);
        // Linux O_CREAT=0100, O_WRONLY=1 → flags = 0101 = 65
        long fd = rattle_native_open((long)(uintptr_t)path, 65, 0644, 0, 0, 0);
        CHECK("open O_CREAT succeeds", fd >= 0);
        if (fd >= 0) {
            rattle_native_write(fd, (long)(uintptr_t)"test", 4, 0, 0, 0);
            rattle_native_close(fd, 0, 0, 0, 0, 0);
        }
        struct stat st;
        int sr = stat(path, &st);
        CHECK("open O_CREAT file exists", sr == 0);
        CHECK("open O_CREAT file has content", st.st_size == 4);
        unlink(path);
    }

    // --- openat with AT_FDCWD ---
    {
        const char *path = "/tmp/rattle_native_openat_test";
        unlink(path);
        // Linux AT_FDCWD = -100, O_CREAT|O_WRONLY = 65
        long fd = rattle_native_openat(-100, (long)(uintptr_t)path, 65, 0644, 0, 0);
        CHECK("openat AT_FDCWD succeeds", fd >= 0);
        if (fd >= 0) rattle_native_close(fd, 0, 0, 0, 0, 0);
        unlink(path);
    }

    // --- open nonexistent file returns -ENOENT ---
    {
        long fd = rattle_native_open((long)(uintptr_t)"/tmp/rattle_native_nonexistent_file_xyz",
                                     0 /*O_RDONLY*/, 0, 0, 0, 0);
        CHECK("open nonexistent returns -ENOENT", fd == -2);
    }

    // --- mkdir + rmdir ---
    {
        const char *dir = "/tmp/rattle_native_mkdir_test";
        rmdir(dir); // cleanup
        long r = rattle_native_mkdir((long)(uintptr_t)dir, 0755, 0, 0, 0, 0);
        CHECK("mkdir succeeds", r == 0);
        struct stat st;
        CHECK("mkdir dir exists", stat(dir, &st) == 0 && S_ISDIR(st.st_mode));

        long r2 = rattle_native_rmdir((long)(uintptr_t)dir, 0, 0, 0, 0, 0);
        CHECK("rmdir succeeds", r2 == 0);
        CHECK("rmdir dir gone", stat(dir, &st) != 0);
    }

    // --- mkdirat with AT_FDCWD ---
    {
        const char *dir = "/tmp/rattle_native_mkdirat_test";
        rmdir(dir);
        long r = rattle_native_mkdirat(-100, (long)(uintptr_t)dir, 0755, 0, 0, 0);
        CHECK("mkdirat succeeds", r == 0);
        struct stat st;
        CHECK("mkdirat dir exists", stat(dir, &st) == 0 && S_ISDIR(st.st_mode));
        rmdir(dir);
    }

    // --- rename ---
    {
        const char *src = "/tmp/rattle_native_rename_src";
        const char *dst = "/tmp/rattle_native_rename_dst";
        unlink(src); unlink(dst);
        int fd = open(src, O_CREAT | O_WRONLY, 0644);
        write(fd, "data", 4); close(fd);

        long r = rattle_native_rename((long)(uintptr_t)src, (long)(uintptr_t)dst, 0, 0, 0, 0);
        CHECK("rename succeeds", r == 0);
        struct stat st;
        CHECK("rename src gone", stat(src, &st) != 0);
        CHECK("rename dst exists", stat(dst, &st) == 0);
        unlink(dst);
    }

    // --- renameat with AT_FDCWD ---
    {
        const char *src = "/tmp/rattle_native_renameat_src";
        const char *dst = "/tmp/rattle_native_renameat_dst";
        unlink(src); unlink(dst);
        int fd = open(src, O_CREAT | O_WRONLY, 0644);
        write(fd, "d", 1); close(fd);

        long r = rattle_native_renameat(-100, (long)(uintptr_t)src,
                                        -100, (long)(uintptr_t)dst, 0, 0);
        CHECK("renameat succeeds", r == 0);
        struct stat st;
        CHECK("renameat dst exists", stat(dst, &st) == 0);
        unlink(dst);
    }

    // --- renameat2 with NOREPLACE ---
    {
        const char *src = "/tmp/rattle_native_renameat2_src";
        const char *dst = "/tmp/rattle_native_renameat2_dst";
        unlink(src); unlink(dst);
        int fd1 = open(src, O_CREAT | O_WRONLY, 0644);
        write(fd1, "a", 1); close(fd1);
        int fd2 = open(dst, O_CREAT | O_WRONLY, 0644);
        write(fd2, "b", 1); close(fd2);

        // NOREPLACE = 1 → should fail because dst exists
        long r = rattle_native_renameat2(-100, (long)(uintptr_t)src,
                                         -100, (long)(uintptr_t)dst, 1, 0);
        CHECK("renameat2 NOREPLACE fails on existing", r < 0);
        unlink(src); unlink(dst);
    }

    // --- unlink ---
    {
        const char *path = "/tmp/rattle_native_unlink_test";
        int fd = open(path, O_CREAT | O_WRONLY, 0644);
        close(fd);
        long r = rattle_native_unlink((long)(uintptr_t)path, 0, 0, 0, 0, 0);
        CHECK("unlink succeeds", r == 0);
        struct stat st;
        CHECK("unlink file gone", stat(path, &st) != 0);
    }

    // --- unlinkat ---
    {
        const char *path = "/tmp/rattle_native_unlinkat_test";
        int fd = open(path, O_CREAT | O_WRONLY, 0644);
        close(fd);
        long r = rattle_native_unlinkat(-100, (long)(uintptr_t)path, 0, 0, 0, 0);
        CHECK("unlinkat succeeds", r == 0);
    }

    // --- unlinkat with AT_REMOVEDIR ---
    {
        const char *dir = "/tmp/rattle_native_unlinkat_dir";
        mkdir(dir, 0755);
        // LAT_REMOVEDIR = 0x200
        long r = rattle_native_unlinkat(-100, (long)(uintptr_t)dir, 0x200, 0, 0, 0);
        CHECK("unlinkat AT_REMOVEDIR succeeds", r == 0);
    }

    // --- link (hard link) ---
    {
        const char *src = "/tmp/rattle_native_link_src";
        const char *dst = "/tmp/rattle_native_link_dst";
        unlink(src); unlink(dst);
        int fd = open(src, O_CREAT | O_WRONLY, 0644);
        close(fd);

        long r = rattle_native_link((long)(uintptr_t)src, (long)(uintptr_t)dst, 0, 0, 0, 0);
        CHECK("link succeeds", r == 0);
        struct stat st1, st2;
        stat(src, &st1); stat(dst, &st2);
        CHECK("link same inode", st1.st_ino == st2.st_ino);
        unlink(src); unlink(dst);
    }

    // --- linkat ---
    {
        const char *src = "/tmp/rattle_native_linkat_src";
        const char *dst = "/tmp/rattle_native_linkat_dst";
        unlink(src); unlink(dst);
        int fd = open(src, O_CREAT | O_WRONLY, 0644);
        close(fd);

        long r = rattle_native_linkat(-100, (long)(uintptr_t)src,
                                      -100, (long)(uintptr_t)dst, 0, 0);
        CHECK("linkat succeeds", r == 0);
        unlink(src); unlink(dst);
    }

    // --- symlink + readlink ---
    {
        const char *target = "/tmp/rattle_native_symlink_target";
        const char *lnk = "/tmp/rattle_native_symlink_link";
        unlink(target); unlink(lnk);
        int fd = open(target, O_CREAT | O_WRONLY, 0644);
        close(fd);

        long r = rattle_native_symlink((long)(uintptr_t)target, (long)(uintptr_t)lnk, 0, 0, 0, 0);
        CHECK("symlink succeeds", r == 0);

        char buf[256] = {0};
        long n = rattle_native_readlink((long)(uintptr_t)lnk, (long)(uintptr_t)buf, 256, 0, 0, 0);
        CHECK("readlink succeeds", n > 0);
        CHECK("readlink matches target", n == (long)strlen(target) &&
              memcmp(buf, target, (size_t)n) == 0);
        unlink(target); unlink(lnk);
    }

    // --- symlinkat + readlinkat ---
    {
        const char *target = "/tmp/rattle_native_symlinkat_target";
        const char *lnk = "/tmp/rattle_native_symlinkat_link";
        unlink(target); unlink(lnk);
        int fd = open(target, O_CREAT | O_WRONLY, 0644);
        close(fd);

        long r = rattle_native_symlinkat((long)(uintptr_t)target, -100,
                                         (long)(uintptr_t)lnk, 0, 0, 0);
        CHECK("symlinkat succeeds", r == 0);

        char buf[256] = {0};
        long n = rattle_native_readlinkat(-100, (long)(uintptr_t)lnk,
                                          (long)(uintptr_t)buf, 256, 0, 0);
        CHECK("readlinkat succeeds", n > 0);
        CHECK("readlinkat matches target", n == (long)strlen(target));
        unlink(target); unlink(lnk);
    }

    // --- readlink with bad size ---
    {
        char buf[1];
        long r = rattle_native_readlink((long)(uintptr_t)"/tmp", (long)(uintptr_t)buf, 0, 0, 0, 0);
        CHECK("readlink size=0 returns -EINVAL", r == -22);
        r = rattle_native_readlink((long)(uintptr_t)"/tmp", (long)(uintptr_t)buf, -1, 0, 0, 0);
        CHECK("readlink size<0 returns -EINVAL", r == -22);
    }

    // --- chmod + fchmod ---
    {
        char path[] = "/tmp/rattle_native_chmod_XXXXXX";
        int fd = mkstemp(path);
        close(fd);

        long r = rattle_native_chmod((long)(uintptr_t)path, 0600, 0, 0, 0, 0);
        CHECK("chmod succeeds", r == 0);
        struct stat st;
        stat(path, &st);
        CHECK("chmod mode correct", (st.st_mode & 07777) == 0600);

        fd = open(path, O_RDONLY);
        r = rattle_native_fchmod((long)fd, 0644, 0, 0, 0, 0);
        CHECK("fchmod succeeds", r == 0);
        fstat(fd, &st);
        CHECK("fchmod mode correct", (st.st_mode & 07777) == 0644);
        close(fd);
        unlink(path);
    }

    // --- fchmodat ---
    {
        const char *path = "/tmp/rattle_native_fchmodat_test";
        int fd = open(path, O_CREAT | O_WRONLY, 0644);
        close(fd);

        long r = rattle_native_fchmodat(-100, (long)(uintptr_t)path, 0600, 0, 0, 0);
        CHECK("fchmodat succeeds", r == 0);
        struct stat st;
        stat(path, &st);
        CHECK("fchmodat mode correct", (st.st_mode & 07777) == 0600);
        unlink(path);
    }

    // --- chown + fchown + lchown (uid/gid -1 = no change) ---
    {
        char path[] = "/tmp/rattle_native_chown_XXXXXX";
        int fd = mkstemp(path);
        struct stat st;
        fstat(fd, &st);
        uid_t myuid = st.st_uid;
        gid_t mygid = st.st_gid;

        // chown with same uid/gid (should succeed for owner)
        long r = rattle_native_chown((long)(uintptr_t)path, myuid, mygid, 0, 0, 0);
        CHECK("chown succeeds", r == 0);

        // fchown with same uid/gid
        r = rattle_native_fchown((long)fd, myuid, mygid, 0, 0, 0);
        CHECK("fchown succeeds", r == 0);

        // lchown with same uid/gid
        r = rattle_native_lchown((long)(uintptr_t)path, myuid, mygid, 0, 0, 0);
        CHECK("lchown succeeds", r == 0);

        close(fd);
        unlink(path);
    }

    // --- fchownat ---
    {
        const char *path = "/tmp/rattle_native_fchownat_test";
        int fd = open(path, O_CREAT | O_WRONLY, 0644);
        struct stat st;
        fstat(fd, &st);
        close(fd);

        long r = rattle_native_fchownat(-100, (long)(uintptr_t)path,
                                        st.st_uid, st.st_gid, 0, 0);
        CHECK("fchownat succeeds", r == 0);
        unlink(path);
    }

    // --- truncate + ftruncate ---
    {
        const char *path = "/tmp/rattle_native_truncate_test";
        int fd = open(path, O_CREAT | O_WRONLY, 0644);
        write(fd, "0123456789", 10);
        close(fd);

        long r = rattle_native_truncate((long)(uintptr_t)path, 5, 0, 0, 0, 0);
        CHECK("truncate succeeds", r == 0);
        struct stat st;
        stat(path, &st);
        CHECK("truncate size=5", st.st_size == 5);

        fd = open(path, O_RDWR);
        r = rattle_native_ftruncate((long)fd, 2, 0, 0, 0, 0);
        CHECK("ftruncate succeeds", r == 0);
        fstat(fd, &st);
        CHECK("ftruncate size=2", st.st_size == 2);
        close(fd);

        // negative size should return -EINVAL
        r = rattle_native_truncate((long)(uintptr_t)path, -1, 0, 0, 0, 0);
        CHECK("truncate negative returns -EINVAL", r == -22);
        r = rattle_native_ftruncate(99999, -1, 0, 0, 0, 0);
        CHECK("ftruncate negative returns -EINVAL", r == -22);

        unlink(path);
    }

    // --- access ---
    {
        long r = rattle_native_access((long)(uintptr_t)"/tmp", 0 /*F_OK*/, 0, 0, 0, 0);
        CHECK("access /tmp F_OK succeeds", r == 0);

        r = rattle_native_access((long)(uintptr_t)"/tmp", 4 /*R_OK*/, 0, 0, 0, 0);
        CHECK("access /tmp R_OK succeeds", r == 0);

        r = rattle_native_access((long)(uintptr_t)"/tmp/rattle_nonexistent_xyz",
                                 0, 0, 0, 0, 0);
        CHECK("access nonexistent returns -ENOENT", r == -2);
    }

    // --- faccessat ---
    {
        long r = rattle_native_faccessat(-100, (long)(uintptr_t)"/tmp", 0, 0, 0, 0);
        CHECK("faccessat /tmp succeeds", r == 0);
    }

    // --- faccessat2 with AT_EACCESS ---
    {
        // LAT_EACCESS = 0x200
        long r = rattle_native_faccessat2(-100, (long)(uintptr_t)"/tmp", 0, 0x200, 0, 0);
        CHECK("faccessat2 AT_EACCESS succeeds", r == 0);
    }

    // --- access with invalid mode ---
    {
        long r = rattle_native_access((long)(uintptr_t)"/tmp", 8, 0, 0, 0, 0);
        CHECK("access invalid mode returns -EINVAL", r == -22);
    }

    // =====================================================================
    // Tier 2B: Extended attributes tests
    // =====================================================================

    printf("\n--- Tier 2B: Extended attributes ---\n\n");

    // --- setxattr + getxattr + listxattr + removexattr ---
    {
        char path[] = "/tmp/rattle_native_xattr_XXXXXX";
        int fd = mkstemp(path);
        close(fd);

        const char *name = "com.rattle.test";
        const char *val = "hello_xattr";
        size_t vlen = strlen(val);

        // setxattr (flags=0 → create or replace)
        long r = rattle_native_setxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                                        (long)(uintptr_t)val, (long)vlen, 0, 0);
        CHECK("setxattr succeeds", r == 0);

        // getxattr — query size first (buf=NULL, size=0)
        char buf[64] = {0};
        r = rattle_native_getxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                                   (long)(uintptr_t)buf, 64, 0, 0);
        CHECK("getxattr succeeds", r == (long)vlen);
        CHECK("getxattr data matches", memcmp(buf, val, vlen) == 0);

        // listxattr
        char list[256] = {0};
        r = rattle_native_listxattr((long)(uintptr_t)path, (long)(uintptr_t)list, 256, 0, 0, 0);
        CHECK("listxattr succeeds", r > 0);
        // The list should contain our attribute name
        int found = 0;
        for (long i = 0; i < r; ) {
            if (strcmp(list + i, name) == 0) { found = 1; break; }
            i += (long)strlen(list + i) + 1;
        }
        CHECK("listxattr contains our attr", found);

        // removexattr
        r = rattle_native_removexattr((long)(uintptr_t)path, (long)(uintptr_t)name, 0, 0, 0, 0);
        CHECK("removexattr succeeds", r == 0);

        // getxattr after remove should fail (ENODATA = 61 on Linux)
        r = rattle_native_getxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                                   (long)(uintptr_t)buf, 64, 0, 0);
        CHECK("getxattr after remove returns -ENODATA", r == -61);

        unlink(path);
    }

    // --- fsetxattr + fgetxattr + flistxattr + fremovexattr ---
    {
        char path[] = "/tmp/rattle_native_fxattr_XXXXXX";
        int fd = mkstemp(path);

        const char *name = "com.rattle.ftest";
        const char *val = "fd_xattr";
        size_t vlen = strlen(val);

        long r = rattle_native_fsetxattr((long)fd, (long)(uintptr_t)name,
                                         (long)(uintptr_t)val, (long)vlen, 0, 0);
        CHECK("fsetxattr succeeds", r == 0);

        char buf[64] = {0};
        r = rattle_native_fgetxattr((long)fd, (long)(uintptr_t)name,
                                    (long)(uintptr_t)buf, 64, 0, 0);
        CHECK("fgetxattr succeeds", r == (long)vlen);
        CHECK("fgetxattr data matches", memcmp(buf, val, vlen) == 0);

        char list[256] = {0};
        r = rattle_native_flistxattr((long)fd, (long)(uintptr_t)list, 256, 0, 0, 0);
        CHECK("flistxattr succeeds", r > 0);

        r = rattle_native_fremovexattr((long)fd, (long)(uintptr_t)name, 0, 0, 0, 0);
        CHECK("fremovexattr succeeds", r == 0);

        close(fd);
        unlink(path);
    }

    // --- setxattr with XATTR_CREATE flag on existing attr ---
    {
        char path[] = "/tmp/rattle_native_xattr_flag_XXXXXX";
        int fd = mkstemp(path);
        close(fd);

        const char *name = "com.rattle.flagtest";
        const char *val = "v1";

        // First set succeeds
        rattle_native_setxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                               (long)(uintptr_t)val, 2, 0, 0);

        // XATTR_CREATE=1 should fail because attr already exists
        long r = rattle_native_setxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                                        (long)(uintptr_t)"v2", 2, 1, 0);
        CHECK("setxattr XATTR_CREATE on existing fails", r < 0);

        // XATTR_REPLACE=2 should succeed
        r = rattle_native_setxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                                   (long)(uintptr_t)"v3", 2, 2, 0);
        CHECK("setxattr XATTR_REPLACE succeeds", r == 0);

        // Invalid flags (bit 2+)
        r = rattle_native_setxattr((long)(uintptr_t)path, (long)(uintptr_t)name,
                                   (long)(uintptr_t)"v4", 2, 4, 0);
        CHECK("setxattr invalid flags returns -EINVAL", r == -22);

        unlink(path);
    }

    // =====================================================================
    // Tier 2D: Timing tests
    // =====================================================================

    printf("\n--- Tier 2D: Timing ---\n\n");

    // --- clock_gettime CLOCK_REALTIME (Linux id=0) ---
    {
        struct timespec t;
        long r = rattle_native_clock_gettime(0, (long)(uintptr_t)&t, 0, 0, 0, 0);
        CHECK("clock_gettime REALTIME succeeds", r == 0);
        CHECK("clock_gettime REALTIME sec > 0", t.tv_sec > 1700000000);  // After 2023
        CHECK("clock_gettime REALTIME nsec valid", t.tv_nsec >= 0 && t.tv_nsec < 1000000000);
    }

    // --- clock_gettime CLOCK_MONOTONIC (Linux id=1) ---
    {
        struct timespec t1, t2;
        rattle_native_clock_gettime(1, (long)(uintptr_t)&t1, 0, 0, 0, 0);
        rattle_native_clock_gettime(1, (long)(uintptr_t)&t2, 0, 0, 0, 0);
        long r = (t2.tv_sec > t1.tv_sec) ||
                 (t2.tv_sec == t1.tv_sec && t2.tv_nsec >= t1.tv_nsec);
        CHECK("clock_gettime MONOTONIC is monotonic", r);
    }

    // --- clock_gettime invalid clock ---
    {
        struct timespec t;
        long r = rattle_native_clock_gettime(99, (long)(uintptr_t)&t, 0, 0, 0, 0);
        CHECK("clock_gettime invalid clock returns -EINVAL", r == -22);
    }

    // --- clock_getres ---
    {
        struct timespec t;
        long r = rattle_native_clock_getres(0, (long)(uintptr_t)&t, 0, 0, 0, 0);
        CHECK("clock_getres succeeds", r == 0);
        CHECK("clock_getres nsec > 0", t.tv_nsec > 0 || t.tv_sec > 0);

        // With NULL output
        r = rattle_native_clock_getres(1, 0, 0, 0, 0, 0);
        CHECK("clock_getres with NULL succeeds", r == 0);
    }

    // --- clock_nanosleep relative (small sleep) ---
    {
        struct timespec req = { 0, 1000000 };  // 1ms
        struct timespec before, after;
        rattle_native_clock_gettime(1, (long)(uintptr_t)&before, 0, 0, 0, 0);
        long r = rattle_native_clock_nanosleep(0, 0, (long)(uintptr_t)&req, 0, 0, 0);
        rattle_native_clock_gettime(1, (long)(uintptr_t)&after, 0, 0, 0, 0);
        CHECK("clock_nanosleep relative succeeds", r == 0);
        // Should have slept at least ~1ms
        long elapsed_ns = (after.tv_sec - before.tv_sec) * 1000000000L +
                          (after.tv_nsec - before.tv_nsec);
        CHECK("clock_nanosleep slept >= 500us", elapsed_ns >= 500000);
    }

    // --- clock_nanosleep rejects CPUTIME clocks ---
    {
        struct timespec req = { 0, 1000000 };
        long r = rattle_native_clock_nanosleep(2, 0, (long)(uintptr_t)&req, 0, 0, 0);
        CHECK("clock_nanosleep PROCESS_CPUTIME returns -EINVAL", r == -22);
        r = rattle_native_clock_nanosleep(3, 0, (long)(uintptr_t)&req, 0, 0, 0);
        CHECK("clock_nanosleep THREAD_CPUTIME returns -EINVAL", r == -22);
    }

    // --- gettimeofday ---
    {
        struct { int64_t sec, usec; } tv;
        long r = rattle_native_gettimeofday((long)(uintptr_t)&tv, 0, 0, 0, 0, 0);
        CHECK("gettimeofday succeeds", r == 0);
        CHECK("gettimeofday sec > 2023", tv.sec > 1700000000);
        CHECK("gettimeofday usec valid", tv.usec >= 0 && tv.usec < 1000000);
    }

    // --- time ---
    {
        long now = rattle_native_time(0, 0, 0, 0, 0, 0);
        CHECK("time returns > 2023", now > 1700000000);

        int64_t out = 0;
        long now2 = rattle_native_time((long)(uintptr_t)&out, 0, 0, 0, 0, 0);
        CHECK("time with output matches return", now2 == (long)out);
    }

    // --- times ---
    {
        struct { long tms_utime, tms_stime, tms_cutime, tms_cstime; } t;
        long r = rattle_native_times((long)(uintptr_t)&t, 0, 0, 0, 0, 0);
        CHECK("times returns > 0", r > 0);
        CHECK("times utime >= 0", t.tms_utime >= 0);
        CHECK("times stime >= 0", t.tms_stime >= 0);
    }

    // =====================================================================
    // Tier 2F: Misc tests
    // =====================================================================

    printf("\n--- Tier 2F: Misc ---\n\n");

    // --- dup3 basic ---
    {
        int fds[2];
        rattle_native_pipe((long)(uintptr_t)fds, 0, 0, 0, 0, 0);
        long d = rattle_native_dup3((long)fds[0], 200, 0, 0, 0, 0);
        CHECK("dup3 succeeds", d == 200);
        rattle_native_close(200, 0, 0, 0, 0, 0);
        rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        rattle_native_close(fds[1], 0, 0, 0, 0, 0);
    }

    // --- dup3 with O_CLOEXEC ---
    {
        int fds[2];
        rattle_native_pipe((long)(uintptr_t)fds, 0, 0, 0, 0, 0);
        // LO_CLOEXEC = 02000000
        long d = rattle_native_dup3((long)fds[0], 201, 02000000, 0, 0, 0);
        CHECK("dup3 O_CLOEXEC succeeds", d == 201);
        // Verify CLOEXEC is set
        int flags = fcntl(201, F_GETFD);
        CHECK("dup3 O_CLOEXEC flag set", flags & FD_CLOEXEC);
        rattle_native_close(201, 0, 0, 0, 0, 0);
        rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        rattle_native_close(fds[1], 0, 0, 0, 0, 0);
    }

    // --- dup3 same fd returns -EINVAL ---
    {
        int fds[2];
        rattle_native_pipe((long)(uintptr_t)fds, 0, 0, 0, 0, 0);
        long d = rattle_native_dup3((long)fds[0], (long)fds[0], 0, 0, 0, 0);
        CHECK("dup3 same fd returns -EINVAL", d == -22);
        rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        rattle_native_close(fds[1], 0, 0, 0, 0, 0);
    }

    // --- dup3 invalid flags returns -EINVAL ---
    {
        int fds[2];
        rattle_native_pipe((long)(uintptr_t)fds, 0, 0, 0, 0, 0);
        // flags with bits other than O_CLOEXEC
        long d = rattle_native_dup3((long)fds[0], 202, 0x1, 0, 0, 0);
        CHECK("dup3 invalid flags returns -EINVAL", d == -22);
        rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        rattle_native_close(fds[1], 0, 0, 0, 0, 0);
    }

    // --- dup3 bad fd returns -EBADF ---
    {
        long d = rattle_native_dup3(99999, 203, 0, 0, 0, 0);
        CHECK("dup3 bad fd returns -EBADF", d == -9);
    }

    // --- syncfs ---
    {
        char path[] = "/tmp/rattle_native_syncfs_XXXXXX";
        int fd = mkstemp(path);
        write(fd, "data", 4);

        long r = rattle_native_syncfs((long)fd, 0, 0, 0, 0, 0);
        CHECK("syncfs succeeds", r == 0);

        close(fd);
        unlink(path);
    }

    // --- syncfs bad fd returns -EBADF ---
    {
        long r = rattle_native_syncfs(99999, 0, 0, 0, 0, 0);
        CHECK("syncfs bad fd returns -EBADF", r == -9);
    }

    // --- chroot (non-root should fail with -EPERM) ---
    {
        if (getuid() != 0) {
            long r = rattle_native_chroot((long)(uintptr_t)"/tmp", 0, 0, 0, 0, 0);
            CHECK("chroot as non-root returns -EPERM", r == -1);
        } else {
            // If running as root, chroot to /tmp should succeed (but we won't
            // actually do it in tests to avoid trapping ourselves).
            tests_passed++;  // skip
        }
    }

    // --- chroot nonexistent path ---
    {
        long r = rattle_native_chroot((long)(uintptr_t)"/nonexistent_rattle_xyz", 0, 0, 0, 0, 0);
        CHECK("chroot nonexistent returns negative", r < 0);
    }

    // =====================================================================
    // Tier 2E: Polling tests
    // =====================================================================

    printf("\n--- Tier 2E: Polling ---\n\n");

    // --- poll: pipe with data ready ---
    {
        int fds[2];
        pipe(fds);
        write(fds[1], "x", 1);

        struct pollfd pfd = { .fd = fds[0], .events = POLLIN, .revents = 0 };
        long r = rattle_native_poll((long)(uintptr_t)&pfd, 1, 0 /*no wait*/, 0, 0, 0);
        CHECK("poll returns 1 for ready fd", r == 1);
        CHECK("poll POLLIN set", pfd.revents & POLLIN);

        close(fds[0]); close(fds[1]);
    }

    // --- poll: timeout with no data ---
    {
        int fds[2];
        pipe(fds);

        struct pollfd pfd = { .fd = fds[0], .events = POLLIN, .revents = 0 };
        long r = rattle_native_poll((long)(uintptr_t)&pfd, 1, 0 /*instant*/, 0, 0, 0);
        CHECK("poll returns 0 on timeout", r == 0);

        close(fds[0]); close(fds[1]);
    }

    // --- poll: empty set ---
    {
        long r = rattle_native_poll(0, 0, 0, 0, 0, 0);
        CHECK("poll empty set succeeds", r == 0);
    }

    // --- ppoll: pipe with data, no timeout ---
    {
        int fds[2];
        pipe(fds);
        write(fds[1], "y", 1);

        struct pollfd pfd = { .fd = fds[0], .events = POLLIN, .revents = 0 };
        struct timespec ts = { 0, 0 };  // instant timeout
        long r = rattle_native_ppoll((long)(uintptr_t)&pfd, 1,
                                     (long)(uintptr_t)&ts, 0, 0, 0);
        CHECK("ppoll returns 1 for ready fd", r == 1);
        CHECK("ppoll POLLIN set", pfd.revents & POLLIN);

        close(fds[0]); close(fds[1]);
    }

    // --- ppoll: with signal mask (no mask pointer = NULL) ---
    {
        int fds[2];
        pipe(fds);

        struct pollfd pfd = { .fd = fds[0], .events = POLLIN, .revents = 0 };
        struct timespec ts = { 0, 0 };
        long r = rattle_native_ppoll((long)(uintptr_t)&pfd, 1,
                                     (long)(uintptr_t)&ts, 0, 0, 0);
        CHECK("ppoll with NULL mask succeeds", r >= 0);

        close(fds[0]); close(fds[1]);
    }

    // --- ppoll: with signal mask ---
    {
        int fds[2];
        pipe(fds);

        struct pollfd pfd = { .fd = fds[0], .events = POLLIN, .revents = 0 };
        struct timespec ts = { 0, 0 };
        // Linux sigset: block nothing (0)
        uint64_t sigmask = 0;
        long r = rattle_native_ppoll((long)(uintptr_t)&pfd, 1,
                                     (long)(uintptr_t)&ts,
                                     (long)(uintptr_t)&sigmask, 8, 0);
        CHECK("ppoll with empty sigmask succeeds", r >= 0);

        close(fds[0]); close(fds[1]);
    }

    // --- ppoll: invalid timespec ---
    {
        struct pollfd pfd = { .fd = 0, .events = POLLIN, .revents = 0 };
        struct timespec ts = { 0, -1 };  // invalid nsec
        long r = rattle_native_ppoll((long)(uintptr_t)&pfd, 1,
                                     (long)(uintptr_t)&ts, 0, 0, 0);
        CHECK("ppoll invalid timespec returns -EINVAL", r == -22);
    }

    // --- select: pipe with data ---
    {
        int fds[2];
        pipe(fds);
        write(fds[1], "z", 1);

        fd_set readfds;
        FD_ZERO(&readfds);
        FD_SET(fds[0], &readfds);
        // Linux timeval: { int64_t sec, int64_t usec } — instant timeout
        int64_t tv[2] = { 0, 0 };
        long r = rattle_native_select(fds[0] + 1, (long)(uintptr_t)&readfds,
                                      0, 0, (long)(uintptr_t)tv, 0);
        CHECK("select returns 1 for ready fd", r == 1);
        CHECK("select fd is set", FD_ISSET(fds[0], &readfds));

        close(fds[0]); close(fds[1]);
    }

    // --- select: timeout ---
    {
        int fds[2];
        pipe(fds);

        fd_set readfds;
        FD_ZERO(&readfds);
        FD_SET(fds[0], &readfds);
        int64_t tv[2] = { 0, 0 };
        long r = rattle_native_select(fds[0] + 1, (long)(uintptr_t)&readfds,
                                      0, 0, (long)(uintptr_t)tv, 0);
        CHECK("select returns 0 on timeout", r == 0);

        close(fds[0]); close(fds[1]);
    }

    // --- select: NULL timeout (would block forever, use with ready fd) ---
    {
        int fds[2];
        pipe(fds);
        write(fds[1], "w", 1);

        fd_set readfds;
        FD_ZERO(&readfds);
        FD_SET(fds[0], &readfds);
        long r = rattle_native_select(fds[0] + 1, (long)(uintptr_t)&readfds,
                                      0, 0, 0, 0);
        CHECK("select with NULL timeout and ready fd returns 1", r == 1);

        close(fds[0]); close(fds[1]);
    }

    // --- select: invalid nfds ---
    {
        long r = rattle_native_select(-1, 0, 0, 0, 0, 0);
        CHECK("select negative nfds returns -EINVAL", r == -22);
    }

    // --- pselect6: pipe with data ---
    {
        int fds[2];
        pipe(fds);
        write(fds[1], "v", 1);

        fd_set readfds;
        FD_ZERO(&readfds);
        FD_SET(fds[0], &readfds);
        struct timespec ts = { 0, 0 };
        long r = rattle_native_pselect6(fds[0] + 1, (long)(uintptr_t)&readfds,
                                        0, 0, (long)(uintptr_t)&ts, 0);
        CHECK("pselect6 returns 1 for ready fd", r == 1);

        close(fds[0]); close(fds[1]);
    }

    // --- pselect6: with sigmask pair ---
    {
        int fds[2];
        pipe(fds);
        write(fds[1], "u", 1);

        fd_set readfds;
        FD_ZERO(&readfds);
        FD_SET(fds[0], &readfds);
        struct timespec ts = { 0, 0 };
        // pair: { sigmask_ptr, sigmask_size=8 }
        uint64_t sigmask = 0;  // empty mask
        uint64_t pair[2] = { (uint64_t)(uintptr_t)&sigmask, 8 };
        long r = rattle_native_pselect6(fds[0] + 1, (long)(uintptr_t)&readfds,
                                        0, 0, (long)(uintptr_t)&ts,
                                        (long)(uintptr_t)pair);
        CHECK("pselect6 with sigmask succeeds", r == 1);

        close(fds[0]); close(fds[1]);
    }

    // --- pselect6: invalid nfds ---
    {
        long r = rattle_native_pselect6(-1, 0, 0, 0, 0, 0);
        CHECK("pselect6 negative nfds returns -EINVAL", r == -22);
    }

    // --- pselect6: invalid timespec ---
    {
        fd_set readfds;
        FD_ZERO(&readfds);
        struct timespec ts = { -1, 0 };
        long r = rattle_native_pselect6(1, (long)(uintptr_t)&readfds,
                                        0, 0, (long)(uintptr_t)&ts, 0);
        CHECK("pselect6 invalid timespec returns -EINVAL", r == -22);
    }

    // =====================================================================
    // Tier 2C: Network tests
    // =====================================================================

    printf("\n--- Tier 2C: Network ---\n\n");

    // --- socket: TCP ---
    {
        // Linux: AF_INET=2, SOCK_STREAM=1
        long fd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        CHECK("socket TCP succeeds", fd >= 0);
        if (fd >= 0) rattle_native_close(fd, 0, 0, 0, 0, 0);
    }

    // --- socket: UDP ---
    {
        // Linux: AF_INET=2, SOCK_DGRAM=2
        long fd = rattle_native_socket(2, 2, 0, 0, 0, 0);
        CHECK("socket UDP succeeds", fd >= 0);
        if (fd >= 0) rattle_native_close(fd, 0, 0, 0, 0, 0);
    }

    // --- socket: with CLOEXEC ---
    {
        // Linux: SOCK_STREAM|SOCK_CLOEXEC = 1 | 02000000
        long fd = rattle_native_socket(2, 1 | 02000000, 0, 0, 0, 0);
        CHECK("socket CLOEXEC succeeds", fd >= 0);
        if (fd >= 0) {
            int flags = fcntl((int)fd, F_GETFD);
            CHECK("socket CLOEXEC flag set", flags & FD_CLOEXEC);
            rattle_native_close(fd, 0, 0, 0, 0, 0);
        }
    }

    // --- socket: invalid family ---
    {
        long fd = rattle_native_socket(99, 1, 0, 0, 0, 0);
        CHECK("socket invalid family returns -EAFNOSUPPORT", fd == -97);
    }

    // --- socketpair ---
    {
        // Linux: AF_UNIX=1, SOCK_STREAM=1
        int fds[2] = {-1, -1};
        long r = rattle_native_socketpair(1, 1, 0, (long)(uintptr_t)fds, 0, 0);
        CHECK("socketpair succeeds", r == 0);
        CHECK("socketpair fds valid", fds[0] >= 0 && fds[1] >= 0);

        // Write on one, read on other
        write(fds[0], "sp", 2);
        char buf[8] = {0};
        ssize_t n = read(fds[1], buf, sizeof buf);
        CHECK("socketpair data crosses", n == 2 && memcmp(buf, "sp", 2) == 0);

        close(fds[0]); close(fds[1]);
    }

    // --- bind + listen + connect + accept + getsockname + getpeername + shutdown ---
    {
        // Create a TCP server socket
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        CHECK("server socket created", sfd >= 0);

        // Linux sockaddr_in: { u16 family=2, u16 port, u32 addr, u8 zero[8] }
        unsigned char sa[16];
        memset(sa, 0, sizeof sa);
        uint16_t fam = 2;  // AF_INET on Linux
        memcpy(sa, &fam, 2);
        // port 0 (auto-assign), addr 127.0.0.1
        uint16_t port = 0;
        memcpy(sa + 2, &port, 2);
        uint32_t addr = htonl(INADDR_LOOPBACK);
        memcpy(sa + 4, &addr, 4);

        long r = rattle_native_bind(sfd, (long)(uintptr_t)sa, 16, 0, 0, 0);
        CHECK("bind succeeds", r == 0);

        r = rattle_native_listen(sfd, 5, 0, 0, 0, 0);
        CHECK("listen succeeds", r == 0);

        // Get the assigned port via getsockname
        unsigned char got_sa[16];
        uint32_t got_len = 16;
        r = rattle_native_getsockname(sfd, (long)(uintptr_t)got_sa,
                                       (long)(uintptr_t)&got_len, 0, 0, 0);
        CHECK("getsockname succeeds", r == 0);
        CHECK("getsockname family is AF_INET", got_sa[0] == 2 && got_sa[1] == 0);
        uint16_t bound_port;
        memcpy(&bound_port, got_sa + 2, 2);
        CHECK("getsockname port non-zero", bound_port != 0);

        // Create client socket and connect
        long cfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        unsigned char csa[16];
        memset(csa, 0, sizeof csa);
        memcpy(csa, &fam, 2);
        memcpy(csa + 2, &bound_port, 2);
        memcpy(csa + 4, &addr, 4);
        r = rattle_native_connect(cfd, (long)(uintptr_t)csa, 16, 0, 0, 0);
        CHECK("connect succeeds", r == 0);

        // Accept on server
        unsigned char peer_sa[16];
        uint32_t peer_len = 16;
        long afd = rattle_native_accept(sfd, (long)(uintptr_t)peer_sa,
                                         (long)(uintptr_t)&peer_len, 0, 0, 0);
        CHECK("accept succeeds", afd >= 0);

        // getpeername on accepted socket
        unsigned char pn_sa[16];
        uint32_t pn_len = 16;
        r = rattle_native_getpeername(afd, (long)(uintptr_t)pn_sa,
                                      (long)(uintptr_t)&pn_len, 0, 0, 0);
        CHECK("getpeername succeeds", r == 0);

        // Send data via sendto (no dest addr for connected socket)
        const char *msg = "net_test";
        long sent = rattle_native_sendto(cfd, (long)(uintptr_t)msg, 8, 0, 0, 0);
        CHECK("sendto succeeds", sent == 8);

        // Receive via recvfrom
        char rbuf[32] = {0};
        long rcvd = rattle_native_recvfrom(afd, (long)(uintptr_t)rbuf, sizeof rbuf, 0, 0, 0);
        CHECK("recvfrom succeeds", rcvd == 8);
        CHECK("recvfrom data matches", memcmp(rbuf, msg, 8) == 0);

        // Shutdown
        r = rattle_native_shutdown(cfd, 2 /*SHUT_RDWR*/, 0, 0, 0, 0);
        CHECK("shutdown succeeds", r == 0);

        rattle_native_close(afd, 0, 0, 0, 0, 0);
        rattle_native_close(cfd, 0, 0, 0, 0, 0);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- accept4 with SOCK_CLOEXEC ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        unsigned char sa[16];
        memset(sa, 0, sizeof sa);
        uint16_t fam = 2;
        memcpy(sa, &fam, 2);
        uint32_t addr = htonl(INADDR_LOOPBACK);
        memcpy(sa + 4, &addr, 4);
        rattle_native_bind(sfd, (long)(uintptr_t)sa, 16, 0, 0, 0);
        rattle_native_listen(sfd, 5, 0, 0, 0, 0);

        unsigned char got_sa[16];
        uint32_t got_len = 16;
        rattle_native_getsockname(sfd, (long)(uintptr_t)got_sa,
                                  (long)(uintptr_t)&got_len, 0, 0, 0);
        uint16_t port;
        memcpy(&port, got_sa + 2, 2);

        long cfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        unsigned char csa[16];
        memset(csa, 0, sizeof csa);
        memcpy(csa, &fam, 2);
        memcpy(csa + 2, &port, 2);
        memcpy(csa + 4, &addr, 4);
        rattle_native_connect(cfd, (long)(uintptr_t)csa, 16, 0, 0, 0);

        // accept4 with LSOCK_CLOEXEC = 02000000
        long afd = rattle_native_accept4(sfd, 0, 0, 02000000, 0, 0);
        CHECK("accept4 succeeds", afd >= 0);
        if (afd >= 0) {
            int flags = fcntl((int)afd, F_GETFD);
            CHECK("accept4 CLOEXEC flag set", flags & FD_CLOEXEC);
            rattle_native_close(afd, 0, 0, 0, 0, 0);
        }

        rattle_native_close(cfd, 0, 0, 0, 0, 0);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- sendmsg + recvmsg via socketpair ---
    {
        int fds[2];
        rattle_native_socketpair(1, 1, 0, (long)(uintptr_t)fds, 0, 0);

        // Build a Linux msghdr: { name, name_size, padding, iov, iov_count,
        //                          control, control_size, flags, padding2 }
        const char *data = "msgtest";
        struct iovec iov = { .iov_base = (void *)data, .iov_len = 7 };

        // native_lx_msghdr: 56 bytes
        uint64_t msghdr[7];
        memset(msghdr, 0, sizeof msghdr);
        msghdr[2] = (uint64_t)(uintptr_t)&iov;  // iov
        msghdr[3] = 1;                            // iov_count

        long sent = rattle_native_sendmsg(fds[0], (long)(uintptr_t)msghdr, 0, 0, 0, 0);
        CHECK("sendmsg succeeds", sent == 7);

        // Receive
        char rbuf[32] = {0};
        struct iovec riov = { .iov_base = rbuf, .iov_len = sizeof rbuf };
        uint64_t rmsghdr[7];
        memset(rmsghdr, 0, sizeof rmsghdr);
        rmsghdr[2] = (uint64_t)(uintptr_t)&riov;
        rmsghdr[3] = 1;

        long rcvd = rattle_native_recvmsg(fds[1], (long)(uintptr_t)rmsghdr, 0, 0, 0, 0);
        CHECK("recvmsg succeeds", rcvd == 7);
        CHECK("recvmsg data matches", memcmp(rbuf, data, 7) == 0);

        close(fds[0]); close(fds[1]);
    }

    // --- UDP sendto/recvfrom with address ---
    {
        // Linux: AF_INET=2, SOCK_DGRAM=2
        long sfd = rattle_native_socket(2, 2, 0, 0, 0, 0);
        CHECK("UDP socket created", sfd >= 0);

        unsigned char sa[16];
        memset(sa, 0, sizeof sa);
        uint16_t fam = 2;
        memcpy(sa, &fam, 2);
        uint32_t addr = htonl(INADDR_LOOPBACK);
        memcpy(sa + 4, &addr, 4);
        rattle_native_bind(sfd, (long)(uintptr_t)sa, 16, 0, 0, 0);

        unsigned char got_sa[16];
        uint32_t got_len = 16;
        rattle_native_getsockname(sfd, (long)(uintptr_t)got_sa,
                                  (long)(uintptr_t)&got_len, 0, 0, 0);
        uint16_t port;
        memcpy(&port, got_sa + 2, 2);

        // sendto with destination address
        long cfd = rattle_native_socket(2, 2, 0, 0, 0, 0);
        unsigned char dst[16];
        memset(dst, 0, sizeof dst);
        memcpy(dst, &fam, 2);
        memcpy(dst + 2, &port, 2);
        memcpy(dst + 4, &addr, 4);

        long sent = rattle_native_sendto(cfd, (long)(uintptr_t)"udp!", 4, 0,
                                          (long)(uintptr_t)dst, 16);
        CHECK("UDP sendto succeeds", sent == 4);

        // recvfrom with source address
        char rbuf[32] = {0};
        unsigned char from_sa[16];
        uint32_t from_len = 16;
        long rcvd = rattle_native_recvfrom(sfd, (long)(uintptr_t)rbuf, sizeof rbuf, 0,
                                            (long)(uintptr_t)from_sa,
                                            (long)(uintptr_t)&from_len);
        CHECK("UDP recvfrom succeeds", rcvd == 4);
        CHECK("UDP recvfrom data matches", memcmp(rbuf, "udp!", 4) == 0);
        // Source should be AF_INET
        uint16_t src_fam;
        memcpy(&src_fam, from_sa, 2);
        CHECK("UDP recvfrom source is AF_INET", src_fam == 2);

        rattle_native_close(cfd, 0, 0, 0, 0, 0);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- shutdown on bad fd ---
    {
        long r = rattle_native_shutdown(99999, 0, 0, 0, 0, 0);
        CHECK("shutdown bad fd returns negative", r < 0);
    }

    // ========================================================================
    // Phase 3A: stat / fstat / lstat / newfstatat / statfs / fstatfs
    // ========================================================================

    // --- stat on a known file ---
    {
        // Create a temp file for stat tests.
        char stat_path[] = "/tmp/rattle_test_stat_XXXXXX";
        int sfd = mkstemp(stat_path);
        write(sfd, "stat test data", 14);

        // Linux struct stat layout: device(8), inode(8), links(8), mode(4), owner(4), group(4),
        //   padding(4), special(8), size(8), block_size(8), blocks(8), accessed(16),
        //   modified(16), changed(16), reserved(24) = 144 bytes.
        unsigned char lx_stat[144];
        memset(lx_stat, 0, sizeof lx_stat);

        long r = rattle_native_stat((long)(uintptr_t)stat_path, (long)(uintptr_t)lx_stat, 0, 0, 0, 0);
        CHECK("stat succeeds", r == 0);

        // Check inode is nonzero.
        uint64_t inode;
        memcpy(&inode, lx_stat + 8, 8);
        CHECK("stat inode nonzero", inode != 0);

        // Check mode has regular file bit (S_IFREG = 0100000).
        uint32_t mode;
        memcpy(&mode, lx_stat + 24, 4);
        CHECK("stat mode is regular file", (mode & 0170000) == 0100000);

        // Check size.
        int64_t size;
        memcpy(&size, lx_stat + 48, 8);
        CHECK("stat size correct", size == 14);

        // Check owner matches getuid().
        uint32_t owner;
        memcpy(&owner, lx_stat + 28, 4);
        CHECK("stat owner matches uid", owner == getuid());

        // --- fstat ---
        unsigned char lx_stat2[144];
        long r2 = rattle_native_fstat(sfd, (long)(uintptr_t)lx_stat2, 0, 0, 0, 0);
        CHECK("fstat succeeds", r2 == 0);
        uint64_t fstat_inode;
        memcpy(&fstat_inode, lx_stat2 + 8, 8);
        CHECK("fstat inode matches stat", fstat_inode == inode);

        // --- lstat ---
        unsigned char lx_stat3[144];
        long r3 = rattle_native_lstat((long)(uintptr_t)stat_path, (long)(uintptr_t)lx_stat3, 0, 0, 0, 0);
        CHECK("lstat succeeds", r3 == 0);
        uint64_t lstat_inode;
        memcpy(&lstat_inode, lx_stat3 + 8, 8);
        CHECK("lstat inode matches stat", lstat_inode == inode);

        // --- newfstatat with AT_FDCWD (-100) ---
        unsigned char lx_stat4[144];
        long r4 = rattle_native_newfstatat(-100, (long)(uintptr_t)stat_path,
                                            (long)(uintptr_t)lx_stat4, 0, 0, 0);
        CHECK("newfstatat succeeds", r4 == 0);
        uint64_t nfstat_inode;
        memcpy(&nfstat_inode, lx_stat4 + 8, 8);
        CHECK("newfstatat inode matches", nfstat_inode == inode);

        // --- newfstatat with AT_EMPTY_PATH (0x1000) on fd ---
        unsigned char lx_stat5[144];
        long r5 = rattle_native_newfstatat(sfd, (long)(uintptr_t)"",
                                            (long)(uintptr_t)lx_stat5, 0x1000, 0, 0);
        CHECK("newfstatat empty_path succeeds", r5 == 0);

        // --- stat on nonexistent file returns negative ---
        unsigned char lx_bad[144];
        long r6 = rattle_native_stat((long)(uintptr_t)"/tmp/rattle_test_no_such_file_ever",
                                      (long)(uintptr_t)lx_bad, 0, 0, 0, 0);
        CHECK("stat nonexistent returns -ENOENT", r6 == -2);

        close(sfd);
        unlink(stat_path);
    }

    // --- statfs / fstatfs ---
    {
        // Linux struct statfs: 120 bytes.
        unsigned char lx_sfs[120];
        long r = rattle_native_statfs((long)(uintptr_t)"/", (long)(uintptr_t)lx_sfs, 0, 0, 0, 0);
        CHECK("statfs / succeeds", r == 0);

        int64_t block_size;
        memcpy(&block_size, lx_sfs + 8, 8);
        CHECK("statfs block_size > 0", block_size > 0);

        int64_t blocks;
        memcpy(&blocks, lx_sfs + 16, 8);
        CHECK("statfs blocks > 0", blocks > 0);

        // fstatfs on cwd fd.
        int cwd_fd = open(".", O_RDONLY);
        unsigned char lx_sfs2[120];
        long r2 = rattle_native_fstatfs(cwd_fd, (long)(uintptr_t)lx_sfs2, 0, 0, 0, 0);
        CHECK("fstatfs succeeds", r2 == 0);
        close(cwd_fd);
    }

    // ========================================================================
    // Phase 3B: fcntl
    // ========================================================================

    // --- fcntl F_DUPFD (command 0) ---
    {
        int p[2];
        pipe(p);
        long r = rattle_native_fcntl(p[0], 0, 10, 0, 0, 0); // F_DUPFD, min_fd=10
        CHECK("fcntl F_DUPFD returns >= 10", r >= 10);
        close((int)r);

        // --- fcntl F_GETFD (command 1) ---
        long fd_flags = rattle_native_fcntl(p[0], 1, 0, 0, 0, 0);
        CHECK("fcntl F_GETFD succeeds", fd_flags >= 0);

        // --- fcntl F_SETFD (command 2) with FD_CLOEXEC ---
        long r2 = rattle_native_fcntl(p[0], 2, 1, 0, 0, 0); // FD_CLOEXEC=1
        CHECK("fcntl F_SETFD succeeds", r2 == 0);
        long r3 = rattle_native_fcntl(p[0], 1, 0, 0, 0, 0);
        CHECK("fcntl CLOEXEC set", (r3 & 1) == 1);

        // --- fcntl F_GETFL (command 3) ---
        long fl = rattle_native_fcntl(p[0], 3, 0, 0, 0, 0);
        CHECK("fcntl F_GETFL succeeds", fl >= 0);
        // Should have O_LARGEFILE (0100000) set by our wrapper.
        CHECK("fcntl F_GETFL has LARGEFILE", (fl & 0100000) != 0);

        // --- fcntl F_SETFL (command 4) with O_NONBLOCK ---
        long r4 = rattle_native_fcntl(p[0], 4, 04000, 0, 0, 0); // NLO_NONBLOCK=04000
        CHECK("fcntl F_SETFL NONBLOCK succeeds", r4 == 0);
        long fl2 = rattle_native_fcntl(p[0], 3, 0, 0, 0, 0);
        CHECK("fcntl NONBLOCK is set", (fl2 & 04000) != 0);

        // --- fcntl F_DUPFD_CLOEXEC (command 1030) ---
        long r5 = rattle_native_fcntl(p[0], 1030, 20, 0, 0, 0);
        CHECK("fcntl F_DUPFD_CLOEXEC >= 20", r5 >= 20);
        long r6 = rattle_native_fcntl(r5, 1, 0, 0, 0, 0);
        CHECK("fcntl DUPFD_CLOEXEC has CLOEXEC", (r6 & 1) == 1);
        close((int)r5);

        // --- fcntl on bad fd ---
        long r7 = rattle_native_fcntl(99999, 1, 0, 0, 0, 0);
        CHECK("fcntl bad fd returns negative", r7 < 0);

        close(p[0]); close(p[1]);
    }

    // --- fcntl F_GETLK (command 5) ---
    {
        char lock_path[] = "/tmp/rattle_test_lock_XXXXXX";
        int lfd = mkstemp(lock_path);
        write(lfd, "lock test", 9);

        // Linux flock: type(i16), whence(i16), padding(i32), start(i64), length(i64), pid(i32), pad2(i32) = 32
        unsigned char lx_flock[32];
        memset(lx_flock, 0, sizeof lx_flock);
        int16_t lk_type = 1; // F_WRLCK in Linux
        memcpy(lx_flock, &lk_type, 2);
        // whence=0 (SEEK_SET), start=0, length=0 (whole file)

        long r = rattle_native_fcntl(lfd, 5, (long)(uintptr_t)lx_flock, 0, 0, 0); // F_GETLK
        CHECK("fcntl F_GETLK succeeds", r == 0);

        // After GETLK, type should be F_UNLCK (2) if no conflicting lock.
        int16_t result_type;
        memcpy(&result_type, lx_flock, 2);
        CHECK("fcntl F_GETLK shows UNLCK", result_type == 2);

        close(lfd);
        unlink(lock_path);
    }

    // ========================================================================
    // Phase 3C: ioctl + pipe2
    // ========================================================================

    // --- ioctl FIONREAD (0x541b) on a pipe ---
    {
        int p[2];
        pipe(p);
        write(p[1], "hello", 5);

        int avail = 0;
        long r = rattle_native_ioctl(p[0], 0x541b, (long)(uintptr_t)&avail, 0, 0, 0);
        CHECK("ioctl FIONREAD succeeds", r == 0);
        CHECK("ioctl FIONREAD shows 5 bytes", avail == 5);

        close(p[0]); close(p[1]);
    }

    // --- ioctl FIONBIO (0x5421) ---
    {
        int p[2];
        pipe(p);
        int flag = 1;
        long r = rattle_native_ioctl(p[0], 0x5421, (long)(uintptr_t)&flag, 0, 0, 0);
        CHECK("ioctl FIONBIO succeeds", r == 0);
        // Check it's nonblocking now.
        int fl = fcntl(p[0], F_GETFL);
        CHECK("ioctl FIONBIO sets O_NONBLOCK", (fl & O_NONBLOCK) != 0);
        close(p[0]); close(p[1]);
    }

    // --- ioctl unknown returns -ENOTTY ---
    {
        long r = rattle_native_ioctl(0, 0xDEAD, 0, 0, 0, 0);
        CHECK("ioctl unknown returns -ENOTTY", r == -25);
    }

    // --- ioctl FICLONE returns -EOPNOTSUPP ---
    {
        long r = rattle_native_ioctl(0, 0x40049409, 0, 0, 0, 0);
        CHECK("ioctl FICLONE returns -EOPNOTSUPP", r == -95);
    }

    // --- pipe2 ---
    {
        int p[2] = {-1, -1};
        // Linux O_CLOEXEC = 02000000, O_NONBLOCK = 04000
        long r = rattle_native_pipe2((long)(uintptr_t)p, 02000000 | 04000, 0, 0, 0, 0);
        CHECK("pipe2 succeeds", r == 0);
        CHECK("pipe2 fds valid", p[0] >= 0 && p[1] >= 0);

        // Check CLOEXEC.
        int flags0 = fcntl(p[0], F_GETFD);
        CHECK("pipe2 has CLOEXEC", (flags0 & FD_CLOEXEC) != 0);

        // Check NONBLOCK.
        int fl0 = fcntl(p[0], F_GETFL);
        CHECK("pipe2 has NONBLOCK", (fl0 & O_NONBLOCK) != 0);

        close(p[0]); close(p[1]);
    }

    // --- pipe2 with invalid flags returns -EINVAL ---
    {
        int p[2];
        long r = rattle_native_pipe2((long)(uintptr_t)p, 040000, 0, 0, 0, 0); // O_DIRECT
        CHECK("pipe2 O_DIRECT returns -EINVAL", r == -22);
    }

    // ========================================================================
    // Phase 3D: setsockopt / getsockopt
    // ========================================================================

    // --- setsockopt/getsockopt SO_REUSEADDR ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0); // AF_INET=2, SOCK_STREAM=1
        CHECK("socket for sockopt", sfd >= 0);

        // Linux: SOL_SOCKET=1, SO_REUSEADDR=2
        int val = 1;
        uint32_t len = 4;
        long r = rattle_native_setsockopt(sfd, 1, 2, (long)(uintptr_t)&val, 4, 0);
        CHECK("setsockopt REUSEADDR succeeds", r == 0);

        int got = 0;
        len = 4;
        long r2 = rattle_native_getsockopt(sfd, 1, 2, (long)(uintptr_t)&got,
                                            (long)(uintptr_t)&len, 0);
        CHECK("getsockopt REUSEADDR succeeds", r2 == 0);
        CHECK("getsockopt REUSEADDR is 1", got == 1);

        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- setsockopt/getsockopt TCP_NODELAY ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        // Linux: SOL_TCP=6, TCP_NODELAY=1
        int val = 1;
        long r = rattle_native_setsockopt(sfd, 6, 1, (long)(uintptr_t)&val, 4, 0);
        CHECK("setsockopt TCP_NODELAY succeeds", r == 0);

        int got = 0;
        uint32_t len = 4;
        rattle_native_getsockopt(sfd, 6, 1, (long)(uintptr_t)&got, (long)(uintptr_t)&len, 0);
        CHECK("getsockopt TCP_NODELAY is 1", got == 1);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- setsockopt/getsockopt SO_RCVTIMEO (timeval) ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        // Linux: SOL_SOCKET=1, SO_RCVTIMEO=20, timeval is two int64_t
        int64_t tv[2] = {5, 500000}; // 5.5 seconds
        long r = rattle_native_setsockopt(sfd, 1, 20, (long)(uintptr_t)tv, 16, 0);
        CHECK("setsockopt SO_RCVTIMEO succeeds", r == 0);

        int64_t got_tv[2] = {0, 0};
        uint32_t len = 16;
        long r2 = rattle_native_getsockopt(sfd, 1, 20, (long)(uintptr_t)got_tv,
                                            (long)(uintptr_t)&len, 0);
        CHECK("getsockopt SO_RCVTIMEO succeeds", r2 == 0);
        CHECK("getsockopt SO_RCVTIMEO seconds", got_tv[0] == 5);
        CHECK("getsockopt SO_RCVTIMEO usec", got_tv[1] == 500000);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- getsockopt SO_ERROR ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        // Linux: SOL_SOCKET=1, SO_ERROR=4
        int err = -1;
        uint32_t len = 4;
        long r = rattle_native_getsockopt(sfd, 1, 4, (long)(uintptr_t)&err,
                                           (long)(uintptr_t)&len, 0);
        CHECK("getsockopt SO_ERROR succeeds", r == 0);
        CHECK("getsockopt SO_ERROR is 0", err == 0);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- setsockopt/getsockopt SO_LINGER ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        // Linux: SOL_SOCKET=1, SO_LINGER=13
        struct linger ling = {1, 10};
        long r = rattle_native_setsockopt(sfd, 1, 13, (long)(uintptr_t)&ling, 8, 0);
        CHECK("setsockopt SO_LINGER succeeds", r == 0);

        struct linger got = {0, 0};
        uint32_t len = 8;
        rattle_native_getsockopt(sfd, 1, 13, (long)(uintptr_t)&got, (long)(uintptr_t)&len, 0);
        CHECK("getsockopt SO_LINGER on", got.l_onoff != 0);
        CHECK("getsockopt SO_LINGER linger", got.l_linger == 10);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // --- setsockopt unknown option returns -ENOPROTOOPT ---
    {
        long sfd = rattle_native_socket(2, 1, 0, 0, 0, 0);
        int val = 1;
        long r = rattle_native_setsockopt(sfd, 99, 99, (long)(uintptr_t)&val, 4, 0);
        CHECK("setsockopt unknown returns -ENOPROTOOPT", r == -92);
        rattle_native_close(sfd, 0, 0, 0, 0, 0);
    }

    // ========================================================================
    // Phase 3E: getdents64
    // ========================================================================

    {
        // Create a directory with known entries.
        char dents_dir[] = "/tmp/rattle_test_dents_XXXXXX";
        mkdtemp(dents_dir);
        char child[256];
        snprintf(child, sizeof child, "%s/alpha", dents_dir);
        int cfd = open(child, O_CREAT | O_WRONLY, 0644);
        close(cfd);
        snprintf(child, sizeof child, "%s/beta", dents_dir);
        cfd = open(child, O_CREAT | O_WRONLY, 0644);
        close(cfd);

        int dfd = open(dents_dir, O_RDONLY | O_DIRECTORY);
        CHECK("open dir for getdents64", dfd >= 0);

        char buf[4096];
        long got = rattle_native_getdents64(dfd, (long)(uintptr_t)buf, sizeof buf, 0, 0, 0);
        CHECK("getdents64 returns > 0", got > 0);

        // Count entries: walk the linux_dirent64 records.
        int entry_count = 0;
        int found_alpha = 0, found_beta = 0;
        size_t pos = 0;
        while (pos + 19 <= (size_t)got) {
            uint16_t reclen;
            memcpy(&reclen, buf + pos + 16, 2);
            if (reclen < 19 || pos + reclen > (size_t)got) break;
            char *name = buf + pos + 19;
            if (strcmp(name, "alpha") == 0) found_alpha = 1;
            if (strcmp(name, "beta") == 0) found_beta = 1;
            entry_count++;
            pos += reclen;
        }
        CHECK("getdents64 found >= 4 entries", entry_count >= 4); // ., .., alpha, beta
        CHECK("getdents64 found alpha", found_alpha);
        CHECK("getdents64 found beta", found_beta);

        // Second read should return 0 (end of directory).
        long got2 = rattle_native_getdents64(dfd, (long)(uintptr_t)buf, sizeof buf, 0, 0, 0);
        CHECK("getdents64 second read is 0", got2 == 0);

        close(dfd);
        // Cleanup.
        snprintf(child, sizeof child, "%s/alpha", dents_dir);
        unlink(child);
        snprintf(child, sizeof child, "%s/beta", dents_dir);
        unlink(child);
        rmdir(dents_dir);
    }

    // ========================================================================
    // Phase 3F: preadv / pwritev / preadv2 / pwritev2
    // ========================================================================

    {
        char pv_path[] = "/tmp/rattle_test_pv_XXXXXX";
        int pvfd = mkstemp(pv_path);

        // pwritev: write "hello" at offset 0, "world" at offset 5.
        struct iovec wvec[2] = {
            {.iov_base = "hello", .iov_len = 5},
            {.iov_base = "world", .iov_len = 5},
        };
        long w = rattle_native_pwritev(pvfd, (long)(uintptr_t)wvec, 2, 0, 0, 0);
        CHECK("pwritev writes 10", w == 10);

        // preadv: read back.
        char rb1[5], rb2[5];
        struct iovec rvec[2] = {
            {.iov_base = rb1, .iov_len = 5},
            {.iov_base = rb2, .iov_len = 5},
        };
        long r = rattle_native_preadv(pvfd, (long)(uintptr_t)rvec, 2, 0, 0, 0);
        CHECK("preadv reads 10", r == 10);
        CHECK("preadv first chunk", memcmp(rb1, "hello", 5) == 0);
        CHECK("preadv second chunk", memcmp(rb2, "world", 5) == 0);

        // pwritev2 with offset -1 (uses current file position).
        lseek(pvfd, 10, SEEK_SET);
        struct iovec wvec2 = {.iov_base = "!", .iov_len = 1};
        long w2 = rattle_native_pwritev2(pvfd, (long)(uintptr_t)&wvec2, 1, -1, 0, 0);
        CHECK("pwritev2 at current pos writes 1", w2 == 1);

        // preadv2 with offset -1.
        lseek(pvfd, 10, SEEK_SET);
        char rb3[1];
        struct iovec rvec2 = {.iov_base = rb3, .iov_len = 1};
        long r2 = rattle_native_preadv2(pvfd, (long)(uintptr_t)&rvec2, 1, -1, 0, 0);
        CHECK("preadv2 at current pos reads 1", r2 == 1);
        CHECK("preadv2 reads '!'", rb3[0] == '!');

        // preadv with count=0 returns 0.
        long r3 = rattle_native_preadv(pvfd, (long)(uintptr_t)rvec, 0, 0, 0, 0);
        CHECK("preadv count=0 returns 0", r3 == 0);

        close(pvfd);
        unlink(pv_path);
    }

    // ========================================================================
    // Phase 3G: openat2, close_range, sendfile, copy_file_range, fallocate,
    //           mknod, mknodat, fadvise64, readahead
    // ========================================================================

    // --- openat2 ---
    {
        char oa2_path[] = "/tmp/rattle_test_oa2_XXXXXX";
        int oa2fd = mkstemp(oa2_path);
        close(oa2fd);

        // struct open_how: flags(u64), mode(u64), resolve(u64) = 24 bytes.
        uint64_t how[3] = {0, 0, 0}; // O_RDONLY, mode 0, no resolve flags
        long r = rattle_native_openat2(-100, (long)(uintptr_t)oa2_path,
                                        (long)(uintptr_t)how, 24, 0, 0);
        CHECK("openat2 succeeds", r >= 0);
        close((int)r);

        // openat2 with RESOLVE_BENEATH.
        uint64_t how2[3] = {0, 0, 8}; // BENEATH=8
        int dir_fd = open("/tmp", O_RDONLY | O_DIRECTORY);
        // Extract just filename.
        const char *basename = strrchr(oa2_path, '/') + 1;
        long r2 = rattle_native_openat2(dir_fd, (long)(uintptr_t)basename,
                                          (long)(uintptr_t)how2, 24, 0, 0);
        CHECK("openat2 RESOLVE_BENEATH succeeds", r2 >= 0);
        if (r2 >= 0) close((int)r2);
        close(dir_fd);

        unlink(oa2_path);
    }

    // --- close_range (CLOEXEC only) ---
    {
        int p[2];
        pipe(p);
        // Linux CLOSE_RANGE_CLOEXEC = 4
        long r = rattle_native_close_range(p[0], p[1], 4, 0, 0, 0);
        CHECK("close_range CLOEXEC succeeds", r == 0);
        int flags0 = fcntl(p[0], F_GETFD);
        CHECK("close_range set CLOEXEC", (flags0 & FD_CLOEXEC) != 0);
        close(p[0]); close(p[1]);

        // Without CLOEXEC flag returns -EINVAL.
        long r2 = rattle_native_close_range(0, 100, 0, 0, 0, 0);
        CHECK("close_range without CLOEXEC returns -EINVAL", r2 == -22);
    }

    // --- sendfile ---
    {
        char sf_src[] = "/tmp/rattle_test_sf_src_XXXXXX";
        char sf_dst[] = "/tmp/rattle_test_sf_dst_XXXXXX";
        int src = mkstemp(sf_src);
        int dst = mkstemp(sf_dst);
        write(src, "sendfile data!", 14);
        lseek(src, 0, SEEK_SET);

        long r = rattle_native_sendfile(dst, src, 0, 14, 0, 0);
        CHECK("sendfile copies 14", r == 14);

        char buf[32];
        lseek(dst, 0, SEEK_SET);
        read(dst, buf, 14);
        CHECK("sendfile data matches", memcmp(buf, "sendfile data!", 14) == 0);

        // sendfile with offset pointer.
        int64_t off = 4;
        long r2 = rattle_native_sendfile(dst, src, (long)(uintptr_t)&off, 5, 0, 0);
        CHECK("sendfile with offset copies 5", r2 == 5);
        CHECK("sendfile offset advanced", off == 9);

        close(src); close(dst);
        unlink(sf_src); unlink(sf_dst);
    }

    // --- copy_file_range ---
    {
        char cfr_src[] = "/tmp/rattle_test_cfr_src_XXXXXX";
        char cfr_dst[] = "/tmp/rattle_test_cfr_dst_XXXXXX";
        int src = mkstemp(cfr_src);
        int dst = mkstemp(cfr_dst);
        write(src, "copy range test", 15);

        int64_t in_off = 5, out_off = 0;
        long r = rattle_native_copy_file_range(src, (long)(uintptr_t)&in_off,
                                                dst, (long)(uintptr_t)&out_off,
                                                10, 0);
        CHECK("copy_file_range copies 10", r == 10);
        CHECK("copy_file_range in_off advanced", in_off == 15);
        CHECK("copy_file_range out_off advanced", out_off == 10);

        char buf[32];
        lseek(dst, 0, SEEK_SET);
        read(dst, buf, 10);
        CHECK("copy_file_range data matches", memcmp(buf, "range test", 10) == 0);

        close(src); close(dst);
        unlink(cfr_src); unlink(cfr_dst);
    }

    // --- fallocate ---
    {
        char fa_path[] = "/tmp/rattle_test_fa_XXXXXX";
        int fa_fd = mkstemp(fa_path);

        // fallocate(fd, mode=0, offset=0, len=4096)
        long r = rattle_native_fallocate(fa_fd, 0, 0, 4096, 0, 0);
        CHECK("fallocate succeeds", r == 0);

        struct stat st;
        fstat(fa_fd, &st);
        CHECK("fallocate expanded file", st.st_size >= 4096);

        // fallocate with non-zero mode returns -EOPNOTSUPP.
        long r2 = rattle_native_fallocate(fa_fd, 1, 0, 100, 0, 0);
        CHECK("fallocate mode!=0 returns -EOPNOTSUPP", r2 == -95);

        close(fa_fd);
        unlink(fa_path);
    }

    // --- mknod (FIFO) ---
    {
        char fifo_path[] = "/tmp/rattle_test_fifo_XXXXXX";
        { int fd = mkstemp(fifo_path); if (fd >= 0) { close(fd); unlink(fifo_path); } }
        // S_IFIFO = 0010000, mode 0644
        long r = rattle_native_mknod((long)(uintptr_t)fifo_path, 0010644, 0, 0, 0, 0);
        CHECK("mknod FIFO succeeds", r == 0);

        struct stat st;
        stat(fifo_path, &st);
        CHECK("mknod created a FIFO", S_ISFIFO(st.st_mode));

        unlink(fifo_path);
    }

    // --- mknodat (regular file) ---
    {
        char mkn_path[] = "/tmp/rattle_test_mkn_XXXXXX";
        { int fd = mkstemp(mkn_path); if (fd >= 0) { close(fd); unlink(mkn_path); } }
        // S_IFREG=0100000, mode 0644 → 0100644
        long r = rattle_native_mknodat(-100, (long)(uintptr_t)mkn_path, 0100644, 0, 0, 0);
        CHECK("mknodat regular file succeeds", r == 0);
        struct stat st;
        stat(mkn_path, &st);
        CHECK("mknodat created regular file", S_ISREG(st.st_mode));
        unlink(mkn_path);
    }

    // --- fadvise64 ---
    {
        char adv_path[] = "/tmp/rattle_test_adv_XXXXXX";
        int afd = mkstemp(adv_path);
        write(afd, "advise data", 11);
        // fadvise64(fd, offset=0, len=11, advice=WILLNEED=3)
        long r = rattle_native_fadvise64(afd, 0, 11, 3, 0, 0);
        CHECK("fadvise64 WILLNEED succeeds", r == 0);
        // fadvise64 on bad fd returns negative.
        long r2 = rattle_native_fadvise64(99999, 0, 1, 0, 0, 0);
        CHECK("fadvise64 bad fd returns negative", r2 < 0);
        close(afd);
        unlink(adv_path);
    }

    // --- readahead ---
    {
        char rah_path[] = "/tmp/rattle_test_rah_XXXXXX";
        int rfd = mkstemp(rah_path);
        write(rfd, "readahead data", 14);
        long r = rattle_native_readahead(rfd, 0, 14, 0, 0, 0);
        CHECK("readahead succeeds", r == 0);
        close(rfd);
        unlink(rah_path);
    }

    // ========================================================================
    // Phase 3H: utimensat, utimes, futimesat, utime, settimeofday
    // ========================================================================

    // --- utimensat ---
    {
        char ut_path[] = "/tmp/rattle_test_ut_XXXXXX";
        int ufd = mkstemp(ut_path);
        close(ufd);

        // Linux timespec: two int64_t pairs (atime_sec, atime_nsec, mtime_sec, mtime_nsec)
        int64_t times[4] = {1000000, 0, 2000000, 0};
        long r = rattle_native_utimensat(-100, (long)(uintptr_t)ut_path,
                                          (long)(uintptr_t)times, 0, 0, 0);
        CHECK("utimensat succeeds", r == 0);

        struct stat st;
        stat(ut_path, &st);
        CHECK("utimensat set atime", st.st_atimespec.tv_sec == 1000000);
        CHECK("utimensat set mtime", st.st_mtimespec.tv_sec == 2000000);

        // utimensat with NULL times → UTIME_NOW.
        long r2 = rattle_native_utimensat(-100, (long)(uintptr_t)ut_path, 0, 0, 0, 0);
        CHECK("utimensat NULL times succeeds", r2 == 0);
        struct stat st2;
        stat(ut_path, &st2);
        CHECK("utimensat NULL updated mtime", st2.st_mtimespec.tv_sec > 2000000);

        unlink(ut_path);
    }

    // --- utimes ---
    {
        char ut2_path[] = "/tmp/rattle_test_ut2_XXXXXX";
        int ufd = mkstemp(ut2_path);
        close(ufd);

        // Linux timeval: two pairs of (seconds, usec) as int64_t.
        int64_t tv[4] = {1500000, 0, 2500000, 0};
        long r = rattle_native_utimes((long)(uintptr_t)ut2_path, (long)(uintptr_t)tv, 0, 0, 0, 0);
        CHECK("utimes succeeds", r == 0);

        struct stat st;
        stat(ut2_path, &st);
        CHECK("utimes set atime", st.st_atimespec.tv_sec == 1500000);
        CHECK("utimes set mtime", st.st_mtimespec.tv_sec == 2500000);

        unlink(ut2_path);
    }

    // --- utime ---
    {
        char ut3_path[] = "/tmp/rattle_test_ut3_XXXXXX";
        int ufd = mkstemp(ut3_path);
        close(ufd);

        // Linux struct utimbuf: actime(i64), modtime(i64)
        int64_t times[2] = {3000000, 4000000};
        long r = rattle_native_utime((long)(uintptr_t)ut3_path, (long)(uintptr_t)times, 0, 0, 0, 0);
        CHECK("utime succeeds", r == 0);

        struct stat st;
        stat(ut3_path, &st);
        CHECK("utime set atime", st.st_atimespec.tv_sec == 3000000);
        CHECK("utime set mtime", st.st_mtimespec.tv_sec == 4000000);

        unlink(ut3_path);
    }

    // --- settimeofday with NULL pointer returns 0 ---
    {
        long r = rattle_native_settimeofday(0, 0, 0, 0, 0, 0);
        CHECK("settimeofday NULL returns 0", r == 0);
    }

    // ========================================================================
    // Phase 3I: rt_sigaction, rt_sigprocmask
    // ========================================================================

    // --- rt_sigaction: query current handler for SIGUSR1 (Linux 10 → Darwin SIGUSR1=30) ---
    {
        uint64_t old[4] = {0};
        // a0=10 (Linux SIGUSR1), a1=NULL (don't set), a2=old, a3=8 (sigset size)
        long r = rattle_native_rt_sigaction(10, 0, (long)(uintptr_t)old, 8, 0, 0);
        CHECK("rt_sigaction query succeeds", r == 0);
        // Default handler is SIG_DFL=0.
        CHECK("rt_sigaction default is SIG_DFL", old[0] == 0);
    }

    // --- rt_sigaction: set SIG_IGN then query ---
    {
        uint64_t set_ign[4] = {1, 0, 0, 0}; // handler=SIG_IGN(1)
        long r = rattle_native_rt_sigaction(10, (long)(uintptr_t)set_ign, 0, 8, 0, 0);
        CHECK("rt_sigaction set IGN succeeds", r == 0);

        uint64_t old[4] = {0};
        rattle_native_rt_sigaction(10, 0, (long)(uintptr_t)old, 8, 0, 0);
        CHECK("rt_sigaction reads back IGN", old[0] == 1);

        // Restore default.
        uint64_t set_dfl[4] = {0, 0, 0, 0};
        rattle_native_rt_sigaction(10, (long)(uintptr_t)set_dfl, 0, 8, 0, 0);
    }

    // --- rt_sigaction: bad sigset size returns -EINVAL ---
    {
        long r = rattle_native_rt_sigaction(10, 0, 0, 4, 0, 0);
        CHECK("rt_sigaction bad size returns -EINVAL", r == -22);
    }

    // --- rt_sigprocmask: get current mask ---
    {
        uint64_t old_mask = 0;
        // a0=0 (SIG_BLOCK), a1=NULL, a2=old, a3=8
        long r = rattle_native_rt_sigprocmask(0, 0, (long)(uintptr_t)&old_mask, 8, 0, 0);
        CHECK("rt_sigprocmask get succeeds", r == 0);
    }

    // --- rt_sigprocmask: block SIGUSR1 then unblock ---
    {
        // Block Linux signal 10 (SIGUSR1).
        uint64_t block_set = 1ull << 9; // bit 9 = signal 10
        uint64_t old_mask = 0;
        long r = rattle_native_rt_sigprocmask(0, (long)(uintptr_t)&block_set,
                                               (long)(uintptr_t)&old_mask, 8, 0, 0);
        CHECK("rt_sigprocmask block succeeds", r == 0);

        // Verify blocked.
        uint64_t cur_mask = 0;
        rattle_native_rt_sigprocmask(0, 0, (long)(uintptr_t)&cur_mask, 8, 0, 0);
        CHECK("rt_sigprocmask SIGUSR1 blocked", (cur_mask & (1ull << 9)) != 0);

        // Unblock.
        long r2 = rattle_native_rt_sigprocmask(1, (long)(uintptr_t)&block_set, 0, 8, 0, 0);
        CHECK("rt_sigprocmask unblock succeeds", r2 == 0);
    }

    // --- rt_sigprocmask: bad how returns -EINVAL ---
    {
        uint64_t set = 0;
        long r = rattle_native_rt_sigprocmask(99, (long)(uintptr_t)&set, 0, 8, 0, 0);
        CHECK("rt_sigprocmask bad how returns -EINVAL", r == -22);
    }

    // ========================================================================
    // Phase 3J: sysinfo, getrandom, prctl, prlimit64, getpriority, setpriority,
    //           sethostname, sched_getaffinity, sched_getscheduler,
    //           sched_getparam, sched_get_priority_max/min, exit
    // ========================================================================

    // --- sysinfo ---
    {
        unsigned char si[112];
        memset(si, 0, sizeof si);
        long r = rattle_native_sysinfo((long)(uintptr_t)si, 0, 0, 0, 0, 0);
        CHECK("sysinfo succeeds", r == 0);

        int64_t uptime;
        memcpy(&uptime, si, 8);
        CHECK("sysinfo uptime > 0", uptime > 0);

        uint64_t total_mem;
        memcpy(&total_mem, si + 32, 8);
        CHECK("sysinfo total_memory > 0", total_mem > 0);

        uint32_t unit;
        memcpy(&unit, si + 104, 4);
        CHECK("sysinfo unit is 1", unit == 1);
    }

    // --- getrandom ---
    {
        unsigned char buf[64];
        memset(buf, 0, sizeof buf);
        long r = rattle_native_getrandom((long)(uintptr_t)buf, 64, 0, 0, 0, 0);
        CHECK("getrandom returns 64", r == 64);

        // Check it's not all zeros (probability ~2^-512).
        int all_zero = 1;
        for (int i = 0; i < 64; i++) {
            if (buf[i] != 0) { all_zero = 0; break; }
        }
        CHECK("getrandom not all zeros", !all_zero);

        // getrandom with size 0.
        long r2 = rattle_native_getrandom((long)(uintptr_t)buf, 0, 0, 0, 0, 0);
        CHECK("getrandom 0 bytes returns 0", r2 == 0);
    }

    // --- prctl PR_SET_NAME/PR_GET_NAME ---
    {
        char old_name[16] = {0};
        rattle_native_prctl(16, (long)(uintptr_t)old_name, 0, 0, 0, 0); // PR_GET_NAME

        long r = rattle_native_prctl(15, (long)(uintptr_t)"test_thread", 0, 0, 0, 0); // PR_SET_NAME
        CHECK("prctl PR_SET_NAME succeeds", r == 0);

        char got[16] = {0};
        rattle_native_prctl(16, (long)(uintptr_t)got, 0, 0, 0, 0); // PR_GET_NAME
        CHECK("prctl PR_GET_NAME matches", strcmp(got, "test_thread") == 0);

        // Restore.
        rattle_native_prctl(15, (long)(uintptr_t)old_name, 0, 0, 0, 0);
    }

    // --- prctl PR_GET_DUMPABLE ---
    {
        long r = rattle_native_prctl(3, 0, 0, 0, 0, 0); // PR_GET_DUMPABLE
        CHECK("prctl PR_GET_DUMPABLE returns 1", r == 1);
    }

    // --- prctl unknown returns -EINVAL ---
    {
        long r = rattle_native_prctl(9999, 0, 0, 0, 0, 0);
        CHECK("prctl unknown returns -EINVAL", r == -22);
    }

    // --- prlimit64 get RLIMIT_NOFILE ---
    {
        uint64_t limits[2] = {0, 0};
        // pid=0 (self), resource=7 (RLIMIT_NOFILE), new=NULL, old=limits
        long r = rattle_native_prlimit64(0, 7, 0, (long)(uintptr_t)limits, 0, 0);
        CHECK("prlimit64 get NOFILE succeeds", r == 0);
        CHECK("prlimit64 soft > 0", limits[0] > 0);
        CHECK("prlimit64 hard >= soft", limits[1] >= limits[0]);
    }

    // --- prlimit64 set and restore RLIMIT_NOFILE ---
    {
        // Get current.
        uint64_t old[2] = {0, 0};
        rattle_native_prlimit64(0, 7, 0, (long)(uintptr_t)old, 0, 0);

        // Set to a smaller soft limit.
        uint64_t new_lim[2] = {128, old[1]};
        uint64_t prev[2] = {0, 0};
        long r = rattle_native_prlimit64(0, 7, (long)(uintptr_t)new_lim,
                                          (long)(uintptr_t)prev, 0, 0);
        CHECK("prlimit64 set NOFILE succeeds", r == 0);
        CHECK("prlimit64 returned old soft", prev[0] == old[0]);

        // Verify.
        uint64_t check[2] = {0, 0};
        rattle_native_prlimit64(0, 7, 0, (long)(uintptr_t)check, 0, 0);
        CHECK("prlimit64 soft now 128", check[0] == 128);

        // Restore.
        rattle_native_prlimit64(0, 7, (long)(uintptr_t)old, 0, 0, 0);
    }

    // --- prlimit64 for another PID returns -EPERM ---
    {
        long r = rattle_native_prlimit64(1, 7, 0, 0, 0, 0); // pid 1 = launchd
        CHECK("prlimit64 other pid returns -EPERM", r == -1);
    }

    // --- getpriority ---
    {
        // Linux: PRIO_PROCESS=0, who=0 (self)
        long r = rattle_native_getpriority(0, 0, 0, 0, 0, 0);
        CHECK("getpriority returns positive", r > 0); // 20 - nice value, nice is usually 0 → 20
        CHECK("getpriority is 20 for nice=0", r == 20);
    }

    // --- getpriority bad which returns -EINVAL ---
    {
        long r = rattle_native_getpriority(99, 0, 0, 0, 0, 0);
        CHECK("getpriority bad which returns -EINVAL", r == -22);
    }

    // --- sched_getaffinity ---
    {
        unsigned char mask[128];
        memset(mask, 0, sizeof mask);
        // pid=0, size=128, mask pointer
        long r = rattle_native_sched_getaffinity(0, 128, (long)(uintptr_t)mask, 0, 0, 0);
        CHECK("sched_getaffinity succeeds", r > 0);
        // At least one CPU should be set.
        int any_set = 0;
        for (int i = 0; i < (int)r; i++) {
            if (mask[i]) { any_set = 1; break; }
        }
        CHECK("sched_getaffinity has CPUs", any_set);
    }

    // --- sched_getscheduler ---
    {
        // pid=0 → self, should return SCHED_OTHER (0).
        long r = rattle_native_sched_getscheduler(0, 0, 0, 0, 0, 0);
        CHECK("sched_getscheduler returns 0", r == 0);
    }

    // --- sched_getparam ---
    {
        int param = -1;
        long r = rattle_native_sched_getparam(0, (long)(uintptr_t)&param, 0, 0, 0, 0);
        CHECK("sched_getparam succeeds", r == 0);
        CHECK("sched_getparam priority is 0", param == 0);
    }

    // --- sched_get_priority_max ---
    {
        long r_other = rattle_native_sched_get_priority_max(0, 0, 0, 0, 0, 0); // SCHED_OTHER
        CHECK("sched_get_priority_max OTHER is 0", r_other == 0);
        long r_fifo = rattle_native_sched_get_priority_max(1, 0, 0, 0, 0, 0); // SCHED_FIFO
        CHECK("sched_get_priority_max FIFO is 99", r_fifo == 99);
        long r_bad = rattle_native_sched_get_priority_max(99, 0, 0, 0, 0, 0);
        CHECK("sched_get_priority_max bad returns -EINVAL", r_bad == -22);
    }

    // --- sched_get_priority_min ---
    {
        long r_other = rattle_native_sched_get_priority_min(0, 0, 0, 0, 0, 0); // SCHED_OTHER
        CHECK("sched_get_priority_min OTHER is 0", r_other == 0);
        long r_fifo = rattle_native_sched_get_priority_min(1, 0, 0, 0, 0, 0); // SCHED_FIFO
        CHECK("sched_get_priority_min FIFO is 1", r_fifo == 1);
    }

    // --- sethostname (will likely fail with EPERM) ---
    {
        long r = rattle_native_sethostname((long)(uintptr_t)"test", 4, 0, 0, 0, 0);
        // Expected to fail without root: -EPERM (-1)
        CHECK("sethostname returns -EPERM or succeeds", r == -1 || r == 0);
    }

    // --- sethostname invalid length ---
    {
        long r = rattle_native_sethostname((long)(uintptr_t)"x", 65, 0, 0, 0, 0);
        CHECK("sethostname len>64 returns -EINVAL", r == -22);
    }

    // Note: rattle_native_exit is not tested because it would terminate the process.

    // =====================================================================================
    // STRESS & EDGE-CASE TESTS
    // =====================================================================================

    printf("\n--- Stress & Edge-Case Tests ---\n");

    char edge_buf[4096];

    // --- Edge: read/write with size 0 ---
    {
        int fds[2];
        pipe(fds);
        long r = rattle_native_write(fds[1], (long)(uintptr_t)"", 0, 0, 0, 0);
        CHECK("write 0 bytes returns 0", r == 0);
        r = rattle_native_read(fds[0], (long)(uintptr_t)edge_buf, 0, 0, 0, 0);
        CHECK("read 0 bytes returns 0", r == 0);
        close(fds[0]); close(fds[1]);
    }

    // --- Edge: read from closed fd ---
    {
        long r = rattle_native_read(9999, (long)(uintptr_t)edge_buf, 10, 0, 0, 0);
        CHECK("read bad fd returns -EBADF", r == -9);
    }

    // --- Edge: write to closed fd ---
    {
        long r = rattle_native_write(9999, (long)(uintptr_t)"hi", 2, 0, 0, 0);
        CHECK("write bad fd returns -EBADF", r == -9);
    }

    // --- Edge: close bad fd ---
    {
        long r = rattle_native_close(9999, 0, 0, 0, 0, 0);
        CHECK("close bad fd returns -EBADF", r == -9);
    }

    // --- Edge: dup bad fd ---
    {
        long r = rattle_native_dup(9999, 0, 0, 0, 0, 0);
        CHECK("dup bad fd returns -EBADF", r == -9);
    }

    // --- Edge: dup2 bad fd ---
    {
        long r = rattle_native_dup2(9999, 100, 0, 0, 0, 0);
        CHECK("dup2 bad fd returns -EBADF", r == -9);
    }

    // --- Edge: fstat bad fd ---
    {
        char stat_buf[144];
        long r = rattle_native_fstat(9999, (long)(uintptr_t)stat_buf, 0, 0, 0, 0);
        CHECK("fstat bad fd returns -EBADF", r == -9);
    }

    // --- Edge: fcntl F_GETFD on bad fd ---
    {
        long r = rattle_native_fcntl(9999, 1, 0, 0, 0, 0);
        CHECK("fcntl F_GETFD bad fd returns -EBADF", r == -9);
    }

    // --- Edge: fcntl F_DUPFD with negative arg ---
    {
        int fd = open("/dev/null", O_RDONLY);
        long r = rattle_native_fcntl(fd, 0, -1, 0, 0, 0);
        CHECK("fcntl F_DUPFD negative returns -EINVAL", r == -22);
        close(fd);
    }

    // --- Edge: fcntl unknown command ---
    {
        int fd = open("/dev/null", O_RDONLY);
        long r = rattle_native_fcntl(fd, 999, 0, 0, 0, 0);
        CHECK("fcntl unknown cmd returns -EINVAL", r == -22);
        close(fd);
    }

    // --- Edge: pipe2 with O_DIRECT flag ---
    {
        int fds[2];
        // LO_DIRECT = 0x4000
        long r = rattle_native_pipe2((long)(uintptr_t)fds, 0x4000, 0, 0, 0, 0);
        CHECK("pipe2 O_DIRECT returns -EINVAL", r == -22);
    }

    // --- Edge: pipe2 with invalid flags ---
    {
        int fds[2];
        long r = rattle_native_pipe2((long)(uintptr_t)fds, 0xdeadbeef, 0, 0, 0, 0);
        CHECK("pipe2 bad flags returns -EINVAL", r == -22);
    }

    // --- Edge: lseek bad fd ---
    {
        long r = rattle_native_lseek(9999, 0, 0, 0, 0, 0);
        CHECK("lseek bad fd returns -EBADF", r == -9);
    }

    // --- Edge: lseek invalid whence ---
    {
        int fd = open("/dev/null", O_RDONLY);
        long r = rattle_native_lseek(fd, 0, 99, 0, 0, 0);
        CHECK("lseek bad whence returns error", r < 0);
        close(fd);
    }

    // --- Edge: open nonexistent path ---
    {
        long r = rattle_native_open((long)(uintptr_t)"/nonexistent_path_12345", 0, 0, 0, 0, 0);
        CHECK("open nonexistent returns -ENOENT", r == -2);
    }

    // --- Edge: openat with AT_FDCWD ---
    {
        long r = rattle_native_openat(-100, (long)(uintptr_t)"/dev/null", 0, 0, 0, 0);
        CHECK("openat AT_FDCWD /dev/null succeeds", r >= 0);
        if (r >= 0) close((int)r);
    }

    // --- Edge: stat nonexistent ---
    {
        char stat_buf[144];
        long r = rattle_native_stat((long)(uintptr_t)"/nonexistent_path_12345",
                                    (long)(uintptr_t)stat_buf, 0, 0, 0, 0);
        CHECK("stat nonexistent returns -ENOENT", r == -2);
    }

    // --- Edge: mkdir then rmdir ---
    {
        const char *dir = "/tmp/rattle_edge_test_dir";
        rmdir(dir);
        long r = rattle_native_mkdir((long)(uintptr_t)dir, 0755, 0, 0, 0, 0);
        CHECK("mkdir test dir succeeds", r == 0);
        r = rattle_native_rmdir((long)(uintptr_t)dir, 0, 0, 0, 0, 0);
        CHECK("rmdir test dir succeeds", r == 0);
    }

    // --- Edge: mkdir existing ---
    {
        long r = rattle_native_mkdir((long)(uintptr_t)"/tmp", 0755, 0, 0, 0, 0);
        CHECK("mkdir existing returns -EEXIST", r == -17);
    }

    // --- Edge: unlink nonexistent ---
    {
        long r = rattle_native_unlink((long)(uintptr_t)"/nonexistent_unlink_target_12345", 0, 0, 0, 0, 0);
        CHECK("unlink nonexistent returns -ENOENT", r == -2);
    }

    // --- Edge: rename nonexistent source ---
    {
        long r = rattle_native_rename((long)(uintptr_t)"/nonexistent_rename_12345",
                                      (long)(uintptr_t)"/tmp/rename_dest", 0, 0, 0, 0);
        CHECK("rename nonexistent returns -ENOENT", r == -2);
    }

    // --- Edge: symlink + readlink round trip ---
    {
        const char *target = "/tmp/rattle_edge_symlink_target";
        const char *link_path = "/tmp/rattle_edge_symlink";
        unlink(link_path);
        long r = rattle_native_symlink((long)(uintptr_t)target,
                                       (long)(uintptr_t)link_path, 0, 0, 0, 0);
        CHECK("symlink creation succeeds", r == 0);
        char link_buf[256];
        memset(link_buf, 0, sizeof link_buf);
        r = rattle_native_readlink((long)(uintptr_t)link_path,
                                   (long)(uintptr_t)link_buf, sizeof link_buf, 0, 0, 0);
        CHECK("readlink returns correct length", r == (long)strlen(target));
        CHECK("readlink content matches", memcmp(link_buf, target, strlen(target)) == 0);
        unlink(link_path);
    }

    // --- Edge: access nonexistent ---
    {
        long r = rattle_native_access((long)(uintptr_t)"/nonexistent_access_12345", 0, 0, 0, 0, 0);
        CHECK("access nonexistent returns -ENOENT", r == -2);
    }

    // --- Edge: chdir to nonexistent ---
    {
        char cwd_before[1024];
        getcwd(cwd_before, sizeof cwd_before);
        long r = rattle_native_chdir((long)(uintptr_t)"/nonexistent_chdir_12345", 0, 0, 0, 0, 0);
        CHECK("chdir nonexistent returns -ENOENT", r == -2);
        // Verify cwd unchanged
        char cwd_after[1024];
        rattle_native_getcwd((long)(uintptr_t)cwd_after, sizeof cwd_after, 0, 0, 0, 0);
        CHECK("cwd unchanged after failed chdir", strcmp(cwd_before, cwd_after) == 0);
    }

    // --- Stress: large read/write through pipe ---
    {
        int fds[2];
        pipe(fds);
        // Set non-blocking so we don't hang
        fcntl(fds[0], F_SETFL, O_NONBLOCK);
        fcntl(fds[1], F_SETFL, O_NONBLOCK);
        char big[65536];
        memset(big, 'A', sizeof big);
        long written = 0, total = 0;
        for (int i = 0; i < 10; i++) {
            written = rattle_native_write(fds[1], (long)(uintptr_t)big, sizeof big, 0, 0, 0);
            if (written <= 0) break;
            total += written;
        }
        CHECK("stress: wrote data to pipe", total > 0);
        // Drain
        long drained = 0;
        for (;;) {
            long r = rattle_native_read(fds[0], (long)(uintptr_t)big, sizeof big, 0, 0, 0);
            if (r <= 0) break;
            drained += r;
        }
        CHECK("stress: drained all pipe data", drained == total);
        close(fds[0]); close(fds[1]);
    }

    // --- Stress: many dup/close cycles ---
    {
        int fd = open("/dev/null", O_RDONLY);
        int ok = 1;
        for (int i = 0; i < 1000; i++) {
            long d = rattle_native_dup(fd, 0, 0, 0, 0, 0);
            if (d < 0) { ok = 0; break; }
            long c = rattle_native_close((int)d, 0, 0, 0, 0, 0);
            if (c < 0) { ok = 0; break; }
        }
        CHECK("stress: 1000 dup/close cycles ok", ok);
        close(fd);
    }

    // --- Edge: pread64 at offset 0 on empty file ---
    {
        const char *path = "/tmp/rattle_edge_pread";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        long r = rattle_native_pread64(fd, (long)(uintptr_t)edge_buf, 100, 0, 0, 0);
        CHECK("pread64 empty file returns 0", r == 0);
        close(fd); unlink(path);
    }

    // --- Edge: pwrite64 then pread64 round trip ---
    {
        const char *path = "/tmp/rattle_edge_pwrite";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        const char *msg = "hello at offset 100";
        long w = rattle_native_pwrite64(fd, (long)(uintptr_t)msg, strlen(msg), 100, 0, 0);
        CHECK("pwrite64 at offset 100 succeeds", w == (long)strlen(msg));
        char rbuf[32];
        memset(rbuf, 0, sizeof rbuf);
        long r = rattle_native_pread64(fd, (long)(uintptr_t)rbuf, strlen(msg), 100, 0, 0);
        CHECK("pread64 at offset 100 reads back", r == (long)strlen(msg));
        CHECK("pread64 content matches", memcmp(rbuf, msg, strlen(msg)) == 0);
        close(fd); unlink(path);
    }

    // --- Edge: readv / writev with empty iov ---
    {
        int fds[2];
        pipe(fds);
        struct iovec empty_iov[1];
        long r = rattle_native_readv(fds[0], (long)(uintptr_t)empty_iov, 0, 0, 0, 0);
        CHECK("readv 0 iovecs returns 0", r == 0);
        r = rattle_native_writev(fds[1], (long)(uintptr_t)empty_iov, 0, 0, 0, 0);
        CHECK("writev 0 iovecs returns 0", r == 0);
        close(fds[0]); close(fds[1]);
    }

    // --- Edge: readv / writev with negative count ---
    {
        int fds[2];
        pipe(fds);
        long r = rattle_native_readv(fds[0], (long)(uintptr_t)NULL, -1, 0, 0, 0);
        CHECK("readv -1 count returns -EINVAL", r == -22);
        r = rattle_native_writev(fds[1], (long)(uintptr_t)NULL, -1, 0, 0, 0);
        CHECK("writev -1 count returns -EINVAL", r == -22);
        close(fds[0]); close(fds[1]);
    }

    // --- Edge: preadv2 with unsupported flags ---
    {
        int fd = open("/dev/null", O_RDONLY);
        struct iovec iov = { edge_buf, sizeof edge_buf };
        // RWF_NOWAIT = 8
        long r = rattle_native_preadv2(fd, (long)(uintptr_t)&iov, 1, 0, 0, 8);
        CHECK("preadv2 RWF_NOWAIT returns -EOPNOTSUPP", r == -95);
        close(fd);
    }

    // --- Edge: pwritev2 with RWF_APPEND at offset -1 ---
    {
        const char *path = "/tmp/rattle_edge_pwritev2";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        write(fd, "abc", 3);
        struct iovec iov = { (void *)"def", 3 };
        // RWF_APPEND = 16
        long r = rattle_native_pwritev2(fd, (long)(uintptr_t)&iov, 1, -1, 0, 16);
        CHECK("pwritev2 RWF_APPEND at -1 appends", r == 3);
        // Verify file is now 6 bytes
        struct stat st;
        fstat(fd, &st);
        CHECK("pwritev2 RWF_APPEND file is 6 bytes", st.st_size == 6);
        close(fd); unlink(path);
    }

    // --- Edge: getdents64 on bad fd ---
    {
        char d_buf[2048];
        long r = rattle_native_getdents64(9999, (long)(uintptr_t)d_buf, sizeof d_buf, 0, 0, 0);
        CHECK("getdents64 bad fd returns -EBADF", r == -9);
    }

    // --- Edge: socket with invalid domain ---
    {
        long r = rattle_native_socket(99, 1, 0, 0, 0, 0);
        CHECK("socket bad domain returns error", r < 0);
    }

    // --- Edge: socket with invalid type ---
    {
        long r = rattle_native_socket(2, 99, 0, 0, 0, 0);
        CHECK("socket bad type returns -EINVAL", r == -22);
    }

    // --- Edge: getsockopt on non-socket ---
    {
        int fd = open("/dev/null", O_RDONLY);
        int val;
        uint32_t vlen = sizeof val;
        long r = rattle_native_getsockopt(fd, 1, 4, (long)(uintptr_t)&val,
                                          (long)(uintptr_t)&vlen, 0);
        CHECK("getsockopt on non-socket returns -ENOTSOCK", r == -88);
        close(fd);
    }

    // --- Edge: setsockopt unknown option ---
    {
        int s = socket(AF_INET, SOCK_STREAM, 0);
        int val = 1;
        long r = rattle_native_setsockopt(s, 1, 999, (long)(uintptr_t)&val, 4, 0);
        CHECK("setsockopt unknown option returns -ENOPROTOOPT", r == -92);
        close(s);
    }

    // --- Edge: getsockopt unknown option ---
    {
        int s = socket(AF_INET, SOCK_STREAM, 0);
        int val;
        uint32_t vlen = sizeof val;
        long r = rattle_native_getsockopt(s, 1, 999, (long)(uintptr_t)&val,
                                          (long)(uintptr_t)&vlen, 0);
        CHECK("getsockopt unknown option returns -ENOPROTOOPT", r == -92);
        close(s);
    }

    // --- Edge: flock bad fd ---
    {
        long r = rattle_native_flock(9999, 1, 0, 0, 0, 0); // LOCK_SH
        CHECK("flock bad fd returns -EBADF", r == -9);
    }

    // --- Edge: fsync bad fd ---
    {
        long r = rattle_native_fsync(9999, 0, 0, 0, 0, 0);
        CHECK("fsync bad fd returns -EBADF", r == -9);
    }

    // --- Edge: ftruncate bad fd ---
    {
        long r = rattle_native_ftruncate(9999, 0, 0, 0, 0, 0);
        CHECK("ftruncate bad fd returns -EBADF", r == -9);
    }

    // --- Edge: truncate nonexistent ---
    {
        long r = rattle_native_truncate((long)(uintptr_t)"/nonexistent_truncate_12345", 0, 0, 0, 0, 0);
        CHECK("truncate nonexistent returns -ENOENT", r == -2);
    }

    // --- Edge: fallocate mode non-zero ---
    {
        const char *path = "/tmp/rattle_edge_fallocate";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        // mode=1 (FALLOC_FL_KEEP_SIZE) not supported
        long r = rattle_native_fallocate(fd, 1, 0, 100, 0, 0);
        CHECK("fallocate non-zero mode returns -EOPNOTSUPP", r == -95);
        close(fd); unlink(path);
    }

    // --- Edge: fallocate negative offset ---
    {
        const char *path = "/tmp/rattle_edge_fallocate2";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        long r = rattle_native_fallocate(fd, 0, -1, 100, 0, 0);
        CHECK("fallocate negative offset returns -EINVAL", r == -22);
        close(fd); unlink(path);
    }

    // --- Edge: fallocate within existing size is no-op ---
    {
        const char *path = "/tmp/rattle_edge_fallocate3";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        write(fd, "0123456789", 10);
        long r = rattle_native_fallocate(fd, 0, 0, 5, 0, 0);
        CHECK("fallocate within size returns 0", r == 0);
        struct stat st;
        fstat(fd, &st);
        CHECK("fallocate within size doesn't shrink", st.st_size == 10);
        close(fd); unlink(path);
    }

    // --- Edge: copy_file_range bad flags ---
    {
        long r = rattle_native_copy_file_range(0, 0, 1, 0, 100, 1); // flags=1 invalid
        CHECK("copy_file_range bad flags returns -EINVAL", r == -22);
    }

    // --- Edge: sendfile with offset tracking ---
    {
        const char *src = "/tmp/rattle_edge_sf_src";
        const char *dst = "/tmp/rattle_edge_sf_dst";
        int sfd = open(src, O_CREAT | O_TRUNC | O_RDWR, 0644);
        write(sfd, "abcdefghij", 10);
        int dfd = open(dst, O_CREAT | O_TRUNC | O_RDWR, 0644);
        int64_t off = 3;
        long r = rattle_native_sendfile(dfd, sfd, (long)(uintptr_t)&off, 5, 0, 0);
        CHECK("sendfile with offset copies 5 bytes", r == 5);
        CHECK("sendfile offset advanced to 8", off == 8);
        // Verify content
        lseek(dfd, 0, SEEK_SET);
        char sf_buf[10];
        int got = (int)read(dfd, sf_buf, sizeof sf_buf);
        CHECK("sendfile content is 'defgh'", got == 5 && memcmp(sf_buf, "defgh", 5) == 0);
        close(sfd); close(dfd); unlink(src); unlink(dst);
    }

    // --- Edge: openat2 with size < 24 ---
    {
        uint64_t how[3] = {0, 0, 0};
        long r = rattle_native_openat2(-100, (long)(uintptr_t)"/dev/null",
                                       (long)(uintptr_t)how, 16, 0, 0);
        CHECK("openat2 size<24 returns -EINVAL", r == -22);
    }

    // --- Edge: close_range without CLOEXEC ---
    {
        long r = rattle_native_close_range(100, 200, 0, 0, 0, 0); // flags=0 → no CLOEXEC
        CHECK("close_range no CLOEXEC returns -EINVAL", r == -22);
    }

    // --- Edge: close_range bad range ---
    {
        long r = rattle_native_close_range(200, 100, 4, 0, 0, 0); // first > last
        CHECK("close_range first>last returns -EINVAL", r == -22);
    }

    // --- Edge: utimensat with bad nanoseconds ---
    {
        const char *path = "/tmp/rattle_edge_utimens";
        int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0644);
        // nanoseconds >= 1e9 and not UTIME_NOW/OMIT
        int64_t times[4] = {100, 2000000000, 100, 0};  // 2e9 ns invalid
        long r = rattle_native_utimensat(-100, (long)(uintptr_t)path,
                                         (long)(uintptr_t)times, 0, 0, 0);
        CHECK("utimensat bad ns returns -EINVAL", r == -22);
        close(fd); unlink(path);
    }

    // --- Edge: rt_sigprocmask bad how ---
    {
        uint64_t set = 0;
        long r = rattle_native_rt_sigprocmask(99, (long)(uintptr_t)&set, 0, 8, 0, 0);
        CHECK("rt_sigprocmask bad how returns -EINVAL", r == -22);
    }

    // --- Edge: rt_sigprocmask bad sigset size ---
    {
        long r = rattle_native_rt_sigprocmask(0, 0, 0, 4, 0, 0);
        CHECK("rt_sigprocmask bad size returns -EINVAL", r == -22);
    }

    // --- Edge: rt_sigaction SIGKILL ---
    {
        uint64_t action[4] = {1, 0, 0, 0}; // SIG_IGN
        long r = rattle_native_rt_sigaction(9, (long)(uintptr_t)action, 0, 8, 0, 0); // 9 = SIGKILL
        CHECK("rt_sigaction SIGKILL returns -EINVAL", r == -22);
    }

    // --- Edge: getrandom with bad flags ---
    {
        char rbuf2[16];
        long r = rattle_native_getrandom((long)(uintptr_t)rbuf2, 16, 0x100, 0, 0, 0);
        CHECK("getrandom bad flags returns -EINVAL", r == -22);
    }

    // --- Stress: 100 getrandom calls ---
    {
        int ok = 1;
        for (int i = 0; i < 100; i++) {
            char rbuf2[32];
            long r = rattle_native_getrandom((long)(uintptr_t)rbuf2, sizeof rbuf2, 0, 0, 0, 0);
            if (r != sizeof rbuf2) { ok = 0; break; }
        }
        CHECK("stress: 100 getrandom calls succeed", ok);
    }

    // --- Edge: prctl unknown option ---
    {
        long r = rattle_native_prctl(999, 0, 0, 0, 0, 0);
        CHECK("prctl unknown returns -EINVAL", r == -22);
    }

    // --- Edge: prlimit64 on other process ---
    {
        long r = rattle_native_prlimit64(1, 7, 0, 0, 0, 0); // pid=1 (init)
        CHECK("prlimit64 other process returns -EPERM", r == -1);
    }

    // --- Edge: sched_getaffinity wrong pid ---
    {
        long r = rattle_native_sched_getaffinity(99999, 128, (long)(uintptr_t)edge_buf, 0, 0, 0);
        CHECK("sched_getaffinity bad pid returns -ESRCH", r == -3);
    }

    // --- Edge: sched_getscheduler negative pid ---
    {
        long r = rattle_native_sched_getscheduler(-1, 0, 0, 0, 0, 0);
        CHECK("sched_getscheduler -1 returns -EINVAL", r == -22);
    }

    // --- Edge: sched_getparam null buf ---
    {
        long r = rattle_native_sched_getparam(0, 0, 0, 0, 0, 0);
        CHECK("sched_getparam null buf returns -EINVAL", r == -22);
    }

    // --- Edge: getpriority invalid which ---
    {
        long r = rattle_native_getpriority(3, 0, 0, 0, 0, 0);
        CHECK("getpriority which>2 returns -EINVAL", r == -22);
    }

    // --- Edge: setpriority invalid which ---
    {
        long r = rattle_native_setpriority(3, 0, 0, 0, 0, 0);
        CHECK("setpriority which>2 returns -EINVAL", r == -22);
    }

    // --- Stress: stat 500 times ---
    {
        char stat_buf[144];
        int ok = 1;
        for (int i = 0; i < 500; i++) {
            long r = rattle_native_stat((long)(uintptr_t)"/dev/null",
                                        (long)(uintptr_t)stat_buf, 0, 0, 0, 0);
            if (r != 0) { ok = 0; break; }
        }
        CHECK("stress: 500 stat calls succeed", ok);
    }

    // --- Stress: getpid consistency ---
    {
        pid_t expected = getpid();
        int ok = 1;
        for (int i = 0; i < 1000; i++) {
            long r = rattle_native_getpid(0, 0, 0, 0, 0, 0);
            if (r != expected) { ok = 0; break; }
        }
        CHECK("stress: 1000 getpid calls consistent", ok);
    }

    // --- Stress: clock_gettime consistency ---
    {
        int ok = 1;
        int64_t prev_sec = 0, prev_nsec = 0;
        for (int i = 0; i < 100; i++) {
            int64_t ts[2];
            long r = rattle_native_clock_gettime(0, (long)(uintptr_t)ts, 0, 0, 0, 0);
            if (r != 0) { ok = 0; break; }
            if (ts[0] < prev_sec || (ts[0] == prev_sec && ts[1] < prev_nsec)) {
                ok = 0; break; // time went backwards
            }
            prev_sec = ts[0]; prev_nsec = ts[1];
        }
        CHECK("stress: clock_gettime monotonic (REALTIME)", ok);
    }

    // --- Edge: fchmod bad fd ---
    {
        long r = rattle_native_fchmod(9999, 0644, 0, 0, 0, 0);
        CHECK("fchmod bad fd returns -EBADF", r == -9);
    }

    // --- Edge: fchown bad fd ---
    {
        long r = rattle_native_fchown(9999, getuid(), getgid(), 0, 0, 0);
        CHECK("fchown bad fd returns -EBADF", r == -9);
    }

    // --- Edge: ioctl FICLONE returns -EOPNOTSUPP ---
    {
        int fd = open("/dev/null", O_RDONLY);
        long r = rattle_native_ioctl(fd, 0x40049409, 0, 0, 0, 0);
        CHECK("ioctl FICLONE returns -EOPNOTSUPP", r == -95);
        close(fd);
    }

    // --- Edge: ioctl unknown request ---
    {
        int fd = open("/dev/null", O_RDONLY);
        long r = rattle_native_ioctl(fd, 0xdeadbeef, 0, 0, 0, 0);
        CHECK("ioctl unknown returns -ENOTTY", r == -25);
        close(fd);
    }

    // --- Edge: sysinfo returns valid data ---
    {
        char si_buf[112];
        memset(si_buf, 0xff, sizeof si_buf);
        long r = rattle_native_sysinfo((long)(uintptr_t)si_buf, 0, 0, 0, 0, 0);
        CHECK("sysinfo succeeds", r == 0);
        // Check uptime > 0
        int64_t uptime;
        memcpy(&uptime, si_buf, 8);
        CHECK("sysinfo uptime > 0", uptime > 0);
        // Check total_memory > 0
        uint64_t total_mem;
        memcpy(&total_mem, si_buf + 32, 8);
        CHECK("sysinfo total_memory > 0", total_mem > 0);
        // Check unit == 1
        uint32_t unit;
        memcpy(&unit, si_buf + 104, 4);
        CHECK("sysinfo unit is 1", unit == 1);
    }

    // --- Edge: fadvise64 bad fd ---
    {
        long r = rattle_native_fadvise64(9999, 0, 0, 0, 0, 0);
        CHECK("fadvise64 bad fd returns -EBADF", r == -9);
    }

    // --- Edge: fadvise64 bad advice ---
    {
        int fd = open("/dev/null", O_RDONLY);
        long r = rattle_native_fadvise64(fd, 0, 100, 6, 0, 0);
        CHECK("fadvise64 bad advice returns -EINVAL", r == -22);
        close(fd);
    }

    // --- Edge: readahead bad fd ---
    {
        long r = rattle_native_readahead(9999, 0, 100, 0, 0, 0);
        CHECK("readahead bad fd returns -EBADF", r == -9);
    }

    // ========================================================================
    // Edge cases: EINTR resilience, NULL pointers, boundary conditions
    // ========================================================================

    printf("\n--- Edge cases ---\n");

    // --- close with EINTR: should still return 0 on macOS ---
    // On macOS, close() can return EINTR but the fd is still closed.
    // Our wrapper handles this: returns 0 if errno is EINTR.
    {
        int fds[2];
        pipe(fds);
        long r = rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        CHECK("close pipe read end returns 0", r == 0);
        r = rattle_native_close(fds[1], 0, 0, 0, 0, 0);
        CHECK("close pipe write end returns 0", r == 0);
        // Double close must fail.
        r = rattle_native_close(fds[0], 0, 0, 0, 0, 0);
        CHECK("double close returns -EBADF", r == -9);
    }

    // --- read/write with zero length ---
    {
        int fds[2];
        pipe(fds);
        long r = rattle_native_write(fds[1], (long)"", 0, 0, 0, 0);
        CHECK("write zero bytes returns 0", r == 0);
        r = rattle_native_read(fds[0], (long)(char[1]){0}, 0, 0, 0, 0);
        CHECK("read zero bytes returns 0", r == 0);
        close(fds[0]);
        close(fds[1]);
    }

    // --- stat on /dev/null ---
    {
        char buf[144];
        memset(buf, 0, sizeof buf);
        long r = rattle_native_stat((long)"/dev/null", (long)buf, 0, 0, 0, 0);
        CHECK("stat /dev/null succeeds", r == 0);
        // mode should include S_IFCHR (0020000)
        uint32_t mode;
        memcpy(&mode, buf + 24, 4);
        CHECK("stat /dev/null is character device", (mode & 0170000) == 0020000);
    }

    // --- fstat on a pipe fd ---
    {
        int fds[2];
        pipe(fds);
        char buf[144];
        memset(buf, 0, sizeof buf);
        long r = rattle_native_fstat(fds[0], (long)buf, 0, 0, 0, 0);
        CHECK("fstat pipe succeeds", r == 0);
        uint32_t mode;
        memcpy(&mode, buf + 24, 4);
        CHECK("fstat pipe is FIFO", (mode & 0170000) == 0010000);
        close(fds[0]);
        close(fds[1]);
    }

    // --- getrandom with zero length ---
    {
        long r = rattle_native_getrandom((long)(char[1]){0}, 0, 0, 0, 0, 0);
        CHECK("getrandom zero bytes returns 0", r == 0);
    }

    // --- getrandom fills buffer ---
    {
        char buf[32];
        memset(buf, 0, sizeof buf);
        long r = rattle_native_getrandom((long)buf, 32, 0, 0, 0, 0);
        CHECK("getrandom 32 bytes succeeds", r == 32);
        // Extremely unlikely to be all zeros if actually random.
        int all_zero = 1;
        for (int i = 0; i < 32; i++) {
            if (buf[i] != 0) { all_zero = 0; break; }
        }
        CHECK("getrandom produced non-zero bytes", !all_zero);
    }

    // --- socket with invalid domain ---
    {
        long r = rattle_native_socket(9999, 1, 0, 0, 0, 0);
        CHECK("socket bad domain returns error", r < 0);
    }

    // --- fcntl GETFD on a valid fd ---
    {
        int fd = open("/dev/null", O_RDONLY);
        // fcntl_getfd: Linux cmd=1, the wrapper dispatches on a1
        long r = rattle_native_fcntl(fd, 1, 0, 0, 0, 0);
        CHECK("fcntl GETFD succeeds", r >= 0);
        close(fd);
    }

    // --- poll with zero fds ---
    {
        long r = rattle_native_poll(0, 0, 0, 0, 0, 0);
        CHECK("poll zero fds returns 0", r == 0);
    }

    // --- Results ---
    printf("\n=== Results: %d passed, %d failed ===\n", tests_passed, tests_failed);
    return tests_failed > 0 ? 1 : 0;
}
