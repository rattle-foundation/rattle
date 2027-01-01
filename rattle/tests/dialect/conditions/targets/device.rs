// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `dev()` gives the device's number as the system writes it: on a Mac macOS's `dev_t`, 8 bits of major number above 24 of
//! minor number, widened with its sign. `st_dev()` has Linux's form on both, with the same two numbers.

use std::os::linux::fs::MetadataExt as Linux;
use std::os::unix::fs::MetadataExt;

fn main() -> u8 {
    let mut wrong = 0;
    for path in [".", "/dev", "/dev/null"] {
        let status = std::fs::metadata(path).unwrap();
        for (found, linux) in [(status.dev(), status.st_dev()), (status.rdev(), status.st_rdev())] {
            let major = linux >> 32 & 0xffff_f000 | linux >> 8 & 0xfff;
            let minor = linux >> 12 & 0xffff_ff00 | linux & 0xff;
            let own = if cfg!(target_os = "macos") { (major << 24 | minor) as u32 as i32 as i64 as u64 } else { linux };
            if found != own {
                println!("{path}: {found:#x}, and not {own:#x}, for the device {major}, {minor}");
                wrong += 1;
            }
        }
    }
    wrong
}
