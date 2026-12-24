// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A cast from one raw pointer to `*const _` takes the target of the operand if nothing else shows one.
//! It is checked after the numbers have their defaults, as in rustc, so a shift's other operand, whose
//! type is not its own, doesn't decide it.

use std::ptr::read;

trait Show {
    fn show(&self) -> String;
}

impl Show for u8 {
    fn show(&self) -> String {
        format!("u8 {self:x}")
    }
}

impl Show for u64 {
    fn show(&self) -> String {
        format!("u64 {self:x}")
    }
}

fn take<T: Show>(value: T) -> String {
    value.show()
}

fn main() {
    let a = 0x1122334455667788u64;

    // The shift leaves its left operand to the cast.
    let p = &raw const a as *const _;
    let v = unsafe { read(p) } << 4i32;
    println!("shift: {} {v:x}", size_of_val(&v));

    let q = &raw const a as *const _;
    let v = unsafe { *q >> 32u8 };
    println!("shift through a deref: {} {v:x}", size_of_val(&v));

    let mut b = u64::MAX;
    let r = &raw mut b as *mut _;
    unsafe { *r <<= 4u8 };
    println!("shift assigned: {b:x}");

    // A bound that two impls meet doesn't decide it.
    let s = &raw const a as *const _;
    println!("bound: {}", take(unsafe { read(s) }));

    // A later use does.
    let t = &raw const a as *const _;
    let byte: u8 = unsafe { read(t as *const u8) };
    println!("later use: {byte:x}");

    let u = &raw const a as *const _;
    let whole: u64 = unsafe { read(u) };
    println!("same: {whole:x}");

    // A number's default is stronger than the cast.
    let c = 5u8;
    let w = &raw const c as *const _;
    let x = unsafe { read(w) } as u8;
    println!("cast again: {x}");
}
