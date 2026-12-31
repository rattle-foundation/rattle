// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `async` blocks in generic functions. The type of such a block has all of its function's types, but the block
//! outlives them if all that it captures does. Here the pool keeps it for longer than what they borrow.

use std::fmt::Display;
use std::future::Future;
use std::pin::Pin;
use std::task::{Context, Poll, Waker};

struct Pool(Vec<Pin<Box<dyn Future<Output = ()>>>>);

impl Pool {
    fn spawn(&mut self, task: impl Future<Output = ()> + 'static) {
        self.0.push(Box::pin(task));
    }

    fn run(self) {
        for mut task in self.0 {
            let polled = task.as_mut().poll(&mut Context::from_waker(Waker::noop()));
            assert!(matches!(polled, Poll::Ready(())));
        }
    }
}

fn widest<T: Display>(all: &[T]) -> usize {
    all.iter().map(|it| it.to_string().len()).max().unwrap_or(0)
}

fn plain<T: Display>(pool: &mut Pool, all: &[T]) {
    let width = widest(all);
    pool.spawn(async move { println!("{width}") });
}

fn awaits_a_block<T: Display>(pool: &mut Pool, all: &[T]) {
    let width = widest(all);
    let line = async move { "-".repeat(width) };
    pool.spawn(async move { println!("{}", line.await) });
}

fn calls_a_closure<T: Display>(pool: &mut Pool, all: &[T]) {
    let width = widest(all);
    let line = |more: usize| "=".repeat(width + more);
    let line = line(1);
    let ends = |text: &str| format!("<{text}>");
    pool.spawn(async move { println!("{}", ends(&line)) });
}

fn sums_an_iterator<T: Display>(pool: &mut Pool, all: &[T]) {
    let width = widest(all);
    let sizes = (0..3).map(move |it| it + width);
    pool.spawn(async move { println!("{}", sizes.sum::<usize>()) });
}

fn call<R>(make: impl FnOnce() -> R) -> R {
    make()
}

fn comes_from_a_closure<T: Display>(pool: &mut Pool, first: T) {
    pool.spawn(call(move || {
        let text = first.to_string();
        async move { println!("{text}") }
    }));
}

fn fill<T: Display>(pool: &mut Pool, all: &[T]) {
    plain(pool, all);
    awaits_a_block(pool, all);
    calls_a_closure(pool, all);
    sums_an_iterator(pool, all);
    comes_from_a_closure(pool, &all[0]);
}

fn main() {
    let mut pool = Pool(Vec::new());
    fill(&mut pool, &[1, 200]);
    {
        let words = String::from("a bcde");
        fill(&mut pool, &words.split(' ').collect::<Vec<_>>());
    }
    pool.run();
}
