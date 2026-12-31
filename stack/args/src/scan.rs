// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The pure core: which part each word of a command line plays, for one command, from the words' bytes and a table of
//! its options. It converts nothing and words no message; `parse.rs` does that with what it returns.
//!
//! The properties it keeps, tested in `tests.rs`: the pieces follow the words in order, every word it went through
//! has one piece, or one for each letter of a cluster like `-abc`; a word that does not start with `-` is never a
//! fault, and nothing after `--` is read as an option.
//!
//! `scan.rt` beside it is the same text with contracts, which `bazel build //:scan` proves (README.md). The test
//! `text_is_that_of_scan_rt` keeps the two equal.

/// An option that the command declares: `--long`, `-s` (0 when it has none), and whether it takes a value.
pub struct Rule {
    pub long: Vec<u8>,
    pub short: u8,
    pub value: bool,
}

/// The part that a piece of a word plays. A number is an index into the rules, or into the command names.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    /// A positional argument: the whole word.
    Argument,
    /// The `--` after which every word is an argument.
    End,
    /// The name of a subcommand. The words after it are its own.
    Command(usize),
    /// An option without a value, as `--long` or as the letter at `from`.
    Flag(usize),
    /// An option whose value is the next word.
    Name(usize),
    /// An option's value: the word from `from` on, which is all of it when the option stood in the word before.
    Value(usize),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Piece {
    pub word: usize,
    pub from: usize,
    pub role: Role,
}

/// Why the scan stopped before the end.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Fault {
    /// No rule has the long name of this word, or the letter at `from`.
    Unknown,
    /// The option takes a value and none follows.
    NeedsValue(usize),
    /// The option takes no value and the word gives one with `=`.
    TakesNoValue(usize),
}

#[derive(Debug, PartialEq, Eq)]
pub struct Scan {
    pub pieces: Vec<Piece>,
    /// Where the words of this command end: after the name of a subcommand, else after the last word.
    pub next: usize,
    /// The fault, with the word and the place in it.
    pub fault: Option<(Fault, usize, usize)>,
}

/// `-x` or `--x`. A lone `-` is an argument, the usual name for standard input.
fn is_option(word: &[u8]) -> bool {
    word.len() >= 2 && word[0] == b'-'
}

fn is_long(word: &[u8]) -> bool {
    word.len() >= 3 && word[0] == b'-' && word[1] == b'-'
}

/// Where the name of a long option ends: at its first `=`, else at the end of the word.
fn name_end(word: &[u8]) -> usize {
    let mut i = 2;
    while i < word.len() && word[i] != b'=' {
        i += 1;
    }
    i
}

/// Whether `word[start..end]` is `name`.
fn spells(word: &[u8], start: usize, end: usize, name: &[u8]) -> bool {
    if end - start != name.len() {
        return false;
    }
    let mut i = 0;
    while i < name.len() {
        if word[start + i] != name[i] {
            return false;
        }
        i += 1;
    }
    true
}

fn long_rule(rules: &[Rule], word: &[u8], end: usize) -> Option<usize> {
    let mut r = 0;
    while r < rules.len() {
        if spells(word, 2, end, &rules[r].long) {
            return Some(r);
        }
        r += 1;
    }
    None
}

fn short_rule(rules: &[Rule], letter: u8) -> Option<usize> {
    let mut r = 0;
    while r < rules.len() {
        if rules[r].short == letter && letter != 0 {
            return Some(r);
        }
        r += 1;
    }
    None
}

/// Which of `commands` the word is: a subcommand's name, or one of the values that an argument allows.
pub fn command(commands: &[Vec<u8>], word: &[u8]) -> Option<usize> {
    let mut c = 0;
    while c < commands.len() {
        if spells(word, 0, word.len(), &commands[c]) {
            return Some(c);
        }
        c += 1;
    }
    None
}

/// Whether a word after an option that takes a value is its value. `--` and the name of a declared option are not:
/// that is a forgotten value. A word such as `-5` is one.
fn can_be_value(rules: &[Rule], word: &[u8]) -> bool {
    if !is_option(word) {
        true
    } else if is_long(word) {
        long_rule(rules, word, name_end(word)).is_none()
    } else {
        word[1] != b'-' && short_rule(rules, word[1]).is_none()
    }
}

/// Reads the words of one command. `commands` are its subcommands' names; one is read in the place of the first
/// argument, and only as the very first word when `first_only` is set.
pub fn scan(words: &[Vec<u8>], rules: &[Rule], commands: &[Vec<u8>], first_only: bool) -> Scan {
    let mut pieces = Vec::new();
    let mut ended = false;
    let mut argued = false;
    let mut i = 0;
    while i < words.len() {
        let word: &[u8] = &words[i];
        if ended || !is_option(word) {
            let may = !ended && !argued && (!first_only || i == 0);
            match if may { command(commands, word) } else { None } {
                Some(c) => {
                    pieces.push(Piece { word: i, from: 0, role: Role::Command(c) });
                    return Scan { pieces, next: i + 1, fault: None };
                }
                None => {
                    pieces.push(Piece { word: i, from: 0, role: Role::Argument });
                    argued = true;
                }
            }
            i += 1;
        } else if word.len() == 2 && word[1] == b'-' {
            pieces.push(Piece { word: i, from: 0, role: Role::End });
            ended = true;
            i += 1;
        } else if is_long(word) {
            let end = name_end(word);
            let r = match long_rule(rules, word, end) {
                Some(r) => r,
                None => return Scan { pieces, next: i, fault: Some((Fault::Unknown, i, 0)) },
            };
            if end < word.len() {
                if !rules[r].value {
                    return Scan { pieces, next: i, fault: Some((Fault::TakesNoValue(r), i, end)) };
                }
                pieces.push(Piece { word: i, from: end + 1, role: Role::Value(r) });
                i += 1;
            } else if !rules[r].value {
                pieces.push(Piece { word: i, from: 0, role: Role::Flag(r) });
                i += 1;
            } else if i + 1 < words.len() && can_be_value(rules, &words[i + 1]) {
                pieces.push(Piece { word: i, from: 0, role: Role::Name(r) });
                pieces.push(Piece { word: i + 1, from: 0, role: Role::Value(r) });
                i += 2;
            } else {
                return Scan { pieces, next: i, fault: Some((Fault::NeedsValue(r), i, 0)) };
            }
        } else {
            // A cluster: flags, and at most one option with a value, which takes the rest of the word.
            let mut at = 1;
            let mut taken = 1;
            while at < word.len() {
                let r = match short_rule(rules, word[at]) {
                    Some(r) => r,
                    None => {
                        let fault = match short_rule(rules, word[at - 1]) {
                            Some(before) if at > 1 && word[at] == b'=' => Fault::TakesNoValue(before),
                            _ => Fault::Unknown,
                        };
                        return Scan { pieces, next: i, fault: Some((fault, i, at)) };
                    }
                };
                if !rules[r].value {
                    pieces.push(Piece { word: i, from: at, role: Role::Flag(r) });
                    at += 1;
                } else if at + 1 < word.len() {
                    let from = if word[at + 1] == b'=' { at + 2 } else { at + 1 };
                    pieces.push(Piece { word: i, from, role: Role::Value(r) });
                    at = word.len();
                } else if i + 1 < words.len() && can_be_value(rules, &words[i + 1]) {
                    pieces.push(Piece { word: i, from: at, role: Role::Name(r) });
                    pieces.push(Piece { word: i + 1, from: 0, role: Role::Value(r) });
                    taken = 2;
                    at = word.len();
                } else {
                    return Scan { pieces, next: i, fault: Some((Fault::NeedsValue(r), i, at)) };
                }
            }
            i += taken;
        }
    }
    Scan { pieces, next: words.len(), fault: None }
}
