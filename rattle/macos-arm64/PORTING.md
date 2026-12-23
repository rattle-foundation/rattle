# ARM64 macOS Porting Notes

Technical decisions, ABI differences, and implementation details for the ARM64 macOS port.

## Design: x86-Shaped Instructions

The ARM64 backend does **not** define its own instruction set. Instead, it reuses the x86
backend's `Instruction` enum (Register, AluOp, Source, Width, etc.) and translates each
instruction into A64 machine words in `encode.rt`. This was chosen because:

1. The entire backend above the assembler (200+ crates) needs no change.
2. The x86 instruction set is well-tested and proven correct.
3. The translation is local: each x86 instruction maps to 1–5 A64 words.
4. The flag-tracking layer (`flags.rt`) bridges x86 conditions and A64 NZCV.

The tradeoff is that some A64 features (CSEL, CBZ, fused compare-branch, LDP/STP for
non-frame uses) are not exploited. These optimizations are future work for the Quick/O3 port.

## Apple ARM64 ABI vs Standard AAPCS64

| Feature | Standard AAPCS64 | Apple ARM64 |
|---------|------------------|-------------|
| Small args (< 32 bits) | Callee sign/zero-extends | **Caller** extends |
| Variadic args | Same as normal | **Always on stack** |
| Frame pointer (X29) | Optional | **Mandatory** |
| Red zone | None | **128 bytes** below SP |
| Stack alignment | 16 bytes | 16 bytes (same) |
| X18 | Platform-defined | **Reserved** (TLS) |
| PAC/BTI | Optional | Optional (not used) |
| Page size | 4KB typical | **16KB** on ARM64 macOS |

### Caller Sign-Extension

On Apple ARM64, the **caller** must sign-extend or zero-extend arguments smaller than 32
bits before a call. This affects every BL site that passes a u8, i8, u16, or i16. The shim
(C code) handles this naturally; the Rattle-to-Rattle calling convention works because
the backend always writes full 64-bit registers.

### Variadic Functions

Apple ARM64 requires variadic arguments to be passed **on the stack**, not in registers.
This affects FFI calls to `printf`, `ioctl`, `fcntl`, etc. The shim handles this for
syscall wrappers; direct FFI from Rattle code would need explicit stack marshalling.

## Syscall Interface

### Convention

macOS uses `SVC #0x80` with the syscall number in X16 (not X8 like Linux). Error is
indicated by the carry flag (CPSR.C), not by a negative return value.

```asm
MOV  X16, #syscall_number
SVC  #0x80
; carry set → error, X0 = errno
; carry clear → success, X0 = result
```

### Linux-to-Darwin Translation

The shim (`shim.c`) translates Linux syscall numbers and structures to Darwin equivalents:

| Linux | Darwin | Notes |
|-------|--------|-------|
| `SYS_read` (0) | `SYS_read` (3) | Different numbers |
| `SYS_open` (2) | `SYS_open` (5) | Flag translation needed |
| `SYS_stat` (4) | `SYS_stat64` (338) | Struct repacking |
| `SYS_mmap` (9) | `SYS_mmap` (197) | Flag translation (MAP_ANONYMOUS) |
| `SYS_clone` (56) | `pthread_create` | No clone() on macOS |
| `SYS_futex` (202) | `__ulock_wait/wake` | Undocumented but stable |

### Errno Conversion

Linux and macOS share most errno values (EPERM=1, ENOENT=2, ...) but diverge for some:

| Errno | Linux | macOS |
|-------|-------|-------|
| EDEADLK | 35 | 11 |
| EAGAIN | 11 | 35 |
| ENOTSUP | 95 | 45 |

The native wrappers (`native_calls.c`) return macOS errno values directly. The shim
converts them to Linux errno values for compatibility.

### Struct Repacking

macOS structures have different layouts than Linux. The shim repacks:

- **stat64**: Different field order, different sizes (dev_t is 32-bit on macOS, 64-bit on Linux)
- **dirent64**: Different `d_name` offset, macOS has `d_namlen`
- **timespec**: Same layout on both (special case)
- **sockaddr**: macOS has `sa_len` prefix byte

### Signal Numbers

Some signal numbers differ between Linux and macOS:

| Signal | Linux | macOS |
|--------|-------|-------|
| SIGBUS | 7 | 10 |
| SIGUSR1 | 10 | 30 |
| SIGUSR2 | 12 | 31 |
| SIGCHLD | 17 | 20 |
| SIGSTOP | 19 | 17 |

## Mach-O Format

### ARM64-Specific Requirements

- **16KB page alignment**: All segments must be aligned to 0x4000 (not 4KB like x86 macOS)
- **Code signature**: Mandatory on ARM64 macOS. The linker adds an ad-hoc signature (SHA-256
  hash of every 4KB page). The signature must be the last item in `__LINKEDIT`.
- **MH_PIE flag**: Required for ASLR.
- **LC_BUILD_VERSION**: Required (not LC_VERSION_MIN_MACOSX).

### Relocations

The Mach-O linker handles these ARM64 relocation types:

| Type | Description | Range |
|------|-------------|-------|
| ARM64_RELOC_BRANCH26 | B/BL target | ±128 MB |
| ARM64_RELOC_PAGE21 | ADRP page | ±4 GB |
| ARM64_RELOC_PAGEOFF12 | ADD/LDR offset | 0–4095 |
| ARM64_RELOC_GOT_LOAD_PAGE21 | GOT page | ±4 GB |
| ARM64_RELOC_GOT_LOAD_PAGEOFF12 | GOT offset | 0–4095 |

## Flag Translation (flags.rt)

The most subtle part of the port. x86 and ARM64 both have condition flags, but they differ:

| After... | x86 CF | ARM64 C | Relationship |
|----------|--------|---------|-------------|
| ADD (overflow) | CF = 1 | C = 1 | Same (AddLike) |
| SUB (borrow) | CF = 1 | C = 0 | Inverted (SubLike) |
| AND/OR/XOR | CF = 0 | C = 0 | Same (Logic) |
| Float compare | CF = unordered | C = inverse | SubLike + special |

The `Flags` enum tracks which state the flags are in. When the backend tests a condition,
`flags.rt` translates it to the correct A64 condition code, emitting CFINV if needed.

## Performance Characteristics

- **Bootstrap**: ~4–6 hours for 5 stages (210 crates × 5)
- **Binary size**: 109 MB (same as x86; embedded proofs dominate)
- **Optimization**: Baseline only (1 instruction per MIR node, no register coalescing)
- **Potential**: 25–26 allocatable GPRs (vs 14–15 on x86), STP/LDP for prologue/epilogue,
  CSEL for branchless ternary, CBZ/CBNZ for fused compare-branch
