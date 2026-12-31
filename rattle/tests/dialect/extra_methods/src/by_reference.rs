// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Impls for a reference to a slice or to text, and for a `dyn`.

mod changed_slice {
    trait M {
        fn trim_prefix(self, x: &[u8]) -> &'static [u8];
    }
    impl M for &mut [u8] {
        fn trim_prefix(self, _: &[u8]) -> &'static [u8] {
            b"mine"
        }
    }
    trait N {
        fn trim_suffix(&self) -> usize;
    }
    impl<const K: usize> N for [u8; K] {
        fn trim_suffix(&self) -> usize {
            K
        }
    }
    pub fn run() {
        let mut v = vec![1u8, 2];
        println!("{:?}", v.trim_prefix(&[1]));
        let mut a = [1u8, 2, 3];
        println!("{:?} {}", a.trim_prefix(&[1]), a.trim_suffix());
    }
}

mod system_text {
    use std::{
        ffi::{OsStr, OsString},
        ops::Deref,
    };
    trait Ext {
        fn into_vec(self) -> &'static str;
        fn as_bytes(self) -> &'static str;
    }
    impl Ext for &OsStr {
        fn into_vec(self) -> &'static str {
            "mine"
        }
        fn as_bytes(self) -> &'static str {
            "mine"
        }
    }
    struct W(OsString);
    impl Deref for W {
        type Target = OsString;
        fn deref(&self) -> &OsString {
            &self.0
        }
    }
    pub fn run() {
        println!(
            "{:?} {:?}",
            OsStr::new("a").into_vec(),
            OsStr::new("a").as_bytes()
        );
        println!("{:?}", OsString::from("a").as_bytes());
        println!("{:?}", W(OsString::from("a")).as_bytes());
        println!("{:?}", OsString::from("a").into_vec());
    }
}

mod slice_of_vec {
    trait Ext {
        fn pop_front(self) -> String;
        fn try_push(self, x: u8) -> Result<(), u8>;
    }
    impl Ext for &[u8] {
        fn pop_front(self) -> String {
            "mine".into()
        }
        fn try_push(self, x: u8) -> Result<(), u8> {
            Err(x)
        }
    }
    trait Text {
        fn try_push(self, c: char) -> Result<(), String>;
        fn make_ascii_lowercase(self) -> String;
    }
    impl Text for &str {
        fn try_push(self, c: char) -> Result<(), String> {
            Err(format!("{self}{c}"))
        }
        fn make_ascii_lowercase(self) -> String {
            "mine".into()
        }
    }
    trait Mut {
        fn try_insert(self, at: usize, x: u8) -> Result<(), u8>;
    }
    impl Mut for &mut [u8] {
        fn try_insert(self, at: usize, x: u8) -> Result<(), u8> {
            self[at] = x;
            Err(x)
        }
    }
    pub fn run() {
        let mut v = vec![1u8, 2];
        println!("{} {:?}", v.pop_front(), v.try_push(3));
        println!("{:?}", v.try_insert(0, 9));
        let mut s = String::from("aB");
        println!("{:?}", s.try_push('c'));
        println!("{:?}", s.make_ascii_lowercase());
        println!("{v:?} {s}");
    }
}

mod slice_by_path {
    use std::{ops::Deref, rc::Rc};
    trait Ext {
        fn remove_last(self) -> usize;
    }
    impl<T> Ext for &[T] {
        fn remove_last(self) -> usize {
            100 + self.len()
        }
    }
    struct W(Vec<u8>);
    impl Deref for W {
        type Target = Vec<u8>;
        fn deref(&self) -> &Vec<u8> {
            &self.0
        }
    }
    fn g<T>(v: &Vec<T>) -> usize {
        v.remove_last()
    }
    pub fn run() {
        println!(
            "{} {} {}",
            Rc::new(vec![1]).remove_last(),
            Box::new(vec!["a"]).remove_last(),
            W(vec![1, 2]).remove_last()
        );
        println!("{} {}", g(&vec![1u8; 3]), vec![1u8].remove_last());
    }
}

mod of_any {
    use std::any::Any;
    trait Ext {
        fn from_ref(&self) -> &'static str {
            "mine"
        }
    }
    impl<T: ?Sized> Ext for T {}
    pub fn run() {
        let a: &dyn Any = &1;
        println!("{}", a.from_ref());
    }
}

pub fn run() {
    changed_slice::run();
    system_text::run();
    slice_of_vec::run();
    slice_by_path::run();
    of_any::run();
}
