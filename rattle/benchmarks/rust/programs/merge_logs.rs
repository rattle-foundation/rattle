// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let text = std::fs::read_to_string(&args[1]).unwrap();
    let mut logs = vec![Vec::new(); 8];
    for line in text.lines() {
        let mut fields = line.split_whitespace();
        let service = fields.next().unwrap().parse::<usize>().unwrap();
        let time = fields.next().unwrap().parse::<u64>().unwrap();
        let event = fields.next().unwrap().parse::<u64>().unwrap();
        logs[service].push((time, event));
    }

    // Compare just the eight heads. On a tie keep the first service.
    let mut next = [0usize; 8];
    let mut previous = None;
    let mut changes = 0;
    let mut count = 0u64;
    let mut sum = 0u64;
    loop {
        let mut first = None;
        let mut earliest = 0;
        for s in 0..logs.len() {
            if next[s] < logs[s].len() {
                let time = logs[s][next[s]].0;
                if first.is_none() || time < earliest {
                    first = Some(s);
                    earliest = time;
                }
            }
        }
        if let Some(s) = first {
            if previous.is_some() && previous != Some(s) {
                changes += 1;
            }
            previous = Some(s);
            count += 1;
            sum += count * logs[s][next[s]].1;
            next[s] += 1;
        } else {
            break;
        }
    }
    println!("{} {} {}", count, changes, sum);
}
