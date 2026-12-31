// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The format macros and `thread_local!`, beside a trait whose functions have the names that they call.

use std::cell::Cell;
use std::fmt::Write;

trait Animal {
    fn new(name: &str) -> Self;
    fn begin(&self) {}
    fn display(&self) -> String;
    fn debug(&self) -> String {
        format!("{:?}", self.display())
    }
    fn width(&self) -> usize;
    fn precision(&self) -> usize {
        2
    }
    fn flags(&self) -> u8 {
        0
    }
    fn align(&self) {}
    fn octal(&self) {}
    fn lower_hex(&self) {}
    fn pointer(&self) {}
}

struct Sheep {
    name: String,
}

impl Animal for Sheep {
    fn new(name: &str) -> Sheep {
        Sheep {
            name: name.to_string(),
        }
    }
    fn display(&self) -> String {
        format!("{} says {}", self.name, "baa")
    }
    fn width(&self) -> usize {
        self.name.len()
    }
}

thread_local! {
    static COUNT: Cell<u8> = Cell::new(1);
}

fn show(text: std::fmt::Arguments) {
    println!("<{text}>");
}

pub fn run() {
    let dolly: Sheep = Animal::new("Dolly");
    println!("{} {}", dolly.display(), dolly.debug());
    println!(
        "{:>w$} {:<8.2}| {:#x} {:o}",
        dolly.name,
        1.23456,
        255,
        8,
        w = dolly.width() + 3
    );
    let mut out = String::new();
    write!(out, "{:^9}", dolly.name).unwrap();
    writeln!(out, "{:?}", Some(dolly.precision())).unwrap();
    print!("{out}");
    show(format_args!("{} {:?}", 1, "a"));
    COUNT.set(COUNT.get() + 1);
    assert_eq!(COUNT.get(), 2, "the count is {}", COUNT.get());
}
