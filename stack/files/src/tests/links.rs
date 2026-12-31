// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `find` resolves every link and checks where the file really is; `open` opens that path a moment later. Who can write in
//! the folder can change it in between, so the tests here do that by hand, between the two.

use super::{body, get, names, symlink, Dir};
#[cfg(any(target_os = "linux", target_os = "macos"))]
use crate::open::when_free;
use crate::serve::{open, Files};
use std::fs;
#[cfg(any(target_os = "linux", target_os = "macos"))]
use std::io::ErrorKind;
use std::io::Read;
use std::path::Path;
#[cfg(unix)]
use std::time::Duration;

/// What is read from the file that `path` names when `change` runs between the check and the open, or the status.
fn read_after(files: &Files, path: &str, change: impl FnOnce()) -> Result<Vec<u8>, u16> {
    let real = files.find(&names(path).unwrap())?;
    change();
    let mut bytes = Vec::new();
    open(&real)?.read_to_end(&mut bytes).unwrap();
    Ok(bytes)
}

/// Makes `link` a link to the folder `target`: on Windows a junction, which needs no privilege.
fn link_folder(target: &Path, link: &Path) {
    #[cfg(unix)]
    std::os::unix::fs::symlink(target, link).unwrap();
    #[cfg(windows)]
    {
        // `mklink` reads a `/` as a switch, so the names get backslashes.
        let plain = |path: &Path| path.to_str().unwrap().replace('/', "\\");
        let made = std::process::Command::new("cmd").args(["/C", "mklink", "/J", &plain(link), &plain(target)]).output().unwrap();
        assert!(made.status.success(), "mklink /J failed: {}", String::from_utf8_lossy(&made.stderr));
    }
}

#[test]
fn a_folder_that_becomes_a_link_after_the_check_is_not_followed() {
    // The folder of the file, and one further up; a link out of the served folder, and one to a hidden folder in it.
    for (path, folder) in [("/a/page.txt", "site/a"), ("/a/b/page.txt", "site/a/b"), ("/a/b/page.txt", "site/a")] {
        for target in ["outside", "site/.git"] {
            let dir = Dir::new();
            for name in ["page.txt", "b/page.txt"] {
                dir.write(&format!("site/a/{name}"), b"page");
                dir.write(&format!("{target}/{name}"), b"secret");
            }
            let files = dir.site();
            assert_eq!(read_after(&files, path, || ()), Ok(b"page".to_vec()), "{path}");
            let read = read_after(&files, path, || {
                fs::rename(dir.0.join(folder), dir.0.join("moved")).unwrap();
                link_folder(&dir.0.join(target), &dir.0.join(folder));
            });
            assert_eq!(read, Err(404), "{path} with {folder} -> {target}");
        }
    }
}

#[test]
fn a_folder_above_the_served_one_that_becomes_a_link_after_the_check_is_not_followed() {
    let dir = Dir::new();
    dir.write("up/site/a/page.txt", b"page");
    dir.write("other/site/a/page.txt", b"secret");
    let files = Files::new(dir.0.join("up/site"), "").unwrap();
    assert_eq!(read_after(&files, "/a/page.txt", || ()), Ok(b"page".to_vec()));
    let read = read_after(&files, "/a/page.txt", || {
        fs::rename(dir.0.join("up"), dir.0.join("moved")).unwrap();
        link_folder(&dir.0.join("other"), &dir.0.join("up"));
    });
    assert_eq!(read, Err(404));
}

#[test]
fn a_file_that_becomes_a_link_after_the_check_is_not_followed() {
    for target in ["outside.txt", "site/.env", "site/other.txt"] {
        let dir = Dir::new();
        let page = dir.write("site/page.txt", b"page");
        let target = dir.write(target, b"other");
        let files = dir.site();
        let mut linked = false;
        let read = read_after(&files, "/page.txt", || {
            fs::remove_file(&page).unwrap();
            linked = symlink(target.to_str().unwrap(), &page);
        });
        if !linked {
            return; // Windows without the privilege to make links
        }
        assert_eq!(read, Err(404), "{}", target.display());
    }
}

#[test]
fn a_folder_that_was_replaced_is_served_anew() {
    let dir = Dir::new();
    dir.write("site/a/page.txt", b"old");
    dir.write("next/a/page.txt", b"new");
    let files = dir.site();
    assert_eq!(body(&get(&files, "/a/page.txt")), b"old");
    fs::rename(dir.0.join("site"), dir.0.join("before")).unwrap();
    fs::rename(dir.0.join("next"), dir.0.join("site")).unwrap();
    assert_eq!(body(&get(&files, "/a/page.txt")), b"new");
}

#[test]
fn a_file_with_a_long_path_is_served() {
    let dir = Dir::new();
    // The real path, since Windows takes more than 260 characters only in that form. macOS takes 1023 at most.
    let site = fs::canonicalize(&dir.0).unwrap().join("site");
    let folder = "n".repeat(200);
    let deep: Vec<&str> = vec![&folder; 3];
    let path = deep.iter().fold(site, |path, name| path.join(name));
    fs::create_dir_all(&path).unwrap();
    fs::write(path.join("page.txt"), b"page").unwrap();
    assert_eq!(body(&get(&dir.site(), &format!("/{}/page.txt", deep.join("/")))), b"page");
}

/// Unix only, as the next: Windows has no mode of a folder, and its pipes are not in folders.
#[cfg(unix)]
#[test]
fn a_folder_that_may_be_entered_but_not_listed_is_served_from() {
    use std::os::unix::fs::PermissionsExt;
    let dir = Dir::new();
    dir.write("site/a/page.txt", b"page");
    let folder = dir.0.join("site/a");
    fs::set_permissions(&folder, fs::Permissions::from_mode(0o111)).unwrap();
    let response = get(&dir.site(), "/a/page.txt");
    fs::set_permissions(&folder, fs::Permissions::from_mode(0o755)).unwrap(); // so that it can be removed
    assert_eq!(body(&response), b"page");
}

#[cfg(unix)]
#[test]
fn a_pipe_put_in_the_place_of_the_file_is_not_waited_for() {
    let dir = Dir::new();
    let page = dir.write("site/page.txt", b"page");
    let files = dir.site();
    let real = files.find(&names("/page.txt").unwrap()).unwrap();
    fs::remove_file(&page).unwrap();
    pipe(&page);
    let (done, opened) = std::sync::mpsc::channel();
    std::thread::spawn(move || done.send(is_file(&real)));
    // Nobody writes into the pipe, so an open that waits for that would never end.
    assert_eq!(opened.recv_timeout(Duration::from_secs(10)), Ok(Ok(false)));
}

#[cfg(unix)]
fn pipe(path: &Path) {
    assert!(std::process::Command::new("mkfifo").arg(path).status().unwrap().success());
}

/// Whether what is opened by the path that was checked is a file, or the status.
#[cfg(unix)]
fn is_file(real: &Path) -> Result<bool, u16> {
    open(real).map(|file| file.metadata().unwrap().is_file())
}

#[cfg(unix)]
#[test]
fn a_socket_put_in_the_place_of_the_file_is_not_found() {
    // In a folder of its own, since the path of a socket may have about 100 characters.
    let dir = std::env::temp_dir().join(format!("fs-{}", std::process::id()));
    fs::create_dir_all(&dir).unwrap();
    let page = fs::canonicalize(&dir).unwrap().join("page");
    let bound = std::os::unix::net::UnixListener::bind(&page);
    let read = open(&page).map(|_| ());
    fs::remove_dir_all(&dir).unwrap();
    assert!(bound.is_ok(), "{bound:?}");
    assert_eq!(read, Err(404));
}

/// A server of shared folders holds a lease on a file while one of its clients may change it. An open that does not wait is
/// refused then, and tried again until the lease is given back.
#[cfg(any(target_os = "linux", target_os = "macos"))]
#[test]
fn an_open_that_would_have_to_wait_is_tried_again() {
    let dir = Dir::new();
    let page = fs::canonicalize(dir.write("site/page.txt", b"page")).unwrap();
    let mut tries = 0;
    let opened = when_free(|| {
        tries += 1;
        if tries < 5 { Err(ErrorKind::WouldBlock.into()) } else { crate::open::open(&page) }
    });
    assert_eq!((opened.unwrap().metadata().unwrap().len(), tries), (4, 5));
    // Any other error is the answer at once.
    let mut tries = 0;
    let refused = when_free(|| {
        tries += 1;
        Err(ErrorKind::PermissionDenied.into())
    });
    assert_eq!((refused.unwrap_err().kind(), tries), (ErrorKind::PermissionDenied, 1));
}

/// Without `/proc` no name can be opened in a folder that is held, so the file is opened by its path. Where there is
/// one, what it says counts, also when the file is not there.
#[cfg(target_os = "linux")]
#[test]
fn a_file_is_served_where_proc_is_missing_too() {
    let dir = Dir::new();
    let page = fs::canonicalize(dir.write("site/page.txt", b"page")).unwrap();
    let read = |held: &Path, page: &Path| -> std::io::Result<Vec<u8>> {
        let mut bytes = Vec::new();
        crate::open::open_through(held, page)?.read_to_end(&mut bytes)?;
        Ok(bytes)
    };
    assert_eq!(read(&dir.0.join("nothing"), &page).unwrap(), b"page");
    assert_eq!(read(Path::new("/proc/thread-self/fd"), &page).unwrap(), b"page");
    assert_eq!(read(&dir.0, &page).unwrap_err().kind(), ErrorKind::NotFound);
}

/// The same over the whole of a request, with a folder that is a link again and again. Unix only: there a name can be
/// changed while files below it are open.
#[cfg(unix)]
#[test]
fn a_link_that_comes_and_goes_never_shows_what_is_outside() {
    use std::sync::atomic::{AtomicBool, Ordering};
    let dir = Dir::new();
    dir.write("site/a/page.txt", b"page");
    dir.write("outside/page.txt", b"secret");
    link_folder(&dir.0.join("outside"), &dir.0.join("link"));
    let (files, stop) = (dir.site(), AtomicBool::new(false));
    let (folder, link, moved) = (dir.0.join("site/a"), dir.0.join("link"), dir.0.join("moved"));
    std::thread::scope(|scope| {
        scope.spawn(|| {
            while !stop.load(Ordering::Relaxed) {
                for (from, to) in [(&folder, &moved), (&link, &folder), (&folder, &link), (&moved, &folder)] {
                    fs::rename(from, to).unwrap();
                }
            }
        });
        let shown = (0..20_000).filter(|_| {
            let response = get(&files, "/a/page.txt");
            response.status == 200 && body(&response) != b"page"
        });
        let shown = shown.count();
        stop.store(true, Ordering::Relaxed);
        assert_eq!(shown, 0, "answers that hold what is outside");
    });
}
