// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Every order that an atomic operation may have, from a variable. The others are in `../panics`.

use std::hint::black_box;
use std::sync::atomic::Ordering::{AcqRel, Acquire, Relaxed, Release, SeqCst};
use std::sync::atomic::{AtomicBool, AtomicPtr, AtomicU32, AtomicU64, compiler_fence, fence};

fn main() {
    let (number, flag) = (AtomicU32::new(1), AtomicBool::new(false));
    for order in black_box([Relaxed, Acquire, SeqCst]) {
        println!("load {order:?}: {} {}", number.load(order), AtomicBool::load(&flag, order));
        println!("exchange: {:?}", number.compare_exchange(1, 2, AcqRel, order));
        println!("exchange: {:?}", number.compare_exchange_weak(3, 4, Release, order));
        println!("update: {:?}", number.fetch_update(SeqCst, order, |it| (it < 4).then_some(it + 1)));
    }
    for order in black_box([Relaxed, Release, SeqCst]) {
        flag.store(!flag.load(Relaxed), order);
        number.store(7, order);
        println!("store {order:?}: {flag:?} {number:?}");
    }
    for order in black_box([Relaxed, Release, Acquire, AcqRel, SeqCst]) {
        println!("both {order:?}: {} {}", number.fetch_add(1, order), number.swap(9, order));
    }
    for order in black_box([Release, Acquire, AcqRel, SeqCst]) {
        fence(order);
        compiler_fence(order);
    }

    let (mut one, mut two) = (1, 2);
    let pointer = AtomicPtr::new(&mut one);
    pointer.store(&mut two, black_box(Release));
    println!("pointer: {}", unsafe { *pointer.load(black_box(Acquire)) });

    let load: fn(&AtomicU64, _) -> u64 = AtomicU64::load;
    println!("by its path: {}", load(&AtomicU64::new(5), Relaxed));
}
