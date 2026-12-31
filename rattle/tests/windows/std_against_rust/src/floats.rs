// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Floats: the rounding family, `%`, `mul_add`, `min`, `max` and `clamp` with NaN, bits and casts. Rust does not
//! promise the bits of `sin` and kin, so they are not here.

/// The same numbers on every run.
#[derive(Clone, Copy)]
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

    /// Any 128 bits, often near an edge of some type.
    fn wide(&mut self) -> u128 {
        let any = ((self.next() as u128) << 64) | self.next() as u128;
        let bits = [7, 8, 15, 16, 31, 32, 63, 64, 127][self.below(9) as usize];
        match self.below(6) {
            0 => any,
            1 => any >> self.below(128),
            2 => (1u128 << bits).wrapping_add(self.below(5) as u128).wrapping_sub(2),
            3 => (self.below(9) as u128).wrapping_sub(4),
            4 => 0u128.wrapping_sub(1u128 << bits).wrapping_add(self.below(5) as u128).wrapping_sub(2),
            _ => u128::MAX >> self.below(128),
        }
    }
}

/// Rust promises no bits for a NaN that a computation makes.
fn n(v: f64) -> String {
    if v.is_nan() { "nan".to_string() } else { format!("{v:?}:{:x}", v.to_bits()) }
}

fn m(v: f32) -> String {
    if v.is_nan() { "nan".to_string() } else { format!("{v:?}:{:x}", v.to_bits()) }
}

macro_rules! float {
    ($name:ident, $t:ty, $show:ident) => {
        fn $name(a: $t, b: $t, c: $t) {
            println!("{} {} {} {}", stringify!($t), $show(a), $show(b), $show(c));
            println!("r {} {} {} {}", $show(a.floor()), $show(a.ceil()), $show(a.round()), $show(a.round_ties_even()));
            println!("r {} {} {} {}", $show(a.trunc()), $show(a.fract()), $show(a.abs()), $show(a.signum()));
            println!("o {} {} {} {}", $show(a + b), $show(a - b), $show(a * b), $show(a / b));
            println!("o {} {} {}", $show(a % b), $show(a.rem_euclid(b)), $show(a.div_euclid(b)));
            println!("o {} {} {}", $show(a.sqrt()), $show(a.mul_add(b, c)), $show(a.recip()));
            println!("m {} {} {}", $show(a.min(b)), $show(a.max(b)), $show(a.copysign(b)));
            let (low, high) = if b < c { (b, c) } else { (c, b) };
            if low <= high {
                println!("m {}", $show(a.clamp(low, high)));
            }
            println!("p {:?} {:?} {} {} {}", a.partial_cmp(&b), a.total_cmp(&b) as i8, a == b, a < b, a >= b);
            println!("p {} {} {} {} {}", a.is_nan(), a.is_finite(), a.is_infinite(), a.is_normal(), a.is_sign_negative());
            println!("p {:?} {}", a.classify(), a.is_subnormal());
            println!("b {:x} {:?} {:?}", a.to_bits(), a.to_be_bytes(), <$t>::from_le_bytes(a.to_le_bytes()).to_bits());
            println!("as {} {} {} {} {} {}", a as u8, a as u16, a as u32, a as u64, a as u128, a as usize);
            println!("as {} {} {} {} {} {}", a as i8, a as i16, a as i32, a as i64, a as i128, a as isize);
            println!("as {} {}", m(a as f32), n(a as f64));
            println!("f {a} {a:e} {a:.3} {a:10.2}|");
        }
    };
}

float!(double, f64, n);
float!(single, f32, m);

const FIXED: [f64; 24] = [
    0.0, -0.0, 0.5, -0.5, 1.0, -1.0, 1.5, -1.5, 2.5, -2.5, 0.49999999999999994, 4503599627370497.0, f64::NAN, f64::INFINITY,
    f64::NEG_INFINITY, f64::MAX, f64::MIN, f64::MIN_POSITIVE, 5e-324, 255.9, -128.9, 4294967296.0, 9.3e18, 3.5e38,
];

fn value(rng: &mut Rng) -> f64 {
    match rng.below(4) {
        0 => FIXED[rng.below(24) as usize],
        1 => f64::from_bits(rng.next()),
        2 => (rng.below(2001) as f64 - 1000.0) / 8.0,
        _ => (rng.wide() as i128) as f64,
    }
}

fn main() {
    let mut rng = Rng(0xbb67ae8584caa73b);
    for a in FIXED {
        for b in [0.0, -0.0, 1.0, -3.0, f64::NAN, f64::INFINITY] {
            double(a, b, 2.0);
            single(a as f32, b as f32, 2.0);
        }
    }
    for _ in 0..600 {
        let (a, b, c) = (value(&mut rng), value(&mut rng), value(&mut rng));
        double(a, b, c);
        single(a as f32, b as f32, c as f32);
        single(f32::from_bits(rng.next() as u32), f32::from_bits(rng.next() as u32), c as f32);
    }
}
