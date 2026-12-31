// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `Database`: one file on the disk, read whole when it opens and written
//! whole when a change commits. The only I/O of the crate.
//!
//! A commit writes the new file next to the old one, flushes it to the
//! disk, and renames it over the old one, so after a crash the file is the
//! old one or the new one, never a mix. When `execute` returns `Ok` the change
//! is durable; on Windows, which can't flush a folder, a power cut may still
//! bring back the file from before it. An error that says that the change may
//! not be durable came after the rename: the file has the change, this
//! `Database` doesn't. The `Database` remembers that (`unsettled`), and until
//! a write has gone through whole, every COMMIT, every statement outside BEGIN
//! that changes something, and every ROLLBACK writes its tables, even if they
//! are the ones that it holds already. So none of these three answers `Ok`
//! while the file holds something else. SELECT, BEGIN and the statements
//! inside a transaction still do: they speak of what this `Database` holds.
//! The mark is gone with the `Database`. One that opens the file afterwards
//! takes what is there, and `open` flushes no folder, so a power cut may
//! still take back what it shows.
//!
//! Outside BEGIN each statement that changes something commits on its own;
//! inside, COMMIT writes them all at once and ROLLBACK forgets them. Dropping
//! the `Database` forgets them too, unless a COMMIT has put them into the file
//! and could not make them durable: only ROLLBACK takes them out again then.
//!
//! A path that is a link stands for the file behind it, as it was when the
//! `Database` was opened: commits write that file and leave the link. A path
//! is made absolute then too, so a later change of the working folder does
//! not move the database.
//!
//! A new database file is for its owner alone (mode 0600 on Unix). A commit by
//! root keeps the owner; anyone else who commits becomes the owner. A commit
//! gives the new file the permissions and the group of the old one, so they
//! can be changed with `chmod` and `chgrp` and stay that way; it fails where
//! the group may read the file and can't be given to the new one.
//!
//! One `Database` at a time: `open` takes a lock on a file beside the
//! database, `NAME.lock`, and keeps it until the `Database` is dropped. A
//! second one, in this process or another, is refused, since each would keep
//! its own copy and a commit would write over what the other committed. The
//! system gives the lock up when the process ends, however it ends. The lock
//! is not on the database file itself, which every commit replaces. Two that
//! commit where there are no locks still write two new files.

use std::fs;
use std::io::{ErrorKind, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use crate::engine::{self, Output, Tables};
use crate::error::Error;
use crate::file;
use crate::parse::{self, Statement};
use crate::value::Value;

/// A database file, open.
#[derive(Debug)]
pub struct Database {
    path: PathBuf,
    /// What keeps every other `Database` away from the file, or why this one may only read it.
    lock: Lock,
    /// The tables as committed.
    tables: Tables,
    /// The tables of the open transaction, after BEGIN.
    working: Option<Tables>,
    /// Whether the file may hold other tables than `tables`: the last write
    /// failed at its rename or after it, so the file may have the new tables,
    /// and this handle has the old ones. Until a write has gone through whole, a
    /// commit or a rollback writes even when nothing changed in memory.
    unsettled: bool,
    /// What may be at `path`: what `open` read or the last whole write left there, and after a write that failed
    /// what that one may have left. A commit over anything else is refused.
    held: Vec<Stamp>,
}

/// What tells one state of the file from another: its length and its last eight bytes, which are the sum over all
/// that comes before them. `None` where there is no file.
pub(crate) type Stamp = Option<(u64, [u8; 8])>;

fn stamp_of(bytes: &[u8]) -> Stamp {
    let mut end = [0; 8];
    let n = bytes.len().min(8);
    end[..n].copy_from_slice(&bytes[bytes.len() - n..]);
    Some((bytes.len() as u64, end))
}

/// `stamp_of` the file at `path`, of which only the end is read.
pub(crate) fn stamp(path: &Path) -> std::io::Result<Stamp> {
    let file = match fs::File::open(path) {
        Ok(file) => file,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e),
    };
    let length = file.metadata()?.len();
    let mut end = [0; 8];
    let n = length.min(8) as usize;
    (&file).seek(SeekFrom::Start(length - n as u64))?;
    (&file).read_exact(&mut end[..n])?;
    Ok(Some((length, end)))
}

/// The one path by which the database at `path` is locked, read and written from now on: links followed, and absolute,
/// so that a change of the working folder later does not point it at another file.
fn resolve(path: &Path) -> std::io::Result<PathBuf> {
    let path = follow_links(path)?;
    // Windows has many spellings of one file: other letters, dots and spaces at the end, the short name. Asked for a file
    // that is there, it says which one it is.
    if let Some(Ok(real)) = cfg!(windows).then(|| fs::canonicalize(&path)) {
        return Ok(real);
    }
    // The folder is resolved and not the whole path: the file may not be there yet.
    match (fs::canonicalize(folder_of(&path)), path.file_name()) {
        (Ok(folder), Some(name)) => Ok(folder.join(match name.to_str() {
            // (`OsStr::new` and not `as_ref`: the Rattle compiler finds `as_ref` ambiguous here)
            Some(name) if cfg!(windows) => std::ffi::OsStr::new(windows_name(name)),
            _ => name,
        })),
        // (no such folder, which the lock file then says)
        _ => std::path::absolute(&path),
    }
}

/// The name that Windows gives a new file spelled `name`: it drops the dots and spaces at the end.
pub(crate) fn windows_name(name: &str) -> &str {
    name.trim_end_matches(['.', ' '])
}

/// What `open` got of the lock on `NAME.lock`.
#[derive(Debug)]
enum Lock {
    /// Held, until the `Database` is dropped.
    Held(fs::File),
    /// The file system has no locks: nobody is refused.
    Unsupported,
    /// The lock file can't be made or written here, so this `Database` writes nothing; the reason.
    ReadOnly(String),
}

impl Drop for Lock {
    fn drop(&mut self) {
        // Given up by name, and not only by the close: a program that another thread is starting at this moment has the
        // open file too until it runs, and the lock would stay that long.
        if let Lock::Held(file) = self {
            let _ = file.unlock();
        }
    }
}

/// Takes the lock that says that one `Database` has the database at `path` open.
fn take_lock(path: &Path) -> Result<Lock, Error> {
    // Before a lock file is made beside it. Read as a file, Windows would only say that access is denied.
    if path.is_dir() {
        return Err(Error::File(format!("{}: that is a folder, and a database is a file: name one in it", path.display())));
    }
    let mut name = path.to_path_buf().into_os_string();
    name.push(".lock");
    let name = PathBuf::from(name);
    let shown = |e: std::io::Error| format!("{}: {e}", name.display());
    let file = match open_lock(&name, path) {
        Ok(file) => file,
        // Who may not write here can still read: a commit is what would be refused.
        Err(e) if matches!(e.kind(), ErrorKind::PermissionDenied | ErrorKind::ReadOnlyFilesystem) => {
            return Ok(Lock::ReadOnly(shown(e)));
        }
        Err(e) => return Err(Error::File(shown(e))),
    };
    match file.try_lock() {
        Ok(()) => Ok(Lock::Held(file)),
        Err(fs::TryLockError::WouldBlock) => Err(Error::Locked(format!(
            "{}: the database is open already, here or in another process (the lock is on {})",
            path.display(),
            name.display()
        ))),
        Err(fs::TryLockError::Error(e)) if e.kind() == ErrorKind::Unsupported => Ok(Lock::Unsupported),
        Err(fs::TryLockError::Error(e)) => Err(Error::File(shown(e))),
    }
}

/// Opens the lock file `name` for writing, or makes it. A new one gets the group and the permissions of the database,
/// if that is there, so that the same people can take the lock; else it is for its owner alone.
fn open_lock(name: &Path, database: &Path) -> std::io::Result<fs::File> {
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    match options.open(name) {
        Ok(new) => {
            #[cfg(unix)]
            if let Ok(of) = fs::metadata(database) {
                use std::os::unix::fs::{MetadataExt, PermissionsExt};
                // (as far as this user may: root gives it to the database's owner)
                let _ = std::os::unix::fs::fchown(&new, Some(of.uid()), None);
                let _ = std::os::unix::fs::fchown(&new, None, Some(of.gid()));
                let _ = new.set_permissions(fs::Permissions::from_mode(of.mode() & 0o666 | 0o600));
            }
            #[cfg(not(unix))]
            let _ = database;
            Ok(new)
        }
        Err(e) if e.kind() == ErrorKind::AlreadyExists => {
            // To open a pipe could take for good, and a link could name any file.
            if !fs::symlink_metadata(name)?.is_file() {
                return Err(std::io::Error::other("the lock file is not a file"));
            }
            fs::OpenOptions::new().write(true).open(name)
        }
        Err(e) => Err(e),
    }
}

/// `path` with the links at its end followed, to the file that they stand for, whether it is there or not. A new
/// file is put beside that one and renamed over it: renamed over a link, it would take the link's place, and the file
/// behind the link would be written no more.
fn follow_links(path: &Path) -> std::io::Result<PathBuf> {
    let mut path = path.to_path_buf();
    for _ in 0..40 {
        // Through the system first: `read_link` alone would get around what it refuses to follow (Linux's
        // `protected_symlinks`: another user's link in a shared folder such as /tmp).
        match fs::metadata(&path) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(e),
            _ => {}
        }
        if !fs::symlink_metadata(&path).is_ok_and(|there| there.file_type().is_symlink()) {
            return Ok(path);
        }
        let to = fs::read_link(&path)?;
        path = match path.parent() {
            Some(folder) => folder.join(to),
            None => to,
        };
    }
    Err(std::io::Error::other("too many links, one behind the other"))
}

/// Whether there is nothing at `path` to lose to a backup: no file, an empty one, or a database.
fn may_replace(path: &Path) -> std::io::Result<bool> {
    match fs::metadata(path) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(true),
        Err(e) => return Err(e),
        // (to open a pipe could take for good)
        Ok(there) if !there.is_file() => return Ok(false),
        Ok(there) if there.len() == 0 => return Ok(true),
        Ok(_) => {}
    }
    let mut first = [0; file::MAGIC.len()];
    match fs::File::open(path)?.read_exact(&mut first) {
        Ok(()) => Ok(first == file::MAGIC),
        Err(e) if e.kind() == ErrorKind::UnexpectedEof => Ok(false),
        Err(e) => Err(e),
    }
}

/// Whether `path` has a name that a commit gives its new file: `.rattle-partial`, with a number or without. A commit
/// removes what it finds there, so no database may be called so.
fn is_commit_name(path: &Path) -> bool {
    let name = path.file_name().map(|name| name.to_string_lossy().to_ascii_lowercase());
    name.is_some_and(|name| {
        name.rsplit_once(".rattle-partial").is_some_and(|(_, number)| number.bytes().all(|b| b.is_ascii_digit()))
    })
}

/// Makes the new file of a commit, for its owner alone, and locks it. It is beside the file at `path` and has that name
/// with `.rattle-partial` behind it. Whatever is there (what a crash left, a link, a file that somebody else made and may still
/// hold open) is removed, never written to, and `create_new` follows no link and takes no file that is there. But a file
/// that another process has locked is no leftover: that one is committing. Then this takes the next name, with
/// `.rattle-partial1` behind it, and so on. It waits for nobody, since a lock may stay: a process can be stopped, and on a
/// network drive the machine that took the lock can be gone. A leftover stays until a commit comes to its name.
pub(crate) fn create_private(path: &Path) -> std::io::Result<(fs::File, PathBuf)> {
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    // Of so many processes each finds a name that no other has.
    for number in 0..100 {
        let mut name = path.to_path_buf().into_os_string();
        name.push(".rattle-partial");
        if number > 0 {
            name.push(number.to_string());
        }
        let name = PathBuf::from(name);
        if remove_unlocked(&name)? {
            match options.open(&name) {
                // Another that looked before the lock was there takes it for a leftover and removes it: then the next.
                Ok(file) if !is_locked(&file) && still_ours(&file, &name).is_ok() => return Ok((file, name)),
                Err(e) if e.kind() != ErrorKind::AlreadyExists => return Err(e),
                _ => {}
            }
        }
    }
    Err(std::io::Error::new(ErrorKind::ResourceBusy, "too many processes commit to it at the same moment"))
}

fn remove(path: &Path) -> std::io::Result<()> {
    match fs::remove_file(path) {
        Err(e) if e.kind() != ErrorKind::NotFound => Err(e),
        _ => Ok(()),
    }
}

/// Removes what is at `path`, and says whether it did or nothing was there: not what another process is writing.
fn remove_unlocked(path: &Path) -> std::io::Result<bool> {
    // NFS locks only what is open for writing. Nothing is written, so a link put there just now does no harm.
    let left = fs::symlink_metadata(path).and_then(|there| match there.is_file() {
        true => fs::OpenOptions::new().write(true).open(path).or_else(|_| fs::File::open(path)),
        false => Err(ErrorKind::Unsupported.into()),
    });
    match left {
        // What comes there from now on is no leftover.
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(true),
        // Another user has just made it, and gives it the permissions of the old file next.
        Err(e) if e.kind() == ErrorKind::PermissionDenied => Ok(false),
        // What is no file is from no commit, and to open it could take for good (a pipe).
        Err(e) if e.kind() == ErrorKind::Unsupported => remove(path).map(|()| true),
        // Anything else, such as no free descriptor, doesn't say whose it is.
        Err(e) => Err(e),
        // This has the lock itself until the file is gone. Else two could take it for a leftover, and the second would
        // remove the new file of the first.
        Ok(left) if is_locked(&left) || still_ours(&left, path).is_err() => Ok(false),
        Ok(_left) => remove(path).map(|()| true),
    }
}

/// Whether another process has a lock on `file`. If not, this handle has it from now on, until it is closed. Where the
/// file system has no locks nobody has one, and on Windows none is asked for: nobody else could read a locked file.
fn is_locked(file: &fs::File) -> bool {
    cfg!(unix) && matches!(file.try_lock(), Err(fs::TryLockError::WouldBlock))
}

/// Refuses what is at `path` if it is not the file that `ours` has open: no other file has its number while it is open.
/// Windows gives no number here, so there the length has to do: a file that another has half written has another one.
pub(crate) fn still_ours(ours: &fs::File, path: &Path) -> std::io::Result<()> {
    #[cfg(unix)]
    fn mark(about: &fs::Metadata) -> (u64, u64) {
        use std::os::unix::fs::MetadataExt;
        (about.dev(), about.ino())
    }
    #[cfg(not(unix))]
    fn mark(about: &fs::Metadata) -> u64 {
        about.len()
    }
    let ours = mark(&ours.metadata()?);
    match fs::symlink_metadata(path) {
        Ok(there) if mark(&there) == ours => Ok(()),
        Err(e) if e.kind() != ErrorKind::NotFound => Err(e),
        _ => Err(std::io::Error::new(ErrorKind::ResourceBusy, "another process commits to it at the same moment")),
    }
}

/// Gives `new` the group of the file it takes the place of, so that the group's permissions open it to the same
/// people. Where they give the group nothing, a group that can't be given is left.
#[cfg(unix)]
fn keep_group(new: &fs::File, old: &fs::Metadata) -> std::io::Result<()> {
    use std::os::unix::fs::MetadataExt;
    // The owner too, where this user may give a file away (root): else one run by root takes the file from the
    // user it serves. Anyone else becomes the owner of what they write.
    if new.metadata()?.uid() != old.uid() {
        let _ = std::os::unix::fs::fchown(new, Some(old.uid()), None);
    }
    if new.metadata()?.gid() != old.gid() {
        let given = std::os::unix::fs::fchown(new, None, Some(old.gid()));
        if old.mode() & 0o070 != 0 {
            given?;
        }
    }
    Ok(())
}

impl Database {
    /// Opens the file at `path`, or a new empty database when there is no
    /// file yet (nothing is written until the first commit). A file that
    /// can't be read whole is refused, and so is a file that another
    /// `Database` has open. Where the lock file can't be made, the
    /// `Database` reads and does not write.
    pub fn open(path: &Path) -> Result<Database, Error> {
        // Once: the file that is read is the file that every commit writes.
        let path = &resolve(path).map_err(|e| Error::File(format!("{}: {e}", path.display())))?;
        if is_commit_name(path) {
            return Err(Error::File(format!("{}: a name that ends in .rattle-partial is for the new file of a commit", path.display())));
        }
        // Before the file is read: else another could commit in between, and this would write over it.
        let lock = take_lock(path)?;
        let (tables, found) = match fs::read(path) {
            Ok(bytes) => (file::decode(&bytes).map_err(|e| Error::File(format!("{}: {e}", path.display())))?, stamp_of(&bytes)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => (Tables::new(), None),
            Err(e) => return Err(Error::File(format!("{}: {e}", path.display()))),
        };
        Ok(Database { path: path.to_path_buf(), lock, tables, working: None, unsettled: false, held: vec![found] })
    }

    /// Whether a transaction is open.
    pub fn in_transaction(&self) -> bool {
        self.working.is_some()
    }

    /// Runs one statement with `params` for its `?`, in order; there must
    /// be exactly as many as it has.
    pub fn execute(&mut self, sql: &str, params: &[Value]) -> Result<Output, Error> {
        let (statement, wanted) = parse::parse(sql).map_err(Error::Syntax)?;
        if params.len() != wanted {
            return Err(Error::Refused(format!("the statement has {wanted} parameters, {} were given", params.len())));
        }
        match statement {
            Statement::Begin => {
                if self.working.is_some() {
                    return Err(Error::Refused("a transaction is open already".into()));
                }
                self.working = Some(self.tables.clone());
                Ok(Output::default())
            }
            Statement::Commit => {
                let working = self.working.take().ok_or_else(no_transaction)?;
                if working != self.tables || self.unsettled {
                    let saved = self.writable().and_then(|()| Self::save(&self.path, &working, &mut self.unsettled, &mut self.held).map_err(Error::File));
                    if let Err(e) = saved {
                        self.working = Some(working);
                        return Err(e);
                    }
                    self.tables = working;
                }
                Ok(Output::default())
            }
            Statement::Rollback => {
                self.working.take().ok_or_else(no_transaction)?;
                // The changes are forgotten in any case, so that a caller who
                // ignores an error doesn't find itself inside the transaction.
                if self.unsettled {
                    Self::save(&self.path, &self.tables, &mut self.unsettled, &mut self.held).map_err(|e| {
                        Error::File(format!("{e}; the transaction is rolled back, but the file may still hold its changes until a write goes through"))
                    })?;
                }
                Ok(Output::default())
            }
            statement => {
                if let Some(working) = self.working.as_mut() {
                    return engine::run(working, &statement, params);
                }
                if !engine::writes(&statement) {
                    return engine::read(&self.tables, &statement, params);
                }
                let mut next = self.tables.clone();
                let (output, changed) = engine::run_changed(&mut next, &statement, params)?;
                // A statement that left every table as it was has nothing to write, and learning that by comparing
                // the two would read every table whole: the engine has said it already. So the comparison below is
                // for a statement that changed something, and for a file that may not hold what this handle holds.
                if !changed && !self.unsettled {
                    return Ok(output);
                }
                if next != self.tables || self.unsettled {
                    self.writable()?;
                    Self::save(&self.path, &next, &mut self.unsettled, &mut self.held).map_err(Error::File)?;
                    self.tables = next;
                }
                Ok(output)
            }
        }
    }

    /// Writes a copy of the database to `to`, a whole database file of what is committed: what an open transaction has
    /// changed is not in it. It is written as a commit is, beside `to` and renamed over it, so after an error or a
    /// crash `to` holds what it held before, or the whole copy. It replaces an earlier database file and no other.
    ///
    /// Refused: the database's own file, a link, a name that ends in `.lock` or in `.rattle-partial`, a file that is
    /// no database, and a database that another `Database` has open. `NAME.lock` is made beside `to`, and stays.
    pub fn backup_to(&self, to: &Path) -> Result<(), Error> {
        let refused = |why: &str| Error::File(format!("{}: {why}", to.display()));
        let shown = |e: std::io::Error| Error::File(format!("{}: {e}", to.display()));
        // (before `resolve`, which would follow it)
        if fs::symlink_metadata(to).is_ok_and(|there| there.file_type().is_symlink()) {
            return Err(refused("that is a link, and a backup is written to a file"));
        }
        let file = &resolve(to).map_err(shown)?;
        if *file == self.path {
            return Err(refused("that is the database itself"));
        }
        if is_commit_name(file) {
            return Err(refused("a name that ends in .rattle-partial is for the new file of a commit"));
        }
        // A lock file is empty, and so would pass for a place with nothing to lose: the lock would be on another file.
        if file.file_name().is_some_and(|name| name.to_string_lossy().to_ascii_lowercase().ends_with(".lock")) {
            return Err(refused("a name that ends in .lock is for the lock of a database"));
        }
        if !file.is_dir() && !may_replace(file).map_err(shown)? {
            return Err(refused("there is a file there that is no database, and a backup replaces only a database"));
        }
        let lock = take_lock(file)?;
        if let Lock::ReadOnly(why) = &lock {
            return Err(Error::File(why.clone()));
        }
        let found = stamp(file).map_err(shown)?;
        Self::save(file, &self.tables, &mut false, &mut vec![found]).map_err(Error::File)
    }

    /// Refuses a commit of a `Database` that has no lock because it could not write the lock file: another may hold it.
    fn writable(&self) -> Result<(), Error> {
        match &self.lock {
            Lock::ReadOnly(why) => Err(Error::File(why.clone())),
            Lock::Held(_) | Lock::Unsupported => Ok(()),
        }
    }

    /// Writes the tables to the file at `path`. `Ok` means durable: they are there
    /// after any later crash, as far as the disk keeps what it has flushed. An error
    /// before the rename leaves the old file. An error after it means: not known
    /// to be durable, old or new. The new file is in place then, and after a
    /// crash it is that one or the old one, whole. An error of the rename itself
    /// leaves the old file, but for EIO, which POSIX lets come after the change.
    ///
    /// `unsettled` is true from the rename to the end of the flush of the folder,
    /// and so after an error in between. It stays true after an error before the
    /// rename, if it was true: the file is still not the one that the handle has.
    ///
    /// After an error no new file stays beside the old one: on a full disk it would
    /// hold the room that was left, which every other program needs too.
    ///
    /// Windows has no flush of a folder. There `Ok` means that the new file is
    /// flushed and in place, and a power cut may still bring the old one back.
    ///
    /// Nothing is written over a file that is not in `held`: it was moved, removed or written by another since, and
    /// what is there now would be lost. That is looked at just before the rename; a change between the two goes
    /// unseen.
    fn save(path: &Path, tables: &Tables, unsettled: &mut bool, held: &mut Vec<Stamp>) -> Result<(), String> {
        Self::save_with(path, tables, unsettled, held, |_| {}, replace)
    }

    /// `save` for a test, which can do something when the new file is `written`, and let the `rename` fail.
    pub(crate) fn save_with(
        path: &Path,
        tables: &Tables,
        unsettled: &mut bool,
        held: &mut Vec<Stamp>,
        written: impl FnOnce(&Path),
        rename: impl FnOnce(&Path, &Path) -> std::io::Result<()>,
    ) -> Result<(), String> {
        let shown = |e: std::io::Error| format!("{}: {e}", path.display());
        let (ours, partial) = create_private(path).map_err(shown)?;
        // Where there are no locks, another process that commits at the same moment may have put its own file there,
        // half written, in the place of ours. It must not come into the place of the database, and is left as it is.
        let take_away = || {
            if still_ours(&ours, &partial).is_ok() {
                let _ = fs::remove_file(&partial);
            }
        };
        let filled = Self::fill(&ours, path, tables);
        written(&partial);
        let new = match filled.and_then(|new| still_ours(&ours, &partial).map(|()| new)) {
            Ok(new) => new,
            Err(e) => {
                take_away();
                return Err(shown(e));
            }
        };
        match stamp(path) {
            Ok(there) if held.contains(&there) => {}
            Ok(_) => {
                take_away();
                return Err(format!(
                    "{}: the file is not the one that this Database read or wrote: it was moved, removed or written by \
                     another since. Nothing is written; open it again",
                    path.display()
                ));
            }
            // A folder stands there: the rename fails by itself, and can write over nothing.
            Err(_) if path.is_dir() => {}
            Err(e) => {
                take_away();
                return Err(shown(e));
            }
        }
        held.push(new);
        *unsettled = true;
        let first = matches!(path.try_exists(), Ok(false));
        if let Err(e) = rename(&partial, path) {
            // It may have taken the old file away (see below), so a later write may put one where there is none.
            held.push(None);
            // Where a rename is more than one step, as on some network drives, one that failed may have taken the old
            // file away. Then the new one, which is whole, is all that is left. (The first commit has no old file.)
            if !first && !path.exists() {
                return Err(format!("{}; the old file is gone, and the new one is {}", shown(e), partial.display()));
            }
            take_away();
            return Err(shown(e));
        }
        // The lock goes with it. On some network drives nobody else can read a file that is locked.
        drop(ours);
        // Make the rename itself durable. Only Unix can open a folder to do that.
        if cfg!(unix) {
            fs::File::open(folder_of(path))
                .and_then(|folder| folder.sync_all())
                .map_err(|e| format!("{} (the change may not be durable)", shown(e)))?;
        }
        *unsettled = false;
        held.clear();
        held.push(new);
        Ok(())
    }

    /// Writes the tables to the new file `out` and flushes it, for the people that may use the file at `path`.
    fn fill(mut out: &fs::File, path: &Path, tables: &Tables) -> std::io::Result<Stamp> {
        match fs::metadata(path) {
            Ok(old) => {
                #[cfg(unix)]
                keep_group(out, &old)?;
                out.set_permissions(old.permissions())?;
            }
            // What a crash left may have been made for others too.
            #[cfg(unix)]
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                out.set_permissions(std::os::unix::fs::PermissionsExt::from_mode(0o600))?;
            }
            #[cfg(not(unix))]
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(e),
        }
        let bytes = file::encode(tables);
        out.write_all(&bytes)?;
        out.sync_all()?;
        Ok(stamp_of(&bytes))
    }
}

fn no_transaction() -> Error {
    Error::Refused("no transaction is open".into())
}

/// Runs `step` again, after 1, 2, 4 and so on up to 512 milliseconds, for as long as it says that it may not. Only on
/// Windows (`windows`): there a rename over a file is refused while another program has that file open and does not
/// share its deletion, as most programs open files (a virus scanner, a backup, an editor), and most let go soon.
pub(crate) fn retry(
    mut step: impl FnMut() -> std::io::Result<()>,
    windows: bool,
    mut wait: impl FnMut(Duration),
) -> std::io::Result<()> {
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

/// Renames the new file of a commit over the old one.
fn replace(from: &Path, to: &Path) -> std::io::Result<()> {
    retry(|| fs::rename(from, to), cfg!(windows), std::thread::sleep).map_err(|e| {
        match cfg!(windows) && e.kind() == ErrorKind::PermissionDenied {
            true => std::io::Error::new(e.kind(), format!("{e}: another program has the file open, or it is read-only")),
            false => e,
        }
    })
}

/// The folder that holds `path`.
pub(crate) fn folder_of(path: &Path) -> &Path {
    path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."))
}
