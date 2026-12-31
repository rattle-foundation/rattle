// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Drops each future, so its type check needs a header for all that the future's type names.

pub fn item_as_fn() {
    let _made = declares::item_as_fn(1);
}

pub fn item_as_fn_mut() {
    let _made = declares::item_as_fn_mut(1);
}

pub fn item_as_fn_once() {
    let _made = declares::item_as_fn_once(1);
}

pub fn closure_as_fn() {
    let _made = declares::closure_as_fn(1);
}
