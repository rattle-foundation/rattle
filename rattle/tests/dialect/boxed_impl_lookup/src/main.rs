// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A call on a `Box<str>` and its like reaches the impl for what it points to through an impl for the pointer
//! that only passes the call on.

use std::rc::Rc;
use std::sync::Arc;

trait Own {
    fn own(&self) -> u32;

    fn less(&self, left: u32, right: u32) -> u32;

    fn by_path(&self, by: u32) -> u32;

    fn by_trait(&self, by: u32) -> u32;

    fn coerced(&self) -> u32;

    fn returned(&self) -> u32;

    fn say(&self);
}

impl Own for str {
    fn own(&self) -> u32 {
        self.len() as u32
    }

    fn less(&self, left: u32, right: u32) -> u32 {
        left - right
    }

    fn by_path(&self, by: u32) -> u32 {
        by + 1
    }

    fn by_trait(&self, by: u32) -> u32 {
        by + 2
    }

    fn coerced(&self) -> u32 {
        3
    }

    fn returned(&self) -> u32 {
        4
    }

    fn say(&self) {
        println!("str {self}");
    }
}

impl Own for [u8] {
    fn own(&self) -> u32 {
        self.len() as u32 + 100
    }

    fn less(&self, left: u32, right: u32) -> u32 {
        left - right + 100
    }

    fn by_path(&self, by: u32) -> u32 {
        by + 101
    }

    fn by_trait(&self, by: u32) -> u32 {
        by + 102
    }

    fn coerced(&self) -> u32 {
        103
    }

    fn returned(&self) -> u32 {
        104
    }

    fn say(&self) {
        println!("bytes {}", self.len());
    }
}

macro_rules! passes_on {
    ($($pointer:ident)*) => {$(
        impl<T: ?Sized + Own> Own for $pointer<T> {
            fn own(&self) -> u32 {
                (**self).own()
            }

            fn less(&self, left: u32, right: u32) -> u32 {
                (**self).less(left, right)
            }

            fn by_path(&self, by: u32) -> u32 {
                T::by_path(&**self, by)
            }

            fn by_trait(&self, by: u32) -> u32 {
                Own::by_trait(&**self, by)
            }

            fn coerced(&self) -> u32 {
                T::coerced(self)
            }

            fn returned(&self) -> u32 {
                return (**self).returned();
            }

            fn say(&self) {
                (**self).say();
            }
        }
    )*};
}

passes_on!(Box Rc Arc);

macro_rules! show {
    ($value:expr) => {{
        let value = $value;
        println!(
            "{} {} {} {} {} {}",
            value.own(),
            value.less(9, 2),
            value.by_path(1),
            value.by_trait(1),
            value.coerced(),
            value.returned(),
        );
        value.say();
    }};
}

/// A method that calls one of a supertrait, where the pointer's impls of both traits pass each call on.
mod inherited {
    pub trait Base {
        fn base(&self) -> u32;
    }

    pub trait Over: Base {
        fn over(&self) -> u32;
    }

    impl Base for str {
        fn base(&self) -> u32 {
            self.len() as u32
        }
    }

    impl Over for str {
        fn over(&self) -> u32 {
            self.base() + 110
        }
    }

    impl<T: ?Sized + Base> Base for Box<T> {
        fn base(&self) -> u32 {
            (**self).base()
        }
    }

    impl<T: ?Sized + Over> Over for Box<T> {
        fn over(&self) -> u32 {
            (**self).over()
        }
    }

    pub fn call(text: Box<str>) -> u32 {
        text.over()
    }
}

fn main() {
    show!(Box::<str>::from("a"));
    show!(Box::<[u8]>::from(vec![1u8, 2]));
    show!(Rc::<str>::from("abc"));
    show!(Arc::<str>::from("abcd"));
    show!(Arc::<[u8]>::from(vec![1u8, 2, 3]));
    let text: Box<str> = "abcde".into();
    println!("{}", (*text).own());
    println!("{}", inherited::call("ab".into()));
}
