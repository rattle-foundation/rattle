# Platforms and proof levels

What a proof means on each platform, what CI promises there, and how the platform work fits together. The order of the work is in the [roadmap](../ROADMAP.md), and what runs today is in the [support tables](../README.md#platform-support). Issue numbers are those of [this project's tracker](https://github.com/rattle-foundation/rattle/issues).

A proof about a Rattle function holds on every target that its crate allows. A proof that the machine code does what the function says is written against one processor and one operating system, so each new target needs its own.

## How far a proof reaches

Each target row says how far its proofs reach.

| Level | What is proved | Reachable for |
|---|---|---|
| **A3** | The output bytes, against a processor model and a kernel model | Linux x86-64 today; Linux ARM64 and RISC-V in principle |
| **A2** | The output bytes, against a processor or VM model; calls into the OS are stated assumptions | WebAssembly + WASI, macOS, Windows, Android |
| **A1** | The program, down to its MIR; the backend or host runtime is trusted | iOS libraries, Python wheels, PTX, SPIR-V, StableHLO |
| **A0** | Nothing about output for it; the toolchain (`antt`, `rattle`) runs there | Any host AnTT builds on |

The step from source to MIR is trusted at every level (see [THREAT_MODEL.md](../rattle/docs/THREAT_MODEL.md)).

## Tiers

Borrowed from Rust's target tiers: a tier is a promise about what CI checks.

| Tier | Promise | Today |
|---|---|---|
| 1 | Every PR is tested on it, and a red `ci-ok` blocks the merge | Linux x86-64: the checks that the change reaches (`ci.yml`). The full landing gate and the macOS release build run only in a merge queue, which this project does not use yet ([#23](https://github.com/rattle-foundation/rattle/issues/23)) |
| 2 | Built by CI, on a schedule or when certain paths change; a red run blocks no PR | AnTT release build on Linux ARM64 and macOS arm64, nightly when `main` has changed (`platforms.yml`): a red one opens an issue. On Windows x86-64 and ARM64 the same, marked experimental, without an issue. The ARM64 model against a processor, on PRs and pushes to `main` that change `arm64-model/` (`arm64-oracle.yml`). The AnTT WebAssembly module, on PRs that change `antt/` and nightly (`wasm.yml`). The Windows compiler package, weekly (`windows-package.yml`) |
| 3 | May work; CI does not test it | Everything else below |

## Targets

| Target | Aim | Where |
|---|---|---|
| Linux x86-64 | A3 today | |
| Linux ARM64 | A3. First, the target gets a name end to end with the same x86 bytes as before (stage S1), then a processor model that runs beside real `ubuntu-24.04-arm` runners (S2), then stages S3 to S7 | [#31](https://github.com/rattle-foundation/rattle/issues/31) |
| WebAssembly and WASI | A2. It has a formal specification, no weak memory in a single thread, and it runs on free runners | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| Linux RISC-V (RV64GC) | A3 | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| macOS on Apple silicon; libraries for iOS and iPadOS | A2 on macOS, A1 for the libraries | [#32](https://github.com/rattle-foundation/rattle/issues/32) |
| Windows x86-64 and ARM64 | A2 | [#30](https://github.com/rattle-foundation/rattle/issues/30) |
| Android (`.so` with JNI) | A2 | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| Python and PyTorch: proved Rattle code in wheels and custom operators | A1 | [#43](https://github.com/rattle-foundation/rattle/issues/43) |
| Browser: JS and DOM calls, a UI library | A1: browser and system calls are trusted | [#38](https://github.com/rattle-foundation/rattle/issues/38) |

macOS, Windows, iOS and Android have no stable system-call ABI, so their models describe library calls (`libSystem`, `ntdll`, `kernel32`). That is why they stop at A2.

## GPUs and AI chips

No free runner has a GPU, so CI runs nothing on a GPU or an AI chip. For StableHLO, CI compiles the modules of [`stack/stablehlo`](../stack/stablehlo/README.md) with XLA on a CPU and compares each result with the crate's reference evaluator (`stablehlo-xla.yml`, on PRs and pushes to `main` that change `stack/stablehlo/`). For SPIR-V, no workflow installs a Vulkan driver, not even a CPU one such as lavapipe.

| Output | Reaches | Tracking |
|---|---|---|
| PTX | NVIDIA GPUs through NVIDIA's driver. CUDA-compatible, not a CUDA clone | [#41](https://github.com/rattle-foundation/rattle/issues/41) |
| SPIR-V | Vulkan and OpenCL drivers: AMD, Intel, Arm, mobile. Apple Metal only through a translation layer | [#41](https://github.com/rattle-foundation/rattle/issues/41) |
| AMD HIP / ROCm | AMD GPUs | [#41](https://github.com/rattle-foundation/rattle/issues/41) |
| StableHLO | Google TPU and AWS Trainium and Inferentia, through their compilers. The chips' own instruction sets are not public | [#42](https://github.com/rattle-foundation/rattle/issues/42) |

All of these are A1 at best: the GPU or accelerator compiler is trusted.

PTX runs on a GPU today: `emit_ptx` writes the kernels of a crate, [`stack/gpu`](../stack/gpu/README.md) launches them, and [`run_stack.sh`](../rattle/tests/ptx/run_stack.sh) compares their results with the CPU's on an NVIDIA GPU. It is run by hand, since CI has no GPU. [`stack/vulkan`](../stack/vulkan/README.md) also translates a subset of that PTX to SPIR-V; two such kernels have been run by hand, on one GPU.

## How the platform work fits together

1. **Processor models** (A64 [#31](https://github.com/rattle-foundation/rattle/issues/31), RV64 [#34](https://github.com/rattle-foundation/rattle/issues/34), wasm [#34](https://github.com/rattle-foundation/rattle/issues/34)) live in their own folders and can start now. They don't wait for stage S1 of #1.
2. **OS models**: split Linux into a neutral core plus arch layers (#31 stage S3), then Darwin and Windows.
3. **Relaxed memory**: ARM, RISC-V and GPUs are weaker than x86. Threads stay off on those targets until #31 stage S6 lands.
4. **Packaging**: Mach-O, PE/COFF, Android `.so` with JNI, iOS static libraries, wasm modules.
