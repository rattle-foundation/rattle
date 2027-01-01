#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The numbers of macOS and of Linux in std's table are right, name by name (no compiler needed):
    python3 -m unittest discover -s tools/library -p 'test_*.py'

`std` and the runtime of the ARM64 backend read one table, `os/darwin.rt`. So two of its rows that are exchanged cancel out where a
program sees macOS's numbers, and the tests that run programs pass. Here each row is compared with the numbers by name. The
system that runs the test says what the names mean on it, through Python's `errno`, `signal` and `os`: a Mac checks the
numbers of macOS below, and x86-64 Linux those of Linux.
"""
import errno
import os
import platform
import re
import signal
import sys
import unittest
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[2] / "rattle/library/std/src"
MAC = sys.platform == "darwin"
LINUX = sys.platform == "linux" and platform.machine() == "x86_64"

# Each name, macOS's number (sys/errno.h), and Linux's (asm-generic/errno.h), or - for a name that only one has.
ERRORS = """
    EPERM 1 1, ENOENT 2 2, ESRCH 3 3, EINTR 4 4, EIO 5 5, ENXIO 6 6, E2BIG 7 7, ENOEXEC 8 8, EBADF 9 9, ECHILD 10 10,
    EDEADLK 11 35, ENOMEM 12 12, EACCES 13 13, EFAULT 14 14, ENOTBLK 15 15, EBUSY 16 16, EEXIST 17 17, EXDEV 18 18,
    ENODEV 19 19, ENOTDIR 20 20, EISDIR 21 21, EINVAL 22 22, ENFILE 23 23, EMFILE 24 24, ENOTTY 25 25, ETXTBSY 26 26,
    EFBIG 27 27, ENOSPC 28 28, ESPIPE 29 29, EROFS 30 30, EMLINK 31 31, EPIPE 32 32, EDOM 33 33, ERANGE 34 34, EAGAIN 35 11,
    EINPROGRESS 36 115, EALREADY 37 114, ENOTSOCK 38 88, EDESTADDRREQ 39 89, EMSGSIZE 40 90, EPROTOTYPE 41 91,
    ENOPROTOOPT 42 92, EPROTONOSUPPORT 43 93, ESOCKTNOSUPPORT 44 94, ENOTSUP 45 95, EPFNOSUPPORT 46 96, EAFNOSUPPORT 47 97,
    EADDRINUSE 48 98, EADDRNOTAVAIL 49 99, ENETDOWN 50 100, ENETUNREACH 51 101, ENETRESET 52 102, ECONNABORTED 53 103,
    ECONNRESET 54 104, ENOBUFS 55 105, EISCONN 56 106, ENOTCONN 57 107, ESHUTDOWN 58 108, ETOOMANYREFS 59 109,
    ETIMEDOUT 60 110, ECONNREFUSED 61 111, ELOOP 62 40, ENAMETOOLONG 63 36, EHOSTDOWN 64 112, EHOSTUNREACH 65 113,
    ENOTEMPTY 66 39, EPROCLIM 67 -, EUSERS 68 87, EDQUOT 69 122, ESTALE 70 116, EREMOTE 71 66, EBADRPC 72 -,
    ERPCMISMATCH 73 -, EPROGUNAVAIL 74 -, EPROGMISMATCH 75 -, EPROCUNAVAIL 76 -, ENOLCK 77 37, ENOSYS 78 38, EFTYPE 79 134,
    EAUTH 80 -, ENEEDAUTH 81 -, EPWROFF 82 -, EDEVERR 83 -, EOVERFLOW 84 75, EBADEXEC 85 -, EBADARCH 86 -, ESHLIBVERS 87 -,
    EBADMACHO 88 -, ECANCELED 89 125, EIDRM 90 43, ENOMSG 91 42, EILSEQ 92 84, ENOATTR 93 -, EBADMSG 94 74, EMULTIHOP 95 72,
    ENODATA 96 61, ENOLINK 97 67, ENOSR 98 63, ENOSTR 99 60, EPROTO 100 71, ETIME 101 62, EOPNOTSUPP 102 95,
    ENOPOLICY 103 -, ENOTRECOVERABLE 104 131, EOWNERDEAD 105 130, EQFULL 106 -, ENOTCAPABLE 107 -
"""

# signal.h of both.
SIGNALS = """
    SIGHUP 1 1, SIGINT 2 2, SIGQUIT 3 3, SIGILL 4 4, SIGTRAP 5 5, SIGABRT 6 6, SIGEMT 7 -, SIGFPE 8 8, SIGKILL 9 9,
    SIGBUS 10 7, SIGSEGV 11 11, SIGSYS 12 31, SIGPIPE 13 13, SIGALRM 14 14, SIGTERM 15 15, SIGURG 16 23, SIGSTOP 17 19,
    SIGTSTP 18 20, SIGCONT 19 18, SIGCHLD 20 17, SIGTTIN 21 21, SIGTTOU 22 22, SIGIO 23 29, SIGXCPU 24 24, SIGXFSZ 25 25,
    SIGVTALRM 26 26, SIGPROF 27 27, SIGWINCH 28 28, SIGINFO 29 -, SIGUSR1 30 10, SIGUSR2 31 12, SIGPWR - 30, SIGSTKFLT - 16
"""

# fcntl.h of both. Linux's O_SYNC is O_DSYNC and this bit. Of the flags that Linux lacks, `std` takes this one alone.
FLAGS = """
    O_CREAT 0x200 0x40, O_EXCL 0x800 0x80, O_TRUNC 0x400 0x200, O_NOCTTY 0x20000 0x100, O_APPEND 0x8 0x400,
    O_NONBLOCK 0x4 0x800, O_DSYNC 0x400000 0x1000, O_SYNC 0x80 0x100000, O_DIRECTORY 0x100000 0x10000,
    O_NOFOLLOW 0x100 0x20000, O_CLOEXEC 0x1000000 0x80000, O_NOFOLLOW_ANY 0x20000000 -
"""


def numbers(text):
    """The rows of one of the lists above: a name, macOS's number and Linux's, or None."""
    rows = [row.split() for row in text.replace("\n", " ").split(",")]
    return [(name, *(None if it == "-" else int(it, 0) for it in rest)) for name, *rest in rows]


def table(pattern):
    """The part of `os/darwin.rt` that the pattern finds, without comments."""
    found = re.search(pattern, (LIBRARY / "os/darwin.rt").read_text(encoding="utf-8"), re.DOTALL)
    return re.sub(r"//[^\n]*", "", found[1])


class DarwinNumbers(unittest.TestCase):
    def test_each_error(self):
        rows = [int(it) for it in re.findall(r"\d+", table(r"const LINUX_ERRORS: \[u8; \d+\] = \[(.*?)\];"))]
        # The row of 0, which is no error, is first. The last error has no row, which is the same as 0.
        self.assertEqual(rows + [0], [0] + [linux or 0 for _, _, linux in numbers(ERRORS)])
        self.assertEqual([darwin for _, darwin, _ in numbers(ERRORS)], list(range(1, len(rows) + 1)))
        self.assertEqual(int(table(r"const LAST_ERROR: u32 = (\d+);")), len(rows))

    def test_each_signal(self):
        arms = table(r"fn darwin_signal\(linux: u32\) -> u32 \{(.*?)\n\}").replace("NO_SIGNAL", "64")
        changed = {int(linux): int(darwin) for linux, darwin in re.findall(r"(\d+) => (\d+)", arms)}
        expected = {linux: darwin or 64 for _, darwin, linux in numbers(SIGNALS) if linux and linux != darwin}
        self.assertEqual(changed, expected)
        self.assertEqual(sorted(linux for _, _, linux in numbers(SIGNALS) if linux), list(range(1, 32)))

    def test_each_flag(self):
        # A flag that Linux lacks keeps macOS's number, which then has to be no flag of Linux.
        rows = re.findall(r"\((\w+), (\w+)\)", table(r"const OPEN_FLAGS: \[\(u32, u32\); \d+\] = \[(.*?)\];"))
        self.assertEqual(sorted((int(linux, 0), int(darwin, 0)) for linux, darwin in rows),
                         sorted((linux or darwin, darwin) for _, darwin, linux in numbers(FLAGS)))

    @unittest.skipUnless(MAC, "the texts are those of macOS's strerror")
    def test_each_text(self):
        source = (LIBRARY / "third_party/llvm_libc/error_texts.arm64-macos.rt").read_text(encoding="utf-8")
        texts = {int(number): text for number, text in re.findall(r'(\d+) => Some\("([^"]*)"\)', source)}
        self.assertEqual(list(texts), list(range(108)))
        for number, text in texts.items():
            # A macOS that is older than an error has no text for it.
            if not os.strerror(number).startswith("Unknown error"):
                with self.subTest(number):
                    self.assertEqual(text, os.strerror(number))

    @unittest.skipUnless(MAC or LINUX, "these lists are macOS's and x86-64 Linux's")
    def test_this_system_has_the_numbers_of_the_lists(self):
        for text, system in ((ERRORS, errno), (SIGNALS, signal), (FLAGS, os)):
            for name, darwin, linux in numbers(text):
                with self.subTest(name):
                    # A Python that is older than a name lacks it.
                    if LINUX and name == "EFTYPE" and not hasattr(system, name):
                        self.skipTest("this Python lacks Linux EFTYPE (added in Linux 7.2)")
                    if hasattr(system, name):
                        ours = darwin if MAC else linux | 0x1000 if name == "O_SYNC" else linux
                        self.assertEqual(getattr(system, name), ours)


if __name__ == "__main__":
    unittest.main()
