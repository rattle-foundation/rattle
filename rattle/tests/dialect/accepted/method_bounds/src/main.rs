// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use std::borrow::Cow;
use std::cell::Cell;
use std::fmt::Display;
use std::marker::PhantomPinned;
use std::net::{Ipv4Addr, Ipv6Addr};
use std::ops::{Deref, DerefMut, Range};
use std::rc::Rc;
use std::sync::atomic::AtomicUsize;

trait First {
    fn go(&self) -> u8;
}

impl<I: Iterator> First for I {
    fn go(&self) -> u8 {
        1
    }
}

trait Marked {}

impl Marked for Range<u8> {}

trait MarkedFirst {
    fn marked(&self) -> u8;
}

impl<I: Iterator + Marked> MarkedFirst for I {
    fn marked(&self) -> u8 {
        1
    }
}

trait Second {
    fn go(&mut self) -> u8;
    fn marked(&mut self) -> u8;
}

impl<T> Second for Range<T> {
    fn go(&mut self) -> u8 {
        2
    }

    fn marked(&mut self) -> u8 {
        2
    }
}

struct Local;

fn ranges() {
    assert!((0u8..2).go() == 1);
    assert!((0u8..2).marked() == 1);
    assert!((Local..Local).go() == 2);
    assert!((0f32..1f32).go() == 2);

    // Both IP ranges are iterators. Only an explicit choice or the extra bound picks Second.
    let mut range = Ipv4Addr::LOCALHOST..Ipv4Addr::BROADCAST;
    assert!(range.go() == 1);
    assert!(Second::go(&mut range) == 2);
    assert!(range.marked() == 2);
    assert!((Ipv6Addr::UNSPECIFIED..Ipv6Addr::LOCALHOST).go() == 1);
}

fn ipv4() {
    let start = Ipv4Addr::new(10, 0, 255, 254);
    let end = Ipv4Addr::new(10, 1, 0, 2);
    assert!((start..end).nth(2) == Some(Ipv4Addr::new(10, 1, 0, 0)));
    assert!((start..end).nth_back(2) == Some(Ipv4Addr::new(10, 0, 255, 255)));
    assert!((end..start).next().is_none());
    assert!((start..).nth(4) == Some(end));

    let mut all = Ipv4Addr::UNSPECIFIED..=Ipv4Addr::BROADCAST;
    assert!(all.nth(u32::MAX as usize) == Some(Ipv4Addr::BROADCAST));
    assert!(all.next_back().is_none());
}

fn ipv6() {
    // Carry into the high half, and borrow from it on the way back.
    let before = Ipv6Addr::from_bits(u64::MAX as u128);
    let after = Ipv6Addr::from_bits(1u128 << 64);
    let mut pair = before..=after;
    assert!(pair.next() == Some(before));
    assert!(pair.next() == Some(after));
    assert!(pair.next_back().is_none());
    assert!((before..after).next_back() == Some(before));
    assert!((before..).nth(1) == Some(after));
    assert!((before..=after).nth_back(1) == Some(before));
    assert!((before..=after).nth(usize::MAX).is_none());

    let last = Ipv6Addr::from_bits(u128::MAX);
    let mut all = Ipv6Addr::UNSPECIFIED..=last;
    assert!(all.size_hint() == (usize::MAX, None));
    assert!(all.next() == Some(Ipv6Addr::UNSPECIFIED));
    assert!(all.next_back() == Some(last));
}

// A failed bound must let lookup continue from &self to &mut self.
macro_rules! detect {
    ($method:ident, $bound:path, $bounded:ident, $fallback:ident) => {
        trait $bounded {
            fn $method(&self) -> bool {
                true
            }
        }
        impl<T: $bound> $bounded for T {}

        trait $fallback {
            fn $method(&mut self) -> bool {
                false
            }
        }
    };
}

detect!(has_send, Send, HasSend, LacksSend);
detect!(has_sync, Sync, HasSync, LacksSync);
detect!(has_unpin, Unpin, HasUnpin, LacksUnpin);
detect!(has_copy, Copy, HasCopy, LacksCopy);
detect!(points_to_byte, Deref<Target = u8>, Byte, NotByte);
detect!(mutable, DerefMut, Mutable, Shared);
detect!(points_to_flag, Deref<Target = bool>, Flag, NotFlag);

impl<T> LacksSend for Rc<T> {}
impl<T> LacksSync for Cell<T> {}
impl LacksUnpin for PhantomPinned {}
impl LacksCopy for AtomicUsize {}
impl NotByte for String {}
impl NotByte for Vec<u8> {}
impl NotFlag for String {}
impl NotFlag for Vec<u8> {}
impl Shared for Cow<'_, str> {}

fn bounds() {
    assert!(0u8.has_send() && !Rc::new(0u8).has_send());
    assert!(0u8.has_sync() && !Cell::new(0u8).has_sync());
    assert!(0u8.has_unpin() && !PhantomPinned.has_unpin());
    assert!(0u8.has_copy() && !AtomicUsize::new(0).has_copy());

    // Neither str nor [u8] can be the requested u8.
    assert!(Rc::new(0u8).points_to_byte());
    assert!(!String::new().points_to_byte() && !Vec::<u8>::new().points_to_byte());

    assert!(Rc::new(true).points_to_flag());
    assert!(!String::new().points_to_flag() && !Vec::<u8>::new().points_to_flag());

    // A borrowed Cow can be read as text, not dereferenced mutably.
    let mut word: Cow<'_, str> = Cow::Borrowed("text");
    assert!(&*word == "text" && !word.mutable());
    assert!(Box::new(3u8).mutable());
}

trait ByDisplay {
    fn show(&self) -> u8 {
        1
    }

    fn show_slice(&self) -> u8 {
        1
    }
}

impl<T: Display> ByDisplay for T {}

trait Direct {
    fn show(&self) -> u8 {
        2
    }
}

impl<T> Direct for Option<T> {}
impl Direct for Vec<u8> {}

trait OnSlice {
    fn show_slice(&self) -> u8;
}

impl OnSlice for [u8] {
    fn show_slice(&self) -> u8 {
        2
    }
}

fn display() {
    // A missing Display makes neither a tie at &self nor a match before dereferencing.
    let bytes = Vec::<u8>::new();
    assert!(3u8.show() == 1 && 3u8.show_slice() == 1);
    assert!(Some(3u8).show() == 2);
    assert!(bytes.show() == 2);
    assert!(bytes.show_slice() == 2);
}

fn main() {
    ranges();
    ipv4();
    ipv6();
    bounds();
    display();
}
