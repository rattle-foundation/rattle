// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A file that is there whole or not at all, for a program that may be killed while it writes.

use std::fs::{self, File, OpenOptions};
use std::io::{self, ErrorKind};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

/// Puts at `path` what `write` writes: a new file beside it, flushed to the disk, then renamed over it. Whoever opens
/// `path`, at any time and after a crash, finds the old file whole or the new one whole. An `Err` from `write` or from
/// a step before the rename leaves the old file as it was. On Unix an `Err` can also come when the new file is in
/// place already: from the flush of the folder.
///
/// ```ignore
/// files::write_atomic(Path::new("state.toml"), |out| out.write_all(text.as_bytes()))?;
/// files::write_atomic(Path::new("copy.bin"), |out| std::io::copy(&mut source, out).map(drop))?;
/// ```
///
/// The new file has the read, write and execute permissions of the plain file it replaces, not its owner or group or
/// other mode bits; a first file has those that `std::fs::write` would give it. A link at `path` is replaced, not
/// followed, and like anything else that is not a plain file it hands on no permissions. A program that is killed can leave a
/// file named `.atomic-…` beside `path`. Two writers of one `path` at once leave the file of one of them.
///
/// On Unix the folder is flushed after the rename. Windows cannot flush a folder, so there a power cut may bring the
/// old file back. Windows also refuses the rename while another program has the file open: the rename is tried for a
/// second, then is an error that says so.
///
/// Don't use it in a folder where others may write: they can change the new file's name before the rename.
pub fn write_atomic(path: &Path, write: impl FnOnce(&mut File) -> io::Result<()>) -> io::Result<()> {
    let folder = path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."));
    let old = match fs::symlink_metadata(path) {
        Ok(old) => old.is_file().then(|| access(old.permissions())),
        Err(e) if e.kind() == ErrorKind::NotFound => None,
        Err(e) => return Err(e),
    };
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    // Until it has the old file's permissions, nobody else reads what goes over a file that may be private.
    #[cfg(unix)]
    if old.is_some() {
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    }
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let (part, mut file) = loop {
        let part = folder.join(format!(".atomic-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        match options.open(&part) {
            Ok(file) => break (part, file),
            // Left by an earlier process of the same number.
            Err(e) if e.kind() == ErrorKind::AlreadyExists => {}
            Err(e) => return Err(e),
        }
    };
    let filled = write(&mut file).and_then(|()| old.map_or(Ok(()), |old| file.set_permissions(old))).and_then(|()| file.sync_all());
    drop(file);
    if let Err(e) = filled.and_then(|()| replace(&part, path)) {
        let _ = fs::remove_file(&part);
        return Err(e);
    }
    if cfg!(unix) {
        File::open(folder)?.sync_all()?;
    }
    Ok(())
}

/// What a new file takes over from the old one: on Unix who may read, write and run it, and no other bit.
#[cfg(unix)]
fn access(old: fs::Permissions) -> fs::Permissions {
    use std::os::unix::fs::PermissionsExt;
    fs::Permissions::from_mode(old.mode() & 0o777)
}

#[cfg(not(unix))]
fn access(old: fs::Permissions) -> fs::Permissions {
    old
}

/// Runs `step` again, after 1, 2, 4 and so on up to 512 milliseconds, for as long as it says that it may not. Only on
/// Windows (`windows`): there a rename over a file is refused while another program has that file open and does not
/// share its deletion, as most programs open files (a virus scanner, a backup, an editor), and most let go soon. The
/// same as in the `db` crate, which depends on nothing.
pub(crate) fn retry(mut step: impl FnMut() -> io::Result<()>, windows: bool, mut wait: impl FnMut(Duration)) -> io::Result<()> {
    let mut pause = 1;
    loop {
        match step() {
            Err(e) if windows && e.kind() == ErrorKind::PermissionDenied && pause <= 512 => {
                wait(Duration::from_millis(pause));
                pause *= 2;
            }
            other => return other,
        }
    }
}

/// Renames the new file over the old one.
fn replace(from: &Path, to: &Path) -> io::Result<()> {
    retry(|| fs::rename(from, to), cfg!(windows), std::thread::sleep).map_err(|e| {
        match cfg!(windows) && e.kind() == ErrorKind::PermissionDenied {
            true => io::Error::new(e.kind(), format!("{e}: another program has the file open, or it is read-only")),
            false => e,
        }
    })
}
