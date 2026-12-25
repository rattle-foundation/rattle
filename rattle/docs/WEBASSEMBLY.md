# WebAssembly

Rattle can write a program as a WebAssembly module that a web page or Node loads. This page says what that is today, what it is not, and how to try it. The design is in [RFC 0000](../../rfcs/0000-wasm-target.md), the backend in [`compiler/backend/wasm`](../compiler/backend/wasm) and [its README section](../compiler/backend/README.md#webassembly).

The target comes from [Open Rattle](https://github.com/openrattleorg/rattle) (Apache-2.0), pull requests 1652, 1693 and 1694, and is brought here with the authors' commits.

**A module has no proof.** Rattle's proofs can say that a program's source meets its contracts. Nothing proves that the WebAssembly made from that source does what the source says. The section below says it in detail.

## What is proved, and what isn't

| | |
|---|---|
| Your source meets its contracts | Only if you check it with `rattle`'s proof steps. They read the crate as for x86-64 Linux: they take no `--target`. |
| `build_wasm` checks a contract or a proof | No. It is an `--unproved` build: a crate with a false contract becomes a module too. |
| A `NAME.wasm.rt` file is checked | No. The proof steps read `NAME.rt` in its place, so what is only in the twin file is never checked. |
| The module does what the source says | No. Nothing proves the lowering to MIR for this target, O3's passes as they are used here, the writer of modules (`backend/wasm` and the instruction selection), the functions that the module has in place of the runtime, or the allocator that a module uses. |
| The functions of the host (imports) | Nothing is checked about them. A `__wasi_` name says which function is asked for, not that the host behaves. |
| Node, a browser, a WASI runtime | Trusted. |

So a contract that was proved says something about the source and, by the backend's theorem, about the x86-64 program. It does not carry over to the module. The tests compare modules with native programs, which finds mistakes and proves nothing.

## What it can do

- **Whole programs of the library.** The 19 cases in [`tests/wasm`](../tests/wasm) use sorting, `HashMap`, `BTreeMap`, `format!` with floats and text, `parse`, `Vec`, 128-bit integers and 128-bit lanes, and give the same numbers as the same program built natively: 115 checks, none failed, on 25 December with a compiler of these sources.
- **Exports of numbers.** A function with arguments and results of integers, floats and `bool` becomes an export. A `usize` is a number of 32 bits for JavaScript and is checked; a `u64` is a `BigInt`. The module also exports `memory`, so a page can read what a function wrote (the demo in [`examples/wasm_ink`](../examples/wasm_ink) draws from a pixel buffer that way).
- **Panics a page can read.** What a program writes to standard error is kept in the module's memory, the last 4096 bytes of it. The exports `report` and `report_bytes` give where.
- **A small allocator.** For this target `std` uses [`free_lists`](../library/free_lists) in place of `heap`, since there is one thread.

## What it cannot do

- **No system calls of the library.** A program that opens a file, reads the clock, exits or starts a thread through `std` is refused when the module is written, and the message names the function and the way to it. What `println!` writes to standard output is lost. So it is `wasm32-unknown-unknown`, not `wasm32-wasip1`. A program calls the host through functions that it declares itself (below).
- **One thread.** A spawn is an error.
- **No exports that take a pointer, a struct, a slice, text or a generic.** Imports take numbers, pointers and references, and give a number or nothing.
- **No program.** A module is written of a library. A crate with a `main` is refused, and so is a library that exports nothing.
- **`rattle` itself writes no module.** `rattle build --target wasm32-unknown-unknown` stops and names `build_wasm` (below): the code that writes modules has no proofs, and the programs that give a verdict don't reach it. The steps that read source (`bodies`, `mir`, `expand`, ...) take the target, and `object`, `link` and every step that makes or checks a proof refuse it.
- **No compiler package has it yet.** The release packages hold neither `build_wasm` nor the standard library for this target.
- **No WASI target.** There is no `main`, and `println!` does not reach a terminal. A program can call WASI's functions itself (below).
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

## Call the host

A function of the host is declared as C's are:

```rust
unsafe extern "C" {
    fn host_double(number: u32) -> u32;

    #[link_name = "__wasi_fd_write"]
    fn fd_write(file: u32, buffers: *const [u32; 2], count: usize, written: *mut u32) -> u32;
}
```

The module imports each such function that it calls. A name `__wasi_NAME`, as wasi-libc spells it, is the function `NAME` of the module `wasi_snapshot_preview1`; any other is in the module `env`, under its own name (`#[link_name]` changes it). A `usize`, a pointer and a reference arrive as numbers of 32 bits, and an address that does not fit stops the program. A slice, text or a struct by value is refused. There is no `#[link(wasm_import_module = "..")]` yet.

[`tests/wasm/imports`](../tests/wasm/imports/src/lib.rs) writes `Hello, world!` with `fd_write` under Node's `node:wasi`: the module exports `_start`, which the program writes itself as an `extern "C" fn`. The pointers in WASI's structures have 32 bits, and Rattle's have 64, so the program makes them itself, as the `[u32; 2]` above. No other WASI runtime was tried.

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

## WASI for `std`: a design, nothing built

The imports above are what a program declares itself. For `std`'s own `println!`, files and exit status to work, `wasm32-wasip1` needs more:

| Needed | System call of the library | WASI Preview 1 import |
|---|---|---|
| `println!` | `write` to 1 and 2 | `fd_write` |
| An exit status | the end of `main`, `exit_group` | `proc_exit` |
| Standard input | `read` of 0 | `fd_read` |
| Arguments, variables of the environment | from the start of the process | `args_get`, `environ_get` and their `_sizes_get` |
| Time, random keys of `HashMap` | `clock_gettime`, `getrandom` | `clock_time_get`, `random_get` |
| Files | `openat`, `close`, `lseek`, `fstat`, ... | `path_open` below a directory that the host opens, `fd_close`, `fd_seek`, `fd_filestat_get`, ... |

Where they plug in:

1. The target's name, in `driver`'s `Platform` or beside it, with `NAME.wasm.rt` twin files as now.
2. `runtime.rt` answers each `Runtime::SystemCall`: today `write` keeps standard error in the report and other calls are refused. For WASI it copies the arguments into an `iovec` in the module's memory, narrows the addresses and calls the import, which the module writer can now name. It turns WASI's error numbers into Linux's, which the library reads.
3. The export `_start`, which runs `main` and gives its result to `proc_exit`. `build_wasm` then takes a crate with a `main`.

It is not built.

## Try it

On Linux, with a compiler built from these sources (`./bootstrap.sh`, or `./bootstrap.sh build/rattle` with an older compiler to start with), and Node.js:

```sh
tests/wasm/run.sh build/rattle out/wasm      # the cases, natively and as a module, and `build_wasm`
tests/wasm/package.sh build/rattle out/pkg   # a compiler folder for `cargo rattle`, not a release package
examples/wasm_ink/build.sh build/rattle out/ink
python3 -m http.server -d out/ink            # then open http://localhost:8000/
```

`examples/wasm_ink` is a small picture in the browser, written in Rattle: two chemicals that feed and eat each other, 14.1 KB of module and 6 KB of page. Its page needs a browser with 128-bit vectors.

A compiler of other sources does not do: the program that writes the module reads the compiler's files.

## Other targets

Nothing for x86-64 Linux or Windows changes: their steps, outputs and tests are those of before. The target is a `Platform` in `driver`, which says which twin files a crate reads (`NAME.windows.rt`, `NAME.wasm.rt`) and which `#![targets]` name it counts as: WebAssembly reads as Linux, since its MIR is Linux's.
