//! `ui`: tools for markup, reading standard input and writing standard output.
//!
//!     ui < page.html > page.rs     HTML as `markup!` source; what the markup
//!                                  cannot carry is listed on standard error
//!     ui fmt < page.rs > page.rs   every `markup!` in a Rust file laid out;
//!                                  invocations left as written are listed
//!     ui lint [FILE...]            hook and server-only reference findings,
//!                                  one `path:line:column:` line each (standard
//!                                  input without files); exit 1 if any
//!     ui component-registry list REGISTRY
//!     ui component-registry add REGISTRY NAME PROJECT

use std::io::Write;
use std::io::Read;
use std::path::Path;
use ui::render::shown_name;

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = ui::print(&text, &mut std::io::stdout().lock()) {
        let _ = writeln!(std::io::stderr(), "ui: {error}");
        std::process::exit(1);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("lint") && args.len() > 1 {
        let mut found = false;
        for path in &args[1..] {
            match std::fs::read_to_string(path) {
                Ok(source) => {
                    let report = ui::lint::report(path, &source);
                    found |= !report.is_empty();
                    answer(report.to_string());
                }
                Err(error) => {
                    let _ = writeln!(std::io::stderr(), "ui: cannot read {}: {error}", shown_name(path));
                    std::process::exit(2);
                }
            }
        }
        std::process::exit(i32::from(found));
    }
    if args.first().map(String::as_str) == Some("component-registry") {
        component_registry(&args[1..]);
        return;
    }
    let mut input = String::new();
    if let Err(error) = std::io::stdin().read_to_string(&mut input) {
        let _ = writeln!(std::io::stderr(), "ui: cannot read standard input: {error}");
        std::process::exit(1);
    }
    match args.first().map(String::as_str) {
        None | Some("html") => {
            let translation = ui::html::to_markup(&input);
            answer(translation.code);
            for flag in &translation.flags {
                let _ = writeln!(std::io::stderr(), "ui: {flag:?}");
            }
        }
        Some("fmt") => {
            let formatted = ui::format::format(&input);
            answer(formatted.text);
            for line in &formatted.skipped {
                let _ = writeln!(std::io::stderr(), "ui: line {line}: markup! left as written");
            }
        }
        Some("lint") => {
            let report = ui::lint::report("<stdin>", &input);
            answer(report.to_string());
            std::process::exit(i32::from(!report.is_empty()));
        }
        Some(other) => {
            let _ = writeln!(std::io::stderr(), "ui: unknown command {other:?}; use `html` (the default), `fmt`, `lint` or `component-registry`");
            std::process::exit(2);
        }
    }
}

fn component_registry(args: &[String]) {
    let words: Vec<&str> = args.iter().map(String::as_str).collect();
    match words.as_slice() {
        ["list", registry] => match ui::registry::list(Path::new(registry)) {
            Ok(names) => {
                for name in names {
                    answer(format!("{}\n", shown_name(&name)));
                }
            }
            Err(error) => registry_error(error),
        },
        ["add", registry, name, project] => {
            match ui::registry::install(Path::new(registry), name, Path::new(project)) {
                Ok(path) => answer(format!("{}\n", shown_name(&path.display().to_string()))),
                Err(error) => registry_error(error),
            }
        }
        _ => {
            let _ = writeln!(std::io::stderr(), "usage: ui component-registry list REGISTRY\n       ui component-registry add REGISTRY NAME PROJECT");
            std::process::exit(2);
        }
    }
}

fn registry_error(error: std::io::Error) -> ! {
    let _ = writeln!(std::io::stderr(), "ui: {}", shown_name(&error.to_string()));
    std::process::exit(1);
}
