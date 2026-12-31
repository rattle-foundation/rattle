// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Traits with functions that our library's types have of their own, and Rust's don't.

mod beside;
mod by_reference;
mod derefs;
mod library_traits;
mod own_impls;

use std::collections::{BTreeMap, HashMap};
use std::sync::Mutex;

trait Bounded {
    fn try_push(&mut self, value: i32) -> Result<(), i32>;

    fn try_insert(&mut self, index: usize, value: i32) -> bool;

    fn zeroed(length: usize) -> Self;
}

impl Bounded for Vec<i32> {
    fn try_push(&mut self, value: i32) -> Result<(), i32> {
        if self.len() < 2 {
            self.push(value);
            Ok(())
        } else {
            Err(value)
        }
    }

    fn try_insert(&mut self, index: usize, value: i32) -> bool {
        index == 0 && self.try_push(value).is_ok()
    }

    fn zeroed(length: usize) -> Self {
        vec![-1; length]
    }
}

trait Entries {
    fn try_put(&mut self, key: u8, value: u8) -> &'static str;

    fn destroy_empty(self) -> usize;
}

impl Entries for BTreeMap<u8, u8> {
    fn try_put(&mut self, key: u8, value: u8) -> &'static str {
        match self.insert(key, value) {
            Some(_) => "replaced",
            None => "new",
        }
    }

    fn destroy_empty(self) -> usize {
        self.len()
    }
}

impl Entries for HashMap<u8, u8> {
    fn try_put(&mut self, _: u8, _: u8) -> &'static str {
        "never"
    }

    fn destroy_empty(self) -> usize {
        100 + self.len()
    }
}

/// `len` is Rust's own, so it still comes first.
trait Lengths {
    fn len(&self) -> usize;
}

impl Lengths for Vec<i32> {
    fn len(&self) -> usize {
        1000
    }
}

mod elsewhere {
    pub trait Leveled {
        fn with_level(self) -> &'static str;
    }

    impl Leveled for super::Mutex<u8> {
        fn with_level(self) -> &'static str {
            "own level"
        }
    }

    pub trait Rounded {
        fn exp_nearest(self) -> &'static str;
    }

    impl Rounded for f64 {
        fn exp_nearest(self) -> &'static str {
            "own exp"
        }
    }
}

fn main() {
    let mut numbers = vec![1];
    println!("{:?}", numbers.try_push(5));
    println!("{:?} {numbers:?}", numbers.try_push(6));
    println!("{} {}", numbers.try_insert(0, 7), numbers.len());
    println!("{:?}", Vec::<i32>::zeroed(2));
    println!("{:?}", Vec::try_push(&mut numbers, 8));
    println!("{:?}", <Vec<i32>>::try_push(&mut numbers, 9));

    let mut map = BTreeMap::from([(1, 2)]);
    println!("{} {}", map.try_put(1, 3), map.try_put(2, 3));
    println!("{}", map.destroy_empty());
    println!("{}", HashMap::from([(1u8, 2u8)]).destroy_empty());

    {
        use elsewhere::{Leveled, Rounded};
        println!("{} {}", Mutex::new(3u8).with_level(), 1.0f64.exp_nearest());
    }

    beside::run();
    derefs::run();
    own_impls::run();
    by_reference::run();
    library_traits::run();
}
