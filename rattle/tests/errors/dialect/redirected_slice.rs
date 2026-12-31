// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// A later argument reads a slice or a `dyn` that a raw pointer may redirect. The borrow of one of these isn't put off
// then, as the address that it had isn't kept. In Rust this takes the slice that it was first.

struct Hand {
    slot: *mut &'static mut [u64],
    to: *mut [u64; 2],
}

impl Hand {
    fn turn(&self, seen: u64) -> u64 {
        unsafe { *self.slot = &mut *self.to };
        seen
    }
}

fn set(all: &mut [u64], by: u64) {
    all[0] += by;
}

fn set_slice(mut all: &'static mut [u64], to: *mut [u64; 2]) {
    let hand = Hand {
        slot: &raw mut all,
        to,
    };
    set(all, hand.turn(all[1]));
}

trait Count {
    fn count(&self) -> u64;
    fn add(&mut self, by: u64);
}

fn turn(slot: *mut &'static mut dyn Count, to: &'static mut dyn Count) -> u64 {
    unsafe { *slot = to };
    1
}

fn add_to_dyn(mut all: &'static mut dyn Count, to: &'static mut dyn Count) {
    let slot = &raw mut all;
    all.add(all.count() + turn(slot, to));
}
