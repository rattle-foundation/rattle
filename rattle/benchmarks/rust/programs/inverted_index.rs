// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// The input uses term numbers from a vocabulary of 1,024 entries.
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let text = std::fs::read_to_string(&args[1]).unwrap();
    let mut lines = text.lines();
    let mut index = vec![Vec::new(); 1024];
    let mut doc = 0u64;
    loop {
        let line = lines.next().unwrap();
        if line.is_empty() {
            break;
        }
        doc += 1;
        for term in line.split_whitespace() {
            let list = &mut index[term.parse::<usize>().unwrap()];
            if list.is_empty() || list[list.len() - 1] != doc {
                list.push(doc);
            }
        }
    }

    let mut count = 0u64;
    let mut sum = 0u64;
    for query in lines {
        let mut terms = query.split_whitespace();
        let a = &index[terms.next().unwrap().parse::<usize>().unwrap()];
        let b = &index[terms.next().unwrap().parse::<usize>().unwrap()];
        let mut i = 0;
        let mut j = 0;
        while i < a.len() && j < b.len() {
            if a[i] == b[j] {
                count += 1;
                sum += a[i];
                i += 1;
                j += 1;
            } else if a[i] < b[j] {
                i += 1;
            } else {
                j += 1;
            }
        }
    }
    println!("{} {}", count, sum);
}
