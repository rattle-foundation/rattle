// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::path` over generated paths in Windows' forms.

use std::path::{Component, Path, PathBuf, Prefix};

const PREFIXES: [&str; 22] = [
    "", "C:", "C:\\", "c:/", "\\", "/", "\\\\server\\share", "\\\\server\\share\\", "//server/share/",
    "\\\\?\\C:", "\\\\?\\C:\\", "\\\\?\\UNC\\server\\share\\", "\\\\?\\pipe\\", "\\\\.\\COM1", "\\\\.\\", "\\\\?\\",
    "\\\\", "\\\\server", "1:\\", "é:\\", "\\/server\\share", "//?/C:/",
];
const TAILS: [&str; 24] = [
    "", "a", "a\\b", "a/b", "a\\\\b", ".", "..", ".\\a", "..\\a", "a\\.\\b", "a\\..\\b", "a\\", "a/", "a\\.", "a\\..",
    "x.txt", ".hidden", "a.tar.gz", "a.", "..a", "a b.c d", "é\\ü.ß", "con", "a:b",
];
/// More for `absolute` alone, among them a drive's own working directory and `a:b` behind one.
const ABSOLUTE: [&str; 44] = [
    "C:\\a\\b",
    "C:/a/b",
    "c:\\a\\.\\b\\..\\c",
    "C:\\a\\..\\..\\..",
    "C:\\\\a\\\\b",
    "C:\\",
    "C:\\a\\b\\\\",
    "C:\\a/b\\c",
    "\\\\server\\share\\x",
    "\\\\server\\share\\a\\..\\b",
    "\\\\server\\share",
    "//server/share/x/",
    "\\\\?\\C:\\a\\.\\b\\..\\c",
    "\\\\?\\C:\\a/b",
    "\\\\?\\UNC\\s\\h\\x\\..",
    "\\\\.\\COM42",
    "\\\\.\\foo\\..\\bar",
    "C:\\Program Files\\x",
    "a",
    "x\\..\\a",
    ".\\a\\.",
    "\\x",
    "\\x\\..\\..",
    "C:x",
    "c:x",
    "C:",
    "c:",
    "Z:x",
    "Z:",
    "..\\..",
    "..",
    "C:..\\x",
    "C:x\\y\\",
    "a/b/",
    ".",
    "\\\\?\\x",
    "\\a b\\c",
    "D:a:b",
    "C:a:b",
    "D:a:\\b",
    "Z:a:b\\c",
    "C:C:\\x",
    "C:.\\a:b",
    "D:/a:b",
];
const OTHERS: [&str; 12] = ["", "z", ".", "..", "C:q", "D:q", "\\y", "/y", "\\\\s\\h\\z", "C:\\y", "\\\\?\\D:\\y", "a\\b.c"];

fn prefix_name(prefix: Prefix) -> String {
    format!("{prefix:?}")
}

fn parts(path: &Path) -> String {
    let mut text = String::new();
    for component in path.components() {
        text.push_str(&match component {
            Component::Prefix(p) => format!("P({} {:?})", prefix_name(p.kind()), p.as_os_str()),
            Component::RootDir => "R".to_string(),
            Component::CurDir => ".".to_string(),
            Component::ParentDir => "..".to_string(),
            Component::Normal(name) => format!("N{name:?}"),
        });
        text.push(' ');
    }
    text
}

/// `std::path::absolute`, with the working directory written as `CWD`: each run has a folder of its own.
fn absolute_of(path: &Path) -> String {
    let cwd = format!("{:?}", std::env::current_dir().unwrap());
    format!("{:?}", std::path::absolute(path).map(|p| format!("{p:?}").replace(cwd.trim_matches('"'), "CWD")).map_err(|e| e.kind()))
}

fn main() {
    let mut all = Vec::new();
    for prefix in PREFIXES {
        for tail in TAILS {
            all.push(format!("{prefix}{tail}"));
        }
    }
    for (n, text) in all.iter().enumerate() {
        let path = Path::new(text);
        println!("== {n} {text:?}");
        println!("components {}", parts(path));
        println!("back {}", path.components().rev().map(|c| format!("{:?}", c.as_os_str())).collect::<Vec<_>>().join(" "));
        println!("parent {:?} name {:?} stem {:?} ext {:?}", path.parent(), path.file_name(), path.file_stem(), path.extension());
        println!("absolute {} relative {} root {}", path.is_absolute(), path.is_relative(), path.has_root());
        println!("display {} debug {:?}", path.display(), path);
        println!("ancestors {:?}", path.ancestors().collect::<Vec<_>>());
        println!("with {:?} {:?} {:?} {:?}", path.with_extension("e"), path.with_extension(""), path.with_file_name("f"), path.with_file_name(""));
        for other in OTHERS {
            let mut pushed = PathBuf::from(text);
            pushed.push(other);
            println!("join {other:?} {:?} starts {} ends {} strip {:?}", pushed, path.starts_with(other), path.ends_with(other), path.strip_prefix(other).ok());
        }
        let mut popped = PathBuf::from(text);
        let did = popped.pop();
        println!("pop {did} {popped:?}");
        let mut set = PathBuf::from(text);
        let did = set.set_extension("qq");
        println!("set_extension {did} {set:?}");
        let mut set = PathBuf::from(text);
        set.set_file_name("n.m");
        println!("set_file_name {set:?}");
        let collected: PathBuf = path.components().collect();
        println!("collected {collected:?} equal {}", collected == path);
        let next = Path::new(&all[(n + 1) % all.len()]);
        let same_tail = Path::new(&all[(n + 24) % all.len()]);
        println!("eq {} cmp {:?} eq2 {} cmp2 {:?}", path == next, path.cmp(next), path == same_tail, path.cmp(same_tail));
        println!("absolute_of {}", absolute_of(path));
    }
    for (n, text) in ABSOLUTE.iter().enumerate() {
        println!("== absolute {n} {text:?} {}", absolute_of(Path::new(text)));
    }
}
