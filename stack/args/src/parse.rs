// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! From the words to `Matches`: the table for `scan`, what its pieces mean, and the message for each mistake.
//!
//! The properties it keeps, tested in `tests.rs`: the first mistake of the line is the one reported; `--help` and
//! `--version` answer when they come before it; an option given twice is refused unless it is repeated; defaults and
//! required arguments are applied last.

use std::ffi::{OsStr, OsString};

use crate::Stop;
use crate::help;
use crate::matches::{Given, Matches};
// `command` says which of the names a word is; an argument's allowed values are names like a subcommand's.
use crate::scan::{Fault, Piece, Role, Rule, command as named, scan};
use crate::spec::{Arg, Command, Kind};

impl Command {
    /// Reads the words of a command line, without the program's own name.
    pub fn parse<I>(&self, words: I) -> Result<Matches, Stop>
    where
        I: IntoIterator,
        I::Item: Into<OsString>,
    {
        let words: Vec<OsString> = words.into_iter().map(Into::into).collect();
        let bytes: Vec<Vec<u8>> = words.iter().map(|w| w.as_encoded_bytes().to_vec()).collect();
        read(self, &self.name, &words, &bytes, None)
    }
}

/// The options of `command`, with `--help` and `--version` where it declares no such name itself.
fn options(command: &Command) -> Vec<Arg> {
    let mut all: Vec<Arg> = command.args.iter().filter(|a| a.kind != Kind::Positional).cloned().collect();
    let mut builtin = |name: &str, letter: char, help: &str| {
        if command.args.iter().any(|a| a.name == name) {
            return;
        }
        let taken = command.args.iter().any(|a| a.short == Some(letter));
        let arg = Arg::flag(name).help(help).repeated();
        all.push(if taken { arg } else { arg.short(letter) });
    };
    builtin("help", 'h', "print this help");
    if command.version.is_some() {
        builtin("version", 'V', "print the version");
    }
    all
}

/// A command above the one that is being read, with the name of the subcommand that the line goes on with.
struct Above<'a> {
    command: &'a Command,
    path: &'a str,
    next: &'a str,
    up: Option<&'a Above<'a>>,
}

fn read(
    command: &Command,
    path: &str,
    words: &[OsString],
    bytes: &[Vec<u8>],
    above: Option<&Above>,
) -> Result<Matches, Stop> {
    let options = options(command);
    let rules: Vec<Rule> = options
        .iter()
        .map(|a| Rule {
            long: a.name.as_bytes().to_vec(),
            short: a.short.map_or(0, |c| c as u8),
            value: a.kind == Kind::Option,
        })
        .collect();
    let names: Vec<Vec<u8>> = command.commands.iter().map(|c| c.name.as_bytes().to_vec()).collect();
    let positionals: Vec<&Arg> = command.args.iter().filter(|a| a.kind == Kind::Positional).collect();
    let scanned = scan(bytes, &rules, &names, !positionals.is_empty());

    let mut matches = Matches {
        path: path.to_string(),
        usage: help::usage(command, path),
        given: command.args.iter().map(|a| Given { arg: a.clone(), count: 0, values: Vec::new() }).collect(),
        command: None,
    };
    let mut arguments = Vec::new();
    let mut named = None;
    for &Piece { word, from, role } in &scanned.pieces {
        match role {
            Role::Argument => arguments.push(word),
            Role::End | Role::Name(_) => {}
            Role::Command(c) => named = Some(&command.commands[c]),
            Role::Flag(r) | Role::Value(r) => {
                let arg = &options[r];
                let builtin = !command.args.iter().any(|a| a.name == arg.name);
                // The core names `-h` before it sees the `=` behind it: `-h=1` is refused, as `--help=1` is.
                let valued = matches!(scanned.fault, Some((Fault::TakesNoValue(f), at, _)) if f == r && at == word);
                if builtin && valued {
                    continue;
                }
                if builtin && arg.name == "help" {
                    return Err(Stop::Help(help::help(command, path, &options)));
                }
                if builtin {
                    let version = command.version.as_deref().unwrap_or_default();
                    return Err(Stop::Version(format!("{path} {version}")));
                }
                let value = if role == Role::Value(r) { Some(suffix(&words[word], from)) } else { None };
                give(&mut matches, &arg.name, value)?;
            }
        }
    }
    if let Some((fault, word, from)) = scanned.fault {
        return Err(matches.error(&explain(command, path, above, &options, &words[word], &bytes[word], fault, from)));
    }

    place(command, &mut matches, &positionals, &arguments, words)?;
    match named {
        Some(sub) => {
            let here = Above { command, path, next: &sub.name, up: above };
            let (rest, rest_bytes) = (&words[scanned.next..], &bytes[scanned.next..]);
            let inner = read(sub, &format!("{path} {}", sub.name), rest, rest_bytes, Some(&here))?;
            matches.command = Some((sub.name.clone(), Box::new(inner)));
        }
        None => {
            for given in &matches.given {
                if given.arg.required && given.values.is_empty() && given.count == 0 {
                    return Err(matches.missing(&given.arg.name));
                }
            }
        }
    }
    Ok(matches)
}

/// One more of `name`: a flag, or a value.
fn give(matches: &mut Matches, name: &str, value: Option<Option<OsString>>) -> Result<(), Stop> {
    let Some(i) = matches.given.iter().position(|g| g.arg.name == name) else { return Ok(()) };
    let arg = &matches.given[i].arg;
    let written = arg.written();
    if matches.given[i].count > 0 && !arg.repeated {
        return Err(matches.error(&format!("{written} is given twice: write it once")));
    }
    if let Some(value) = value {
        let Some(value) = value else {
            return Err(matches.error(&format!("the value of {written} is not UTF-8")));
        };
        if !arg.os && value.to_str().is_none() {
            return Err(matches.error(&format!("the value of {written} is not UTF-8: {value:?}")));
        }
        if !arg.allowed.is_empty() {
            let allowed: Vec<Vec<u8>> = arg.allowed.iter().map(|one| one.as_bytes().to_vec()).collect();
            if named(&allowed, value.as_encoded_bytes()).is_none() {
                let names: Vec<&str> = arg.allowed.iter().map(String::as_str).collect();
                let hint = match closest(&value.to_string_lossy(), &names) {
                    Some(name) => format!("did you mean `{name}`?"),
                    None => format!("write one of: {}", names.join(", ")),
                };
                return Err(matches.error(&format!("invalid value {value:?} for {written}: {hint}")));
            }
        }
        matches.given[i].values.push(value);
    }
    matches.given[i].count += 1;
    Ok(())
}

/// Hands the arguments to the positionals in order. A repeated one takes all that the required ones after it leave.
fn place(
    command: &Command,
    matches: &mut Matches,
    positionals: &[&Arg],
    arguments: &[usize],
    words: &[OsString],
) -> Result<(), Stop> {
    let mut next = 0;
    for (p, arg) in positionals.iter().enumerate() {
        let after = positionals[p + 1..].iter().filter(|a| a.required).count();
        let spare = (arguments.len() - next).saturating_sub(after);
        let take = if arg.repeated { spare.max(usize::from(arg.required)) } else { 1 };
        for _ in 0..take {
            let Some(&word) = arguments.get(next) else { break };
            give(matches, &arg.name, Some(Some(words[word].clone())))?;
            next += 1;
        }
    }
    let Some(&extra) = arguments.get(next) else { return Ok(()) };
    let extra = &words[extra];
    let shown = extra.to_string_lossy();
    if command.commands.is_empty() {
        return Err(matches.error(&format!("unexpected argument {extra:?}: remove it, or quote it with the one before")));
    }
    if positionals.is_empty() {
        let names: Vec<&str> = command.commands.iter().map(|c| c.name.as_str()).collect();
        let hint = match closest(&shown, &names) {
            Some(name) if name == shown => format!("write `{name}` without `--` before it"),
            Some(name) => format!("did you mean `{name}`?"),
            None => format!("write one of: {}", names.join(", ")),
        };
        return Err(matches.error(&format!("unknown command {extra:?}: {hint}")));
    }
    let early = command.commands.iter().find(|c| arguments.iter().any(|&w| words[w] == OsStr::new(&c.name)));
    match early {
        Some(sub) => Err(matches.error(&format!(
            "unexpected argument {extra:?}: `{name}` is a subcommand only as the first word, write `{path} {name}` and then the rest",
            name = sub.name,
            path = matches.path
        ))),
        None => Err(matches.error(&format!("unexpected argument {extra:?}: remove it, or quote it with the one before"))),
    }
}

/// `text` from the line as it goes into a message: with escapes if a character in it would do something in a terminal.
fn shown(text: &str) -> String {
    let plain = |c: char| matches!(c, '"' | '\'' | '\\') || c.escape_debug().len() == 1;
    if text.chars().all(plain) { text.to_string() } else { text.escape_debug().to_string() }
}

/// The nearest command above that declares an option which `wanted` picks, and can be given it: one that takes no
/// argument by its place, since beside those a subcommand's name is the first word and nothing goes before it.
fn declared_above<'a>(mut above: Option<&'a Above<'a>>, wanted: impl Fn(&Arg) -> bool) -> Option<&'a Above<'a>> {
    while let Some(here) = above {
        let places = here.command.args.iter().any(|a| a.kind == Kind::Positional);
        if !places && options(here.command).iter().any(&wanted) {
            return Some(here);
        }
        above = here.up;
    }
    None
}

/// What to do to have `word` read as an argument, where the command takes one by its place.
fn as_argument(command: &Command, word: &OsStr) -> Option<String> {
    if !command.args.iter().any(|a| a.kind == Kind::Positional) {
        return None;
    }
    Some(match word.to_str() {
        Some(text) => format!("to pass {word:?} as an argument, write `-- {}`", shown(text)),
        // It can't be typed from a message.
        None => "to pass the word as an argument, write `--` before it".to_string(),
    })
}

#[allow(clippy::too_many_arguments)]
fn explain(
    command: &Command,
    path: &str,
    above: Option<&Above>,
    options: &[Arg],
    word: &OsStr,
    bytes: &[u8],
    fault: Fault,
    from: usize,
) -> String {
    let text = word.to_string_lossy();
    match fault {
        Fault::Unknown if bytes.starts_with(b"--") => {
            let name = text.split('=').next().unwrap_or_default();
            let given = name.strip_prefix("--").unwrap_or(name);
            if let Some(here) = declared_above(above, |a| a.name == given) {
                // A declared name, so it needs no escapes.
                return format!("--{given} is an option of `{}`: write it before `{}`", here.path, here.next);
            }
            let has = |sub: &&Command| sub.args.iter().any(|a| a.kind != Kind::Positional && a.name == given);
            if let Some(sub) = command.commands.iter().find(has) {
                return format!("--{given} is an option of `{path} {0}`: write `{path} {0}` first", sub.name);
            }
            let names: Vec<&str> = options.iter().map(|a| a.name.as_str()).collect();
            let (close, given) = (closest(given, &names), shown(given));
            match (close, as_argument(command, word)) {
                (Some(name), _) => format!("unknown option --{given}: did you mean --{name}?"),
                (None, Some(hint)) => format!("unknown option --{given}: {hint}"),
                (None, None) => format!("unknown option --{given}"),
            }
        }
        Fault::Unknown => {
            // The bytes before `from` are `-` and declared letters, all ASCII, so a character starts at `from`.
            let letter = text.get(from..).and_then(|rest| rest.chars().next()).unwrap_or('?');
            if let Some(here) = declared_above(above, |a| a.short == Some(letter)) {
                return format!("-{letter} is an option of `{}`: write it before `{}`", here.path, here.next);
            }
            let letter = shown(&letter.to_string());
            let unknown = format!("unknown option -{letter} in {word:?}");
            match (as_argument(command, word), word.to_str()) {
                (Some(_), Some(text)) => format!("{unknown}: to pass the word as an argument, write `-- {}`", shown(text)),
                (Some(hint), None) => format!("{unknown}: {hint}"),
                (None, _) => unknown,
            }
        }
        Fault::NeedsValue(r) => {
            let (name, value) = (&options[r].name, &options[r].value);
            format!("--{name} needs a value: write --{name} {value}, or --{name}={value} if it starts with `-`")
        }
        Fault::TakesNoValue(r) => {
            let name = &options[r].name;
            format!("--{name} takes no value: write --{name} alone, not {word:?}")
        }
    }
}

/// The name that `given` is a slip of: one change, or two neighbors swapped, or a start that only one name has.
fn closest<'a>(given: &str, names: &[&'a str]) -> Option<&'a str> {
    if let Some(name) = names.iter().find(|name| one_slip(given.as_bytes(), name.as_bytes())) {
        return Some(name);
    }
    let mut starting = names.iter().filter(|name| given.len() >= 2 && name.starts_with(given));
    match (starting.next(), starting.next()) {
        (Some(name), None) => Some(name),
        _ => None,
    }
}

fn one_slip(a: &[u8], b: &[u8]) -> bool {
    let same = a.iter().zip(b).take_while(|(x, y)| x == y).count();
    let (a, b) = (&a[same..], &b[same..]);
    let one = |x: &[u8], y: &[u8]| !x.is_empty() && x[1..] == *y;
    one(a, b)
        || one(b, a)
        || (!a.is_empty() && !b.is_empty() && a[1..] == b[1..])
        || (a.len() >= 2 && b.len() >= 2 && a[0] == b[1] && a[1] == b[0] && a[2..] == b[2..])
}

/// `word` from the byte `from` on. The bytes before it are declared names and `-` and `=`, so they are UTF-8, which is
/// what makes this possible without `unsafe`; `None` only on a system that is neither Unix nor Windows, for a word
/// that is not UTF-8.
fn suffix(word: &OsStr, from: usize) -> Option<OsString> {
    if from == 0 {
        return Some(word.to_os_string());
    }
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        Some(OsStr::from_bytes(&word.as_bytes()[from..]).to_os_string())
    }
    #[cfg(windows)]
    {
        use std::os::windows::ffi::{OsStrExt, OsStringExt};
        // `from` counts bytes, and a name beyond ASCII has fewer UTF-16 units than bytes.
        let before = String::from_utf8_lossy(&word.as_encoded_bytes()[..from]).encode_utf16().count();
        let rest: Vec<u16> = word.encode_wide().skip(before).collect();
        Some(OsString::from_wide(&rest))
    }
    #[cfg(not(any(unix, windows)))]
    {
        word.to_str().map(|text| OsString::from(&text[from..]))
    }
}
