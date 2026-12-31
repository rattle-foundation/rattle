// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// `deref` and `deref_mut` by name, on types whose target is text, a slice or a path.

use std::borrow::Cow;
use std::ops::{Deref, DerefMut};
use std::path::PathBuf;
use std::rc::Rc;

struct Name(String);

impl Deref for Name {
    type Target = str;

    fn deref(&self) -> &str {
        &self.0
    }
}

impl Name {
    // Without the call it would call itself.
    fn len(&self) -> usize {
        self.deref().len()
    }

    fn is_empty(&self) -> bool {
        self.deref().is_empty()
    }
}

struct Row<T>(Vec<T>);

impl<T> Deref for Row<T> {
    type Target = [T];

    fn deref(&self) -> &[T] {
        &self.0
    }
}

impl<T> DerefMut for Row<T> {
    fn deref_mut(&mut self) -> &mut [T] {
        &mut self.0
    }
}

impl<T: Copy + Ord> Row<T> {
    fn first(&self) -> Option<T> {
        self.deref().first().copied()
    }

    fn sort(&mut self) {
        self.deref_mut().sort();
        self.0.dedup();
    }
}

mod by_glob {
    use std::ops::*;

    pub fn shout(name: &super::Name) -> String {
        name.deref().to_uppercase()
    }
}

mod own_trait {
    pub trait Peel {
        fn deref(&self) -> &'static str;
    }

    impl Peel for super::Name {
        fn deref(&self) -> &'static str {
            "peeled"
        }
    }

    // `Deref` isn't in scope here.
    pub fn peel(name: &super::Name) -> &'static str {
        name.deref()
    }
}

fn own_types() {
    let name = Name("Ada".to_string());
    println!("{} {} {}", name.len(), name.is_empty(), name.deref());
    let borrowed = &name;
    println!("{} {}", borrowed.deref(), Name::deref(borrowed).len());
    println!("{} {}", by_glob::shout(borrowed), own_trait::peel(borrowed));
    let boxed = Box::new(name);
    println!("{} {}", boxed.deref().len(), boxed.deref().deref());

    let mut row = Row(vec![3, 1, 2, 3]);
    row.sort();
    println!("{:?} {:?} {}", row.first(), row.deref(), row.deref().len());
    row.deref_mut()[0] = 7;
    println!("{:?}", row.deref().iter().rev().collect::<Vec<_>>());

    let names = [Name("a".to_string()), Name("bc".to_string())];
    let texts: Vec<&str> = names.iter().map(|it| it.deref()).collect();
    println!("{texts:?} {:?}", names.iter().map(Name::deref).map(str::len).max());
}

fn library_types() {
    let text = String::from("text");
    println!("{} {}", text.deref(), (&text).deref().len());
    let mut list = vec![2, 1];
    list.deref_mut().reverse();
    println!("{:?} {:?}", list.deref(), list.deref().first());
    let (shared, boxed): (Rc<str>, Box<[u8]>) = (Rc::from("shared"), Box::from([1, 2]));
    println!("{} {:?}", shared.deref(), boxed.deref());
    let (cow, path) = (Cow::Borrowed("cow"), PathBuf::from("/a/b"));
    println!("{} {:?}", cow.deref(), path.deref().file_name());
    let inner = Some(String::from("inner"));
    println!("{:?} {:?}", inner.as_ref().map(|it| it.deref()), inner.as_deref());
}

fn main() {
    own_types();
    library_types();
}
