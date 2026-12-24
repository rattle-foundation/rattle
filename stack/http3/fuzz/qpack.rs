// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for QPACK (`http3::qpack`): any bytes read, and what is written read back. See `run.sh`.

#![no_main]

use http3::qpack::{Decoder, Encoder, Header, Section};

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // Any bytes as the encoder's stream, then as a field section.
    let Some((&length, rest)) = data.split_first() else {
        return 0;
    };
    let (stream, section) = rest.split_at(rest.len().min(usize::from(length)));
    let mut reader = Decoder::new(4096, 16, 1 << 16);
    if reader.read_encoder_stream(stream).is_ok() {
        let _ = reader.decode(0, section);
    }
    // Fields made from the input, written with the dynamic table and read again, are the same.
    let fields: Vec<Header> = rest
        .chunks(1 + usize::from(length % 23))
        .take(64)
        .map(|chunk| {
            let (name, value) = chunk.split_at(chunk.len() / 2);
            Header::new(name, value)
        })
        .collect();
    let mut encoder = Encoder::new(length & 1 == 1);
    let mut decoder = Decoder::new(4096, 16, 1 << 20);
    encoder.start(4096, 16, 4096);
    for (at, stream) in [0u64, 4, 8].into_iter().enumerate() {
        if at > 0 {
            for field in &fields {
                encoder.insert(&field.name, &field.value);
            }
        }
        let mut written = Vec::new();
        encoder.encode(stream, &fields, &mut written);
        decoder.read_encoder_stream(&encoder.take_output()).unwrap();
        match decoder.decode(stream, &written).unwrap() {
            Section::Fields(read) => assert_eq!(read, fields),
            other => panic!("{other:?}"),
        }
        encoder.read_decoder_stream(&decoder.take_output()).unwrap();
    }
    0
}
