// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! The system gets a thread's name, as with Rust: on Linux its first 15 bytes, even where that cuts a character.

use std::thread::{self, Builder};

fn system() -> Vec<u8> {
    std::fs::read("/proc/thread-self/comm").unwrap()
}

fn show() {
    println!("{:?} {:?}", String::from_utf8_lossy(&system()), thread::current().name());
}

fn main() {
    for name in ["short", "fifteen letters", "more than fifteen letters", "äääääääää", ""] {
        Builder::new().name(String::from(name)).spawn(show).unwrap().join().unwrap();
    }
    thread::scope(|scope| {
        Builder::new().name(String::from("scoped")).spawn_scoped(scope, show).unwrap();
    });
    let parent = system();
    let same = thread::spawn(move || system() == parent).join().unwrap();
    println!("unnamed: {same}");
}
