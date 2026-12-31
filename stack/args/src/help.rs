// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The text of `--help`, made from the command.

use crate::spec::{Arg, Command, Kind};

/// The `usage:` lines: this command, and each of its subcommands.
pub(crate) fn usage(command: &Command, path: &str) -> String {
    let mut lines = Vec::new();
    let mut own = path.to_string();
    if command.args.iter().any(|a| a.kind != Kind::Positional && !a.required) {
        own.push_str(" [options]");
    }
    for arg in command.args.iter().filter(|a| a.required && a.kind != Kind::Positional) {
        own.push_str(&format!(" {}", arg.written()));
    }
    for arg in command.args.iter().filter(|a| a.kind == Kind::Positional) {
        own.push_str(&format!(" {}{}", placed(arg), if arg.repeated { "..." } else { "" }));
    }
    let dispatches = !command.commands.is_empty() && !command.args.iter().any(|a| a.kind == Kind::Positional);
    if dispatches {
        own.push_str(" <command>");
    }
    lines.push(own);
    if !dispatches {
        for sub in &command.commands {
            lines.push(format!("{path} {} ...", sub.name));
        }
    }
    format!("usage: {}", lines.join("\n       "))
}

/// A positional as usage and help write it: `<FILE>`, or `[FILE]` where it may be left out.
fn placed(arg: &Arg) -> String {
    if arg.required { arg.written() } else { format!("[{}]", arg.name) }
}

/// The widest that the first column of help grows. A longer name has its text on the next line, so that one long name
/// does not push every other text to the right edge of a narrow terminal.
const COLUMN: usize = 30;

/// Two columns, the second lined up.
fn table(out: &mut String, title: &str, rows: &[(String, String)]) {
    if rows.is_empty() {
        return;
    }
    let width = rows.iter().map(|(left, _)| left.chars().count()).filter(|&n| n <= COLUMN).max().unwrap_or(0);
    out.push_str(&format!("\n\n{title}:"));
    for (left, right) in rows {
        let indent = format!("\n  {:width$}  ", "");
        let text = right.replace('\n', &indent);
        let beside = text.is_empty() || left.chars().count() <= width;
        let line = if beside { format!("\n  {left:width$}  {text}") } else { format!("\n  {left}{indent}{text}") };
        out.push_str(line.trim_end());
    }
}

fn described(arg: &Arg) -> String {
    let mut text = arg.help.clone();
    if let Some(default) = &arg.default {
        let gap = if text.is_empty() { "" } else { " " };
        text.push_str(&format!("{gap}[default: {default}]"));
    }
    if !arg.allowed.is_empty() {
        let gap = if text.is_empty() { "" } else { " " };
        text.push_str(&format!("{gap}[possible values: {}]", arg.allowed.join(", ")));
    }
    text
}

/// `options` are the command's flags and options, with the built-in ones.
pub(crate) fn help(command: &Command, path: &str, options: &[Arg]) -> String {
    let mut out = String::new();
    if !command.about.is_empty() {
        out.push_str(&command.about);
        out.push_str("\n\n");
    }
    out.push_str(&usage(command, path));
    let commands: Vec<_> = command.commands.iter().map(|c| (c.name.clone(), c.about.clone())).collect();
    table(&mut out, "commands", &commands);
    let positionals: Vec<_> =
        command.args.iter().filter(|a| a.kind == Kind::Positional).map(|a| (placed(a), described(a))).collect();
    table(&mut out, "arguments", &positionals);
    let rows: Vec<_> = options
        .iter()
        .map(|a| {
            let short = a.short.map_or("    ".to_string(), |c| format!("-{c}, "));
            (format!("{short}{}", a.written()), described(a))
        })
        .collect();
    table(&mut out, "options", &rows);
    out
}
