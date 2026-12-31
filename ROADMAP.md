# Roadmap

Rattle is a programming language that proves your code does what you say it does. We build it from the inside out: first the core (the compiler, the language, the proofs and the library), then the tools around it, then more platforms, then the web stack. A step is done when the check in its "Done when" column passes, and that check is a test or a command that its issue names.

The page has no dates, because we promise none. What works today, feature by feature, is in the [functionality checklist](docs/project/FUNCTIONALITY-CHECKLIST.yaml), and [Platforms and proof levels](docs/platforms.md) says what each level means.

<sub><img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> Started&emsp;In review: a pull request is open&emsp;<img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> Free to take: comment on the issue, or open one</sub>

## Done

- The compiler builds itself on Linux x86-64, and its last two builds are byte for byte equal. The first recorded run took 2 h 28 min. The compiler of preview 2 was built from source on two machines, by two people, with the same bytes as the download ([the record](rattle/docs/bootstrap-linux.md)).
- A first program, built, run and timed against Rust ([the note](rattle/docs/hello-world-timing.md)).
- Rattle 0.1.0, as a download for Linux, Windows and macOS on Apple silicon: the compiler and AnTT, with a checksum for each archive ([the release page](https://github.com/rattle-foundation/rattle/releases/tag/v0.1.0)). It is early. The security bugs of the first preview are fixed, and others may be left. Windows programs run, and nothing about them is proved ([Rattle on Windows](rattle/docs/windows.md)).
- `cargo rattle`, the command half of a package manager ([stack/cargo-rattle](stack/cargo-rattle/README.md)). `cargo rattle prove` works from the download on Linux, on a machine with no checkout. With preview 3 it proved the package that `cargo rattle new` makes in 16 seconds on one processor the first time, and it refuses a false contract with status 101 and the goal named.
- `cargo rattle status` lists each function as proved, unproved, without a contract or foreign, and `cargo rattle build` ends with the counts and what is assumed. "Only tested" is not listed, because the tool can't know it ([#105](https://github.com/rattle-foundation/rattle/issues/105)).
- A refused proof shows values that break the contract, under the names of your code, where the compiler finds them ([#106](https://github.com/rattle-foundation/rattle/issues/106)).
- Editor support for proofs: the [language server](stack/lsp/README.md) shows errors, definitions, hover, completion and open proof goals, and offers an action that adds the compiler's answer to a goal. It is built from source and is in no release package yet.
- A web stack in [`stack/`](stack/README.md). It is tested. Proofs cover parts of `crypto` (a TLS 1.3 record opens to what was sealed for ChaCha20-Poly1305 and AES-128-GCM, AES and AES-GCM compute what FIPS 197 and SP 800-38D say, and in P-256 point addition and doubling, scalar multiplication, ECDSA verification and signing with a given `k` compute what their specifications say) and, in `http`, the request-head reader, where a request body ends and the chunked decoder.

## Now: the core

The compiler, the language, the proofs and the library come first. Everything else waits for them.

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Known compiler faults.** Every known way to get a wrong verdict is fixed, or the compiler refuses the program. | Each [known hole](rattle/docs/THREAT_MODEL.md#known-holes) and [known front-end bug](rattle/docs/THREAT_MODEL.md#known-bugs-in-the-front-end) has a test under `rattle/tests` that shows the fix or the refusal, and its entry leaves the threat model. | [#1](https://github.com/rattle-foundation/rattle/issues/1) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Proofs on every change.** A broken proof turns a pull request red. | A workflow builds `//compiler:proved` and `//compiler:verdicts` on every change to the compiler, the library or AnTT, and the long Linux landing gate is a required check. Today CI asks Bazel which tests and proofs a change reaches and runs them in shards. The proofs of `crypto` and `http` run in the nightly run, and the landing gate is not run on a pull request. | [#23](https://github.com/rattle-foundation/rattle/issues/23) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Source checked against MIR.** A proof is about your source, not only about the compiler's own form of it. | The [source check](rfcs/0000-source-validation.md) accepts functions with loops, calls and `match`, and one command prints how many functions of `core` and `std` it covers. Not on `main` yet: the first pull request was closed as too large to review. | [#7](https://github.com/rattle-foundation/rattle/issues/7) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A second proof checker.** One checker bug cannot pass a false proof. | A second checker, written in Rattle with no AnTT code, has its contracts proved and accepts all of AnTT's library. Today it accepts 22,051 of the 22,085 items of AnTT's library, and no theorem connects its typing code to its rules yet. | [#8](https://github.com/rattle-foundation/rattle/issues/8) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Prove without Bazel.** `cargo rattle prove` works with an installed compiler. | CI builds the proof kit from a commit and runs `prove` on a true package, a false one and one with an open goal, and fails if an answer changes. On Linux a machine with no checkout already proves and refuses as asked, and a weekly workflow checks that with the published package, not yet with a kit built from a commit. On Windows the proof kit is a separate optional download of 0.1.0, and it proves the program for Linux, not the `.exe`. | [#15](https://github.com/rattle-foundation/rattle/issues/15) |

## Next: more of the language, then the tools

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A proved standard library.** Every public function says what it does. | Every public function of `std` has a contract. | [#17](https://github.com/rattle-foundation/rattle/issues/17) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Missing Rust features.** Rust programs port without hitting a gap. | Procedural macros, `asm!`, unions, async closures and the rest of the [tracked list](rattle/docs/REFERENCE.md) work or are refused with a clear error. | [#33](https://github.com/rattle-foundation/rattle/issues/33) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A language reference.** One text says what each construct means. | Each construct has an entry, and a public test suite holds any compiler to it. Today 15 pages with 212 statements are written, each tested; crates and packages, collections other than `Vec`, async, threads and macros are still to write. | [#104](https://github.com/rattle-foundation/rattle/issues/104) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Debugger.** Step through a Rattle program. | `gdb` steps through a test program line by line, shows an integer local and prints a backtrace of three nested calls. Today `rattle build --unproved -g` writes line tables per function and, without `-O3`, unwind tables; a gdb test that is run by hand checks breakpoints and backtraces. Stepping inside a function and locals are missing. | [#27](https://github.com/rattle-foundation/rattle/issues/27) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Try a proof in the browser.** Nothing to install. | One static page checks a small AnTT proof in the browser and shows an open goal or error where it occurs. The [page](https://rattlefoundation.org/check/) checks a right and a wrong theorem; the example with an open goal, a test in CI and the download size are missing. | [#48](https://github.com/rattle-foundation/rattle/issues/48) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Packages.** You publish and add a package by name. | This project runs a package index and its website, and `cargo rattle search`, `add` and `publish` work against them. `search`, `add` and `lock` work with the download and the index of [maraca](https://maraca.dev), a registry that others run (`--index https://maraca.dev/rattle-index/`). They have no default index, and this project runs none yet. | [#28](https://github.com/rattle-foundation/rattle/issues/28) |

## Platforms

A proof about your program holds on every platform that its crate allows. A proof about the machine code needs a model of that processor and system.

| Platform | Today | Next | Issue |
|---|---|---|---|
| Linux x86-64 | Proved down to the machine code | Keep it so | |
| Windows x86-64 | A compiler preview, cross-built from Linux, in the 0.1.0 download as `rattle-x86_64-windows.zip`. Its programs run, unproved | A `rattle.exe` that CI builds and tests; proofs for Windows programs, on the model in `win-model/` | [#288](https://github.com/rattle-foundation/rattle/issues/288), [#30](https://github.com/rattle-foundation/rattle/issues/30) |
| macOS on Apple silicon | AnTT runs. A compiler preview is in the 0.1.0 download as `rattle-aarch64-macos.tar.gz`. Its programs run, and no proof covers them | Proofs that reach the Mac executable | [#787](https://github.com/rattle-foundation/rattle/issues/787) |
| Linux ARM64 | AnTT builds | A processor model (a part exists in `arm64-model/`, and nested calls and returns are [checked against real hardware](https://github.com/rattle-foundation/rattle/pull/293)), then a backend | [#31](https://github.com/rattle-foundation/rattle/issues/31) |
| WebAssembly, RISC-V, Android, iOS, bare metal | WebAssembly has a design: [the RFC](rfcs/0000-wasm-target.md). The others are planned | A processor model and a first program for each | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| GPUs, AI chips and Python | A model of NVIDIA PTX is in `ptx-model/`; the compiler writes PTX kernels and [`stack/gpu`](stack/gpu/README.md) launches them. The PTX of a kernel is translated to SPIR-V for Vulkan, and StableHLO text runs with XLA. A Python wheel is built and tested in CI | A proved kernel; Metal, AMD and OpenCL | [#41](https://github.com/rattle-foundation/rattle/issues/41), [#43](https://github.com/rattle-foundation/rattle/issues/43) |

## After the core

These parts are in the tree and work today. They get new work once the core allows it.

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Proofs for the web stack.** TLS, HTTP and `db` are tested; some parts are proved. | More of `crypto`, `tls` and `http` have theorems. Today parts of `crypto` do (see Done), and `http` has the request-head reader, where a request body ends and the chunked decoder. Of X25519 the function of RFC 7748 is proved; its public key, shared secret and zero check are tested only. On x86-64 Linux, the P-256 code for point addition and doubling, scalar multiplication, ECDSA verification and signing with a given `k` is proved to compute what its specification says, where that code's preconditions hold, and for points of the curve the addition formula is proved to give a commutative group. | [#35](https://github.com/rattle-foundation/rattle/issues/35) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Front end, backend and cloud.** The libraries in [`stack/`](stack/README.md). | The parts that the [README](README.md#language-libraries-and-tools) lists as being built are finished and tested. | [#35](https://github.com/rattle-foundation/rattle/issues/35) |

## Later: a language others can depend on

- **Version 1.0 with a promise.** Code that builds with 1.0 builds with every later 1.x version. Larger changes come as editions, as in Rust.
- **Windows and ARM64 proved** as far as their systems allow ([#30](https://github.com/rattle-foundation/rattle/issues/30), [#31](https://github.com/rattle-foundation/rattle/issues/31)).
- **Evidence for audits.** A report of what a program proves, what it assumes and what was only tested, in a form that a safety or security review can use.

## What we don't plan

- Intel Macs, 32-bit x86 and 32-bit ARM.
- A weaker check to make something pass, on any platform.

## Take a step

Comment on an issue to say you take it, or open one for a goal that has none. [CONTRIBUTING.md](CONTRIBUTING.md) says how a change gets in. Big designs start as an [RFC](rfcs/README.md).
