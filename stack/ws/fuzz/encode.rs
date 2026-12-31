// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the frame writer (`ws::encode::Encoder`): a message written in one frame or in fragments,
//! and the control frames around it, read back by the decoder of the other end. See `run.sh`.

#![no_main]

use std::str::from_utf8;
use ws::close::{Close, CloseCode};
use ws::decode::{Decoder, Event, Limits, Message, Role};
use ws::encode::{Encoder, Keys, SendError};

/// A client's mask key for one frame.
fn keys() -> Keys {
    Box::new(|| [0x37, 0xfa, 0x21, 0x3d])
}

/// Takes a byte that is a length, then that many bytes (or what is left).
fn take<'a>(input: &mut &'a [u8]) -> &'a [u8] {
    let Some((&length, rest)) = input.split_first() else {
        return &[];
    };
    let (bytes, rest) = rest.split_at(rest.len().min(usize::from(length)));
    *input = rest;
    bytes
}

/// The events of reading `written` in pieces of `piece` bytes, by the end of `role`.
fn read(written: &[u8], piece: usize, role: Role) -> Vec<Event> {
    let mut decoder = Decoder::new(role, Limits::new(1 << 16));
    let (mut events, mut at) = (Vec::new(), 0);
    while at < written.len() {
        let end = written.len().min(at + piece.max(1));
        match decoder.feed(&written[at..end]) {
            Ok((used, event)) => {
                assert!(used > 0 && used <= end - at);
                at += used;
                events.extend(event);
            }
            // A frame this crate wrote is one this crate reads.
            Err(error) => panic!("a frame of ours is refused: {error:?}"),
        }
    }
    events
}

/// A message written in `parts` fragments, and the bytes to read it back from. `None` when a text fragment is not
/// UTF-8, which only `&str` reaches the writer as.
fn message(encoder: &mut Encoder, input: &mut &[u8], parts: usize, text: bool) -> Option<(Vec<u8>, Message)> {
    let (mut written, mut joined) = (Vec::new(), Vec::new());
    for at in 0..parts {
        let fragment = take(input);
        let last = at + 1 == parts;
        let frame = if text {
            let fragment = from_utf8(fragment).ok()?;
            joined.extend_from_slice(fragment.as_bytes());
            encoder.text(fragment, last)
        } else {
            joined.extend_from_slice(fragment);
            encoder.binary(fragment, last)
        };
        written.extend(frame.expect("a fragment with no message open"));
    }
    let message = if text { Message::Text(String::from_utf8(joined).ok()?) } else { Message::Binary(joined) };
    Some((written, message))
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte is the size of the pieces the decoder is given; then one operation after another.
    let Some((&piece, mut input)) = data.split_first() else {
        return 0;
    };
    while let Some((&op, rest)) = input.split_first() {
        input = rest;
        // A client's frames are masked and a server's are not, so the end that writes chooses the end that reads.
        let (role, mut encoder) = if op & 1 == 0 {
            (Role::Server, Encoder::client(keys()))
        } else {
            (Role::Client, Encoder::new())
        };
        match op % 3 {
            // A text message or a binary one, of one to four fragments.
            0 | 1 => {
                let parts = 1 + usize::from((op >> 4) & 3);
                let Some((written, message)) = message(&mut encoder, &mut input, parts, op % 3 == 0) else {
                    continue;
                };
                // A message written in any number of fragments is read as one, in any split.
                assert_eq!(read(&written, usize::from(piece), role), vec![Event::Message(message.clone())]);
                assert_eq!(read(&written, written.len(), role), vec![Event::Message(message)]);
            }
            // A ping, a pong and a close frame, whose payload is at most 125 bytes and a close reason 123 of them.
            _ => {
                let payload = take(&mut input);
                match encoder.ping(payload) {
                    Ok(written) => {
                        assert!(payload.len() <= 125);
                        assert_eq!(read(&written, usize::from(piece), role), vec![Event::Ping(payload.to_vec())]);
                    }
                    Err(error) => assert_eq!(error, SendError::TooLong),
                }
                match encoder.pong(payload) {
                    Ok(written) => {
                        assert_eq!(read(&written, usize::from(piece), role), vec![Event::Pong(payload.to_vec())])
                    }
                    Err(error) => assert_eq!(error, SendError::TooLong),
                }
                // After a close frame nothing else is written (section 5.5.1).
                let reason = from_utf8(payload).unwrap_or("");
                match encoder.close(CloseCode::NORMAL, reason) {
                    Ok(written) => {
                        let close = Close { code: CloseCode::NORMAL, reason: reason.to_string() };
                        assert_eq!(read(&written, usize::from(piece), role), vec![Event::Close(Some(close))]);
                        assert_eq!(encoder.ping(b""), Err(SendError::Closed));
                    }
                    Err(error) => assert_eq!(error, SendError::TooLong),
                }
            }
        }
    }
    0
}
