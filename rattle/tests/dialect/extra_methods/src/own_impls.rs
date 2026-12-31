// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A trait is in scope in its own impls, with no `use`.

mod of_a_struct {
    mod ext {
        pub trait Ext {
            fn go(&mut self) -> String;
            fn try_push(&mut self, value: i32) -> String;
        }
    }
    mod user {
        impl super::ext::Ext for Vec<i32> {
            fn go(&mut self) -> String {
                let a = self.try_push(5);
                let b = Vec::try_push(self, 6);
                let c = Self::try_push(self, 7);
                let d = (|| self.try_push(8))();
                fn inner(v: &mut Vec<i32>) -> String {
                    format!("{:?}", v.try_push(9))
                }
                format!("{a:?} {b:?} {c:?} {d:?} {}", inner(self))
            }
            fn try_push(&mut self, value: i32) -> String {
                format!("mine {value}")
            }
        }
    }
    pub fn run() {
        let mut v = vec![1];
        println!("{}", ext::Ext::go(&mut v));
        println!("{v:?}");
    }
}

pub fn run() {
    of_a_struct::run();
}
