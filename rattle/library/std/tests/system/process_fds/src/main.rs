// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The parent counts its own descriptors after each start, for each way of starting a program by itself and then
//! for all of them together. A loss in one way shows in its own line, and no second process is in the count.

use std::collections::BTreeSet;
use std::process::{Command, Stdio};

fn open_descriptors() -> usize {
    // macOS has no `/proc` and lists them in `/dev/fd`.
    let linux = std::path::Path::new("/proc/self/fd").exists();
    std::fs::read_dir(if linux { "/proc/self/fd" } else { "/dev/fd" }).unwrap().count()
}

/// Runs `round` that many times and says whether the count was the same after each. The sets go to standard error.
fn check(name: &str, rounds: usize, mut round: impl FnMut(usize)) {
    let before = open_descriptors();
    let mut after = BTreeSet::new();
    for number in 0..rounds {
        round(number);
        after.insert(open_descriptors());
    }
    eprintln!("{name}: before {before}, after {after:?}, {rounds} rounds");
    let kept = after.len() == 1 && after.contains(&before);
    println!("{name}: {}", if kept { "kept nothing" } else { "LOST DESCRIPTORS" });
}

fn main() {
    check("piped and waited", 500, |_| {
        let mut command = Command::new("true");
        command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        assert!(command.status().unwrap().success());
    });
    // A dropped child is not waited for, so it stays a zombie until this program ends. A Mac lets one user have
    // about a thousand processes, and several of these programs may run at once, so the rounds that drop are few.
    // The count is taken after every round, so one descriptor lost in each is still seen.
    check("piped and dropped", 100, |_| {
        let mut command = Command::new("true");
        command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        drop(command.spawn().unwrap());
    });
    check("failed start", 500, |_| {
        assert!(Command::new("/no/such/program").spawn().is_err());
    });
    check("output", 500, |_| {
        assert!(Command::new("true").output().unwrap().status.success());
    });
    check("status", 500, |_| {
        assert!(Command::new("true").status().unwrap().success());
    });
    check("all together", 2000, |round| {
        let mut command = Command::new("true");
        if round % 3 == 0 {
            command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        }
        if round % 20 == 0 {
            drop(command.spawn().unwrap());
        } else {
            assert!(command.status().unwrap().success());
        }
        assert!(Command::new("/no/such/program").spawn().is_err());
    });
}
