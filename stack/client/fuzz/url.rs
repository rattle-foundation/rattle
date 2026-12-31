// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the URL reader (`client::url::Url::parse` and `Url::join`): a URL read, written out and
//! read again is the same, and the reference of a redirect gives a target that cannot split the request line. See
//! `run.sh`.

#![no_main]

use client::url::Url;

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // Only UTF-8 is a URL. Everything up to a NUL is the URL, and the rest is a reference read at it.
    let Ok(text) = std::str::from_utf8(data) else {
        return 0;
    };
    let (text, reference) = text.split_once('\0').unwrap_or((text, ""));
    let Ok(url) = Url::parse(text) else {
        return 0;
    };
    // The target holds no byte that could end or split the request line, and the port is one that was read.
    assert!(url.target.starts_with('/'));
    assert!(url.target.bytes().all(|b| (0x21..=0x7e).contains(&b)));
    assert!(url.port != 0);
    // What is read, written out and read again is the same URL.
    assert_eq!(Url::parse(&url.to_string()), Ok(url.clone()));
    // A reference read at it obeys the same rules, and the URL it gives is read back the same way.
    let Ok(joined) = url.join(reference) else {
        return 0;
    };
    assert!(joined.target.starts_with('/'));
    assert!(joined.target.bytes().all(|b| (0x21..=0x7e).contains(&b)));
    assert_eq!(Url::parse(&joined.to_string()), Ok(joined.clone()));
    0
}
