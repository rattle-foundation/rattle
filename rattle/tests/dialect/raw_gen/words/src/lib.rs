// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A dependency's rules keep the two spellings apart as well.

#[macro_export]
macro_rules! word {
    (gen) => { "word" };
    (r#gen) => { "raw word" };
    ($($t:tt)*) => { "other" };
}
