// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Reading a crate from the disk and writing its pages. Every decision is
//! made by `source` and `page`; this module only finds the files and
//! writes the output.

use std::collections::HashSet;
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

use crate::links::Links;
use crate::page;
use crate::search;
use crate::source::{self, Module};

/// The most modules one crate may have.
pub const MAX_MODULES: usize = 2000;

/// The largest source file read.
pub const MAX_FILE: u64 = 8 << 20;

/// The most that all source files of a crate may hold together. Each module is kept until the pages are
/// written, and links can give one large file any number of names.
pub const MAX_CRATE: u64 = 64 << 20;

/// A crate's name from its folder, whose real place `dir` is: the folder's name with `-` as `_`.
pub fn crate_name(dir: &Path) -> Result<String, String> {
    let name = dir.file_name().map(|n| n.to_string_lossy().replace('-', "_")).unwrap_or_default();
    if valid_ident(&name) { Ok(name) } else { Err(format!("{}: the folder's name is not a crate name", dir.display())) }
}

fn valid_ident(name: &str) -> bool {
    let mut chars = name.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphabetic() || c == '_') && chars.all(|c| c.is_ascii_alphanumeric() || c == '_')
}

fn read(path: &Path) -> Result<String, String> {
    let size = fs::metadata(path).map_err(|e| format!("{}: {e}", path.display()))?.len();
    if size > MAX_FILE {
        return Err(format!("{}: larger than {MAX_FILE} bytes", path.display()));
    }
    fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))
}

/// The arguments of the command, as text. One that is not UTF-8 is an error that shows it.
pub fn words(args: impl Iterator<Item = std::ffi::OsString>) -> Result<Vec<String>, String> {
    args.map(|arg| arg.into_string().map_err(|arg| format!("{}: this argument is not UTF-8", arg.to_string_lossy()))).collect()
}

/// The file of module `name` declared in `parent` (a file under `src`):
/// `NAME.rs` or `NAME/mod.rs` in the parent's own folder, which for
/// `lib.rs`, `main.rs` and `mod.rs` is the folder they are in, and for
/// `a.rs` is `a/`. Exactly one of the two must be there.
pub fn module_file(parent: &Path, name: &str) -> Result<PathBuf, String> {
    let folder = match parent.file_name().and_then(|n| n.to_str()) {
        Some("lib.rs" | "main.rs" | "mod.rs") => parent.parent().unwrap_or(Path::new(".")).to_path_buf(),
        _ => parent.with_extension(""),
    };
    let flat = folder.join(format!("{name}.rs"));
    let nested = folder.join(name).join("mod.rs");
    match (flat.is_file(), nested.is_file()) {
        (true, false) => Ok(flat),
        (false, true) => Ok(nested),
        (true, true) => Err(format!("module {name}: both {} and {} are there", flat.display(), nested.display())),
        (false, false) => Err(format!("module {name}: neither {} nor {} is there", flat.display(), nested.display())),
    }
}

/// Reads the crate in `dir` (`src/lib.rs`, else `src/main.rs`) and every
/// public module it reaches, each as its path and what it says.
pub fn read_crate(dir: &Path) -> Result<Vec<(Vec<String>, Module)>, String> {
    let src = dir.join("src");
    let root = [src.join("lib.rs"), src.join("main.rs")]
        .into_iter()
        .find(|p| p.is_file())
        .ok_or_else(|| format!("{}: no src/lib.rs or src/main.rs", dir.display()))?;
    let mut out = Vec::new();
    let mut todo = vec![(Vec::new(), root)];
    let mut declared = HashSet::new();
    let mut read_so_far = 0;
    while let Some((path, file)) = todo.pop() {
        if out.len() >= MAX_MODULES {
            return Err(format!("{}: more than {MAX_MODULES} modules", dir.display()));
        }
        let text = read(&file)?;
        read_so_far += text.len() as u64;
        if read_so_far > MAX_CRATE {
            return Err(format!("{}: more than {MAX_CRATE} bytes of source", dir.display()));
        }
        let module = source::parse(&text);
        for name in module.mods.iter().rev() {
            if !valid_ident(name) {
                return Err(format!("{}: module name {name} is not an identifier", file.display()));
            }
            let mut child = path.clone();
            child.push(name.clone());
            // `#[cfg]` can give a module twice, and it has one page.
            if !declared.insert(child.clone()) {
                continue;
            }
            todo.push((child, module_file(&file, name)?));
        }
        out.push((path, module));
    }
    Ok(out)
}

/// Writes the pages of the crate in `dir` and its search box to `out`, and
/// returns their file names. Every module is read and every page made before the first is
/// written, so a crate that can't be read leaves `out` as it was. `out`
/// may not be inside the crate's `src`, nor behind a link that came with the crate. `Folder` says what holds for
/// a link that is put there meanwhile.
pub fn generate(dir: &Path, out: &Path) -> Result<Vec<String>, String> {
    // Where the crate really is, and where the pages will really go, without links and `..`. Each is found once: to
    // find one again would follow a link that has been put there since.
    let krate = Base::find(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let to = resolve(&krate, out).map_err(|e| format!("{}: {e}", out.display()))?;
    generate_into(&krate.place, &to)
}

/// `generate` once the way to the output folder has been looked at: from here on `dir` and `to` are those two
/// places, whatever the paths that were named lead to by then.
pub(crate) fn generate_into(dir: &Path, to: &Path) -> Result<Vec<String>, String> {
    let krate = crate_name(dir)?;
    let src = real(&dir.join("src")).map_err(|e| format!("{}: {e}", dir.join("src").display()))?;
    if to.starts_with(&src) {
        return Err(format!("{}: the pages may not go inside the crate's src", to.display()));
    }
    let modules = read_crate(dir)?;
    let links = Links::new(&krate, &modules);
    let mut pages: Vec<(String, String)> =
        modules.iter().map(|(path, module)| (page::file_name(&krate, path), page::render(&krate, path, module, &links))).collect();
    pages.push((search::INDEX_FILE.to_string(), search::index(&krate, &modules)));
    pages.push((search::SCRIPT_FILE.to_string(), search::SCRIPT.to_string()));
    let folder = Folder::hold(to).map_err(|e| format!("{}: {e}", to.display()))?;
    for (name, text) in &pages {
        write(&folder, name, text).map_err(|e| format!("{}: {e}", to.join(name).display()))?;
    }
    Ok(pages.into_iter().map(|(name, _)| name).collect())
}

/// Where `out` leads. A link on a way that lies in the crate's folder `krate` or in the current one is refused:
/// the pages would be written where it leads. A way outside both is the choice of whoever named it.
/// (`stack/assets` has the same in `place`, and the same `Folder`; this crate uses no other.)
pub(crate) fn resolve(krate: &Base, out: &Path) -> io::Result<PathBuf> {
    let here = std::env::current_dir()?;
    // No name at all stays an error, and does not become the current folder.
    let way = if out.as_os_str().is_empty() { PathBuf::new() } else { here.join(out) };
    look(&[krate, &Base::current(here)?], &way)
}

/// `resolve` with both folders. One part after the other, as the system goes it: a link is followed, and `..`
/// leaves the folder that was reached.
fn look(bases: &[&Base], out: &Path) -> io::Result<PathBuf> {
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
        // On Windows this is true for a junction too.
        let is_link = fs::symlink_metadata(&at).is_ok_and(|about| about.file_type().is_symlink());
        let inside = bases.iter().any(|base| at.starts_with(&base.way) || at.starts_with(&base.place));
        if is_link && inside {
            let why = format!("{} is a link, and writing there would change what it leads to: remove the link, or name that folder itself", at.display());
            return Err(io::Error::new(io::ErrorKind::InvalidInput, why));
        }
        at = match bases.iter().find(|base| at == base.way) {
            // To follow this one once more could only lead out of it.
            Some(base) => base.place.clone(),
            None => follow(&at, inside)?,
        };
    }
    Ok(at)
}

/// A folder in which no link on the way to the output is followed. It is found once: to find it again would follow
/// a link that has been put there since.
pub(crate) struct Base {
    /// The way to it, without links.
    pub(crate) way: PathBuf,
    /// Where Linux says that the open folder is. This is another name if the disk takes other capitals for the
    /// same, or if the folder was moved in that moment. So neither name alone is enough.
    pub(crate) place: PathBuf,
}

impl Base {
    /// The folder that `dir` leads to.
    pub(crate) fn find(dir: &Path) -> io::Result<Base> {
        if cfg!(target_os = "linux") { Base::of(fs::canonicalize(dir)?) } else { real(dir).map(Base::same) }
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
pub(crate) fn real(way: &Path) -> io::Result<PathBuf> {
    let (_handle, way) = held(way)?;
    let place = place_of(&way)?;
    // One that was deleted in this moment is called `NAME (deleted)`, and is not there.
    fs::symlink_metadata(&place).map(|_| place)
}

#[cfg(not(target_os = "linux"))]
pub(crate) fn real(way: &Path) -> io::Result<PathBuf> {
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

/// Writes `text` to `name` in `folder`: first beside its place, into a file that it makes new, which it then
/// moves there. A link in the place of either is never followed.
pub(crate) fn write(folder: &Folder, name: &str, text: &str) -> io::Result<()> {
    for number in 0..1000 {
        let beside = folder.way.join(format!("{name}.{}-{number}.partial", std::process::id()));
        let mut file = match new_file(&beside) {
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            made => made?,
        };
        let done = file.write_all(text.as_bytes()).and_then(|()| fs::rename(&beside, folder.way.join(name)));
        // Open until here: see `Folder`.
        drop(file);
        done.inspect_err(|_| {
            let _ = fs::remove_file(&beside);
        })?;
        return folder.stayed();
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

/// Writes `text` to `out`. A reader that has gone, such as `head` when it has its lines, has what it
/// wanted: that is no error.
pub fn print(text: &str, out: &mut impl Write) -> Result<(), String> {
    match out.write_all(text.as_bytes()).and_then(|()| out.flush()) {
        Err(error) if error.kind() != io::ErrorKind::BrokenPipe => Err(format!("can't write to standard output: {error}")),
        _ => Ok(()),
    }
}
