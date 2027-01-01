// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// It has run on Linux and on a Mac. The Windows tests leave out what names only `x86_64-linux`.
#![targets("x86_64-linux")]

use std::env;
use std::ffi::{OsStr, OsString};

fn main() {
    let name = String::from("UNSET_NAME");
    println!("{:?} {:?}", env::var("UNSET_NAME"), env::var(&name));
    println!("{:?} {:?}", env::var(OsStr::new(&name)), env::var(OsString::from(&name)));
    println!("{:?}", env::var(name));
}
