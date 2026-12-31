// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The library's `File` has a method `close`, which Rust's lacks. This `File` is the program's own.

struct File;

struct Door;

trait Latch {
    fn close(&self);
}

impl Latch for Door {
    fn close(&self) {}
}

fn main() {
    Door.close();
    File.close();
}
