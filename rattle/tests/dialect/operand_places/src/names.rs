// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A later argument that names the variable from which an earlier one starts, with a raw pointer near. None of these
//! can redirect that place, so they compile.

struct Inner {
    items: Vec<usize>,
}

struct Outer<'a> {
    inner: &'a mut Inner,
    boxed: Box<Vec<usize>>,
    items: Vec<usize>,
    count: usize,
    name: String,
    me: *const u8,
}

macro_rules! len_of {
    ($list:expr) => {
        $list.len()
    };
}

macro_rules! twice_len_of {
    ($list:expr) => {{
        let len = $list.len();
        len + len
    }};
}

macro_rules! push_len_to {
    ($outer:expr) => {
        $outer.items.push($outer.items.len())
    };
}

fn next(number: *mut usize) -> usize {
    unsafe {
        *number += 1;
        *number
    }
}

fn same(number: usize) -> usize {
    number
}

impl Outer<'_> {
    fn len(&self) -> usize {
        self.inner.items.len() + self.count
    }

    /// Each call gets the variable itself, so the borrow checker rules on it.
    fn methods(&mut self) {
        self.me = (&raw const *self) as *const u8;
        self.inner.items.push(self.len());
        self.inner.items.push(self.count);
        self.inner.items.push(self.inner.items.len() + self.count);
        self.inner.items.push(Some(self.len()).unwrap_or(3));
        self.inner
            .items
            .insert(self.inner.items.len(), self.inner.items[0]);
    }

    /// The pointer leads to a field that isn't on the way.
    fn beside(&mut self) {
        let count = &raw mut self.count;
        self.items.push(self.name.len() + next(count));
        self.boxed.push(self.name.len() + next(count));
    }

    fn macros(&mut self) {
        self.items.push(len_of!(self.items));
        self.items
            .push(twice_len_of!(self.items) + same(self.items[0]));
        self.boxed.push(same(len_of!(self.boxed)));
        self.inner
            .items
            .push(twice_len_of!(self.items) + len_of!(self.inner.items));
        push_len_to!(self);
        self.items.insert(
            self.boxed.len() - self.boxed.len(),
            [self.items.len(), 7][0],
        );
    }

    fn closures(&mut self) {
        self.items.push({
            let len = || self.items.len();
            len()
        });
        self.inner.items.push({
            let len = || self.inner.items.len();
            len()
        });
    }
}

pub fn run() {
    let mut inner = Inner { items: vec![1] };
    let mut outer = Outer {
        inner: &mut inner,
        boxed: Box::new(vec![2, 3]),
        items: vec![4],
        count: 3,
        name: "abc".to_string(),
        me: std::ptr::null(),
    };
    outer.methods();
    println!("methods: {:?} {}", outer.inner.items, outer.me.is_null());
    outer.beside();
    println!(
        "beside: {:?} {:?} {}",
        outer.items, outer.boxed, outer.count
    );
    outer.macros();
    outer.closures();
    println!(
        "macros: {:?} {:?} {:?}",
        outer.items, outer.boxed, outer.inner.items
    );
}
