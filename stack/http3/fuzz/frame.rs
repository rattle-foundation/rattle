// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the frames of an HTTP/3 stream (`http3::frame::Reader`). See `run.sh`.

#![no_main]

use http3::error::ErrorCode;
use http3::frame::{Event, Place, Reader};
use http3::quic::Side;

/// What the stream holds when read `piece` bytes at a time, with the pieces of one DATA frame joined.
fn read(input: &[u8], piece: usize, place: Place, from: Side) -> (Vec<Event>, Result<(), ErrorCode>) {
    let mut reader = Reader::new(place, from, 1 << 16);
    let mut events: Vec<Event> = Vec::new();
    for bytes in input.chunks(piece.max(1)) {
        let mut new = Vec::new();
        let result = reader.read(bytes, &mut new);
        for event in new {
            match (events.last_mut(), event) {
                (Some(Event::Data(held)), Event::Data(more)) => held.extend(more),
                (_, event) => events.push(event),
            }
        }
        if let Err(error) = result {
            return (events, Err(error));
        }
    }
    (events, reader.end())
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    let [piece, kind, input @ ..] = data else {
        return 0;
    };
    let place = [Place::Control, Place::Request, Place::Push][usize::from(kind % 3)];
    let from = if kind & 4 == 0 { Side::Client } else { Side::Server };
    // A stream cut into any pieces gives the same frames and the same end.
    assert_eq!(read(input, usize::from(*piece), place, from), read(input, input.len(), place, from));
    0
}
