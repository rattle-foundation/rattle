// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    assert_eq!(data.len() % 4, 0);
    let mut keys = Vec::with_capacity(data.len() / 4);
    for i in 0..data.len() / 4 {
        let j = 4 * i;
        keys.push(u32::from_be_bytes([data[j], data[j + 1], data[j + 2], data[j + 3]]));
    }
    let mut scratch = vec![0u32; keys.len()];
    for pass in 0..4 {
        let shift = pass * 8;
        let mut next = [0usize; 256];
        for &key in &keys {
            next[((key >> shift) & 255) as usize] += 1;
        }
        let mut start = 0;
        for slot in &mut next {
            let count = *slot;
            *slot = start;
            start += count;
        }
        // Scatter in input order to retain the ordering by lower bytes.
        for &key in &keys {
            let bucket = ((key >> shift) & 255) as usize;
            scratch[next[bucket]] = key;
            next[bucket] += 1;
        }
        std::mem::swap(&mut keys, &mut scratch);
    }

    let mut distinct = 0;
    let mut top = 0;
    let mut most = 0;
    let mut run = 0;
    let mut sum = 0u64;
    for i in 0..keys.len() {
        if i == 0 || keys[i] != keys[i - 1] {
            assert!(i == 0 || keys[i] > keys[i - 1]);
            distinct += 1;
            run = 0;
        }
        run += 1;
        if run > most {
            most = run;
            top = keys[i];
        }
        sum = sum.wrapping_add((i + 1) as u64 * keys[i] as u64);
    }
    println!("{} {} {} {}", distinct, top, most, sum);
}
