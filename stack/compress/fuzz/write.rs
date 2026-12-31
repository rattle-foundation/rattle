// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the writers of `compress` (`deflate`, `gzip`, `zlib` and the two checksums): what each one
//! writes, its own reader reads back. See `run.sh`.

#![no_main]

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // The first byte says where the body is cut in two, for the checksums taken in parts.
    let Some((&cut, body)) = data.split_first() else {
        return 0;
    };
    // A body written and read again is the same, with a limit of exactly its length.
    let deflated = compress::deflate(body);
    assert_eq!(compress::inflate(&deflated, body.len()), Ok(body.to_vec()));
    let gzipped = compress::gzip(body);
    assert_eq!(compress::gunzip(&gzipped, body.len()), Ok(body.to_vec()));
    let zlibbed = compress::zlib(body);
    assert_eq!(compress::unzlib(&zlibbed, body.len()), Ok(body.to_vec()));
    // The gzip and zlib formats are the DEFLATE stream with their framing: ten bytes before it and eight after,
    // two before it and four after.
    assert_eq!(gzipped.len(), deflated.len() + 18);
    assert_eq!(zlibbed.len(), deflated.len() + 6);
    // A checksum taken in two parts is the one of the whole.
    let (head, tail) = body.split_at(usize::from(cut) % (body.len() + 1));
    assert_eq!(compress::crc32::update(compress::crc32::crc32(head), tail), compress::crc32::crc32(body));
    assert_eq!(compress::zlib::update(compress::adler32(head), tail), compress::adler32(body));
    0
}
