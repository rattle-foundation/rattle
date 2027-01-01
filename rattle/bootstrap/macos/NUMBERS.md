# The system's numbers in `std` on a Mac

This is about a program that is built with `--unproved --target arm64-macos`. One with a proof has the `std` that is proved, x86-64 Linux's, with Linux's numbers everywhere.

Inside, `std` works with Linux's numbers (x86-64) on every system, and the runtime of the ARM64 backend turns them into macOS's for each call. Where Rust's `std` shows a number of the system, `std` turns Linux's into macOS's once more. The tables are in [`os/darwin.rt`](../../library/std/src/os/darwin.rt), and the files that a Mac reads in place of the plain ones are `NAME.arm64-macos.rt`.

## macOS's numbers

| Item | On Linux (x86-64) | On a Mac |
|---|---|---|
| `io::Error::raw_os_error`, `from_raw_os_error`, `kind`, `Display`, `Debug` | EAGAIN 11, ENAMETOOLONG 36 | 35, 63, and the texts of macOS's `strerror`. Any `i32` that a program gives comes back |
| `From<io::Errno> for io::Error` | keeps the number | an `Errno` has Linux's number, and the error macOS's: 36 becomes 63 |
| `take_error` of the TCP, UDP and Unix sockets | Linux's error | macOS's |
| `OpenOptionsExt::custom_flags`, `Debug` of `OpenOptions` | O_NOFOLLOW 0x20000, O_CREAT 0x40 | 0x100, 0x200 |
| `ExitStatusExt::from_raw`, `into_raw`, `signal`, `stopped_signal`, `continued`, and `Display` and `Debug` of `ExitStatus` | SIGUSR1 10, SIGBUS 7, a child that continued 0xffff | 30, 10, 0x137f |
| `os::unix::fs::MetadataExt::dev`, `rdev` | the major number from bit 8 | macOS's `dev_t`: the major number from bit 24, and the sign widened |
| `os::unix::net::SocketAddr::from_pathname` | up to 107 bytes | up to 103, and so `from_abstract_name`, whose names macOS doesn't have |
| `env::consts`, and `cfg` in `.rs` files | x86_64, linux, `.so` | aarch64, macos, `.dylib` |
| `signal::Signal::number` and `from_number` | User1 and User2 are 10 and 12 | 30 and 31 |

On a Mac, `Signal::from_number` accepts 1, 2, 3, 15, 28, 30 and 31. It gives `None` for every other number, including 10 and 12 (SIGBUS and SIGSYS). For each supported signal, `Signal::from_number(signal.number())` gives `Some(signal)`.

Keep the Linux numbers when using the raw calls below. In particular, a Mac program that used to pass `Signal::User1.number()` or `Signal::User2.number()` to `os::unproved::kill` must pass 10 or 12 there instead. The runtime already translates those numbers. The same rule applies to bits in the raw signal mask. `os::linux::signalfd4` answers ENOSYS on macOS. `Signals` uses a kqueue there.

## Linux's numbers

These are Rattle's own, and Rust's `std` for macOS doesn't have them.

| Item | Why |
|---|---|
| `std::os::linux`, `os::linux::fs::MetadataExt` (`st_dev` and `st_rdev` too) | Linux's calls, by name |
| `std::os::unproved` | raw answers, signals, masks and wait words of the same calls |
| `io::Errno`, and what gives one: `io::read`, `io::write`, the vectored functions and the messages | "Linux's number for an error" |

So a program that picks a number by `cfg`, or takes it from the `libc` crate, must not give it to one of these. Nothing says that it is wrong:

| The program | What happens on a Mac |
|---|---|
| gives macOS's O_NOFOLLOW 0x100 to `os::linux::openat` | it is Linux's O_NOCTTY, and a link is followed |
| gives macOS's SIGCONT 19 to `os::unproved::kill` | it is Linux's SIGSTOP, and the process stops |
| compares the answer of `os::linux::read` with macOS's `-EAGAIN`, -35 | the answer is -11, so it isn't equal |

Modes, ids, inodes, sizes, times, exit codes, process ids, descriptors, ports, hops and the indexes of interfaces are the same on both.

## Numbers that the other system doesn't have

- **18 errors that only macOS has**: 67, 72 to 76, 80 to 83, 85 to 88, 93, 103, 106 and 107. Where a program sees Linux's numbers they are 1024 and more: ENOATTR 93 is 1117. An error that Linux has too, under another number, keeps Linux's. For example, EFTYPE is 79 on macOS and 134 in Linux 7.2. `io::Error` shows macOS's number. The numbers from 1024 on may still change before 1.0.
- **EOPNOTSUPP 102**: Linux has one number, 95, for it and for ENOTSUP. So when a call to the system fails with 102, `raw_os_error` says 45, which is ENOTSUP. The kind is the same, `Unsupported`. A 102 that the program gives to `from_raw_os_error` stays 102.
- **Errors that only Linux has**, such as ENOMEDIUM 123: `std` makes none on a Mac. If a program turns such an `Errno` into an `io::Error`, `raw_os_error` is `None`, and the text has Linux's number.
- **Flags that only macOS has**, O_EVTONLY, O_SYMLINK, O_SHLOCK, O_EXLOCK, O_CLOFORK, O_EXEC, O_SEARCH, O_RESOLVE_BENEATH, O_UNIQUE, O_ALERT and O_POPUP, and every bit that no system defines: `open` refuses them with `InvalidInput`, `custom_flags(-1)` too. Rust's `std` passes them on. O_ASYNC, which Linux has too, is refused on both.
- **O_NOFOLLOW_ANY 0x20000000**, which only macOS has too, is taken: with it `open` refuses a link anywhere in the path, and `stack/ui` and `stack/ui-pwa` need that. `os::linux::openat` takes it under the same number.
- **SIGEMT and SIGINFO**: 7 and 29 in an `ExitStatus`, 71 and 93 in the word that `os::unproved::wait4` gives. A signal mask leaves them out.

## A program that brings Linux's flags

`custom_flags` on a Mac takes a number for what it means there. So a program that gives one of Linux's asks for something else, and these go wrong with no error:

| Linux's flag | On a Mac it is | What happens |
|---|---|---|
| O_NOFOLLOW 0x20000 | O_NOCTTY | a link is followed |
| O_EXCL 0x80 | O_SYNC | a file that is there is opened, where Linux refuses it |
| O_APPEND 0x400 | O_TRUNC | the file is emptied, where Linux writes at its end |
| O_TRUNC 0x200 | O_CREAT | the file isn't emptied |
| O_NONBLOCK 0x800 | O_EXCL | opening a named pipe that has no writer waits |

The program has to pick the number by the system, as in Rust, or use the methods `create_new`, `append` and `truncate`, which are right on both.

## Code for macOS that was skipped before

`cfg(target_os = "macos")` was false in a program for a Mac, so such lines were skipped. They are compiled now, and `cfg(target_os = "linux")` is false. Rattle's `std` doesn't have Rust's `std::os::macos`, so a program with this line was built before and isn't any more:

```rust
#[cfg(target_os = "macos")]
use std::os::macos::fs::MetadataExt;
```

The error is "nothing named `macos` is in scope". `std::os::unix::fs::MetadataExt` works on both systems, with `ino` in place of `st_ino`.

## Tests

`tests/dialect/conditions/targets` compares `cfg` and `env::consts` with rustc's, and tries these numbers for each target. The backend's unit tests go over every error, wait word and choice of flags. `tools/library/test_darwin_numbers.py` compares the tables with the numbers by name, and on a Mac with the system's own numbers and texts. Where the expected output of a test has one of the numbers, a file `NAME.arm64-macos.EXT` beside `NAME.EXT` has what a Mac writes, and `check_programs.py` takes that one.
