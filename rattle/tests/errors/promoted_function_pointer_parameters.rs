// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A function pointer is covariant in its result alone, so a borrow of one is promoted only if no
//! parameter has a lifetime, and the borrow checker still refuses to shorten an invariant result
//! (issue 1314).

use std::cell::Cell;

fn greet(_: &'static str) {}

fn greeter() -> fn(&'static str) {
    greet
}

trait Shape {}

fn measure(_: Box<dyn Shape>) {}

struct Sink<'a>(fn(&'a str));

fn sink() -> Sink<'static> {
    Sink(greet)
}

fn cell() -> Cell<&'static str> {
    Cell::new("cell")
}

trait Put<T> {
    fn put(&self, value: T);
}

struct Keep;

impl Put<&'static str> for Keep {
    fn put(&self, _: &'static str) {}
}

fn keeper() -> Box<dyn Put<&'static str>> {
    Box::new(Keep)
}

fn name() -> &'static str {
    "name"
}

// rustc takes the first three.

fn static_parameter() -> &'static [fn(&'static str)] {
    &[greet]
}

fn nested_parameter() -> &'static [fn() -> fn(&'static str)] {
    &[greeter]
}

fn dyn_parameter() -> &'static [fn(Box<dyn Shape>)] {
    &[measure]
}

fn only_static(_: &'static str) {}

// An empty slice, which rustc refuses too.
fn bad_table<'a>() -> &'a [fn(&'a str)] {
    &[only_static]
}

fn shortened_parameter<'a>(text: &'a str) {
    let takes: &[fn(&'a str)] = &[greet];
    takes[0](text);
}

fn result_in_a_cell<'a>(text: &'a str) {
    let makes: &'static [fn() -> Cell<&'static str>] = &[cell];
    let make: fn() -> Cell<&'a str> = makes[0];
    make().set(text);
}

fn result_that_takes<'a>(text: &'a str) {
    let makes: &[fn() -> Sink<'a>] = &[sink];
    (makes[0]().0)(text);
}

fn result_of_a_dyn<'a>(text: &'a str) {
    let makes: &[fn() -> Box<dyn Put<&'a str>>] = &[keeper];
    makes[0]().put(text);
}

fn lengthened_result<'a>(_: &'a str) -> &'static str {
    let makes: &[fn() -> &'a str] = &[name];
    makes[0]()
}

fn main() {}
