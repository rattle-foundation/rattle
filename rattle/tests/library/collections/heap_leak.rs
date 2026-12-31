// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A forgotten `PeekMut` may lose elements, but what stays is a heap, as Rust says.

use std::collections::BinaryHeap;
use std::collections::binary_heap::PeekMut;

fn main() {
    let mut heap = BinaryHeap::from(Vec::from([4, 2, 7]));
    let mut greatest = heap.peek_mut().unwrap();
    *greatest = -1;
    std::mem::forget(greatest);
    heap.push(5);
    heap.push(1);
    println!("{:?}", heap.into_sorted_vec());

    let mut heap = BinaryHeap::from(Vec::from([4, 2, 7]));
    if let Some(mut greatest) = heap.peek_mut() {
        *greatest = 3;
    }
    println!("{:?}", heap.peek());

    let mut heap = BinaryHeap::from(Vec::from([4, 2, 7]));
    let greatest = PeekMut::pop(heap.peek_mut().unwrap());
    println!("{} {:?}", greatest, heap.into_sorted_vec());
}
