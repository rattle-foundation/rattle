// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Reading one source file: its `//!` text, its `pub mod` names, and each
//! public item with its `///` text and its signature. Pure: text in, a
//! `Module` out.
//!
//! The file is read line by line with the state a line can leave open
//! carried to the next: a block comment (nested, as in Rust), a string, or
//! a raw string. Braces inside those, and in a char literal, are not code,
//! so they never change the depth that decides what is an item.

/// What one file says about itself and its public items.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Module {
    /// Its `//!` lines, without the marker.
    pub doc: String,
    /// The names of its `pub mod NAME;` lines: modules in their own files.
    pub mods: Vec<String>,
    /// Its public items, in the order they are written.
    pub items: Vec<Item>,
}

/// One public item: at the top of the file, or a `pub fn` of an inherent
/// `impl` there (named `Type::name`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Item {
    /// fn, struct, enum, trait, const, static, type or mod.
    pub kind: String,
    pub name: String,
    /// Its declaration up to the body or the value, as written (the lines
    /// of a long one kept, their common indent removed).
    pub signature: String,
    /// Its `///` lines, without the marker.
    pub doc: String,
}

const KINDS: [&str; 8] = ["fn", "struct", "enum", "trait", "const", "static", "type", "mod"];

/// The most lines one signature may take; a longer one is cut there.
pub const MAX_SIGNATURE_LINES: usize = 40;

/// What a line leaves open for the next.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
enum Open {
    #[default]
    Code,
    /// Block comments, this many deep.
    Comment(usize),
    String,
    /// A raw string closed by `"` and this many `#`.
    Raw(usize),
}

/// `line` with every char that is not code (in a comment, a string or a
/// char literal) replaced by a space, so a position in it is a position in
/// `line`; and what it leaves open.
fn blank(line: &[char], mut open: Open) -> (Vec<char>, Open) {
    let mut out = vec![' '; line.len()];
    let mut i = 0;
    while i < line.len() {
        let c = line[i];
        let next = line.get(i + 1).copied();
        match open {
            Open::Comment(depth) => {
                if c == '*' && next == Some('/') {
                    open = if depth == 1 { Open::Code } else { Open::Comment(depth - 1) };
                    i += 2;
                } else if c == '/' && next == Some('*') {
                    open = Open::Comment(depth + 1);
                    i += 2;
                } else {
                    i += 1;
                }
            }
            Open::String => {
                if c == '\\' {
                    i += 2;
                } else {
                    if c == '"' {
                        open = Open::Code;
                    }
                    i += 1;
                }
            }
            Open::Raw(hashes) => {
                // The first other character ends the look: the whole rest, for each quote, is quadratic.
                if c == '"' && line.get(i + 1..i + 1 + hashes).is_some_and(|after| after.iter().all(|&h| h == '#')) {
                    open = Open::Code;
                    i += 1 + hashes;
                } else {
                    i += 1;
                }
            }
            Open::Code => {
                let word = |k: usize| line[k].is_alphanumeric() || line[k] == '_';
                // `r"`, `r#"`, `br"` and `cr"` open a raw string; `bar"` does not.
                let ident_before = i > 0 && word(i - 1) && !(matches!(line[i - 1], 'b' | 'c') && (i < 2 || !word(i - 2)));
                if c == '/' && next == Some('/') {
                    break;
                } else if c == '/' && next == Some('*') {
                    open = Open::Comment(1);
                    i += 2;
                } else if c == '"' {
                    open = Open::String;
                    i += 1;
                } else if c == 'r' && !ident_before && matches!(next, Some('"' | '#')) {
                    let hashes = line[i + 1..].iter().take_while(|&&h| h == '#').count();
                    if line.get(i + 1 + hashes) == Some(&'"') {
                        open = Open::Raw(hashes);
                        i += 2 + hashes;
                    } else {
                        out[i] = c;
                        i += 1;
                    }
                } else if c == '\'' {
                    // A char literal is 'x' or '\..'; anything else is a lifetime.
                    if next == Some('\\') {
                        let end = line[i + 2..].iter().position(|&q| q == '\'').map_or(line.len(), |p| i + 3 + p);
                        i = end;
                    } else if line.get(i + 2) == Some(&'\'') {
                        i += 3;
                    } else {
                        out[i] = c;
                        i += 1;
                    }
                } else {
                    out[i] = c;
                    i += 1;
                }
            }
        }
    }
    (out, open)
}

/// The text of a doc comment line after `marker` (`///` or `//!`), with one
/// leading space removed; `None` when the line is not one (`////` is a
/// plain comment).
fn doc_text<'a>(trimmed: &'a str, marker: &str) -> Option<&'a str> {
    let rest = trimmed.strip_prefix(marker)?;
    if marker == "///" && rest.starts_with('/') {
        return None;
    }
    Some(rest.strip_prefix(' ').unwrap_or(rest))
}

/// Blanks the attributes at the start of `code`, a blanked line, and says
/// where the last of them ends. `open` is how many brackets of an attribute
/// the lines before have left open, and becomes what this one leaves.
fn blank_attributes(code: &mut [char], open: &mut usize) -> usize {
    let mut end = 0;
    let mut i = 0;
    while i < code.len() {
        if *open == 0 {
            if code[i].is_whitespace() {
                i += 1;
                continue;
            }
            if code[i] != '#' || code.get(i + 1) != Some(&'[') {
                break;
            }
            code[i] = ' ';
            i += 1;
        }
        match code[i] {
            '[' => *open += 1,
            ']' => *open -= 1,
            _ => {}
        }
        code[i] = ' ';
        i += 1;
        end = i;
    }
    end
}

/// The kind and name of a public item on `code` (a blanked line, trimmed),
/// or `None`. `pub(crate)` and the like are not public.
fn item_head(code: &str) -> Option<(String, String)> {
    let rest = code.strip_prefix("pub ")?;
    let mut words = rest.split_whitespace().peekable();
    let mut kind = words.next()?;
    // A `const` before one of these is a word of a function, as in `const unsafe fn`.
    while matches!(kind, "async" | "unsafe" | "extern")
        || (kind == "const" && matches!(words.peek(), Some(&("fn" | "async" | "unsafe" | "extern"))))
    {
        kind = words.next()?;
    }
    if !KINDS.contains(&kind) {
        return None;
    }
    let mut word = words.next()?;
    if kind == "static" && word == "mut" {
        word = words.next()?;
    }
    // `r#type` is the name `type`, written so that it is no keyword.
    let word = word.strip_prefix("r#").unwrap_or(word);
    let name: String = word.chars().take_while(|c| c.is_alphanumeric() || *c == '_').collect();
    if name.is_empty() {
        return None;
    }
    Some((kind.to_string(), name))
}

/// Where the declaration on `code` ends: the `{` of a body, the `;` of an
/// item without one, or the `=` of a const, static or type value, outside
/// any brackets. `None` when it goes on past this line.
fn declaration_end(code: &[char], kind: &str, depth: &mut i32) -> Option<usize> {
    for (i, &c) in code.iter().enumerate() {
        match c {
            '(' | '[' => *depth += 1,
            ')' | ']' => *depth -= 1,
            '{' | ';' if *depth <= 0 => return Some(i),
            '=' if *depth <= 0 && matches!(kind, "const" | "static") && code.get(i + 1) != Some(&'=') => return Some(i),
            _ => {}
        }
    }
    None
}

/// The common leading spaces of `lines` removed, each line's end trimmed.
fn dedent(lines: &[String]) -> String {
    let indent = lines.iter().filter(|l| !l.trim().is_empty()).map(|l| l.len() - l.trim_start().len()).min().unwrap_or(0);
    let cut: Vec<String> = lines.iter().map(|l| l.get(indent..).unwrap_or("").trim_end().to_string()).collect();
    cut.join("\n").trim().to_string()
}

/// The type that the header of an `impl` names, its lines joined. A trait's
/// impl gives a name too, but its methods can't be `pub`, so none of them is
/// listed.
fn inherent_impl(code: &str) -> Option<String> {
    let rest = code.strip_prefix("impl")?;
    if !rest.starts_with([' ', '<']) {
        return None;
    }
    // Skip the impl's own generics, then take the type's name.
    let mut angle = 0;
    let mut start = None;
    let mut before = ' ';
    for (i, c) in rest.char_indices() {
        let arrow = before == '-' && c == '>';
        before = c;
        match c {
            '<' => angle += 1,
            // The `>` of `Fn() -> bool` closes nothing.
            '>' if arrow => {}
            '>' => angle -= 1,
            c if angle == 0 && (c.is_alphanumeric() || c == '_') => {
                start = Some(i);
                break;
            }
            _ => {}
        }
    }
    // Of a path such as `self::Thing`, the last name is the type's.
    let path: String = rest[start?..].chars().take_while(|c| c.is_alphanumeric() || matches!(c, '_' | ':' | '#')).collect();
    path.split("::").filter(|name| !name.is_empty()).last().map(|name| name.strip_prefix("r#").unwrap_or(name).to_string())
}

/// One item being read: its head, its lines so far, and its bracket depth.
struct Pending {
    /// The type of the inherent impl it is a method of.
    method_of: Option<String>,
    kind: String,
    name: String,
    lines: Vec<String>,
    doc: String,
    brackets: i32,
}

/// Reads one source file.
pub fn parse(text: &str) -> Module {
    let mut module = Module::default();
    let mut open = Open::Code;
    let mut attribute = 0;
    let mut depth: i32 = 0;
    let mut doc: Vec<String> = Vec::new();
    let mut module_doc: Vec<String> = Vec::new();
    let mut pending: Option<Pending> = None;
    let mut impl_type: Option<String> = None;
    // The header of an `impl` whose `{` has not come yet: a `where` often has lines of its own.
    let mut impl_head: Option<String> = None;
    for raw in text.lines() {
        let mut chars: Vec<char> = raw.chars().collect();
        let starts_in_code = open == Open::Code;
        let at = depth;
        let (mut code, after) = blank(&chars, open);
        open = after;
        // A comment between the brackets of an attribute is not the item's.
        let in_attribute = attribute > 0;
        if pending.is_none() {
            // An item may follow its attribute on the same line: its declaration starts after it.
            let end = blank_attributes(&mut code, &mut attribute);
            chars[..end].fill(' ');
        }
        let code_text: String = code.iter().collect();
        let trimmed = raw.trim();

        if let Some(item) = pending.take() {
            pending = step(&mut module, item, &chars, &code);
        } else if starts_in_code && at == 0 && doc_text(trimmed, "//!").is_some() {
            module_doc.push(doc_text(trimmed, "//!").unwrap_or("").to_string());
        } else if starts_in_code && !in_attribute && doc_text(trimmed, "///").is_some() {
            doc.push(doc_text(trimmed, "///").unwrap_or("").to_string());
        } else if code_text.trim().is_empty() {
            // Attributes, blank lines and plain comments keep the doc above them.
        } else {
            let code_trim = code_text.trim();
            let in_impl = at == 1 && impl_type.is_some();
            if let Some(head) = impl_head.as_mut() {
                head.push(' ');
                head.push_str(code_trim);
            } else if at == 0 && code_trim.starts_with("impl") {
                impl_head = Some(code_trim.to_string());
            }
            if let Some((kind, name)) = item_head(code_trim).filter(|(kind, _)| at == 0 || (in_impl && kind == "fn")) {
                let method_of = if at == 0 { None } else { impl_type.clone() };
                let item = Pending { method_of, kind, name, lines: Vec::new(), doc: doc.join("\n"), brackets: 0 };
                pending = step(&mut module, item, &chars, &code);
            }
            doc.clear();
        }
        for c in &code {
            match c {
                '{' => depth += 1,
                '}' => depth -= 1,
                _ => {}
            }
        }
        if depth <= 0 {
            depth = 0;
            impl_type = None;
            // `impl A {}` has no body to look into.
            if code_text.trim_end().ends_with(['}', ';']) {
                impl_head = None;
            }
        } else if let Some(head) = impl_head.take() {
            impl_type = inherent_impl(&head);
        }
    }
    if let Some(item) = pending {
        finish(&mut module, item, None);
    }
    module.doc = module_doc.join("\n").trim().to_string();
    module
}

/// Adds one line to `item`: finished when its declaration ends on it (or
/// it reached `MAX_SIGNATURE_LINES`), else handed back to read on.
fn step(module: &mut Module, mut item: Pending, chars: &[char], code: &[char]) -> Option<Pending> {
    match declaration_end(code, &item.kind, &mut item.brackets) {
        Some(end) => {
            item.lines.push(chars[..end].iter().collect());
            finish(module, item, Some(code[end]));
            None
        }
        None if item.lines.len() + 1 >= MAX_SIGNATURE_LINES => {
            item.lines.push(chars.iter().collect());
            finish(module, item, None);
            None
        }
        None => {
            item.lines.push(chars.iter().collect());
            Some(item)
        }
    }
}

/// Records a finished item, ended by `end` (`{`, `;` or `=`): a `pub mod
/// NAME;` is also a module in its own file; a method is named
/// `Type::name`.
fn finish(module: &mut Module, item: Pending, end: Option<char>) {
    if item.kind == "mod" && end == Some(';') {
        module.mods.push(item.name.clone());
    }
    let name = match &item.method_of {
        Some(ty) => format!("{ty}::{}", item.name),
        None => item.name,
    };
    module.items.push(Item { kind: item.kind, name, signature: dedent(&item.lines), doc: item.doc.trim().to_string() });
}
