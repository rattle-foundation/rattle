# WebAssembly

Rattle can write a program as a WebAssembly module that a web page or Node loads. This page says what that is today, what it is not, and how to try it. The design is in [RFC 0000](../../rfcs/0000-wasm-target.md), the backend in [`compiler/backend/wasm`](../compiler/backend/wasm) and [its README section](../compiler/backend/README.md#webassembly).

The target comes from [Open Rattle](https://github.com/openrattleorg/rattle) (Apache-2.0), pull requests 1652, 1693 and 1694, and is brought here with the authors' commits.

**No theorem covers a module.** The module is written from the MIR after O3's passes, and nothing proves that it does what the MIR does. A proved program keeps its theorem for x86-64 only.

## What it can do

- **Whole programs of the library.** The 19 cases in [`tests/wasm`](../tests/wasm) use sorting, `HashMap`, `BTreeMap`, `format!` with floats and text, `parse`, `Vec`, 128-bit integers and 128-bit lanes, and give the same numbers as the same program built natively: 115 checks, none failed, on 25 December with a compiler of these sources.
- **Exports of numbers.** A function with arguments and results of integers, floats and `bool` becomes an export. A `usize` is a number of 32 bits for JavaScript and is checked; a `u64` is a `BigInt`. The module also exports `memory`, so a page can read what a function wrote (the demo in [`examples/wasm_ink`](../examples/wasm_ink) draws from a pixel buffer that way).
- **Panics a page can read.** What a program writes to standard error is kept in the module's memory, the last 4096 bytes of it. The exports `report` and `report_bytes` give where.
- **A small allocator.** For this target `std` uses [`free_lists`](../library/free_lists) in place of `heap`, since there is one thread.

## What it cannot do

- **No system calls and no imports.** A module imports nothing. A program that opens a file, reads the clock, exits or starts a thread is refused when the module is written, and the message names the function and the way to it. So it is `wasm32-unknown-unknown`, not WASI.
- **One thread.** A spawn is an error.
- **No foreign calls**, and no exports that take a pointer, a struct, a slice, text or a generic.
- **No program.** A module is written of a library. A crate with a `main` is refused, and so is a library that exports nothing.
- **`rattle` itself writes no module.** `rattle build --target wasm32-unknown-unknown` stops and names `build_wasm` (below): the code that writes modules has no proofs, and the programs that give a verdict don't reach it. The steps that read source (`bodies`, `mir`, `expand`, ...) take the target, and `object`, `link` and every step that makes or checks a proof refuse it.
- **No compiler package has it yet.** The release packages hold neither `build_wasm` nor the standard library for this target.
- **No WASI.** There is no `main` that prints to a terminal under Wasmtime or WasmEdge.
- **Addresses have 64 bits, and the memory has 32.** Every access is checked in 64 bits with its whole length, and a bad one stops the program. That layout is not WASI Preview 1's.
- **The browser must know 128-bit vectors.**

## Build a module of a library

What the module exports is written as in Rust:

```rust
#[unsafe(no_mangle)]
pub extern "C" fn add(a: u32, b: u32) -> u32 {
    a + b
}
```

The functions written `#[unsafe(no_mangle)]` or `#[unsafe(export_name = "..")]` with `extern "C"`, in any crate of the build but the library's, become the module's exports. The module also has `memory`, `report` and `report_bytes`.

In a package, `cargo rattle build --target wasm32-unknown-unknown` writes `target/wasm32-unknown-unknown/debug/NAME.wasm` of each library (`--release`: in `release/`). It needs `build_wasm` beside `rattle`, and the standard library built for the target (`.rti`, `.rtc` and `.rtb` files) in `std/wasm32-unknown-unknown/`; without them it says so.

`build_wasm` ([`compiler/cli/build_wasm`](../compiler/cli/build_wasm)) takes the words of `rattle build`: `--unproved`, `--crate-name`, `--output`, `--library-crates`, `--unchecked`, `--threads` and the crates. `-O3` and `--whole-program` say what it does anyway. `--baseline`, `--fuel`, `--profile`, `--no-fallback`, `--notes`, `-g`, `--incremental`, `--stack-size` and `--table-space` are refused.

**What is proved.** This build checks no proof. `rattle`'s proof steps check a crate's contracts as for x86-64 Linux: they take no `--target`, so they don't read a `NAME.wasm.rt`. Nothing proves the step from the program to the module's bytes.

## How big and how fast

On 25 December, Node 24 (V8), best of 7, on a shared build machine under heavy load, so read the times as rough: they moved by up to a quarter between runs. rustc 1.100.1 built a `cdylib` for `wasm32-unknown-unknown` with `-C opt-level=3 -C lto=fat -C panic=abort`.

| | fib(38) | collatz up to 3,000,000 | sieve to 20,000,000 | size of the three |
|---|---|---|---|---|
| rustc | 57 to 76 ms | 341 to 353 ms | 53 to 74 ms | 20.5 KB |
| rustc, `-C overflow-checks=on` | 97 to 122 ms | 685 to 857 ms | 57 to 69 ms | 19.8 KB |
| Rattle, the same `.rs` file | 112 to 191 ms | 500 to 592 ms | 75 to 108 ms | 10.4 KB |
| Rattle, as `.rt` with `--unchecked` | 48 to 57 ms | 340 to 353 ms | 87 to 113 ms | 5.1 KB |

- **`fib` and `collatz`: the overflow checks.** A `.rs` file checks overflow here as in a Rust build with debug assertions. With the checks on both sides, ours is about as fast as rustc's on `fib` and faster on `collatz`. `--unchecked` leaves them out of `.rt` files.
- **`sieve`: a call for each address.** Addresses have 64 bits, and the emitter narrows each through a function that stops the program if the address doesn't fit in 32. Node does not inline it in the sieve's loop. Writing the check out in place, by editing the module's text, took `sieve` from 87 to 113 ms down to 50 to 58 ms (unchecked), and from 91 to 109 ms down to 52 to 58 ms (checked). The same edit made the modules half as large again and the checked `fib` slower (121 ms to 139 to 174 ms), so the emitter is unchanged. Writing it out only inside loops, or once for the address of an array that doesn't change in the loop, is the next thing to try.
- In the demo module, `f32` arithmetic is written as `f32x4` operations on splatted values, which is more than one instruction needs.

## WASI: a design, nothing built

`wasm32-wasip1` would let a program with a `main` print, read and end with a status under Wasmtime or WasmEdge.

| Needed | System call of the library | WASI Preview 1 import |
|---|---|---|
| Hello world | `write` to 1 and 2 | `fd_write` |
| An exit status | the end of `main`, `exit_group` | `proc_exit` |
| Standard input | `read` of 0 | `fd_read` |
| Arguments, variables of the environment | from the start of the process | `args_get`, `environ_get` and their `_sizes_get` |
| Time, random keys of `HashMap` | `clock_gettime`, `getrandom` | `clock_time_get`, `random_get` |
| Files | `openat`, `close`, `lseek`, `fstat`, ... | `path_open` below a directory that the host opens, `fd_close`, `fd_seek`, `fd_filestat_get`, ... |

Where they plug in:

1. The target's name, in `driver`'s `Platform` or beside it, with `NAME.wasm.rt` twin files as now.
2. The module writer ([`backend/wasm`](../compiler/backend/wasm)) has no import section. Imports come first in a module's numbering of functions, so every call's number moves.
3. `runtime.rt` answers each `Runtime::SystemCall` there: today `write` keeps standard error in the report and other calls are refused. For WASI it copies the arguments into an `iovec` in the module's memory, narrows the addresses and calls the import. It turns WASI's error numbers into Linux's, which the library reads.
4. The export `_start`, which runs `main` and gives its result to `proc_exit`. `build_wasm` then takes a crate with a `main`.

A guess of the work: a day or two for hello world with an exit status, half a day for standard input, a week or more for files. It is not built: it changes the writer's sections and numbering, which is more than a small step. Someone who knows WASI well could take it.

## Try it

On Linux, with a compiler built from these sources (`./bootstrap.sh`, or `./bootstrap.sh build/rattle` with an older compiler to start with), and Node.js:

```sh
tests/wasm/run.sh build/rattle out/wasm      # the cases, natively and as a module, and `build_wasm`
examples/wasm_ink/build.sh build/rattle out/ink
python3 -m http.server -d out/ink            # then open http://localhost:8000/
```

`examples/wasm_ink` is a small picture in the browser, written in Rattle: two chemicals that feed and eat each other, 14.1 KB of module and 6 KB of page. Its page needs a browser with 128-bit vectors.

A compiler of other sources does not do: the program that writes the module reads the compiler's files.

## Other targets

Nothing for x86-64 Linux or Windows changes: their steps, outputs and tests are those of before. The target is a `Platform` in `driver`, which says which twin files a crate reads (`NAME.windows.rt`, `NAME.wasm.rt`) and which `#![targets]` name it counts as: WebAssembly reads as Linux, since its MIR is Linux's.
