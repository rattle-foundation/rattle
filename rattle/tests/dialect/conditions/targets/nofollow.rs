// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Opens a symbolic link with `O_NOFOLLOW`, whose number the program picks by the target's name: by `cfg`, and by
//! `std::env::consts`. If std took another system's flags than those names say, the link would be followed with no error.
//! On a Mac also `O_NOFOLLOW_ANY`, which refuses a link anywhere in the path. Linux has no such flag.

use std::env::consts;
use std::os::unix::fs::OpenOptionsExt;

#[cfg(target_os = "macos")]
const BY_CFG: i32 = 0x100;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const BY_CFG: i32 = 0x2_0000;
#[cfg(all(target_os = "linux", target_arch = "aarch64"))]
const BY_CFG: i32 = 0x8000;
#[cfg(target_os = "macos")]
const ELOOP: i32 = 62;
#[cfg(target_os = "linux")]
const ELOOP: i32 = 40;

/// Whether `O_NOFOLLOW_ANY` opens a path without links, and refuses one that goes through a link to a folder.
#[cfg(target_os = "macos")]
fn no_link_on_the_way(folder: &str) -> bool {
    // The path has to be a canonical one: a Mac's temporary folders are behind a link.
    let folder = std::fs::canonicalize(folder).unwrap();
    std::fs::create_dir(folder.join("inner")).unwrap();
    std::fs::write(folder.join("inner/file"), "x").unwrap();
    std::os::unix::fs::symlink("inner", folder.join("outer")).unwrap();
    let open = |name: &str, flag| {
        let opened = std::fs::OpenOptions::new().read(true).custom_flags(flag).open(folder.join(name));
        opened.map(|_| ()).map_err(|error| error.raw_os_error())
    };
    // With O_NOFOLLOW, which looks at the last name alone, the way through the link is open.
    open("inner/file", 0x2000_0000) == Ok(())
        && open("outer/file", BY_CFG) == Ok(())
        && open("outer/file", 0x2000_0000) == Err(Some(ELOOP))
}

#[cfg(not(target_os = "macos"))]
fn no_link_on_the_way(_: &str) -> bool { true }

fn main() -> u8 {
    let by_name = match (consts::OS, consts::ARCH) {
        ("macos", _) => 0x100,
        (_, "aarch64") => 0x8000,
        _ => 0x2_0000,
    };
    let folder = format!("nofollow.{}", std::process::id());
    std::fs::create_dir(&folder).unwrap();
    let (target, link) = (format!("{folder}/target"), format!("{folder}/link"));
    std::fs::write(&target, "x").unwrap();
    std::os::unix::fs::symlink("target", &link).unwrap();
    let open = |flag| std::fs::OpenOptions::new().read(true).custom_flags(flag).open(&link);
    // With no flag the link has to open. Then an error with a flag comes from the flag.
    let followed = open(0).is_ok();
    let error = |flag| open(flag).err()?.raw_os_error();
    let errors = [error(BY_CFG), error(by_name)];
    let refused_on_the_way = no_link_on_the_way(&folder);
    std::fs::remove_dir_all(&folder).unwrap();
    println!("opened with no flag: {followed}, the error with the flag by cfg: {:?}, by consts: {:?}", errors[0], errors[1]);
    if !refused_on_the_way { println!("O_NOFOLLOW_ANY doesn't do what macOS says"); }
    if followed && refused_on_the_way && errors == [Some(ELOOP), Some(ELOOP)] { 0 } else { 1 }
}
