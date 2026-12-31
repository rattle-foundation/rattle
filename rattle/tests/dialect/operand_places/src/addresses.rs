// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Methods that make a raw pointer to their own value for other ends than to change it, and then fill a list that is
//! behind a field.

use std::ffi::c_void;

type Callback = unsafe fn(*mut c_void, usize) -> usize;

struct Registry {
    entries: Vec<(Callback, *mut c_void)>,
}

impl Registry {
    fn add(&mut self, call: Callback, data: *mut c_void) {
        self.entries.push((call, data));
    }

    fn fire(&self, by: usize) -> usize {
        let mut sum = 0;
        for &(call, data) in &self.entries {
            sum += unsafe { call(data, by) };
        }
        sum
    }
}

struct Part {
    items: Vec<usize>,
    parent: *mut Whole,
}

struct Whole {
    count: usize,
    part: Box<Part>,
    title: Box<String>,
}

unsafe fn on_event(data: *mut c_void, by: usize) -> usize {
    let whole = unsafe { &mut *(data as *mut Whole) };
    whole.count += by;
    whole.part.items.push(whole.count);
    whole.count
}

fn twice(number: usize) -> usize {
    number * 2
}

impl Whole {
    fn listen(&mut self, registry: &mut Registry) {
        registry.add(on_event, self as *mut Self as *mut c_void);
        self.part.items.push(self.count + registry.entries.len());
        self.title
            .push_str(&format!("{}+{}", self.count, registry.entries.len()));
        self.part
            .items
            .push(if self.count > 3 { self.count } else { 0 });
    }

    fn meet(&mut self, other: *const Whole) -> bool {
        let is_same = std::ptr::eq(self, other);
        self.part.items.push(self.count + twice(3));
        is_same
    }

    fn address(&mut self) -> usize {
        let address = self as *const Self as usize;
        self.part.items.push(self.count + twice(4));
        self.part.items.push(self.part.items.len() + twice(self.count));
        address
    }

    fn adopt(&mut self) {
        let me: *mut Whole = self;
        self.part.parent = me;
        self.part.items.push(self.count + self.title.len() + usize::from(me.is_null()));
    }
}

/// A shared borrow of the list is used up in the argument, though there is a raw pointer to the `&mut` too.
fn beside_a_pointer() {
    let mut numbers = vec![1, 2];
    let mut list = &mut numbers;
    let at = &raw const list;
    let seen = &*list;
    list.push(seen.len());
    let first = list.first();
    list.push(first.copied().unwrap_or(9));
    let mut others = vec![5];
    list = &mut others;
    list.push(1);
    println!("{list:?} {numbers:?} {}", at.is_null());
}

pub fn run() {
    let part = Box::new(Part {
        items: vec![],
        parent: std::ptr::null_mut(),
    });
    let mut whole = Whole {
        count: 5,
        part,
        title: Box::new("t".to_string()),
    };
    let mut registry = Registry { entries: vec![] };
    whole.listen(&mut registry);
    println!("{} {}", registry.fire(2), whole.meet(std::ptr::null()));
    println!("{}", whole.address() == 0);
    whole.adopt();
    println!("{} {:?} {}", whole.count, whole.part.items, whole.title);
    println!("{}", whole.part.parent.is_null());
    beside_a_pointer();
}
