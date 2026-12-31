// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// Leaves 0..16 are sensor values. Internal nodes follow them in merge order.
fn codes(tree: &[(usize, usize)], node: usize, bits: u32, len: usize, table: &mut [(u32, usize)]) {
    if node < 16 {
        table[node] = (bits, len.max(1));
    } else {
        let (left, right) = tree[node];
        codes(tree, left, bits * 2, len + 1, table);
        codes(tree, right, bits * 2 + 1, len + 1, table);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let mut freq = [0usize; 16];
    for &value in &data {
        freq[value as usize] += 1;
    }
    let mut queue = Vec::new();
    let mut tree = vec![(0usize, 0usize); 16];
    for i in 0..16 {
        if freq[i] != 0 {
            queue.push((freq[i], i));
        }
    }
    while queue.len() > 1 {
        queue.sort_by(|a, b| b.cmp(a));
        let (a, left) = queue.pop().unwrap();
        let (b, right) = queue.pop().unwrap();
        queue.push((a + b, tree.len()));
        tree.push((left, right));
    }
    let root = queue[0].1;
    let mut table = [(0u32, 0usize); 16];
    codes(&tree, root, 0, 0, &mut table);

    let mut packed = Vec::new();
    let mut count = 0;
    for &value in &data {
        let (code, len) = table[value as usize];
        for i in 0..len {
            if count % 8 == 0 {
                packed.push(0u8);
            }
            let bit = (code >> (len - 1 - i)) & 1;
            packed[count / 8] |= (bit as u8) << (count % 8);
            count += 1;
        }
    }

    let mut node = root;
    let mut restored = Vec::with_capacity(data.len());
    let mut sum = 0u64;
    for i in 0..count {
        let bit = (packed[i / 8] >> (i % 8)) & 1;
        if node >= 16 {
            node = if bit == 0 { tree[node].0 } else { tree[node].1 };
        }
        if node < 16 {
            restored.push(node as u8);
            sum += restored.len() as u64 * node as u64;
            node = root;
        }
    }
    assert!(node == root && restored == data);
    println!("{} {} {}", count, restored.len(), sum);
}
