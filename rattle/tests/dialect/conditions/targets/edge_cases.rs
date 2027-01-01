// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What std makes of the system's numbers where a program sees them: errors, wait words, `open`'s flags and the length of a
//! socket's path. It makes no system call that has to succeed, so `targets.sh` interprets it for each target, and a
//! machine with Linux tries macOS's cases too.

use std::fs::OpenOptions;
use std::io::{Errno, Error, ErrorKind};
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::net::SocketAddr;
use std::os::unix::process::ExitStatusExt;
use std::process::ExitStatus;

/// (the system's number, its kind, Linux's number)
#[cfg(target_os = "macos")]
const ERRORS: [(i32, ErrorKind, u16); 8] = [
    (1, ErrorKind::PermissionDenied, 1), (2, ErrorKind::NotFound, 2), (4, ErrorKind::Interrupted, 4),
    (11, ErrorKind::Deadlock, 35), (35, ErrorKind::WouldBlock, 11), (45, ErrorKind::Unsupported, 95),
    (63, ErrorKind::InvalidFilename, 36), (66, ErrorKind::DirectoryNotEmpty, 39),
];
#[cfg(not(target_os = "macos"))]
const ERRORS: [(i32, ErrorKind, u16); 8] = [
    (1, ErrorKind::PermissionDenied, 1), (2, ErrorKind::NotFound, 2), (4, ErrorKind::Interrupted, 4),
    (11, ErrorKind::WouldBlock, 11), (35, ErrorKind::Deadlock, 35), (36, ErrorKind::InvalidFilename, 36),
    (39, ErrorKind::DirectoryNotEmpty, 39), (95, ErrorKind::Unsupported, 95),
];
/// (the system's number, its text)
#[cfg(target_os = "macos")]
const TEXTS: [(i32, &str); 5] = [
    (6, "Device not configured"), (16, "Resource busy"), (62, "Too many levels of symbolic links"),
    (66, "Directory not empty"), (102, "Operation not supported on socket"),
];
#[cfg(not(target_os = "macos"))]
const TEXTS: [(i32, &str); 5] = [
    (6, "No such device or address"), (16, "Device or resource busy"), (39, "Directory not empty"),
    (40, "Too many levels of symbolic links"), (95, "Operation not supported"),
];
/// (the word, how it ended, the signal or code in it)
#[cfg(target_os = "macos")]
const WORDS: &[(i32, &str)] = &[
    (0x0700, "exit status: 7"), (10, "signal: 10 (SIGBUS)"), (30, "signal: 30 (SIGUSR1)"), (7, "signal: 7 (SIGEMT)"),
    (0x117f, "stopped (not terminated) by signal: 17 (SIGSTOP)"), (0x137f, "continued (WIFCONTINUED)"),
];
#[cfg(target_os = "linux")]
const WORDS: &[(i32, &str)] = &[
    (0x0700, "exit status: 7"), (7, "signal: 7 (SIGBUS)"), (10, "signal: 10 (SIGUSR1)"), (30, "signal: 30 (SIGPWR)"),
    (0x137f, "stopped (not terminated) by signal: 19 (SIGSTOP)"), (0xffff, "continued (WIFCONTINUED)"),
];
/// Windows has a code in place of the word.
#[cfg(windows)]
const WORDS: &[(i32, &str)] = &[(7, "exit code: 7"), (0x0700, "exit code: 1792")];
#[cfg(target_os = "macos")]
const LIMITS: (i32, usize) = (0x10, 104); // O_SHLOCK, which Linux lacks; the bytes of `sun_path`
#[cfg(not(target_os = "macos"))]
const LIMITS: (i32, usize) = (0x4000, 108); // O_DIRECT, which std doesn't take

fn main() {
    for (number, kind, linux) in ERRORS {
        assert_eq!(Error::from_raw_os_error(number).kind(), kind);
        assert_eq!(Error::from(Errno(linux)).raw_os_error(), Some(number));
    }
    for (number, text) in TEXTS {
        assert_eq!(Error::from_raw_os_error(number).to_string(), format!("{text} (os error {number})"));
    }
    // Any number comes back as it went in, and one that is no error has no kind.
    for number in [i32::MIN, -1022, -1013, -1, 0, 1024, 1059, 1147, 70000, i32::MAX] {
        assert_eq!(Error::from_raw_os_error(number).raw_os_error(), Some(number));
        assert_eq!(Error::from_raw_os_error(number).kind(), ErrorKind::Uncategorized);
    }
    if cfg!(target_os = "macos") {
        assert_eq!(Error::from(Errno(123)).raw_os_error(), None); // ENOMEDIUM, which macOS lacks
        assert_eq!(Error::from(Errno(1091)).raw_os_error(), Some(67)); // EPROCLIM, which Linux lacks
        assert_eq!(Error::from(Errno(1132)).raw_os_error(), Some(108)); // the first after macOS's last error
        assert_eq!(Error::from_raw_os_error(102).kind(), ErrorKind::Unsupported);
    }
    for &(word, text) in WORDS {
        assert_eq!(ExitStatus::from_raw(word).to_string(), text);
        assert_eq!(ExitStatus::from_raw(word).into_raw(), word);
    }
    let (flag, bytes) = LIMITS;
    let refused = OpenOptions::new().read(true).custom_flags(flag).open("no such file").err().map(|it| it.kind());
    assert_eq!(refused, Some(ErrorKind::InvalidInput));
    assert!(SocketAddr::from_pathname("x".repeat(bytes - 1)).is_ok());
    assert!(SocketAddr::from_pathname("x".repeat(bytes)).is_err());
}
