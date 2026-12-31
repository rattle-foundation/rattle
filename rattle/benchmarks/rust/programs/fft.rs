// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn number(data: &[u8], i: usize) -> f64 {
    f64::from_le_bytes([data[i], data[i + 1], data[i + 2], data[i + 3],
                        data[i + 4], data[i + 5], data[i + 6], data[i + 7]])
}

// Read one real frame in bit reversed order, then combine adjacent transforms.
fn peak(frame: &[u8], roots: &[(f64, f64)], bins: &mut [(f64, f64)]) -> usize {
    let mut j = 0;
    for i in 0..1024 {
        let sample = i16::from_le_bytes([frame[2 * i], frame[2 * i + 1]]);
        bins[j] = (sample as f64, 0.0);
        let mut bit = 512;
        while j & bit != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j |= bit;
    }

    let mut half = 1;
    while half < 1024 {
        let mut start = 0;
        while start < 1024 {
            for i in 0..half {
                let (wr, wi) = roots[i * (512 / half)];
                let (a, b) = bins[start + i];
                let (c, d) = bins[start + i + half];
                let re = c * wr - d * wi;
                let im = c * wi + d * wr;
                bins[start + i] = (a + re, b + im);
                bins[start + i + half] = (a - re, b - im);
            }
            start += 2 * half;
        }
        half *= 2;
    }
    let mut best = 1;
    let mut power = 0.0;
    for i in 1..512 {
        let (re, im) = bins[i];
        let p = re * re + im * im;
        if p > power {
            power = p;
            best = i;
        }
    }
    best * 8
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let mut roots = Vec::new();
    for i in 0..512 {
        roots.push((number(&data, 16 * i), number(&data, 16 * i + 8)));
    }
    let samples = &data[8192..];
    assert_eq!(samples.len() % 2048, 0);
    let frames = samples.len() / 2048;
    let mut bins = vec![(0.0, 0.0); 1024];
    let mut sum = 0u64;
    for i in 0..frames {
        let frame = &samples[i * 2048..(i + 1) * 2048];
        sum += (i + 1) as u64 * peak(frame, &roots, &mut bins) as u64;
    }
    println!("{} {}", frames, sum);
}
