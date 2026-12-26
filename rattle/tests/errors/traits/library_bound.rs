// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// Rust prints 1 twice. Missing library impls must not make either call print 2.
use std::net::Ipv4Addr;
use std::ops::{Deref, Range};

trait First {
    fn go(&self) -> u8;
}

impl<I: Iterator> First for I {
    fn go(&self) -> u8 {
        1
    }
}

trait Second {
    fn go(&mut self) -> u8;
}

impl Second for Range<Ipv4Addr> {
    fn go(&mut self) -> u8 {
        2
    }
}

trait Read {
    fn read_it(&self) -> u8;
}

impl<T: Deref> Read for T {
    fn read_it(&self) -> u8 {
        1
    }
}

trait Write {
    fn read_it(&mut self) -> u8;
}

impl Write for String {
    fn read_it(&mut self) -> u8 {
        2
    }
}

fn main() {
    let mut range = Ipv4Addr::LOCALHOST..Ipv4Addr::BROADCAST;
    println!("{}", range.go());
    let mut text = String::new();
    println!("{}", text.read_it());
}
