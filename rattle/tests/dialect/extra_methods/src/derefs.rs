// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The same for a function that Rust's library has only as unstable, or only on the type that this one derefs to.

use std::cell::OnceCell;
use std::fmt::{Arguments, Debug};
use std::io::Stdout;
use std::num::{ParseFloatError, TryFromIntError};
use std::pin::Pin;
use std::rc::Weak;
use std::time::{Duration, TryFromFloatSecsError};

trait Text {
    fn try_push_str(&mut self, text: &str) -> Result<(), u8>;
    fn make_ascii_lowercase(&mut self);
    fn make_ascii_uppercase(&mut self);
}
impl Text for String {
    fn try_push_str(&mut self, _: &str) -> Result<(), u8> {
        Err(1)
    }
    fn make_ascii_lowercase(&mut self) {
        self.push_str("-lower")
    }
    fn make_ascii_uppercase(&mut self) {
        self.push_str("-upper")
    }
}

trait Trim {
    fn trim_prefix(&self, prefix: &Self) -> &Self;
    fn trim_suffix(&self, suffix: &Self) -> &Self;
}
impl Trim for str {
    fn trim_prefix(&self, _: &str) -> &str {
        "the trait's prefix"
    }
    fn trim_suffix(&self, _: &str) -> &str {
        "the trait's suffix"
    }
}
impl Trim for [u8] {
    fn trim_prefix(&self, _: &[u8]) -> &[u8] {
        &[1, 1]
    }
    fn trim_suffix(&self, _: &[u8]) -> &[u8] {
        &[2, 2]
    }
}

trait List: Sized {
    fn push_within_capacity(&mut self, value: u8) -> Result<(), u8>;
    fn with_capacity_in(capacity: usize, place: u8) -> Self;
    fn new_in(place: u8) -> Self;
    fn allocator(&self) -> &str;
}
impl List for Vec<u8> {
    fn push_within_capacity(&mut self, value: u8) -> Result<(), u8> {
        Err(value)
    }
    fn with_capacity_in(_: usize, place: u8) -> Vec<u8> {
        vec![place]
    }
    fn new_in(place: u8) -> Vec<u8> {
        vec![place, place]
    }
    fn allocator(&self) -> &str {
        "the trait's allocator"
    }
}

trait Boxed: Sized {
    fn into_inner(it: Self) -> u8;
    fn new_in(value: u8, more: u8) -> Self;
    fn try_new_in(value: u8, more: u8) -> Option<Self>;
}
impl Boxed for Box<u8> {
    fn into_inner(it: Box<u8>) -> u8 {
        *it + 100
    }
    fn new_in(value: u8, more: u8) -> Box<u8> {
        Box::new(value + more)
    }
    fn try_new_in(_: u8, _: u8) -> Option<Box<u8>> {
        None
    }
}

trait Cells {
    fn get_or_insert(&self, value: u8) -> &u8;
    fn try_insert(&self, value: u8) -> Result<&u8, (&u8, u8)>;
}
impl Cells for OnceCell<u8> {
    fn get_or_insert(&self, _: u8) -> &u8 {
        &77
    }
    fn try_insert(&self, value: u8) -> Result<&u8, (&u8, u8)> {
        Err((&78, value))
    }
}

trait Problem {
    fn kind(&self) -> &str;
}
impl Problem for ParseFloatError {
    fn kind(&self) -> &str {
        "a float's"
    }
}
impl Problem for TryFromIntError {
    fn kind(&self) -> &str {
        "an integer's"
    }
}
trait Sign {
    fn is_negative(&self) -> bool;
}
impl Sign for TryFromFloatSecsError {
    fn is_negative(&self) -> bool {
        false
    }
}
trait Empty {
    fn was_empty(&self) -> bool;
}
impl Empty for std::char::ParseCharError {
    fn was_empty(&self) -> bool {
        false
    }
}

trait Raw: Sized {
    fn into_raw(it: Self) -> u8;
    fn from_raw(value: u8) -> Self;
}
impl Raw for Pin<Box<u8>> {
    fn into_raw(it: Pin<Box<u8>>) -> u8 {
        *it
    }
    fn from_raw(value: u8) -> Pin<Box<u8>> {
        Box::pin(value + 1)
    }
}
trait Fresh {
    fn new() -> u8;
}
impl Fresh for Weak<dyn Debug> {
    fn new() -> u8 {
        5
    }
}
trait Bytes: Sized {
    fn from_utf8_unchecked(bytes: &[u8]) -> Self;
}
impl Bytes for Box<str> {
    fn from_utf8_unchecked(bytes: &[u8]) -> Box<str> {
        format!("{} bytes", bytes.len()).into()
    }
}
trait Out {
    fn write_fmt(&mut self, text: Arguments) -> u8;
}
impl Out for Stdout {
    fn write_fmt(&mut self, text: Arguments) -> u8 {
        println!("not {text}");
        6
    }
}

pub fn run() {
    let mut s = String::from("aB");
    println!("{:?} {s}", s.try_push_str("x"));
    s.make_ascii_lowercase();
    s.make_ascii_uppercase();
    println!("{s}");
    println!("{} {}", "abc".trim_prefix("a"), "abc".trim_suffix("c"));
    println!("{} {}", s.trim_prefix("a"), str::trim_suffix("abc", "c"));
    let mut v = Vec::with_capacity(4);
    v.push(3);
    println!("{:?} {:?}", v.trim_prefix(&[3]), v[..].trim_suffix(&[3]));
    println!("{:?} {v:?} {}", v.push_within_capacity(4), v.allocator());
    println!(
        "{:?} {:?}",
        Vec::<u8>::with_capacity_in(1, 9),
        Vec::<u8>::new_in(8)
    );
    println!(
        "{} {}",
        Box::into_inner(Box::new(1u8)),
        Box::<u8>::new_in(1, 2)
    );
    println!("{:?}", Box::<u8>::try_new_in(1, 2));
    let cell = OnceCell::new();
    println!(
        "{} {:?} {:?}",
        cell.get_or_insert(1),
        cell.try_insert(2),
        cell.get()
    );
    println!(
        "{} {}",
        "x".parse::<f64>().unwrap_err().kind(),
        u8::try_from(300i32).unwrap_err().kind()
    );
    println!(
        "{} {}",
        Duration::try_from_secs_f64(-1.0).unwrap_err().is_negative(),
        "".parse::<char>().unwrap_err().was_empty()
    );
    println!(
        "{} {}",
        <Pin<Box<u8>>>::into_raw(Box::pin(4)),
        <Pin<Box<u8>>>::from_raw(4)
    );
    println!(
        "{} {}",
        <Weak<dyn Debug>>::new(),
        <Box<str>>::from_utf8_unchecked(b"abc")
    );
    println!("{}", std::io::stdout().write_fmt(format_args!("{}", 1)));
}
