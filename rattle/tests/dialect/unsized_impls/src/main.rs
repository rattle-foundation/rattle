// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A dot finds a trait's method at text, at a slice or at a `dyn` by an impl for any `T: ?Sized`. Rust looks at `&self`
//! methods there before the type's own `&mut self` ones.

/// By `&self`, with a bound that text and slices meet.
mod before_its_own {
    use std::fmt::Debug;

    trait Shown {
        fn reverse(&self) -> String;
        fn make_ascii_uppercase(&self) -> String;
        fn fill(&self, times: usize) -> String;
    }

    impl<T: ?Sized + Debug> Shown for T {
        fn reverse(&self) -> String {
            format!("shown {self:?}")
        }

        fn make_ascii_uppercase(&self) -> String {
            format!("SHOWN {self:?}")
        }

        fn fill(&self, times: usize) -> String {
            format!("{self:?}").repeat(times)
        }
    }

    pub fn run() {
        let mut bytes = vec![b'a', b'b', b'c'];
        println!("{} {}", bytes[1..].reverse(), (*bytes).reverse());
        println!("{}", bytes.as_mut_slice()[..1].fill(2));
        let boxed: &mut Box<[u8]> = &mut Box::from([1, 2]);
        println!("{} {}", (**boxed).make_ascii_uppercase(), boxed[..].reverse());
        println!("{bytes:?} {boxed:?}");

        let mut text = String::from("One");
        println!("{} {}", text[1..].make_ascii_uppercase(), (*text).make_ascii_uppercase());
        text.push('!');
        println!("{text}");
    }
}

/// By `self`, for a reference to any type.
mod by_value {
    trait Taken: Sized {
        fn sort(self) -> usize;
    }

    impl<T: ?Sized> Taken for &T {
        fn sort(self) -> usize {
            77
        }
    }

    pub fn run() {
        let numbers = &mut vec![3u8, 1, 2];
        println!("{} {numbers:?}", numbers[..].sort());
    }
}

/// These bounds aren't met by the type, so its own method runs.
mod with_other_bounds {
    trait Other {
        fn reverse(&self) {
            println!("the trait's");
        }

        fn make_ascii_lowercase(&self) {
            println!("the trait's");
        }
    }

    trait Marked {}

    impl Marked for [i64] {}

    impl<T: ?Sized + Marked> Other for T {}

    trait Counted {
        fn sort(&self) {
            println!("the trait's");
        }
    }

    impl<T: ?Sized + Iterator> Counted for T {}

    pub fn run() {
        let mut numbers = vec![3i32, 1, 2];
        numbers[..].reverse();
        println!("{numbers:?}");
        numbers.sort();
        println!("{numbers:?}");
        let mut text = String::from("TWO");
        text.make_ascii_lowercase();
        println!("{text}");
    }
}

/// Impls for pointers that pass each call on.
mod passed_on {
    trait Shape {
        fn area(&self) -> f64;
        fn grow(&mut self);
    }

    struct Square(f64);

    impl Shape for Square {
        fn area(&self) -> f64 {
            self.0 * self.0
        }

        fn grow(&mut self) {
            self.0 += 1.0;
        }
    }

    impl<T: ?Sized + Shape> Shape for Box<T> {
        fn area(&self) -> f64 {
            (**self).area()
        }

        fn grow(&mut self) {
            (**self).grow()
        }
    }

    impl<T: ?Sized + Shape> Shape for &mut T {
        fn area(&self) -> f64 {
            (**self).area()
        }

        fn grow(&mut self) {
            (**self).grow()
        }
    }

    trait Loud {
        fn loud(&self) -> String;
    }

    impl Loud for str {
        fn loud(&self) -> String {
            format!("text {self}")
        }
    }

    impl Loud for [u8] {
        fn loud(&self) -> String {
            format!("{} bytes", self.len())
        }
    }

    impl<T: ?Sized + Loud> Loud for Box<T> {
        fn loud(&self) -> String {
            (**self).loud()
        }
    }

    impl<T: ?Sized + Loud> Loud for &T {
        fn loud(&self) -> String {
            (**self).loud()
        }
    }

    trait Named {
        fn name(&self) -> &'static str;
    }

    trait Pet: Named {}

    struct Dog;

    impl Named for Dog {
        fn name(&self) -> &'static str {
            "dog"
        }
    }

    impl Pet for Dog {}

    /// A `Pet` is `Named`, so this passes the call on too.
    impl<T: ?Sized + Pet> Named for Box<T> {
        fn name(&self) -> &'static str {
            (**self).name()
        }
    }

    pub fn run() {
        let mut shape: Box<dyn Shape> = Box::new(Square(1.0));
        shape.grow();
        println!("{}", shape.area());
        let mut shapes = vec![shape, Box::new(Square(2.0))];
        for shape in shapes.iter_mut() {
            shape.grow();
        }
        println!("{:?}", shapes.iter().map(|shape| shape.area()).collect::<Vec<_>>());

        let (text, bytes): (Box<str>, Box<[u8]>) = ("three".into(), [1, 2].into());
        println!("{} {}", text.loud(), bytes.loud());
        println!("{} {}", (&"four").loud(), String::from("five").loud());
        println!("{} {}", vec![1u8].loud(), (&&bytes[..]).loud());

        let pet: Box<dyn Pet> = Box::new(Dog);
        println!("{}", pet.name());
    }
}

/// Rust finds the library's method at the text or the slice, so these impls come too late for it, or don't fit.
mod found_first {
    use std::fmt::Debug;

    trait Worded {
        fn to_string(&self) -> String;
    }

    impl<T: ?Sized + Debug> Worded for &T {
        fn to_string(&self) -> String {
            format!("the trait's {self:?}")
        }
    }

    trait Listed: Sized {
        fn to_vec(self) -> Vec<u8>;
    }

    impl<T: ?Sized> Listed for &T {
        fn to_vec(self) -> Vec<u8> {
            vec![0]
        }
    }

    pub fn run() {
        let (text, bytes) = (String::from("six"), [7u8, 8]);
        println!("{} {}", text[1..].to_string(), "seven".to_string());
        println!("{:?} {:?}", bytes[..1].to_vec(), text.to_vec());
    }

    pub mod with_a_bound {
        use std::ops::Index;

        trait Indexed {
            fn to_string(&self) -> String;
        }

        impl<T: ?Sized + Index<usize>> Indexed for T {
            fn to_string(&self) -> String {
                "an index".to_string()
            }
        }

        pub fn run() {
            println!("{} {}", "nine".to_string(), vec![10].to_string());
        }
    }
}

/// A `&Path` and a `&OsStr` are references to what has no size too.
mod at_a_path {
    use std::ffi::OsStr;
    use std::fmt::Debug;
    use std::path::{Path, PathBuf};

    trait Quoted: Sized {
        fn quoted(self) -> String;
    }

    impl<T: ?Sized + Debug> Quoted for &T {
        fn quoted(self) -> String {
            format!("<{self:?}>")
        }
    }

    pub fn run() {
        println!("{} {}", Path::new("a/b").quoted(), OsStr::new("c").quoted());
        println!("{} {}", (*PathBuf::from("d")).quoted(), PathBuf::from("e").quoted());
        println!("{} {}", "f".quoted(), [1u8, 2][..].quoted());
    }
}

fn main() {
    before_its_own::run();
    by_value::run();
    with_other_bounds::run();
    passed_on::run();
    found_first::run();
    found_first::with_a_bound::run();
    at_a_path::run();
}
