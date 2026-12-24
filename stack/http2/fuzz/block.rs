// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the header block reader (`http2::hpack::Decoder`) on any bytes. See `run.sh`.

#![no_main]

use http2::hpack::{DEFAULT_TABLE_SIZE, Decoder, DynamicTable, Encoder, Header};

fn check(table: &DynamicTable, allowed: usize) {
    assert_eq!(table.iter().map(|entry| entry.size()).sum::<usize>(), table.size());
    assert!(table.size() <= table.max_size() && table.max_size() <= allowed);
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // Two bytes set the limits; then come blocks, each after a byte that is its length.
    let [table_size, list_size, ref rest @ ..] = *data else {
        return 0;
    };
    let allowed = usize::from(table_size) * 17;
    let list = usize::from(list_size) * 64;
    let mut input = rest;
    let mut decoder = Decoder::new(allowed, list);
    let mut encoder = Encoder::new(list_size & 1 == 1);
    let mut second = Decoder::new(DEFAULT_TABLE_SIZE, list);
    while let Some((&length, rest)) = input.split_first() {
        let (block, rest) = rest.split_at(rest.len().min(usize::from(length)));
        input = rest;
        let result = decoder.decode(block);
        check(decoder.table(), allowed);
        // After an error the connection is closed.
        let Ok(headers) = result else {
            break;
        };
        assert!(headers.iter().map(Header::size).sum::<usize>() <= list);
        // What is read, written and read again is the same.
        let mut written = Vec::new();
        encoder.encode(&headers, &mut written);
        assert_eq!(second.decode(&written), Ok(headers));
        assert_eq!(second.table().iter().collect::<Vec<_>>(), encoder.table().iter().collect::<Vec<_>>());
    }
    0
}
