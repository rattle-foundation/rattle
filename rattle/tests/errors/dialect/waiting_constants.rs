// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! A constant with a pointer to such a function waits for its real type, and then runs like any other.

fn numbers() -> impl Iterator<Item = u8> {
    (0..3).map(|it: u8| it + 1)
}

struct Loud;

impl Drop for Loud {
    fn drop(&mut self) {}
}

const FINE: u8 = {
    let _make: fn() -> _ = numbers;
    3
};

const OVERFLOWS: u8 = FINE + 254;

const OUT_OF_RANGE: &str = {
    let _make: fn() -> _ = numbers;
    ["a", "b"][FINE as usize]
};

const DROPS: () = {
    let _both = (numbers as fn() -> _, Loud);
};

struct Slot<I, F: Fn() -> I>(F, Option<I>);

const NEEDS_A_LAYOUT: u8 = {
    let _slot = Slot(numbers as fn() -> _, None);
    FINE - 4
};

const ZERO: std::num::MaybeNan<f64> = 0.0;

// Each use runs this body, though it gives a scalar.
const NAN_BITS: u64 = {
    let (_make, nan) = (numbers as fn() -> _, ZERO / ZERO);
    unsafe { *(&raw const nan as *const u64) }
};
