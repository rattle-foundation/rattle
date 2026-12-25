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
- **No `rattle build --target wasm32-unknown-unknown`.** The target is known to `rattle` for the steps that read source (`bodies`, `mir`, `expand`, ...) and a file `NAME.wasm.rt` stands in for `NAME.rt`. The module itself is written by [a program for tests](../compiler/backend/wasm/dev/src/main.rs) from what `bodies` wrote. `build`, `object` and `link` refuse the target, and so does every step that makes or checks a proof. `cargo rattle` has no option for it.
- **No WASI.** There is no `main` that prints to a terminal under Wasmtime or WasmEdge.
- **Addresses have 64 bits, and the memory has 32.** Every access is checked in 64 bits with its whole length, and a bad one stops the program. That layout is not WASI Preview 1's.
- **The browser must know 128-bit vectors.**

## How big and how fast

On 25 December, Node 24 (V8), on a shared build machine, so read them as rough:

| | Open Rattle's emitter (this tree) | rustc 1.100, `wasm32-wasip1`, `-C opt-level=3 -C lto=fat` |
|---|---|---|
| A function that returns 42 | 193 bytes | not measured |
| fib(38), best of 7 | 198 ms | 80 ms |
| collatz up to 3,000,000 | 671 ms | 359 ms |
| sieve to 20,000,000 | 128 ms | 80 ms |
| The three together | 10.4 KB | 218 KB (it carries WASI's start-up and Rust's panic code) |

The same three programs run 1.6 to 2.5 times as long as rustc's. Binaryen's `wasm-opt -O3` helps the sieve (87 ms) and makes `fib` slower (279 ms). In the demo module, `f32` arithmetic is written as `f32x4` operations on splatted values, which is more than one instruction needs, so there is room.

## Try it

On Linux, with a compiler built from these sources (`./bootstrap.sh`, or `./bootstrap.sh build/rattle` with an older compiler to start with), and Node.js:

```sh
tests/wasm/run.sh build/rattle out/wasm      # the cases, as a module and as a native program, compared
examples/wasm_ink/build.sh build/rattle out/ink
python3 -m http.server -d out/ink            # then open http://localhost:8000/
```

`examples/wasm_ink` is a small picture in the browser, written in Rattle: two chemicals that feed and eat each other, 14.1 KB of module and 6 KB of page. Its page needs a browser with 128-bit vectors.

A compiler of other sources does not do: the program that writes the module reads the compiler's files.

## Other targets

Nothing for x86-64 Linux or Windows changes: their steps, outputs and tests are those of before. The target is a `Platform` in `driver`, which says which twin files a crate reads (`NAME.windows.rt`, `NAME.wasm.rt`) and which `#![targets]` name it counts as: WebAssembly reads as Linux, since its MIR is Linux's.
