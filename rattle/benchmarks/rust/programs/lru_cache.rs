// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// The extra slot links the front and back of a circular list. An absent
// page points to itself, which no page in the list can do.
fn detach(prev: &mut [usize], next: &mut [usize], page: usize) {
    let a = prev[page];
    let b = next[page];
    next[a] = b;
    prev[b] = a;
    next[page] = page;
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    assert_eq!(data.len() % 2, 0);
    let root = 65536;
    let mut prev = vec![root; root + 1];
    let mut next = Vec::with_capacity(root + 1);
    for i in 0..root + 1 {
        next.push(i);
    }
    let mut size = 0;
    let mut hits = 0;
    let mut misses = 0;
    for i in 0..data.len() / 2 {
        let page = u16::from_le_bytes([data[i * 2], data[i * 2 + 1]]) as usize;
        if next[page] != page {
            hits += 1;
            detach(&mut prev, &mut next, page);
        } else {
            misses += 1;
            if size == 4096 {
                let last = prev[root];
                detach(&mut prev, &mut next, last);
            } else {
                size += 1;
            }
        }
        let first = next[root];
        prev[first] = page;
        next[page] = first;
        prev[page] = root;
        next[root] = page;
    }
    println!("{} {}", hits, misses);
}
