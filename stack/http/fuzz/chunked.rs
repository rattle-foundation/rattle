// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the chunked body reader (`http::chunked::Decoder`). See `run.sh`.

#![no_main]

use http::chunked::{Decoder, Error, Limits};

/// What reading `input` in pieces of the sizes of `cuts` (used in turn) gives.
fn read(input: &[u8], cuts: &[u8]) -> Result<(bool, usize, Vec<u8>), Error> {
    let mut decoder = Decoder::new(Limits::new(1 << 20));
    let (mut at, mut turn) = (0, 0);
    while at < input.len() && !decoder.is_done() {
        let size = match cuts.get(turn % cuts.len().max(1)) {
            Some(&cut) => usize::from(cut % 32) + 1,
            None => input.len(),
        };
        let end = input.len().min(at + size);
        let taken = decoder.feed(&input[at..end])?;
        assert!(decoder.is_done() || taken == end - at);
        at += taken;
        turn += 1;
    }
    Ok((decoder.is_done(), at, decoder.into_body()))
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte says how many of the next ones are the sizes of the pieces.
    let Some((&count, rest)) = data.split_first() else {
        return 0;
    };
    let (cuts, input) = rest.split_at(rest.len().min(usize::from(count % 8)));
    let whole = read(input, &[]);
    // A message cut into any pieces gives the same result as in one piece.
    assert_eq!(read(input, cuts), whole);
    assert_eq!(read(input, &[0]), whole);
    // What is read, written as one chunk and read again is the same.
    if let Ok((true, _, body)) = whole {
        let mut again = Vec::new();
        if !body.is_empty() {
            again.extend_from_slice(format!("{:x}\r\n", body.len()).as_bytes());
            again.extend_from_slice(&body);
            again.extend_from_slice(b"\r\n");
        }
        again.extend_from_slice(b"0\r\n\r\n");
        assert_eq!(read(&again, &[]), Ok((true, again.len(), body)));
    }
    0
}
