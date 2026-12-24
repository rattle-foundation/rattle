// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `Command` on Windows: the program starts itself as the child (`--echo`, `--exit`, ...), so that what the child
//! received is seen exactly. Arguments with quotes, spaces, `%`, `^`, trailing backslashes and Unicode; `.cmd` and
//! `.bat` files; a program found in the current folder; pipes that fill; exit codes; a missing program; a child that
//! outlives its parent. Rust's own `std` prints the same lines.

use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::time::Duration;

fn kind<T>(answer: &Result<T, std::io::Error>) -> String {
    match answer {
        Ok(_) => String::from("ok"),
        Err(error) => format!("{:?}", error.kind()),
    }
}

fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).replace("\r\n", "<crlf>").replace('\n', "<lf>")
}

fn child() -> Command {
    Command::new(std::env::current_exe().unwrap())
}

fn child_mode() -> bool {
    let words: Vec<String> = std::env::args().collect();
    match words.get(1).map(String::as_str) {
        Some("--echo") => {
            for word in &words[2..] {
                print!("[{word}]");
            }
            println!();
        }
        Some("--exit") => std::process::exit(words[2].parse::<i32>().unwrap()),
        Some("--env") => println!("{:?}", std::env::var(&words[2]).ok()),
        Some("--cwd") => println!("{}", std::env::current_dir().unwrap().file_name().unwrap().to_string_lossy()),
        Some("--fill") => {
            let size: usize = words[2].parse().unwrap();
            let block = vec![b'x'; 4096];
            let (mut out, mut err) = (std::io::stdout(), std::io::stderr());
            let mut left = size;
            while left > 0 {
                let n = left.min(block.len());
                out.write_all(&block[..n]).unwrap();
                err.write_all(&block[..n]).unwrap();
                left -= n;
            }
        }
        Some("--cat") => {
            let mut all = Vec::new();
            std::io::stdin().read_to_end(&mut all).unwrap();
            std::io::stdout().write_all(&all).unwrap();
        }
        Some("--sleep") => {
            std::thread::sleep(Duration::from_millis(words[2].parse().unwrap()));
            println!("slept");
        }
        Some("--late") => {
            std::thread::sleep(Duration::from_millis(1500));
            std::fs::write(&words[2], "late").unwrap();
        }
        Some("--leave") => {
            // starts a child that outlives this program, and ends at once
            child().arg("--late").arg(&words[2]).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().unwrap();
        }
        _ => return false,
    }
    true
}

fn main() {
    if child_mode() {
        return;
    }
    let work = std::env::temp_dir().join(format!("rattle-command-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&work);
    std::fs::create_dir_all(&work).unwrap();

    // Arguments arrive as given.
    let hard = [
        "a b", "it's", "say \"x\"", "", "\\", "trail\\", "trail\\\\", "with\\\"quote", "\\\\\"", "100%", "%PATH%", "^caret", "a&b", "a|b",
        "<>", "(x)", "!bang!", "\u{65e5}\u{672c}\u{8a9e} \u{e4}\u{f6}\u{fc}", "tab\there", "line\nbreak", "*.rt", "?", "--echo", "-x=1", "\"",
        " leading", "trailing ",
    ];
    let output = child().arg("--echo").args(hard).output().unwrap();
    println!("arguments: {}", text(&output.stdout));
    let output = child().arg("--echo").arg("a b").arg("").arg("c").output().unwrap();
    println!("empty one: {}", text(&output.stdout));

    // A zero byte is refused before anything starts.
    println!("nul argument: {}", kind(&child().arg("a\0b").output()));
    println!("nul program: {}", kind(&Command::new("a\0b").output()));

    // A program that is not there, and things that are not programs.
    let missing = Command::new("no-such-program-anywhere").spawn();
    println!("missing name: {}", kind(&missing));
    let missing = Command::new("C:\\no\\such\\program.exe").spawn();
    println!("missing path: {}", kind(&missing));
    println!("empty name: {}", kind(&Command::new("").spawn()));
    println!("a directory: {}", kind(&Command::new(&work).spawn()));
    std::fs::write(work.join("plain.txt"), "no").unwrap();
    println!("not a program: {}", kind(&Command::new(work.join("plain.txt")).spawn()));
    println!("no folder: {}", kind(&child().arg("--exit").arg("0").current_dir(work.join("nope")).spawn()));
    println!("not a folder: {}", kind(&child().arg("--exit").arg("0").current_dir(work.join("plain.txt")).spawn()));

    // How a program ended.
    for code in [0, 3, 255, 256, -1, 1000] {
        let status = child().arg("--exit").arg(code.to_string()).status().unwrap();
        println!("exit {code}: success={} code={:?} | {status}", status.success(), status.code());
    }

    // The environment and the folder.
    let output = child().args(["--env", "RATTLE_TEST_A"]).env("RATTLE_TEST_A", "one two").output().unwrap();
    println!("env set: {}", text(&output.stdout));
    let output = child().args(["--env", "RATTLE_TEST_A"]).env("RATTLE_TEST_A", "x").env_remove("RATTLE_TEST_A").output().unwrap();
    println!("env removed: {}", text(&output.stdout));
    let output = child().args(["--env", "RATTLE_TEST_B"]).env_clear().env("RATTLE_TEST_B", "kept").output().unwrap();
    println!("env_clear: {} {:?}", text(&output.stdout), output.status.code());
    let output = child().args(["--env", "RATTLE_TEST_C"]).env("RATTLE_TEST_C", "\u{e4}\u{65e5}").output().unwrap();
    println!("env unicode: {}", text(&output.stdout));
    let output = child().arg("--cwd").current_dir(&work).output().unwrap();
    println!("current_dir: {}", text(&output.stdout).replace(&work.file_name().unwrap().to_string_lossy().to_string(), "WORK"));

    // The three streams.
    let output = child().args(["--echo", "to-out"]).stdout(Stdio::null()).output();
    println!("null stdout: {:?}", output.map(|o| o.stdout.len()).ok());
    let mut one = child().arg("--cat").stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    one.stdin.take().unwrap().write_all(b"through the pipe\r\nsecond").unwrap();
    let output = one.wait_with_output().unwrap();
    println!("stdin to stdout: {} {:?}", text(&output.stdout), output.status.code());
    let mut inherited = child().args(["--echo", "inherited"]).spawn().unwrap();
    println!("inherited status: {:?}", inherited.wait().unwrap().code());

    // Pipes that fill: a megabyte on each of the two, read without a deadlock.
    let output = child().args(["--fill", "1048576"]).output().unwrap();
    println!("fill: out {} err {} {:?}", output.stdout.len(), output.stderr.len(), output.status.code());
    let mut both = child().args(["--fill", "300000"]).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    let mut stderr = both.stderr.take().unwrap();
    let thread = std::thread::spawn(move || {
        let mut all = Vec::new();
        stderr.read_to_end(&mut all).unwrap();
        all.len()
    });
    let mut all = Vec::new();
    both.stdout.take().unwrap().read_to_end(&mut all).unwrap();
    println!("fill by hand: out {} err {} {:?}", all.len(), thread.join().unwrap(), both.wait().unwrap().code());

    // A long wait, try_wait and kill.
    let mut slow = child().args(["--sleep", "30000"]).spawn().unwrap();
    println!("running: {:?}", slow.try_wait().map(|s| s.map(|s| s.code())).map_err(|e| e.kind()));
    slow.kill().unwrap();
    let status = slow.wait().unwrap();
    println!("killed: success={} code={:?}", status.success(), status.code());
    println!("kill again: {}", kind(&slow.kill()));
    println!("try_wait after: {:?}", slow.try_wait().map(|s| s.map(|s| s.code())).map_err(|e| e.kind()));
    let mut quick = child().args(["--exit", "7"]).spawn().unwrap();
    std::thread::sleep(Duration::from_millis(1000));
    println!("finished: {:?}", quick.try_wait().map(|s| s.map(|s| s.code())).map_err(|e| e.kind()));

    // `.cmd` and `.bat` files: an argument that cannot be quoted for them is refused, not guessed.
    for (name, body) in [("show.bat", "@echo off\r\necho [%1] [%2]\r\n"), ("show.cmd", "@echo off\r\necho [%1] [%2]\r\nexit /b 5\r\n")] {
        std::fs::write(work.join(name), body).unwrap();
        let path = work.join(name);
        for args in [&["plain"][..], &["a b", "c"], &["it's"], &["say \"x\""], &["100%"], &["%PATH%"], &["^caret"], &["a&b"], &["a|b"], &["x\ny"], &[""], &["trail\\"], &["\u{e4}\u{f6}"]] {
            let run = Command::new(&path).args(args).output();
            let shown = match &run {
                Ok(o) => format!("{} {:?}", text(&o.stdout), o.status.code()),
                Err(e) => format!("{:?}", e.kind()),
            };
            println!("{name} {:?}: {shown}", args);
        }
    }
    // Without the extension: `Command::new("show")` looks for `show.exe` only.
    std::env::set_current_dir(&work).unwrap();
    println!("bat without extension: {}", kind(&Command::new("show").output()));

    // A program found in the current folder, and one found only through `PATH`.
    std::fs::copy(std::env::current_exe().unwrap(), work.join("tool.exe")).unwrap();
    let found = Command::new("tool").args(["--echo", "here"]).output();
    println!("tool in the current folder: {}", match &found { Ok(o) => text(&o.stdout), Err(e) => format!("{:?}", e.kind()) });
    let found = Command::new("tool.exe").args(["--echo", "here"]).output();
    println!("tool.exe in the current folder: {}", match &found { Ok(o) => text(&o.stdout), Err(e) => format!("{:?}", e.kind()) });
    let found = Command::new(".\\tool").args(["--echo", "dotted"]).output();
    println!(".\\tool: {}", match &found { Ok(o) => text(&o.stdout), Err(e) => format!("{:?}", e.kind()) });
    let found = Command::new("tool").args(["--echo", "other"]).current_dir(std::env::temp_dir()).output();
    println!("tool, child folder elsewhere: {}", match &found { Ok(o) => text(&o.stdout), Err(e) => format!("{:?}", e.kind()) });
    let found = Command::new("tool").args(["--echo", "path"]).env("PATH", &work).current_dir(std::env::temp_dir()).output();
    println!("tool through the child's PATH: {}", match &found { Ok(o) => text(&o.stdout), Err(e) => format!("{:?}", e.kind()) });
    let found = Command::new("cmd").args(["/c", "echo", "from cmd"]).output();
    println!("cmd /c echo: {}", match &found { Ok(o) => text(&o.stdout), Err(e) => format!("{:?}", e.kind()) });

    // A child that outlives its parent.
    let late = work.join("late.txt");
    let status = child().arg("--leave").arg(&late).status().unwrap();
    println!("parent ended: {:?}; the file is there at once: {}", status.code(), late.exists());
    std::thread::sleep(Duration::from_millis(3000));
    println!("the child wrote it after: {}", late.exists());

    // Many starts in a row leave nothing open.
    for _ in 0..100 {
        let status = child().args(["--exit", "0"]).status().unwrap();
        assert!(status.success());
    }
    println!("100 starts: ok");
    std::env::set_current_dir(std::env::temp_dir()).unwrap();
    let _ = std::fs::remove_dir_all(&work);
}
