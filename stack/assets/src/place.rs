// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Where output goes. A project that somebody else made can hold a link in the
//! place of an output folder or of a file in it, and a write through it would
//! change the file that it leads to, which can be any file of yours. So a
//! command that writes for a project looks at the way first (`no_link`), and
//! writes each file under a name that it makes new (`write`). Both the folder
//! (`make`) and the files are made at the place that was looked at (`Place`),
//! and not where a link leads that somebody has put on the way since. How far
//! that holds away from Linux is said at `Folder`.

use std::ffi::OsStr;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
#[cfg(target_os = "linux")]
use std::os::fd::AsRawFd;
#[cfg(unix)]
use std::os::unix::fs::MetadataExt;
#[cfg(any(target_os = "linux", target_os = "macos"))]
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Component, Path, PathBuf};

/// How many names `write` tries for its new file.
const TRIES: u32 = 1000;

/// The real place of an output folder. Only a look at the way gives one, so
/// nothing is written to a folder that nobody has looked at.
#[derive(Debug)]
pub struct Place {
    path: PathBuf,
}

impl Place {
    /// Its path, to show or to compare. What is written goes through `write`.
    pub fn path(&self) -> &Path {
        &self.path
    }

    /// The place of `name`, a path below this folder without `.` or `..`, which
    /// need not be there yet. Refuses a link among its parts.
    pub fn folder(&self, name: &Path) -> io::Result<Place> {
        let mut path = self.path.clone();
        for part in name.components() {
            let Component::Normal(part) = part else { return Err(io::ErrorKind::InvalidInput.into()) };
            path.push(part);
            if is_link(&path) {
                return Err(refused(&path, ""));
            }
            path = follow(&path, true)?;
        }
        Ok(Place { path })
    }
}

/// The real place of the folder `out`, which need not be there yet. Refuses a
/// link on the way to it, as far as that way lies in the folder `project` or in
/// the current one. A way outside both is the choice of whoever named it.
pub fn no_link(project: &Base, out: &Path) -> io::Result<Place> {
    let here = std::env::current_dir()?;
    // No name at all stays an error, and does not become the current folder.
    let way = if out.as_os_str().is_empty() { PathBuf::new() } else { here.join(out) };
    look(&[project, &Base::current(here)?], &way).map(|path| Place { path })
}

/// `no_link` with both folders.
fn look(bases: &[&Base], out: &Path) -> io::Result<PathBuf> {
    // One part after the other, as the system goes it: a link is followed, and `..` leaves the folder that
    // was reached. So a way that comes into a base by `..`, or by another name, is looked at there too.
    let mut at = PathBuf::new();
    for part in std::path::absolute(out)?.components() {
        match part {
            // A drive's letter alone names the current folder there.
            Component::Prefix(_) => {
                at.push(part);
                continue;
            }
            Component::CurDir => continue,
            Component::ParentDir => {
                at.pop();
                continue;
            }
            _ => at.push(part),
        }
        let inside = bases.iter().any(|base| at.starts_with(&base.way) || at.starts_with(&base.place));
        if inside && is_link(&at) {
            return Err(refused(&at, ", or name that folder itself"));
        }
        at = match bases.iter().find(|base| at == base.way) {
            // To follow this one once more could only lead out of it.
            Some(base) => base.place.clone(),
            None => follow(&at, inside)?,
        };
    }
    Ok(at)
}

/// A folder in which no link on the way to the output is followed: that of the
/// project, or the current one. It is found once, for all that it is needed
/// for: to find it again would follow a link that has been put there since.
#[derive(Debug)]
pub struct Base {
    /// The way to it, without links.
    pub(crate) way: PathBuf,
    /// Where Linux says that the open folder is. This is another name if the disk takes other capitals for the
    /// same, or if the folder was moved in that moment. So neither name alone is enough.
    pub(crate) place: PathBuf,
}

impl Base {
    /// The folder that `dir` leads to.
    pub fn find(dir: &Path) -> io::Result<Base> {
        if cfg!(target_os = "linux") { Base::of(fs::canonicalize(dir)?) } else { real(dir).map(Base::same) }
    }

    /// Its real place.
    pub fn path(&self) -> &Path {
        &self.place
    }

    /// The current folder, which is `here`. Linux gives it without links, and elsewhere there can be one in it.
    fn current(here: PathBuf) -> io::Result<Base> {
        if cfg!(target_os = "linux") { Ok(Base::same(here)) } else { Base::find(&here) }
    }

    /// The folder that `way` led to without links, if it still does.
    pub(crate) fn of(way: PathBuf) -> io::Result<Base> {
        let place = real(&way)?;
        if place == way || is_one(&place, &way) { Ok(Base { way, place }) } else { Err(moved(&way, &place)) }
    }

    /// One whose way has the capitals of the disk already.
    fn same(way: PathBuf) -> Base {
        Base { place: way.clone(), way }
    }
}

/// On Windows this is true for a junction too.
fn is_link(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|about| about.file_type().is_symlink())
}

/// `instead` is what else can be done where the link is on a way that somebody has named.
fn refused(at: &Path, instead: &str) -> io::Error {
    let why = format!("{} is a link, and writing there would change what it leads to: remove the link{instead}", at.display());
    io::Error::new(io::ErrorKind::InvalidInput, why)
}

/// Makes the folder `out`, with those above it, if it is not there yet, and
/// gives it back.
pub fn make(out: Place) -> io::Result<Place> {
    Folder::hold(&out.path).map(|_| out)
}

/// Writes `bytes` to `name`, a path below the folder `out`, and makes the
/// folders between, none of which may be a link. The file is written beside its
/// place and then moved there: nobody sees half of it, and a link in its place
/// is replaced, never followed.
pub fn write(out: &Place, name: &Path, bytes: &[u8]) -> io::Result<()> {
    let folder = out.folder(name.parent().unwrap_or(Path::new("")))?;
    Folder::hold(&folder.path)?.write(name.file_name().ok_or(io::ErrorKind::InvalidInput)?, bytes)
}

/// Where `at` leads. The folder that it is in is a real place already. A part that is not there yet stays as it
/// is named. A `plain` one was no link when it was looked at, and is refused if one has been put there since.
pub(crate) fn follow(at: &Path, plain: bool) -> io::Result<PathBuf> {
    let Ok(real) = real(at) else { return Ok(at.to_path_buf()) };
    // A disk can take other capitals for the same name, and then the real place has the one that the system knows.
    // A link to a folder beside it looks the same, but is not what it leads to.
    let same = real == at || (real.parent() == at.parent() && is_one(&real, at));
    if plain && !same { Err(moved(at, &real)) } else { Ok(real) }
}

/// Whether two names are those of one thing, and neither is a link.
#[cfg(unix)]
fn is_one(name: &Path, other: &Path) -> bool {
    let number = |path: &Path| fs::symlink_metadata(path).map(|about| (about.dev(), about.ino())).ok();
    number(name).is_some() && number(name) == number(other)
}

/// Windows has such a number too, but the standard library does not give it. A link to a folder beside it is let
/// through there: it does not leave the folder that both are in.
#[cfg(not(unix))]
fn is_one(_: &Path, _: &Path) -> bool {
    true
}

/// The real place of `way`, without links. Linux says it of the open folder, as it does for `check`: so both have
/// one name for a folder, also on a disk that takes other capitals for the same. It can be a new name, if the
/// folder is moved in that moment.
#[cfg(target_os = "linux")]
pub fn real(way: &Path) -> io::Result<PathBuf> {
    let (_handle, way) = held(way)?;
    let place = place_of(&way)?;
    // One that was deleted in this moment is called `NAME (deleted)`, and is not there.
    fs::symlink_metadata(&place).map(|_| place)
}

#[cfg(not(target_os = "linux"))]
pub fn real(way: &Path) -> io::Result<PathBuf> {
    place_of(way)
}

/// Opens what `way` leads to, only to hold it, and gives the way through the handle.
#[cfg(target_os = "linux")]
fn held(way: &Path) -> io::Result<(File, PathBuf)> {
    // `O_PATH`: one that may be written but not read can be held too.
    let handle = OpenOptions::new().read(true).custom_flags(0o1000_0000).open(way)?;
    let way = Path::new("/proc/self/fd").join(handle.as_raw_fd().to_string());
    Ok((handle, way))
}

fn moved(at: &Path, now: &Path) -> io::Error {
    let why = format!("{} leads to {} now, and did not when it was looked at: nothing is written there", at.display(), now.display());
    io::Error::new(io::ErrorKind::PermissionDenied, why)
}

/// A folder to write into, at the place that was looked at.
///
/// Linux holds it open, says where a held folder is, and lets a path go through its handle. So what is made in it
/// lands in it or nowhere, also if a link takes its place, or that of a folder above it, in the meantime.
///
/// Elsewhere it is the path, looked at once more, and what is relied on is the new file. One that a link on the
/// way has led elsewhere is refused before anything is written to it (`new_file`), and it stays open until it has
/// its name: Windows, by its documentation, moves no folder above an open file. On macOS and any other system the
/// way can still change until then, and the move into place goes by the path: a link that is put there at that
/// very moment is followed, and a file of the same name where it leads is replaced.
///
/// What was led elsewhere can stay there: a new folder, empty, or the new file, with `.partial` in its name. That
/// is empty too, unless the system is none of these three and the way changed during the look of `new_file`. A
/// folder is never taken away, since by its path it could be one of somebody else.
pub(crate) struct Folder {
    /// The way to it: on Linux through the handle, elsewhere its real place.
    way: PathBuf,
    /// Its real place.
    at: PathBuf,
    #[cfg(target_os = "linux")]
    _handle: File,
}

impl Folder {
    /// Opens the folder `at`, a real place, and makes it and those above it that are not there yet.
    pub(crate) fn hold(at: &Path) -> io::Result<Folder> {
        match (Folder::open(at, at), at.parent(), at.file_name()) {
            (Err(e), Some(above), Some(name)) if e.kind() == io::ErrorKind::NotFound => Folder::hold(above)?.make(name, at),
            (held, ..) => held,
        }
    }

    /// Makes the folder `name` in this one, if it is not there yet, and opens it. Its place is to be `at`.
    pub(crate) fn make(&self, name: &OsStr, at: &Path) -> io::Result<Folder> {
        let way = self.way.join(name);
        match fs::create_dir(&way) {
            Err(e) if e.kind() != io::ErrorKind::AlreadyExists => Err(e),
            _ => Folder::open(&way, at),
        }
    }

    /// Opens the folder that `way` leads to, and refuses it if its place is not `at`.
    #[cfg(target_os = "linux")]
    fn open(way: &Path, at: &Path) -> io::Result<Folder> {
        // The slash at the end leads to a folder and nothing else.
        let (handle, way) = held(&way.join(""))?;
        check(&way, at)?;
        Ok(Folder { way, at: at.to_path_buf(), _handle: handle })
    }

    #[cfg(not(target_os = "linux"))]
    fn open(way: &Path, at: &Path) -> io::Result<Folder> {
        check(way, at)?;
        Ok(Folder { way: way.to_path_buf(), at: at.to_path_buf() })
    }

    /// Writes `bytes` to `name` in it, as `write` says.
    pub(crate) fn write(&self, name: &OsStr, bytes: &[u8]) -> io::Result<()> {
        let path = self.way.join(name);
        let (beside, mut file) = new_beside(&path)?;
        let done = file.write_all(bytes).and_then(|()| fs::rename(&beside, &path));
        // Open until here: see `Folder`.
        drop(file);
        done.inspect_err(|_| {
            let _ = fs::remove_file(&beside);
        })?;
        self.stayed()
    }

    /// Refuses to call a file written that is not where it was to be, since the folder was moved with it. On other
    /// systems than Linux a folder that was made anew at the same place is taken for the one that was there.
    fn stayed(&self) -> io::Result<()> {
        let now = place_of(&self.way)?;
        if now == self.at {
            return Ok(());
        }
        let why = format!("{} was moved to {} while files were written to it, and they went along", self.at.display(), now.display());
        Err(io::Error::new(io::ErrorKind::NotFound, why))
    }
}

/// Refuses what `way` leads to if its real place is not `at`. On Linux `way` is that of a handle.
pub(crate) fn check(way: &Path, at: &Path) -> io::Result<()> {
    let now = place_of(way)?;
    if now == at { Ok(()) } else { Err(moved(at, &now)) }
}

/// Where `way` leads, which on Linux is that of a handle.
#[cfg(target_os = "linux")]
fn place_of(way: &Path) -> io::Result<PathBuf> {
    fs::read_link(way).map_err(|e| unknown(way, &e, "only /proc says where an open folder is"))
}

#[cfg(not(target_os = "linux"))]
fn place_of(way: &Path) -> io::Result<PathBuf> {
    // Some drives of Windows do not say it, and their error can read as if nothing was there.
    fs::canonicalize(way).map_err(|e| if way.is_dir() { unknown(way, &e, "its drive does not say where a folder really is") } else { e })
}

fn unknown(way: &Path, e: &io::Error, why: &str) -> io::Error {
    let why = format!("{}: {e}: {why}, and nothing is written to one that cannot be checked", way.display());
    io::Error::new(io::ErrorKind::Unsupported, why)
}

/// `O_NOFOLLOW_ANY`, since macOS 11: the open refuses a link anywhere in the path.
#[cfg(target_os = "macos")]
const NO_LINKS: i32 = 0x2000_0000;

/// A new file beside `path`. `create_new` opens nothing that is there already, and no link.
fn new_beside(path: &Path) -> io::Result<(PathBuf, File)> {
    for number in 0..TRIES {
        let mut beside = path.as_os_str().to_owned();
        beside.push(format!(".{}-{number}.partial", std::process::id()));
        match new_file(Path::new(&beside)) {
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {}
            made => return made.map(|file| (PathBuf::from(beside), file)),
        }
    }
    Err(io::Error::new(io::ErrorKind::AlreadyExists, "no free name beside it"))
}

/// Makes the file `path` in a `Folder`. Where the path does not go through a handle, a link on the way is refused
/// here: macOS does that as it opens the file, and elsewhere the path is looked at once the file is there.
pub(crate) fn new_file(path: &Path) -> io::Result<File> {
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(target_os = "macos")]
    options.custom_flags(NO_LINKS);
    let file = options.open(path)?;
    if cfg!(not(any(target_os = "linux", target_os = "macos")))
        && let Err(e) = check(path, path)
    {
        drop(file);
        let _ = fs::remove_file(path);
        return Err(e);
    }
    Ok(file)
}
