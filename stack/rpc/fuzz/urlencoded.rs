// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the reader of an `application/x-www-form-urlencoded` body (`rpc::form::Form::read`).
//! See `run.sh`.

#![no_main]

use rpc::form::{BadForm, Form, MAX_PARTS, URLENCODED};

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    let form = match Form::read(URLENCODED, data) {
        Ok(form) => form,
        Err(_) => return 0,
    };
    // A urlencoded body carries fields and no files, and at most `MAX_PARTS` of them.
    assert!(form.files.is_empty());
    assert!(form.fields.len() <= MAX_PARTS);
    // An empty pair adds nothing, so a body with one more `&` at its end reads as the same form.
    assert_eq!(Form::read(URLENCODED, &[data, b"&"].concat()), Ok(form.clone()));
    // A pair with a bad percent escape is refused, and the whole body with it.
    if form.fields.len() < MAX_PARTS {
        assert_eq!(Form::read(URLENCODED, &[data, b"&a=%zz"].concat()), Err(BadForm("a bad percent escape")));
    }
    0
}
