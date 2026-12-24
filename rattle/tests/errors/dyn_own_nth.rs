// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A type with its own `nth`, used as a `dyn Iterator`. Rust calls its `nth` through the `dyn`. A `dyn` here has only
//! `next`, so the type's `nth` would be skipped and the program would print another answer. The compiler refuses the
//! step to the `dyn` and names the type.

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
    let mut counter = Counter(0);
    let dynamic: &mut dyn Iterator<Item = u32> = &mut counter;
    println!("{:?}", dynamic.nth(2));
}
