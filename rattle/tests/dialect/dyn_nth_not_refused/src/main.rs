// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// `nth` on a `dyn` steps through `next`, so a type's own `nth` is skipped; rustc calls the own one and prints
// `own nth(2)` and `Some(103)`. The compiler refuses the step to the `dyn` where it knows the impl (see
// `tests/errors/dyn_own_nth.rs`), and does not where the type is only a bound of a generic function, as here.
// This test pins what the compiler does today; the lines it prints differ from rustc's on purpose.

struct Own(u32);

impl Iterator for Own {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        self.0 += 1;
        println!("next {}", self.0);
        Some(self.0)
    }

    fn nth(&mut self, n: usize) -> Option<u32> {
        println!("own nth({n})");
        self.0 += 100 + n as u32;
        Some(self.0)
    }
}

// A generic function: inside it, the witness for `I: Iterator` is the bound.
fn boxed<I: Iterator<Item = u32> + 'static>(it: I) -> Box<dyn Iterator<Item = u32>> {
    Box::new(it)
}

fn main() {
    let mut generic = boxed(Own(0));
    println!("generic: {:?}", generic.nth(2));
}
