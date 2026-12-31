// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A raw string where an attribute or an `extern` takes a name, as rustc reads it.

#[path = r"moved.rs"]
mod elsewhere;

type Op = extern r#"C"# fn(u8) -> u8;

#[unsafe(export_name = r"raw_names_double")]
extern r"C" fn double(x: u8) -> u8 {
    x.wrapping_mul(2)
}

fn main() {
    let _op: Op = double;
    println!("{} {} {}", double(3), double(4), elsewhere::five());
}
