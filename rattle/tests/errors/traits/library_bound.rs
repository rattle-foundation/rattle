// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// Rust prints 1 three times. The text and slice impls aren't witnesses of the sized traits.
use std::ops::{Deref, DerefMut};

trait Read {
    fn read_it(&self) -> u8;
}

impl<T: Deref> Read for T {
    fn read_it(&self) -> u8 {
        1
    }
}

trait Update {
    fn update(&self) -> u8 {
        1
    }
}

impl<T: DerefMut> Update for T {}

trait Write {
    fn read_it(&mut self) -> u8;
    fn update(&mut self) -> u8;
}

impl<T> Write for T {
    fn read_it(&mut self) -> u8 {
        2
    }

    fn update(&mut self) -> u8 {
        2
    }
}

fn main() {
    let mut text = String::new();
    println!("{}", text.read_it());
    let mut bytes = vec![1u8];
    println!("{}", bytes.read_it());
    println!("{}", bytes.update());
}
