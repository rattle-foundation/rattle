// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Each run holds a nonnegative increment and a count from 1 through 255.
fn reading(data: &[u8], i: usize) -> u32 {
    u32::from_le_bytes([data[i], data[i + 1], data[i + 2], data[i + 3]])
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    assert_eq!(data.len() % 4, 0);
    let mut packed = data[..4].to_vec();
    let mut previous = reading(&data, 0);
    let mut delta = 0u32;
    let mut length = 0u8;
    let mut i = 4;
    while i < data.len() {
        let current = reading(&data, i);
        assert!(current >= previous && current - previous <= 255);
        let step = current - previous;
        if length > 0 && (step != delta || length == 255) {
            packed.push(delta as u8);
            packed.push(length);
            length = 0;
        }
        delta = step;
        length += 1;
        previous = current;
        i += 4;
    }
    if length > 0 {
        packed.push(delta as u8);
        packed.push(length);
    }

    let mut value = reading(&packed, 0);
    assert_eq!(value, reading(&data, 0));
    let mut count = 1;
    i = 4;
    while i < packed.len() {
        for _ in 0..packed[i + 1] {
            value += packed[i] as u32;
            assert_eq!(value, reading(&data, count * 4));
            count += 1;
        }
        i += 2;
    }
    assert_eq!(count, data.len() / 4);
    println!("{} {} {}", count, packed.len(), value);
}
