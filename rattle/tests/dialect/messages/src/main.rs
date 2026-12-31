// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Panics in the way that its argument names.

use std::cell::RefCell;
use std::collections::HashMap;

fn main() {
    let way = std::env::args().nth(1).unwrap();
    let mut bytes = vec![1u8, 0];
    let cell = RefCell::new(0u8);
    let _reader = cell.borrow();

    let value = match way.as_str() {
        "add" => bytes[0] + 255,
        "borrow" => *cell.borrow_mut(),
        "divide" => bytes[0] / bytes[1],
        "index" => bytes[2],
        "key" => HashMap::<u8, u8>::new()[&1],
        "radix" => u8::from_str_radix("1", bytes[0] as u32).unwrap_or(0),
        "range" => bytes[1..3][0],
        "remove" => bytes.remove(2),
        "sum" => [bytes[0], 255].iter().sum(),
        "unwrap" => way.parse().unwrap(),
        "wide_add" => (u128::MAX + u128::from(bytes[0])) as u8,
        "wide_assign" => {
            let mut wide = i128::from(bytes[1]);
            wide -= i128::MIN;
            wide as u8
        }
        "wide_divide" => (1 / u128::from(bytes[1])) as u8,
        "wide_multiply" => (i128::MAX * i128::from(bytes[0] + 1)) as u8,
        "wide_negate" => -(i128::MIN + i128::from(bytes[1])) as u8,
        "wide_precision" => {
            println!("{:.*}", 65_535 + bytes.len(), way);
            0
        }
        "wide_remainder" => (1 % i128::from(bytes[1])) as u8,
        "wide_shift" => (1u128 << (127 + bytes[0])) as u8,
        "wide_subtract" => (u128::from(bytes[1]) - u128::from(bytes[0])) as u8,
        "wide_width" => format!("{:1$}", 1, 65_535 + bytes.len()).len() as u8,
        "wide_written" => {
            let mut text = String::new();
            std::fmt::Write::write_fmt(&mut text, format_args!("{:>1$}", 1, usize::MAX)).unwrap();
            text.len() as u8
        }
        "within" => {
            bytes.copy_within(..=2, 0);
            0
        }
        "zero" => bytes.chunks_exact(0).len() as u8,
        _ => 0,
    };
    println!("{value}");
}
