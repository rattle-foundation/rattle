// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the message reader (`postgres::message::Decoder`): the replies of a server, in any split,
//! and the limit on the size of one message. See `run.sh`.

#![no_main]

use postgres::message::{Backend, Decoder};

/// The messages in `input`, fed `piece` bytes at a time, and whether reading ended in an error.
fn read(input: &[u8], piece: usize, max: usize) -> (Vec<Backend>, bool) {
    let mut decoder = Decoder::new(max);
    let (mut messages, mut at) = (Vec::new(), 0);
    while at < input.len() {
        let end = input.len().min(at + piece.max(1));
        decoder.feed(&input[at..end]);
        at = end;
        loop {
            match decoder.next_message() {
                Ok(Some(message)) => messages.push(message),
                Ok(None) => break,
                Err(_) => return (messages, true),
            }
        }
    }
    (messages, false)
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte is the size of the pieces, the second the limit on one message body.
    let [piece, limit, input @ ..] = data else {
        return 0;
    };
    let max = usize::from(*limit) * 32;
    let (whole, whole_failed) = read(input, input.len(), max);
    // Bytes cut into any pieces give the same messages, and the same error.
    assert_eq!(read(input, usize::from(*piece), max), (whole.clone(), whole_failed));
    // A limit does not change how a message is read, only which ones are refused: with no room for a body at all
    // they are the first of these.
    let (tight, _) = read(input, input.len(), 0);
    assert!(tight.len() <= whole.len());
    assert_eq!(tight, whole[..tight.len()]);
    0
}
