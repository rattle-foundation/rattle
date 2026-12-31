//! Reading JSON text into a `Value`.
//!
//! Owns: the values that the parts of a text make, the two refusals that are not grammar (a repeated key, a number
//! too large for an `f64`) and the words of every refusal.
//! Never absorbs: the grammar of RFC 8259 and the nesting limit, which are `scan.rs`; writing, which is `encode.rs`.

use crate::scan::{next, Expect, Scanner, Token, Why};
use crate::Value;
use std::collections::BTreeSet;

/// How many keys an object has before its keys are kept in a set.
const KEYS_BEFORE_SET: usize = 16;

/// Why the text is not JSON, and the byte offset where that was found.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Refused {
    pub at: usize,
    pub why: &'static str,
}

/// An array or object that is not closed yet.
enum Open {
    Array(Vec<Value>),
    Object(Entries),
}

#[derive(Default)]
struct Entries {
    entries: Vec<(String, Value)>,
    // Past a few keys, a set tells a repeated key at once: looking through
    // all the keys before it makes the time grow with the square of their
    // number, and a megabyte of short keys then takes many seconds.
    // The set is ordered and not hashed: with a hash that starts from a fixed
    // value, as a build with Rattle has, the keys could be chosen to collide.
    seen: Option<BTreeSet<String>>,
    // The key whose value is read next.
    key: String,
}

impl Entries {
    /// Keeps `key` for the value that follows, or says that the object has it already.
    fn name(&mut self, key: String) -> bool {
        let repeated = match &mut self.seen {
            Some(set) => !set.insert(key.clone()),
            None => self.entries.iter().any(|(k, _)| *k == key),
        };
        self.key = key;
        !repeated
    }

    fn add(&mut self, value: Value) {
        let Entries { entries, seen, key } = self;
        entries.push((std::mem::take(key), value));
        if seen.is_none() && entries.len() >= KEYS_BEFORE_SET {
            *seen = Some(entries.iter().map(|(k, _)| k.clone()).collect());
        }
    }
}

pub fn decode(text: &str) -> Result<Value, Refused> {
    let bytes = text.as_bytes();
    let mut scanner = Scanner { at: 0, expect: Expect::Value, open: Vec::new() };
    // What `scanner.open` holds, with the parts read so far.
    let mut open: Vec<Open> = Vec::new();
    // The value of the whole text, once it is read.
    let mut whole = Value::Null;
    loop {
        let value = match next(bytes, &mut scanner) {
            Token::Null => Value::Null,
            Token::True => Value::Bool(true),
            Token::False => Value::Bool(false),
            Token::Number { start, end } => number(text, start, end)?,
            Token::Text { start, end, escaped } => Value::String(string(&text[start..end], escaped)),
            Token::Member { start, end, escaped } => {
                if let Some(Open::Object(object)) = open.last_mut() {
                    if !object.name(string(&text[start..end], escaped)) {
                        // At the quote before the key.
                        return Err(Refused { at: start - 1, why: "repeated key" });
                    }
                }
                continue;
            }
            Token::Array => {
                open.push(Open::Array(Vec::new()));
                continue;
            }
            Token::Object => {
                open.push(Open::Object(Entries::default()));
                continue;
            }
            Token::Close => match open.pop() {
                Some(Open::Array(items)) => Value::Array(items),
                Some(Open::Object(object)) => Value::Object(object.entries),
                None => continue,
            },
            Token::End => return Ok(whole),
            Token::Refused(fault) => return Err(Refused { at: fault.at, why: words(fault.why) }),
        };
        match open.last_mut() {
            Some(Open::Array(items)) => items.push(value),
            Some(Open::Object(object)) => object.add(value),
            None => whole = value,
        }
    }
}

fn words(why: Why) -> &'static str {
    match why {
        Why::NoValue => "no value",
        Why::NotAValue => "not a value",
        Why::TooDeep => "nested too deep",
        Why::ArrayNext => "expected , or ]",
        Why::ObjectNext => "expected , or }",
        Why::AfterValue => "text after the value",
        Why::NoKey => "expected a key",
        Why::NoColon => "expected :",
        Why::NoDigit => "expected a digit",
        Why::LeadingZero => "leading zero",
        Why::NoFraction => "expected a digit after .",
        Why::NoExponent => "expected a digit in the exponent",
        Why::Unclosed => "unclosed string",
        Why::Control => "control character in string",
        Why::UnclosedEscape => "unclosed escape",
        Why::UnknownEscape => "unknown escape",
        Why::ShortHex => "short \\u escape",
        Why::BadHex => "bad \\u escape",
        Why::LoneLow => "lone low surrogate",
        Why::LoneHigh => "lone high surrogate",
    }
}

/// The number at `start..end`, which `scan` has read as one of JSON.
fn number(text: &str, start: usize, end: usize) -> Result<Value, Refused> {
    let written = &text.as_bytes()[start..end];
    // Most numbers are short integers. Up to 15 digits fit an f64 exactly,
    // and -0 keeps its sign.
    let (negative, digits) = match written.split_first() {
        Some((b'-', rest)) => (true, rest),
        _ => (false, written),
    };
    if digits.len() <= 15 && digits.iter().all(u8::is_ascii_digit) {
        let n = digits.iter().fold(0u64, |n, &d| n * 10 + u64::from(d - b'0')) as f64;
        return Ok(Value::Number(if negative { -n } else { n }));
    }
    // JSON's numbers are a subset of what Rust's float parser takes.
    let n: f64 = text[start..end].parse().expect("a number of JSON");
    if !n.is_finite() {
        return Err(Refused { at: start, why: "number too large" });
    }
    Ok(Value::Number(n))
}

/// The text of a string from what stands between its quotes, which `scan` has read as such.
fn string(inner: &str, escaped: bool) -> String {
    if !escaped {
        return inner.to_owned();
    }
    let bytes = inner.as_bytes();
    let mut out = String::with_capacity(inner.len());
    let mut at = 0;
    // A `\` is ASCII, so both sides of one are boundaries of characters.
    while at < bytes.len() {
        if bytes[at] != b'\\' {
            // A run without an escape is copied at once.
            let from = at;
            while at < bytes.len() && bytes[at] != b'\\' {
                at += 1;
            }
            out.push_str(&inner[from..at]);
            continue;
        }
        // Escapes often follow one another, and most are one letter: no search and no new slice for those.
        let letter = bytes[at + 1];
        at += 2;
        out.push(match letter {
            b'b' => '\u{8}',
            b'f' => '\u{c}',
            b'n' => '\n',
            b'r' => '\r',
            b't' => '\t',
            b'u' => {
                let (character, length) = unicode(&inner[at..]);
                at += length;
                character
            }
            // `"`, `\` and `/` stand for themselves.
            other => char::from(other),
        });
    }
    out
}

/// The character of a `\u` escape whose digits `text` starts with, and how many bytes of `text` belong to it.
fn unicode(text: &str) -> (char, usize) {
    let high = hex4(&text[0..4]);
    if !(0xd800..0xdc00).contains(&high) {
        return (char::from_u32(high).expect("not a surrogate"), 4);
    }
    // `\uD8xx\uDCxx`: two halves of one character.
    let low = hex4(&text[6..10]);
    let both = 0x10000 + ((high - 0xd800) << 10) + (low - 0xdc00);
    (char::from_u32(both).expect("a pair"), 10)
}

fn hex4(digits: &str) -> u32 {
    u32::from_str_radix(digits, 16).expect("four hexadecimal digits")
}

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Refused { at, why } => write!(f, "{why}, at byte {at}"),
        }
    }
}

impl std::error::Error for Refused {}
