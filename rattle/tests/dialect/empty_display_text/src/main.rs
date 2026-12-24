// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A `Display` impl that writes an empty text reaches the writer, which may fail on it. One that writes nothing
//! doesn't, and neither does a hole with no `Display` impl behind it. A nested `format_args!("")` is a text too.

use std::fmt::{self, Debug, Display, Write};

/// Fails on an empty text.
struct Strict;

impl Write for Strict {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        println!("write {:?}", s);
        if s.is_empty() { Err(fmt::Error) } else { Ok(()) }
    }
}

/// Only counts the calls.
struct Count;

impl Write for Count {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        println!("call {:?}", s);
        Ok(())
    }
}

struct Nothing;
struct Blank;
struct Text;

impl Display for Nothing {
    fn fmt(&self, _f: &mut fmt::Formatter) -> fmt::Result {
        Ok(())
    }
}

impl Display for Blank {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("")
    }
}

impl Display for Text {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("ab")
    }
}

impl Debug for Blank {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("")
    }
}

fn main() {
    println!("{:?}", write!(Strict, "{}", Blank));
    println!("{:?}", write!(Strict, "{}", Nothing));
    println!("{:?}", write!(Count, "{}", Blank));
    println!("{:?}", write!(Count, "{}", Nothing));
    println!("{:?}", write!(Count, "{:>3}", Blank));
    println!("{:?}", write!(Count, "{:?}", Blank));
    println!("{:?}", write!(Count, "a{}b", Blank));
    println!("{:?}", write!(Count, "a{}b", Nothing));
    println!("{:?}", write!(Count, "{}", Text));
    println!("{:?}", write!(Count, "{}", ""));
    println!("{:?}", write!(Count, "{}", String::new()));
    println!("{:?}", write!(Count, "{}", format_args!("")));
    println!("{:?}", write!(Strict, "{}", format_args!("")));
}
