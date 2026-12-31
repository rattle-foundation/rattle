//! Writing a `Value` as compact JSON text.
//!
//! Owns: escaping and number formatting.
//! Never absorbs: reading, which is `decode.rs`.
//! A number that is not finite has no JSON form and is written as `null`,
//! as JavaScript's `JSON.stringify` does.

use crate::Value;
use std::fmt::Write;

/// Below 2^53 every integer is an f64 of its own.
const EXACT: f64 = 9_007_199_254_740_992.0;

pub fn encode(value: &Value) -> String {
    let mut out = String::with_capacity(128);
    write(value, &mut out);
    out
}

fn write(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) if !n.is_finite() => out.push_str("null"),
        // An integer that an f64 holds exactly prints the same as an i64, in a
        // fraction of the time. -0 is not one: it prints its sign.
        Value::Number(n) if n.abs() < EXACT && n.fract() == 0.0 && !(*n == 0.0 && n.is_sign_negative()) => {
            write_whole(*n as i64, out)
        }
        // Rust prints the shortest text that reads back to the same f64.
        Value::Number(n) => write!(out, "{n}").expect("String"),
        Value::String(s) => quote(s, out),
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write(item, out);
            }
            out.push(']');
        }
        Value::Object(entries) => {
            out.push('{');
            for (i, (key, item)) in entries.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                quote(key, out);
                out.push(':');
                write(item, out);
            }
            out.push('}');
        }
    }
}

/// Writes a whole number the way `i64`'s own printing does: a minus for a
/// negative, then its digits and nothing else. `write!` reaches that through
/// the formatting machinery, which is most of what a document of numbers
/// spends; here the digits go into a stack buffer that is then one copy.
#[inline]
fn write_whole(n: i64, out: &mut String) {
    let mut digits = [0u8; 20];
    let mut at = digits.len();
    let mut left = n.unsigned_abs();
    loop {
        at -= 1;
        digits[at] = b'0' + (left % 10) as u8;
        left /= 10;
        if left == 0 {
            break;
        }
    }
    if n < 0 {
        at -= 1;
        digits[at] = b'-';
    }
    out.push_str(std::str::from_utf8(&digits[at..]).expect("digits and a minus"));
}

/// Writes `s` as a JSON string. A program that writes its JSON piece by
/// piece and has no numbers in it does not carry the number formatting
/// that `encode` needs, which is most of a small browser app's encoder.
pub fn quote(s: &str, out: &mut String) {
    out.push('"');
    let bytes = s.as_bytes();
    // The text between two characters to escape is copied at once, and its
    // end is looked for eight bytes at a time where the bytes allow it. All
    // of the characters to escape are ASCII, so each run starts and ends at
    // a character's edge.
    let mut run = 0;
    loop {
        let mut at = run + crate::run::words(&bytes[run..]);
        while let Some(&byte) = bytes.get(at) {
            if matches!(byte, b'"' | b'\\' | 0..=0x1f) {
                break;
            }
            at += 1;
        }
        out.push_str(&s[run..at]);
        if at == bytes.len() {
            break;
        }
        let b = bytes[at];
        run = at + 1;
        match b {
            b'"' => out.push_str("\\\""),
            b'\\' => out.push_str("\\\\"),
            b'\n' => out.push_str("\\n"),
            b'\r' => out.push_str("\\r"),
            b'\t' => out.push_str("\\t"),
            b => write!(out, "\\u{b:04x}").expect("String"),
        }
    }
    out.push('"');
}
