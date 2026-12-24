// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A library adapter around a type with its own `nth`. Rust calls the adapter's `nth`, which calls the type's own.
//! A `dyn` here has only `next`, so the type's `nth` would be skipped. The compiler refuses the step to the `dyn`
//! and names the type that is written there.

struct Counter(u32);

impl Iterator for Counter {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        self.0 += 1;
        Some(self.0)
    }

    fn nth(&mut self, n: usize) -> Option<u32> {
        println!("own nth({n})");
        self.0 += n as u32 + 1;
        Some(self.0)
    }
}

fn main() {
    let mut boxed: Box<dyn Iterator<Item = u32>> = Box::new(Counter(0).take(9));
    println!("{:?}", boxed.nth(2));
}
