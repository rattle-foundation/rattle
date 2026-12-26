// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

macro_rules! marked {
    ($value:expr) => {
        dbg!($value)
    };
}

pub fn seen(text: &str) {
    marked!(text);
}
