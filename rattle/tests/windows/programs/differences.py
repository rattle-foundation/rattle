# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# What ../std/compare.py needs to know to compare the programs of tests/programs and tests/library with their Linux results.

# A program that panics runs `ud2`, which ends a Linux process with SIGILL (shell status 132), and a Windows process with the exception
# STATUS_ILLEGAL_INSTRUCTION. An overflow's `int3` ends with SIGTRAP (133) there, and STATUS_BREAKPOINT here.
STATUS = {132: -1073741795, 133: -2147483645}

# A program that prints something else on Windows, for a reason of Windows, and what it prints there.
DIFFERENT = {
    # The default time to live of a socket is 64 on Linux and 128 on Windows (the system's setting: `netsh interface ipv4 show
    # global`). The test prints it first.
    "library_net__options": (0, lambda text: text.replace(b"64 1\n", b"128 1\n", 1)),
}

# A program that ends differently on Windows, as KEY: (CATEGORY, WHY, HOW). HOW is what it did on the test machine: the exit status
# that run.ps1 wrote (or `build_failed` or `link_failed`), and the first 16 hex digits of the SHA-256 of its standard output (`-` for
# a program that did not build). compare.py prints both for a program that fails in another way. A program that has none of these is in `skipped.json` (it has
# no meaning on Windows) or passes. The categories:
#   by design   `os/windows` says in its own documentation that Windows cannot do it as Linux does.
#   missing     a Linux call that still answers -38 (ENOSYS) or another error on Windows, and that a program may need.
#   test        the test depends on a detail of Linux that Windows does not share.
KNOWN = {
    "programs_linux_options__options": ("by design", "`reuseport` is ENOPROTOOPT (92), so the last bind of a shared port is EADDRINUSE; and the raw options "
                                        "show Windows' own defaults and limits: keepintvl 1 (Linux 75), keepcnt 10 (9), IPv6 hops 128 (64), "
                                        "buffers of 0 stay 0, IPV6_V6ONLY is on",
        ("0", "bd2e385ceff5689c")),
    "programs_linux_tcp__tcp": ("by design and missing", "raw `tcp_info`, `quickack`, `user_timeout`, `rto_max_ms`, `rto_min_us` are ENOPROTOOPT (see "
                                "os/windows/net/options.rt); `ioctl_tiocoutq` and `prctl_set_name`/`prctl_get_name` are not written and answer ENOSYS (-38)",
        ("0", "a86b431fe8756130")),
    "library_io__vectored": ("by design", "`read_vectored` of a pipe stops after the first buffer that gave bytes (4 bytes on Linux, 2 here): "
                             "os/windows/files/vectored.rt gives the reason, a second `read` could wait for ever",
        ("-1073741795", "6c75f03358c21aae")),
    "library_net__sockets": ("by design", "its last line writes to an `AF_UNIX` socket whose peer is closed: Linux says `EPIPE` at once, Winsock takes "
                             "the first write and says `ECONNRESET` to the next (`UnixStream::pair`, documented in os/windows/net/pair.rt); "
                             "every line before it is equal once `UdpSocket::send` without a peer gives `EDESTADDRREQ`",
        ("0", "4c1518be36dc1b08")),
    "library_paths__attributes": ("missing, and the test", "`chown` and `fchown` answer EPERM, since Windows has no users to give a file to. Its first four lines also differ: a file time has steps of "
                                  "100 ns on Windows, and the test sets 999,999,999 ns; and the length of a symlink is 0 here, 5 on Linux",
        ("1", "8cde392496162f05")),
    "library_paths__copies": ("test", "its last copy is `fs::copy(\"target\", \"target\")`, which on Linux opens the file for writing, cuts it and gives 0; "
                              "`CopyFileExW` of a file onto itself is `ERROR_SHARING_VIOLATION` (`EBUSY`) and changes nothing, as Rust's `std` on Windows does "
                              "(documented in os/windows/files/copying.rt); every line before it is equal",
        ("1", "623df536dfeb651f")),
    "library_process__exit": ("test", "it ends with `process::exit(-249)`: the exit status of Windows has 32 bits, as with Rust's `std` there, and Linux keeps "
                              "the low 8, which are 7",
        ("-249", "fc2a1827148a9e54")),
}
