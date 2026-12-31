// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! The PROJECT FILE is replaced while a command on one of its libraries' folders runs. The command goes by the file as it stood when the
//! folder was looked up in it: it never checks another folder than the one that it was given. Through the built binary.
#![cfg(target_os = "linux")] // (`/proc` shows when the file is open)

mod common;

use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};

/// A project whose sources are in `src`, where a body is ill typed. In `other` lies a library with no fault. `src.json` and `other.json`
/// are the project files that name the one and the other. They are long, so that a read of one takes a while.
fn project() -> PathBuf {
    let root = option_env!("CARGO_TARGET_TMPDIR")
        .map_or_else(std::env::temp_dir, PathBuf::from)
        .join(format!("antt-test-project-replaced-{}", common::unique()));
    let blanks = " ".repeat(16 << 20);
    for (folder, body) in [("src", "Type 1"), ("other", "Type 0")] {
        std::fs::create_dir_all(root.join(folder)).expect("a folder");
        let text = format!("pub t : Type 1\nt = {body}\n");
        std::fs::write(root.join(folder).join("Lib.antt"), text).expect("a file");
        let text = format!("{{\"name\": \"lib\", {blanks}\"src\": \"{folder}\"}}");
        std::fs::write(root.join(format!("{folder}.json")), text).expect("a file");
    }
    root
}

/// Makes `at` the project file that names `folder`, in one step. (By a link: a file system may first write out a new file that is
/// renamed over another, and the command would long be past its reads.)
fn put(root: &Path, folder: &str, at: &Path) {
    let link = root.join("link");
    let _ = std::fs::remove_file(&link);
    std::fs::hard_link(root.join(format!("{folder}.json")), &link).expect("a link");
    std::fs::rename(link, at).expect("moved into place");
}

/// Waits until `run` has opened the file at `file` for the `nth` time. `false`: it ended before.
fn has_opened(run: &mut Child, file: &Path, nth: usize) -> bool {
    let open_files = format!("/proc/{}/fd", run.id());
    let (mut times, mut was_open) = (0, false);
    while run.try_wait().expect("waited for").is_none() {
        let links = std::fs::read_dir(&open_files).into_iter().flatten();
        let is_open = (links.flatten())
            .any(|it| std::fs::read_link(it.path()).is_ok_and(|leads_to| leads_to == file));
        times += usize::from(is_open && !was_open);
        if times == nth {
            return true;
        }
        was_open = is_open;
    }
    false
}

/// `antt COMMAND` on the library in `folder` of the project at `root`. `antt interface` writes `root/lib.iantt`.
fn command(command: &str, root: &Path, folder: &str) -> Command {
    let mut run = Command::new(common::antt_program());
    run.env("ANTT_CACHE_DIR", root.join("cache"))
        .arg(command)
        .arg(root.join(folder))
        .args((command == "interface").then(|| root.join("lib.iantt")))
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    run
}

/// Runs `antt COMMAND` on `src`, and replaces the project file while it is open for the `nth` time. `None`: the command never had it open
/// that often, in as many as `tries` runs. (A look at `/proc` can come too late for a read that was there.)
fn replaced_at(name: &str, root: &Path, nth: usize, tries: usize) -> Option<std::process::Output> {
    let file = root.join("antt-project.json");
    (0..tries).find_map(|_| {
        put(root, "src", &file);
        let mut run = command(name, root, "src").spawn().expect("antt runs");
        let replaced = has_opened(&mut run, &file, nth);
        if replaced {
            put(root, "other", &file);
        }
        let run = run.wait_with_output().expect("antt ends");
        replaced.then_some(run)
    })
}

#[test]
fn a_folder_is_checked_by_the_project_file_in_which_it_was_found() {
    let root = project().canonicalize().expect("a folder");
    let (file, interface) = (root.join("antt-project.json"), root.join("lib.iantt"));
    // (with each, the read in which the folder is looked up. Before it, `check` and `report` look for native extensions in the file.)
    for (name, looked_up) in [("check", 2), ("report", 2), ("interface", 1)] {
        // (`other` is accepted, so a command that turns to it says yes)
        put(&root, "other", &file);
        let of_other = command(name, &root, "other").output().expect("antt runs");
        let said = common::said(&of_other.stderr);
        assert!(of_other.status.success(), "`antt {name}`: {said}");
        let _ = std::fs::remove_file(&interface);
        for nth in 1..=looked_up + 1 {
            // (there should be no read after the lookup, so one run is enough to look for it)
            let tries = if nth > looked_up { 1 } else { 20 };
            let Some(run) = replaced_at(name, &root, nth, tries) else {
                assert!(
                    nth > looked_up,
                    "`antt {name} src`: the project file was not seen open {nth} times"
                );
                continue;
            };
            // (1: `src` was checked, and refused. 2: the new file has no library in `src`.)
            assert!(
                matches!(run.status.code(), Some(1 | 2)) && !interface.exists(),
                "`antt {name} src`, the project file replaced at read {nth}: {}\n{}{}",
                run.status,
                common::said(&run.stdout),
                common::said(&run.stderr)
            );
        }
    }
    let _ = std::fs::remove_dir_all(root);
}
