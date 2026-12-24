// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A type with its own `nth_back`, used as a `dyn DoubleEndedIterator`. The `dyn` has only `next_back`, so the
//! type's `nth_back` would be skipped. The compiler refuses the step to the `dyn` and names the type.

struct Span(u32, u32);

impl Iterator for Span {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        if self.0 >= self.1 {
            return None;
        }
        self.0 += 1;
        Some(self.0)
    }
}

impl DoubleEndedIterator for Span {
    fn next_back(&mut self) -> Option<u32> {
        if self.0 >= self.1 {
            return None;
        }
        self.1 -= 1;
        Some(self.1 + 1)
    }

    fn nth_back(&mut self, n: usize) -> Option<u32> {
        println!("own nth_back({n})");
        self.1 = self.1.saturating_sub(n as u32 + 1);
        Some(self.1 + 1)
    }
}

fn main() {
    let mut span = Span(0, 9);
    let dynamic: &mut dyn DoubleEndedIterator<Item = u32> = &mut span;
    println!("{:?}", dynamic.nth_back(2));
}
