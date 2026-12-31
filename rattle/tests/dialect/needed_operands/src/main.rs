// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A comparison waits if an operand's type is open, and is settled when the code can't go on without that type.

mod both_open;
mod needed;

fn main() {
    needed::run();
    both_open::run();
}
