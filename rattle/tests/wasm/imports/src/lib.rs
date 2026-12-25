// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A library that calls its host: a function of JavaScript and, for `Hello, world!`, `fd_write` of WASI Preview 1.

unsafe extern "C" {
    /// The host gives it in the module `env`.
    fn host_double(number: u32) -> u32;

    /// WASI's, as wasi-libc names it. `buffers` are pairs of an address and a size, both of 32 bits.
    #[link_name = "__wasi_fd_write"]
    fn fd_write(file: u32, buffers: *const [u32; 2], count: usize, written: *mut u32) -> u32;
}

#[unsafe(no_mangle)]
pub extern "C" fn doubled_and_one(number: u32) -> u32 {
    unsafe { host_double(number) + 1 }
}

/// What a WASI runtime calls.
#[unsafe(no_mangle)]
pub extern "C" fn _start() {
    let text = b"Hello, world!\n";
    let buffer = [text.as_ptr() as usize as u32, text.len() as u32];
    let mut written = 0;
    let error = unsafe { fd_write(1, &buffer, 1, &mut written) };
    assert!(error == 0 && written == 14);
}
