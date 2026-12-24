// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the request head reader (`http::request::parse`). See `run.sh`.

#![no_main]

use http::request::{Parsed, Request, parse};

fn written(request: &Request) -> Vec<u8> {
    let query = request.query.as_ref().map(|q| format!("?{q}")).unwrap_or_default();
    let mut head = format!("{} {}{query} HTTP/{}.{}\r\n", request.method, request.path, request.version.0, request.version.1);
    for (name, value) in &request.headers {
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    head.push_str("\r\n");
    head.into_bytes()
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    let whole = parse(data);
    let Ok(Parsed::Done(request, taken)) = &whole else {
        return 0;
    };
    assert!(*taken <= data.len());
    // The bytes after the head do not change what is read, and no shorter prefix is a whole head.
    assert_eq!(parse(&data[..*taken]), whole);
    assert_eq!(parse(&data[..*taken - 1]), Ok(Parsed::Incomplete));
    assert_eq!(parse(&data[..*taken / 2]), Ok(Parsed::Incomplete));
    let _ = (request.framing(), request.wants_close(), request.expects_continue());
    // What is read, written and read again is the same. Writing adds one space after each colon, which may
    // take a head that was at the limit past it.
    let again = written(request);
    if again.len() <= http::request::MAX_HEAD {
        assert_eq!(parse(&again), Ok(Parsed::Done(request.clone(), again.len())));
    }
    0
}
