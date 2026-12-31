// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The same in a file from which a build erases something.

#![allow(clippy::all)]

macro_rules! word {
    (gen) => { "word" };
    ($i:ident) => { "name" };
}

macro_rules! text {
    ($e:expr) => { stringify!($e) };
}

macro_rules! path_text {
    ($p:path) => { stringify!($p) };
}

macro_rules! words {
    ($($i:ident),*) => { [$(word!($i)),*] };
}

#[cfg(any())]
fn r#gen() -> &'static str {
    "erased"
}

#[allow(unused)]
fn r#gen() -> &'static str {
    // Not a token: r#gen, gen
    "r#gen, gen  |"
}

#[cfg(all())]
#[inline]
pub fn run() {
    println!("{} {} {}", word!(gen), word!(r#gen), r#gen());
    println!("{:?}", words!(r#gen, gen, other));
    println!("{} | {} | {}", text!(r#gen), text!(r#gen + 1), text!(f(r#gen).r#gen));
    println!("{} | {}", path_text!(r#gen), path_text!(a::r#gen::b));
    println!("{} | {}", stringify!(a.r#gen::<u8>()), stringify!(r#gen, r#gen r#gen+r#gen));
}
