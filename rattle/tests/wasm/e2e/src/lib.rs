// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A small library as a host uses one: numbers in and out, and a slice that the host fills through a pointer.

#[unsafe(no_mangle)]
pub extern "C" fn add(a: u32, b: u32) -> u32 {
    a.wrapping_add(b)
}

/// Room for this many numbers, which the module keeps.
#[unsafe(no_mangle)]
pub extern "C" fn reserve(count: usize) -> *mut u32 {
    let mut numbers = std::mem::ManuallyDrop::new(vec![0u32; count]);
    numbers.as_mut_ptr()
}

/// # Safety
///
/// `numbers` has to be what `reserve` gave for at least `count` numbers.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sum(numbers: *const u32, count: usize) -> u64 {
    let numbers = unsafe { std::slice::from_raw_parts(numbers, count) };
    let mut total = 0u64;
    for &number in numbers {
        total = total.wrapping_add(u64::from(number));
    }
    total
}
