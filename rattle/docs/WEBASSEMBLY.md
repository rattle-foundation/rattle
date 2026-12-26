# WebAssembly

Rattle can write a program as a WebAssembly module that a web page or Node loads. This page says what that is today, what it is not, and how to try it. The design is in [RFC 0000](../../rfcs/0000-wasm-target.md), the backend in [`compiler/backend/wasm`](../compiler/backend/wasm) and [its README section](../compiler/backend/README.md#webassembly).

Parts of the target come from another project under Apache-2.0, with the authors' commits; see [NOTICE](../../NOTICE).

**A module has no proof.** What this page says works is tested, not proved. Rattle's proofs can say that a program's source meets its contracts. Nothing proves that the WebAssembly made from that source does what the source says. The section below says it in detail.

## What it costs

The target is `wasm64-unknown-unknown`: the module's memory has addresses of 64 bits ([memory64](https://github.com/WebAssembly/memory64), part of WebAssembly 3.0), as Rattle's `usize` does.

- **It needs a new engine** ([which ones](#which-engines-run-a-module)). Safari has it since 27.3, of 14 December 2026, so many iPhones and Macs don't yet.
- **No WASI.** WASI Preview 1 has pointers of 32 bits, and neither it nor the component model has a finished form for 64.
- **It can be slower than `wasm32`.** The engine checks each access to the memory against its size. [SpiderMonkey measured](https://spidermonkey.dev/blog/2025/01/15/is-memory64-actually-worth-using.html) 10% to over 100% for that, depending on the program. The [measurement below](#how-big-and-how-fast) does not single that cost out.

`wasm32-unknown-unknown` is refused: the library is proved for a `usize` of 64 bits. It stays a goal of the RFC, after proofs of the library for 32 bits, and WASI after that. There is no date.

## Which engines run a module

| Engine | From version | Source | A module was run here |
|---|---|---|---|
| Chrome, also on Android | 133 | [release notes](https://developer.chrome.com/release-notes/133) | in Chromium 161.0, and the demo in Chrome 159 on Windows |
| Edge | 133 | [web features](https://web-platform-dx.github.io/web-features-explorer/features/wasm-memory64) | no |
| Firefox, also on Android | 134 | [SpiderMonkey](https://spidermonkey.dev/blog/2024/11/27/newsletter-firefox-132-134.html), [MDN's data](https://github.com/mdn/browser-compat-data/blob/main/webassembly/memory64.json) | in Firefox 162.0 |
| Safari, on macOS and iOS | 27.3 | [Apple's release notes](https://developer.apple.com/documentation/safari-release-notes/safari-27_3-release-notes) | **not tested** |
| Node.js | 24.0.0 | [release notes](https://nodejs.org/en/blog/release/v24.0.0) | in Node 24.19.0 |
| Deno | 2.2 | [webassembly.org](https://webassembly.org/features/) | no |
| Wasmtime | 30 | [webassembly.org](https://webassembly.org/features/) | in Wasmtime 52.0.1 |

Chromium and Firefox here are the builds that Playwright 1.66.1 ships, not the released browsers. Its WebKit 27.2 ran the module too, but it is not Safari.

An earlier version does not run a module at all: it refuses to compile it, with a `WebAssembly.CompileError`. A page should ask first and say so, as [the demo](../examples/wasm_ink/index.html) does:

```js
// A module of one empty memory with 64-bit addresses.
const memory64 = WebAssembly.validate(Uint8Array.of(0, 97, 115, 109, 1, 0, 0, 0, 5, 3, 1, 4, 0));
```

## What is proved, and what isn't

| | |
|---|---|
| Your source meets its contracts | Only if you check it with `rattle`'s proof steps. They read the crate as for x86-64 Linux: they take no `--target`. |
| `build_wasm` checks a contract or a proof | No. A WebAssembly build needs `--unproved`: nothing is proved on this target, and nobody has checked the contracts of `std` there. A crate with a false contract becomes a module too. |
| A `NAME.wasm.rt` file is checked | No. The proof steps read `NAME.rt` in its place, so what is only in the twin file is never checked. |
| The module does what the source says | No. Nothing proves the lowering to MIR for this target, O3's passes as they are used here, the writer of modules (`backend/wasm` and the instruction selection), the functions that the module has in place of the runtime, or the allocator that a module uses. |
| The functions of the host (imports) | Nothing is checked about them. |
| Node, a browser, Wasmtime | Trusted. |

So a contract that was proved says something about the source and, by the backend's theorem, about the x86-64 program. It does not carry over to the module. The tests compare modules with native programs, which finds mistakes and proves nothing.

## What it can do

- **The library's data types and text.** The cases in [`tests/wasm`](../tests/wasm) use sorting, `HashMap`, `BTreeMap`, `format!` with floats and text, `parse`, `Vec`, 128-bit integers and 128-bit lanes, and compare each number with the same program built natively.
- **Exports of numbers and pointers.** A function with arguments and results of integers, floats, `bool` and raw pointers becomes an export. A `u64`, a `usize` and a pointer are a `BigInt` to JavaScript. The module also exports `memory`, so a page can write what a function reads, and read what it wrote (the demo in [`examples/wasm_ink`](../examples/wasm_ink) draws from a pixel buffer that way).
- **Imports of numbers and pointers**, declared in the program (below).
- **Panics a page can read.** What a program writes to standard error is kept in the module's memory, the last 4096 bytes of it. The exports `report` and `report_bytes` give where.
- **A small allocator.** For this target `std` uses [`free_lists`](../library/free_lists) in place of `heap`, since there is one thread.

## What it cannot do

- **No system.** A call of the library that needs one answers as Rust's does without an operating system ([below](#std-without-an-operating-system)).
- **One thread.**
- **No exports that take a struct, a slice, text, a number of 128 bits or a generic.**
- **No program.** A module is written of a library. A crate with a `main` is refused, and so is a library that exports nothing.
- **`rattle` itself writes no module.** `rattle build --target wasm64-unknown-unknown` stops and names `build_wasm` (below): the code that writes modules has no proofs, and the programs that give a verdict don't reach it. The steps that read source (`bodies`, `mir`, `expand`, ...) take the target, and `object`, `link` and every step that makes or checks a proof refuse it.
- **No compiler package has it yet.** The release packages hold neither `build_wasm` nor the standard library for this target.

## Build a module of a library

What the module exports is written as in Rust:

```rust
#[unsafe(no_mangle)]
pub extern "C" fn add(a: u32, b: u32) -> u32 {
    a + b
}
```

The functions written `#[unsafe(no_mangle)]` or `#[unsafe(export_name = "..")]` with `extern "C"`, in any crate of the build but the library's, become the module's exports. The module also has `memory`, `report` and `report_bytes`.

In a package, `cargo rattle build --target wasm64-unknown-unknown` writes `target/wasm64-unknown-unknown/debug/NAME.wasm` of each library (`--release`: in `release/`). It needs `build_wasm` beside `rattle`, and the standard library built for the target (`.rti`, `.rtc` and `.rtb` files) in `std/wasm64-unknown-unknown/`; without them it says so.

`build_wasm` ([`compiler/cli/build_wasm`](../compiler/cli/build_wasm)) takes the words of `rattle build`: `--unproved`, `--crate-name`, `--output`, `--library-crates`, `--unchecked`, `--threads` and the crates. `-O3` and `--whole-program` say what it does anyway. `--baseline`, `--fuel`, `--profile`, `--no-fallback`, `--notes`, `-g`, `--incremental`, `--stack-size` and `--table-space` are refused.

## Call the host

A function of the host is declared as C's are:

```rust
unsafe extern "C" {
    fn host_double(number: u32) -> u32;
    fn host_sum(numbers: *const u32, count: usize) -> u64;
}
```

The module imports each such function that it calls, from the module `env` under its own name (`#[link_name]` changes it). A `usize`, a pointer and a reference arrive as numbers of 64 bits. A slice, text or a struct by value is refused. Imports from a named module are not possible yet: `#[link(wasm_import_module = "..")]` is refused. [`tests/wasm/imports`](../tests/wasm/imports/src/lib.rs) and [`imports.mjs`](../tests/wasm/imports.mjs) show both sides.

## How big and how fast

Measured on 25 December 2026, in one session, on a shared 64-core Linux machine under load (about 100), with four cores, Node 24.19.0 and Wasmtime 52.0.1. So a single time is rough. Before is the backend as it was for `wasm32`, after is the `wasm64` one, on the same programs.

Three programs built with `cargo rattle build --release`, the best of 9 runs:

| Program | Module, bytes | Node, ms | Wasmtime, ms (with its start) |
|---|---|---|---|
| `fib(35)` | 3792 → 3535 | 32.8 → 26.6 | 48.6 → 55.1 |
| `collatz(3000000)` | 3961 → 3706 | 613 → 585 | 672 → 683 |
| `sieve(20000000)` | 7072 → 6557 | 104 → 61 | 245 → 105 |

And the 19 cases of [`tests/wasm`](../tests/wasm), after divided by before, as the geometric mean: 0.84 in Node (from 0.26 to 1.22, the best of 7) and 0.77 in Wasmtime (from 0.37 to 1.17, the best of 5).

So `wasm64` was not slower here. This doesn't show that 64-bit addresses cost nothing: the `wasm32` state cut every address of 64 bits down to 32 before it used it, which is likely why it lost (not checked), and a `wasm32` made for a 32-bit `usize` would not do that.

## Try it

On Linux, with a compiler built from these sources (`./bootstrap.sh`, or `./bootstrap.sh build/rattle` with an older compiler to start with), and Node.js:

```sh
tests/wasm/run.sh build/rattle out/wasm      # the cases, natively and as a module, and `build_wasm`
tests/wasm/package.sh build/rattle out/pkg   # a compiler folder for `cargo rattle`, not a release package
examples/wasm_ink/build.sh build/rattle out/ink
python3 -m http.server -d out/ink            # then open http://localhost:8000/
```

`examples/wasm_ink` is a small picture in the browser, written in Rattle: two chemicals that feed and eat each other, 13.0 KB of module (5.8 KB with gzip) and 6 KB of page.

A compiler of other sources does not do: the program that writes the module reads the compiler's files.

## What CI checks

The Linux x86-64 job uses the compiler and `antt` from the same bootstrap. To run it after `./bootstrap.sh`, from `rattle/`, give it a new output directory:

```sh
tests/wasm/ci.sh build/rattle out-wasm
```

[tools.sh](../tests/wasm/tools.sh) fetches Node (V8), Wasmtime and `wasm-tools` at fixed versions and checks the SHA-256 of each archive before unpacking it. The only other downloads are [seven spec scripts](../tests/wasm/spec/README.md) at a fixed commit, also checked by SHA-256. Both engines run these tests of memory64, bulk memory and SIMD before the compiler tests. They check the engines, not Rattle.

- `run.sh` builds the same cases natively and as a module. Both engines must give the native numbers for every seed, including unsigned results above 2⁶³. The tests also check reports, traps, reads and copies across the memory boundary.
- `build_wasm` builds three libraries directly. `cargo rattle build --offline --target wasm64-unknown-unknown` builds them again against a packaged standard library, and builds the cases of `std` and `cfg`. Both engines check the values, the host callbacks, the slice through a pointer and the expected traps. Only Node checks the JavaScript types and the lists of imports and exports.
- For Ink, the engines compare frame checksums after seeding, stepping, touching the picture, adding a drop and starting again. This doesn't test the browser page.

[validate.sh](../tests/wasm/validate.sh) counts and validates every Rattle module under `out-wasm/modules`, including the nested `target/` directory. A malformed module or an empty set fails the job. To repeat just that check:

```sh
PATH="$PWD/out-wasm/tools/bin:$PATH" tests/wasm/validate.sh out-wasm/modules
```

These are tests, not a proof. They do not change the two known differences from Rust's `std` below.

## Other targets

Nothing for x86-64 Linux or Windows changes: their steps, outputs and tests are those of before. The target is a `Platform` in `driver`, which says which twin files a crate reads (`NAME.windows.rt`, `NAME.wasm.rt`) and which `#![targets]` name it counts as: WebAssembly reads as Linux, since its MIR is Linux's.

## `std` without an operating system

The target has none, and `std` does there what Rust's does on `wasm64-unknown-unknown`, which [`tests/wasm/std`](../tests/wasm/std) checks case by case: files, processes and the network give `ErrorKind::Unsupported`; the clock, `sleep`, a new thread and `process::id` panic; `process::exit` stops the module; standard output is lost and standard input is at its end; `RandomState`, which `HashMap` and `HashSet` use, takes two addresses as its keys, as Rust's does there: they are not random and can be worked out from the module, so a map has no protection against chosen keys. For keys that someone else picks, use `BTreeMap`, or a `BuildHasher` of your own with random keys from the host. A WebAssembly build needs `--unproved`: nothing is proved on this target, and nobody has checked the contracts of `std` there.

**Open, to be matched to Rust before the target counts as supported:**

- `env::temp_dir` gives `/tmp`, where Rust's panics.
- `env::vars` and `env::vars_os` give nothing, where Rust's panic.
