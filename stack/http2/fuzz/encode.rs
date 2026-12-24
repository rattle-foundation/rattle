// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the header block writer (`http2::hpack::Encoder`): lists made from the input are
//! written and read again, while the table changes size. See `run.sh`.

#![no_main]

use http2::hpack::{DEFAULT_TABLE_SIZE, Decoder, Encoder, Header};

/// Takes a byte that is a length, then that many bytes (or what is left).
fn take<'a>(input: &mut &'a [u8]) -> &'a [u8] {
    let Some((&length, rest)) = input.split_first() else {
        return &[];
    };
    let (bytes, rest) = rest.split_at(rest.len().min(usize::from(length)));
    *input = rest;
    bytes
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    let Some((&huffman, mut input)) = data.split_first() else {
        return 0;
    };
    let mut encoder = Encoder::new(huffman & 1 == 1);
    let mut decoder = Decoder::new(DEFAULT_TABLE_SIZE, 1 << 20);
    // Every header so far, and the blocks of one writer that never resizes its table, joined.
    let mut steady = Encoder::new(huffman & 1 == 1);
    let (mut all, mut joined) = (Vec::new(), Vec::new());
    let mut list = Vec::new();
    while let Some((&op, rest)) = input.split_first() {
        input = rest;
        match op % 8 {
            // The end of a block.
            0 => {
                let mut block = Vec::new();
                encoder.encode(&list, &mut block);
                assert_eq!(decoder.decode(&block).as_ref(), Ok(&list));
                assert_eq!(decoder.table().iter().collect::<Vec<_>>(), encoder.table().iter().collect::<Vec<_>>());
                assert_eq!(decoder.table().max_size(), encoder.table().max_size());
                steady.encode(&list, &mut joined);
                all.append(&mut list);
            }
            // A new table size, small ones often, so that entries are evicted.
            1 => {
                let Some((&size, rest)) = input.split_first() else {
                    break;
                };
                input = rest;
                let size = usize::from(size);
                encoder.set_max_table_size(if size < 224 { size * 2 } else { DEFAULT_TABLE_SIZE });
            }
            kind => {
                let name = take(&mut input);
                let value = take(&mut input);
                list.push(if kind == 2 { Header::sensitive(name, value) } else { Header::new(name, value) });
            }
        }
    }
    // Blocks cut at any place between fields and joined again read as the same list.
    assert_eq!(Decoder::new(DEFAULT_TABLE_SIZE, 1 << 20).decode(&joined), Ok(all));
    0
}
