// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `write_atomic`: the file is the old one or the new one, never part of one.

use crate::write_atomic;
use std::fs;
use std::io::{self, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Folder(PathBuf);

impl Folder {
    fn new() -> Folder {
        static N: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!("files-atomic-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
        fs::create_dir_all(&path).unwrap();
        Folder(path)
    }

    fn names(&self) -> Vec<String> {
        let mut names: Vec<String> = fs::read_dir(&self.0).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
        names.sort();
        names
    }
}

impl Drop for Folder {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn the_new_file_takes_the_place_of_the_old_one_only_when_it_is_whole() {
    let folder = Folder::new();
    let path = folder.0.join("a.txt");
    write_atomic(&path, |out| out.write_all(b"one")).unwrap();
    assert_eq!(fs::read(&path).unwrap(), b"one");
    write_atomic(&path, |out| {
        out.write_all(b"tw")?;
        assert_eq!(fs::read(&path).unwrap(), b"one");
        out.write_all(b"o")
    })
    .unwrap();
    assert_eq!(fs::read(&path).unwrap(), b"two");
    assert_eq!(folder.names(), ["a.txt"]);
}

#[test]
fn a_write_that_fails_leaves_the_old_file_and_no_other() {
    let folder = Folder::new();
    let path = folder.0.join("a.txt");
    fs::write(&path, b"one").unwrap();
    let failed = write_atomic(&path, |out| {
        out.write_all(b"half")?;
        Err(io::Error::other("full"))
    });
    assert_eq!(failed.unwrap_err().to_string(), "full");
    assert_eq!(fs::read(&path).unwrap(), b"one");
    assert_eq!(folder.names(), ["a.txt"]);
}

#[test]
fn a_leftover_of_a_killed_program_is_passed_over() {
    let folder = Folder::new();
    for n in 0..200 {
        fs::write(folder.0.join(format!(".atomic-{}-{n}", std::process::id())), b"left").unwrap();
    }
    write_atomic(&folder.0.join("a.txt"), |out| out.write_all(b"one")).unwrap();
    assert_eq!(fs::read(folder.0.join("a.txt")).unwrap(), b"one");
    assert_eq!(folder.names().len(), 201);
}

#[test]
fn a_refused_rename_is_tried_again_for_about_a_second_and_only_on_windows() {
    let refused = |windows, lets_go_after: u32| {
        let (mut tries, mut waited) = (0, Vec::new());
        let done = crate::replace::retry(
            || {
                tries += 1;
                match tries > lets_go_after {
                    true => Ok(()),
                    false => Err(io::ErrorKind::PermissionDenied.into()),
                }
            },
            windows,
            |wait| waited.push(wait.as_millis()),
        );
        (done.is_ok(), tries, waited.iter().sum::<u128>())
    };
    assert_eq!(refused(true, 3), (true, 4, 7));
    assert_eq!(refused(true, 100), (false, 11, 1023));
    assert_eq!(refused(false, 1), (false, 1, 0));
    let mut tries = 0;
    let other = crate::replace::retry(|| { tries += 1; Err(io::ErrorKind::NotFound.into()) }, true, |_| {});
    assert_eq!((other.is_err(), tries), (true, 1));
}

/// Opens `path` as most programs do: without sharing its deletion.
#[cfg(windows)]
fn held(path: &std::path::Path) -> fs::File {
    let mut options = fs::OpenOptions::new();
    std::os::windows::fs::OpenOptionsExt::share_mode(options.read(true), 1 | 2);
    options.open(path).unwrap()
}

#[cfg(windows)]
#[test]
fn a_file_that_another_program_lets_go_of_is_replaced_and_one_that_it_keeps_is_an_error_that_says_so() {
    let folder = Folder::new();
    let path = folder.0.join("a.txt");
    fs::write(&path, b"one").unwrap();
    let scanner = held(&path);
    let lets_go = std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(100));
        drop(scanner);
    });
    write_atomic(&path, |out| out.write_all(b"two")).unwrap();
    lets_go.join().unwrap();
    assert_eq!(fs::read(&path).unwrap(), b"two");
    let scanner = held(&path);
    let error = write_atomic(&path, |out| out.write_all(b"three")).unwrap_err();
    assert!(error.to_string().contains("another program has the file open"), "{error}");
    drop(scanner);
    assert_eq!(fs::read(&path).unwrap(), b"two");
    assert_eq!(folder.names(), ["a.txt"]);
}

#[cfg(windows)]
#[test]
fn a_read_only_file_is_refused_and_no_other_file_is_left() {
    let folder = Folder::new();
    let path = folder.0.join("a.txt");
    fs::write(&path, b"one").unwrap();
    let mut read_only = fs::metadata(&path).unwrap().permissions();
    read_only.set_readonly(true);
    fs::set_permissions(&path, read_only.clone()).unwrap();
    assert!(write_atomic(&path, |out| out.write_all(b"two")).is_err());
    assert_eq!(fs::read(&path).unwrap(), b"one");
    assert_eq!(folder.names(), ["a.txt"]);
    read_only.set_readonly(false);
    fs::set_permissions(&path, read_only).unwrap();
}

#[cfg(unix)]
#[test]
fn the_new_file_keeps_the_permissions_and_is_private_until_then() {
    use std::os::unix::fs::PermissionsExt;
    let folder = Folder::new();
    let path = folder.0.join("a.txt");
    fs::write(&path, b"one").unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o640)).unwrap();
    write_atomic(&path, |out| {
        assert_eq!(out.metadata()?.permissions().mode() & 0o077, 0);
        out.write_all(b"two")
    })
    .unwrap();
    assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o640);
}

#[cfg(unix)]
#[test]
fn only_a_plain_file_hands_on_its_permissions_and_only_who_may_read_write_and_run() {
    use std::os::unix::fs::{symlink, PermissionsExt};
    let folder = Folder::new();
    let at = |name: &str| folder.0.join(name);
    let mode = |name: &str| fs::symlink_metadata(at(name)).unwrap().permissions().mode() & 0o7777;
    let set = |name: &str, mode: u32| fs::set_permissions(at(name), fs::Permissions::from_mode(mode)).unwrap();
    fs::write(at("first"), b"").unwrap();
    let default = mode("first");
    fs::create_dir(at("folder")).unwrap();
    set("folder", 0o777);
    fs::write(at("open"), b"").unwrap();
    set("open", 0o666);
    fs::write(at("special"), b"").unwrap();
    set("special", 0o4755);
    let _socket = std::os::unix::net::UnixListener::bind(at("socket")).unwrap();
    set("socket", 0o777);
    for target in ["folder", "open", "special", "nothing"] {
        let link = format!("link-to-{target}");
        symlink(at(target), at(&link)).unwrap();
        write_atomic(&at(&link), |out| out.write_all(b"new")).unwrap();
        assert_eq!(mode(&link), default, "{link}");
        assert!(fs::symlink_metadata(at(&link)).unwrap().is_file(), "{link}");
    }
    write_atomic(&at("socket"), |out| out.write_all(b"new")).unwrap();
    assert_eq!(mode("socket"), default);
    for (old, new) in [(0o4755, 0o755), (0o2750, 0o750), (0o1640, 0o640)] {
        set("special", old);
        assert_eq!(mode("special"), old, "the folder takes the bit");
        write_atomic(&at("special"), |out| out.write_all(b"new")).unwrap();
        assert_eq!(mode("special"), new, "{old:o}");
    }
}
