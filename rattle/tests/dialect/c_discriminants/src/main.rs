// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Under `repr(C)` a discriminant is written as an `isize`. The tag is C's `int`, unless only its `unsigned int` holds
//! them all, or eight bytes.

use std::collections::hash_map::DefaultHasher;
use std::hash::{Hash, Hasher};
use std::mem::{discriminant, size_of, transmute};

const HALF: isize = 1 << 30;
const TOP: isize = HALF * 2;

#[repr(C)]
#[derive(Clone, Copy)]
enum Size {
    Zero,
    Half = HALF,
    Bits = (isize::BITS as isize - 1) * 2,
    Shifted = (1 << 40) >> 38,
    Rounded = -7 / 2,
    Least = i32::MIN as isize,
    Most = i32::MAX as isize,
}

/// These count on from the first.
#[repr(C)]
#[derive(Clone, Copy)]
enum Step {
    Back = -"ab".len().cast_signed(),
    Stay = -1,
    On,
}

/// Here a discriminant is an `i32`.
#[repr(i32)]
#[derive(Clone, Copy)]
enum Mask {
    None = 0,
    Top = 1 << 31,
    All = !0,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, PartialOrd, Hash)]
enum Flag {
    None = 0,
    Low = 1,
    Top = TOP,
    All = 0xffff_ffff,
}

/// The second is one more than an `i32` holds.
#[repr(C)]
#[derive(Clone, Copy)]
enum Next {
    Last = i32::MAX as isize,
    Over,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Hash)]
enum Signed {
    Below = -1,
    Top = TOP,
}

#[repr(C)]
#[derive(Clone, Copy)]
enum Large {
    None,
    Over = 1 << 32,
    Most = isize::MAX,
}

#[repr(C)]
struct Header {
    kind: u8,
    flag: Flag,
    more: u16,
    signed: Signed,
}

const TOP_FLAG: i64 = Flag::Top as i64;
static FLAGS: [Flag; 2] = [Flag::All, Flag::Top];

extern "C" fn pass(flag: Flag, signed: Signed) -> Flag {
    match signed {
        Signed::Below => Flag::All,
        Signed::Top => flag,
    }
}

fn hash(value: impl Hash) -> u64 {
    let mut hasher = DefaultHasher::new();
    value.hash(&mut hasher);
    hasher.finish()
}

fn unsigned() {
    for it in [Flag::None, Flag::Low, Flag::Top, Flag::All] {
        // SAFETY: the tag of each is its four bytes.
        let bits: u32 = unsafe { transmute(it) };
        // SAFETY: these are the bytes of one.
        let back: Flag = unsafe { transmute(bits) };
        println!("{it:?} {} {} {} {bits:#x} {}", it as i64, it as i32, it as u8, back == it);
        println!("{:?} {:x}", discriminant(&it), hash(it));
    }
    println!("{} {} {}", Next::Last as i64, Next::Over as i64, Next::Over as i32);
    println!("{TOP_FLAG} {:?} {} {}", FLAGS, FLAGS[1] as i64, Flag::Low < Flag::Top);
    println!("{:?} {:?}", pass(Flag::Top, Signed::Top), pass(Flag::Top, Signed::Below));
    println!("{} {}", size_of::<Flag>(), size_of::<Option<Flag>>());
}

fn eight_bytes() {
    for it in [Signed::Below, Signed::Top] {
        println!("{it:?} {} {} {:x}", it as i64, it as i32, hash(it));
    }
    for it in [Large::None, Large::Over, Large::Most] {
        println!("{} {}", it as i64, it as u32);
    }
    let header = Header {
        kind: 1,
        flag: Flag::Top,
        more: 2,
        signed: Signed::Top,
    };
    println!("{} {}", header.kind as i64 + header.flag as i64, header.more);
    println!("{} {}", header.signed as i64, size_of::<Header>());
    println!("{} {} {}", size_of::<Next>(), size_of::<Signed>(), size_of::<Large>());
}

fn main() {
    use Size::*;
    for it in [Zero, Half, Bits, Shifted, Rounded, Least, Most] {
        println!("{} {} {} {:?}", it as i64, it as u8, it as usize, discriminant(&it));
    }
    for it in [Step::Back, Step::Stay, Step::On] {
        println!("{} {}", it as i64, it as u16);
    }
    for it in [Mask::None, Mask::Top, Mask::All] {
        println!("{} {}", it as i64, it as u32);
    }
    println!("{} {} {}", size_of::<Size>(), size_of::<Step>(), size_of::<Mask>());
    unsigned();
    eight_bytes();
}
