// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A value with two `AsRef` impls, and a call to `cmp` that only the other side's type decides. Rust takes the impl
//! for `[u8]` and prints `Greater`. Here nothing may pick the impl for `str` and compare the wrong bytes, so the
//! compiler refuses the call and names the cause.

struct W;

impl AsRef<[u8]> for W {
    fn as_ref(&self) -> &[u8] {
        b"a"
    }
}

impl AsRef<str> for W {
    fn as_ref(&self) -> &str {
        "z"
    }
}

fn main() {
    let s: &[u8] = b"m";
    let w = W;
    println!("{:?}", s.cmp(w.as_ref()));
}
