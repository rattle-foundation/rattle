// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! The impl takes any `Deref` target, `str` included, so Rust calls it for a `String`. The library has no `Deref` for
//! `String`, so the call is refused and the other trait's method is not called instead.

use std::ops::Deref;

trait ByTarget {
    fn which(&self) -> u8 {
        1
    }
}

impl<U: ?Sized, T: Deref<Target = U>> ByTarget for T {}

trait Fallback {
    fn which(&mut self) -> u8 {
        2
    }
}

impl Fallback for String {}

fn main() {
    println!("{}", String::new().which());
}
