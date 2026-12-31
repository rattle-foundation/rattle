// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::fs`: long paths, names that Windows treats in its own way, read-only files, files that are open, the times of a
//! file, `read_dir`, `rename` and `copy`, and the `ErrorKind` of what fails.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

fn show<T: std::fmt::Debug>(what: &str, result: io::Result<T>) {
    match result {
        Ok(value) => println!("{what}: ok {value:?}"),
        // A name that Windows refuses is `InvalidInput` in Rattle: the page on Windows says so.
        Err(e) if e.kind() == io::ErrorKind::InvalidFilename => println!("{what}: InvalidInput"),
        Err(e) => println!("{what}: {:?}", e.kind()),
    }
}

fn names(folder: &str) -> io::Result<Vec<String>> {
    let mut list = Vec::new();
    for entry in fs::read_dir(folder)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        list.push(format!("{}{}", entry.file_name().to_string_lossy(), if kind.is_dir() { "/" } else { "" }));
    }
    // Not sorted: the order is the file system's, and both programs have to give it.
    Ok(list)
}

fn meta(path: impl AsRef<Path>) -> io::Result<String> {
    let m = fs::metadata(path)?;
    Ok(format!("file {} dir {} len {} readonly {}", m.is_file(), m.is_dir(), if m.is_file() { m.len() } else { 0 }, m.permissions().readonly()))
}

fn set_readonly(path: &str, readonly: bool) -> io::Result<()> {
    let mut permissions = fs::metadata(path)?.permissions();
    permissions.set_readonly(readonly);
    fs::set_permissions(path, permissions)
}

fn main() {
    println!("== names");
    for name in [
        "plain", "NUL", "nul", "NUL.txt", "nul.tar.gz", "CON", "con.x", "PRN", "AUX", "COM1", "COM10", "LPT9", "CONIN$",
        "dot.", "dots...", "blank ", "both . ", " lead", "a:b", "a*b", "a?b", "a\"b", "a<b", "a|b", "a\tb", "é ü", ".hidden", "~",
    ] {
        show(&format!("write {name:?}"), fs::write(name, "x"));
        // Reading the console or a port would wait for input.
        if !["CON", "con", "AUX", "COM"].iter().any(|d| name.starts_with(d)) {
            show(&format!("read {name:?}"), fs::read_to_string(name));
        }
        if !["NUL", "nul", "CON", "con", "AUX", "COM"].iter().any(|d| name.starts_with(d)) || name.contains(".t") {
            show(&format!("meta {name:?}"), meta(name));
        }
        show(&format!("exists {name:?}"), Path::new(name).try_exists());
    }
    show("here", names("."));
    for name in ["dot.", "dot", "blank ", "blank"] {
        show(&format!("remove {name:?}"), fs::remove_file(name));
    }
    for folder in ["d.", "e ", "NUL\\x"] {
        show(&format!("create_dir {folder:?}"), fs::create_dir(folder));
    }
    show("create_dir empty", fs::create_dir(""));
    show("write empty", fs::write("", "x"));
    let contents: [&[u8]; 2] = [b"a", b"bc"];
    for part in &contents {
        show("write &&[u8]", fs::write("parts", part));
    }
    for part in &["de", "f"] {
        show("write &&str", fs::write("parts", part));
    }
    for part in &[b"gh", b"ij"] {
        show("write &&[u8; 2]", fs::write("parts", part));
    }
    show("open empty", File::open("").map(|_| ()));
    show("write folder slash", fs::write("slash\\", "x"));
    show("write in absent", fs::write("absent\\x", "x"));
    show("write nul byte", fs::write("a\0b", "x"));

    println!("== long");
    let base = std::env::current_dir().unwrap();
    let mut deep = PathBuf::from("long");
    for n in 0..12 {
        deep.push(format!("component-number-{n:02}-of-a-long-path"));
    }
    show("create_dir_all", fs::create_dir_all(&deep));
    let file = deep.join("file.txt");
    show("write", fs::write(&file, "long"));
    show("read", fs::read_to_string(&file));
    show("meta", meta(&file));
    show("absolute write", fs::write(base.join(&deep).join("abs.txt"), "a"));
    show("list", names(deep.to_str().unwrap()));
    show("copy", fs::copy(&file, deep.join("copy.txt")));
    show("rename", fs::rename(deep.join("copy.txt"), deep.join("moved.txt")));
    show("canonicalize", fs::canonicalize(&file).map(|p| p.to_string_lossy().ends_with("file.txt")));
    show("forward slashes", fs::read_to_string(file.to_string_lossy().replace('\\', "/")));
    show("dots", fs::read_to_string(deep.join("..").join(deep.file_name().unwrap()).join("file.txt")));
    show("remove", fs::remove_file(&file));
    show("remove_dir nonempty", fs::remove_dir(&deep));
    show("remove_dir_all", fs::remove_dir_all("long"));
    let part = "p".repeat(255);
    show("part 255", fs::write(&part, "x"));
    show("part 256", fs::write("p".repeat(256), "x"));
    show("remove part", fs::remove_file(&part));

    println!("== readonly");
    show("write", fs::write("ro", "one"));
    show("set", set_readonly("ro", true));
    show("meta", meta("ro"));
    show("write again", fs::write("ro", "two"));
    show("open write", OpenOptions::new().write(true).open("ro").map(|_| ()));
    show("open append", OpenOptions::new().append(true).open("ro").map(|_| ()));
    show("open read", fs::read_to_string("ro"));
    show("copy from", fs::copy("ro", "ro-copy"));
    show("copy is", meta("ro-copy"));
    show("copy onto", fs::copy("plain", "ro"));
    show("set again", set_readonly("ro", true));
    show("rename away", fs::rename("ro", "ro2"));
    show("remove", fs::remove_file("ro2"));
    show("remove copy", fs::remove_file("ro-copy"));
    show("tree", fs::create_dir_all("tree\\in").and_then(|_| fs::write("tree\\in\\f", "x")).and_then(|_| set_readonly("tree\\in\\f", true)));
    show("remove_dir_all readonly inside", fs::remove_dir_all("tree"));
    show("tree left", Path::new("tree").try_exists());
    show("dir readonly", fs::create_dir("rd").and_then(|_| set_readonly("rd", true)));
    show("dir meta", meta("rd"));
    show("write in it", fs::write("rd\\f", "x"));
    show("remove in it", fs::remove_file("rd\\f"));

    println!("== open");
    fs::write("held", "0123456789").unwrap();
    {
        let mut held = File::open("held").unwrap();
        show("second read", fs::read_to_string("held"));
        show("write while read", fs::write("held", "abc"));
        show("rename while read", fs::rename("held", "held2"));
        show("remove while read", fs::remove_file("held2"));
        show("exists", Path::new("held2").try_exists());
        let mut text = String::new();
        show("still reads", held.read_to_string(&mut text).map(|_| text.clone()));
        show("name free", fs::write("held2", "new"));
        show("name now", fs::read_to_string("held2"));
    }
    {
        fs::create_dir("open-dir").unwrap();
        let writer = OpenOptions::new().write(true).create(true).truncate(true).open("open-dir\\f").unwrap();
        show("read written", fs::read("open-dir\\f"));
        show("remove dir holding an open file", fs::remove_dir_all("open-dir"));
        show("dir left", Path::new("open-dir").try_exists());
        show("rename open dir", fs::rename("open-dir", "open-dir2"));
        drop(writer);
    }
    {
        let mut a = OpenOptions::new().read(true).write(true).create(true).truncate(true).open("two").unwrap();
        let mut b = OpenOptions::new().append(true).open("two").unwrap();
        show("a writes", a.write_all(b"aaaa"));
        show("b appends", b.write_all(b"bb"));
        show("a writes on", a.write_all(b"cc"));
        show("seek", a.seek(SeekFrom::Start(0)));
        let mut text = String::new();
        show("a reads", a.read_to_string(&mut text).map(|_| text.clone()));
        show("set_len", a.set_len(2));
        show("b appends again", b.write_all(b"d"));
        show("read", fs::read_to_string("two"));
        show("set_len longer", a.set_len(5));
        show("read", fs::read("two"));
        show("len", a.metadata().map(|m| m.len()));
        show("sync", a.sync_all().and_then(|_| a.sync_data()).and_then(|_| a.flush()));
        show("seek end", a.seek(SeekFrom::End(-1)));
        show("seek before", a.seek(SeekFrom::Current(-100)));
        show("position", a.stream_position());
        show("seek past", a.seek(SeekFrom::Start(20)).and_then(|_| a.write_all(b"z")));
        show("read", fs::read("two"));
    }
    println!("== options");
    fs::write("o", "old").unwrap();
    show("create_new there", OpenOptions::new().write(true).create_new(true).open("o").map(|_| ()));
    show("create_new absent", OpenOptions::new().write(true).create_new(true).open("o2").map(|_| ()));
    show("create without write", OpenOptions::new().read(true).create(true).open("o3").map(|_| ()));
    show("truncate with append", OpenOptions::new().append(true).truncate(true).open("o").map(|_| ()));
    show("truncate without write", OpenOptions::new().read(true).truncate(true).open("o").map(|_| ()));
    show("no access", OpenOptions::new().open("o").map(|_| ()));
    show("open absent", File::open("absent").map(|_| ()));
    show("file as folder", File::open("o\\x").map(|_| ()));
    show("write on read", File::open("o").and_then(|mut f| f.write(b"x")).map(|_| ()).is_err().then_some(()).ok_or(io::Error::other("wrote")));
    show("create_new File", File::create_new("o").map(|_| ()));

    println!("== times");
    let before = SystemTime::now() - Duration::from_secs(5);
    fs::write("t", "1").unwrap();
    let m = fs::metadata("t").unwrap();
    let after = SystemTime::now() + Duration::from_secs(5);
    let near = |t: io::Result<SystemTime>| t.map(|t| t > before && t < after).map_err(|e| e.kind());
    println!("modified {:?} created {:?} accessed {:?}", near(m.modified()), near(m.created()), near(m.accessed()));
    std::thread::sleep(Duration::from_millis(50));
    fs::write("t", "22").unwrap();
    let n = fs::metadata("t").unwrap();
    println!("later {} created same {} since 2020 {}", n.modified().unwrap() > m.modified().unwrap(), n.created().unwrap() == m.created().unwrap(), n.modified().unwrap().duration_since(UNIX_EPOCH).unwrap().as_secs() > 1_577_000_000);
    println!("sub-second {}", [m.modified().unwrap(), n.modified().unwrap()].iter().any(|t| t.duration_since(UNIX_EPOCH).unwrap().subsec_nanos() != 0));
    let f = OpenOptions::new().write(true).open("t").unwrap();
    let old = UNIX_EPOCH + Duration::from_secs(1_000_000_000);
    show("set_modified", f.set_modified(old));
    show("is", fs::metadata("t").and_then(|m| m.modified()).map(|t| t == old));
    drop(f);
    show("copy keeps time", fs::copy("t", "t2").and_then(|_| fs::metadata("t2")).and_then(|m| m.modified()).map(|t| t == old));

    println!("== read_dir");
    fs::create_dir("order").unwrap();
    for name in ["b", "a", "C", "_x", "10", "9", "é", "Z z", ".dot", "aa", "A1"] {
        fs::write(format!("order\\{name}"), "").unwrap();
    }
    fs::create_dir("order\\m").unwrap();
    show("order", names("order"));
    show("trailing slash", names("order\\"));
    show("forward", names("order/"));
    show("absent", names("absent"));
    show("a file", names("o"));
    show("empty", names(""));
    show("star", names("order\\*"));
    show("empty folder", names("order\\m"));
    for entry in fs::read_dir("order").unwrap().take(2) {
        let entry = entry.unwrap();
        println!("path {:?} len {}", entry.path(), entry.metadata().unwrap().len());
    }
    for entry in fs::read_dir(".\\order/").unwrap().take(1) {
        println!("path {:?}", entry.unwrap().path());
    }

    println!("== rename and copy");
    fs::write("r1", "one").unwrap();
    fs::write("r2", "two").unwrap();
    show("over a file", fs::rename("r1", "r2"));
    show("is", fs::read_to_string("r2"));
    show("gone", Path::new("r1").try_exists());
    show("absent", fs::rename("r1", "r3"));
    show("onto itself", fs::rename("r2", "r2"));
    show("case only", fs::rename("r2", "R2"));
    show("listed", names(".").map(|l| l.into_iter().filter(|n| n.eq_ignore_ascii_case("r2")).collect::<Vec<_>>()));
    fs::create_dir("dir1").unwrap();
    fs::write("dir1\\f", "f").unwrap();
    show("folder", fs::rename("dir1", "dir2"));
    fs::create_dir("dir3").unwrap();
    show("folder over empty folder", fs::rename("dir2", "dir3"));
    fs::create_dir("dir4").unwrap();
    fs::write("dir4\\g", "g").unwrap();
    show("folder over full folder", fs::rename("dir4", "dir3"));
    show("folder into itself", fs::rename("dir4", "dir4\\in"));
    show("copy over", fs::copy("R2", "dir3\\f"));
    show("copy is", fs::read_to_string("dir3\\f"));
    show("copy folder", fs::copy("dir3", "dir5"));
    show("copy onto folder", fs::copy("R2", "dir3"));
    show("copy absent", fs::copy("absent", "c"));
    show("still", fs::read_to_string("R2"));
    show("copy large", fs::write("big", vec![7u8; 3_000_000]).and_then(|_| fs::copy("big", "big2")));
    show("hard_link", fs::hard_link("R2", "hard"));
    show("hard is", fs::read_to_string("hard"));
    show("hard_link there", fs::hard_link("R2", "hard"));

    println!("== dirs");
    show("create there", fs::create_dir("dir3"));
    show("create over file", fs::create_dir("R2"));
    show("create_dir_all there", fs::create_dir_all("dir3"));
    show("create_dir_all over file", fs::create_dir_all("R2\\x"));
    show("create_dir_all is file", fs::create_dir_all("R2"));
    show("create_dir_all dotted", fs::create_dir_all("n\\.\\o\\..\\p/q\\"));
    show("made", Path::new("n\\p\\q").try_exists());
    show("remove_dir a file", fs::remove_dir("R2"));
    show("remove_dir absent", fs::remove_dir("absent"));
    show("remove_dir_all absent", fs::remove_dir_all("absent"));
    show("remove_dir_all a file", fs::remove_dir_all("R2"));
    show("canonicalize absent", fs::canonicalize("absent").map(|_| ()));
}
