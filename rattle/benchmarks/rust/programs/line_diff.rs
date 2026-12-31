// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let text = std::fs::read_to_string(&args[1]).unwrap();
    let (old, new) = text.split_once("\n\n").unwrap();
    let a: Vec<&str> = old.lines().collect();
    let b: Vec<&str> = new.lines().collect();

    // Entry (i, j) holds the LCS length of the first i and j lines.
    let width = b.len() + 1;
    let mut lengths = vec![0u32; (a.len() + 1) * width];
    for i in 1..a.len() + 1 {
        for j in 1..b.len() + 1 {
            let pos = i * width + j;
            lengths[pos] = if a[i - 1] == b[j - 1] {
                lengths[pos - width - 1] + 1
            } else {
                lengths[pos - width].max(lengths[pos - 1])
            };
        }
    }

    let mut i = a.len();
    let mut j = b.len();
    let mut deletes = 0;
    let mut inserts = 0;
    let mut old_sum = 0;
    let mut new_sum = 0;
    while i > 0 || j > 0 {
        let pos = i * width + j;
        if i > 0 && j > 0 && a[i - 1] == b[j - 1] {
            i -= 1;
            j -= 1;
        } else if j == 0 || (i > 0 && lengths[pos - width] >= lengths[pos - 1]) {
            deletes += 1;
            old_sum += i;
            i -= 1;
        } else {
            inserts += 1;
            new_sum += j;
            j -= 1;
        }
    }
    println!("{} {} {} {}", deletes, old_sum, inserts, new_sum);
}
