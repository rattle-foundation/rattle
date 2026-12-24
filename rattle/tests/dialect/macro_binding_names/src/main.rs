// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// A constant of the caller's with the name of a variable that a library macro binds is the pattern there, in Rust as
// here, so the names are Rust's own: `left_val` and `right_val` in the assertions, and `t` in `ready!`. A constant
// named `left`, `right` or `value` is no clash with them.

#![allow(non_upper_case_globals)]

use std::task::{Poll, ready};

const left: i32 = 5;
const right: i32 = 6;
const value: i32 = 7;

fn bump(poll: Poll<i32>) -> Poll<i32> {
    let ready_value = ready!(poll);
    Poll::Ready(ready_value + value)
}

fn main() {
    assert_eq!(left, 5);
    assert_eq!(5, left);
    assert_ne!(left, right);
    assert_eq!(left + 1, right, "left is {}", value);
    debug_assert_eq!(right - 1, left);
    assert_ne!(value, left, "value is {}", value);
    println!("{:?} {:?}", bump(Poll::Ready(1)), bump(Poll::Pending));
    println!("{} {} {}", left, right, value);
}
