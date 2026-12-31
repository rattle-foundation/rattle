// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A name with a NUL panics where the thread is asked for, and the thread never runs.

use std::thread::Builder;

fn main() {
    let started = Builder::new().name(String::from("a\0b")).spawn(|| println!("ran"));
    println!("started: {}", started.is_ok());
}
