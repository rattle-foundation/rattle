//! `json`: JSON values, read and written, for the Rattle back end.
//!
//! Owns: `Value`, `decode`, `valid`, `encode`, `wire` (a program's own types as
//! JSON: `Wire`, `record!`, `to_string`, `from_str`, `path_to_error`), `pointer` (JSON Pointer,
//! RFC 6901), `patch` (JSON Patch, RFC 6902), `merge` (JSON Merge Patch, RFC
//! 7396) and `schema` (a subset of JSON Schema draft 2020-12). Pure: no I/O.
//! The properties it keeps, tested in `tests.rs`: `decode(encode(v)) == v`
//! for every value with finite numbers; `decode` accepts exactly RFC 8259
//! JSON (no trailing commas, no leading zeros, no lone surrogates, nothing
//! after the value) and refuses nesting deeper than `MAX_DEPTH`, so a hostile
//! body cannot exhaust the stack; object keys keep their order, and a
//! repeated key is refused rather than silently picking one.
//!
//! `pointer`, `patch` and `merge` are tested in their own `tests.rs` files.
//! `patch::operations` reads a patch document into operations, and
//! `patch::apply` bounds the document it builds (`MAX_SIZE` nodes,
//! `MAX_BYTES` bytes of strings and keys, `MAX_DEPTH` deep, before and
//! after every operation, and before a value is copied) and names the
//! operation that failed.
//!
//! Like `ui`, these files are Rattle's Rust dialect (`.rs`), so rustc builds
//! them today; contracts come when a file is renamed to `.rt`. The part that
//! reads a stranger's bytes first, `scan`, has its contracts in `scan.rt`.

mod decode;
mod encode;
pub mod merge;
pub mod patch;
pub mod pointer;
// `scan.rt` beside it is the same text with contracts, and Rattle refuses a module that has two files.
#[path = "scan.rs"]
mod scan;
mod run;
pub mod schema;
pub mod wire;

pub use decode::{decode, Refused};
pub use scan::MAX_DEPTH;

/// Whether `text` is one JSON value by RFC 8259, nested at most `MAX_DEPTH` deep, without building the value. A
/// repeated key or a number too large for an `f64` is JSON, and `decode` refuses it all the same.
pub fn valid(text: &str) -> bool {
    scan::valid(text.as_bytes())
}
pub use encode::{encode, quote};
pub use wire::{from_str, path_to_error, to_string, Mismatch, Unreadable, Wire};

#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Null,
    Bool(bool),
    Number(f64),
    String(String),
    Array(Vec<Value>),
    /// Keys in the order they were written; no key twice.
    Object(Vec<(String, Value)>),
}

impl Value {
    /// The value under `key`, if this is an object that has it.
    pub fn get(&self, key: &str) -> Option<&Value> {
        match self {
            Value::Object(entries) => entries.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }

    pub fn as_str(&self) -> Option<&str> {
        match self {
            Value::String(s) => Some(s),
            _ => None,
        }
    }

    pub fn as_f64(&self) -> Option<f64> {
        match self {
            Value::Number(n) => Some(*n),
            _ => None,
        }
    }
}

#[cfg(test)]
mod tests;
