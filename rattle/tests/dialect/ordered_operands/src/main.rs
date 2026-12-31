// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! An order's left side gives the right side its type, so a call there coerces its arguments and not its result.

use std::cmp::{Ordering, max};
use std::ops::Deref;

struct Reversed(u8, &'static str);

impl Deref for Reversed {
    type Target = u8;

    fn deref(&self) -> &u8 {
        print!("deref {}, ", self.1);
        &self.0
    }
}

impl PartialEq for Reversed {
    fn eq(&self, other: &Reversed) -> bool {
        self.0 == other.0
    }
}

impl Eq for Reversed {}

impl PartialOrd for Reversed {
    fn partial_cmp(&self, other: &Reversed) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for Reversed {
    fn cmp(&self, other: &Reversed) -> Ordering {
        print!("reversed, ");
        other.0.cmp(&self.0)
    }
}

trait Kind {
    fn kind(&self) -> &'static str;
}

macro_rules! kinds {
    ($($ty:ty),*) => {
        $(
            impl Kind for $ty {
                fn kind(&self) -> &'static str {
                    stringify!($ty)
                }
            }
        )*
    };
}

kinds!(u8, String, [u8; 2], Box<u8>, Reversed);

fn shown<T: Kind + ?Sized>(value: &T) -> &T {
    print!("{}, ", value.kind());
    value
}

/// It equals another type too, but has one order.
struct Meters(u8);

impl PartialEq for Meters {
    fn eq(&self, other: &Meters) -> bool {
        self.0 == other.0
    }
}

impl PartialEq<u8> for Meters {
    fn eq(&self, other: &u8) -> bool {
        self.0 == *other
    }
}

impl PartialOrd for Meters {
    fn partial_cmp(&self, other: &Meters) -> Option<Ordering> {
        self.0.partial_cmp(&other.0)
    }
}

/// It has two orders, so its left side decides nothing.
struct Mixed(u8);

impl PartialEq for Mixed {
    fn eq(&self, _: &Mixed) -> bool {
        false
    }
}

impl PartialEq<Meters> for Mixed {
    fn eq(&self, _: &Meters) -> bool {
        false
    }
}

impl PartialOrd for Mixed {
    fn partial_cmp(&self, _: &Mixed) -> Option<Ordering> {
        Some(Ordering::Less)
    }
}

impl PartialOrd<Meters> for Mixed {
    fn partial_cmp(&self, other: &Meters) -> Option<Ordering> {
        self.0.partial_cmp(&other.0)
    }
}

fn main() {
    let (small, large) = (Reversed(3, "small"), Reversed(9, "large"));
    println!("{}", &5u8 < max(&small, &large));
    println!("{}", &5u8 >= max(&small, &large));
    println!("{}", &5u8 < { max(&small, &large) });
    println!("{}", &&5u8 < &shown(&small));
    println!("{}", [&5u8] < [shown(&small)]);
    println!("{}", (&5u8, 1) < (shown(&small), 2));
    println!("{}", Some(&5u8) < Some(shown(&small)));

    let (text, pair, boxed) = (String::from("x"), [1u8, 2], Box::new(5u8));
    println!("{}", &pair < shown(&pair));
    println!("{}", &text < shown(&text));
    println!("{}", &5u8 < shown(&boxed));

    println!("{}", Meters(1) < shown_as(Meters(2)));
    println!("{}", Mixed(1) < Meters(0));
    println!("{}", Mixed(1) < Mixed(0));
    println!("{}", &Mixed(1) < &Meters(0));
    println!("{}", 300u16 < 5u8.into());
}

fn shown_as<T>(value: T) -> T {
    value
}
