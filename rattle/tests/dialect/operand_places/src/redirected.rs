// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A later argument that redirects the place of an earlier `&mut` and may also use it, so that the borrow has to wait
//! for it. The argument is what the place was in its turn all the same, wherever the raw pointer was kept.

use std::any::Any;
use std::ffi::c_void;

struct Slot<'a> {
    number: &'a mut u64,
    list: &'a mut Vec<u64>,
    count: u64,
}

struct Hand<'a> {
    slot: *mut Slot<'a>,
    number: *mut u64,
    list: *mut Vec<u64>,
}

impl<'a> Hand<'a> {
    fn new(slot: &mut Slot<'a>, number: *mut u64, list: *mut Vec<u64>) -> Self {
        Hand { slot, number, list }
    }

    fn turn(&self, seen: u64) -> u64 {
        unsafe {
            (*self.slot).number = &mut *self.number;
            (*self.slot).list = &mut *self.list;
        }
        seen + 5
    }
}

impl Iterator for Hand<'_> {
    type Item = u64;

    fn next(&mut self) -> Option<u64> {
        Some(self.turn(0))
    }
}

struct Total(u64);

impl std::ops::AddAssign<u64> for Total {
    fn add_assign(&mut self, by: u64) {
        self.0 += by;
    }
}

impl Total {
    fn add(&mut self, by: u64) -> u64 {
        self.0 += by;
        self.0
    }
}

struct Inner {
    items: Vec<u64>,
}

struct Outer {
    inner: Box<Inner>,
    count: u64,
}

fn add(to: &mut u64, by: u64) {
    *to += by;
}

fn leak<T>(place: &mut T) -> *mut T {
    place
}

fn turn(at: *mut &'static mut u64, to: *mut u64) -> u64 {
    unsafe { *at = &mut *to };
    5
}

struct Turns(*mut &'static mut u64, *mut u64);

impl Drop for Turns {
    fn drop(&mut self) {
        turn(self.0, self.1);
    }
}

fn turn_data(data: *mut c_void, to: *mut u64, name: &str) -> u64 {
    turn(data as *mut &'static mut u64, to) + name.len() as u64
}

fn turn_pair(pair: (*mut &'static mut u64, *mut u64)) -> u64 {
    turn(pair.0, pair.1)
}

fn replace(outer: *mut Outer) -> u64 {
    let new = Box::new(Inner { items: vec![70] });
    std::mem::forget(unsafe { std::ptr::replace(&raw mut (*outer).inner, new) });
    7
}

fn in_a_struct() {
    let (mut a, mut b, mut c, mut d) = (1, 10, vec![1], vec![10]);
    let (first, list) = (&raw mut a, &raw mut c);
    let mut slot = Slot {
        number: unsafe { &mut *first },
        list: unsafe { &mut *list },
        count: 3,
    };
    let mut hand = Hand::new(&mut slot, &raw mut b, &raw mut d);
    add(slot.number, slot.count + hand.turn(0));
    slot.list = unsafe { &mut *list };
    slot.list.push(hand.turn(slot.count));
    slot.list = unsafe { &mut *list };
    slot.list.push(hand.next().unwrap() + slot.count);
    println!("struct: {a} {b} {c:?} {d:?}");
}

fn in_a_closure() {
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    let mut number = &mut a;
    let at = leak(&mut number);
    let turn = || {
        unsafe { *at = &mut *to };
        5
    };
    add(number, turn());
    println!("closure: {a} {b}");
}

fn statics() -> (*mut u64, *mut u64, &'static mut u64) {
    let a = Box::into_raw(Box::new(1));
    let b = Box::into_raw(Box::new(10));
    (a, b, unsafe { &mut *a })
}

fn in_other_values() {
    let (a, b, mut number) = statics();
    let at = leak(&mut number);
    add(number, *number + turn(at, b));
    println!("argument: {} {}", unsafe { *a }, unsafe { *b });

    let (a, b, mut number) = statics();
    let data = leak(&mut number) as *mut c_void;
    add(number, turn_data(data, b, "name"));
    println!("data: {} {}", unsafe { *a }, unsafe { *b });

    let (a, b, mut number) = statics();
    let pair = (leak(&mut number), b);
    add(number, *number + turn_pair(pair));
    println!("tuple: {} {}", unsafe { *a }, unsafe { *b });

    let (a, b, mut number) = statics();
    let pairs = [Some((leak(&mut number), b))];
    add(number, *number + pairs[0].map_or(0, turn_pair));
    println!("array: {} {}", unsafe { *a }, unsafe { *b });

    let (a, b, mut number) = statics();
    let turns = Turns(leak(&mut number), b);
    add(number, {
        let _turns = turns;
        *number
    });
    println!("guard: {} {}", unsafe { *a }, unsafe { *b });

    let (a, b, mut number) = statics();
    let turns: Box<dyn Any> = Box::new(Turns(&raw mut number, b));
    add(number, {
        drop(turns);
        *number
    });
    println!("object: {} {}", unsafe { *a }, unsafe { *b });
}

fn receivers() {
    let mut other = Total(10);
    let to = &raw mut other;
    let mut first = Total(1);
    let mut total = &mut first;
    let at = leak(&mut total);
    let mut turn = |seen: u64| {
        unsafe { *at = &mut *to };
        seen + 5
    };
    *total += turn(total.0);
    println!("operator: {} {}", first.0, other.0);

    let mut total = &mut first;
    let at = &raw mut total;
    let shown = total.add(total.0 + {
        unsafe { *at = &mut *to };
        5
    });
    println!("method: {shown} {} {}", first.0, other.0);

    let mut outer = Outer {
        inner: Box::new(Inner { items: vec![1] }),
        count: 3,
    };
    let old = &raw const *outer.inner;
    let at = &raw mut outer;
    outer.inner.items.push(outer.count + replace(at));
    outer.inner.items.push(outer.count);
    println!("box: {:?} {:?}", unsafe { &(*old).items }, outer.inner.items);
}

/// While the argument is in use, the place counts as borrowed, and no longer.
fn lasting() {
    let (mut a, mut b) = (vec![1], vec![10, 20]);
    let to = &raw mut b;
    let mut list = &mut a;
    let at = leak(&mut list);
    let last = <[u64]>::last_mut({
        list.push(2);
        list
    })
    .unwrap();
    *last += 5;
    let more = |len: usize| {
        unsafe { *at = &mut *to };
        len as u64
    };
    list.push(more(list.len()));
    list.push(list.len() as u64);
    println!("lists: {a:?} {b:?}");
}

pub fn run() {
    in_a_struct();
    in_a_closure();
    in_other_values();
    receivers();
    lasting();
}
