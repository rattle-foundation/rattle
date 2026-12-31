// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Running the C compiler: once for the header's text, and once so that it
//! checks what was understood of it.

use std::io::{ErrorKind, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use crate::{lex, write};

pub struct Options {
    pub header: String,
    /// More files whose declarations are wanted, by the end of their paths.
    pub allowlist: Vec<String>,
    /// Arguments for the C compiler, such as `-Iinclude`.
    pub compiler: Vec<String>,
}

/// The command line after the program's name: the options, and the output's path if there is one.
pub fn arguments(words: &[String]) -> Result<(Options, Option<String>), String> {
    let mut options = Options { header: String::new(), allowlist: Vec::new(), compiler: Vec::new() };
    let mut output = None;
    let mut at = 0;
    while at < words.len() {
        let word = words[at].as_str();
        at += 1;
        match word {
            "--" => {
                options.compiler = words[at..].to_vec();
                break;
            }
            "-o" | "--output" | "--allowlist-file" => {
                let Some(value) = words.get(at) else { return Err(format!("{word} needs a file")) };
                at += 1;
                if word == "--allowlist-file" {
                    options.allowlist.push(value.clone());
                } else {
                    output = Some(value.clone());
                }
            }
            _ if word.starts_with('-') => return Err(format!("unknown option {word}")),
            _ if !options.header.is_empty() => return Err("more than one header".to_string()),
            _ => options.header = word.to_string(),
        }
    }
    if options.header.is_empty() { Err("no header".to_string()) } else { Ok((options, output)) }
}

/// Whether `path` is `wanted`, or ends with it at a folder's edge.
pub fn ends_with(path: &str, wanted: &str) -> bool {
    match path.strip_suffix(wanted) {
        Some(before) => before.is_empty() || before.ends_with('/') || before.ends_with('\\'),
        None => false,
    }
}

/// How long a run of the compiler may take, and how much it may write. A few macros that each use the
/// one before twice expand without end.
const TIME: Duration = Duration::from_secs(120);
const MOST: usize = 64 << 20;

/// The first bytes of what it says of errors that are kept.
const SAID: u64 = 64 << 10;

/// The address space that the compiler may take, on Linux: 8 GB in KiB.
const SPACE: u64 = 8 << 20;

/// The memory that the compiler and what it starts may commit together, on Windows.
#[cfg(windows)]
const COMMITTED: u64 = 8 << 30;

/// What `program` writes, if it ends in `time` and writes at most `most` bytes. Else it is killed. A
/// compiler's driver runs the compiler as a program of its own. On Windows it is in a job object with
/// the driver, so the kill reaches it, and the job limits their memory. On Unix a shell first limits
/// the processor time and the memory, and both hand that on to what they start. (A process group would
/// reach it too, but Rattle's std has none.)
pub(crate) fn bounded(program: &str, arguments: &[&str], folder: Option<&Path>, time: Duration, most: usize) -> Result<Output, String> {
    let mut command = if cfg!(unix) {
        let mut shell = Command::new("sh");
        let limits = format!("ulimit -t {}; ulimit -v {SPACE} 2>/dev/null; exec \"$0\" \"$@\"", time.as_secs().max(1));
        shell.args(["-c", limits.as_str(), program]);
        shell
    } else {
        Command::new(program)
    };
    command.args(arguments);
    if let Some(folder) = folder {
        command.current_dir(folder);
    }
    // The job ends what is left of the program when it goes, also when this process is killed.
    #[cfg(windows)]
    let job = {
        use std::os::windows::process::CommandExt;
        command.creation_flags(foreign::job::SUSPENDED);
        foreign::job::Job::new(usize::try_from(COMMITTED).unwrap_or(usize::MAX)).map_err(|error| error.to_string())?
    };
    let mut child = command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|error| error.to_string())?;
    #[cfg(windows)]
    if let Err(error) = job.start(&child) {
        let _ = child.kill();
        let _ = child.wait();
        return Err(error.to_string());
    }
    let (sender, read) = mpsc::channel();
    if let Some(out) = child.stdout.take() {
        let sender = sender.clone();
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            let _ = out.take(most as u64 + 1).read_to_end(&mut bytes);
            let _ = sender.send((true, bytes));
        });
    }
    if let Some(mut errors) = child.stderr.take() {
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            let _ = (&mut errors).take(SAID).read_to_end(&mut bytes);
            // The rest is read too, so that the compiler is not kept waiting.
            let _ = std::io::copy(&mut errors, &mut std::io::sink());
            let _ = sender.send((false, bytes));
        });
    }
    let start = Instant::now();
    let (mut stdout, mut stderr) = (None, None);
    let ended = loop {
        match read.recv_timeout(Duration::from_millis(5)) {
            Ok((true, bytes)) if bytes.len() > most => break Err(format!("it wrote more than {most} bytes")),
            Ok((true, bytes)) => stdout = Some(bytes),
            Ok((false, bytes)) => stderr = Some(bytes),
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => std::thread::sleep(Duration::from_millis(1)),
        }
        if stdout.is_some() && stderr.is_some() {
            match child.try_wait() {
                Ok(Some(status)) => break Ok(status),
                Ok(None) => {}
                Err(error) => break Err(error.to_string()),
            }
        }
        if start.elapsed() >= time {
            break Err(format!("it did not end in {} seconds", time.as_secs()));
        }
    };
    match ended {
        Ok(status) => Ok(Output { status, stdout: stdout.unwrap_or_default(), stderr: stderr.unwrap_or_default() }),
        Err(reason) => {
            #[cfg(windows)]
            job.end();
            let _ = child.kill();
            let _ = child.wait();
            Err(reason)
        }
    }
}

fn compiler() -> String {
    std::env::var("CC").unwrap_or_else(|_| "cc".to_string())
}

/// The first lines of what the compiler said.
fn said(errors: &[u8]) -> String {
    let text = String::from_utf8_lossy(errors).to_string();
    text.lines().take(20).collect::<Vec<&str>>().join("\n")
}

/// Whether a wanted file has any declaration, and isn't only a list of `#include`s.
fn written_anything(source: &lex::Source, wanted: &dyn Fn(&str) -> bool) -> bool {
    let has = |file: usize| wanted(&source.files[file]);
    source.tokens.iter().any(|token| has(token.file)) || source.macros.iter().any(|one| has(one.file) && !one.body.is_empty())
}

pub fn generate(options: &Options) -> Result<write::Written, String> {
    let compiler = compiler();
    if !Path::new(&options.header).is_file() {
        return Err(format!("{}: no such file", options.header));
    }
    let mut arguments: Vec<&str> = options.compiler.iter().map(String::as_str).collect();
    arguments.extend(["-E", "-dD", "-x", "c", options.header.as_str()]);
    let read = bounded(&compiler, &arguments, None, TIME, MOST).map_err(|error| format!("{compiler}: {error}"))?;
    if !read.status.success() {
        return Err(format!("{compiler} can't read the header:\n{}", said(&read.stderr)));
    }
    let text = String::from_utf8_lossy(&read.stdout).to_string();
    let source = lex::read(&text);
    let wanted = |file: &str| file == options.header || options.allowlist.iter().any(|end| ends_with(file, end));
    for end in &options.allowlist {
        if !source.files.iter().any(|file| ends_with(file, end)) {
            return Err(format!("the header doesn't include {end}"));
        }
    }
    if !written_anything(&source, &wanted) {
        return Err(format!(
            "{} declares nothing itself, so name the files that do with --allowlist-file. It includes:\n{}",
            options.header,
            source.files.iter().filter(|file| file.contains('/')).cloned().collect::<Vec<String>>().join("\n")
        ));
    }
    let title = Path::new(&options.header).file_name().map(|name| name.to_string_lossy().to_string()).unwrap_or_default();
    let written = write::module(&source, &wanted, &title);
    check(&compiler, options, &written.check)?;
    Ok(written)
}

/// A new folder of our own, so that no one else's file is read or written in its place.
fn scratch() -> Result<PathBuf, String> {
    let mut last = String::new();
    for attempt in 0..100 {
        let folder = std::env::temp_dir().join(format!("bindgen-{}-{attempt}", std::process::id()));
        match std::fs::create_dir(&folder) {
            Ok(()) => return Ok(folder),
            Err(error) => last = format!("{}: {error}", folder.display()),
        }
    }
    Err(last)
}

/// Asks the C compiler whether each size, offset and constant is the one written.
fn check(compiler: &str, options: &Options, assertions: &str) -> Result<(), String> {
    let folder = scratch()?;
    let file = folder.join("check.c");
    let assertions = format!("_Static_assert(sizeof(long) == 8 && sizeof(void *) == 8, \"a system with 64-bit longs\");\n{assertions}");
    let done = std::fs::write(&file, assertions).map_err(|error| format!("{}: {error}", file.display())).and_then(|()| {
        let file = file.to_str().ok_or_else(|| format!("{}: not a name in plain text", file.display()))?;
        let mut arguments: Vec<&str> = options.compiler.iter().map(String::as_str).collect();
        arguments.extend(["-w", "-fsyntax-only", "-include", options.header.as_str(), "-x", "c", file]);
        bounded(compiler, &arguments, None, TIME, MOST)
            .map_err(|error| format!("{compiler}: {error}"))
    });
    let _ = std::fs::remove_dir_all(&folder);
    let done = done?;
    if done.status.success() {
        return Ok(());
    }
    Err(format!("{compiler} doesn't agree with what was read, so nothing is written:\n{}", said(&done.stderr)))
}

/// Writes `text` to `out`. A reader that has gone, such as `head` when it has its lines, has what it
/// wanted: that is no error.
pub fn print(text: &str, out: &mut impl Write) -> Result<(), String> {
    match out.write_all(text.as_bytes()).and_then(|()| out.flush()) {
        Err(error) if error.kind() != ErrorKind::BrokenPipe => Err(format!("can't write to standard output: {error}")),
        _ => Ok(()),
    }
}
