// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `application/x-www-form-urlencoded`: the body that an HTML form posts, and
//! the query of a URL (WHATWG URL Standard, section 5.1). Pure: bytes in,
//! fields out.
//!
//! Where this differs from the standard's parser, which never fails: what that
//! parser would keep or replace in a damaged input is refused here, so a
//! program never stores a value that the client did not send, and the input
//! has limits.
//!
//! | Input | The standard | Here |
//! |---|---|---|
//! | `%` without two hex digits after it (`a=50%`, `a=%zz`) | kept as typed | `BadEscape` |
//! | Bytes that are not UTF-8 after decoding (`a=%ff`) | U+FFFD | `NotUtf8` |
//! | A raw byte of 128 or more that is not UTF-8 as it stands, also one that the next `%XX` would complete | decoded with its neighbors | `NotUtf8` |
//! | More than `max_bytes` of input | taken | `TooLarge` |
//! | More than `max_fields` fields | taken | `TooManyFields` |
//!
//! Everything else is as the standard says: fields are split at `&`, empty
//! pieces are skipped, a name ends at the first `=`, a piece without one has an
//! empty value, a name may be empty, `+` is a space and `%2B` is a plus, a byte
//! order mark is kept, and a name that comes twice is kept twice, in order.

use crate::router::percent_decode;

/// The most fields that `Limits::default` takes.
pub const MAX_FIELDS: usize = 100;
/// The most bytes of input that `Limits::default` takes.
pub const MAX_BYTES: usize = 64 * 1024;

/// How much `parse` takes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Limits {
    /// The most fields.
    pub max_fields: usize,
    /// The most bytes of input, as sent.
    pub max_bytes: usize,
}

impl Default for Limits {
    fn default() -> Limits {
        Limits { max_fields: MAX_FIELDS, max_bytes: MAX_BYTES }
    }
}

/// Why an input is not a form.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Refused {
    TooLarge,
    TooManyFields,
    BadEscape,
    NotUtf8,
}

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Refused::TooLarge => "the form is too large",
            Refused::TooManyFields => "the form has too many fields",
            Refused::BadEscape => "the form has a bad %-escape",
            Refused::NotUtf8 => "the form is not UTF-8",
        })
    }
}

impl std::error::Error for Refused {}

/// The fields of a form body or of a query (`request.query`, without the `?`),
/// in the order sent. `a=1&b=x+y%21` is `[("a", "1"), ("b", "x y!")]`.
pub fn parse(input: &[u8], limits: &Limits) -> Result<Vec<(String, String)>, Refused> {
    if input.len() > limits.max_bytes {
        return Err(Refused::TooLarge);
    }
    let text = std::str::from_utf8(input).map_err(|_| Refused::NotUtf8)?;
    let mut fields = Vec::new();
    for piece in text.split('&').filter(|piece| !piece.is_empty()) {
        if fields.len() == limits.max_fields {
            return Err(Refused::TooManyFields);
        }
        let (name, value) = piece.split_once('=').unwrap_or((piece, ""));
        fields.push((decode(name)?, decode(value)?));
    }
    Ok(fields)
}

/// The value of the first field called `name`.
pub fn get<'a>(fields: &'a [(String, String)], name: &str) -> Option<&'a str> {
    fields.iter().find(|(field, _)| field == name).map(|(_, value)| value.as_str())
}

fn decode(part: &str) -> Result<String, Refused> {
    let escapes_are_whole = part.split('%').skip(1).all(|after| {
        matches!(after.as_bytes(), [a, b, ..] if a.is_ascii_hexdigit() && b.is_ascii_hexdigit())
    });
    if !escapes_are_whole {
        return Err(Refused::BadEscape);
    }
    // Every escape is whole, so what `percent_decode` can still refuse is the bytes.
    percent_decode(&part.replace('+', " ")).ok_or(Refused::NotUtf8)
}
