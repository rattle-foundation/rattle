// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A returned `impl Trait` has all of its function's lifetimes and types, but may hold none of them. So a reference
//! to one says nothing of those, and a closure that takes one at every lifetime can't give a shorter borrow back.

use std::cell::Cell;
use std::fmt::Debug;
use std::future::Future;
use std::pin::{Pin, pin};
use std::task::{Context, Poll, Waker};

/// A `'static` value can be leaked, so the closure may get it for as long as the caller likes.
trait Lasts: Sized {
    fn kept<G: for<'x> Fn(&'x Self) -> &'x u64>(self, give: G) -> &'static u64;
    fn kept_inside<G: for<'x> Fn(&'x Option<Self>) -> &'x u64>(self, give: G) -> &'static u64;
    fn kept_by<'g>(self, own: &'g u64, give: for<'x> fn(&'x Self, &'g u64) -> &'x u64) -> &'static u64;
    fn kept_box<U, G: for<'x> Fn(&'x Self, U) -> Box<dyn Debug + 'x>>(self, own: U, give: G) -> Box<dyn Debug>;
}

impl<T: 'static> Lasts for T {
    fn kept<G: for<'x> Fn(&'x Self) -> &'x u64>(self, give: G) -> &'static u64 {
        give(Box::leak(Box::new(self)))
    }

    fn kept_inside<G: for<'x> Fn(&'x Option<Self>) -> &'x u64>(self, give: G) -> &'static u64 {
        give(Box::leak(Box::new(Some(self))))
    }

    fn kept_by<'g>(self, own: &'g u64, give: for<'x> fn(&'x Self, &'g u64) -> &'x u64) -> &'static u64 {
        give(Box::leak(Box::new(self)), own)
    }

    fn kept_box<U, G: for<'x> Fn(&'x Self, U) -> Box<dyn Debug + 'x>>(self, own: U, give: G) -> Box<dyn Debug> {
        give(Box::leak(Box::new(self)), own)
    }
}

fn plain<'a>(_: &'a u64) -> impl Lasts {
    0u8
}

fn bad_plain<'a>(own: &'a u64) -> &'static u64 {
    plain(own).kept(|_| own)
}

fn bad_inside<'a>(own: &'a u64) -> &'static u64 {
    plain(own).kept_inside(|_| own)
}

fn bad_pointer<'a>(own: &'a u64) -> &'static u64 {
    plain(own).kept_by(own, |_, own| own)
}

/// Its own result is an `impl Trait` too.
fn bad_returned<'a>(own: &'a u64) -> impl Fn() -> &'static u64 {
    let lasting = plain(own).kept(|_| own);
    move || lasting
}

fn of_type<T>(_: T) -> impl Lasts {
    0u8
}

fn bad_type<'a>(own: &'a u64) -> &'static u64 {
    of_type(own).kept(|_| own)
}

trait Near<'a>: Lasts + 'a {}

impl<'a> Near<'a> for u8 {}

/// What it holds outlives `'a`, and may outlive more.
fn near<'a>(_: &'a u64) -> impl Near<'a> {
    0u8
}

fn bad_near<'a>(own: &'a u64) -> &'static u64 {
    near(own).kept(|_| own)
}

fn each<'a>(_: &'a u64) -> impl Iterator<Item = impl Lasts> {
    std::iter::once(0u8)
}

fn bad_item<'a>(own: &'a u64) -> &'static u64 {
    each(own).next().unwrap().kept(|_| own)
}

async fn later(_: &u64) -> impl Lasts {
    0u8
}

fn finish<F: Future>(it: F) -> F::Output {
    let mut it = pin!(it);
    let mut context = Context::from_waker(Waker::noop());
    loop {
        if let Poll::Ready(value) = it.as_mut().poll(&mut context) {
            return value;
        }
    }
}

fn bad_output<'a>(own: &'a u64) -> &'static u64 {
    finish(later(own)).kept(|_| own)
}

trait Make {
    fn make<'a>(&self, _: &'a u64) -> impl Lasts;
}

struct Maker;

impl Make for Maker {
    fn make<'a>(&self, _: &'a u64) -> impl Lasts {
        0u8
    }
}

fn bad_method<'a>(own: &'a u64) -> &'static u64 {
    Maker.make(own).kept(|_| own)
}

trait Lend {
    type Lent<'o>: Lasts;
    fn lend<'o>(&self, _: &'o u64) -> Self::Lent<'o>;
}

impl Lend for u8 {
    type Lent<'o> = u8;

    fn lend<'o>(&self, _: &'o u64) -> u8 {
        *self
    }
}

fn lender() -> impl Lend {
    0u8
}

fn bad_lent<'a>(own: &'a u64) -> &'static u64 {
    lender().lend(own).kept(|_| own)
}

/// Its own result, from a call of itself.
fn bad_again<'a>(own: &'a u64, again: bool) -> impl Lasts {
    if again {
        println!("{}", bad_again(own, false).kept(|_| own));
    }
    0u8
}

/// A borrow has it too, so a function may return one as an `impl Show`.
trait Show: Debug + Sized {
    fn boxed<U, G: for<'x> Fn(&'x Self, U) -> Box<dyn Debug + 'x>>(self, own: U, give: G) -> Box<dyn Debug>;
}

impl Show for u8 {
    fn boxed<U, G: for<'x> Fn(&'x Self, U) -> Box<dyn Debug + 'x>>(self, own: U, give: G) -> Box<dyn Debug> {
        give(Box::leak(Box::new(self)), own)
    }
}

impl Show for &u64 {
    fn boxed<U, G: for<'x> Fn(&'x Self, U) -> Box<dyn Debug + 'x>>(self, _: U, _: G) -> Box<dyn Debug> {
        Box::new(())
    }
}

fn first<T: Show, U>(it: T, _: U) -> impl Show {
    it
}

/// Both are what `first` returns and both have a `T`, but they are two types.
fn bad_other<T: Show + Copy>(own: T) -> Box<dyn Debug> {
    first(0u8, own).boxed(first(own, 0u8), |_, it| Box::new(it))
}

trait Pick<Q>: Show {
    type Out: Debug;
    fn pick(&self, it: Q) -> Self::Out;
}

impl<Q: Debug> Pick<Q> for u8 {
    type Out = Q;

    fn pick(&self, it: Q) -> Q {
        it
    }
}

fn picker<'a>(_: &'a u64) -> impl Pick<&'a u64> {
    0u8
}

/// `Out` may hold what the trait's argument does.
fn bad_picked<'a>(own: &'a u64) -> Box<dyn Debug> {
    picker(own).boxed(own, |it, own| Box::new(it.pick(own)))
}

trait Turn: Lasts {
    type In;
    type Out: Debug;
    fn turn(&self, it: Self::In) -> Self::Out;
}

impl<T: Debug, F: Fn() -> T + 'static> Turn for F {
    type In = T;
    type Out = T;

    fn turn(&self, it: T) -> T {
        it
    }
}

fn turner<'a>(_: &'a u64) -> impl Turn<In = &'a u64, Out = impl Debug> {
    || -> &'a u64 { &1 }
}

/// The inner type may hold more than the outer one.
fn bad_nested<'a>(own: &'a u64) -> Box<dyn Debug> {
    turner(own).kept_box(own, |it, own| Box::new(it.turn(own)))
}

trait Read<'x> {
    type Out;
    fn read(&'x self) -> Self::Out;
    fn own(&self, _: Self::Out) -> &'x u64;
}

struct Pair<'a, G>(&'a u64, G);

impl<'x, 'a: 'x, G: Copy + 'x> Read<'x> for Pair<'a, G> {
    type Out = &'x G;

    fn read(&'x self) -> &'x G {
        &self.1
    }

    fn own(&self, _: &'x G) -> &'x u64 {
        self.0
    }
}

/// `Pair` has it only for an `'x` that `'a` outlives.
fn bad_promise<'a>(own: &'a u64) -> impl for<'x> Read<'x, Out = &'x (impl Lasts + Copy + use<'a>)> {
    Pair(own, plain_copy(own))
}

fn plain_copy<'a>(_: &'a u64) -> impl Lasts + Copy {
    0u8
}

fn through_promise<'a>(own: &'a u64) -> &'static u64 {
    let pair = bad_promise(own);
    let it = *pair.read();
    it.kept(|it| pair.own(it))
}

type Later<'x> = Pin<Box<dyn Future<Output = u64> + 'x>>;

/// An `async` block's future is read as such a type is, but keeps the loans of what it captures.
fn bad_captured(own: &u64) -> u64 {
    let later: Later<'_>;
    {
        let (it, held) = (plain_copy(own), Box::new(*own));
        let held = &held;
        later = Box::pin(async move {
            let _it = it;
            **held
        });
    }
    finish(later)
}

trait Keep<'a> {
    fn keep(&self, it: &'a u64);
    fn last(&self) -> u64;
}

impl<'a> Keep<'a> for Cell<&'a u64> {
    fn keep(&self, it: &'a u64) {
        self.set(it);
    }

    fn last(&self) -> u64 {
        *self.get()
    }
}

fn keeper<'a>(first: &'a u64) -> impl Keep<'a> {
    Cell::new(first)
}

/// That holds of a loan that comes in later, too.
fn bad_late(own: &u64) -> u64 {
    let keeper = keeper(own);
    let lent = &keeper;
    let later: Later<'_> = Box::pin(async move { lent.last() });
    {
        let short = Box::new(2);
        keeper.keep(&short);
    }
    finish(later)
}

fn with<T, G: for<'x> Fn(&'x T) -> &'x T>(it: T, give: G) -> bool {
    std::ptr::eq(give(&it), &it)
}

fn same<T>(it: T) -> T {
    it
}

/// So does one that a call only hands on.
fn bad_passed_on(own: &u64) -> Later<'static> {
    let make = || async move { *own };
    Box::pin(same(make()))
}

/// Each closure gives back only what lasts as long as it does.
fn good<M: Make>(maker: M, own: &u64) -> bool {
    let is_some = |it: &Option<_>| it.is_some();
    is_some(&Some(plain(own))) && with(plain(own), |it| &*it) && with(maker.make(own), |it| &*it)
}

fn main() {
    let own = Box::new(1);
    println!("{}", good(Maker, &own));
    println!("{} {}", bad_plain(&own), bad_inside(&own));
    println!("{} {}", bad_pointer(&own), bad_returned(&own)());
    println!("{} {}", bad_type(&own), bad_near(&own));
    println!("{} {}", bad_item(&own), bad_output(&own));
    println!("{} {}", bad_method(&own), bad_lent(&own));
    bad_again(&own, true);
    println!("{:?} {}", bad_other(&*own), through_promise(&own));
    println!("{:?} {:?}", bad_picked(&own), bad_nested(&own));
    println!("{} {} {}", bad_captured(&own), bad_late(&own), finish(bad_passed_on(&own)));
}
