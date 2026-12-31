// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `app new NAME`, `app serve [DIR] [--port N]`, `app bundle [DIR] [--out
//! OUT]`: creates, serves and bundles a web app; `app package PROGRAM` makes a
//! macOS app, or with `--deb` a Linux package (the library explains each). `app completions SHELL` prints the
//! script that completes these in a shell. `app doctor` looks for the tools a
//! build needs.

use std::io::Write;
use std::path::Path;

use app::args::{self, Command};

fn fail(message: String) -> ! {
    let _ = writeln!(std::io::stderr(), "app: {message}");
    std::process::exit(1);
}

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = app::run::print(&text, &mut std::io::stdout().lock()) {
        fail(error);
    }
}

fn main() {
    let words = args::words(std::env::args_os().skip(1)).unwrap_or_else(|e| {
        let _ = writeln!(std::io::stderr(), "app: {e}");
        std::process::exit(2);
    });
    let words: Vec<&str> = words.iter().map(String::as_str).collect();
    let command = args::parse(&words).unwrap_or_else(|e| {
        let _ = writeln!(std::io::stderr(), "app: {e}\n{}", args::USAGE);
        std::process::exit(2);
    });
    match command {
        Command::Help => answer(format!("{}\n\n{}\n", args::USAGE, args::HELP)),
        Command::Completions { shell } => answer(app::complete::script(shell)),
        Command::Doctor => {
            let findings = app::run::doctor().unwrap_or_else(|e| fail(e));
            answer(app::doctor::report(&findings));
            if !app::doctor::healthy(&findings) {
                std::process::exit(1);
            }
        }
        Command::New { name } => {
            let folder = app::run::create(Path::new("."), &name).unwrap_or_else(|e| fail(format!("{name}: {e}")));
            answer(format!("created {}; next: app serve {name}\n", folder.display()));
        }
        Command::Serve { dir, port } => {
            if let Err(e) = app::run::serve(Path::new(&dir), port) {
                fail(e.to_string());
            }
        }
        Command::Package { program, config, out, sign, dmg } => {
            let ask = app::run::Package {
                program: Path::new(&program),
                config: Path::new(&config),
                out: Path::new(&out),
                sign: sign.as_deref(),
                dmg,
            };
            let made = app::run::package(&ask).unwrap_or_else(|e| fail(e));
            for path in [Some(&made.app), made.dmg.as_ref()].into_iter().flatten() {
                answer(format!("wrote {}\n", path.display()));
            }
            if !made.signed {
                answer("not signed: that needs macOS, and Macs with Apple silicon run only signed programs\n".to_string());
            }
        }
        Command::Deb { program, config, out } => {
            let made = app::run::deb(Path::new(&program), Path::new(&config), Path::new(&out)).unwrap_or_else(|e| fail(e));
            answer(format!("wrote {}\n", made.display()));
        }
        Command::Bundle { dir, out } => {
            let bundled = app::run::bundle(Path::new(&dir), out.as_deref().map(Path::new)).unwrap_or_else(|e| fail(e));
            for page in &bundled.pages {
                answer(format!("{page}\n"));
            }
            for (name, hashed) in bundled.manifest.iter() {
                answer(format!("assets/{name} assets/{hashed}\n"));
            }
            answer(format!("wrote {}\n", bundled.out.display()));
        }
    }
}
