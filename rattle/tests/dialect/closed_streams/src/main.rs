// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A program that starts with a standard stream closed finds `/dev/null` there, as in Rust. So nothing that it opens
//! takes the stream's number and gets what is printed, or is read as its input.

use std::fs::{self, OpenOptions};
use std::io::{self, ErrorKind, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::process::{Command, Stdio};
use std::time::Duration;
use std::{env, thread};

fn main() {
    let arguments: Vec<String> = env::args().collect();
    if arguments.len() > 2 {
        return child(&arguments[1], &arguments[2]);
    }

    let exe = env::current_exe().unwrap();
    let report = env::temp_dir().join(format!("closed_streams-{}", std::process::id()));
    for closed in ["<&-", ">&-", "2>&-", "<&- 2>&-", "<&- >&- 2>&-"] {
        for first in ["file", "socket", "pipe", "child"] {
            let script = format!("exec \"$0\" \"$1\" \"$2\" {closed}");
            let mut command = Command::new("/bin/sh");
            command.args(["-c", &script]).arg(&exe).arg(first).arg(&report).stdin(Stdio::piped());
            let run = command.output().unwrap();
            let told = fs::read_to_string(&report).unwrap_or_default();
            println!("{closed} {first}: {}, {told}", run.status.success());
            let _ = fs::remove_file(&report);
        }
    }
}

/// What it opens first gets the lowest free number. So each kind is tried in a process of its own.
fn child(first: &str, report: &str) {
    // A read of the wrong descriptor may never end.
    thread::spawn(|| {
        thread::sleep(Duration::from_secs(10));
        std::process::exit(9);
    });
    let told = match first {
        "file" => with_file(&format!("{report}.file")),
        "socket" => with_socket(),
        "pipe" => with_pipe(),
        _ => with_child(&format!("{report}.child")),
    };
    let nulls: Vec<bool> = (0..3)
        .map(|k| fs::read_link(format!("/proc/self/fd/{k}")).is_ok_and(|it| it.as_os_str() == "/dev/null"))
        .collect();
    fs::write(report, format!("{told}, on /dev/null: {nulls:?}")).unwrap();
}

/// Prints to both outputs, and says whether standard input held nothing.
fn use_streams(ours: &str) -> bool {
    println!("{ours}");
    eprintln!("{ours}");
    let mut input = Vec::new();
    io::stdin().read_to_end(&mut input).is_ok() && input.is_empty()
}

fn with_file(path: &str) -> String {
    let mut file = OpenOptions::new().read(true).write(true).create(true).truncate(true).open(path).unwrap();
    file.write_all(b"own").unwrap();
    let is_quiet = use_streams("a line for the log only");
    let held = fs::read_to_string(path).unwrap();
    fs::remove_file(path).unwrap();
    format!("input empty: {is_quiet}, file holds {held:?}")
}

fn with_socket() -> String {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let ours = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
    let (mut theirs, _) = listener.accept().unwrap();
    theirs.set_read_timeout(Some(Duration::from_millis(100))).unwrap();
    println!("a line for the log only");
    eprintln!("a line for the log only");
    let mut heard = [0; 100];
    let heard = theirs.read(&mut heard).map_err(|it| it.kind() == ErrorKind::WouldBlock);
    let is_quiet = use_streams("still for the log");
    drop(ours);
    format!("input empty: {is_quiet}, the other end heard {heard:?}")
}

fn with_pipe() -> String {
    let (mut reader, mut writer) = io::pipe().unwrap();
    writer.write_all(b"own").unwrap();
    let other = thread::spawn(|| use_streams("a line for the log only"));
    let is_quiet = other.join().unwrap();
    drop(writer);
    let mut held = String::new();
    reader.read_to_string(&mut held).unwrap();
    format!("input empty: {is_quiet}, pipe holds {held:?}")
}

/// A child inherits what its parent has there, so it is as well off as the parent.
fn with_child(path: &str) -> String {
    let script = "cat; echo out; echo error >&2; readlink /proc/self/fd/0 >\"$0\"";
    let status = Command::new("/bin/sh").args(["-c", script, path]).status().unwrap();
    let input = fs::read_to_string(path).unwrap();
    fs::remove_file(path).unwrap();
    format!("child ok: {}, its input: {}", status.success(), input.trim() == "/dev/null")
}
