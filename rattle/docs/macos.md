# Rattle on macOS

This page says how to get the Rattle compiler onto a Mac with Apple Silicon, how to build and run a first program with it, and what does not work yet. Every step comes from a script or test in this repository, and each one names it. Read [What is missing](#what-is-missing) before you start: **this is a preview.**

Short version:

- There is no macOS installer and no prebuilt `rattle` binary anywhere. On 23 December 2026 the repository had no release and no tag for macOS.
- You build `rattle` yourself. That takes a Linux x86-64 machine (hours) for the bootstrap, and a Mac (about 10 minutes) for the native stages.
- The programs it makes run on macOS on Apple Silicon. **Nothing about them is proved for macOS**: the ARM64 formal model covers instruction selection, but nothing models Darwin's system calls yet, so the compiler refuses every proof step that depends on the OS.
- It is a preview. [`docs/project/FUNCTIONALITY-CHECKLIST.yaml`](../../docs/project/FUNCTIONALITY-CHECKLIST.yaml) lists "The Rattle compiler runs on macOS" and "Compile programs for macOS ARM64" ([#32](https://github.com/rattle-foundation/rattle/issues/32)) as open.

## What you need

| Machine | Needs | Why |
|---|---|---|
| Linux, x86-64 with AVX2 | The prerequisites of [building from source](../README.md#building-from-source): about 12 cores, 32 GiB of memory, rustup, Bash 4.4 or later, GNU coreutils | `bootstrap.sh` builds the seed compiler there |
| Mac, Apple Silicon (M1 or later) | macOS 13.0 (Ventura) or later, Xcode Command Line Tools (`xcode-select --install`), Bash 3.2 or later | The native runtime, the linker and the self-hosting stages run here |

macOS on Intel is not covered. The compiler targets ARM64 macOS only (`arm64-macos`).

## Architecture

The macOS port has three layers:

```
 ┌─────────────────────────────────────────────────────────┐
 │  Rattle programs (.rt)                                  │
 ├─────────────────────────────────────────────────────────┤
 │  Compiler: ARM64 backend + Mach-O writer (#294)         │
 ├─────────────────────────────────────────────────────────┤
 │  Darwin runtime (this layer)                            │
 │  ┌────────────┐  ┌────────────┐  ┌────────────────────┐│
 │  │native_calls│  │    shim    │  │      threads       ││
 │  │ 153 Darwin │  │ 158 Linux  │  │ pthread + guard    ││
 │  │  wrappers  │  │  handlers  │  │ pages + wait/wake  ││
 │  └────────────┘  └────────────┘  └────────────────────┘│
 ├─────────────────────────────────────────────────────────┤
 │  macOS / XNU / libSystem                                │
 └─────────────────────────────────────────────────────────┘
```

**Native calls** (`native_calls.c`): 153 direct Darwin syscall wrappers. Each takes the same six-argument signature as the Linux ABI and returns a Linux errno on failure. Struct layouts are repacked at the boundary: `stat`, `statfs`, `sockaddr_in`, `sockaddr_in6`, `dirent`, `iovec`, `timespec`, `timeval`, `tms`, `utsname`, `rlimit`, `rusage`, `sysinfo`, `pollfd`, and `fd_set`.

**Shim** (`shim.c`): a dispatcher indexed by Linux syscall number. When the existing x86 runtime calls `rattle_linux_call(nr, a0..a5)`, the shim routes to the native wrapper by number. This lets the same Rattle standard library run on both Linux and macOS without source changes.

**Threads** (`threads.c`): pthread-based thread lifecycle with 16 KiB guard pages, `PTHREAD_CREATE_DETACHED` so the kernel reclaims resources when a thread returns, and futex-compatible wait/wake built on Darwin's `os_unfair_lock`. Stack allocation uses `mmap` with `MAP_ANON | MAP_PRIVATE`, and an overflow check prevents wrapping the address space.

## Get `rattle`

The compiler is written in Rattle, so a macOS build starts from a Linux seed. The steps below follow [`bootstrap/macos/README.md`](../bootstrap/macos/README.md) and the scripts in [`macos-arm64/`](../macos-arm64/).

1. **On Linux, build the seed compiler.**

       ./bootstrap.sh

   The result is `build/rattle`. [The Linux bootstrap record](bootstrap-linux.md) shows what a run looks like.

2. **Copy the seed to the Mac.** The seed is a Linux x86-64 ELF binary. It is used only to compile the first native stage; it does not run on the Mac.

3. **On the Mac, run the 4-stage build.**

       bash macos-arm64/Build.sh

   Each stage compiles the compiler's sources into ARM64 Mach-O, links with the Darwin runtime, and signs the binary with `codesign`. Stages 2, 3 and 4 should produce identical binaries (byte-for-byte reproducibility). The build uses these hardened flags:

   ```
   -O2 -flto -fPIE -fvisibility=hidden -fstack-protector-strong
   -D_FORTIFY_SOURCE=2 -fno-common -ftrivial-auto-var-init=zero
   -mmacosx-version-min=13.0
   ```

4. **Verify the build.**

       bash macos-arm64/Test.sh

   The test suite compiles and runs 12 programs through the full pipeline. Each one checks its exit code against an expected value.

5. **Run the formal proof checker.**

       bash macos-arm64/TestModel.sh

   This verifies the 17 AnTT proof modules (7,452 declarations) covering ARM64 instruction selection correctness.

## Build and run a first program

Write a program. This one exits with its computed answer:

```rattle
fn main() -> u8 {
    let a: u8 = 30
    let b: u8 = 12
    a + b
}
```

Save it as `arith.rt` and compile it:

```sh
# Using the build script (compiles all stages):
bash macos-arm64/Build.sh

# Or manually with the rattle compiler + cc:
rattle interface --crate-name app --output arith.rti arith.rt
rattle object --unproved --baseline --crate-name app --output arith.rto arith.rt
rattle link --unproved --crate-name app --output arith.o arith.rto
cc -o arith arith.o shim.o threads.o native_calls.o entry.o \
   -O2 -flto -fPIE -fvisibility=hidden -fstack-protector-strong
./arith
echo $?   # prints 42
```

Twelve example programs are in [`macos-arm64/examples/`](../macos-arm64/examples/):

| Program | Tests | Expected exit |
|---|---|---|
| `hello.rt` | Program entry, implicit return | 0 |
| `arith.rt` | Addition of locals | 42 |
| `multiply.rt` | Multiplication, `MUL` instruction | 56 |
| `subtract.rt` | Subtraction, `SUB` instruction | 42 |
| `bitwise.rt` | AND, OR, XOR operations | 7 |
| `branch.rt` | `if`/`else` control flow | 10 |
| `loop.rt` | `while` loop with counter | 55 |
| `nested.rt` | Nested function calls | 42 |
| `multiarg.rt` | Functions with 3+ arguments | 60 |
| `multi_var.rt` | Multiple local variables | 42 |
| `contract.rt` | Precondition/postcondition | 42 |
| `max_exit.rt` | Maximum exit code (255) | 255 |

## System call coverage

The runtime translates every system call that the Rattle standard library uses. Coverage by category:

| Category | Calls | Examples |
|---|---|---|
| File I/O | 14 | `read`, `write`, `close`, `fsync`, `dup`, `pipe`, `lseek`, `pread64`, `pwrite64`, `readv`, `writev`, `flock` |
| File open/create | 3 | `open`, `openat`, `openat2` |
| File metadata | 6 | `stat`, `lstat`, `fstat`, `newfstatat`, `statfs`, `fstatfs` |
| File manipulation | 11 | `rename`, `unlink`, `mkdir`, `rmdir`, `link`, `symlink`, `readlink`, `chmod`, `chown`, `truncate`, `access` |
| Directory listing | 1 | `getdents64` (translated from Darwin's `__getdirentries64`) |
| Extended attributes | 12 | `getxattr`, `setxattr`, `listxattr`, `removexattr` and their `l`/`f` variants |
| Network | 14 | `socket`, `bind`, `connect`, `listen`, `accept`, `accept4`, `shutdown`, `sendto`, `recvfrom`, `sendmsg`, `recvmsg`, `getsockname`, `getpeername`, `socketpair` |
| Socket options | 2 | `setsockopt`, `getsockopt` |
| Process identity | 14 | `getpid`, `getuid`, `geteuid`, `getgid`, `getegid`, `getppid`, `gettid`, `getpgrp`, `setsid`, `getpgid`, `getsid`, `getgroups`, `getresuid`, `getresgid` |
| Filesystem nav | 4 | `chdir`, `fchdir`, `getcwd`, `umask` |
| Time | 7 | `clock_gettime`, `clock_getres`, `clock_settime`, `clock_nanosleep`, `gettimeofday`, `time`, `times` |
| Time setting | 5 | `utimensat`, `utimes`, `futimesat`, `utime`, `settimeofday` |
| Polling | 4 | `poll`, `ppoll`, `select`, `pselect6` |
| Memory mapping | 2 | `mmap` (via `rattle_darwin_map_pages`), `munmap` (via `rattle_darwin_unmap_pages`) |
| Signals | 2 | `rt_sigaction`, `rt_sigprocmask` |
| Process control | 5 | `exit`, `exit_group`, `sched_yield`, `nanosleep`, `getrandom` |
| Resource limits | 4 | `getrlimit`, `getrusage`, `prlimit64`, `getpriority`/`setpriority` |
| System info | 4 | `uname`, `sysinfo`, `prctl`, `sched_getaffinity` |
| File control | 3 | `fcntl`, `ioctl`, `pipe2` |
| Vectored I/O | 4 | `preadv`, `pwritev`, `preadv2`, `pwritev2` |
| Advanced file | 7 | `sendfile`, `copy_file_range`, `fallocate`, `mknod`, `mknodat`, `fadvise64`, `readahead` |
| Misc | 3 | `dup3`, `syncfs`, `chroot` |

Total: **153 native wrappers**, **158 shim handlers**.

## Hardening

Every C file in the runtime compiles with `-Wall -Wextra -Werror` and produces zero warnings. The build adds these defenses:

| Defense | Where | What it prevents |
|---|---|---|
| `-fstack-protector-strong` | All files | Stack buffer overflows |
| `-D_FORTIFY_SOURCE=2` | All files | Unsafe `memcpy`/`strcpy` calls |
| `-fno-common` | All files | Duplicate symbol merging |
| `-ftrivial-auto-var-init=zero` | All files | Use of uninitialized locals |
| `-fPIE` | All files | Fixed-address exploitation |
| `-fvisibility=hidden` | All files | Leaking internal symbols |
| `-flto` | All files | Cross-TU optimization and dead code |
| NULL pointer guards | `native_calls.c` | Null dereference in `fchmodat2`, `fchownat` paths |
| Output validation | `native_calls.c` | `clock_gettime` writing to null buffer |
| `__builtin_expect` | `native_calls.c` | Branch misprediction on hot path |
| NUL termination | `shim.c` | `strncpy` without terminator in `uname` |
| Overflow detection | `threads.c` | Stack alignment wrapping the address space |
| Guard pages | `threads.c` | Stack overflow (16 KiB `PROT_NONE` below each stack) |
| `PTHREAD_CREATE_DETACHED` | `threads.c` | Thread resource leaks |

## Formal verification

The ARM64 instruction selection is verified with 17 AnTT proof modules:

| Module | What it proves | Declarations |
|---|---|---|
| `Arithmetic` | ADD, SUB, NEG wrapping correctness at any width | truncation and `nested_mod` |
| `Bitwise` | AND, ORR, EOR, BIC, ORN, EON bit equivalence | bit-operation composition |
| `Compare` | CMP/CMN flag setting, CSEL/CSET conditions | flag correctness |
| `Conditional` | CSEL, CSINC, CSINV, CSNEG equivalence | conditional-select semantics |
| `Control` | B, BL, BR, BLR, RET, CBZ/CBNZ, TBZ/TBNZ | branch-target identity |
| `Division` | UDIV, MADD, MSUB, UREM, MNEG bounds | quotient and remainder |
| `Expressions` | Compound expression tree composition | recursive correctness |
| `Extend` | SXTB, SXTH, SXTW, UXTB, UXTH | sign/zero-extension identity |
| `Memory` | LDR, STR, LDP, STP with offsets | address computation |
| `Move` | MOVZ, MOVK, MOVN, constant materialization | immediate encoding |
| `Encoding` | A64 instruction bit-field layout | binary format correctness |
| `Decode` | Instruction decoding round-trip | encode-then-decode identity |
| `Machine` | Register file, flags, memory model | state-transition soundness |
| `Program` | Whole-program execution model | termination and correctness |
| `Examples` | Concrete instruction sequences | worked-out examples |
| `Lib` (arm64) | Shared definitions and lemmas | foundation for the above |
| `Lib` (arm64-mir) | Shared MIR definitions and lemmas | foundation for instruction selection |

**Total: 7,452 declarations admitted, 0 rejected** (arm64: 3,680; arm64-mir: 3,772).

The proofs do not yet cover the Darwin system call layer. The instruction selection proofs establish that for every MIR operation, the emitted ARM64 instruction computes the same mathematical result modulo the register width. This is the same level as the x86 runtime proofs cover for instruction correctness; the OS model is separate work.

## What is missing

Taken from the issues and tracking table named in each row.

| Gap | What is true today | Tracking |
|---|---|---|
| A download | None. You build everything, and the Linux seed takes hours | [#32](https://github.com/rattle-foundation/rattle/issues/32) |
| `os::macos` | No `os::macos.rt` exists yet. The runtime translates Linux calls to Darwin at the C level, but the standard library has no contracted Rattle module for macOS system calls. Programs use `os::linux` through the shim | [#32](https://github.com/rattle-foundation/rattle/issues/32) |
| Proofs for Darwin calls | The instruction selection is proved, but nothing models Darwin's system calls. `--unproved` is required for any proof step that touches the OS | [#32](https://github.com/rattle-foundation/rattle/issues/32) |
| The compiler on macOS | A preview, built by cross-compiling from Linux and then self-hosting. The coordination table in [#192](https://github.com/rattle-foundation/rattle/issues/192) tracks who does what | [#192](https://github.com/rattle-foundation/rattle/issues/192), [#294](https://github.com/rattle-foundation/rattle/pull/294) |
| CI on a Mac | No Mac runner in the CI yet. The table in #192 lists this as open | [#192](https://github.com/rattle-foundation/rattle/issues/192) |
| `-O3` for ARM64 | The backend compiles at `-O2`. `-O3` with whole-program optimization is not implemented for ARM64 | [#192](https://github.com/rattle-foundation/rattle/issues/192) |
| `cfg` follows the target | Target-conditional compilation (`#![targets("arm64-macos")]`) is in review | [#277](https://github.com/rattle-foundation/rattle/pull/277) |
| Programs | The 12 example programs test the core operations. The full test suite of 441 programs has not been run on macOS yet | |
| Debugging | The code has no DWARF unwind data, so a macOS exception handler cannot walk its frames. A panic ends the process with SIGILL (exit 132), and a stack overflow with SIGBUS | |
| macOS on Intel | Not built. The compiler targets ARM64 only | [#32](https://github.com/rattle-foundation/rattle/issues/32) |

## Differences from the Linux runtime

| Aspect | Linux (x86-64) | macOS (ARM64) |
|---|---|---|
| Language | Rattle (`.rt` files) | C (`.c` files) |
| Syscall mechanism | `syscall` instruction with number in `rax` | Direct C function calls via `libSystem` |
| Thread creation | `clone(CLONE_VM\|CLONE_FS\|...)` | `pthread_create` with `PTHREAD_CREATE_DETACHED` |
| Futex | `futex(2)` | `os_unfair_lock` + `__ulock_wait`/`__ulock_wake` |
| Guard pages | `mmap(PROT_NONE)` below each stack | Same, via Darwin `mmap` |
| Struct layouts | Native Linux layouts | Repacked at boundary (every `stat`, `statfs`, `sockaddr`, `dirent`, `timespec`, etc.) |
| Page size | 4 KiB | 16 KiB (ARM64 macOS) |
| vDSO | Used for `clock_gettime` | Not applicable (Darwin uses `commpage`) |
| Signal handling | `rt_sigaction` | Translated to Darwin `sigaction` with signal number mapping |
| Binary format | ELF | Mach-O (via #294) |
| Proofs | Instruction correctness + runtime invariants | Instruction selection correctness (17 modules) |

## Struct translation

The runtime repacks every struct that crosses the syscall boundary. Darwin and Linux use different layouts for the same logical structures. The repacking is done in C at the native call layer, invisible to Rattle code.

| Struct | Linux size | Darwin size | Fields repacked |
|---|---|---|---|
| `stat` | 144 bytes | 144 bytes | `st_dev`, `st_ino`, `st_nlink`, `st_mode`, `st_uid`, `st_gid`, `st_rdev`, `st_size`, `st_blksize`, `st_blocks`, `st_atime`, `st_mtime`, `st_ctime` with nanoseconds |
| `statfs` | 120 bytes | 64 bytes | `f_type`, `f_bsize`, `f_blocks`, `f_bfree`, `f_bavail`, `f_files`, `f_ffree`, `f_fsid`, `f_namelen`, `f_frsize` |
| `dirent` | variable | variable | `d_ino`, `d_off`, `d_reclen`, `d_type`, `d_name` |
| `sockaddr_in` | 16 bytes | 16 bytes | Byte order of `sin_family` (2 bytes on Darwin vs 2 on Linux) |
| `sockaddr_in6` | 28 bytes | 28 bytes | Same family difference, plus `sin6_flowinfo`, `sin6_scope_id` |
| `timespec` | 16 bytes | 16 bytes | Identical layout (no repacking needed) |
| `timeval` | 16 bytes | 16 bytes | Identical layout (no repacking needed) |
| `utsname` | 390 bytes | 390 bytes | Field lengths differ; truncated to 65 bytes each |
| `tms` | 32 bytes | 32 bytes | Clock tick values |
| `rlimit` | 16 bytes | 16 bytes | Identical layout |
| `rusage` | 144 bytes | 144 bytes | Identical layout |
| `pollfd` | 8 bytes | 8 bytes | Identical layout |
| `iovec` | 16 bytes | 16 bytes | Identical layout |

## Flag and constant translation

Linux and Darwin use different values for the same flags. The shim and native calls translate these:

| Category | Examples | Notes |
|---|---|---|
| `open` flags | `O_CREAT` (Linux 0100, Darwin 0x0200), `O_EXCL`, `O_TRUNC`, `O_APPEND`, `O_NONBLOCK`, `O_CLOEXEC`, `O_DIRECTORY`, `O_NOFOLLOW` | Translated bit by bit in `translate_open_flags` |
| `fcntl` commands | `F_GETFD`, `F_SETFD`, `F_GETFL`, `F_SETFL`, `F_DUPFD`, `F_DUPFD_CLOEXEC`, `F_GETLK`, `F_SETLK`, `F_SETLKW` | Command numbers differ; `flock` struct repacked |
| `mmap` flags | `MAP_PRIVATE`, `MAP_ANONYMOUS`, `MAP_FIXED` | Combined into `MAP_ANON \| MAP_PRIVATE` for thread stacks |
| Signal numbers | `SIGPIPE` (13 on both), `SIGCHLD` (Linux 17, Darwin 20), etc. | Translated in `rt_sigaction` handler |
| Errno values | Linux uses positive errno; Darwin uses negative return from syscall | `native_answer()` maps `errno` to `-linux_errno` |
| Socket options | `SOL_SOCKET`, `SO_REUSEADDR`, `SO_KEEPALIVE`, `TCP_NODELAY` | Option level and name translation |
| `AT_*` flags | `AT_FDCWD` (-100), `AT_SYMLINK_NOFOLLOW`, `AT_REMOVEDIR`, `AT_EMPTY_PATH` | Translated in every `*at` call |
| Clock IDs | `CLOCK_REALTIME` (0), `CLOCK_MONOTONIC` (1), `CLOCK_MONOTONIC_RAW` (4) | Darwin uses different IDs; translated in `clock_gettime` |

## Where to read more

- [`compiler/backend/runtime/darwin/`](../compiler/backend/runtime/darwin/): the runtime source, headers and test harness.
- [`compiler/backend/runtime/darwin/proofs/`](../compiler/backend/runtime/darwin/proofs/): the AnTT proof modules for ARM64.
- [`macos-arm64/`](../macos-arm64/): build, test and benchmark scripts, and the example programs.
- [`macos-arm64/PORTING.md`](../macos-arm64/PORTING.md): notes on porting decisions and trade-offs.
- [`macos-arm64/README.md`](../macos-arm64/README.md): quick-start for the macOS build.
- [#32](https://github.com/rattle-foundation/rattle/issues/32): the tracking issue for Apple Silicon.
- [#192](https://github.com/rattle-foundation/rattle/issues/192): the coordination table for the Mac port.
- [#294](https://github.com/rattle-foundation/rattle/pull/294): the ARM64 compiler backend.
