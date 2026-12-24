// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The refusal of a type with its own `nth` as a `dyn` also reaches a `dyn DoubleEndedIterator` and a `dyn` of a
//! trait that has `Iterator` as a supertrait, where the compiler knows the type.

struct Both(u32);

impl Iterator for Both {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        self.0 += 1;
        Some(self.0)
    }

    fn nth(&mut self, n: usize) -> Option<u32> {
        self.0 += 100 + n as u32;
        Some(self.0)
    }
}

impl DoubleEndedIterator for Both {
    fn next_back(&mut self) -> Option<u32> {
        None
    }
}

trait Sub: Iterator<Item = u32> {}

impl Sub for Both {}

fn main() {
    let mut double: Box<dyn DoubleEndedIterator<Item = u32>> = Box::new(Both(0));
    println!("double: {:?}", double.nth(2));
    let mut sub: Box<dyn Sub> = Box::new(Both(0));
    println!("sub: {:?}", sub.nth(2));
}
