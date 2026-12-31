// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Compact replies with a label and a data object. Keys and states are plain ASCII.
// Skip escaped characters in labels without allocating a decoded copy.
fn string<'a>(data: &'a [u8], i: &mut usize) -> &'a [u8] {
    assert_eq!(data[*i], b'"');
    *i += 1;
    let start = *i;
    while data[*i] != b'"' {
        if data[*i] == b'\\' {
            *i += 1;
        }
        *i += 1;
    }
    let end = *i;
    *i += 1;
    &data[start..end]
}

fn take(data: &[u8], i: &mut usize, token: &str) {
    for &c in token.as_bytes() {
        assert_eq!(data[*i], c);
        *i += 1;
    }
}

fn download(data: &[u8], i: &mut usize) -> (bool, u64) {
    take(data, i, "{");
    let mut size = None;
    let mut complete = None;
    loop {
        let key = string(data, i);
        take(data, i, ":");
        if key == "bytes".as_bytes() {
            let mut n = 0u64;
            let start = *i;
            while data[*i].is_ascii_digit() {
                n = n * 10 + (data[*i] - b'0') as u64;
                *i += 1;
            }
            assert!(*i > start);
            size = Some(n);
        } else {
            assert!(key == "state".as_bytes());
            complete = Some(string(data, i) == "complete".as_bytes());
        }
        if data[*i] == b'}' {
            *i += 1;
            return (complete.unwrap(), size.unwrap());
        }
        take(data, i, ",");
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let mut i = 0;
    let mut count = 0u64;
    let mut total = 0u64;
    while i < data.len() {
        take(&data, &mut i, "{\"label\":");
        string(&data, &mut i);
        take(&data, &mut i, ",\"data\":{\"downloads\":[");
        if data[i] != b']' {
            loop {
                let (done, size) = download(&data, &mut i);
                if done {
                    count += 1;
                    total += size;
                }
                if data[i] == b']' {
                    break;
                }
                take(&data, &mut i, ",");
            }
        }
        take(&data, &mut i, "]}}\n");
    }
    println!("{} {}", count, total);
}
