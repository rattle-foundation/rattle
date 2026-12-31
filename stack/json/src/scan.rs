// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The pure core of the reader: whether bytes are JSON, one token at a time. It builds no value and words no message;
//! `decode.rs` calls `next` until it says `End` or `Refused`, and builds the `Value` from the tokens in between.
//!
//! The properties it keeps, tested in `tests.rs`: `valid` returns `true` exactly for the texts of the grammar of
//! RFC 8259 nested at most 128 deep, with surrogates only in pairs; it never panics and it ends.
//!
//! `scan.rt` beside it is the same text with contracts, which `bazel build //:scan` proves (README.md). The test
//! `text_is_that_of_scan_rt` keeps the two equal.

/// The deepest nesting of arrays and objects that is read.
pub const MAX_DEPTH: usize = 128;

/// Why a text is refused.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Why {
    NoValue,
    NotAValue,
    TooDeep,
    ArrayNext,
    ObjectNext,
    AfterValue,
    NoKey,
    NoColon,
    NoDigit,
    LeadingZero,
    NoFraction,
    NoExponent,
    Unclosed,
    Control,
    UnclosedEscape,
    UnknownEscape,
    ShortHex,
    BadHex,
    LoneLow,
    LoneHigh,
}

/// Where the text is refused, and why.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Fault {
    pub at: usize,
    pub why: Why,
}

/// What may come next.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Expect {
    Value,
    /// Right after `[`: a value or `]`.
    First,
    /// Right after `{`: a key or `}`.
    FirstKey,
    Colon,
    After,
}

/// The next part of a text. A string or key is `start..end`, without its quotes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Token {
    Null,
    True,
    False,
    Number { start: usize, end: usize },
    Text { start: usize, end: usize, escaped: bool },
    Member { start: usize, end: usize, escaped: bool },
    Array,
    Object,
    Close,
    End,
    Refused(Fault),
}

/// Where the reading stands. `open` holds one entry for each array (`false`) and object (`true`) that is open.
pub struct Scanner {
    pub at: usize,
    pub expect: Expect,
    pub open: Vec<bool>,
}

/// Where a string ends, after its closing quote, and whether it has an escape.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Span {
    pub stop: usize,
    pub escaped: bool,
}

fn space_byte(b: u8) -> bool {
    b == b' ' || b == b'\t' || b == b'\n' || b == b'\r'
}

fn digit_byte(b: u8) -> bool {
    b >= b'0' && b <= b'9'
}

fn hex_digit(b: u8) -> bool {
    (b >= b'0' && b <= b'9') || (b >= b'A' && b <= b'F') || (b >= b'a' && b <= b'f')
}

fn dee_byte(b: u8) -> bool {
    b == b'D' || b == b'd'
}

fn octal_byte(b: u8) -> bool {
    b >= b'0' && b <= b'7'
}

fn high_byte(b: u8) -> bool {
    (b >= b'8' && b <= b'9') || (b >= b'A' && b <= b'B') || (b >= b'a' && b <= b'b')
}

fn low_byte(b: u8) -> bool {
    (b >= b'C' && b <= b'F') || (b >= b'c' && b <= b'f')
}

fn short_byte(b: u8) -> bool {
    b == b'"' || b == b'\\' || b == b'/' || b == b'b' || b == b'f' || b == b'n' || b == b'r' || b == b't'
}

fn e_byte(b: u8) -> bool {
    b == b'e' || b == b'E'
}

/// The first byte from `from` on that is no white space.
fn space(bytes: &[u8], from: usize) -> usize {
    let mut i = from;
    while i < bytes.len() && space_byte(bytes[i]) {
        i += 1;
    }
    i
}

/// The first byte from `from` on that is no digit.
fn digits(bytes: &[u8], from: usize) -> usize {
    let mut i = from;
    while i < bytes.len() && digit_byte(bytes[i]) {
        i += 1;
    }
    i
}

/// Whether four hexadecimal digits stand at `at`.
fn hex4(bytes: &[u8], at: usize) -> bool {
    bytes.len() - at >= 4
        && hex_digit(bytes[at])
        && hex_digit(bytes[at + 1])
        && hex_digit(bytes[at + 2])
        && hex_digit(bytes[at + 3])
}

/// The escape whose `\` stands before `from`: where it ends.
fn escape(bytes: &[u8], from: usize) -> Result<usize, Fault> {
    if from >= bytes.len() {
        return Err(Fault { at: from, why: Why::UnclosedEscape });
    }
    let letter = bytes[from];
    let at = from + 1;
    if letter != b'u' {
        if short_byte(letter) {
            return Ok(at);
        }
        return Err(Fault { at, why: Why::UnknownEscape });
    }
    if !hex4(bytes, at) {
        let why = if bytes.len() - at < 4 { Why::ShortHex } else { Why::BadHex };
        return Err(Fault { at, why });
    }
    if !dee_byte(bytes[at]) {
        return Ok(at + 4);
    }
    let second = bytes[at + 1];
    if octal_byte(second) {
        return Ok(at + 4);
    }
    if !high_byte(second) {
        return Err(Fault { at: at + 4, why: Why::LoneLow });
    }
    let next = at + 4;
    if bytes.len() - next < 2 || bytes[next] != b'\\' || bytes[next + 1] != b'u' {
        return Err(Fault { at: next, why: Why::LoneHigh });
    }
    let low = next + 2;
    if !hex4(bytes, low) {
        let why = if bytes.len() - low < 4 { Why::ShortHex } else { Why::BadHex };
        return Err(Fault { at: low, why });
    }
    if !dee_byte(bytes[low]) || !low_byte(bytes[low + 1]) {
        return Err(Fault { at: low + 4, why: Why::LoneHigh });
    }
    Ok(low + 4)
}

/// The string whose opening quote stands before `from`.
fn string(bytes: &[u8], from: usize) -> Result<Span, Fault> {
    let mut i = from;
    let mut escaped = false;
    while i < bytes.len() {
        let b = bytes[i];
        if b == b'"' {
            return Ok(Span { stop: i + 1, escaped });
        }
        if b == b'\\' {
            escaped = true;
            match escape(bytes, i + 1) {
                Ok(end) => i = end,
                Err(e) => return Err(e),
            }
        } else if b < 0x20 {
            return Err(Fault { at: i, why: Why::Control });
        } else {
            i += 1;
        }
    }
    Err(Fault { at: i, why: Why::Unclosed })
}

/// The number that starts at `from`: where it ends.
fn number(bytes: &[u8], from: usize) -> Result<usize, Fault> {
    let mut start = from;
    if bytes[from] == b'-' {
        start = from + 1;
    }
    let mut i = digits(bytes, start);
    if i == start {
        return Err(Fault { at: i, why: Why::NoDigit });
    }
    if i - start > 1 && bytes[start] == b'0' {
        return Err(Fault { at: start, why: Why::LeadingZero });
    }
    if i < bytes.len() && bytes[i] == b'.' {
        let end = digits(bytes, i + 1);
        if end == i + 1 {
            return Err(Fault { at: end, why: Why::NoFraction });
        }
        i = end;
    }
    if i < bytes.len() && e_byte(bytes[i]) {
        i += 1;
        if i < bytes.len() && (bytes[i] == b'+' || bytes[i] == b'-') {
            i += 1;
        }
        let end = digits(bytes, i);
        if end == i {
            return Err(Fault { at: end, why: Why::NoExponent });
        }
        i = end;
    }
    Ok(i)
}

/// Whether `word` stands at `at`.
fn spelled(bytes: &[u8], at: usize, word: &[u8]) -> bool {
    if bytes.len() - at < word.len() {
        return false;
    }
    let mut i = 0;
    while i < word.len() {
        if bytes[at + i] != word[i] {
            return false;
        }
        i += 1;
    }
    true
}

/// The innermost array or object that is open.
fn top(open: &[bool]) -> Option<bool> {
    if open.len() == 0 {
        return None;
    }
    Some(open[open.len() - 1])
}

fn refuse(at: usize, why: Why) -> Token {
    Token::Refused(Fault { at, why })
}

/// A value at `at`.
fn value(bytes: &[u8], at: usize, s: &mut Scanner) -> Token {
    if at >= bytes.len() {
        return refuse(at, Why::NoValue);
    }
    let b = bytes[at];
    if b == b'"' {
        return match string(bytes, at + 1) {
            Ok(span) => {
                s.at = span.stop;
                s.expect = Expect::After;
                Token::Text { start: at + 1, end: span.stop - 1, escaped: span.escaped }
            }
            Err(e) => Token::Refused(e),
        };
    }
    if b == b'-' || digit_byte(b) {
        return match number(bytes, at) {
            Ok(end) => {
                s.at = end;
                s.expect = Expect::After;
                Token::Number { start: at, end }
            }
            Err(e) => Token::Refused(e),
        };
    }
    if b == b'[' || b == b'{' {
        if s.open.len() >= MAX_DEPTH {
            return refuse(at, Why::TooDeep);
        }
        s.open.push(b == b'{');
        s.at = at + 1;
        if b == b'[' {
            s.expect = Expect::First;
            return Token::Array;
        }
        s.expect = Expect::FirstKey;
        return Token::Object;
    }
    if spelled(bytes, at, b"true") {
        s.at = at + 4;
        s.expect = Expect::After;
        return Token::True;
    }
    if spelled(bytes, at, b"false") {
        s.at = at + 5;
        s.expect = Expect::After;
        return Token::False;
    }
    if spelled(bytes, at, b"null") {
        s.at = at + 4;
        s.expect = Expect::After;
        return Token::Null;
    }
    refuse(at, Why::NotAValue)
}

/// A key at `at`.
fn key(bytes: &[u8], at: usize, s: &mut Scanner) -> Token {
    if at >= bytes.len() || bytes[at] != b'"' {
        return refuse(at, Why::NoKey);
    }
    match string(bytes, at + 1) {
        Ok(span) => {
            s.at = span.stop;
            s.expect = Expect::Colon;
            Token::Member { start: at + 1, end: span.stop - 1, escaped: span.escaped }
        }
        Err(e) => Token::Refused(e),
    }
}

/// What follows a value at `at`: a comma and the next one, the end of an array or object, or the end of the text.
fn after(bytes: &[u8], at: usize, s: &mut Scanner) -> Token {
    let inner = top(&s.open);
    if at >= bytes.len() {
        return match inner {
            None => Token::End,
            Some(object) => refuse(at, if object { Why::ObjectNext } else { Why::ArrayNext }),
        };
    }
    let b = bytes[at];
    match inner {
        None => refuse(at, Why::AfterValue),
        Some(object) => {
            if b == b',' {
                let next = space(bytes, at + 1);
                if object {
                    key(bytes, next, s)
                } else {
                    value(bytes, next, s)
                }
            } else if (b == b']' && !object) || (b == b'}' && object) {
                s.open.pop();
                s.at = at + 1;
                s.expect = Expect::After;
                Token::Close
            } else {
                refuse(at, if object { Why::ObjectNext } else { Why::ArrayNext })
            }
        }
    }
}

/// The next token. After `End` and `Refused` there is none.
pub fn next(bytes: &[u8], s: &mut Scanner) -> Token {
    let at = space(bytes, s.at);
    let ahead = if at < bytes.len() { bytes[at] } else { 0 };
    match s.expect {
        Expect::Value => value(bytes, at, s),
        Expect::First => {
            if ahead == b']' {
                after(bytes, at, s)
            } else {
                value(bytes, at, s)
            }
        }
        Expect::FirstKey => {
            if ahead == b'}' {
                after(bytes, at, s)
            } else {
                key(bytes, at, s)
            }
        }
        Expect::Colon => {
            if ahead != b':' {
                return refuse(at, Why::NoColon);
            }
            let next = space(bytes, at + 1);
            value(bytes, next, s)
        }
        Expect::After => after(bytes, at, s),
    }
}

/// Whether `bytes` are one JSON value by RFC 8259, nested at most `MAX_DEPTH` deep.
pub fn valid(bytes: &[u8]) -> bool {
    let mut s = Scanner { at: 0, expect: Expect::Value, open: Vec::new() };
    loop {
        match next(bytes, &mut s) {
            Token::End => return true,
            Token::Refused(_) => return false,
            _ => {}
        }
    }
}
