# ARM64 macOS Backend for Rattle

Native ARM64 (AArch64) macOS support for the Rattle verified compiler.

## Overview

This port enables Rattle to compile programs on Apple Silicon (M1–M4) Macs, producing native
Mach-O arm64 executables. The compiler bootstraps itself through 5 stages on ARM64 macOS,
with stages 4 and 5 byte-identical (proving the bootstrap is a fixed point).

### Architecture

The port has three layers:

```
┌─────────────────────────────────────────────────────┐
│  Backend: compiler/backend/arm64/                   │
│  - assembler/src/instruction.rt  (x86-shaped ISA)   │
│  - assembler/src/encode.rt       (x86 → A64 words)  │
│  - assembler/src/machine.rt      (float, wide, lock) │
│  - assembler/src/flags.rt        (NZCV ↔ x86 flags) │
│  - encode/src/                   (A64 encoding lib)  │
├─────────────────────────────────────────────────────┤
│  Runtime: compiler/backend/runtime/darwin/           │
│  - entry.c          (program entry, stack setup)     │
│  - shim.c           (Linux ABI → Darwin syscalls)    │
│  - native_calls.c   (221 direct syscall wrappers)    │
│  - threads.c        (pthreads for Rattle tasks)      │
│  - native_calls.h   (wrapper declarations)           │
├─────────────────────────────────────────────────────┤
│  Mach-O Linker: compiler/backend/link/src/macho/     │
│  - ARM64 relocations (Branch26, AdrpAdd, Page21...)  │
│  - Ad-hoc code signing (required on ARM64 macOS)     │
│  - 16KB page alignment                               │
└─────────────────────────────────────────────────────┘
```

### Key Design Decision: x86-Shaped Instructions

The ARM64 backend reuses the **same instruction types** as the x86 backend (`Register::Rax`,
`AluOp::Add`, etc.). The `encode.rt` module translates these x86-shaped instructions into A64
machine words. This means the entire backend above the assembler (MIR lowering, register
allocation, the Quick and O3 code generators) needs **no change** for ARM64.

The register mapping (encode.rt:107–125):

| x86 | ARM64 | Role |
|-----|-------|------|
| Rdi | X0 | Arg 0 |
| Rsi | X1 | Arg 1 |
| Rdx | X2 | Arg 2 |
| Rcx | X3 | Arg 3 |
| R8  | X4 | Arg 4 |
| R9  | X5 | Arg 5 |
| Rax | X6 | Return value |
| R10 | X7 | Temp |
| R11 | X8 | Temp |
| Rbx | X19 | Callee-saved |
| R12 | X20 | Callee-saved |
| R13 | X21 | Callee-saved |
| R14 | X28 | Callee-saved |
| R15 | X27 | Callee-saved |
| Rbp | X29 | Frame pointer (mandatory on Darwin) |
| Rsp | SP (31) | Stack pointer |

X16/X17 are scratch. X18 is reserved (Darwin TLS). X30 is LR (saved/restored by PushFrame/PopFrame).

## Building

### Prerequisites

- macOS 13+ (Sonoma/Sequoia)
- Apple Silicon Mac (M1 or later)
- Xcode Command Line Tools (`xcode-select --install`)

### Bootstrap from seed

```bash
export RATTLE_TARGET=aarch64-macos
source bootstrap/mac-env.sh
./bootstrap.sh /path/to/rattle-seed
```

### Bootstrap from scratch (~4–6 hours)

```bash
export RATTLE_TARGET=aarch64-macos
source bootstrap/mac-env.sh
./bootstrap.sh
```

### Compile a program

```bash
bash macos-arm64/Build.sh myprogram.rt --run
```

## Testing

```bash
# End-to-end tests (12+ checks)
bash tests/arm64/check.sh

# Native syscall C tests (443 tests)
bash macos-arm64/Test.sh

# AnTT model verification
bash macos-arm64/TestModel.sh
```

## Formal Model

The `arm64-model/` directory contains AnTT formal specifications:

- **arm64/** — A64 instruction encoding, decoding, and machine semantics
- **arm64-mir/** — Proofs that MIR → A64 instruction selection is correct

The proofs cover arithmetic (add, sub, mul, div), comparison (all 6 unsigned + 6 signed
conditions), bitwise operations (and, or, xor, shifts, not), and expression tree composition.

## Limitations

- **Baseline codegen only**: The Quick and O3 code generators emit x86 instructions and are
  not yet ported. All ARM64 builds use `Config::baseline()` regardless of the requested
  optimization level. See `compiler/cli/rattle/src/config.rt` for the TODO(arm64) markers.

- **No NEON vectorization**: The baseline codegen does not use SIMD instructions. Apple Silicon
  supports NEON (128-bit) but not SVE.

- **Binary size**: 109 MB, same as x86. This is inherent to Rattle's design (embedded proofs).

- **AnTT proofs**: 2 proof stubs exist for ARM64 runtime routines; 194+ routines still need
  proofs. The arm64-model provides the formal framework; filling in all proofs is future work.

## Native Syscall Wrappers

The 221 native wrappers in `native_calls.c` bypass the shim dispatcher for performance:

- **Tier 1** (I/O): read, write, open, close, lseek, pread, pwrite
- **Tier 2** (Files): stat, fstat, rename, unlink, mkdir, rmdir, opendir, readdir
- **Tier 3** (Process): fork, execve, waitpid, getpid, kill
- **Tier 4** (Network): socket, bind, listen, accept, connect, send, recv
- **Tier 5** (System): mmap, mprotect, munmap, getrandom, clock_gettime

Calls without a native wrapper automatically fall back to the shim (guaranteed).

## Files

| Path | Description |
|------|-------------|
| `compiler/backend/arm64/` | A64 assembler and encoder |
| `compiler/backend/runtime/darwin/` | C runtime (entry, shim, native calls, threads) |
| `compiler/backend/runtime/src/macos_arm64/` | Rattle runtime (.rt files) |
| `compiler/backend/link/src/macho/` | Mach-O linker with ARM64 relocations |
| `arm64-model/` | AnTT formal model and MIR proofs |
| `macos-arm64/` | Build/test scripts and example programs |
| `tests/arm64/check.sh` | Comprehensive end-to-end test suite |
| `bootstrap/steps.sh` | Bootstrap pipeline (supports aarch64-macos target) |
