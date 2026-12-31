// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Operands that change, through a raw pointer, where an earlier `&mut` or a `[]`'s elements are. Rust finds an
//! argument's place in its turn, but the elements only after the index.

mod addresses;
mod names;
mod nested;
mod recursive;
mod redirected;

struct Holder<'a> {
    number: &'a mut u64,
}

struct Tables {
    fixed: Box<[u64; 4]>,
    grown: Vec<u64>,
}

trait Bump {
    fn bump(&mut self, by: u64);
}

impl Bump for u64 {
    fn bump(&mut self, by: u64) {
        *self += by;
    }
}

struct Redirects(*mut u8, *mut u64);

impl Drop for Redirects {
    fn drop(&mut self) {
        redirect(self.0, self.1);
    }
}

fn add(to: &mut u64, by: u64) {
    *to += by;
}

fn add_both(to: &mut u64, by: u64, other: &mut u64) {
    *to += by;
    *other += by;
}

/// Lets the `&mut` that `at` points to lead to another number.
fn redirect(at: *mut u8, to: *mut u64) -> u64 {
    unsafe { *(at as *mut &mut u64) = &mut *to };
    5
}

fn replace_holder(at: *mut Box<Holder>, to: *mut u64) -> u64 {
    unsafe { *(at as *mut Box<Holder>) = Box::new(Holder { number: &mut *to }) };
    5
}

fn grow(list: *mut Vec<u64>) -> usize {
    let list = unsafe { &mut *list };
    list.extend(0..64);
    list[0] = 42;
    0
}

fn replace_box(at: *mut Box<[u64; 4]>) -> usize {
    unsafe { *at = Box::new([42; 4]) };
    1
}

fn leak<T>(place: &mut T) -> *mut T {
    place
}

fn plain_call() {
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    let mut number = &mut a;
    let at = (&raw mut number) as *mut u8;
    add(number, redirect(at, to));
    println!("call: {a} {b}");
}

fn pointer_from_a_cast() {
    let (mut a, mut b) = (1, 10u64);
    let to = &mut b as *mut u64;
    let mut number = &mut a;
    let at = &mut number as *mut &mut u64 as *mut u8;
    add(number, redirect(at, to));
    println!("cast: {a} {b}");
}

fn pointer_from_a_function() {
    let (mut a, mut b) = (1, 10);
    let to = std::ptr::from_mut(&mut b);
    let mut number = &mut a;
    let at = std::ptr::from_mut(&mut number) as *mut u8;
    add(number, redirect(at, to));
    println!("from_mut: {a} {b}");
}

fn field_of_a_box() {
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    let mut holder = Box::new(Holder { number: &mut a });
    let at = &raw mut holder;
    add(holder.number, replace_holder(at, to));
    drop(holder);
    println!("field: {a} {b}");
}

fn parameter<'a>(holder: &mut Box<Holder<'a>>, to: *mut u64) {
    let at = leak(holder);
    add(holder.number, replace_holder(at, to));
}

fn method() {
    let (mut a, mut b) = (1u64, 10);
    let to = &raw mut b;
    let mut number = &mut a;
    let at = (&raw mut number) as *mut u8;
    number.bump(redirect(at, to));
    println!("method: {a} {b}");
}

fn push() {
    let (mut a, mut b) = (vec![1], vec![10]);
    let to = &raw mut b;
    let mut list = &mut a;
    let at = &raw mut list;
    list.push({
        unsafe { *(at as *mut *mut Vec<u64>) = to };
        5
    });
    println!("push: {a:?} {b:?}");
}

fn middle_argument() {
    let (mut a, mut b, mut c) = (1, 10, 100);
    let to = &raw mut b;
    let mut number = &mut a;
    let at = (&raw mut number) as *mut u8;
    add_both(number, redirect(at, to), &mut c);
    println!("middle: {a} {b} {c}");
}

fn closure() {
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    let mut number = &mut a;
    let at = (&raw mut number) as *mut u8;
    let later = || redirect(at, to);
    add(number, later());
    println!("closure: {a} {b}");
}

fn dropped() {
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    let mut number = &mut a;
    let at = (&raw mut number) as *mut u8;
    add(number, {
        let _guard = Redirects(at, to);
        7
    });
    println!("drop: {a} {b}");
}

/// The borrow has to wait for what the same variable's other uses need.
fn waiting_borrows() {
    let mut list = vec![1, 2];
    list.push(list.len() as u64);
    let mut boxed = Box::new(vec![3]);
    boxed.push(boxed.len() as u64);
    let slot = &mut list;
    slot.push(slot[0] + slot.len() as u64);
    let at = &raw mut list;
    list.push(list.len() as u64);
    println!("waiting: {list:?} {boxed:?} {}", unsafe { (&*at).len() });
}

fn grown_lists() {
    let mut list = vec![1; 4];
    let at = &raw mut list;
    println!("read: {}", list[grow(at)]);

    let mut list = vec![1; 4];
    let at = &raw mut list;
    list[grow(at)] = 5;
    println!("written: {}", list[0]);

    let mut list = vec![1; 4];
    let at = &raw mut list;
    list[grow(at)] += 5;
    println!("added: {}", list[0]);

    let mut list = vec![1; 4];
    let at = &raw mut list;
    let first = &mut list[grow(at)];
    *first += 1;
    println!("borrowed: {}", list[0]);

    let mut list = vec![1; 4];
    let at = std::ptr::from_mut(&mut list);
    println!("past the old end: {}", list[grow(at) + 40]);

    let mut list = vec![1; 4];
    let at = &raw mut list;
    println!("range: {:?}", &list[grow(at)..2]);

    let mut text = String::from("ab");
    let at = &raw mut text;
    println!("text: {}", &text[{
        unsafe { (&mut *at).push_str("cdefghijklmnopqrstuvwxyz") };
        20
    }..]);
}

fn fields() {
    let mut tables = Tables {
        fixed: Box::new([1; 4]),
        grown: vec![1; 4],
    };
    let (fixed, grown) = (&raw mut tables.fixed, &raw mut tables.grown);
    println!("in a field: {}", tables.grown[grow(grown)]);
    println!("in a box: {}", tables.fixed[replace_box(fixed)]);
}

fn main() {
    plain_call();
    pointer_from_a_cast();
    pointer_from_a_function();
    field_of_a_box();
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    let mut holder = Box::new(Holder { number: &mut a });
    parameter(&mut holder, to);
    drop(holder);
    println!("parameter: {a} {b}");
    method();
    push();
    middle_argument();
    closure();
    dropped();
    waiting_borrows();
    grown_lists();
    fields();
    names::run();
    nested::run();
    redirected::run();
    addresses::run();
    recursive::run();
}
