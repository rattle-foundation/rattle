// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the reader and the writer of a `multipart/form-data` body (`rpc::form::Form`): a body
//! read with a boundary from the input, bounded, and the same form written and read again. See `run.sh`.

#![no_main]

use rpc::form::{Form, MAX_PARTS, MULTIPART};

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte is the length of the boundary, which comes next; the rest is the body.
    let Some((&length, rest)) = data.split_first() else {
        return 0;
    };
    let (boundary, body) = rest.split_at(rest.len().min(usize::from(length) % 71));
    let Ok(boundary) = std::str::from_utf8(boundary) else {
        return 0;
    };
    let content_type = format!("{MULTIPART}; boundary={boundary}");
    let form = match Form::read(&content_type, body) {
        Ok(form) => form,
        Err(_) => return 0,
    };
    // A body carries at most `MAX_PARTS` parts, fields and files together.
    assert!(form.fields.len() + form.files.len() <= MAX_PARTS);
    // Anything before the first boundary is a preamble, which is skipped (RFC 2046 section 5.1.1).
    let mut with_preamble = b"this is not a part\r\n".to_vec();
    with_preamble.extend_from_slice(body);
    assert_eq!(Form::read(&content_type, &with_preamble), Ok(form.clone()));
    // What is read, written and read again is the same form, and the boundary of the writer is in none of its
    // content, so no value or file can end a part.
    let (written_type, written) = form.to_multipart();
    let (_, ours) = written_type.split_once("boundary=").expect("the boundary follows the media type");
    let holds = |text: &str| text.contains(ours);
    assert!(!form.fields.iter().any(|(name, value)| holds(name) || holds(value)));
    assert!(!form.files.iter().any(|file| holds(&file.field) || holds(&file.name)));
    let appears = |bytes: &[u8]| bytes.windows(ours.len()).any(|window| window == ours.as_bytes());
    assert!(!form.files.iter().any(|file| appears(&file.bytes)));
    // A part's `Content-Type` cannot hold a CR or an LF: the writer puts a space there, which is what reads back.
    if form.files.iter().all(|file| !file.content_type.contains(['\r', '\n'])) {
        assert_eq!(Form::read(&written_type, &written), Ok(form));
    }
    0
}
