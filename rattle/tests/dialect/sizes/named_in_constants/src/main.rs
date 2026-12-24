// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A function's name takes no space in a constant either, unless a pointer is expected there.

use std::mem::{align_of_val, size_of_val};

fn plain(x: u8) -> u8 {
    x
}

fn same<T>(x: T) -> T {
    x
}

const fn fixed(x: u8) -> u8 {
    x
}

struct Entry(fn(u8) -> u8, u8);

trait Width {
    const N: usize;
}

impl Width for u8 {
    const N: usize = size_of_val(&same::<u8>);
}

const NAME: usize = size_of_val(&plain);
const PAIR: usize = size_of_val(&(plain, fixed));
const GENERIC: [usize; 2] = [size_of_val(&same::<u8>), align_of_val(&same::<u64>)];
const VARIABLE: usize = {
    let f = plain;
    size_of_val(&f)
};
const POINTER: usize = {
    let f: fn(u8) -> u8 = plain;
    size_of_val(&f)
};
const ARRAY: usize = size_of_val(&[plain, plain]);

const ONE: fn(u8) -> u8 = plain;
const TABLE: [fn(u8) -> u8; 2] = [plain, same::<u8>];
const MAYBE: Option<fn(u8) -> u8> = Some(plain);
static ENTRY: Entry = Entry(plain, 3);
// Only a pointer can be promoted, so these names stay one.
const CAST: &dyn Fn(u8) -> u8 = &plain as &dyn Fn(u8) -> u8;
const CASTS: &[(&str, &dyn Fn(u8) -> u8)] = &[("plain", &plain as &dyn Fn(u8) -> u8), ("fixed", &fixed)];
const INFERRED: Option<&dyn Fn(u8) -> u8> = Some(&fixed as _);
static NAMED: &[(&str, fn(u8) -> u8)] = &[("plain", plain), ("fixed", fixed)];

fn main() {
    println!("{NAME} {PAIR} {GENERIC:?} {VARIABLE} {POINTER} {ARRAY} {}", u8::N);
    println!("{}", const { size_of_val(&plain) });
    println!("{} {} {}", ONE(1), TABLE[0](2), TABLE[1](3));
    println!("{} {}", MAYBE.unwrap()(4), (ENTRY.0)(ENTRY.1));
    println!("{}", (NAMED[1].1)(5));
    println!("{} {} {} {}", CAST(6), CASTS[0].1(7), CASTS[1].1(8), INFERRED.unwrap()(9));
}
