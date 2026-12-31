//! Opens a file that was found in the served folder, and follows no link on the way.
//!
//! Owns: `open`, once for each system. Never absorbs: which file a request means and whether it may be served (`serve`).
//!
//! `serve` resolves every link of a path, checks where the file really is, and opens that path a moment later. Who can
//! write in one of its folders can put a link there in between, and a plain open would follow it. The path that was
//! checked has no link in it, so any link that is met now, below the served folder or above it, is new, and the file
//! counts as gone:
//! - on Linux the path is walked from `/` down: each name is opened in the folder that is held open, and never through
//!   a link, as nginx does it for `disable_symlinks`. std has no call for that, but the system shows a folder that is
//!   held as `/proc/thread-self/fd/7`, and a name below that is a name in the folder itself, wherever it is by then;
//! - on macOS the system does that in one call (`O_NOFOLLOW_ANY`, since macOS 11);
//! - on Windows the system is asked for the path of the file that was opened (`foreign::file`), which must be the one
//!   that was checked. A link may have been followed by then, but nothing was read. Rattle's own library does not give
//!   a file's handle, so with that one the open is a plain one;
//! - on any other system, on a Linux whose processor is not in `KNOWN` and on one without `/proc`, the open is a plain
//!   one.
//!
//! On Linux and macOS no pipe that was put in the file's place is waited for (`when_free`).
//!
//! Not seen on Linux and macOS is a folder that leaves the served one while the walk is in it: the file is then the one that
//! has the name where the folder is now. Who can do that could as well move the same file into the served folder.

pub(crate) use system::open;
#[cfg(all(test, target_os = "linux"))]
pub(crate) use system::open_through;

/// Opens with `open`, which waits for nothing, since a pipe in the file's place would hold the thread for good. Another
/// process may have a lease on the file (`fcntl(2)`: a server of shared folders does): it is told that somebody wants the
/// file, and the open is tried again until the lease is given back or taken away, which Linux does after 45 seconds.
#[cfg(any(target_os = "linux", target_os = "macos"))]
pub(crate) fn when_free(mut open: impl FnMut() -> std::io::Result<std::fs::File>) -> std::io::Result<std::fs::File> {
    use std::time::{Duration, Instant};
    let start = Instant::now();
    loop {
        match open() {
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock && start.elapsed() < Duration::from_secs(60) => {
                std::thread::sleep(Duration::from_millis(2));
            }
            opened => return opened,
        }
    }
}

#[cfg(target_os = "linux")]
mod system {
    use super::when_free;
    use std::ffi::OsStr;
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::os::fd::AsRawFd;
    use std::os::unix::fs::OpenOptionsExt;
    use std::path::{Component, Path};

    /// The processors that have the numbers below (`<asm/fcntl.h>`, `<asm/errno.h>`).
    const KNOWN: bool = cfg!(any(
        target_arch = "x86_64", target_arch = "riscv64", target_arch = "s390x", target_arch = "loongarch64",
        target_arch = "aarch64", target_arch = "powerpc64"
    ));
    const OTHER_TWO: bool = cfg!(any(target_arch = "aarch64", target_arch = "powerpc64"));
    const O_DIRECTORY: i32 = if OTHER_TWO { 0o40000 } else { 0o200000 };
    const O_NOFOLLOW: i32 = if OTHER_TWO { 0o100000 } else { 0o400000 };
    const O_NONBLOCK: i32 = 0o4000;
    const O_PATH: i32 = 0o10000000;
    const ENXIO: i32 = 6;
    const ENOTDIR: i32 = 20;
    const ELOOP: i32 = 40;

    /// A folder is only passed through (`O_PATH`), so it needs no right to list it, as in a plain open.
    const FOLDER: i32 = O_PATH | O_DIRECTORY;

    /// Where the system shows what this thread holds open (`proc(5)`, since Linux 3.17). `/proc/self` shows the same, but
    /// nothing once the main thread has ended, and many threads that look there hold each other up more.
    const HELD: &str = "/proc/thread-self/fd";

    /// Opens `real`, a path from `/` that had no link in it when it was checked, for reading.
    pub(crate) fn open(real: &Path) -> io::Result<File> {
        open_through(Path::new(HELD), real)
    }

    /// `open`, with the folder in which the system shows what is held.
    pub(crate) fn open_through(held: &Path, real: &Path) -> io::Result<File> {
        if !KNOWN {
            return File::open(real);
        }
        match when_free(|| walk(held, real)) {
            // Without `/proc`, in some a jail, no name can be opened in a folder that is held.
            Err(_) if matches!(held.try_exists(), Ok(false)) => File::open(real),
            opened => opened,
        }
    }

    fn walk(held: &Path, real: &Path) -> io::Result<File> {
        let (Some(folders), Some(name)) = (real.parent(), real.file_name()) else {
            return Err(io::ErrorKind::NotFound.into());
        };
        let mut folder = open_at(Path::new("/"), FOLDER)?;
        let inside = |folder: &File, name: &OsStr| held.join(folder.as_raw_fd().to_string()).join(name);
        for part in folders.components() {
            match part {
                Component::RootDir => {}
                Component::Normal(name) => folder = open_at(&inside(&folder, name), FOLDER)?,
                _ => return Err(io::ErrorKind::NotFound.into()),
            }
        }
        open_at(&inside(&folder, name), O_NONBLOCK)
    }

    /// Opens what the last name of `path` says, if it is no link.
    fn open_at(path: &Path, flags: i32) -> io::Result<File> {
        let opened = OpenOptions::new().read(true).custom_flags(flags | O_NOFOLLOW).open(path);
        opened.map_err(|error| match error.raw_os_error() {
            // A link, something else where a folder was, or a socket where the file was.
            Some(ELOOP | ENOTDIR | ENXIO) => io::ErrorKind::NotFound.into(),
            _ => error,
        })
    }
}

#[cfg(target_os = "macos")]
mod system {
    use super::when_free;
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::os::unix::fs::OpenOptionsExt;
    use std::path::Path;

    // `<sys/fcntl.h>` and `<sys/errno.h>`.
    const O_NONBLOCK: i32 = 0x4;
    const O_NOFOLLOW_ANY: i32 = 0x2000_0000;
    const ENOTDIR: i32 = 20;
    const ELOOP: i32 = 62;
    const EOPNOTSUPP: i32 = 102;

    /// Opens `real`, a path that had no link in it when it was checked, for reading.
    pub(crate) fn open(real: &Path) -> io::Result<File> {
        let opened = when_free(|| OpenOptions::new().read(true).custom_flags(O_NOFOLLOW_ANY | O_NONBLOCK).open(real));
        opened.map_err(|error| match error.raw_os_error() {
            // A link, something else where a folder was, or a socket where the file was.
            Some(ELOOP | ENOTDIR | EOPNOTSUPP) => io::ErrorKind::NotFound.into(),
            _ => error,
        })
    }
}

#[cfg(windows)]
mod system {
    use std::fs::File;
    use std::io;
    use std::path::Path;

    /// Opens `real`, a path that `fs::canonicalize` gave when it was checked, for reading.
    pub(crate) fn open(real: &Path) -> io::Result<File> {
        let file = File::open(real)?;
        if let Some(path) = foreign::file::path(&file) {
            if path? != real {
                return Err(io::ErrorKind::NotFound.into());
            }
        }
        Ok(file)
    }
}

#[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
mod system {
    use std::fs::File;
    use std::io;
    use std::path::Path;

    pub(crate) fn open(real: &Path) -> io::Result<File> {
        File::open(real)
    }
}
