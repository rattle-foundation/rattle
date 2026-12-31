// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A later argument that redirects the receiver through a raw pointer that only a recursive type holds, or a type that
//! differs from one seen before only in its argument. Each must still find the receiver in its turn.

use std::ptr::NonNull;

struct Inner {
    items: Vec<u64>,
}

struct Outer {
    inner: &'static mut Inner,
}

fn redirect(at: *mut Outer) -> u64 {
    let new = Box::leak(Box::new(Inner { items: vec![70] }));
    unsafe { std::ptr::write(&raw mut (*at).inner, new) };
    7
}

/// The pointer is the last field of the last variant.
enum Chain {
    Empty,
    More(Box<Chain>),
    Link(u64, *mut Outer),
}

fn follow(chain: &Chain) -> u64 {
    match chain {
        Chain::Empty => 0,
        Chain::More(next) => follow(next),
        Chain::Link(_, at) => redirect(*at),
    }
}

/// Only one of two mutually recursive types holds it.
enum First {
    Stop,
    Second(Box<Second>),
}

enum Second {
    First(Box<First>),
    Here(*mut Outer),
}

fn mutual(it: &First) -> u64 {
    match it {
        First::Stop => 0,
        First::Second(second) => match &**second {
            Second::First(first) => mutual(first),
            Second::Here(at) => redirect(*at),
        },
    }
}

enum Held {
    More(Box<Held>),
    Here(NonNull<Outer>),
}

fn non_null(it: &Held) -> u64 {
    match it {
        Held::More(next) => non_null(next),
        Held::Here(at) => redirect(at.as_ptr()),
    }
}

/// The same type with another argument has another field.
trait Kind {
    type Field;
    fn run(field: &Self::Field) -> u64;
}

struct Number;

impl Kind for Number {
    type Field = u64;
    fn run(field: &u64) -> u64 {
        *field
    }
}

struct Pointer;

impl Kind for Pointer {
    type Field = *mut Outer;
    fn run(field: &*mut Outer) -> u64 {
        redirect(*field)
    }
}

struct With<K: Kind> {
    next: Option<Box<With<K>>>,
    field: K::Field,
}

fn number_first(plain: &With<Number>, pointing: &With<Pointer>) -> u64 {
    Number::run(&plain.field) + Pointer::run(&pointing.field)
}

fn pointer_first(pointing: &With<Pointer>, plain: &With<Number>) -> u64 {
    number_first(plain, pointing)
}

/// A type that grows as it recurses is never equal to one seen before.
enum Nest<'a, T> {
    End(*mut Outer),
    More(T, &'a Nest<'a, (T, T)>),
}

fn nested(it: &Nest<'_, u64>) -> u64 {
    match it {
        Nest::End(at) => redirect(*at),
        Nest::More(seen, _) => *seen,
    }
}

fn show(name: &str, call: impl Fn(*mut Outer)) {
    let mut outer = Outer {
        inner: Box::leak(Box::new(Inner { items: vec![1] })),
    };
    let at = &raw mut outer;
    let old = unsafe { &raw const *(*at).inner };
    call(at);
    println!("{name}: {:?} {:?}", unsafe { &(*old).items }, unsafe { &(*at).inner.items });
}

fn through_chain(at: *mut Outer, chain: &Chain) {
    let outer = unsafe { &mut *at };
    outer.inner.items.push(follow(chain));
}

fn through_mutual(at: *mut Outer, it: &First) {
    let outer = unsafe { &mut *at };
    outer.inner.items.push(mutual(it));
}

fn through_non_null(at: *mut Outer, it: &Held) {
    let outer = unsafe { &mut *at };
    outer.inner.items.push(non_null(it));
}

fn through_number_first(at: *mut Outer, plain: &With<Number>, pointing: &With<Pointer>) {
    let outer = unsafe { &mut *at };
    outer.inner.items.push(number_first(plain, pointing));
}

fn through_pointer_first(at: *mut Outer, plain: &With<Number>, pointing: &With<Pointer>) {
    let outer = unsafe { &mut *at };
    outer.inner.items.push(pointer_first(pointing, plain));
}

fn through_nest(at: *mut Outer, it: &Nest<'_, u64>) {
    let outer = unsafe { &mut *at };
    outer.inner.items.push(nested(it));
}

pub fn run() {
    show("chain", |at| {
        through_chain(at, &Chain::More(Box::new(Chain::Link(0, at))));
    });
    show("mutual", |at| {
        through_mutual(at, &First::Second(Box::new(Second::Here(at))));
    });
    show("non_null", |at| {
        let held = NonNull::new(at).unwrap();
        through_non_null(at, &Held::More(Box::new(Held::Here(held))));
    });
    let plain = With::<Number> { next: None, field: 0 };
    show("number_first", |at| {
        through_number_first(at, &plain, &With { next: None, field: at });
    });
    show("pointer_first", |at| {
        through_pointer_first(at, &plain, &With { next: None, field: at });
    });
    show("nest", |at| through_nest(at, &Nest::End(at)));
}
