// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Refuses a pattern that seems to compare with a constant or a literal, or names an item of the program, but
//! binds a variable.

use antt_elab::plugin::Refusal;
use antt_elab::session::entry::BoundBy;
use antt_elab::session::entry::Built;
use antt_elab::session::entry::PatternVariable;
use antt_elab::span::Span;

use super::Replay;

const SUFFIXES: [&str; 14] = [
    "u8", "u16", "u32", "u64", "u128", "usize", "i8", "i16", "i32", "i64", "i128", "isize", "f32",
    "f64",
];

impl<'t> Replay<'_, '_, '_, 't> {
    /// antt gives no warning for a pattern of the authors' text, since it doesn't know the code's constants and
    /// literals.
    pub(super) fn check_matches(&mut self, built: &Built<'t>) -> Result<(), Refusal> {
        let texts = &self.texts_with_patterns;
        if texts.is_empty() {
            return Ok(());
        }

        // The compiler's own patterns lie in none.
        let is_written = |at: Span| texts.iter().any(|it| it.covers(at));
        let written = built
            .pattern_variables(&self.names)
            .into_iter()
            .filter(|it| may_seem_a_value(it.by) && is_written(it.at));
        for PatternVariable { at, name, .. } in Vec::from_iter(written) {
            if reads_as_a_value(&name) {
                let message = format!(
                    "`{name}` would match anything in a pattern; compare with it by `≡`, write a variant's path, \
                     put spaces around an operator, or rename a variable"
                );
                return Err(Refusal::new(at, message));
            }
            if let Some(item) = self.item_of_the_program(&name) {
                let message = format!(
                    "`{name}` would match anything in a pattern, since it is no constructor in this clause; write \
                     `{item}` for the program's item, or rename the variable"
                );
                return Err(Refusal::new(at, message));
            }
        }
        Ok(())
    }

    /// The constant, static, type or variant of a crate that a text's author may mean by `name`, as a clause has to
    /// write it. A clause sees none of them by its bare name, so antt takes the name for a variable.
    fn item_of_the_program(&mut self, name: &str) -> Option<String> {
        let module = self.module;
        let types = module.imports.iter().filter(|(path, _)| {
            path.names().last().is_some_and(|last| last == "types") && module.is_generated(path)
        });
        for (_, import) in types {
            let Some(Ok(exports)) = self.filling.import(import) else {
                continue;
            };
            let mut spellings = exports.names.iter().map(|item| item.spelling.as_str());
            let found = spellings.find(|spelling| {
                let last = spelling.rsplit_once('.').map_or(*spelling, |(_, last)| last);
                last == name
            });
            if let Some(spelling) = found {
                return Some(format!("types.{spelling}"));
            }
        }
        None
    }
}

/// An induction hypothesis, or a `{x}` that names an implicit argument, only looks like a name.
fn may_seem_a_value(by: BoundBy) -> bool {
    !matches!(by, BoundBy::Pun | BoundBy::Hypothesis)
}

/// Like `LIMIT`, `-1`, `1u8`, `'a'`, `u8::MAX`, `x∷[]`, `n+1` and a macro's `$name`. antt takes each for one name.
fn reads_as_a_value(name: &str) -> bool {
    let positive = name.strip_prefix('-').unwrap_or(name);
    let is_quoted = name.len() > 2 && name.starts_with('\'') && name.ends_with('\'');
    is_in_capitals(positive)
        || is_a_number(positive)
        || is_a_signed_literal(name)
        || is_quoted
        || name.contains("::")
        || joins_two(name)
        || name.len() > 1 && name.starts_with('$')
}

/// `-0x80`, `-0b101`, `-0o17` and `-b'a'` are literals with a sign, which antt takes for one name. So is every name
/// that starts with `-` and then a digit or `b'`.
fn is_a_signed_literal(name: &str) -> bool {
    match name.strip_prefix('-') {
        Some(rest) => rest.starts_with(|it: char| it.is_ascii_digit()) || rest.starts_with("b'"),
        None => false,
    }
}

/// A single capital is as likely a variable, also with a prime or an index. `MAX-1` is one name.
fn is_in_capitals(name: &str) -> bool {
    let is_index = |it: char| matches!(it, '\'' | '′' | '₀'..='₉');
    let name = name.trim_end_matches(is_index);
    let is_in_one = |it: char| it.is_uppercase() || it.is_ascii_digit() || it == '_' || it == '-';
    let begins_one = name.starts_with(char::is_uppercase);
    name.chars().nth(1).is_some() && begins_one && name.chars().all(is_in_one)
}

/// An operator without spaces around it is a part of the name. A `-` joins words too, unless a number follows.
fn joins_two(name: &str) -> bool {
    let subtracts = matches!(name.rsplit_once('-'), Some((first, last)) if !first.is_empty() && is_a_number(last));
    subtracts || name.contains(['∷', '+', '*']) && name.chars().count() > 1
}

/// `0<n` and `2n` are good names for variables.
fn is_a_number(name: &str) -> bool {
    let digits = SUFFIXES.iter().find_map(|it| name.strip_suffix(it)).unwrap_or(name);
    let begins_one = digits.starts_with(|it: char| it.is_ascii_digit());
    begins_one && digits.replace('_', "").parse::<f64>().is_ok()
}
