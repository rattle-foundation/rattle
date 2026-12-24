// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// cargo-rattle.exe: starts the Python program `cargo-rattle` that is beside it, so that `cargo rattle ...`
// works on Windows. Cargo looks on PATH for a file named cargo-rattle.exe and for nothing else (a .cmd, a
// .bat or a .py is not found), so something with that name has to be a program. This is the smallest one:
//
//     rustc --edition 2021 -O -C panic=abort windows\launcher.rs -o cargo-rattle.exe
//
// It looks for Python in `python\python.exe` beside it (a Python that is unpacked there), then the `py`
// launcher, then `python` in the absolute folders of PATH (never the current folder), and passes every
// argument on. A `py` that knows no Python, or none from 3.11 on, is passed over for a `python.exe` when
// there is one. That is decided by a probe (`py -3 -c ...`) before the real run, never by the exit code of
// the run: `cargo-rattle run` hands on the exit code of the user's program, which must run once. The probe is
// made only when there is a `python.exe` to fall back to. One outside `WindowsApps` is known by its name,
// with nothing started. If there is none, the one in `WindowsApps` is started to see whether it is a Python,
// and `py` is probed only if it is. Only an exit code of 0 counts as a pass (a crash ends with a negative
// code). Python's own Ctrl+C handling does the work, so this program ignores Ctrl+C and waits.
use std::env;
use std::path::{Path, PathBuf};
use std::process::{exit, Command, Stdio};

#[cfg(windows)]
mod console {
    #[link(name = "kernel32")]
    extern "system" {
        fn SetConsoleCtrlHandler(
            handler: Option<unsafe extern "system" fn(u32) -> i32>,
            add: i32,
        ) -> i32;
    }

    /// A null handler with `add` set makes this process ignore Ctrl+C (CTRL_C_EVENT); the child gets it.
    pub fn ignore_ctrl_c() {
        // (address: none is taken; a null function pointer is the documented way to ignore Ctrl+C)
        unsafe {
            SetConsoleCtrlHandler(None, 1);
        }
    }
}

#[cfg(not(windows))]
mod console {
    pub fn ignore_ctrl_c() {}
}

fn is_store_folder(file: &Path) -> bool {
    file.to_string_lossy().replace('/', "\\").to_lowercase().contains("\\windowsapps\\")
}

fn runs_python(file: &Path, first: &[&str]) -> bool {
    Command::new(file)
        .args(first)
        .args(["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
}

#[derive(Clone, Copy, PartialEq)]
enum Look {
    /// Is such a file there? Starts nothing.
    Name,
    /// The same, but not in a `WindowsApps` folder. Starts nothing.
    NameOutsideStore,
    /// Also starts a program in a `WindowsApps` folder, to see whether it is a Python.
    Run,
}

fn on_path(name: &str, first: &[&str], look: Look) -> Option<PathBuf> {
    let paths = env::var_os("PATH")?;
    for folder in env::split_paths(&paths) {
        // An empty or relative entry means the current folder, where a cloned project could put
        // its own program: only an absolute entry counts.
        if !folder.is_absolute() {
            continue;
        }
        let file = folder.join(name);
        // The Microsoft Store's stand-in for python.exe only opens the Store: it is no Python. A Python that was
        // installed from the Store is in the same folder, so a program there is taken only if it runs code.
        let taken = match look {
            Look::Name => true,
            Look::NameOutsideStore => !is_store_folder(&file),
            Look::Run => !is_store_folder(&file) || runs_python(&file, first),
        };
        if file.is_file() && taken {
            return Some(file);
        }
    }
    None
}

fn python(here: &Path) -> Option<(PathBuf, Vec<&'static str>)> {
    let own = here.join("python").join("python.exe");
    if own.is_file() {
        return Some((own, vec![]));
    }
    let Some(py) = on_path("py.exe", &["-3"], Look::Run) else {
        return on_path("python.exe", &[], Look::Run).map(|p| (p, vec![]));
    };
    // `py` is probed only when there is a python.exe to fall back to, and a python.exe is started only when that
    // is needed to know. One outside `WindowsApps` is known by its name. If there is none, the one in `WindowsApps`
    // is started to see whether it is a Python (the Store's stand-in is not), as before the probe existed.
    let has_fallback = on_path("python.exe", &[], Look::NameOutsideStore).is_some()
        || on_path("python.exe", &[], Look::Run).is_some();
    if has_fallback && !runs_python(&py, &["-3"]) {
        if let Some(plain) = on_path("python.exe", &[], Look::Run) {
            return Some((plain, vec![]));
        }
    }
    Some((py, vec!["-3"]))
}

fn main() {
    let exe = env::current_exe().unwrap_or_else(|e| {
        eprintln!("cargo-rattle: cannot tell where it is: {e}");
        exit(1)
    });
    let here = exe.parent().unwrap_or(Path::new("."));
    let script = here.join("cargo-rattle");
    if !script.is_file() {
        eprintln!(
            "cargo-rattle: {} is missing: keep cargo-rattle.exe and the file cargo-rattle together",
            script.display()
        );
        exit(1);
    }
    let Some((python, first)) = python(here) else {
        eprintln!("cargo-rattle: this needs Python 3.11 or later, and there is none on PATH. Install it from https://www.python.org/downloads/ (tick \"Add python.exe to PATH\"), or unpack Python into the folder `python` beside cargo-rattle.exe.");
        exit(1)
    };
    console::ignore_ctrl_c();
    let status = Command::new(&python)
        .args(first)
        .arg(&script)
        .args(env::args_os().skip(1))
        .status();
    match status {
        Ok(status) => exit(status.code().unwrap_or(1)),
        Err(e) => {
            eprintln!("cargo-rattle: could not start {}: {e}", python.display());
            exit(1)
        }
    }
}
