// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A library as `build_wasm` takes it: what it exports is written as in Rust. `exports.mjs` calls them.

/// No `#[unsafe(no_mangle)]`, so the module doesn't have it.
pub fn not_exported() -> u32 {
    3
}

#[unsafe(no_mangle)]
pub extern "C" fn add(a: u32, b: u32) -> u32 {
    a.wrapping_add(b)
}

/// It allocates, so the module has an allocator, which a library without a `main` asks nobody for.
#[unsafe(export_name = "primes_below")]
pub extern "C" fn count_primes(limit: u32) -> u32 {
    let mut composite = vec![false; limit as usize];
    let mut count = 0;
    for i in 2..composite.len() {
        if !composite[i] {
            count += 1;
            for j in (i * i..composite.len()).step_by(i) {
                composite[j] = true;
            }
        }
    }
    count
}

#[unsafe(no_mangle)]
pub extern "C" fn stops() -> u32 {
    panic!("the reason")
}

mod inner {
    /// An export of a module that is private, as in Rust.
    #[unsafe(no_mangle)]
    pub extern "C" fn answer() -> u64 {
        42
    }
}
