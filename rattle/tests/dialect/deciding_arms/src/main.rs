// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The arm or element that decides the type of them all is moved. The others are reborrowed.

struct Noisy(&'static str);

impl Drop for Noisy {
    fn drop(&mut self) {
        println!("drop {}", self.0);
    }
}

trait Count {
    fn count(&mut self) -> u8;
}

impl Count for u8 {
    fn count(&mut self) -> u8 {
        *self += 1;
        *self
    }
}

/// A `match`, whose second arm decides. The closure is `FnOnce`, so its captures drop in the call.
fn arm(takes_first: bool) {
    let (mut x, mut y) = (1u8, 10u8);
    let (first, second): (&mut u8, &mut dyn Count) = (&mut x, &mut y);
    let noisy = Noisy("arm");
    let run = move || {
        let _noisy = &noisy;
        let chosen = match takes_first {
            true => first,
            false => second,
        };
        println!("arm {}", chosen.count());
    };
    run();
    println!("after arm");
}

fn element() {
    let (mut x, mut y) = (1u8, 10u8);
    let (first, second): (&mut u8, &mut dyn Count) = (&mut x, &mut y);
    let noisy = Noisy("element");
    let run = move || {
        let _noisy = &noisy;
        let mut all = [first, second];
        println!("element {} {}", all[0].count(), all[1].count());
    };
    run();
    println!("after element");
}

/// Only the last arm is moved: `first` and `second` can be used again.
fn earlier_arms(chosen: u8) {
    let (mut x, mut y, mut z) = (1u8, 10u8, 20u8);
    let (first, second): (&mut u8, &mut u8) = (&mut x, &mut y);
    let third: &mut dyn Count = &mut z;
    let counted = match chosen {
        0 => first,
        1 => second,
        _ => third,
    }
    .count();
    println!("earlier arms {counted} {} {}", first.count(), second.count());
}

/// Every arm is a coercion to the type that is written, so none is moved.
fn written_type() {
    let (mut x, mut y) = (1u8, 10u8);
    let (first, second): (&mut dyn Count, &mut dyn Count) = (&mut x, &mut y);
    let noisy = Noisy("written type");
    let mut run = move |takes_first: bool| {
        let _noisy = &noisy;
        let chosen: &mut dyn Count = match takes_first {
            true => first,
            false => second,
        };
        println!("written type {}", chosen.count());
    };
    run(true);
    run(false);
    run(true);
    println!("after written type");
}

/// A `&mut` that becomes a `&` is lent, wherever it stands.
fn shared() {
    let (mut x, y) = (1u8, 10u8);
    let (first, second) = (&mut x, &y);
    let noisy = Noisy("shared");
    let run = move |takes_first: bool| {
        let _noisy = &noisy;
        let chosen = match takes_first {
            true => first,
            false => second,
        };
        println!("shared {chosen}");
    };
    run(true);
    run(false);
    println!("after shared");
}

fn main() {
    arm(true);
    arm(false);
    element();
    earlier_arms(0);
    earlier_arms(1);
    earlier_arms(2);
    written_type();
    shared();
}
