// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Editor statistics count Unicode scalar values, including combining marks.
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let text = std::fs::read_to_string(&args[1]).unwrap();
    let mut words = 0usize;
    let mut total = 0usize;
    let mut longest = 0usize;
    let mut length = 0usize;
    for c in text.chars() {
        if c.is_whitespace() {
            length = 0;
        } else {
            if length == 0 {
                words += 1;
            }
            length += 1;
            total += 1;
            longest = longest.max(length);
        }
    }
    println!("{} {} {}", words, total, longest);
}
