// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Rust runs each of these methods of the impl for the pointer, which can't apply here. Each does something else
//! than to call the same method on what the pointer points to, so the call is refused.

use std::rc::Rc;
use std::sync::Arc;

trait Own {
    fn own(&self) -> u32;
}

impl Own for str {
    fn own(&self) -> u32 {
        1
    }
}

impl<T: ?Sized + Own> Own for Box<T> {
    fn own(&self) -> u32 {
        2
    }
}

impl<T: ?Sized + Own> Own for Rc<T> {
    fn own(&self) -> u32 {
        (**self).own() + 1
    }
}

impl<T: ?Sized + Own> Own for Arc<T> {
    fn own(&self) -> u32 {
        println!("an Arc");
        (**self).own()
    }
}

trait Less {
    fn less(&self, left: u32, right: u32) -> u32;
}

impl Less for str {
    fn less(&self, left: u32, right: u32) -> u32 {
        left - right
    }
}

impl<T: ?Sized + Less> Less for Box<T> {
    fn less(&self, left: u32, right: u32) -> u32 {
        (**self).less(right, left)
    }
}

trait Two {
    fn one(&self) -> u32;

    fn two(&self) -> u32;
}

impl Two for [u8] {
    fn one(&self) -> u32 {
        1
    }

    fn two(&self) -> u32 {
        2
    }
}

impl<T: ?Sized + Two> Two for Box<T> {
    fn one(&self) -> u32 {
        (**self).two()
    }

    fn two(&self) -> u32 {
        (**self).two()
    }
}

trait Twice {
    fn once(&self) -> u32;

    fn twice(&self) -> u32 {
        self.once() * 2
    }
}

impl Twice for str {
    fn once(&self) -> u32 {
        1
    }

    fn twice(&self) -> u32 {
        7
    }
}

impl<T: ?Sized + Twice> Twice for Box<T> {
    fn once(&self) -> u32 {
        (**self).once()
    }
}

fn boxed(text: Box<str>) -> u32 {
    text.own()
}

fn counted(text: Rc<str>) -> u32 {
    text.own()
}

fn shared(text: Arc<str>) -> u32 {
    text.own()
}

fn swapped(text: Box<str>) -> u32 {
    text.less(9, 2)
}

fn other_method(bytes: Box<[u8]>) -> u32 {
    bytes.one()
}

fn default_overridden(text: Box<str>) -> u32 {
    text.twice()
}

fn main() {}
