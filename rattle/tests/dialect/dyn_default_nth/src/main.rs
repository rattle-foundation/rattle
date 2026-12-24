// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// A type without its own `nth` can be a `dyn Iterator`, and `nth` on the `dyn` steps through `next`, which is what
// the default `nth` does. A type with its own `nth` is used directly, and is also fine inside a generic function.

struct Plain(u32);

impl Iterator for Plain {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        self.0 += 1;
        println!("next {}", self.0);
        Some(self.0)
    }
}

struct Own(u32);

impl Iterator for Own {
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

struct Wrap<I>(I);

impl<I: Iterator> Iterator for Wrap<I> {
    type Item = I::Item;

    fn next(&mut self) -> Option<I::Item> {
        self.0.next()
    }
}

fn skip_two<I: Iterator<Item = u32>>(it: &mut I) -> Option<u32> {
    it.nth(2)
}

fn main() {
    let mut plain = Plain(0);
    let dynamic: &mut dyn Iterator<Item = u32> = &mut plain;
    println!("{:?}", dynamic.nth(2));

    let mut boxed: Box<dyn Iterator<Item = u32>> = Box::new(0..10);
    println!("{:?}", boxed.nth(3));

    let mut taken: Box<dyn Iterator<Item = u32>> = Box::new(Plain(10).take(9));
    println!("{:?}", taken.nth(1));

    let mut wrapped: Box<dyn Iterator<Item = u32>> = Box::new(Wrap(Plain(20)));
    println!("{:?}", wrapped.nth(1));

    let mut own = Own(0);
    println!("{:?}", own.nth(1));
    println!("{:?}", skip_two(&mut own));
}
