// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the JSON reader and writer (`json::decode` and `json::encode`), which read and write the
//! bodies of requests and answers. See `run.sh`.

#![no_main]

use json::{MAX_DEPTH, Refused, Value, decode, encode};

/// How deep `value` nests arrays and objects.
fn depth(value: &Value) -> usize {
    match value {
        Value::Array(items) => 1 + items.iter().map(depth).max().unwrap_or(0),
        Value::Object(entries) => 1 + entries.iter().map(|(_, value)| depth(value)).max().unwrap_or(0),
        _ => 0,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // Only UTF-8 is JSON text, and a body from a peer may be anything at all.
    let Ok(text) = std::str::from_utf8(data) else {
        return 0;
    };
    let value = match decode(text) {
        Ok(value) => value,
        // A refusal names a byte of the text, never one past its end.
        Err(Refused { at, .. }) => {
            assert!(at <= text.len());
            return 0;
        }
    };
    // Nesting is bounded, so a hostile body cannot exhaust the stack.
    assert!(depth(&value) <= MAX_DEPTH);
    // What is read, written and read again is the same value.
    assert_eq!(decode(&encode(&value)).as_ref(), Ok(&value));
    0
}
