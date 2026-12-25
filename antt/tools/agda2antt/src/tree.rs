// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! The tree of modules of a generated library (docs/packaging.md §1). In antt a file under 'src' is
//! a module because a line 'mod B' or 'pub mod B' in its parent's header says so: 'src/A/B.antt' is
//! declared in 'src/A.antt', and 'src/A.antt' in the library's root module, 'src/Lib.antt'. A
//! 'mod' line with no file is refused, and so is a file that no 'mod' line names.
//!
//! Agda has no such lines, and which modules the tree holds changes with every run (and with
//! every round of 'prune'). So the lines are a function of the files that are there: [`lay`]
//! writes them anew, for the generated modules and the hand-written ones alike. Each is 'pub', but for a
//! child from which its parent passes names on (emit/modules.rs).

use crate::antt_library::Import;
use crate::residue::passed_on;
use cap_fs_ext::{DirExt, FollowSymlinks, OpenOptionsFollowExt};
use cap_std::fs::{Dir, OpenOptions};
use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsStr;
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};

/// The file name, without its ending, of a library's root module.
pub const ROOT: &str = "Lib";

/// The child that a 'mod' line declares.
fn mod_line(line: &str) -> Option<&str> {
    let child = line
        .strip_prefix("pub ")
        .unwrap_or(line)
        .strip_prefix("mod ")?;
    (!child.is_empty() && !child.contains(' ')).then_some(child)
}

/// `text` without the license lines at its top, which end at a blank line.
pub fn below_the_license(text: &str) -> &str {
    match text.starts_with("-- Copyright ") || text.starts_with("-- Modified by ") {
        true => text.split_once("\n\n").map_or(text, |it| it.1),
        false => text,
    }
}

/// Whether a file's text, below its license lines, says nothing but which children it has: such a file is [`lay`]'s own, made
/// because a module below it wants a parent. (An empty text is none: it was not made here.)
pub fn only_mod_lines(text: &str) -> bool {
    let lines = below_the_license(text).lines();
    let mut lines = lines.filter(|l| !l.trim().is_empty()).peekable();
    lines.peek().is_some() && lines.all(|l| mod_line(l).is_some())
}

/// Open the caller's project directory, then open the source directory without following a link.
pub fn open_output(src: &Path, create: bool) -> io::Result<Dir> {
    let (Some(parent), Some(name)) = (src.parent(), src.file_name()) else {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "expected an output directory",
        ));
    };
    let parent = if parent.as_os_str().is_empty() {
        Path::new(".")
    } else {
        parent
    };
    let project = Dir::open_ambient_dir(parent, cap_std::ambient_authority())?;
    open_dir(&project, name, create)
}

fn open_dir(dir: &Dir, name: &OsStr, create: bool) -> io::Result<Dir> {
    match dir.open_dir_nofollow(name) {
        Err(e) if create && e.kind() == io::ErrorKind::NotFound => {
            match dir.create_dir(name) {
                Ok(()) => (),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
                Err(e) => return Err(e),
            }
            dir.open_dir_nofollow(name)
        }
        result => result,
    }
}

/// Resolve one component at a time: no-follow on a multi-component open only protects its leaf.
fn file_parent<'p>(root: &Dir, path: &'p Path, create: bool) -> io::Result<(Dir, &'p OsStr)> {
    let invalid = || {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "expected a relative module path",
        )
    };
    let mut components = path.components();
    let Some(Component::Normal(file)) = components.next_back() else {
        return Err(invalid());
    };
    if !components
        .clone()
        .all(|c| matches!(c, Component::Normal(_)))
    {
        return Err(invalid());
    }
    let mut dir = root.try_clone()?;
    for component in components {
        dir = open_dir(&dir, component.as_os_str(), create)?;
    }
    Ok((dir, file))
}

pub fn write(root: &Dir, path: &Path, text: &str, create_dirs: bool) -> io::Result<()> {
    let (dir, name) = file_parent(root, path, create_dirs)?;
    dir.open_with(
        name,
        OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .follow(FollowSymlinks::No),
    )?
    .write_all(text.as_bytes())
}

fn files_under(dir: &Dir, prefix: &Path, out: &mut Vec<PathBuf>) -> io::Result<()> {
    for entry in dir.entries()? {
        let entry = entry?;
        let name = entry.file_name();
        let path = prefix.join(&name);
        let kind = entry.file_type()?;
        if kind.is_symlink() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                format!("symbolic link in output tree: {}", path.display()),
            ));
        }
        if kind.is_dir() {
            files_under(&dir.open_dir_nofollow(name)?, &path, out)?;
        } else if kind.is_file() && path.extension().is_some_and(|x| x == "antt") {
            out.push(path);
        }
    }
    Ok(())
}

/// 'text' with 'children' as its 'mod' lines, in place of whatever 'mod' lines it had: after the
/// last 'use' or 'from' line of its header; where it has none, above its first declaration and below the
/// comments that lead it, with a blank line after them.
fn with_children(module: &str, text: &str, children: &BTreeSet<String>) -> String {
    // (a 'mod' line that goes on below is the file's own, or begins a block)
    let below = text.lines().skip(1).chain([""]);
    let mut lines: Vec<&str> = (text.lines().zip(below))
        .filter(|(l, below)| mod_line(l).is_none() || below.starts_with(' '))
        .map(|(l, _)| l)
        .collect();
    if children.is_empty() {
        return lines.join("\n") + "\n";
    }
    let passes_on = |child: &str| {
        let below = format!(".{module}.{child}.");
        (lines.iter().filter_map(|l| passed_on(l))).any(|it| match it {
            Import::Module(path, _) => path.contains(&below),
            _ => format!("{}.", it.path()).contains(&below),
        })
    };
    let mark = |child: &str| if passes_on(child) { "" } else { "pub " };
    let mods: Vec<String> = (children.iter())
        .map(|c| format!("{}mod {c}", mark(c)))
        .collect();
    let is_use = |l: &str| {
        let l = l.strip_prefix("unfoldable ").unwrap_or(l);
        Import::read(l.strip_prefix("pub ").unwrap_or(l)).is_some()
    };
    let at = match lines.iter().rposition(|l| is_use(l)) {
        // (a list may run over several lines, which are indented, or end in its closing brace)
        Some(last) => {
            let opened = |l: &str| l.matches('{').count() as i64 - l.matches('}').count() as i64;
            let (mut end, mut depth) = (last, opened(lines[last]));
            while end + 1 < lines.len() && (depth > 0 || lines[end + 1].starts_with(' ')) {
                end += 1;
                depth += opened(lines[end]);
            }
            end + 1
        }
        None => {
            let first = |l: &&str| !l.trim().is_empty() && !l.starts_with("--");
            let at = lines.iter().position(first).unwrap_or(lines.len());
            if at < lines.len() {
                lines.insert(at, "");
            }
            at
        }
    };
    let mut out: Vec<&str> = lines[..at].to_vec();
    out.extend(mods.iter().map(String::as_str));
    out.extend(&lines[at..]);
    out.join("\n") + "\n"
}

/// Write the 'mod' lines of the library under 'src' anew from the files that are there. A file that held nothing
/// else goes first, so that none outlives its last child; then each module's parents are made
/// where they are missing, up to the root, and every file gets exactly the lines of the
/// children that it has.
pub fn lay(src: &Path) -> Result<(), Box<dyn std::error::Error>> {
    lay_open(&open_output(src, false)?, src)
}

pub fn lay_open(root: &Dir, src: &Path) -> Result<(), Box<dyn std::error::Error>> {
    let mut files = Vec::new();
    files_under(root, Path::new(""), &mut files)?;
    files.sort();
    // the modules that say something of their own, by name ("A.B"), with their texts
    let mut modules: BTreeMap<String, (PathBuf, String)> = BTreeMap::new();
    // (a file that is made again keeps its license lines)
    let mut licenses: BTreeMap<PathBuf, String> = BTreeMap::new();
    for p in files {
        let (dir, name) = file_parent(root, &p, false)?;
        let mut text = String::new();
        dir.open_with(
            name,
            OpenOptions::new().read(true).follow(FollowSymlinks::No),
        )?
        .read_to_string(&mut text)?;
        if only_mod_lines(&text) {
            dir.remove_file(name)?;
            let license = &text[..text.len() - below_the_license(&text).len()];
            licenses.insert(p, license.to_string());
            continue;
        }
        let rel = p.with_extension("");
        let parts: Vec<String> = (rel.components())
            .map(|c| c.as_os_str().to_string_lossy().into_owned())
            .collect();
        modules.insert(parts.join("."), (p, text));
    }
    if modules.contains_key(ROOT) {
        return Err(format!(
            "{}: a module named '{ROOT}' stands where the library's root module goes",
            src.join(ROOT).with_extension("antt").display()
        )
        .into());
    }
    // by parent (the root: ROOT), its children
    let mut children: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for module in modules.keys() {
        let mut m = module.as_str();
        loop {
            let (parent, child) = m.rsplit_once('.').unwrap_or((ROOT, m));
            children
                .entry(parent.to_string())
                .or_default()
                .insert(child.to_string());
            if parent == ROOT {
                break;
            }
            m = parent;
        }
    }
    let none = BTreeSet::new();
    for (module, (path, text)) in &modules {
        let fitted = with_children(module, text, children.get(module).unwrap_or(&none));
        if fitted != *text {
            write(root, path, &fitted, false)?;
        }
    }
    for (parent, its) in &children {
        if !modules.contains_key(parent) {
            let path = PathBuf::from(parent.replace('.', "/")).with_extension("antt");
            let license = licenses.remove(&path).unwrap_or_default();
            write(
                root,
                &path,
                &(license + &with_children(parent, "", its)),
                false,
            )?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(unix)]
    #[test]
    fn output_operations_refuse_symlinks() {
        use std::os::unix::fs::symlink;

        let project = std::env::temp_dir().join(format!("agda2antt-output-{}", std::process::id()));
        std::fs::create_dir(&project).unwrap();
        let src = project.join("src");
        let dir = open_output(&src, true).unwrap();
        write(
            &dir,
            Path::new("Real/Module.antt"),
            "pub value : Type\n",
            true,
        )
        .unwrap();
        lay_open(&dir, &src).unwrap();
        let original = std::fs::read_to_string(src.join("Real/Module.antt")).unwrap();

        symlink("src", project.join("linked-root")).unwrap();
        assert!(open_output(&project.join("linked-root"), true).is_err());
        symlink("Real", src.join("Alias")).unwrap();
        assert!(write(&dir, Path::new("Alias/Module.antt"), "", true).is_err());
        assert!(
            lay_open(&dir, &src)
                .unwrap_err()
                .to_string()
                .contains("Alias")
        );
        std::fs::remove_file(src.join("Alias")).unwrap();

        symlink("missing.antt", src.join("Leaf.antt")).unwrap();
        assert!(write(&dir, Path::new("Leaf.antt"), "", true).is_err());
        assert!(
            lay_open(&dir, &src)
                .unwrap_err()
                .to_string()
                .contains("Leaf.antt")
        );
        assert!(!src.join("missing.antt").exists());
        assert_eq!(
            std::fs::read_to_string(src.join("Real/Module.antt")).unwrap(),
            original
        );
        std::fs::remove_dir_all(project).unwrap();
    }

    fn set(names: &[&str]) -> BTreeSet<String> {
        names.iter().map(|n| n.to_string()).collect()
    }

    #[test]
    fn the_lines_stand_after_the_last_use_line_or_above_the_first_declaration() {
        let both = set(&["B", "A"]);
        let with_children = |text: &str, children| with_children("M", text, children);
        assert_eq!(with_children("", &both), "pub mod A\npub mod B\n");
        assert_eq!(
            with_children("unfoldable pub use l.M.A.*\n", &both),
            "unfoldable pub use l.M.A.*\nmod A\npub mod B\n"
        );
        assert_eq!(
            with_children(
                "-- M\n\nuse X.{a}\nuse Y.{\n  b,\n}\n\npub f : T\nf = a\n",
                &both
            ),
            "-- M\n\nuse X.{a}\nuse Y.{\n  b,\n}\npub mod A\npub mod B\n\npub f : T\nf = a\n"
        );
        assert_eq!(
            with_children(
                "mod M\n  where\npub from l.M.A use\n  a\n\nfrom : T\n",
                &both
            ),
            "mod M\n  where\npub from l.M.A use\n  a\nmod A\npub mod B\n\nfrom : T\n"
        );
        assert_eq!(
            with_children("-- M\n\npub f : T\nf = a\n", &both),
            "-- M\n\npub mod A\npub mod B\n\npub f : T\nf = a\n"
        );
        // the lines that were there go: written again it is the same text, and with no child none is left
        let once = with_children("use X.{a}\n\npub f : T\n", &both);
        assert_eq!(with_children(&once, &both), once);
        assert_eq!(with_children(&once, &set(&[])), "use X.{a}\n\npub f : T\n");
    }

    #[test]
    fn the_tree_follows_the_files() {
        let dir = std::env::temp_dir().join(format!("agda2antt-tree-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let write = |at: &str, text: &str| {
            let p = dir.join(at);
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(p, text).unwrap();
        };
        let read = |at: &str| std::fs::read_to_string(dir.join(at)).ok();
        write("A/B/C.antt", "pub c : T\n");
        write("A/B.antt", "use X.{a}\n\npub b : T\n");
        write("D.antt", "pub d : T\n");
        lay(&dir).unwrap();
        assert_eq!(read("Lib.antt").as_deref(), Some("pub mod A\npub mod D\n"));
        assert_eq!(read("A.antt").as_deref(), Some("pub mod B\n"));
        assert_eq!(
            read("A/B.antt").as_deref(),
            Some("use X.{a}\npub mod C\n\npub b : T\n")
        );
        // a module goes: its line goes, and the parent that was made for it alone
        std::fs::remove_file(dir.join("A/B/C.antt")).unwrap();
        std::fs::remove_file(dir.join("A/B.antt")).unwrap();
        lay(&dir).unwrap();
        assert_eq!(read("Lib.antt").as_deref(), Some("pub mod D\n"));
        assert_eq!(read("A.antt"), None);
        write("Lib.antt", "-- Copyright X\n\npub mod A\n");
        lay(&dir).unwrap();
        let kept = "-- Copyright X\n\npub mod D\n";
        assert_eq!(read("Lib.antt").as_deref(), Some(kept));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
