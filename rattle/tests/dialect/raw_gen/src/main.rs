// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `r#gen` and `gen` are one name, but not one token of a macro's rules.

mod allowed;

macro_rules! keyword_first {
    (gen) => { "word" };
    ($i:ident) => { "name" };
}

macro_rules! raw_only {
    (r#gen) => { "raw word" };
    ($t:tt) => { "tree" };
}

macro_rules! visible {
    ($v:vis gen) => { "word" };
    ($v:vis $i:ident) => { "name" };
}

macro_rules! passed_on {
    ($i:ident) => { (keyword_first!($i), stringify!($i)) };
    (tree $t:tt) => { (keyword_first!($t), stringify!($t)) };
}

macro_rules! defines {
    ($name:ident, $word:tt) => {
        macro_rules! $name {
            ($word) => { "same" };
            ($t:tt) => { "different" };
        }
    };
}

defines!(like_word, gen);
defines!(like_raw, r#gen);

#[derive(Debug)]
struct Seeded {
    r#gen: u8,
}

fn main() {
    println!("{} {}", keyword_first!(gen), keyword_first!(r#gen));
    println!("{} {}", raw_only!(gen), raw_only!(r#gen));
    println!("{} {}", visible!(pub gen), visible!(pub r#gen));
    println!("{:?} {:?}", passed_on!(gen), passed_on!(r#gen));
    println!("{:?} {:?}", passed_on!(tree gen), passed_on!(tree r#gen));
    println!("{} {}", like_word!(gen), like_word!(r#gen));
    println!("{} {}", like_raw!(gen), like_raw!(r#gen));
    println!("{} {}", words::word!(gen), words::word!(r#gen));
    println!("{}", stringify!(gen(r#gen).r#gen + gen));
    println!("{}", stringify!(r#gen, r#gen r#gen+r#gen::r#gen, ghost, x ghost));

    let r#gen = Seeded { r#gen: 3 };
    println!("{:?} {}", r#gen, r#gen.r#gen);
    allowed::run();
}
