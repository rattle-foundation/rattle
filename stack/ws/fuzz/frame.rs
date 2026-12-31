// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the frame reader (`ws::decode::Decoder`): the frames of a peer, in any split, from either
//! end of a connection, with and without `permessage-deflate`. See `run.sh`.

#![no_main]

use ws::close::Error;
use ws::decode::{Decoder, Event, Limits, Message, Role};
use ws::encode::{Encoder, Keys};

/// A client's mask key for one frame.
fn keys() -> Keys {
    Box::new(|| [0x37, 0xfa, 0x21, 0x3d])
}

/// What reading `input` in pieces of `piece` bytes gives, and how many bytes were used.
fn read(input: &[u8], piece: usize, role: Role, max: usize, deflate: bool) -> (Vec<Event>, Result<usize, Error>) {
    let limits = Limits::new(max);
    let mut decoder = if deflate { Decoder::new_deflate(role, limits) } else { Decoder::new(role, limits) };
    let (mut events, mut at) = (Vec::new(), 0);
    while at < input.len() {
        let end = input.len().min(at + piece.max(1));
        match decoder.feed(&input[at..end]) {
            Ok((used, event)) => {
                // An event comes only with the bytes that were read for it.
                assert!(used > 0 && used <= end - at);
                at += used;
                events.extend(event);
                // What is held is the message in progress and one control payload, each within its own limit.
                assert!(decoder.buffered() <= max + 125);
            }
            Err(error) => return (events, Err(error)),
        }
    }
    (events, Ok(at))
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte is the size of the pieces, the second the end that reads and whether the extension is
    // negotiated, the third the limit on a frame and on a message.
    let [piece, kind, limit, input @ ..] = data else {
        return 0;
    };
    let role = if kind & 1 == 0 { Role::Server } else { Role::Client };
    let deflate = kind & 2 != 0;
    let max = 32 + usize::from(*limit) * 16;
    let whole = read(input, input.len(), role, max, deflate);
    // Bytes cut into any pieces give the same events and the same end.
    assert_eq!(read(input, usize::from(*piece), role, max, deflate), whole);
    let (events, _) = whole;
    // Each event, written by the encoder of the other end, reads back as itself.
    for event in &events {
        let mut encoder = match (role, deflate) {
            (Role::Server, false) => Encoder::client(keys()),
            (Role::Server, true) => Encoder::client_deflate(keys()),
            (Role::Client, false) => Encoder::new(),
            (Role::Client, true) => Encoder::deflate(),
        };
        let bytes = match event {
            Event::Message(Message::Text(text)) => encoder.text(text, true),
            Event::Message(Message::Binary(data)) => encoder.binary(data, true),
            Event::Ping(payload) => encoder.ping(payload),
            Event::Pong(payload) => encoder.pong(payload),
            Event::Close(Some(close)) => encoder.close(close.code, &close.reason),
            Event::Close(None) => encoder.close_without_code(),
        };
        let bytes = bytes.expect("a frame that was read is one that can be written");
        // A whole compressed message goes out in one frame, which may need a limit of its own.
        let room = max.max(bytes.len());
        assert_eq!(read(&bytes, usize::from(*piece), role, room, deflate), (vec![event.clone()], Ok(bytes.len())));
    }
    0
}
