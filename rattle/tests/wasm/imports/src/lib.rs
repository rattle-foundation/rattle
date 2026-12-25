// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A library that calls its host, with numbers and with memory: a pointer is a `BigInt` to JavaScript.

unsafe extern "C" {
    /// The host gives them in the module `env`.
    fn host_double(number: u32) -> u32;
    fn host_sum(numbers: *const u32, count: usize) -> u64;
}

#[unsafe(no_mangle)]
pub extern "C" fn doubled_and_one(number: u32) -> u32 {
    unsafe { host_double(number) + 1 }
}

#[unsafe(no_mangle)]
pub extern "C" fn summed_by_the_host() -> u64 {
    let numbers = [3u32, 5, 7];
    unsafe { host_sum(numbers.as_ptr(), numbers.len()) }
}
