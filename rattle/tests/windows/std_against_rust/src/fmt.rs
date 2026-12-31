// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Formatting: integers in every base, floats with width, precision and exponent, `{:?}` of strings and chars, and
//! `{:#?}` of nested values.

use std::collections::{BTreeMap, BTreeSet, VecDeque};

/// The same numbers on every run.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }
}

#[derive(Debug, Clone, Default)]
struct Inner {
    name: String,
    values: Vec<i32>,
    nothing: Option<u8>,
    unit: (),
}

#[derive(Debug)]
struct Unit;

#[derive(Debug)]
struct Newtype(i64);

#[derive(Debug)]
struct Pair(u8, &'static str);

#[derive(Debug)]
enum Shape {
    Empty,
    Circle { radius: f64 },
    Path(Vec<(i8, i8)>, char),
}

#[derive(Debug)]
struct Outer<T> {
    inner: Inner,
    shapes: Vec<Shape>,
    map: BTreeMap<String, T>,
    set: BTreeSet<u8>,
    queue: VecDeque<bool>,
    array: [u16; 3],
    slice: &'static [u8],
    bytes: &'static [u8; 2],
    boxed: Box<Newtype>,
    result: Result<Unit, Pair>,
}

fn int(v: i64, w: usize) {
    println!("{v} {v:+} {v:08} {v:<8}| {v:^8}| {v:>w$}| {v:*^+w$}| {:?}", v);
    println!("{v:b} {v:o} {v:x} {v:X} {v:#b} {v:#o} {v:#012x} {v:#X} {v:+#010b} {v:e} {v:E}");
    println!("{v:x?} {v:X?} {v:#x?} {v:04?}");
}

fn float(v: f64, w: usize, p: usize) {
    println!("{v} {v:?} {v:e} {v:E} {v:+}");
    println!("{v:.p$} {v:w$.p$}| {v:<w$}| {v:+0w$.p$} {v:.p$e} {v:w$e}| {v:^w$.3?}| {v:#?}");
}

fn small(v: f32) {
    println!("{v} {v:?} {v:e} {v:.3} {v:.0} {v:10.2}|");
}

fn debugged<T: std::fmt::Debug>(v: &T) {
    println!("{v:?}");
    println!("{v:#?}");
}

fn mix(hash: u64, text: &str) -> u64 {
    let mut hash = hash;
    for b in text.bytes() {
        hash = (hash ^ b as u64).wrapping_mul(0x100000001b3);
    }
    hash
}

fn main() {
    let mut rng = Rng(0x9e3779b97f4a7c15);
    println!("== integers");
    for v in [0, 1, -1, 7, -8, 255, 256, i64::MAX, i64::MIN, 1000, 1200, 100000] {
        int(v, 12);
    }
    for _ in 0..200 {
        let shift = rng.below(64);
        int((rng.next() >> shift) as i64, rng.below(30) as usize);
    }
    println!("{} {} {:x} {:b}", u128::MAX, i128::MIN, i128::MIN, u128::MAX);
    println!("{:?} {:?} {:?} {:?}", i8::MIN, u8::MAX as i8, -5i16 as u16, usize::MAX);
    println!("{:x} {:o} {:#e} {:.2e} {:.0e}", -1i8, -1i32, 1234567u32, 1234567u64, 25u8);

    println!("== floats");
    let fixed = [
        0.0, -0.0, 1.0, -1.5, 0.1, 1.0 / 3.0, 100.0, 1e15, 1e16, 1e17, 1e-5, 1e-7, 123456789.123456789, f64::MAX,
        f64::MIN_POSITIVE, 5e-324, f64::INFINITY, f64::NEG_INFINITY, f64::NAN, 0.5, 1.5, 2.5, 0.05, 0.15, 9.995,
        999999.9999999, 4503599627370496.0, 9007199254740993.0, 1.7e308,
    ];
    for v in fixed {
        float(v, 14, 3);
        float(v, 3, 0);
        small(v as f32);
    }
    for _ in 0..600 {
        float(f64::from_bits(rng.next()), rng.below(20) as usize, rng.below(12) as usize);
        small(f32::from_bits(rng.next() as u32));
        float((rng.below(2_000_000) as f64 - 1_000_000.0) / 1000.0, rng.below(12) as usize, rng.below(4) as usize);
    }
    println!("{:.30} {:.100} {:.20e}", 0.1, f64::MIN_POSITIVE, 1.0 / 7.0);

    println!("== strings and chars");
    for text in ["", "a b", "\"q\" \\ '", "\t\r\n\0", "\u{1}\u{7f}\u{80}\u{9f}", "é e\u{301} \u{301}x", "\u{200b}\u{feff}\u{2028}", "😀👨\u{200d}👩\u{200d}👧"] {
        println!("{text:?} {text}|{text:>8}|{text:.2}|{text:<6.3}|{text:^9?}");
        for c in text.chars() {
            println!("{c:?} {c}|{c:>3}| {}", c.escape_default());
        }
        println!("{} {}", text.escape_debug(), text.escape_unicode());
    }
    // Every char, 256 to a line.
    let mut block = 0;
    while block < 0x1100 {
        let mut debug = 0xcbf29ce484222325;
        let mut in_string = 0xcbf29ce484222325;
        let mut case = 0xcbf29ce484222325;
        let mut class = 0xcbf29ce484222325;
        for low in 0..256u32 {
            let Some(c) = char::from_u32(block * 256 + low) else { continue };
            debug = mix(debug, &format!("{c:?}"));
            let mut s = String::from("a");
            s.push(c);
            in_string = mix(in_string, &format!("{s:?}"));
            case = mix(case, &c.to_uppercase().to_string());
            case = mix(case, &c.to_lowercase().to_string());
            let flags = [
                c.is_alphabetic(), c.is_numeric(), c.is_alphanumeric(), c.is_whitespace(), c.is_control(),
                c.is_uppercase(), c.is_lowercase(),
            ];
            class = mix(class, &format!("{flags:?}{}", c.len_utf16()));
        }
        println!("block {block:x} {debug:x} {in_string:x} {case:x} {class:x}");
        block += 1;
    }

    println!("== nested");
    let mut map = BTreeMap::new();
    map.insert("b\n".to_string(), vec![(1u8, 'x')]);
    map.insert("a".to_string(), Vec::new());
    let outer = Outer {
        inner: Inner { name: "n".to_string(), values: vec![1, -2], ..Inner::default() },
        shapes: vec![Shape::Empty, Shape::Circle { radius: 2.0 }, Shape::Path(vec![(1, -1)], '\'')],
        map,
        set: [3, 1, 2].into_iter().collect(),
        queue: [true, false].into_iter().collect(),
        array: [1, 2, 3],
        slice: &[],
        bytes: b"hi",
        boxed: Box::new(Newtype(-4)),
        result: Err(Pair(9, "nine")),
    };
    debugged(&outer);
    debugged(&Ok::<Unit, Pair>(Unit));
    debugged(&((1,), (), [(); 2], Inner::default()));
    println!("{:5?}|{:<6?}|{:>+5?}|{:08.2?}", Some(1), Newtype(2), (3, 4), [1.5, -2.0]);
    println!("{:#06x?}", (10, [11u8]));
    println!("{:>width$.prec$}|", 3.14159, width = 10, prec = 2);
    println!("{:.*}| {1:.0$}| {{}} {name}", 3, 1.23456, name = "n");
}
