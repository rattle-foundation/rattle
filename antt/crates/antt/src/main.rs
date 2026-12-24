// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! `antt`, with the judge as its kernel. `antt-cli` has the commands.

#![forbid(unsafe_code)]

/// WebAssembly: the system allocator, watched, so that a module that comes to the end of its memory says so and ends with a status, as `antt` does elsewhere, and does not crash.
#[cfg(target_family = "wasm")]
#[global_allocator]
static GLOBAL: antt_process_sys::wasm_memory::Watch = antt_process_sys::wasm_memory::Watch;

/// The process allocator: mimalloc, measured against glibc's on bench/,
/// built so that it does not ask the kernel for transparent huge pages
/// (asking made run time depend on the node's memory
/// fragmentation by an order of magnitude). A property of this binary, not of the kernel, which
/// allocates through whatever its host installs.
#[cfg(not(target_family = "wasm"))]
#[global_allocator]
static GLOBAL: mimalloc::MiMalloc = mimalloc::MiMalloc;

fn main() -> std::process::ExitCode {
    antt_cli::run(None)
}
