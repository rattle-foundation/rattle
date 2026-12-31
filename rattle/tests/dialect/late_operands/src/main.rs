// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Comparisons in closures whose right side gets its type from a later call. The left side's type compares with
//! two types, or comes later too, so it can't decide.

mod both_open;

use std::cmp::Ordering;
use std::ops::Deref;

struct Own(u8);

impl Deref for Own {
    type Target = u8;

    fn deref(&self) -> &u8 {
        print!("deref, ");
        &self.0
    }
}

impl PartialEq<Own> for u8 {
    fn eq(&self, _: &Own) -> bool {
        print!("own eq, ");
        false
    }
}

impl PartialOrd<Own> for u8 {
    fn partial_cmp(&self, _: &Own) -> Option<Ordering> {
        print!("own order, ");
        None
    }
}

fn largest(numbers: &[u8]) -> Option<u8> {
    numbers.iter().copied().reduce(|x, y| if x < y { y } else { x })
}

fn main() {
    let own = Own(3);
    let is_less = |x: &u8, y| x < y;
    println!("{}", is_less(&2, &own));

    let is_equal = |x: &u8, y| x == y;
    println!("{}", is_equal(&3, &own));

    let differs = |x: &u8, y| x != y;
    println!("{}", differs(&3, &own));

    let rank = |x: &u8, y| if x < y { 1 } else { 2 };
    println!("{}", rank(&2, &own));

    let both = |x: &u8, y| x >= y || x == y;
    println!("{}", both(&2, &own));

    let open = |x, y| x < y;
    println!("{}", open(&2u8, &own));

    let by_value = |x: u8, y| x < y;
    println!("{}", by_value(2, own));

    let known = |x: &u8, y| x < y;
    println!("{}", known(&2, &5));
    let open = |x, y| x <= y;
    println!("{}", open(&2u8, &2));
    println!("{}", 2u8 < 5);
    println!("{:?}", largest(&[1, 5, 3]));

    // The first argument's type is known by the second one, which is coerced to it.
    let (name, other) = ("apple", String::from("pear"));
    let before = |a, b| a < b;
    println!("{}", before(name, &other));
    let before = |a, b| a < b;
    println!("{}", before(Some(name), Some(&other)));

    let (mut names, mut others) = (Vec::new(), Vec::new());
    let in_order = names.iter().zip(&others).all(|(a, b)| a < b);
    names.push("apple");
    others.push(&other);
    println!("{in_order} {}", names.iter().zip(&others).all(|(a, b)| a < b));

    both_open::run();
}
