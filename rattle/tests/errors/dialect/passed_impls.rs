// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Rust finds each of these methods by an impl that can't apply here. What a later step finds would be another method, so
//! the call is refused.

use std::ops::{Deref, Index, RangeFull};

trait Shape {
    fn scale(&mut self) -> &'static str {
        "the dyn's own"
    }

    fn area(&self) -> &'static str {
        "the dyn's own"
    }
}

struct Square;

impl Shape for Square {}

trait Scaled {
    fn scale(&self) -> &'static str;
}

impl<T: ?Sized + Shape> Scaled for T {
    fn scale(&self) -> &'static str {
        "for any shape"
    }
}

trait Widened {
    fn area(&mut self) -> &'static str;
}

impl<T: ?Sized + Shape> Widened for T {
    fn area(&mut self) -> &'static str {
        "for any shape"
    }
}

fn of_any_shape(shape: &mut dyn Shape, mut boxed: Box<dyn Shape>) {
    println!("{}", shape.area());
    println!("{}", boxed.scale());
}

mod boxes {
    pub trait Weighed {
        fn area(&self) -> &'static str;
    }

    impl<T: ?Sized> Weighed for Box<T> {
        fn area(&self) -> &'static str {
            "for any box"
        }
    }

    pub fn run(boxed: Box<dyn super::Shape>) {
        use super::Shape;
        println!("{}", boxed.area());
    }
}

mod two_impls {
    use super::Shape;

    trait Kind {
        fn kind(&self) -> &'static str;
    }

    impl Kind for str {
        fn kind(&self) -> &'static str {
            "text"
        }
    }

    impl Kind for &str {
        fn kind(&self) -> &'static str {
            "a reference"
        }
    }

    trait Shown {
        fn show(&self) -> &'static str;
    }

    impl<T: ?Sized + Kind> Shown for T {
        fn show(&self) -> &'static str {
            self.kind()
        }
    }

    trait Loud {
        fn loud(&self) -> &'static str;
    }

    impl<T: ?Sized + Shape> Loud for T {
        fn loud(&self) -> &'static str {
            "for any shape"
        }
    }

    impl Loud for &dyn Shape {
        fn loud(&self) -> &'static str {
            "for the reference"
        }
    }

    pub fn run(shape: &dyn Shape) {
        println!("{} {}", "text".show(), (&"text").show());
        println!("{} {}", shape.loud(), (&shape).loud());
    }
}

mod slices {
    trait Marked {}

    impl Marked for [u8] {}

    trait Turned {
        fn reverse(&self);
    }

    impl<T: ?Sized + Marked> Turned for T {
        fn reverse(&self) {
            println!("for any marked");
        }
    }

    pub fn run() {
        let (mut bytes, mut numbers) = (vec![1u8, 2], [1i32, 2]);
        bytes[..].reverse();
        [1u8, 2].reverse();
        numbers.reverse();
        println!("{bytes:?} {numbers:?}");
    }
}

/// The library has no such impls for these types.
mod lacking {
    use super::{Deref, Index, RangeFull};

    trait Short {
        fn trim(&self) -> &'static str;
    }

    impl<T: Deref> Short for T {
        fn trim(&self) -> &'static str {
            "for any pointer"
        }
    }

    trait Whole {
        fn first(&self) -> Option<&u8>;
    }

    impl<T: Index<RangeFull>> Whole for T {
        fn first(&self) -> Option<&u8> {
            None
        }
    }

    pub fn run() {
        println!("{}", String::from(" text ").trim());
        println!("{:?}", vec![1u8].first());
    }
}

/// `str` has this method in Rust.
mod own_method {
    trait Letters {
        fn make_ascii_lowercase(&self) {
            println!("the trait's");
        }
    }

    impl Letters for &str {}

    pub fn run(mut text: Box<str>) {
        text.make_ascii_lowercase();
        println!("{text}");
    }
}

fn main() {
    of_any_shape(&mut Square, Box::new(Square));
    boxes::run(Box::new(Square));
    two_impls::run(&Square);
    slices::run();
    lacking::run();
    own_method::run("TEXT".into());
}
