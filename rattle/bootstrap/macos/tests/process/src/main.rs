//! What the test of `Command` for Linux (`library/std/tests/system/process`) reads in `/proc`, asked in Mac's way,
//! and what only a Mac can get wrong. The first argument is the program of `child.c`. Rust's own `std` differs in
//! three things: it gives Darwin's numbers of errors and signals (63 for ENAMETOOLONG, 30 for SIGUSR1), and it lets
//! the child have descriptor 9999 and the blocked signal.

use std::os::unix::process::ExitStatusExt;
use std::process::{Command, Stdio};

unsafe extern "C" {
    safe fn open_descriptors() -> i32;
    safe fn open_high_descriptor(fd: i32) -> i32;
    safe fn block_usr1();
    safe fn blocked_signals() -> u32;
    safe fn has_children() -> i32;
    safe fn leave_text_in_buffer();
    safe fn write_buffer();
    safe fn allow_no_more_processes();
}

fn text(bytes: &[u8]) -> String {
    String::from_utf8(bytes.to_vec()).unwrap()
}

/// Starts that fail in the child, each after another step.
fn fail_to_start() -> [Option<i32>; 4] {
    let mut in_no_folder = Command::new("/bin/echo");
    in_no_folder.current_dir("/no/such/folder");
    // The search goes on after a file in place of a folder, and after a folder that is missing.
    let mut refused = Command::new("etc");
    refused.env("PATH", "/etc/passwd:/no/such/folder:/");
    [Command::new("/no/such/program"), in_no_folder, refused, Command::new("/".repeat(2000))]
        .map(|mut command| command.spawn().err().and_then(|error| error.raw_os_error()))
}

/// Starts programs that work and programs that are missing, and reads what they say.
fn start_many(thread: usize) -> usize {
    let mut right = 0;
    for round in 0..25 {
        let word = format!("{thread} {round}");
        let said = Command::new("/bin/echo").arg(&word).stdin(Stdio::null()).output().unwrap();
        let missing = Command::new("/no/such/program").stdout(Stdio::piped()).spawn();
        if text(&said.stdout) == format!("{word}\n") && said.status.success() && missing.is_err() {
            right += 1;
        }
    }
    right
}

fn main() {
    let program = std::env::args().nth(1).unwrap();

    // A child that couldn't start ends by itself. It must not end as C does, or it would write this text too.
    leave_text_in_buffer();
    println!("failed starts: {:?}", fail_to_start());
    println!("children left: {}", has_children());
    write_buffer();

    // Darwin's numbers: 1 HUP, 7 EMT (which Linux lacks), 10 BUS, 12 SYS, 15 TERM, 30 USR1 and 31 USR2.
    for signal in ["1", "7", "10", "12", "15", "30", "31"] {
        let status = Command::new(&program).arg(signal).status().unwrap();
        println!("ended by {signal}: {:?} {:?} {:?} | {status}", status.code(), status.signal(), status.core_dumped());
    }

    // The child gets no other descriptor, no blocked signal, and `SIGPIPE` at its default.
    let _kept = std::fs::File::open("/dev/null").unwrap();
    block_usr1();
    println!("high descriptor: {}", open_high_descriptor(9999));
    println!("in the child: {}", text(&Command::new(&program).output().unwrap().stdout));
    println!("blocked in the parent: {:x}", blocked_signals());

    // Starts on several threads at once: each reads its own child, and nothing is left.
    let before = open_descriptors();
    let threads: Vec<_> = (0..8).map(|thread| std::thread::spawn(move || start_many(thread))).collect();
    println!("on threads: {}", threads.into_iter().map(|thread| thread.join().unwrap()).sum::<usize>());
    println!("descriptors kept: {}, children left: {}", open_descriptors() - before, has_children());

    // `fork` itself fails: EAGAIN.
    allow_no_more_processes();
    println!("one too many: {:?}", Command::new("/bin/echo").spawn().err().and_then(|error| error.raw_os_error()));
}
