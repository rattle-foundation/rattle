// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A call's `Location` is a `'static` reference, and the same one each time.

use std::panic::Location;
use std::ptr;
use std::thread;

#[track_caller]
fn place() -> &'static Location<'static> {
    Location::caller()
}

#[track_caller]
fn passed_on<T>(_: T) -> &'static Location<'static> {
    place()
}

fn show(it: &Location<'_>) {
    println!("{}:{}", it.line(), it.column());
}

fn from_a_loop() -> bool {
    let mut seen: Option<&'static Location<'static>> = None;
    (0..300).all(|_| {
        let now = place();
        ptr::eq(*seen.get_or_insert(now), now)
    })
}

fn main() {
    let (first, second) = (place(), place());
    show(first);
    show(second);
    show(passed_on(1u8));
    show(Location::caller());
    println!("{} {}", ptr::eq(first, second), from_a_loop());

    let file: &'static str = first.file();
    println!("{}", file == second.file() && file.ends_with("main.rs"));

    let threads: Vec<_> = (0..8)
        .map(|_| thread::spawn(|| (0..100).map(|_| place() as *const _ as usize).collect::<Vec<_>>()))
        .collect();
    let all: Vec<usize> = threads.into_iter().flat_map(|it| it.join().unwrap()).collect();
    println!("{} {}", all.len(), all.iter().all(|it| *it == all[0]));

    // The library keeps its places in 64 lists by line and column, so these two share one.
    #[rustfmt::skip]
    let pair = || [place(),                                                        place()];
    let (apart, again) = (pair(), pair());
    assert!(ptr::eq(apart[0], again[0]) && ptr::eq(apart[1], again[1]));
    println!("{} {}", apart[1].column() - apart[0].column(), ptr::eq(apart[0], apart[1]));

    let lines = [
        place(),
        place(),
    ];
    println!("{}", lines[1].line() - lines[0].line());
}
