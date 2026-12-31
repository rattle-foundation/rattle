// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Index zero is the root. No edge points back to it, so zero also
// denotes a missing child. Repeated entries contribute once per entry.
struct Node {
    children: [usize; 26],
    count: usize,
}

fn node() -> Box<Node> {
    Box::new(Node { children: [0; 26], count: 0 })
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read_to_string(&args[1]).unwrap();
    let (dictionary, queries) = data.split_once("\n\n").unwrap();
    let mut nodes = Vec::new();
    nodes.push(node());
    for word in dictionary.lines() {
        let mut current = 0;
        for &letter in word.as_bytes() {
            let slot = (letter - b'a') as usize;
            let mut child = nodes[current].children[slot];
            if child == 0 {
                child = nodes.len();
                nodes.push(node());
                nodes[current].children[slot] = child;
            }
            current = child;
            nodes[current].count += 1;
        }
    }

    let mut total = 0u64;
    let mut misses = 0;
    let mut count = 0;
    for prefix in queries.lines() {
        let mut current = 0;
        for &letter in prefix.as_bytes() {
            current = nodes[current].children[(letter - b'a') as usize];
            if current == 0 {
                break;
            }
        }
        count += 1;
        if current == 0 {
            misses += 1;
        } else {
            total += nodes[current].count as u64;
        }
    }
    println!("{} {} {}", count, misses, total);
}
