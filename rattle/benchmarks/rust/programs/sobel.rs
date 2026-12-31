// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let width = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let height = u32::from_le_bytes([data[4], data[5], data[6], data[7]]) as usize;
    let pixels = &data[8..];
    assert_eq!(pixels.len(), width * height);

    let mut left = width;
    let mut right = 0;
    let mut top = height;
    let mut bottom = 0;
    let mut count = 0;
    for y in 1..height - 1 {
        for x in 1..width - 1 {
            let i = y * width + x;
            let a = pixels[i - width - 1] as i32;
            let b = pixels[i - width] as i32;
            let c = pixels[i - width + 1] as i32;
            let d = pixels[i - 1] as i32;
            let e = pixels[i + 1] as i32;
            let f = pixels[i + width - 1] as i32;
            let g = pixels[i + width] as i32;
            let h = pixels[i + width + 1] as i32;
            let gx = c + 2 * e + h - a - 2 * d - f;
            let gy = f + 2 * g + h - a - 2 * b - c;
            if gx.abs() + gy.abs() >= 400 {
                left = left.min(x);
                right = right.max(x);
                top = top.min(y);
                bottom = bottom.max(y);
                count += 1;
            }
        }
    }
    println!("{} {} {} {} {}", count, left, top, right, bottom);
}
