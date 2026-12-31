// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Futures that hold a generic one, whose argument is a function passed for an `Fn`, `FnMut` or
//! `FnOnce` bound. Each future's type names an impl of that argument.

async fn shared<F: Fn()>(f: F) -> u32 {
    let _ = f;
    1
}

async fn unique<F: FnMut()>(f: F) -> u32 {
    let _ = f;
    1
}

async fn once<F: FnOnce()>(f: F) -> u32 {
    let _ = f;
    1
}

pub fn one() {}

pub async fn item_as_fn(x: u32) -> u32 {
    x + shared(one).await
}

pub async fn item_as_fn_mut(x: u32) -> u32 {
    x + unique(one).await
}

pub async fn item_as_fn_once(x: u32) -> u32 {
    x + once(one).await
}

pub async fn closure_as_fn(x: u32) -> u32 {
    x + shared(|| {}).await
}
