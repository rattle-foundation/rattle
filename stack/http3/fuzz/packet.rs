// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for QUIC frames (`http3::quic::frame`). See `run.sh`.

#![no_main]

use http3::quic::frame::decode;

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    let mut input = data;
    while !input.is_empty() {
        let Ok((frame, used)) = decode(input) else {
            break;
        };
        assert!(used > 0 && used <= input.len());
        // What is read, written and read again is the same.
        let mut written = Vec::new();
        if frame.encode(&mut written).is_ok() {
            assert_eq!(decode(&written), Ok((frame, written.len())));
        }
        input = &input[used..];
    }
    0
}
