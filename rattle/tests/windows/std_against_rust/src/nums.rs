// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Every integer type: the checked, wrapping, saturating and overflowing families, shifts, powers, roots,
//! logarithms, bits, byte orders and casts.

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

macro_rules! both {
    ($name:ident, $t:ty) => {
        fn $name(a: $t, b: $t, c: u32) {
            println!("{} {a} {b} {c}", stringify!($t));
            println!("c {:?} {:?} {:?} {:?} {:?}", a.checked_add(b), a.checked_sub(b), a.checked_mul(b), a.checked_div(b), a.checked_rem(b));
            println!("c {:?} {:?} {:?} {:?} {:?}", a.checked_neg(), a.checked_shl(c), a.checked_shr(c), a.checked_pow(c % 140), a.checked_pow(c % 5));
            println!("c {:?} {:?} {:?} {:?}", a.checked_div_euclid(b), a.checked_rem_euclid(b), a.checked_ilog2(), a.checked_ilog10());
            println!("c {:?}", a.checked_ilog(b));
            println!("w {} {} {} {} {} {}", a.wrapping_add(b), a.wrapping_sub(b), a.wrapping_mul(b), a.wrapping_neg(), a.wrapping_shl(c), a.wrapping_shr(c));
            println!("w {}", a.wrapping_pow(c % 140));
            println!("s {} {} {} {}", a.saturating_add(b), a.saturating_sub(b), a.saturating_mul(b), a.saturating_pow(c % 140));
            println!("o {:?} {:?} {:?} {:?}", a.overflowing_add(b), a.overflowing_sub(b), a.overflowing_mul(b), a.overflowing_neg());
            println!("o {:?} {:?} {:?}", a.overflowing_shl(c), a.overflowing_shr(c), a.overflowing_pow(c % 140));
            if b != 0 {
                println!("d {} {} {} {}", a.wrapping_div(b), a.wrapping_rem(b), a.wrapping_div_euclid(b), a.wrapping_rem_euclid(b));
                println!("d {} {:?} {:?}", a.saturating_div(b), a.overflowing_div(b), a.overflowing_rem(b));
                println!("d {:?} {:?}", a.overflowing_div_euclid(b), a.overflowing_rem_euclid(b));
                if a.checked_div(b).is_some() {
                    println!("d {} {} {} {}", a / b, a % b, a.div_euclid(b), a.rem_euclid(b));
                }
            }
            println!("b {} {} {} {} {}", a.count_ones(), a.count_zeros(), a.leading_zeros(), a.trailing_zeros(), a.leading_ones());
            println!("b {} {} {} {} {}", a.trailing_ones(), a.rotate_left(c), a.rotate_right(c), a.swap_bytes(), a.reverse_bits());
            println!("e {:?} {:?} {:?}", a.to_be_bytes(), a.to_le_bytes(), a.to_ne_bytes());
            println!("e {} {} {} {}", a.to_be(), <$t>::from_be(a), <$t>::from_le_bytes(a.to_be_bytes()), <$t>::from_be_bytes(a.to_le_bytes()));
            println!("m {} {} {} {:?}", a.abs_diff(b), a.min(b), a.max(b), a.cmp(&b));
            if b >= a {
                println!("m {}", b.clamp(a, b));
            }
            println!("as {} {} {} {} {} {}", a as u8, a as u16, a as u32, a as u64, a as u128, a as usize);
            println!("as {} {} {} {} {} {}", a as i8, a as i16, a as i32, a as i64, a as i128, a as isize);
            println!("as {:?} {:?}", a as f32, a as f64);
            println!("t {:?} {:?} {:?} {:?}", u8::try_from(a).ok(), i8::try_from(a).ok(), u64::try_from(a).ok(), i64::try_from(a).map_err(|e| e.to_string()));
            println!("f {a:x} {a:#b} {a:o} {a:+} {a:?} {}", a.to_string());
        }
    };
}

macro_rules! signed {
    ($name:ident, $t:ty, $u:ty) => {
        fn $name(a: $t, b: $t, c: u32) {
            println!("S {:?} {:?} {} {} {}", a.checked_abs(), a.overflowing_abs(), a.wrapping_abs(), a.saturating_abs(), a.saturating_neg());
            println!("S {} {} {} {}", a.unsigned_abs(), a.signum(), a.is_negative(), a.is_positive());
            println!("S {:?} {} {:?}", a.checked_add_unsigned(b as $u), a.wrapping_sub_unsigned(b as $u), a.checked_isqrt());
            println!("S {} {}", a.saturating_add_unsigned(c as $u), a >> (c % <$t>::BITS));
            if a >= 0 {
                println!("S {}", a.isqrt());
            }
            if a > 0 && b > 1 {
                println!("S {} {} {}", a.ilog(b), a.ilog2(), a.ilog10());
            }
        }
    };
}

macro_rules! unsigned {
    ($name:ident, $t:ty, $i:ty) => {
        fn $name(a: $t, b: $t, c: u32) {
            println!("U {} {} {:?}", a.is_power_of_two(), a.isqrt(), a.checked_next_power_of_two());
            println!("U {:?} {} {:?}", a.checked_add_signed(b as $i), a.wrapping_add_signed(b as $i), a.checked_next_multiple_of(b));
            println!("U {:?} {}", a.overflowing_add_signed(b as $i), a >> (c % <$t>::BITS));
            if b != 0 {
                println!("U {} {}", a.div_ceil(b), a.is_multiple_of(b));
            }
            if a > 0 && b > 1 {
                println!("U {} {} {}", a.ilog(b), a.ilog2(), a.ilog10());
            }
        }
    };
}
both!(both_u8, u8);
both!(both_u16, u16);
both!(both_u32, u32);
both!(both_u64, u64);
both!(both_u128, u128);
both!(both_usize, usize);
both!(both_i8, i8);
both!(both_i16, i16);
both!(both_i32, i32);
both!(both_i64, i64);
both!(both_i128, i128);
both!(both_isize, isize);
unsigned!(of_u8, u8, i8);
unsigned!(of_u16, u16, i16);
unsigned!(of_u32, u32, i32);
unsigned!(of_u64, u64, i64);
unsigned!(of_u128, u128, i128);
unsigned!(of_usize, usize, isize);
signed!(of_i8, i8, u8);
signed!(of_i16, i16, u16);
signed!(of_i32, i32, u32);
signed!(of_i64, i64, u64);
signed!(of_i128, i128, u128);
signed!(of_isize, isize, usize);

fn main() {
    let mut rng = Rng(0x6a09e667f3bcc908);
    for _ in 0..150 {
        let (x, y) = (rng.wide(), rng.wide());
        let c = [rng.below(200) as u32, rng.below(8) as u32, u32::MAX - rng.below(3) as u32, 7, 8, 63, 64, 128][rng.below(8) as usize];
        both_u8(x as u8, y as u8, c);
        of_u8(x as u8, y as u8, c);
        both_u16(x as u16, y as u16, c);
        of_u16(x as u16, y as u16, c);
        both_u32(x as u32, y as u32, c);
        of_u32(x as u32, y as u32, c);
        both_u64(x as u64, y as u64, c);
        of_u64(x as u64, y as u64, c);
        both_u128(x as u128, y as u128, c);
        of_u128(x as u128, y as u128, c);
        both_usize(x as usize, y as usize, c);
        of_usize(x as usize, y as usize, c);
        both_i8(x as i8, y as i8, c);
        of_i8(x as i8, y as i8, c);
        both_i16(x as i16, y as i16, c);
        of_i16(x as i16, y as i16, c);
        both_i32(x as i32, y as i32, c);
        of_i32(x as i32, y as i32, c);
        both_i64(x as i64, y as i64, c);
        of_i64(x as i64, y as i64, c);
        both_i128(x as i128, y as i128, c);
        of_i128(x as i128, y as i128, c);
        both_isize(x as isize, y as isize, c);
        of_isize(x as isize, y as isize, c);
    }
}
