// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Four workers sort chunks of little-endian event timestamps. Merge them in pairs.
fn merge(left: Vec<u64>, right: Vec<u64>) -> Vec<u64> {
    let mut out = Vec::with_capacity(left.len() + right.len());
    let (mut i, mut j) = (0, 0);
    while i < left.len() && j < right.len() {
        if left[i] <= right[j] {
            out.push(left[i]);
            i += 1;
        } else {
            out.push(right[j]);
            j += 1;
        }
    }
    out.extend_from_slice(&left[i..]);
    out.extend_from_slice(&right[j..]);
    out
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    assert_eq!(data.len() % 8, 0);
    let n = data.len() / 8;
    let mut workers = Vec::new();
    for k in 0..4 {
        let start = n * k / 4;
        let end = n * (k + 1) / 4;
        let mut chunk = Vec::with_capacity(end - start);
        for i in start..end {
            let b = &data[8 * i..8 * i + 8];
            chunk.push(u64::from_le_bytes([b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7]]));
        }
        workers.push(std::thread::spawn(move || {
            chunk.sort_unstable();
            chunk
        }));
    }
    let mut parts = workers.into_iter();
    let a = merge(parts.next().unwrap().join().unwrap(), parts.next().unwrap().join().unwrap());
    let b = merge(parts.next().unwrap().join().unwrap(), parts.next().unwrap().join().unwrap());
    let sorted = merge(a, b);
    assert_eq!(sorted.len(), n);
    let mut sum = 0u64;
    for i in 0..n {
        assert!(i == 0 || sorted[i - 1] <= sorted[i]);
        sum = sum.wrapping_add(sorted[i].wrapping_mul((i + 1) as u64));
    }
    println!("{} {}", n, sum);
}
