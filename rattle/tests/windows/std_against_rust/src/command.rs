// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::process::Command`: what arguments arrive, in a program and in a batch file, what a child sees of the
//! environment and the working directory, and its exit code.

use std::ffi::OsStr;
use std::io::{Read, Write};
use std::process::{Command, Stdio};

const ARGS: [&str; 52] = [
    "", "a", " ", "  ", "a b", " a", "a ", "\t", "a\tb", "\n", "a\nb", "a\r\nb", "\"", "\"\"", "a\"b", "\"a b\"",
    "\\", "a\\", "a\\\\", "a b\\", "a b\\\\", "\\\"", "a\\\"b", "a\\\\\"b", "\\\\server\\share\\", "C:\\x y\\",
    "%", "%PATH%", "%%", "a%b", "!PATH!", "!", "^", "a^b", "^\"", "&", "a&b", "a|b", "<", ">", "(", ")", "a;b", "a,b",
    "a=b", "'a b'", "é ü ß", "\u{1F600}", "--x=\"y z\"", "\u{b}", "a\u{c}b", "* ?",
];

fn shown(args: &[String]) -> String {
    args.iter().map(|a| format!("{a:?}")).collect::<Vec<_>>().join(" ")
}

fn child(rest: &[String]) -> ! {
    match rest[0].as_str() {
        "echo" => {
            println!("{}", shown(&rest[1..]));
        }
        "exit" => std::process::exit(rest[1].parse().unwrap()),
        "env" => {
            let mut vars: Vec<(String, String)> =
                std::env::vars().filter(|(k, _)| k.to_uppercase().starts_with("T_")).collect();
            vars.sort();
            let total = std::env::vars_os().count();
            println!("{vars:?} total {} path {}", if total > 3 { "more".to_string() } else { total.to_string() }, std::env::var_os("PATH").is_some());
        }
        "cwd" => println!("{:?}", std::env::current_dir().unwrap().file_name()),
        "cat" => {
            let mut text = Vec::new();
            std::io::stdin().read_to_end(&mut text).unwrap();
            std::io::stdout().write_all(&text).unwrap();
            eprintln!("read {}", text.len());
        }
        _ => println!("unknown"),
    }
    std::process::exit(0)
}

fn run(command: &mut Command) -> String {
    let folder = std::env::current_dir().unwrap().display().to_string();
    match command.output() {
        Ok(out) => format!(
            "code {:?} success {} out {:?} err {:?}",
            out.status.code(),
            out.status.success(),
            String::from_utf8_lossy(&out.stdout).replace("\r\n", "\n"),
            String::from_utf8_lossy(&out.stderr).replace("\r\n", "\n").replace(folder.as_str(), "CWD")
        ),
        Err(e) => format!("error {:?}", e.kind()),
    }
}

/// The exit code and the streams of a panic differ in their wording; the code is what a parent reads.
fn code(command: &mut Command) -> String {
    match command.output() {
        Ok(out) => format!("code {:?} shown {}", out.status.code(), out.status),
        Err(e) => format!("error {:?}", e.kind()),
    }
}

fn main() {
    let all: Vec<String> = std::env::args().skip(1).collect();
    if !all.is_empty() {
        child(&all);
    }
    let me = std::env::current_exe().unwrap();
    for (n, a) in ARGS.iter().enumerate() {
        println!("== exe {n} {a:?}");
        println!("one {}", run(Command::new(&me).arg("echo").arg(a)));
        println!("between {}", run(Command::new(&me).args(["echo", "1", a, "2"])));
        for b in ["", "\"", "\\", " x"] {
            println!("then {b:?} {}", run(Command::new(&me).args(["echo", a, b])));
        }
    }
    println!("== debug");
    let mut shown_command = Command::new("prog");
    shown_command.args(["a b", "c\"d", "e\\"]).env("T_A", "1").env_remove("T_B").current_dir("x y");
    println!("program {:?}", shown_command.get_program());
    println!("args {:?}", shown_command.get_args().collect::<Vec<_>>());
    println!("envs {:?}", shown_command.get_envs().collect::<Vec<_>>());
    println!("{:?}", shown_command.get_envs());
    println!("{:#?}", shown_command.get_envs());
    println!("dir {:?}", shown_command.get_current_dir());
    println!("{shown_command:?}");
    println!("{shown_command:#?}");
    let mut quoted = Command::new("p é \"q\"\t\u{1F600}");
    quoted.args(["", "a b", "é\n'", "\u{7f}\u{1}"]).stdin(Stdio::piped());
    println!("{quoted:?}");
    println!("{:?}", quoted.get_args());
    let mut cleared = Command::new("x");
    cleared.env("T_A", "1").env_clear().env("T_B", "2").env("T_C", "3").env_remove("t_c").env_remove("T_D");
    println!("{:?}", cleared.get_envs().collect::<Vec<_>>());
    println!("{cleared:?}");

    std::fs::write("echo.bat", "@echo off\r\necho 1=[%1] 2=[%2] 3=[%3]\r\n").unwrap();
    std::fs::write("unquoted.cmd", "@echo off\r\necho 1=[%~1] 2=[%~2] 3=[%~3]\r\n").unwrap();
    std::fs::write("exit.bat", "@exit /b %1\r\n").unwrap();
    std::fs::write("pass.bat", format!("@\"{}\" echo %*\r\n", me.display())).unwrap();
    for (n, a) in ARGS.iter().enumerate() {
        println!("== bat {n} {a:?}");
        for script in [".\\echo.bat", ".\\unquoted.cmd", ".\\pass.bat"] {
            println!("{script} {}", run(Command::new(script).arg(a)));
            println!("{script} two {}", run(Command::new(script).args([*a, "z"])));
        }
    }
    println!("== bat more");
    for name in ["echo.bat", ".\\ECHO.BAT", ".\\echo.bat", ".\\echo.bat.", ".\\echo.bat ", ".\\echo", ".\\absent.bat"] {
        println!("name {name:?} {}", run(Command::new(name).arg("a b")));
    }
    for number in ["0", "7", "255", "256", "-1", "1000000"] {
        println!("bat exit {number} {}", code(Command::new(".\\exit.bat").arg(number)));
    }
    println!("== exit");
    for number in [0, 1, 3, 127, 255, 256, 259, 65535, 65536, 2147483647, -1, -2, -1073741819, i32::MIN] {
        println!("{number} {}", code(Command::new(&me).args(["exit", &number.to_string()])));
        let status = Command::new(&me).args(["exit", &number.to_string()]).spawn().and_then(|mut c| c.wait());
        println!("wait {:?}", status.map(|s| (s.code(), s.success())).map_err(|e| e.kind()));
    }

    println!("== env");
    let env = |command: &mut Command| run(command.arg("env"));
    println!("plain {}", env(&mut Command::new(&me)));
    println!("one {}", env(Command::new(&me).env("T_ONE", "1 2")));
    println!("case {}", env(Command::new(&me).env("t_two", "a").env("T_TWO", "b")));
    println!("case2 {}", env(Command::new(&me).env("T_Three", "a").env_remove("t_three")));
    println!("case3 {}", env(Command::new(&me).env("t_low", "a").env("T_LOW", "")));
    println!("cleared {}", env(Command::new(&me).env_clear().env("T_X", "y")));
    println!("empty {}", env(Command::new(&me).env_clear()));
    println!("odd {}", env(Command::new(&me).env("T_=A", "v")));
    println!("odd2 {}", env(Command::new(&me).env("=T_B", "v")));
    println!("odd3 {}", env(Command::new(&me).env("", "v")));
    println!("nul {}", env(Command::new(&me).env("T_N\0", "v")));
    println!("nul2 {}", env(Command::new(&me).env("T_N", "v\0w")));
    println!("nul3 {}", run(Command::new(&me).args(["echo", "a\0b"])));
    println!("nul4 {}", run(&mut Command::new("a\0b")));
    println!("long {}", env(Command::new(&me).env("T_L", "x".repeat(40000))).chars().take(200).collect::<String>());
    println!("longarg {}", run(Command::new(&me).args(["echo", &"y".repeat(33000)])).chars().take(200).collect::<String>());

    println!("== dir");
    std::fs::create_dir_all("sub dir é").unwrap();
    println!("{}", run(Command::new(&me).arg("cwd").current_dir("sub dir é")));
    println!("{}", run(Command::new(&me).arg("cwd").current_dir("absent")));
    println!("{}", run(Command::new(&me).arg("cwd").current_dir("echo.bat")));
    std::fs::copy(&me, "sub dir é\\here.exe").unwrap();
    println!("relative {}", run(Command::new("sub dir é\\here.exe").args(["echo", "r"])));
    println!("relative in dir {}", run(Command::new("here.exe").args(["echo", "r"]).current_dir("sub dir é")));
    println!("dot in dir {}", run(Command::new(".\\here.exe").args(["echo", "r"]).current_dir("sub dir é")));
    println!("slash {}", run(Command::new("./sub dir é/here").args(["echo", "r"])));
    println!("path set {}", run(Command::new("here").args(["echo", "p"]).env("Path", "sub dir é")));
    println!("path set twice {}", run(Command::new("here").args(["echo", "p"]).env("PATH", "nowhere").env("path", "sub dir é")));
    println!("path removed {}", run(Command::new("here").args(["echo", "p"]).env("path", "sub dir é").env_remove("PATH")));
    std::fs::create_dir_all("a&b (c) %d% ^e").unwrap();
    std::fs::copy("echo.bat", "a&b (c) %d% ^e\\echo.bat").unwrap();
    std::fs::copy(&me, "a&b (c) %d% ^e\\the here.exe").unwrap();
    println!("odd folder bat {}", run(Command::new("a&b (c) %d% ^e\\echo.bat").arg("x y")));
    println!("odd folder exe {}", run(Command::new("a&b (c) %d% ^e\\the here.exe").args(["echo", "x y"])));

    println!("== random");
    // The same list in both programs: a linear congruential generator, over the characters that quoting has to do with.
    const LETTERS: [char; 16] = ['a', ' ', '"', '\\', '%', '^', '&', '|', '<', '>', '(', ')', '!', '\t', '\'', 'é'];
    let mut seed: u64 = 12345;
    let mut word = move || {
        let mut text = String::new();
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        let length = (seed >> 33) % 9;
        for _ in 0..length {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            text.push(LETTERS[((seed >> 33) % 16) as usize]);
        }
        text
    };
    for n in 0..1500 {
        let (a, b) = (word(), word());
        println!("{n} {a:?} {b:?} {}", run(Command::new(&me).arg("echo").arg(&a).arg(&b)));
    }
    for n in 0..700 {
        let (a, b) = (word(), word());
        println!("{n} {a:?} {b:?} {}", run(Command::new(".\\pass.bat").arg(&a).arg(&b)));
    }

    println!("== same name");
    let mut same = Command::new("prog");
    same.env("t_b", "1").env("T_a", "2").env("T_B", "3").env("t_é", "4").env("T_É", "5").env_remove("t_A").env("T_c", "6");
    println!("{:?}", same.get_envs().collect::<Vec<_>>());
    println!("twice {}", env(Command::new(&me).env("T_Q", "1").env("t_q", "2").env("T_q", "3")));
    println!("removed then set {}", env(Command::new(&me).env_remove("t_q").env("T_Q", "4")));

    println!("== dir");
    for name in ["cmd", "cmd.exe", "CMD.EXE", "whoami", "absent-program", "absent.exe", "", ".", "sub dir é"] {
        let out = Command::new(name).arg("/?").stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status();
        println!("{name:?} {:?}", out.map(|s| s.success()).map_err(|e| e.kind()));
    }
    println!("== streams");
    for stdin in ["", "text", "a\r\nb\n"] {
        let mut c = Command::new(&me).arg("cat").stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
        c.stdin.take().unwrap().write_all(stdin.as_bytes()).unwrap();
        let out = c.wait_with_output().unwrap();
        println!("{:?} {:?}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    }
    println!("null {}", run(Command::new(&me).arg("cat").stdin(Stdio::null())));
    let large = vec![b'q'; 1_000_000];
    let mut c = Command::new(&me).arg("cat").stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap();
    let mut input = c.stdin.take().unwrap();
    let data = large.clone();
    let writer = std::thread::spawn(move || input.write_all(&data).is_ok());
    let out = c.wait_with_output().unwrap();
    println!("large {} {}", out.stdout.len(), writer.join().unwrap());
    let mut c = Command::new(&me).args(["exit", "4"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(500));
    println!("try_wait {:?}", c.try_wait().map(|s| s.map(|s| s.code())).map_err(|e| e.kind()));
    println!("kill after end {:?}", c.kill().map_err(|e| e.kind()));
    let mut c = Command::new(&me).arg("cat").stdin(Stdio::piped()).stdout(Stdio::null()).spawn().unwrap();
    println!("running {:?}", c.try_wait().map(|s| s.map(|s| s.code())).map_err(|e| e.kind()));
    println!("kill {:?}", c.kill().map_err(|e| e.kind()));
    println!("killed {:?}", c.wait().map(|s| s.code()).map_err(|e| e.kind()));
    println!("again {:?} {:?}", c.wait().map(|s| s.code()).map_err(|e| e.kind()), c.kill().map_err(|e| e.kind()));
    let _ = OsStr::new("");
}
