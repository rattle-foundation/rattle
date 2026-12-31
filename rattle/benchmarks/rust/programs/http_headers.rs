// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
use std::collections::HashMap;

// Each request ends at the blank line. The generated requests have no body.
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read_to_string(&args[1]).unwrap();
    let mut lines = data.lines();
    let mut counts: HashMap<String, u64> = HashMap::new();
    while let Some(request) = lines.next() {
        let method = request.split_whitespace().next().unwrap();
        let mut host = None;
        loop {
            let line = lines.next().unwrap();
            if line.is_empty() {
                break;
            }
            let (key, value) = line.split_once(':').unwrap();
            if key.eq_ignore_ascii_case("host") {
                assert!(host.is_none());
                host = Some(value.trim().to_ascii_lowercase());
            }
        }
        let mut pair = host.unwrap();
        pair.push(' ');
        pair.push_str(method);
        *counts.entry(pair).or_insert(0) += 1;
    }
    let mut pairs: Vec<(&String, &u64)> = counts.iter().collect();
    pairs.sort_by(|a, b| a.0.cmp(b.0));
    for (pair, n) in pairs {
        println!("{} {}", pair, n);
    }
}
