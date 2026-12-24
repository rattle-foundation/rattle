// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for HPACK's strings and integers (`http2::hpack::{huffman, integer}`). See `run.sh`.

#![no_main]

use http2::hpack::{Error, huffman, integer};

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // Any bytes can be coded and come back.
    let mut coded = Vec::new();
    huffman::encode(data, &mut coded);
    assert_eq!(coded.len(), huffman::encoded_len(data));
    assert_eq!(huffman::decode(&coded).as_deref(), Ok(data));
    // The reader is strict: what it takes is the one coding of what it gives.
    if let Ok(plain) = huffman::decode(data) {
        let mut again = Vec::new();
        huffman::encode(&plain, &mut again);
        assert_eq!(again, data);
    }
    // An integer read, written and read again is the same; the bytes after it do not matter, and a shorter
    // prefix is cut short.
    for prefix in 1..=8 {
        let Ok((value, used)) = integer::decode(prefix, data) else {
            continue;
        };
        assert_eq!(integer::decode(prefix, &data[..used]), Ok((value, used)));
        assert_eq!(integer::decode(prefix, &data[..used - 1]), Err(Error::Truncated));
        let mut again = Vec::new();
        assert_eq!(integer::encode(prefix, data[0], value, &mut again), Ok(()));
        assert!(again.len() <= used);
        assert_eq!(integer::decode(prefix, &again), Ok((value, again.len())));
    }
    0
}
