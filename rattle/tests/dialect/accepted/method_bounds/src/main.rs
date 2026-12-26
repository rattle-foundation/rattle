// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use std::net::Ipv4Addr;
use std::ops::Range;

trait First {
    fn go(&self) -> u8;
}

impl<I: Iterator> First for I {
    fn go(&self) -> u8 {
        1
    }
}

trait Marked {}

trait MarkedFirst {
    fn marked(&self) -> u8;
}

impl<I: Iterator + Marked> MarkedFirst for I {
    fn marked(&self) -> u8 {
        1
    }
}

trait Second {
    fn go(&mut self) -> u8;
    fn marked(&mut self) -> u8;
}

impl<T> Second for Range<T> {
    fn go(&mut self) -> u8 {
        2
    }

    fn marked(&mut self) -> u8 {
        2
    }
}

struct Local;

fn main() {
    // A real witness still wins. Neither a local type nor a float gains Step.
    assert!((0u8..2).go() == 1);
    assert!((Local..Local).go() == 2);
    assert!((0f32..1f32).go() == 2);

    // An explicit choice never depends on whether the first method would fit.
    let mut range = Ipv4Addr::LOCALHOST..Ipv4Addr::BROADCAST;
    assert!(Second::go(&mut range) == 2);

    // Even with Step, the blanket impl would fail its independent local bound.
    assert!(range.marked() == 2);
}
