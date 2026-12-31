// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Match a whole ASCII path. '?' consumes one byte, '*' any number, including slashes.
fn matches(pattern: &[u8], path: &[u8]) -> bool {
    let (mut p, mut i) = (0, 0);
    let mut after_star = None;
    let mut end = 0;
    while i < path.len() {
        if p < pattern.len() && pattern[p] == b'*' {
            p += 1;
            after_star = Some(p);
            end = i;
        } else if p < pattern.len() && (pattern[p] == b'?' || pattern[p] == path[i]) {
            p += 1;
            i += 1;
        } else if let Some(next) = after_star {
            // Retry with the most recent star covering one more byte.
            end += 1;
            i = end;
            p = next;
        } else {
            return false;
        }
    }
    while p < pattern.len() && pattern[p] == b'*' {
        p += 1;
    }
    p == pattern.len()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let manifest = std::fs::read_to_string(&args[1]).unwrap();
    let rules = ["*/src/*.rs", "docs/*/guide-??.md", "*/data/202?-*.csv", "images/*.png"];
    let mut count = 0;
    let mut sum = 0u64;
    for (i, path) in manifest.lines().enumerate() {
        for rule in &rules {
            if matches(rule.as_bytes(), path.as_bytes()) {
                count += 1;
                sum += (i + 1) as u64;
                break;
            }
        }
    }
    println!("{} {}", count, sum);
}
