// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// A call passes a struct by the rules of the struct, so a function pointer can't be given the
// signature of the field. Numbers, pointers and references pass alike under any name.

use std::mem::transmute;

#[repr(transparent)]
#[derive(Clone, Copy)]
struct Wrapped(u64);

#[repr(transparent)]
#[derive(Clone, Copy)]
struct Handle(&'static str);

fn take(a: Wrapped, b: Wrapped) -> u64 {
    a.0 + b.0
}

fn give() -> Wrapped {
    Wrapped(1)
}

fn name(a: Handle) -> usize {
    a.0.len()
}

fn number(a: u64) -> u64 {
    a
}

fn signed(a: u64) -> i64 {
    a as i64
}

fn address(a: &u8) -> usize {
    a as *const u8 as usize
}

fn bad_arguments() -> fn(u64, u64) -> u64 {
    unsafe { transmute::<fn(Wrapped, Wrapped) -> u64, fn(u64, u64) -> u64>(take) }
}

fn bad_result() -> fn() -> u64 {
    unsafe { transmute::<fn() -> Wrapped, fn() -> u64>(give) }
}

fn bad_reference() -> fn(&'static str) -> usize {
    unsafe { transmute::<fn(Handle) -> usize, fn(&'static str) -> usize>(name) }
}

fn fine_numbers() -> fn(u64) -> i64 {
    unsafe { transmute::<fn(u64) -> u64, fn(u64) -> i64>(number) }
}

fn fine_pointers() -> fn(*const u8) -> usize {
    unsafe { transmute::<fn(&u8) -> usize, fn(*const u8) -> usize>(address) }
}

fn fine_same() -> fn(u64) -> i64 {
    unsafe { transmute::<fn(u64) -> i64, fn(u64) -> i64>(signed) }
}

fn fine_value() -> u64 {
    unsafe { transmute::<Wrapped, u64>(give()) }
}

fn never() -> ! {
    loop {}
}

fn fine_unit() -> fn() {
    unsafe { transmute::<fn() -> !, fn()>(never) }
}
