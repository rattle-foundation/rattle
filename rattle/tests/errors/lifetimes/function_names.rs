// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What lasts as long as a function's name does has a result of the function that lasts as long.

use std::fmt::Debug;
use std::path::Path;

trait Makes {
    type Made;
}

impl<R, F: Fn() -> R> Makes for F {
    type Made = R;
}

/// From `F: 'static`, Rust concludes that `F::Made` is `'static` too.
fn keep<F: Makes + 'static>(_: F, made: F::Made) -> Box<dyn Debug>
where
    F::Made: Debug,
{
    Box::new(made)
}

trait Turns<X> {
    type Made;
}

impl<X, R, F: Fn(X) -> R> Turns<X> for F {
    type Made = R;
}

fn keep_turned<X: 'static, F: Turns<X> + 'static>(_: X, _: F, made: F::Made) -> Box<dyn Debug>
where
    F::Made: Debug,
{
    Box::new(made)
}

fn fixed() -> &'static str {
    "fixed"
}

fn make<T>() -> T {
    panic!()
}

fn make_from<X, T>(_: X) -> T {
    panic!()
}

fn same<'t>(text: &'t str) -> &'t str {
    text
}

struct Named<'n> {
    name: &'n str,
}

impl<'n> Named<'n> {
    fn name(self) -> &'n str {
        self.name
    }

    fn fixed_name(&self) -> &'static str {
        "fixed"
    }
}

fn of_a_fixed_result<'a>(own: &'a str) -> Box<dyn Debug> {
    keep(fixed, own)
}

fn of_a_type_argument<'a>(own: &'a str) -> Box<dyn Debug> {
    keep(make::<&'a str>, own)
}

fn of_an_inferred_argument<'a>(own: &'a str) -> Box<dyn Debug> {
    keep(make, own)
}

fn of_a_type_beside_the_argument<'a>(own: &'a str) -> Box<dyn Debug> {
    keep_turned(3, make_from::<u8, &'a str>, own)
}

fn of_a_trait_method<'a>(own: &'a str) -> Box<dyn Debug> {
    keep(<&'a str>::default, own)
}

fn of_a_given_text<'a>(own: &'a str) -> Box<dyn Debug> {
    keep_turned("given", same, own)
}

fn of_a_method<'a>(own: &'a str) -> Box<dyn Debug> {
    keep_turned("given", str::trim, own)
}

fn of_a_type_with_a_lifetime<'a>(own: &'a str) -> Box<dyn Debug> {
    keep_turned(Named { name: "given" }, Named::name, own)
}

fn of_a_fixed_method<'a>(own: &'a str) -> Box<dyn Debug> {
    const GIVEN: &Named<'static> = &Named { name: "given" };
    keep_turned(GIVEN, Named::fixed_name, own)
}

/// The closure's type has `T`, but the closure captures none.
fn of_a_type_that_a_closure_only_mentions<T: Debug>(own: T) -> Box<dyn Debug> {
    keep_turned(|| 0, make_from::<_, T>, own)
}

fn of_a_type_that_a_promise_hides<T: Debug>(own: T) -> Box<dyn Debug> {
    fn hide<T>() -> impl Copy + 'static {}
    keep_turned(hide::<T>(), make_from::<_, T>, own)
}

trait Step {
    type From: 'static;
    type To: Debug;

    fn step(from: Self::From) -> Self::To;
}

fn of_another_associated_type<S: Step>(from: S::From, own: S::To) -> Box<dyn Debug> {
    keep_turned(from, S::step, own)
}

fn of_a_path<'a>(own: &'a Path) -> Box<dyn Debug> {
    keep_turned("given", Path::new, own)
}

fn main() {}
