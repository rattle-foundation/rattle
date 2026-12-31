// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the decompressors (`compress::inflate`, `gunzip` and `unzlib`), which read the bodies that
//! a peer sent compressed. See `run.sh`.

#![no_main]

use compress::Error;

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte sets the limit on the output; the rest is the stream.
    let Some((&limit, stream)) = data.split_first() else {
        return 0;
    };
    let max = usize::from(limit) * 32;
    // No output is longer than the limit, and what is read, written and read again is the same.
    let plain = compress::inflate(stream, max);
    if let Ok(out) = &plain {
        assert!(out.len() <= max);
        assert_eq!(compress::inflate(&compress::deflate(out), max), plain);
        // The limit is exact for a whole stream: one byte less refuses a longer output.
        assert_eq!(compress::inflate(stream, out.len()), plain);
        if !out.is_empty() {
            assert_eq!(compress::inflate(stream, out.len() - 1), Err(Error::TooLarge));
        }
    }
    let gunzipped = compress::gunzip(stream, max);
    if let Ok(out) = &gunzipped {
        assert!(out.len() <= max);
        assert_eq!(compress::gunzip(&compress::gzip(out), max), gunzipped);
    }
    let unzlibbed = compress::unzlib(stream, max);
    if let Ok(out) = &unzlibbed {
        assert!(out.len() <= max);
        assert_eq!(compress::unzlib(&compress::zlib(out), max), unzlibbed);
    }
    0
}
