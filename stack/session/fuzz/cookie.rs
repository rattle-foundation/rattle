// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the reader of a request's `Cookie` fields (`session::cookie::Cookies`): any bytes as the
//! fields of a request, and the pairs that read back. See `run.sh`.

#![no_main]

use session::cookie::{Cookies, MAX_PAIR};

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // A byte says how many fields there are, and a NUL ends each one, so a field is one `&str`.
    let Some((&count, rest)) = data.split_first() else {
        return 0;
    };
    let Ok(rest) = std::str::from_utf8(rest) else {
        return 0;
    };
    let fields: Vec<&str> = rest.split('\0').take(1 + usize::from(count % 8)).collect();
    let cookies = Cookies::parse_fields(fields.iter().copied());
    // A pair is a name with at least one byte, and a name and value within `MAX_PAIR` bytes together.
    for (name, value) in cookies.pairs() {
        assert!(!name.is_empty());
        assert!(name.len() + value.len() <= MAX_PAIR);
    }
    // What is read, written as one field and read again is the same, in the same order.
    let written: Vec<String> = cookies.pairs().iter().map(|(name, value)| format!("{name}={value}")).collect();
    assert_eq!(Cookies::parse(&written.join("; ")).pairs(), cookies.pairs());
    0
}
