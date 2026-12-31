// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::io`: the standard streams as a pipe and as a file, `\r\n`, bytes that are not UTF-8, and the readers and
//! writers. A child's streams are joined by `cmd.exe` or by `Command`.

use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, BufWriter, Cursor, IsTerminal, LineWriter, Read, Seek, SeekFrom, Write};
use std::process::{Command, Stdio};

const INPUTS: [&[u8]; 14] = [
    b"", b"a", b"a\n", b"a\r\n", b"a\r\nb\r\n", b"a\nb", b"\r\n\r\n", b"\r", b"a\rb\n", b"\xff\xfe\n ok\n", b"ok\n\xc3",
    b"\xc3\xa9\xf0\x9f\x98\x80\r\n", b"a\0b\n\x1a c\n", b"\xef\xbb\xbfbom\n",
];

const MODES: [&str; 8] = ["line", "lines", "string", "end", "small", "split", "buffer", "exact"];

fn shown<T: std::fmt::Debug>(result: io::Result<T>) -> String {
    match result {
        Ok(value) => format!("ok {value:?}"),
        Err(e) => format!("{:?}", e.kind()),
    }
}

fn child(mode: &str) {
    let input = io::stdin();
    let out = &mut io::stdout();
    match mode {
        "line" => {
            let mut text = String::new();
            for _ in 0..5 {
                let got = input.read_line(&mut text);
                writeln!(out, "{} {text:?}", shown(got)).unwrap();
            }
        }
        "lines" => {
            for line in input.lock().lines().take(6) {
                writeln!(out, "{}", shown(line)).unwrap();
            }
        }
        "string" => {
            let mut text = String::new();
            let got = input.lock().read_to_string(&mut text);
            writeln!(out, "{} {text:?}", shown(got)).unwrap();
            let mut rest = Vec::new();
            let got = input.lock().read_to_end(&mut rest);
            writeln!(out, "then {} {rest:?}", shown(got)).unwrap();
        }
        "end" => {
            let mut bytes = Vec::new();
            let got = input.lock().read_to_end(&mut bytes);
            writeln!(out, "{} {bytes:?}", shown(got)).unwrap();
            writeln!(out, "again {}", shown(input.lock().read_to_end(&mut bytes))).unwrap();
        }
        "small" => {
            let mut all = Vec::new();
            let mut buffer = [0u8; 3];
            let mut locked = input.lock();
            loop {
                match locked.read(&mut buffer) {
                    Ok(0) => break,
                    Ok(n) => all.extend_from_slice(&buffer[..n]),
                    Err(e) => {
                        writeln!(out, "{:?}", e.kind()).unwrap();
                        break;
                    }
                }
            }
            writeln!(out, "{all:?}").unwrap();
        }
        "split" => {
            for piece in input.lock().split(b'\n') {
                writeln!(out, "{}", shown(piece)).unwrap();
            }
        }
        "buffer" => {
            let mut locked = input.lock();
            let first = locked.fill_buf().map(|b| b.to_vec());
            writeln!(out, "{}", shown(first)).unwrap();
            locked.consume(1);
            let mut text = Vec::new();
            writeln!(out, "{} {text:?}", shown(locked.read_until(b'\n', &mut text))).unwrap();
        }
        "exact" => {
            let mut four = [0u8; 4];
            writeln!(out, "{} {four:?}", shown(input.lock().read_exact(&mut four))).unwrap();
        }
        // Bytes that are no text, to a pipe and to a file.
        "bytes" => {
            out.write_all(b"\xff\xfe a\r\nb\n\x00\x1a c").unwrap();
            out.flush().unwrap();
        }
        "order" => {
            print!("one ");
            eprint!("two ");
            println!("three");
            eprintln!("four");
            print!("five");
            eprint!("six ");
            print!(" seven\n");
        }
        "exit" => {
            print!("unfinished line");
            std::process::exit(3);
        }
        "return" => print!("no newline at the end of main"),
        "big" => {
            let line = "x".repeat(10_000);
            for n in 0..300 {
                println!("{n} {line}");
            }
        }
        "broken" => {
            let block = [b'y'; 4096];
            for _ in 0..10_000 {
                if let Err(e) = out.write_all(&block) {
                    eprintln!("write: {:?}", e.kind());
                    return;
                }
            }
            eprintln!("all written");
        }
        "few" => {
            let mut four = [0u8; 4];
            io::stdin().read_exact(&mut four).unwrap();
        }
        "terminal" => println!("{} {} {}", input.is_terminal(), out.is_terminal(), io::stderr().is_terminal()),
        "count" => {
            let n = io::copy(&mut input.lock(), &mut io::sink()).unwrap();
            println!("{n}");
        }
        _ => println!("unknown"),
    }
}

fn through_pipe(me: &str, mode: &str, data: &[u8]) -> String {
    let mut running = Command::new(me).arg(mode).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    running.stdin.take().unwrap().write_all(data).unwrap();
    let out = running.wait_with_output().unwrap();
    format!("{:?} {:?} {:?}", out.status.code(), out.stdout, String::from_utf8_lossy(&out.stderr))
}

/// Runs `line` in `cmd.exe`, which joins files and pipes to the program's streams.
fn shell(line: &str) -> String {
    let out = Command::new("cmd").args(["/d", "/c", line]).output().unwrap();
    format!("{:?} {:?} {:?}", out.status.code(), String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr))
}

fn main() {
    let all: Vec<String> = std::env::args().skip(1).collect();
    if let Some(mode) = all.first() {
        child(mode);
        return;
    }
    fs::copy(std::env::current_exe().unwrap(), "c.exe").unwrap();
    let me = ".\\c.exe";
    for (n, data) in INPUTS.iter().enumerate() {
        println!("== input {n} {data:?}");
        fs::write("in", *data).unwrap();
        for mode in MODES {
            println!("{mode} pipe {}", through_pipe(me, mode, data));
            println!("{mode} file {}", shell(&format!("{me} {mode} < in")));
        }
    }
    println!("== output");
    for mode in ["bytes", "order", "exit", "return"] {
        println!("{mode} pipe {}", through_pipe(me, mode, b""));
        println!("{mode} file {}", shell(&format!("{me} {mode} > out 2> err")));
        println!("files {:?} {:?}", fs::read("out").unwrap(), fs::read("err").unwrap());
        println!("{mode} one file {}", shell(&format!("{me} {mode} > out 2>&1")));
        println!("file {:?}", fs::read("out").unwrap());
        println!("{mode} append {}", shell(&format!("{me} {mode} >> out 2>&1")));
        println!("file {:?}", fs::read("out").unwrap());
    }
    println!("big pipe {}", through_pipe(me, "big", b"").len());
    println!("big file {}", shell(&format!("{me} big > out")));
    println!("size {}", fs::metadata("out").unwrap().len());
    println!("broken {}", shell(&format!("{me} broken | {me} few")));
    println!("== streams that are not there");
    for mode in ["end", "line", "exact", "terminal"] {
        println!("{mode} nul {}", shell(&format!("{me} {mode} < NUL")));
    }
    println!("out nul {}", shell(&format!("{me} bytes > NUL")));
    println!("terminal {}", through_pipe(me, "terminal", b""));
    let closed = Command::new(me).arg("end").stdin(Stdio::null()).output().unwrap();
    println!("null {:?}", closed.stdout);
    let large = vec![b'z'; 3_000_000];
    println!("count {}", through_pipe(me, "count", &large));

    println!("== readers and writers");
    let mut cursor = Cursor::new(b"abc\r\ndef\n\nghi".to_vec());
    let lines: Vec<String> = (&mut cursor).lines().map(|l| l.unwrap()).collect();
    println!("{lines:?} {}", cursor.position());
    println!("{} {}", shown(cursor.seek(SeekFrom::End(-3))), shown(io::read_to_string(&mut cursor)));
    println!("{}", shown(cursor.seek(SeekFrom::Current(-100))));
    let mut writer = Cursor::new(Vec::new());
    writer.seek(SeekFrom::Start(3)).unwrap();
    writer.write_all(b"xy").unwrap();
    println!("{:?}", writer.into_inner());
    let mut slice: &[u8] = b"0123456789";
    let mut part = String::new();
    (&mut slice).take(4).read_to_string(&mut part).unwrap();
    println!("{part} {slice:?}");
    let mut chained = io::Read::chain(&b"ab"[..], &b"cd"[..]);
    println!("{}", shown(io::read_to_string(&mut chained)));
    let mut repeated = [0u8; 5];
    io::repeat(7).read_exact(&mut repeated).unwrap();
    println!("{repeated:?}");
    let mut buffered = BufWriter::new(File::create("buffered").unwrap());
    buffered.write_all(b"one\ntwo").unwrap();
    println!("before flush {}", fs::metadata("buffered").unwrap().len());
    buffered.flush().unwrap();
    println!("after flush {}", fs::metadata("buffered").unwrap().len());
    let mut by_line = LineWriter::new(File::create("by-line").unwrap());
    by_line.write_all(b"one\ntwo").unwrap();
    println!("line writer {}", fs::metadata("by-line").unwrap().len());
    drop(by_line);
    println!("dropped {}", fs::metadata("by-line").unwrap().len());
    let mut reader = BufReader::with_capacity(4, File::open("buffered").unwrap());
    let mut first = String::new();
    reader.read_line(&mut first).unwrap();
    println!("{first:?} {}", shown(reader.stream_position()));
    println!("{} {}", shown(reader.seek(SeekFrom::Start(1))), shown(io::read_to_string(reader)));
    let mut small: [u8; 2] = [0; 2];
    let mut target: &mut [u8] = &mut small;
    println!("{}", shown(target.write_all(b"abc")));
    println!("{small:?}");
    println!("== errors");
    let e = File::open("absent").unwrap_err();
    println!("{:?}", e.kind());
    let made = io::Error::new(io::ErrorKind::InvalidData, "bad thing");
    println!("{made} | {:?}", made.kind());
    let other = io::Error::other("boom");
    println!("{other}");
    let plain = io::Error::from(io::ErrorKind::UnexpectedEof);
    println!("{plain} | {plain:?}");
}
