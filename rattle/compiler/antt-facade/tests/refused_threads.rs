// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What a host is told when the system refuses the thread that antt's work needs.
//!
//! That thread's stack takes 1 GiB of address space, so under a smaller `ulimit -v` it is always refused. The limit
//! holds for a whole process, so each test runs itself again under it. macOS doesn't honor it.
#![cfg(target_os = "linux")]

use std::io::ErrorKind;
use std::io::PipeReader;
use std::io::PipeWriter;
use std::io::Write;
use std::os::fd::OwnedFd;
use std::os::unix::net::UnixStream;
use std::os::unix::process::ExitStatusExt;
use std::path::PathBuf;
use std::process::Command;
use std::process::Output;
use std::process::Stdio;
use std::sync::Arc;
use std::sync::Mutex;
use std::sync::mpsc::channel;
use std::thread::Builder;
use std::time::Duration;
use std::time::Instant;

use antt_facade::Files;
use antt_facade::Module;
use antt_facade::Parsed;
use antt_facade::Path;
use antt_facade::Project;
use antt_facade::Term;

/// Set in the run that has the limit.
const IS_LIMITED: &str = "ANTT_FACADE_REFUSED_THREADS";

/// Where the limited run writes what it read, as a host writes its result.
const RESULT: &str = "ANTT_FACADE_RESULT";

const LIMIT_KIB: usize = 512 << 10;

const SIGABRT: i32 = 6;

fn is_limited() -> bool {
    std::env::var_os(IS_LIMITED).is_some()
}

/// Runs only this test again, under the limit and without a core dump.
fn limited(test: &str, result: &PathBuf) -> Command {
    limited_to(LIMIT_KIB, test, result)
}

fn limited_to(limit_kib: usize, test: &str, result: &PathBuf) -> Command {
    let limits = format!("ulimit -c 0 && ulimit -v {limit_kib}");
    let script = format!("{limits} && exec \"$0\" --exact {test} --nocapture --test-threads=1");
    let mut shell = Command::new("sh");
    shell.arg("-c").arg(script).arg(std::env::current_exe().unwrap());
    shell.env(IS_LIMITED, "1").env(RESULT, result).env_remove("RUST_BACKTRACE");
    shell
}

fn run_limited(test: &str, result: &PathBuf) -> (Output, String) {
    let output = limited(test, result).output().unwrap();
    let stderr = String::from_utf8_lossy(&output.stderr).into_owned();
    (output, stderr)
}

fn temporary(name: &str) -> PathBuf {
    std::env::temp_dir().join(format!("antt-facade-{}-threads-{name}", std::process::id()))
}

/// Returns whether the check left anything in its cache.
fn check_good_file(name: &str) -> (antt_facade::Report, bool) {
    let (mut path, mut files, mut project) = (Path::default(), Files::default(), Project::default());
    path.push("Good");
    files.add("Lib.antt", "pub good : Type 1\ngood = Type 0\n", 0);
    project.add_files(&path, files);

    let cache = temporary(name);
    let report = antt_facade::check(project, cache.to_str().unwrap(), 2);
    (report, cache.exists())
}

#[test]
fn a_check_without_its_thread_is_an_error() {
    if is_limited() {
        let (report, has_cache) = check_good_file("limited");
        assert!(!report.is_accepted() && report.interface().is_empty() && !has_cache);
        assert_eq!(report.error_count(), 1);
        assert_eq!(report.error(0).location_id(), antt_facade::NO_LOCATION);
        let message = report.error(0).message().to_string();
        assert!(message.starts_with("can't start a thread for antt, which reserves 1 GiB"), "{message}");
        assert!(message.contains("ulimit -u") && message.contains("ulimit -v"), "{message}");
        return;
    }

    assert!(check_good_file("free").0.is_accepted());
    let (output, stderr) = run_limited("a_check_without_its_thread_is_an_error", &temporary("unused"));
    assert!(output.status.success(), "{stderr}");
    assert!(String::from_utf8_lossy(&output.stdout).contains("1 passed"));
}

/// It can't be told from a text that doesn't parse, so nothing is returned.
#[test]
fn a_text_that_no_thread_can_read_aborts_with_a_message() {
    let count = || Parsed::new("f x").count();
    if is_limited() {
        std::fs::write(std::env::var_os(RESULT).unwrap(), count().to_string()).unwrap();
        return;
    }

    assert_eq!(count(), 2);
    let result = temporary("result");
    let (output, stderr) = run_limited("a_text_that_no_thread_can_read_aborts_with_a_message", &result);
    assert_eq!(output.status.signal(), Some(SIGABRT), "{stderr}");
    assert!(stderr.contains("error: can't start a thread for antt") && !stderr.contains("panicked"), "{stderr}");
    assert!(!result.exists());
}

/// A host that asks for the thread before it reads anything can report the refusal and end as it likes.
#[test]
fn a_host_that_asks_for_the_thread_first_is_told_of_its_refusal() {
    let reserved = antt_facade::reserve_thread();
    if is_limited() {
        assert_eq!(reserved.count(), 1);
        let message = reserved.get(0);
        assert!(message.starts_with("can't start a thread for antt, which reserves 1 GiB"), "{message}");
        assert!(message.contains("ulimit -u") && message.contains("ulimit -v"), "{message}");
        return;
    }

    assert_eq!(reserved.count(), 0);
    assert_eq!(antt_facade::reserve_thread().count(), 0);
    assert_eq!(Parsed::new("f x").count(), 2);
    let test = "a_host_that_asks_for_the_thread_first_is_told_of_its_refusal";
    let (output, stderr) = run_limited(test, &temporary("unused"));
    assert!(output.status.success(), "{:?} {stderr}", output.status);
    assert!(String::from_utf8_lossy(&output.stdout).contains("1 passed"));
}

/// Room for one stack of 1 GiB and for what a check reserves beside it, but not for a second stack.
const LIMIT_FOR_ONE_KIB: usize = 1900 << 10;

/// Room for two stacks, but not for what a check reserves too.
const LIMIT_FOR_TWO_KIB: usize = 2300 << 10;

/// Room for a check beside another stack.
const LIMIT_FOR_MORE_KIB: usize = 3584 << 10;

fn pass_limited_to(limit_kib: usize, test: &str) {
    let mut command = limited_to(limit_kib, test, &temporary("unused"));
    // Without this, each thread that allocates reserves an arena of 64 MiB of address space.
    let output = command.env("MALLOC_ARENA_MAX", "1").output().unwrap();
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(output.status.success(), "{:?} {stderr}", output.status);
    assert!(String::from_utf8_lossy(&output.stdout).contains("1 passed"));
}

/// A host that has the thread has it again when a check ends. Then others may take all the room that there is.
#[test]
fn the_reserved_thread_still_reads_after_a_check() {
    if is_limited() {
        assert_eq!(antt_facade::reserve_thread().count(), 0);
        assert!(check_good_file("reserved").0.is_accepted());

        let (keep, kept) = channel::<()>();
        let kept = Arc::new(Mutex::new(kept));
        let take = || {
            let kept = kept.clone();
            let wait = move || _ = kept.lock().unwrap().recv();
            Builder::new().stack_size(1 << 30).spawn(wait).is_ok()
        };
        // For a moment, the threads that free what the check held have some of that room.
        let (begun, mut taken, mut last) = (Instant::now(), 0, Instant::now());
        let is_waiting = |taken| taken == 0 && begun.elapsed() < Duration::from_secs(20);
        while is_waiting(taken) || last.elapsed() < Duration::from_secs(1) {
            match take() {
                true => (taken, last) = (taken + 1, Instant::now()),
                false => std::thread::sleep(Duration::from_millis(10)),
            }
        }
        assert!(taken > 0);
        assert_eq!(Parsed::new("f x").count(), 2);
        drop(keep);
        return;
    }
    pass_limited_to(LIMIT_FOR_MORE_KIB, "the_reserved_thread_still_reads_after_a_check");
}

/// A check reads some texts itself, here to see whether a snippet uses an import that gives a module terms. It has
/// threads for that, so it asks for no parser, which could be refused.
#[test]
fn a_check_reads_texts_on_its_own_threads() {
    if is_limited() {
        let threads = || std::fs::read_dir("/proc/self/task").unwrap().count();
        let before = threads();
        let report = check_import_with_terms();
        assert!(report.is_accepted(), "{}", report.error(0).message());

        // The threads that free what the check held end soon, but a parser would stay.
        let begun = Instant::now();
        while threads() > before {
            assert!(begun.elapsed() < Duration::from_secs(20), "a thread stays");
            std::thread::sleep(Duration::from_millis(10));
        }
        return;
    }
    pass_limited_to(LIMIT_FOR_MORE_KIB, "a_check_reads_texts_on_its_own_threads");
}

fn check_import_with_terms() -> antt_facade::Report {
    let path = |name| {
        let mut path = Path::default();
        path.push(name);
        path
    };
    let (mut project, mut files, mut module) = (Project::default(), Files::default(), Module::default());
    let text = "mod Terms (A : Type 1) where\n\nabbrev pub Given : Type 1\nGiven = A\n";
    files.add("Lib.antt", text, 0);
    project.add_files(&path("Terms"), files);

    module.define("It", Term::Universe(1), Term::snippet("Given", 0, 1, ""), false, 0);
    module.import_line(1, "from Terms (Type 0) use Given", "", 2);
    project.add_module(&path("Own"), module);
    antt_facade::check(project, temporary("imports").to_str().unwrap(), 2)
}

/// The reserved thread takes no room from a check, which reserves more than its stack.
#[test]
fn a_check_gets_the_room_of_the_reserved_thread() {
    if is_limited() {
        for _ in 0..3 {
            assert_eq!(antt_facade::reserve_thread().count(), 0);
            let (report, _) = check_good_file("room");
            assert!(report.is_accepted(), "{}", report.error(0).message());
            assert_eq!(Parsed::new("f x").count(), 2);
        }
        return;
    }
    for limit in [LIMIT_FOR_ONE_KIB, LIMIT_FOR_TWO_KIB] {
        pass_limited_to(limit, "a_check_gets_the_room_of_the_reserved_thread");
    }
}

/// Callers that come while the one parser thread is busy wait for it, rather than abort for want of a second one.
#[test]
fn texts_read_at_once_wait_for_the_one_thread_that_there_is() {
    let text = "f x ".repeat(2000);
    let count = move |text: &str| Parsed::new(text).count();
    if is_limited() {
        let expected = count(&text);
        std::thread::scope(|threads| {
            for _ in 0..4 {
                threads.spawn(|| (0..100).for_each(|_| assert_eq!(count(&text), expected)));
            }
        });
        return;
    }

    pass_limited_to(LIMIT_FOR_ONE_KIB, "texts_read_at_once_wait_for_the_one_thread_that_there_is");
}

/// A pipe that takes not one byte more, and that is again one at which a write waits. (Nothing here may be unsafe, so
/// a socket's method sets the flag, which works for any descriptor.)
fn full_pipe() -> (PipeReader, PipeWriter) {
    let set_nonblocking = |pipe: PipeWriter, is_on| {
        let socket = UnixStream::from(OwnedFd::from(pipe));
        socket.set_nonblocking(is_on).unwrap();
        PipeWriter::from(OwnedFd::from(socket))
    };
    let (reader, writer) = std::io::pipe().unwrap();
    let mut writer = set_nonblocking(writer, true);
    for size in [4096, 1] {
        let why = loop {
            if let Err(why) = writer.write(&[b'.'; 4096][..size]) {
                break why;
            }
        };
        assert_eq!(why.kind(), ErrorKind::WouldBlock);
    }
    (reader, set_nonblocking(writer, false))
}

/// The imports are assumed to end, whatever becomes of standard error. Here it is a pipe that is full and that nobody
/// reads, though its reader stays.
#[test]
fn a_full_standard_error_does_not_hold_up_the_abort() {
    if is_limited() {
        let begun = Instant::now();
        std::thread::spawn(move || {
            loop {
                println!("beat {}", begun.elapsed().as_millis());
                std::thread::sleep(Duration::from_millis(20));
            }
        });
        let count = Parsed::new("f x").count();
        std::fs::write(std::env::var_os(RESULT).unwrap(), count.to_string()).unwrap();
        return;
    }

    let (reader, writer) = full_pipe();
    let result = temporary("full-result");
    let mut command = limited("a_full_standard_error_does_not_hold_up_the_abort", &result);
    let begun = Instant::now();
    let mut child = command.stdout(Stdio::piped()).stderr(writer).spawn().unwrap();
    let status = loop {
        match child.try_wait().unwrap() {
            Some(status) => break Some(status),
            None if begun.elapsed() > Duration::from_secs(20) => break None,
            None => std::thread::sleep(Duration::from_millis(20)),
        }
    };
    if status.is_none() {
        child.kill().unwrap();
    }
    let output = child.wait_with_output().unwrap();
    drop(reader);
    let status = status.expect("it still waits after 20 seconds");
    assert_eq!(status.signal(), Some(SIGABRT));
    assert!(!result.exists());

    // The alarm waits for a second. An abort that came at once would mean that the write didn't wait, and would show
    // nothing. The last beat tells, and not the end of the process, which may first have its core dumped.
    let said = String::from_utf8_lossy(&output.stdout);
    let last = said.lines().filter_map(|it| it.strip_prefix("beat ")).next_back();
    let last: u64 = last.map_or(0, |it| it.parse().unwrap());
    assert!(last >= 500, "the abort began after {last} ms, so the write didn't wait");
}
