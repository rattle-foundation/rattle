// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Uses of a returned `impl Trait` that borrows, where a reference to it says nothing of what it borrows. Each
//! closure gives back only what lasts long enough. `tests/errors/impl_trait/hidden_lifetimes.rs` has those that don't.

use std::cell::{Ref, RefCell};
use std::future::Future;
use std::ops::Deref;
use std::pin::{Pin, pin};
use std::task::{Context, Poll, Waker};

trait Get {
    fn get(&self) -> &u64;

    fn key(&self) -> u64 {
        *self.get()
    }
}

#[derive(Clone, Copy)]
struct Beside<'a>(&'a u64, u64);

impl<'a> Get for Beside<'a> {
    fn get(&self) -> &u64 {
        &self.1
    }
}

impl<T: Get> Get for (T,) {
    fn get(&self) -> &u64 {
        self.0.get()
    }
}

fn beside<'a>(it: &'a u64) -> impl Get {
    Beside(it, *it + 1)
}

fn beside_promised<'a>(it: &'a u64) -> impl Get + 'a {
    Beside(it, *it + 2)
}

fn wrapped<T: Get>(it: T) -> impl Get {
    (it,)
}

/// The closure has to serve every lifetime.
fn with<C, F: for<'x> Fn(&'x C) -> &'x u64>(value: C, read: F) -> u64 {
    *read(&value)
}

fn with_short<'r, C, F: Fn(&C) -> &'r u64>(value: C, read: F) -> &'r u64 {
    read(&value)
}

fn with_mut<C, F: Fn(&mut C) -> &u64>(mut value: C, read: F) -> u64 {
    *read(&mut value)
}

static ONE: u64 = 1;

fn references(own: &u64) {
    println!("{}", with(beside(own), |it| it.get()));
    println!("{}", with(beside_promised(own), |it| it.get()));
    println!("{}", with(wrapped(Beside(own, 5)), |it| it.get()));
    println!("{}", with((beside(own), 1u8), |pair| pair.0.get()));
    println!("{}", with_mut(beside(own), |it| it.get()));
    println!("{}", with(beside(own), |_| &ONE));
    println!("{}", with_short(beside(own), |_| own));
    println!("{}", with(Some(beside(own)), |it| it.as_ref().map(|it| it.get()).unwrap()));
}

fn lists(numbers: &[u64]) {
    let mut all: Vec<_> = numbers.iter().map(beside).collect();
    all.sort_by_key(|it| it.key());
    all.retain(|it| it.key() > 2);
    all.dedup_by_key(|it| it.key());
    println!("{:?}", all.iter().map(Get::key).collect::<Vec<_>>());
    println!("{:?}", all.iter().map(|it| it.get()).max());
    println!("{:?}", all.iter().find(|it| *it.get() > 3).map(|it| it.key()));
}

fn besides(numbers: &[u64]) -> impl Iterator<Item = impl Get> {
    numbers.iter().map(|it| Beside(it, *it * 2))
}

/// The closure has to serve every lifetime, for whatever the iterator gives.
fn total<I: Iterator, F: for<'x> Fn(&'x I::Item) -> &'x u64>(all: I, read: F) -> u64 {
    all.map(|it| *read(&it)).sum()
}

fn length<'a>(text: &'a str) -> impl Ord {
    text.len()
}

fn by_hidden_key<'a>(words: &mut Vec<&'a str>) -> Option<&'a str> {
    words.sort_by_key(|it| length(it));
    words.iter().copied().max_by_key(|it| length(it))
}

fn even<'a>(numbers: &'a [u64]) -> impl Iterator<Item = &'a u64> + Clone {
    numbers.iter().filter(|it| **it % 2 == 0)
}

fn iterators(numbers: &[u64]) {
    let mut rest = even(numbers);
    let first: Vec<_> = rest.by_ref().take(1).collect();
    let total = || rest.clone().sum::<u64>();
    println!("{first:?} {} {}", total(), total());

    let mut ahead = even(numbers).peekable();
    println!("{:?} {:?}", ahead.peek().copied(), ahead.next_if(|it| **it == 2));
}

fn open<'a>(cell: &'a RefCell<Vec<u64>>) -> impl Deref<Target = Vec<u64>> + 'a {
    Ref::map(cell.borrow(), |it| it)
}

fn sum_of<C, F: Fn(&C) -> &[u64]>(value: C, view: F) -> u64 {
    view(&value).iter().sum()
}

/// It keeps nothing of its argument.
fn constant<'a>(number: &'a u64) -> impl Fn() -> u64 + use<> + 'static {
    let number = *number;
    move || number
}

fn boxed<'a>(number: &'a u64) -> Box<dyn Fn() -> u64> {
    Box::new(constant(number))
}

trait Give {
    type Out;
    fn give(&self) -> Self::Out;
}

struct Copied<'a, T>(&'a T);

impl<'a, T: Copy> Give for Copied<'a, T> {
    type Out = T;

    fn give(&self) -> T {
        *self.0
    }
}

/// Whoever names the returned type shows that `T` outlives `'a`.
fn copied<'a, T: Copy>(it: &'a T) -> impl Give<Out = T> {
    Copied(it)
}

fn given_twice<T: Copy>(it: T) -> [T; 2] {
    let give = copied(&it);
    [give.give(), copied(&it).give()]
}

trait Lend {
    type Lent<'o>: Get
    where
        Self: 'o;
    fn lend<'o>(&'o self) -> Self::Lent<'o>;
}

impl<'a> Lend for &'a [u64] {
    type Lent<'o>
        = Beside<'o>
    where
        Self: 'o;

    fn lend<'o>(&'o self) -> Beside<'o> {
        Beside(&self[0], self[1])
    }
}

fn lender<'a>(numbers: &'a [u64]) -> impl Lend {
    numbers
}

trait Make {
    fn make<'a>(&self, it: &'a u64) -> impl Get;
}

struct Maker;

impl Make for Maker {
    fn make<'a>(&self, it: &'a u64) -> impl Get {
        Beside(it, 7)
    }
}

fn poll<F: Future>(it: Pin<&mut F>) -> Poll<F::Output> {
    it.poll(&mut Context::from_waker(Waker::noop()))
}

/// The closure has to serve every lifetime, as above.
fn stepped<F: Future, S: Fn(Pin<&mut F>) -> Poll<F::Output>>(it: F, step: S) -> Poll<F::Output> {
    step(pin!(it))
}

async fn counted(text: &str) -> usize {
    text.len()
}

fn futures(text: &str) {
    println!("{:?}", stepped(counted(text), |it| poll(it)));

    let own = 8;
    let held = beside(&own);
    let mut later = pin!(async {
        let it = held.get();
        async {}.await;
        *it
    });
    println!("{:?} {}", poll(later.as_mut()), held.key());
}

type Later<'x> = Pin<Box<dyn Future<Output = u64> + 'x>>;

fn with_later<C, F: for<'x> Fn(&'x C) -> Later<'x>>(value: C, read: F) -> Poll<u64> {
    read(&value).as_mut().poll(&mut Context::from_waker(Waker::noop()))
}

/// Each of these has a `T`, and so all the lifetimes in it.
fn held<T: Get + Copy>(it: T) -> u64 {
    let all: Vec<_> = (0..2).map(|_| wrapped(it)).collect();
    let boxed: Box<_> = Box::new((wrapped(it), wrapped((it,))));
    let mut later = pin!(async { boxed.0.key() + boxed.1.key() + all[1].key() });
    match poll(later.as_mut()) {
        Poll::Ready(sum) => sum,
        Poll::Pending => 0,
    }
}

/// It returns one that it got from another function.
fn passed_on<'a>(it: &'a u64) -> impl Get {
    let inner = beside(it);
    println!("{}", with(beside(it), |it| it.get()));
    wrapped(inner)
}

/// It reads its own result, from a call of itself.
fn deeper<'a>(depth: u64, it: &'a u64) -> impl Get {
    if depth > 0 {
        println!("{}", with(deeper(depth - 1, it), |it| it.get()));
    }
    Beside(it, depth)
}

fn main() {
    let own = 3;
    references(&own);
    lists(&[4, 1, 3, 3, 2]);
    println!("{}", total(besides(&[1, 2, 3]), |it| it.get()));

    let mut words = vec!["ccc", "a", "bb"];
    println!("{:?} {words:?}", by_hidden_key(&mut words.clone()));
    by_hidden_key(&mut words);
    println!("{words:?}");

    iterators(&[1, 2, 3, 4, 6]);
    println!("{}", sum_of(open(&RefCell::new(vec![1, 2])), |it| it.as_slice()));
    println!("{}", boxed(&own)());
    println!("{}", with(Maker.make(&own), |it| it.get()));
    futures("four");
    println!("{}", passed_on(&own).key());
    println!("{:?} {:?}", given_twice(own), given_twice(&own));
    println!("{}", with(lender(&[1, 6]).lend(), |it| it.get()));
    println!("{}", deeper(2, &own).key());
    println!("{:?}", with_later(beside(&own), |it| Box::pin(async move { it.key() + async { it.key() }.await })));
    println!("{}", held(Beside(&own, 9)));
}
