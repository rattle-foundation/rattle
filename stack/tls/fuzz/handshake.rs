// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for TLS handshake messages and record headers, from any bytes. See `run.sh`.

#![no_main]

use tls::client_hello::ClientHello;
use tls::handshake::MessageReader;
use tls::plaintext::{Protection, RecordHeader};
use tls::server::{Certificate, ServerHello, parse_certificate_verify, parse_encrypted_extensions};

/// The messages in `input`, fed `piece` bytes at a time, and whether it ended in an error.
fn read(input: &[u8], piece: usize) -> (Vec<Vec<u8>>, bool) {
    let (mut reader, mut messages) = (MessageReader::new(1 << 16), Vec::new());
    for fragment in input.chunks(piece.clamp(1, 1 << 14)) {
        if reader.feed(fragment).is_err() {
            return (messages, true);
        }
        loop {
            match reader.next_message() {
                Ok(Some(message)) => messages.push(message.as_bytes().to_vec()),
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
    let _ = RecordHeader::parse(data, Protection::None);
    let _ = RecordHeader::parse(data, Protection::Protected);
    // The first byte is the size of the pieces.
    let Some((&piece, input)) = data.split_first() else {
        return 0;
    };
    // Messages cut into any pieces are the same messages.
    let (whole, whole_failed) = read(input, 1 << 14);
    let (cut, cut_failed) = read(input, usize::from(piece));
    if !whole_failed && !cut_failed && input.len() <= 1 << 14 {
        assert_eq!(cut, whole);
    }
    // Each reader of a message body takes any bytes without a panic.
    for message in &cut {
        let body = &message[4..];
        let _ = ClientHello::parse(body);
        let _ = ServerHello::parse(body);
        let _ = Certificate::parse(body);
        let _ = parse_certificate_verify(body);
        let _ = parse_encrypted_extensions(body);
    }
    let _ = ClientHello::parse(input);
    let _ = ServerHello::parse(input);
    let _ = Certificate::parse(input);
    0
}
