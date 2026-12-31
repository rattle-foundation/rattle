// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Postfix input makes both children available when the operator arrives.
// Each node stores a token and two indices into the same vector.
fn eval(tree: &[(u8, usize, usize)], root: usize, cells: &[i64]) -> i64 {
    let (token, left, right) = tree[root];
    if token >= b'A' && token <= b'C' {
        return cells[(token - b'A') as usize];
    }
    if token.is_ascii_digit() {
        return (token - b'0') as i64;
    }
    let a = eval(tree, left, cells);
    let b = eval(tree, right, cells);
    match token {
        b'+' => a + b,
        b'-' => a - b,
        b'*' => a * b,
        _ => panic!("unknown operator"),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read_to_string(&args[1]).unwrap();
    let mut tree = Vec::new();
    let mut stack = Vec::new();
    let mut before = 0;
    let mut after = 0;
    for line in data.lines() {
        tree.clear();
        stack.clear();
        for &token in line.as_bytes() {
            if token == b'+' || token == b'-' || token == b'*' {
                let right = stack.pop().unwrap();
                let left = stack.pop().unwrap();
                tree.push((token, left, right));
            } else {
                tree.push((token, 0, 0));
            }
            stack.push(tree.len() - 1);
        }
        assert_eq!(stack.len(), 1);
        before += eval(&tree, stack[0], &[12, 17, 31]);
        after += eval(&tree, stack[0], &[15, 17, 31]);
    }
    println!("{} {}", before, after);
}
