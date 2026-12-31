// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::fs` with paths over 260 characters in several forms, and with a second handle open on a file or folder.

use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

fn show<T: std::fmt::Debug>(what: &str, result: io::Result<T>) {
    match result {
        Ok(value) => println!("{what}: ok {value:?}"),
        Err(e) if e.kind() == io::ErrorKind::InvalidFilename => println!("{what}: InvalidInput"),
        Err(e) => println!("{what}: {:?}", e.kind()),
    }
}

/// A file that another handle does not share or has locked: a kind with no name in Rust, `ResourceBusy` or
/// `WouldBlock` in Rattle (the page on Windows).
fn shared<T: std::fmt::Debug>(what: &str, result: io::Result<T>) {
    match result {
        Ok(value) => println!("{what}: ok {value:?}"),
        Err(e) if e.kind() == io::ErrorKind::ResourceBusy || e.kind() == io::ErrorKind::WouldBlock || format!("{:?}", e.kind()) == "Uncategorized" => println!("{what}: busy"),
        Err(e) => println!("{what}: {:?}", e.kind()),
    }
}

fn names(folder: &Path) -> io::Result<Vec<String>> {
    let mut list = Vec::new();
    for entry in fs::read_dir(folder)? {
        list.push(entry?.file_name().to_string_lossy().into_owned());
    }
    Ok(list)
}

fn lock(what: &str, result: Result<(), TryLockError>) {
    match result {
        Ok(()) => println!("{what}: taken"),
        Err(TryLockError::WouldBlock) => println!("{what}: would block"),
        Err(TryLockError::Error(e)) => println!("{what}: {:?}", e.kind()),
    }
}

fn long() {
    println!("== long");
    let base = std::env::current_dir().unwrap();
    let part = "d".repeat(60);
    let relative: PathBuf = ["deep", &part, &part, &part, &part, &part].iter().collect();
    show("create_dir_all", fs::create_dir_all(&relative));
    let file = relative.join("f".repeat(100));
    show("write relative", fs::write(&file, "long"));
    let whole = base.join(&file);
    println!("length over 260 {}", whole.as_os_str().len() > 260);
    show("read absolute", fs::read_to_string(&whole));
    let verbatim = PathBuf::from(format!("\\\\?\\{}", whole.display()));
    show("read verbatim", fs::read_to_string(&verbatim));
    show("meta", fs::metadata(&file).map(|m| (m.len(), m.is_file())));
    show("symlink_meta", fs::symlink_metadata(&file).map(|m| m.len()));
    show("exists", file.try_exists());
    show("open", File::open(&file).and_then(|mut f| {
        let mut text = String::new();
        f.read_to_string(&mut text).map(|_| text)
    }));
    show("append", OpenOptions::new().append(true).open(&file).and_then(|mut f| f.write_all(b" more")));
    show("read", fs::read_to_string(&file));
    show("copy", fs::copy(&file, relative.join("copy")));
    show("rename", fs::rename(relative.join("copy"), relative.join("g".repeat(120))));
    show("hard_link", fs::hard_link(&file, relative.join("h".repeat(90))));
    show("list", names(&relative).map(|l| l.iter().map(|n| n.len()).collect::<Vec<_>>()));
    show("canonicalize", fs::canonicalize(&file).map(|p| p.as_os_str().len() > 260));
    show("remove_file", fs::remove_file(relative.join("g".repeat(120))));
    show("set readonly", fs::metadata(&file).and_then(|m| {
        let mut p = m.permissions();
        p.set_readonly(true);
        fs::set_permissions(&file, p)
    }));
    show("readonly", fs::metadata(&file).map(|m| m.permissions().readonly()));
    show("remove_dir nonempty", fs::remove_dir(&relative));
    show("set_current_dir", std::env::set_current_dir("deep"));
    show("relative from below", fs::read_to_string(Path::new(&part).join(&part).join(&part).join(&part).join(&part).join("f".repeat(100))));
    show("back", std::env::set_current_dir(&base));
    show("remove_dir_all", fs::remove_dir_all("deep"));
    println!("left {}", Path::new("deep").exists());
    let name = "n".repeat(255);
    show("name 255 in deep", fs::create_dir_all(&relative).and_then(|_| fs::write(relative.join(&name), "x")));
    show("remove", fs::remove_dir_all("deep"));
}

fn second_handle() {
    println!("== second handle");
    fs::write("s", "0123456789").unwrap();
    let mut a = OpenOptions::new().read(true).write(true).open("s").unwrap();
    let mut b = a.try_clone().unwrap();
    let mut two = [0u8; 2];
    a.read_exact(&mut two).unwrap();
    println!("clone shares position {:?} {:?}", two, b.stream_position().unwrap());
    b.write_all(b"ab").unwrap();
    println!("a now {}", a.stream_position().unwrap());
    let mut other = File::open("s").unwrap();
    let mut text = String::new();
    other.read_to_string(&mut text).unwrap();
    println!("second reader {text}");
    show("write while open", fs::write("s", "new"));
    other.seek(SeekFrom::Start(0)).unwrap();
    text.clear();
    other.read_to_string(&mut text).unwrap();
    println!("second reader sees {text}");
    show("rename while open", fs::rename("s", "s2"));
    show("old gone", Path::new("s").try_exists());
    show("write after rename", a.write_all(b"Z"));
    show("read renamed", fs::read_to_string("s2"));
    show("remove while open", fs::remove_file("s2"));
    show("gone", Path::new("s2").try_exists());
    show("new file same name", fs::write("s2", "fresh"));
    show("old handle len", a.metadata().map(|m| m.len()));
    show("old handle write", a.write_all(b"!"));
    show("new file", fs::read_to_string("s2"));
    drop((a, b, other));

    println!("== locks");
    fs::write("l", "data").unwrap();
    let a = File::options().read(true).write(true).open("l").unwrap();
    let b = File::options().read(true).write(true).open("l").unwrap();
    lock("a exclusive", a.try_lock());
    lock("b exclusive", b.try_lock());
    lock("b shared", b.try_lock_shared());
    shared("read locked", fs::read_to_string("l"));
    shared("write locked", fs::write("l", "x"));
    show("unlock a", a.unlock());
    lock("b shared", b.try_lock_shared());
    lock("a shared", a.try_lock_shared());
    lock("a exclusive over two shared", a.try_lock());
    show("unlock", a.unlock().and_then(|_| b.unlock()));
    show("lock", a.lock());
    let waiter = std::thread::spawn(move || {
        b.lock().unwrap();
        b.unlock().unwrap();
        "waiter got it"
    });
    std::thread::sleep(std::time::Duration::from_millis(50));
    show("unlock", a.unlock());
    println!("{}", waiter.join().unwrap());
    lock("closed releases", File::open("l").unwrap().try_lock_shared());

    println!("== folders");
    fs::create_dir_all("dir/sub").unwrap();
    fs::write("dir/sub/f", "x").unwrap();
    let held = File::open("dir/sub/f").unwrap();
    show("rename parent of open file", fs::rename("dir", "dir2"));
    drop(held);
    show("rename after", fs::rename(if Path::new("dir").exists() { "dir" } else { "dir2" }, "dir3"));
    let mut list = fs::read_dir("dir3").unwrap();
    show("remove while listing", fs::remove_dir_all("dir3/sub"));
    println!("next {:?}", list.next().map(|e| e.map(|e| e.file_name()).map_err(|e| e.kind())));
    drop(list);
    let entries = fs::read_dir(".").unwrap();
    show("remove the listed folder's child", fs::remove_dir("dir3"));
    drop(entries);
}

fn main() {
    long();
    second_handle();
}
