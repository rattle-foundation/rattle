// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Order export without a header: region number, note, amount in cents.
// Read one field, including embedded newlines and doubled quotes, into a reusable buffer.
fn field(data: &[u8], pos: &mut usize, out: &mut Vec<u8>) -> u8 {
    out.clear();
    let mut quoted = *pos < data.len() && data[*pos] == b'"';
    if quoted {
        *pos += 1;
    }
    while *pos < data.len() {
        let c = data[*pos];
        *pos += 1;
        if quoted && c == b'"' {
            if *pos == data.len() || data[*pos] != b'"' {
                quoted = false;
                continue;
            }
            *pos += 1;
        } else if !quoted {
            if c == b',' || c == b'\n' {
                return c;
            }
            if c == b'\r' && *pos < data.len() && data[*pos] == b'\n' {
                *pos += 1;
                return b'\n';
            }
        }
        out.push(c);
    }
    assert!(!quoted);
    b'\n'
}

fn number(field: &[u8]) -> u64 {
    assert!(!field.is_empty());
    let mut n = 0u64;
    for &digit in field {
        assert!(digit >= b'0' && digit <= b'9');
        n = n * 10 + (digit - b'0') as u64;
    }
    n
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let mut totals = [0u64; 8];
    let mut pos = 0;
    let mut buf = Vec::new();
    while pos < data.len() {
        assert_eq!(field(&data, &mut pos, &mut buf), b',');
        let region = number(&buf) as usize;
        assert_eq!(field(&data, &mut pos, &mut buf), b',');
        assert_eq!(field(&data, &mut pos, &mut buf), b'\n');
        totals[region] += number(&buf);
    }
    for region in 0..totals.len() {
        println!("{} {}", region, totals[region]);
    }
}
