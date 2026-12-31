// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
use std::collections::HashMap;

// The two files are concatenated in precedence order. A later value replaces
// the earlier one only when both the section and the key match.
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read_to_string(&args[1]).unwrap();
    let mut settings: HashMap<(&str, &str), u64> = HashMap::new();
    let mut section = "";
    for line in data.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with(';') {
            continue;
        }
        if line.starts_with('[') {
            assert!(line.ends_with(']'));
            section = &line[1..line.len() - 1];
        } else {
            let (key, value) = line.split_once('=').unwrap();
            settings.insert((section, key.trim()), value.trim().parse::<u64>().unwrap());
        }
    }
    let mut totals: HashMap<&str, u64> = HashMap::new();
    for ((_, key), value) in settings.iter() {
        *totals.entry(*key).or_insert(0) += *value;
    }
    let mut keys: Vec<&&str> = totals.keys().collect();
    keys.sort();
    println!("{}", settings.len());
    for key in keys {
        println!("{} {}", key, totals[key]);
    }
}
