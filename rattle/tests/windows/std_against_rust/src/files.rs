// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::fs`: the times of a file, a large folder and one that changes while it is read, a rename over an open file,
//! permissions, locks, holes, and a file over 4 GiB.

use std::fmt::Debug;
use std::fs::{self, File, FileTimes, OpenOptions, TryLockError};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::Path;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

fn show<T: Debug>(what: &str, result: io::Result<T>) {
    match result {
        Ok(value) => println!("{what}: ok {value:?}"),
        Err(e) => println!("{what}: {:?}", e.kind()),
    }
}

fn since(time: io::Result<SystemTime>) -> Option<u64> {
    time.ok().map(|t| t.duration_since(UNIX_EPOCH).unwrap().as_secs())
}

fn near_now(time: io::Result<SystemTime>) -> String {
    match time {
        Ok(t) => {
            let off = match SystemTime::now().duration_since(t) {
                Ok(d) => d,
                Err(e) => e.duration(),
            };
            format!("near {}", off < Duration::from_secs(60))
        }
        Err(e) => format!("{:?}", e.kind()),
    }
}

fn times() {
    println!("== times");
    fs::write("t", "x").unwrap();
    let m = fs::metadata("t").unwrap();
    println!("modified {} accessed {} created {}", near_now(m.modified()), near_now(m.accessed()), near_now(m.created()));
    let before = m.modified().unwrap();
    std::thread::sleep(Duration::from_millis(1100));
    OpenOptions::new().append(true).open("t").unwrap().write_all(b"y").unwrap();
    let after = fs::metadata("t").unwrap().modified().unwrap();
    println!("later {} {}", after > before, after.duration_since(before).unwrap() >= Duration::from_secs(1));
    let file = OpenOptions::new().write(true).open("t").unwrap();
    let then = UNIX_EPOCH + Duration::new(1_000_000_000, 500_000_000);
    show("set_modified", file.set_modified(then));
    let got = fs::metadata("t").unwrap().modified().unwrap();
    println!("kept {}", got.duration_since(UNIX_EPOCH).unwrap().as_millis());
    let other = UNIX_EPOCH + Duration::from_secs(1_200_000_000);
    show("set_times", file.set_times(FileTimes::new().set_accessed(other).set_modified(then)));
    let m = fs::metadata("t").unwrap();
    println!("{:?} {:?}", since(m.accessed()), since(m.modified()));
    let read_only = File::open("t").unwrap();
    // (Windows: the rows of the page on Windows about what `std` answers otherwise)
    if !cfg!(windows) {
        show("set_modified read only handle", read_only.set_modified(other));
    }
    show("copy", fs::copy("t", "t2"));
    println!("copy {}", near_now(fs::metadata("t2").unwrap().modified()));
    fs::create_dir("d").unwrap();
    let d = fs::metadata("d").unwrap();
    println!("folder {} {} {}", d.is_dir(), near_now(d.modified()), d.file_type().is_file());
}

fn names(folder: &str) -> Vec<String> {
    let mut all: Vec<String> = fs::read_dir(folder).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
    all.sort();
    all
}

fn folders() {
    println!("== folders");
    fs::create_dir("big").unwrap();
    for n in 0..5000 {
        fs::write(format!("big/{n:05}"), [b'x']).unwrap();
    }
    let all = names("big");
    println!("{} {} {}", all.len(), all[0], all[4999]);
    let total: u64 = fs::read_dir("big").unwrap().map(|e| e.unwrap().metadata().unwrap().len()).sum();
    println!("bytes {total}");
    let mut seen = 0;
    for entry in fs::read_dir("big").unwrap() {
        let entry = entry.unwrap();
        fs::remove_file(entry.path()).unwrap();
        seen += 1;
    }
    println!("removed while listing {seen}, left {}", names("big").len());
    for n in 0..200 {
        fs::write(format!("big/{n:05}"), "").unwrap();
    }
    let mut kept = 0;
    let mut steps = 0;
    for entry in fs::read_dir("big").unwrap() {
        let name = entry.unwrap().file_name().into_string().unwrap();
        if name.len() == 5 && !name.starts_with("new") {
            kept += 1;
        }
        if steps < 50 {
            fs::write(format!("big/new-{steps}"), "").unwrap();
        }
        steps += 1;
    }
    println!("old entries each once {}", kept);
    show("remove the folder being read", {
        let reading = fs::read_dir("big").unwrap();
        let result = fs::remove_dir_all("big");
        drop(reading);
        result
    });
    println!("gone {}", !Path::new("big").exists());
    show("read_dir absent", fs::read_dir("absent").map(|_| ()));
    fs::write("plain", "").unwrap();
    show("read_dir a file", fs::read_dir("plain").map(|_| ()));
}

fn over_open() {
    println!("== rename over an open file");
    fs::write("old", "old text").unwrap();
    fs::write("new", "new text").unwrap();
    let mut held = File::open("old").unwrap();
    show("rename", fs::rename("new", "old"));
    let mut text = String::new();
    held.read_to_string(&mut text).unwrap();
    println!("held {text:?} path {:?}", fs::read_to_string("old").unwrap());
    fs::write("a", "a").unwrap();
    fs::create_dir("folder").unwrap();
    if cfg!(windows) {
        println!("file over folder fails {}", fs::rename("a", "folder").is_err());
    } else {
        show("file over folder", fs::rename("a", "folder"));
        show("folder over file", fs::rename("folder", "a"));
        fs::create_dir("folder2").unwrap();
        println!("folder over empty folder {}", fs::rename("folder", "folder2").is_ok());
    }
    show("same name", fs::rename("a", "a"));
    show("absent", fs::rename("absent", "a"));
}

fn permissions() {
    println!("== permissions");
    fs::write("p", "p").unwrap();
    let mut perms = fs::metadata("p").unwrap().permissions();
    println!("readonly {}", perms.readonly());
    perms.set_readonly(true);
    show("set", fs::set_permissions("p", perms.clone()));
    println!("readonly {}", fs::metadata("p").unwrap().permissions().readonly());
    show("open to write", OpenOptions::new().write(true).open("p").map(|_| ()));
    show("open to append", OpenOptions::new().append(true).open("p").map(|_| ()));
    show("read", fs::read_to_string("p"));
    show("rename", fs::rename("p", "p2"));
    fs::write("q", "q").unwrap();
    if !cfg!(windows) {
        show("rename over readonly", fs::rename("q", "p2"));
    }
    fs::write("r", "r").unwrap();
    let mut perms = fs::metadata("r").unwrap().permissions();
    perms.set_readonly(true);
    File::open("r").unwrap().set_permissions(perms.clone()).ok();
    if !cfg!(windows) {
        println!("by handle {}", fs::metadata("r").unwrap().permissions().readonly());
    }
    perms.set_readonly(false);
    show("unset", fs::set_permissions("r", perms));
    show("write", fs::write("r", "again"));
}

fn lock(what: &str, result: Result<(), TryLockError>) {
    match result {
        Ok(()) => println!("{what}: taken"),
        Err(TryLockError::WouldBlock) => println!("{what}: would block"),
        Err(TryLockError::Error(e)) => println!("{what}: {:?}", e.kind()),
    }
}

fn locks() {
    println!("== locks");
    fs::write("l", "data").unwrap();
    let open = || File::options().read(true).write(true).open("l").unwrap();
    let a = open();
    let b = open();
    let c = open();
    show("shared a", a.lock_shared());
    show("shared b", b.lock_shared());
    lock("exclusive c", c.try_lock());
    show("unlock a", a.unlock());
    lock("exclusive c", c.try_lock());
    drop(b);
    lock("exclusive c after b closed", c.try_lock());
    lock("shared a", a.try_lock_shared());
    show("unlock c", c.unlock());
    lock("shared a", a.try_lock_shared());
    show("unlock a", a.unlock());
    let clone = a.try_clone().unwrap();
    show("lock a", a.lock());
    lock("clone holds it too", clone.try_lock_shared());
    drop(a);
    lock("other after one handle closed", c.try_lock());
    drop(clone);
    lock("other after both closed", c.try_lock());
    show("unlock", c.unlock());
    let waiter = open();
    c.lock().unwrap();
    let thread = std::thread::spawn(move || {
        waiter.lock_shared().unwrap();
        waiter.unlock().unwrap();
        "got it"
    });
    std::thread::sleep(Duration::from_millis(50));
    println!("still waiting {}", !thread.is_finished());
    c.unlock().unwrap();
    println!("{}", thread.join().unwrap());
}

fn holes() {
    println!("== holes");
    let mut f = File::options().read(true).write(true).create(true).truncate(true).open("h").unwrap();
    show("seek past", f.seek(SeekFrom::Start(100_000)));
    println!("len {}", f.metadata().unwrap().len());
    show("read there", f.read(&mut [0u8; 4]));
    f.write_all(b"end").unwrap();
    println!("len {}", f.metadata().unwrap().len());
    f.seek(SeekFrom::Start(50_000)).unwrap();
    let mut four = [9u8; 4];
    f.read_exact(&mut four).unwrap();
    println!("hole {four:?}");
    show("set_len less", f.set_len(10));
    println!("position {} len {}", f.stream_position().unwrap(), f.metadata().unwrap().len());
    show("set_len more", f.set_len(20));
    f.rewind().unwrap();
    let mut all = Vec::new();
    f.read_to_end(&mut all).unwrap();
    println!("{all:?}");
    show("seek before start", f.seek(SeekFrom::Current(-100)));
    show("seek end minus", f.seek(SeekFrom::End(-5)));
    show("seek_relative", f.seek_relative(2).and_then(|_| f.stream_position()));

    let far = (4u64 << 30) + 5;
    show("set_len over 4 GiB", f.set_len(far + 3));
    show("seek", f.seek(SeekFrom::Start(far)));
    show("write", f.write_all(b"XYZ"));
    println!("len {}", fs::metadata("h").unwrap().len());
    show("seek", f.seek(SeekFrom::Start(far - 2)));
    let mut five = [0u8; 5];
    show("read", f.read_exact(&mut five).map(|_| five));
    show("end", f.seek(SeekFrom::End(0)));
    drop(f);
    show("remove", fs::remove_file("h"));
}

fn long() {
    println!("== long paths");
    let part = "p".repeat(100);
    let folder = format!("{part}/{part}/{part}");
    show("create_dir_all", fs::create_dir_all(&folder));
    let file = format!("{folder}/file");
    show("write", fs::write(&file, "long"));
    show("times", File::options().write(true).open(&file).and_then(|f| f.set_modified(UNIX_EPOCH + Duration::from_secs(5))));
    println!("{:?}", since(fs::metadata(&file).unwrap().modified()));
    show("rename", fs::rename(&file, format!("{folder}/{part}")));
    show("list", fs::read_dir(&folder).map(|d| d.map(|e| e.unwrap().file_name().len()).collect::<Vec<_>>()));
    show("absolute", std::path::absolute(&folder).map(|p| p.as_os_str().len() > 300));
    show("remove_dir_all", fs::remove_dir_all(&part));
}

fn main() {
    times();
    folders();
    over_open();
    permissions();
    locks();
    holes();
    long();
}
