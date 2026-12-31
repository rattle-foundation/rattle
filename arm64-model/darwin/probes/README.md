# Apple Silicon macOS Probes for the `write` Contract

These probes check the trusted fields of the single `write` contract (`Darwin/Rows.lean`,
`Darwin/Call.lean`, `CLAIM.md`) on a real Apple silicon Mac:

- **`probe_write_abi`** (`probe_write_call.S` + `probe_write_abi.c`): direct ARM64 assembly
  harness around `_write` (and `___error`) checking `X19`–`X29`, `SP`, image `__DATA`, caller
  stack `[SP + 0..15]`, raw 64-bit `X0`, `*___error()` address properties, and the lowest
  surviving canary difference in a 64 KiB window below `SP`.
- **`probe_syscalls`** (`probe_syscalls_call.S` + `probe_syscalls.c`): checks `write` and `read`
  with `INT_MAX + 1` (2 GiB) on `O_NONBLOCK` pipe ends using anonymous `mmap` mappings covering the
  full requested length (`PROT_READ | PROT_WRITE` for `read`, `PROT_READ` for `write`, keeping the
  `EAGAIN` pipe-fill check before `write`, printing `...=INCONCLUSIVE MMAP_ERRNO=...` or
  `FILL_RC=...` and skipping on setup failure, and unmapping afterwards), fork-guarded zero-length
  `write` at address `1`, broken-pipe `SIGPIPE = SIG_IGN -> EPIPE`, SDK `ELAST`, and checks the
  non-normative 64-bit `-1` observation for `close` and `openat` via ordinary Apple ARM64 assembly
  wrappers (`probe_syscalls_call.S`, replacing earlier inline assembly so the C compiler accounts
  for every caller-saved GPR and SIMD/FP register `V0`–`V7`, `V16`–`V31` across the calls).
- **`run.sh`**: the exact script used to build and run the probes and record `source-sha256.txt`,
  `versions.txt`, `build.txt`, `status.txt`, `p2.txt`, and `p3.txt`.
- **Source-comment erratum (measured files preserved byte-identical):** `probe_syscalls_call.S`
  (lines 9–10) says no callee-saved register is read or written, which overlooks `X29` — both
  wrappers save `X29`, set it as the frame pointer, and restore it (lines 18–21 and 31–35). Also,
  the comment in `run.sh` (line 3) omits the required fourth file `probe_syscalls_call.S`, which
  lines 9 and 13 hash and compile.

**Recorded run (25 Dec 2026, Run 4):** Run unchanged via `probes/run.sh` on an **Apple M5 Pro**,
**macOS 27.0.1 (26A434)**, **Apple clang version 21.0.0 (`arm64-apple-darwin27.0.0`)**, outside a
debugger and without interposed libraries (recorded in `probes/output/NOTES.md`; see also
`probes/output/images-extra.txt`). Both builds gave zero warnings (`probes/output/build.txt`
is empty), all builds and runs exited 0 (`probes/output/status.txt`), and there were no `FORK_ERR`
or `INCONCLUSIVE` lines. Verbatim outputs and source digests are in `probes/output/`
(`source-sha256.txt`, `versions.txt`, `build.txt`, `status.txt`, `p2.txt`, `p3.txt`,
`images-extra.txt`, `NOTES.md`, `SHA256SUMS`).

## Build & Run on Apple Silicon macOS

Build outside the checkout (no root, no network; writes only into the scratch folder `$O`):

```sh
P=<checkout>/arm64-model/darwin/probes
O=$(mktemp -d)
cd "$O"
P="$P" sh "$P/run.sh"
```

## Trusted Field -> Probe -> Output Table

| Trusted field / assumption (`Darwin` / `CLAIM.md`) | Probe | Line of output | Recorded output (`probes/output/p2.txt`, `p3.txt`) |
|---|---|---|---|
| `CallContract.calleeSaved` (`X19`–`X29` preserved; failing call only — see `W8` `FRAME_OK` for succeeding call) | `probe_write_abi` | `W1_WRITE_CALLEE_SAVED_OK=...` | `W1_WRITE_CALLEE_SAVED_OK=1` |
| `CallContract.sp` (`SP` preserved; failing call only — see `W8` `FRAME_OK` for succeeding call) | `probe_write_abi` | `W2_WRITE_SP_UNCHANGED=...` | `W2_WRITE_SP_UNCHANGED=1` |
| `CallContract.mem` below stack window (`a < sp - space`, image `__DATA`, non-library byte; four 8-byte words integrity check on failing call, repeated in `W8` `FRAME_OK` on succeeding call; `IMAGE_BELOW_STACK` checks only whether the first canary address is less than the main stack's low address, not whether the whole region lies below `sp - space`, and is not included in `W8` `FRAME_OK`) | `probe_write_abi` | `W3_WRITE_IMAGE_DATA_UNCHANGED=... IMAGE_BELOW_STACK=...` | `W3_WRITE_IMAGE_DATA_UNCHANGED=1 IMAGE_BELOW_STACK=1` |
| `CallContract.mem` above `SP` (`sp ≤ a`, caller stack; failing call only — see `W8` `FRAME_OK` for succeeding call) | `probe_write_abi` | `W4_WRITE_CALLER_STACK_UNCHANGED=...` | `W4_WRITE_CALLER_STACK_UNCHANGED=1` |
| `Rows.write` `width = .long`, full 64-bit error `-1` in `X0`, Darwin `errno` in `*___error()` | `probe_write_abi` | `W5_WRITE_FAIL_X0=... ERRNO=... (EBADF=9)` | `W5_WRITE_FAIL_X0=0xffffffffffffffff ERRNO=9 (EBADF=9)` |
| `errnoAddr` 4-byte aligned, above `__PAGEZERO`, and outside main stack (stack only — image/heap disjointness not probed) | `probe_write_abi` | `W6_ERRNO_PTR=... STABLE=... ALIGN4=... ABOVE_PAGEZERO=... OUTSIDE_STACK=...` | `W6_ERRNO_PTR=0x00000001e8fb802c STABLE=1 ALIGN4=1 ABOVE_PAGEZERO=1 OUTSIDE_STACK=1` |
| `Rows.write` success count (`W8` prints `(int)` of `X0` at `probe_write_abi.c:98`, so only `W5` checks all 64 bits) + combined `FRAME_OK` + surviving-difference floor | `probe_write_abi` | `W8_WRITE_OK_X0=... FRAME_OK=... OK_STACK_BYTES=...` | `W8_WRITE_OK_X0=2 FRAME_OK=1 OK_STACK_BYTES=0` |
| `CallContract.mem` / `space` floor (lowest surviving canary difference below `SP`, failing `_write`) | `probe_write_abi` | `W9_WRITE_FAIL_STACK_BYTES=... WINDOW=65536` | `W9_WRITE_FAIL_STACK_BYTES=80 WINDOW=65536` |
| Observed Darwin `INT_MAX` (`0x7fff_ffff`) `EINVAL` note (`CallContract` itself permits a bounded success count; oversized call uses a full 2 GiB anonymous `PROT_READ` mapping after the fill loop ends with `EAGAIN`) | `probe_syscalls` | `S2_WRITE_GT_INTMAX=... ERRNO=... (EINVAL=22 EAGAIN=35)` | `S2_WRITE_GT_INTMAX=-1 ERRNO=22 (EINVAL=22 EAGAIN=35)` |
| Empty-buffer `write` at address `1` does not fault | `probe_syscalls` | `S3_WRITE_ADDR1_LEN0=...` | `S3_WRITE_ADDR1_LEN0=RET(0) ERRNO=0` |
| `CLAIM.md` `SIGPIPE = SIG_IGN` yields `EPIPE` | `probe_syscalls` | `S4_WRITE_BROKEN_PIPE=... ERRNO=... (EPIPE=32)` | `S4_WRITE_BROKEN_PIPE=-1 ERRNO=32 (EPIPE=32)` |
| SDK `ELAST` (parameterized as `maxErrno` in `CallContract`, not hardcoded) | `probe_syscalls` | `S5_... ELAST=...` | `S5_AT_FDCWD=-2 O_CREAT=0x200 O_EXCL=0x800 O_TRUNC=0x400 O_APPEND=0x8 O_NONBLOCK=0x4 O_NOCTTY=0x20000 O_NOFOLLOW=0x100 O_DIRECTORY=0x100000 O_CLOEXEC=0x1000000 ELAST=107` |
| Non-normative `CLAIM.md` note on 32-bit `int` returns (`close`, `openat` only; not used by any proof) | `probe_syscalls` | `S1_CLOSE_X0=...`, `S1_OPENAT_X0=...` | `S1_CLOSE_X0=0xffffffffffffffff ERRNO=9 (EBADF=9)`; `S1_OPENAT_X0=0xffffffffffffffff ERRNO=2 (ENOENT=2)` |

### What no probe backs

The following clauses of `Darwin.Call` and `CLAIM.md` are **not** directly backed by any probe
line above (they rest on Apple's documentation or are assumptions about the run environment):

- `CallContract.pc` (`t.pc = s.regs 30`) — implicit in returning to the caller, not asserted by a
  dedicated output line.
- `CallContract.code` (`t.code = s.code`) — code-page immutability is not probed.
- `1 ≤ e` and `e ≤ maxErrno` in general — only specific `errno` values (`EBADF=9`, `EINVAL=22`,
  `EPIPE=32`, `ENOENT=2`) and the tested SDK's `ELAST=107` are observed.
- `Requires.spAligned` (`s.sp.toNat % 16 = 0`) and hardware stack-alignment traps (`CLAIM.md`) —
  misaligned `SP` is not provoked by any probe.
- `lib` disjoint from the program image and heap — `W6` checks only that `errnoAddr` lies outside
  the main thread's stack and above `__PAGEZERO`, not disjointness from `__DATA`/heap or other
  `lib` addresses.
- `CLAIM.md` item 7 (no dyld interposition or hooks) and item 8 (single-threaded scope).

**What `probe_write_abi` (P3) shows and does not show:** `probe_write_call.S` fills 64 KiB below
`SP` with a canary pattern and scans after return for **surviving canary differences**; any write
that is restored before return or that overwrites a byte with its own canary value is invisible.
Consequently, `OK_STACK_BYTES=0` / `W10_ERROR_FN_STACK_BYTES=0` mean **zero detected canary
differences** (not "zero bytes touched"), and `W9_WRITE_FAIL_STACK_BYTES=80` is a **floor on
surviving differences only** (measured on Apple M5 Pro / macOS 27.0.1 outside a debugger and
without interposed libraries, recorded in `probes/output/NOTES.md`; see also
`probes/output/images-extra.txt`) and does not justify a choice of `space` beyond "at least these
surviving differences were seen". Also note that `W1`, `W2`, `W3`, and `W4` report the failing
`_write` call only; on the succeeding call, `W8`'s `FRAME_OK` repeats the four-word image
integrity check, register comparison, `SP` comparison, and caller-stack canary check
(`probe_write_abi.c:98–101`), and does not include `IMAGE_BELOW_STACK` (which in `W3` checks
only whether the first canary address is less than the main stack's low address, lines 64–68
and 108–109, not whether the entire region lies below a chosen `sp - space`). `W8` prints
`(int)` of `X0` (`probe_write_abi.c:98`), so only `W5` checks all 64 bits of `X0`.
The comments in `probe_write_call.S` (lines 9 and 100 to 101) and `probe_write_abi.c` (lines 5 to
6) say "exact lowest byte changed" and "stack depth used"; read them as the lowest surviving
difference. The sources are left as they were run.

**Setup for `S2_READ_GT_INTMAX` and `S2_WRITE_GT_INTMAX`:** `probe_syscalls.c` allocates an
anonymous `mmap(NULL, (size_t)INT_MAX + 1ULL, ..., MAP_PRIVATE | MAP_ANON, -1, 0)` covering the
entire 2 GiB requested length (`PROT_READ | PROT_WRITE` for `read`, `PROT_READ` for `write`;
untouched anonymous pages consume no physical memory) and calls `munmap` afterwards. This gives
the kernel a valid address range across the whole requested length even if it does not reject the
size up front. Both pipe ends remain `O_NONBLOCK`, and `S2_WRITE_GT_INTMAX` also keeps the
`fill_rc == -1 && fill_err == EAGAIN` check before mapping and calling `write`. If `mmap` fails,
the probe prints `S2_READ_GT_INTMAX=INCONCLUSIVE MMAP_ERRNO=...` or
`S2_WRITE_GT_INTMAX=INCONCLUSIVE MMAP_ERRNO=...` and skips the call; if the fill loop ends
without `EAGAIN`, it prints `S2_WRITE_GT_INTMAX=INCONCLUSIVE FILL_RC=... FILL_ERRNO=...` and
skips `write`.

*(Note: `p2.txt` and `p3.txt` are included verbatim from the binaries that `run.sh` built, so they also
contain `___error` ABI lines `W7`/`W10` and additional syscall lines `S2_READ_GT_INTMAX`,
`S3_READ_ADDR1_LEN0`, `S5` flags, and `S6_NOCANCEL_SYMS`.)*

## Per-Output Pass / Fail / Inconclusive Rules

| Output line | Pass | Fail | Inconclusive |
|---|---|---|---|
| `W1_WRITE_CALLEE_SAVED_OK=...` | `1` (`X19`–`X29` unchanged across failing `_write`) | `0` | — |
| `W2_WRITE_SP_UNCHANGED=...` | `1` (`SP` unchanged across failing `_write`) | `0` | — |
| `W3_WRITE_IMAGE_DATA_UNCHANGED=... IMAGE_BELOW_STACK=...` | Both equal `1` | `W3_WRITE_IMAGE_DATA_UNCHANGED=0` | `IMAGE_BELOW_STACK=0` (below-stack placement not established) |
| `W4_WRITE_CALLER_STACK_UNCHANGED=...` | `1` (`[SP + 0..15]` unchanged across failing `_write`) | `0` | — |
| `W5_WRITE_FAIL_X0=0x... ERRNO=... (EBADF=9)` | `W5_WRITE_FAIL_X0=0xffffffffffffffff` and `ERRNO=9` | Any other `X0` or `ERRNO` | — |
| `W6_ERRNO_PTR=... STABLE=... ALIGN4=... ABOVE_PAGEZERO=... OUTSIDE_STACK=...` | All four flags equal `1` | Any flag equals `0` | — |
| `W8_WRITE_OK_X0=... FRAME_OK=... OK_STACK_BYTES=...` | `W8_WRITE_OK_X0=2` (low 32 bits via `(int)`), `FRAME_OK=1`, and `OK_STACK_BYTES < 65536` (floor on detected canary differences) | `FRAME_OK=0` or `W8_WRITE_OK_X0` not in `{1, 2}` | `W8_WRITE_OK_X0=1` with `FRAME_OK=1` (permitted by the contract's count bound, but anomalous for this two-byte pipe probe and therefore inconclusive) or `OK_STACK_BYTES=65536` (window saturated) |
| `W9_WRITE_FAIL_STACK_BYTES=... WINDOW=65536` | `< 65536` (lowest surviving canary difference below `SP` during failing `_write`; a floor only) | — | `65536` (window saturated; enlarge both the hardcoded 65,536-byte fill/scan lengths in `probe_write_call.S` lines 85, 103, 217, 231 and the reported `PROBE_STACK_WINDOW` macro in `probe_write_abi.c` line 20 together) |
| `S2_WRITE_GT_INTMAX=...` | `S2_WRITE_GT_INTMAX=-1` and `ERRNO=22` (`EINVAL`) | `S2_WRITE_GT_INTMAX >= 0` or `ERRNO` neither `22` nor `35` | `S2_WRITE_GT_INTMAX=INCONCLUSIVE ...` (`mmap` failed or pipe fill loop did not end with `EAGAIN`) or `ERRNO=35` (`EAGAIN`: non-blocking check preempted `INT_MAX`) |
| `S3_WRITE_ADDR1_LEN0=...` | `RET(0) ERRNO=0` | `SIGNAL(...)` or `RET(-1)` | `FORK_ERR` |
| `S4_WRITE_BROKEN_PIPE=... ERRNO=... (EPIPE=32)` | `-1` and `ERRNO=32` (`EPIPE`) | Killed by `SIGPIPE`, return `!= -1`, or `ERRNO != 32` | — |
| `S5_... ELAST=...` | `107` on macOS 27.0.1; `106` on older SDKs is not checked here | Negative or zero `ELAST` | Other positive SDK values (handled by `maxErrno` parameter) |
| `S1_CLOSE_X0=...`, `S1_OPENAT_X0=...` | Non-normative observation only (`0xffffffffffffffff` on macOS 27.0.1); `Width.int` constrains only `W0` (`0xffffffff`) | Low 32 bits `!= 0xffffffff` or wrong `ERRNO` | Upper 32 bits non-`0xffffffff` (allowed by Apple's ARM64 ABI and `Width.int`) |
