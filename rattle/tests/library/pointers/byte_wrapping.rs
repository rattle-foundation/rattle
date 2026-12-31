// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! The wrapping byte steps of raw pointers, `Layout::repeat` and `cfg_select!`, as rustc answers.

use std::alloc::Layout;

cfg_select! {
    unix => {
        fn system() -> u8 {
            1
        }
    }
    _ => {
        fn system() -> u8 {
            2
        }
    }
}

fn family() -> u8 {
    cfg_select! {
        windows => { 3 }
        unix => { 4 }
        _ => { 5 }
    }
}

fn main() {
    println!("{} {}", system(), family());
    let words = [0u32; 4];
    let start = words.as_ptr();
    let third = start.wrapping_byte_add(8);
    println!(
        "{} {} {}",
        third as usize - start as usize,
        third.wrapping_byte_sub(4) as usize - start as usize,
        third.wrapping_byte_offset(-8) == start,
    );
    println!("{}", unsafe { third.byte_offset(-4) } == start.wrapping_add(1));
    let item = Layout::from_size_align(5, 4).unwrap();
    println!("{:?}", item.repeat(3));
    println!("{:?}", item.repeat(0));
    println!("{}", item.repeat(usize::MAX).is_err());
}
