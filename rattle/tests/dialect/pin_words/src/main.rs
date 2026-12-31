// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `pin` is an ordinary word in a macro's patterns, so `pin x` is no `$p:pat` and a later rule can match.

macro_rules! kind {
    ($p:pat) => { "a pattern" };
    (pin $x:ident) => { "pin, name" };
    (pin mut $x:ident) => { "pin mut, name" };
    (pin const $x:ident) => { "pin const, name" };
    ($($t:tt)*) => { "other" };
}

macro_rules! inside {
    ($p:pat) => { "a pattern" };
    (all @ pin $x:ident) => { "all, pin, name" };
    (ref pin $x:ident) => { "ref, pin, name" };
    (&mut pin $x:ident) => { "&mut, pin, name" };
    ($($t:tt)*) => { "other" };
}

macro_rules! by_value {
    ($e:expr) => { "a value" };
    ($($t:tt)*) => { "other" };
}

macro_rules! one_alternative {
    ($p:pat_param) => { "a pattern" };
    ($($t:tt)*) => { "other" };
}

macro_rules! listed {
    ($($p:pat),*) => { "patterns" };
    ($(pin $x:ident),*) => { "pinned names" };
    ($($t:tt)*) => { "other" };
}

macro_rules! passed_on {
    ($x:ident, $p:path) => { (kind!(pin $x), kind!(pin $p)) };
}

macro_rules! matched {
    ($value:expr, $p:pat => $result:expr) => {
        match $value {
            $p => $result,
        }
    };
}

mod shapes {
    pub struct Point {
        pub x: u8,
    }

    pub const POINT: Point = Point { x: 4 };
}

fn main() {
    println!("{}, {}, {}", kind!(pin x), kind!(pin mut x), kind!(pin const x));
    println!("{}, {}, {}", kind!(pin), kind!(pin @ 1..=3), kind!(pin | x));
    println!("{}, {}, {}", kind!(pin(x)), kind!(pin { x }), kind!(pin::X));
    println!("{}, {}", kind!(pin self), kind!(pin Some(x)));
    println!("{}, {}", one_alternative!(pin), one_alternative!(pin x));
    println!("{}, {}, {}", listed!(pin x, pin y), listed!(pin, x), listed!(x, pin y));
    println!("{:?}", passed_on!(x, a::b));
    println!("{}, {}", inside!(all @ pin x), inside!(all @ pin));
    println!("{}, {}", inside!(ref pin x), inside!(ref pin));
    println!("{}, {}", inside!(&mut pin x), inside!(&mut pin));
    println!("{}, {}", inside!(1 | pin mut x), inside!(1 | pin));
    println!("{}, {}", by_value!(1 + pin x), by_value!(&pin));
    println!("{}", matched!(3, pin => pin + 1));
    println!("{}", matched!(shapes::POINT, shapes::Point { x: pin } => pin));
}
