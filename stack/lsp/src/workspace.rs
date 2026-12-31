// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The files of the workspace: the editor's text of each open one, and the
//! disk's of any other. It is the folders of the editor's window, one or more,
//! and a file is in it if it is in one of them.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{self, ErrorKind};
use std::iter::successors;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::SystemTime;

use json::Value;

use crate::lookup::Found;
use crate::place::may_look;
use crate::source::{Decl, Source};

/// The most source files that are looked for, and the longest that is read.
const MAX_FILES: usize = 20_000;
const MAX_FILE: u64 = 8 << 20;

/// The files that a crate starts from.
const ROOTS: [&str; 4] = ["lib.rt", "lib.rs", "main.rt", "main.rs"];

/// An open file.
pub struct Open {
    /// As the editor wrote it, which can differ from ours.
    pub uri: String,
    /// The editor's number for this text, or null if it gave none.
    pub version: Value,
    pub source: Rc<Source>,
}

/// A file or folder that could not be looked at, and why.
pub type Missed = (PathBuf, String);

/// What is below a folder.
#[derive(Default)]
struct Below {
    files: Vec<PathBuf>,
    /// Links to such files, and to folders.
    links: Vec<PathBuf>,
    missed: Option<Missed>,
}

/// When a file was last changed, and its length then.
type Stamp = (Option<SystemTime>, u64);

#[derive(Default)]
pub struct Workspace {
    pub folders: Vec<PathBuf>,
    pub open: HashMap<PathBuf, Open>,
    read: HashMap<PathBuf, (Stamp, Rc<Source>)>,
}

impl Workspace {
    /// The first of the folders, where the check and the goals run.
    pub fn root(&self) -> &Path {
        self.folders.first().map_or(Path::new(""), PathBuf::as_path)
    }

    /// Each folder with what it resolves to. One that is a link to nowhere holds no file.
    fn places(&self) -> Vec<(&Path, PathBuf)> {
        self.folders.iter().filter_map(|folder| Some((folder.as_path(), real(folder)?))).collect()
    }

    /// Whether a path is written as one in the workspace. `holds` says whether it leads there.
    fn is_named_in(&self, path: &Path) -> bool {
        self.folders.iter().any(|folder| path.starts_with(folder))
    }

    pub fn source(&mut self, path: &Path) -> Option<Rc<Source>> {
        if let Some(open) = self.open.get(path) {
            return Some(Rc::clone(&open.source));
        }
        let about = fs::metadata(path).ok().filter(|m| m.is_file() && m.len() <= MAX_FILE)?;
        let stamp = (about.modified().ok(), about.len());
        if let Some((read, source)) = self.read.get(path)
            && *read == stamp
        {
            return Some(Rc::clone(source));
        }
        let source = Rc::new(Source::new(fs::read_to_string(path).ok()?));
        self.read.insert(path.to_owned(), (stamp, Rc::clone(&source)));
        Some(source)
    }

    /// Whether a file is in the workspace, wherever links lead.
    pub fn holds(&self, path: &Path) -> bool {
        let places = self.places();
        real_near(path, &places).is_some_and(|path| places.iter().any(|(_, root)| path.starts_with(root)))
    }

    /// Whether a path that something else than the editor named may be read, even
    /// outside the workspace: on Windows, not on a share that is not the workspace's.
    pub fn may_read(&self, path: &Path) -> bool {
        !cfg!(windows) || is_near(path, &self.places())
    }

    /// A file that keeps these from being changed. Either it is one of them, and
    /// its path does not lead straight to a file of the workspace. Or it is open
    /// by such a path, so its unsaved text was not looked at, and it is one of
    /// them by its other path or has the name.
    pub fn stray<'a>(&self, changed: impl Iterator<Item = &'a Path>, name: &str) -> Option<PathBuf> {
        let places = self.places();
        // Two folders can lead to one file. Its path is straight if it is the only one that they give it.
        let is_straight = |path: &Path, real: &Path| {
            let mut paths = places.iter().filter_map(|(folder, root)| Some(folder.join(real.strip_prefix(root).ok()?)));
            paths.next().is_some_and(|first| first == path) && paths.all(|other| other == path)
        };
        let mut all = HashSet::new();
        for path in changed {
            match real_near(path, &places).filter(|real| is_straight(path, real)) {
                Some(real) => all.insert(real),
                None => return Some(path.to_owned()),
            };
        }
        let mut open = self.open.iter().filter(|(path, open)| {
            real_near(path, &places).is_some_and(|real| {
                let is_inside = places.iter().any(|(_, root)| real.starts_with(root));
                let matters = all.contains(&real) || (is_inside && open.source.text.contains(name));
                matters && !is_straight(path, &real)
            })
        });
        open.next().map(|(path, _)| path.clone())
    }

    /// Every source file of the workspace.
    pub fn files(&self) -> Vec<PathBuf> {
        let mut files: Vec<_> = self.folders.iter().flat_map(|folder| self.under(folder, is_source)).collect();
        // One folder can lie in another.
        files.sort();
        files.dedup();
        files
    }

    /// The source files of the crate that a file is in: those below the closest
    /// folder with a `lib` or `main`, or else beside the file. Of a file outside
    /// the workspace, only itself, also if a link in the workspace leads out.
    pub fn crate_of(&self, path: &Path) -> Vec<PathBuf> {
        self.under(&self.crate_folder(path), is_source)
    }

    pub fn crate_folder(&self, path: &Path) -> PathBuf {
        if !self.is_named_in(path) {
            return path.to_owned();
        }
        let mut above = path.ancestors().skip(1).take_while(|dir| self.is_named_in(dir));
        let root = above.find(|dir| ROOTS.iter().any(|name| self.has(&dir.join(name))));
        let folder = root.or(path.parent()).unwrap_or(path);
        if self.holds(folder) { folder.to_owned() } else { path.to_owned() }
    }

    /// Whether a file's text has this in it, without reading what it declares.
    pub fn has_text(&self, path: &Path, text: &str) -> bool {
        if let Some(open) = self.open.get(path) {
            return open.source.text.contains(text);
        }
        let is_read = fs::metadata(path).is_ok_and(|m| m.len() <= MAX_FILE);
        is_read && fs::read_to_string(path).is_ok_and(|all| all.contains(text))
    }

    /// The folder with the AnTT files of the crate that a file is in, its `specs`
    /// and `proofs` too.
    pub fn proof_folder(&self, path: &Path) -> PathBuf {
        let mut folder = self.crate_folder(path);
        if folder.file_name().is_some_and(|name| name == "src") && folder.parent().is_some_and(|above| self.is_named_in(above) && self.holds(above)) {
            folder.pop();
        }
        folder
    }

    /// The files of a kind below a folder whose text `has` something. It fails if
    /// one can't be looked at, or has it but is behind a link: that one may be
    /// part of another crate too, or lie outside.
    pub fn all_with(&self, folder: &Path, is_wanted: fn(&Path) -> bool, has: &dyn Fn(&str) -> bool) -> Result<Vec<PathBuf>, Missed> {
        let below = self.below(folder, is_wanted);
        let (mut missed, mut links, mut seen) = (below.missed, below.links, HashSet::new());
        while let (None, Some(link)) = (&missed, links.pop()) {
            if !seen.insert(link.canonicalize().ok()) {
                continue;
            }
            let linked = if link.is_dir() { self.below(&link, is_wanted) } else { Below { files: vec![link], ..Below::default() } };
            for file in linked.files {
                if self.text_has(&file, has)? {
                    return Err((file, "it is behind a link".to_owned()));
                }
            }
            links.extend(linked.links);
            missed = linked.missed;
        }
        if let Some(missed) = missed {
            return Err(missed);
        }
        let mut with = Vec::new();
        for file in below.files {
            if self.text_has(&file, has)? {
                with.push(file);
            }
        }
        Ok(with)
    }

    fn text_has(&self, path: &Path, has: &dyn Fn(&str) -> bool) -> Result<bool, Missed> {
        if let Some(open) = self.open.get(path) {
            return Ok(has(&open.source.text));
        }
        let failed = |e: io::Error| (path.to_owned(), e.to_string());
        if fs::metadata(path).map_err(failed)?.len() > MAX_FILE {
            return Err((path.to_owned(), "it is too long".to_owned()));
        }
        match String::from_utf8(fs::read(path).map_err(failed)?) {
            Ok(text) => Ok(has(&text)),
            Err(e) if has(&String::from_utf8_lossy(e.as_bytes())) => Err((path.to_owned(), "it is not UTF-8".to_owned())),
            Err(_) => Ok(false),
        }
    }

    fn has(&self, path: &Path) -> bool {
        self.open.contains_key(path) || path.is_file()
    }

    /// The files of a kind below a folder, in order. Hidden folders, build output
    /// and links are left out.
    fn under(&self, folder: &Path, is_wanted: fn(&Path) -> bool) -> Vec<PathBuf> {
        self.below(folder, is_wanted).files
    }

    /// The same, with what was left out.
    fn below(&self, folder: &Path, is_wanted: fn(&Path) -> bool) -> Below {
        let mut below = Below::default();
        below.files.extend(self.open.keys().filter(|p| p.starts_with(folder) && is_wanted(p)).cloned());
        let mut folders = vec![folder.to_owned()];
        'all: while let Some(folder) = folders.pop() {
            let entries = match fs::read_dir(&folder) {
                Ok(entries) => entries,
                // Only the editor may have it yet.
                Err(e) if matches!(e.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => continue,
                Err(e) => {
                    below.missed = Some((folder, e.to_string()));
                    continue;
                }
            };
            for entry in entries {
                if below.files.len() >= MAX_FILES {
                    below.missed = Some((folder, format!("there are more than {MAX_FILES} files")));
                    break 'all;
                }
                let (entry, kind) = match entry.and_then(|entry| entry.file_type().map(|kind| (entry, kind))) {
                    Ok(both) => both,
                    Err(e) => {
                        below.missed = Some((folder.clone(), e.to_string()));
                        continue;
                    }
                };
                let (name, path) = (entry.file_name(), entry.path());
                let is_skipped = name.to_string_lossy().starts_with('.') || name == "target" || name == "node_modules";
                if kind.is_dir() && !is_skipped {
                    folders.push(path);
                } else if kind.is_file() && is_wanted(&path) {
                    below.files.push(path);
                } else if kind.is_symlink() && ((is_wanted(&path) && path.is_file()) || (!is_skipped && path.is_dir())) {
                    below.links.push(path);
                }
            }
        }
        below.files.sort();
        below.files.dedup();
        below
    }

    /// The file of a `mod NAME;` in the file `path`, wherever links lead. That
    /// of `b` in `mod a { mod b; }` is in the folder `a`.
    fn module_path(&self, path: &Path, decl: &Decl) -> Option<PathBuf> {
        if !decl.elsewhere {
            return None;
        }
        let (folder, stem) = (path.parent()?, path.file_stem()?.to_str()?);
        let mut inside = if matches!(stem, "lib" | "main" | "mod") { folder.to_owned() } else { folder.join(stem) };
        let around: Vec<&str> = successors(decl.around.as_ref(), |module| module.next.as_ref()).map(|module| &*module.name).collect();
        inside.extend(around.iter().rev());
        let name = &decl.name;
        let names = [format!("{name}.rt"), format!("{name}.rs"), format!("{name}/mod.rt"), format!("{name}/mod.rs")];
        names.iter().map(|n| inside.join(n)).find(|p| self.has(p))
    }

    /// The same, to go to it. There is none if the file is outside the workspace
    /// and not open by this very path, as nothing else is read there.
    pub fn module_file(&self, path: &Path, decl: &Decl) -> Option<Found> {
        let file = self.module_path(path, decl).filter(|p| self.open.contains_key(p) || self.holds(p))?;
        Some(Found { path: file, at: 0..0, code: format!("mod {}", decl.name), docs: decl.docs.clone() })
    }
}

/// `real` of a path, without a look at a path on a share that is not the
/// workspace's: `places` are its folders, each with what it resolves to.
fn real_near(path: &Path, places: &[(&Path, PathBuf)]) -> Option<PathBuf> {
    if is_near(path, places) { real(path) } else { None }
}

fn is_near(path: &Path, places: &[(&Path, PathBuf)]) -> bool {
    if !cfg!(windows) {
        return true;
    }
    let known: Vec<&str> = places.iter().flat_map(|(folder, root)| [folder.to_str(), root.to_str()]).flatten().collect();
    path.to_str().is_some_and(|path| may_look(path, &known))
}

/// The path without links, also of a file that is not on the disk yet. There is
/// none for a link that leads nowhere.
fn real(path: &Path) -> Option<PathBuf> {
    match path.canonicalize() {
        Ok(real) => Some(real),
        Err(_) if path.symlink_metadata().is_ok() => None,
        Err(_) => Some(real(path.parent()?)?.join(path.file_name()?)),
    }
}

pub fn is_source(path: &Path) -> bool {
    path.extension().is_some_and(|e| e == "rt" || e == "rs")
}
