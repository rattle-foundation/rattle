// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Says which target it was built for, by `cfg` and by `std::env::consts`. `targets.sh` gives it what to expect. It
//! doesn't print for Windows, since the interpreter has no Windows functions.

use std::env::consts;

#[cfg(target_os = "macos")]
fn system() -> &'static str { "macos" }
#[cfg(target_os = "linux")]
fn system() -> &'static str { "linux" }
#[cfg(target_os = "windows")]
fn system() -> &'static str { "windows" }

#[cfg(target_arch = "aarch64")]
fn processor() -> &'static str { "aarch64" }
#[cfg(target_arch = "x86_64")]
fn processor() -> &'static str { "x86_64" }

#[cfg(all(unix, target_family = "unix"))]
fn family() -> &'static str { "unix" }
#[cfg(all(windows, target_family = "windows"))]
fn family() -> &'static str { "windows" }

fn main() -> u8 {
    let found = format!(
        "cfg {} {} {} consts {} {} {} {:?} {:?} {:?} {:?} {:?}",
        processor(),
        system(),
        family(),
        consts::ARCH,
        consts::OS,
        consts::FAMILY,
        consts::DLL_PREFIX,
        consts::DLL_SUFFIX,
        consts::DLL_EXTENSION,
        consts::EXE_SUFFIX,
        consts::EXE_EXTENSION,
    );
    #[cfg(not(windows))]
    println!("{found}");
    if found == env!("EXPECTED") { 0 } else { 1 }
}
