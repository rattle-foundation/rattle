// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// A literal is one byte (255 is escaped as 255, 0). A match is 255, length, distance (little endian).
fn compress(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut last = vec![data.len(); 65536];
    let mut i = 0;
    while i < data.len() {
        if i + 4 <= data.len() {
            // Try the most recent position with the same hash of the next three bytes.
            let key = (data[i] as usize * 251 * 251 + data[i + 1] as usize * 251 + data[i + 2] as usize) & 65535;
            let prev = last[key];
            last[key] = i;
            if prev < i && i - prev <= 65535 {
                let mut len = 0;
                while len < 255 && i + len < data.len() && data[prev + len] == data[i + len] {
                    len += 1;
                }
                if len > 4 {
                    let distance = i - prev;
                    out.push(255);
                    out.push(len as u8);
                    out.push(distance as u8);
                    out.push((distance >> 8) as u8);
                    i += len;
                    continue;
                }
            }
        }
        out.push(data[i]);
        if data[i] == 255 {
            out.push(0);
        }
        i += 1;
    }
    out
}

fn decompress(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut i = 0;
    while i < data.len() {
        let c = data[i];
        i += 1;
        if c != 255 {
            out.push(c);
        } else {
            let len = data[i] as usize;
            i += 1;
            if len == 0 {
                out.push(255);
            } else {
                let distance = data[i] as usize + 256 * data[i + 1] as usize;
                i += 2;
                // Read from the growing output so that a match may overlap its copy.
                for _ in 0..len {
                    let byte = out[out.len() - distance];
                    out.push(byte);
                }
            }
        }
    }
    out
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let packed = compress(&data);
    let restored = decompress(&packed);
    assert!(restored == data);
    let mut sum = 0u64;
    for byte in restored {
        sum = sum.wrapping_mul(31).wrapping_add(byte as u64);
    }
    println!("{} {} {}", data.len(), packed.len(), sum);
}
