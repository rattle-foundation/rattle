// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What `dbg!` prints, with the place of each call.

#[macro_use]
mod marks;

#[derive(Debug, Clone, PartialEq)]
struct Point {
    x: i32,
    name: Option<&'static str>,
}

fn factorial(n: u32) -> u32 {
    if dbg!(n <= 1) { dbg!(1) } else { dbg!(n * factorial(n - 1)) }
}

fn main() {
    dbg!();
    let sum = dbg!(1 + 2);
    let (list, text) = dbg!(vec![1, 2], "a {} b",);
    let point = dbg!(Point { x: sum, name: Some("p") });
    if dbg!(
        point.x
            > 1
    ) {
        dbg!(&point);
    }
    factorial(2);

    // A macro's own `dbg!` has the place of the call that led to it, and a function's has its own.
    marked!(list.len());
    marks::seen(text);
	let after_a_tab = dbg!(7); /* → */ dbg!(after_a_tab);
    let odd: Vec<_> = (0..3).filter(|i| dbg!(i % 2 == 1)).collect();
    dbg!(odd);
}
