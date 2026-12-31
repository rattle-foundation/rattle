// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `ui_pwa DIR NAME SHELL FILE...`: writes `manifest.webmanifest` and
//! `sw.js` into DIR for an app named NAME that keeps FILE... (paths under
//! DIR) offline, with SHELL, one of them, the page shown when a navigation
//! finds no network.

use std::io::Write;
use std::path::Path;

use ui_pwa::{write, Manifest};

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = ui_pwa::print(&text, &mut std::io::stdout().lock()) {
        let _ = writeln!(std::io::stderr(), "ui_pwa: {error}");
        std::process::exit(1);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [dir, name, shell, files @ ..] = args.as_slice() else {
        let _ = writeln!(std::io::stderr(), "usage: ui_pwa DIR NAME SHELL FILE...");
        std::process::exit(2);
    };
    let files: Vec<&str> = files.iter().map(String::as_str).collect();
    match write(Path::new(dir), &Manifest::new(name), shell, &files) {
        Ok(written) => {
            for path in written {
                answer(format!("{}\n", path.display()));
            }
        }
        Err(e) => {
            let _ = writeln!(std::io::stderr(), "ui_pwa: {e:?}");
            std::process::exit(1);
        }
    }
}
