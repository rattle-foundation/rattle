// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the frame reader and writer (`http2::frame`). See `run.sh`.

#![no_main]

use http2::frame::{DEFAULT_MAX_FRAME_SIZE, Frame, FrameError, decode, encode};

/// The frames of `input`, fed to the reader `piece` bytes at a time, and how it ended: `Ok` with the bytes of
/// a frame not yet whole, or the error.
fn read(input: &[u8], piece: usize, max: u32) -> (Vec<Frame>, Result<usize, FrameError>) {
    let (mut frames, mut held) = (Vec::new(), Vec::new());
    for bytes in input.chunks(piece.max(1)) {
        held.extend_from_slice(bytes);
        loop {
            match decode(&held, max) {
                Ok(Some((frame, used))) => {
                    assert!(used <= held.len());
                    held.drain(..used);
                    frames.push(frame);
                }
                Ok(None) => break,
                Err(error) => return (frames, Err(error)),
            }
        }
    }
    (frames, Ok(held.len()))
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte is the size of the pieces, the second the largest frame we take.
    let [piece, limit, input @ ..] = data else {
        return 0;
    };
    let max = if *limit == 0 { DEFAULT_MAX_FRAME_SIZE } else { u32::from(*limit) };
    let (frames, end) = read(input, input.len(), max);
    // Bytes cut into any pieces give the same frames and the same end. After an error the bytes left over are
    // not compared: the connection is closed.
    assert_eq!(read(input, usize::from(*piece), max), (frames.clone(), end));
    // What is read, written and read again is the same, and no shorter prefix of it is a whole frame.
    for frame in &frames {
        let mut written = Vec::new();
        encode(frame, &mut written);
        assert_eq!(decode(&written, max), Ok(Some((frame.clone(), written.len()))));
        assert_eq!(decode(&written[..written.len() - 1], max), Ok(None));
    }
    0
}
