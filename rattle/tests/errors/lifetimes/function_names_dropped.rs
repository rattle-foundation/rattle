// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A function's name holds its type arguments, so it can't outlive what one of them borrows.

use std::fmt::Debug;

trait Makes {
    type Made;
}

impl<R, F: FnOnce() -> Option<R>> Makes for F {
    type Made = R;
}

fn keep<F: Makes + 'static>(_: F, made: F::Made) -> Box<dyn Debug>
where
    F::Made: Debug,
{
    Box::new(made)
}

fn nothing<T>() -> Option<T> {
    None
}

fn of_a_value_that_is_then_dropped() {
    let byte = Box::new(7u8);
    let kept = keep(nothing, &*byte);
    drop(byte);
    drop(kept);
}

fn main() {}
