// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
use std::cmp::Reverse;
use std::collections::BinaryHeap;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let text = std::fs::read_to_string(&args[1]).unwrap();
    let mut lines = text.lines();
    let n = lines.next().unwrap().parse::<usize>().unwrap();
    let mut roads = vec![Vec::new(); n];
    for line in lines {
        let mut fields = line.split_whitespace();
        let a = fields.next().unwrap().parse::<usize>().unwrap();
        let b = fields.next().unwrap().parse::<usize>().unwrap();
        let time = fields.next().unwrap().parse::<u64>().unwrap();
        roads[a].push((b, time));
        roads[b].push((a, time));
    }

    let mut distance = vec![u64::MAX; n];
    distance[0] = 0;
    let mut queue = BinaryHeap::new();
    queue.push(Reverse((0u64, 0usize)));
    while let Some(Reverse((time, u))) = queue.pop() {
        // A shorter path can arrive before this heap entry is popped.
        if time != distance[u] {
            continue;
        }
        for &(v, cost) in &roads[u] {
            let candidate = time + cost;
            if candidate < distance[v] {
                distance[v] = candidate;
                queue.push(Reverse((candidate, v)));
            }
        }
    }
    let mut longest = 0;
    let mut total = 0;
    for i in 0..n {
        assert!(distance[i] < u64::MAX);
        longest = longest.max(distance[i]);
        total += (i + 1) as u64 * distance[i];
    }
    println!("{} {}", longest, total);
}
