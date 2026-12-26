// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A theorem trial's libraries, for the lifetime of one editor worker. The package driver
//! replaces the worker when any input changes. No proof or interface comes back from here.

use std::collections::BTreeMap;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use antt_elab::ide::Surface;
use antt_elab::interface::Taken;
use antt_elab::session::{Archive, FileBelow};
use antt_terms::StackBudget;

use super::{Leaves, before_check, layout, options, prepare_libraries, resolve, take_libraries};
use crate::library::Library;
use crate::outline::Names;
use crate::project::{DAMAGED, Project};
use crate::report::NO_LOCATION;
use crate::stacks::refusal;

/// A single-file analysis can take steps only from immutable archives, not a build
/// directory that might be replaced under it. The logic step writes checked files
/// and their dependency hashes, not parts of generated libraries.
#[derive(Debug)]
struct Logic {
    files: BTreeMap<String, (Vec<u8>, Vec<u8>)>,
    sum: Vec<u8>,
}

impl Logic {
    fn snapshot(dir: &Path) -> Result<Self, String> {
        let read = |file: FileBelow<'_>| {
            let path = file.place_in(dir);
            std::fs::read(&path).map_err(|why| format!("{}: {why}", path.display()))
        };
        let sum = read(FileBelow::Sum)?;
        let mut files = BTreeMap::new();
        for name in super::filed::listed_in(dir) {
            let pair = (read(FileBelow::Checked(&name))?, read(FileBelow::Rests(&name))?);
            files.insert(name, pair);
        }
        if files.is_empty() || read(FileBelow::Sum)? != sum {
            return Err("the checked logic is incomplete or changed while loading".into());
        }
        Ok(Self { files, sum })
    }
}

impl Archive for Logic {
    fn open(&self, file: FileBelow<'_>) -> io::Result<(u64, Box<dyn io::Read + '_>)> {
        let bytes = match file {
            FileBelow::Checked(name) => self.files.get(name).map(|pair| &pair.0),
            FileBelow::Rests(name) => self.files.get(name).map(|pair| &pair.1),
            FileBelow::Sum => Some(&self.sum),
            FileBelow::Records(_) | FileBelow::Part(_) => None,
        }
        .ok_or(io::ErrorKind::NotFound)?;
        Ok((bytes.len() as u64, Box::new(bytes.as_slice())))
    }

    fn parts(&self) -> Vec<String> {
        Vec::new()
    }
}

/// Only the caller knows which source path each opaque location id belongs to. In particular,
/// the prover can move a file to another library and rename it `Lib.antt` before sending it.
pub struct Documents {
    ids: Vec<u32>,
    paths: BTreeMap<u32, PathBuf>,
}

pub fn documents(project: &Project) -> Documents {
    let files = project.libraries.iter().flat_map(Library::files);
    let ids = files
        .map(|(_, file)| file.location_id)
        .filter(|&id| id != NO_LOCATION)
        .collect();
    Documents {
        ids,
        paths: BTreeMap::new(),
    }
}

impl Documents {
    pub fn count(&self) -> usize {
        self.ids.len()
    }

    pub fn location(&self, index: usize) -> u32 {
        self.ids[index]
    }

    pub fn place(&mut self, index: usize, path: &str) {
        self.paths.insert(self.location(index), PathBuf::from(path));
    }
}

/// Like `check`, but returns only startup or transport errors, never an acceptance.
pub fn serve(project: Project, documents: Documents, cache: &str) -> Names {
    before_check();
    let cache = PathBuf::from(cache);
    let result = antt_terms::try_with_large_stack(move |stack| run(project, documents, cache, stack));
    Names(
        result
            .unwrap_or_else(|why| Err(refusal(&why)))
            .err()
            .into_iter()
            .collect(),
    )
}

fn run(mut project: Project, mut documents: Documents, cache: PathBuf, stack: StackBudget) -> Result<(), String> {
    if let Some(problem) = project.problems.first() {
        return Err(problem.clone());
    }
    for check in project.looking_for_damage.drain(..) {
        check.join().map_err(|_| DAMAGED.to_string())?;
    }
    if project.interfaces.iter().any(|(it, _)| it.was_found_damaged()) {
        return Err(DAMAGED.to_string());
    }
    prepare_libraries(&mut project, 1, stack)
        .map_err(|errors| errors.iter().map(|e| e.message()).collect::<Vec<_>>().join("\n"))?;
    let below = project.interfaces.iter().map(|(it, _)| it.clone());
    let mut opts = options(&project, below, &Leaves::Nothing, cache, 1, stack);
    for step in &mut opts.cache_below {
        if step.archive.is_none() {
            step.archive = Some(Arc::new(Logic::snapshot(&step.dir)?));
        }
    }
    let Taken::LinkedBy(records) = std::mem::take(&mut opts.interfaces) else {
        return Err("the editor needs a trial with link records".into());
    };
    // A file URI names an absolute path. Keep the editor's spelling of symlinks:
    // the path serves as an identity, not a file for the compiler to open.
    for path in documents.paths.values_mut() {
        let absolute = std::path::absolute(&*path).map_err(|e| e.to_string())?;
        path.clear();
        for part in absolute.components() {
            if part == std::path::Component::ParentDir {
                path.pop();
            } else {
                path.push(part);
            }
        }
    }
    let layout = layout(&project);
    let mut modules = BTreeMap::new();
    for (index, library) in project.libraries.iter().enumerate() {
        for (name, file) in library.files() {
            if let Some(path) = documents.paths.get(&file.location_id) {
                let root = project.folders.len() + index;
                if modules.insert(path.clone(), (root, name)).is_some() {
                    return Err(format!("two modules at {}", path.display()));
                }
            }
        }
    }
    let (libraries, plugins) = take_libraries(&mut project)?;
    let hashed = project.hashed;
    // AnTT consumes a resolver per analysis. Share the actual plug-ins and interfaces, not
    // a session's mutable lookup tables, between documents with different import rights.
    let surface = Surface::under(opts)
        .with_link_records(records)
        .past_holes()
        .with_resolver(Box::new(move |path, _| {
            // Cargo resolves the package root, but a client can open it through a symlink.
            // Keep the original URI for replies; only the lookup needs the physical path.
            let (root, name) = modules
                .get(path)
                .or_else(|| modules.get(&path.canonicalize().ok()?))
                .ok_or_else(|| format!("{} isn't a proof file of this crate", path.display()))?;
            let found = resolve(layout.clone(), *root, &hashed, &libraries, plugins.clone(), |id| {
                documents.paths.get(&id).cloned()
            })?;
            Ok((name.clone(), Box::new(found)))
        }));
    let mut input = std::io::stdin().lock();
    let mut output = std::io::stdout().lock();
    match antt_lsp::run(&mut input, &mut output, &[&surface]) {
        Ok(true) => Ok(()),
        Ok(false) => Err("the editor left without shutdown".into()),
        Err(error) => Err(error.to_string()),
    }
}
