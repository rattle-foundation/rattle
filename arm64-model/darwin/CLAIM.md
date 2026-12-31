# What macOS on Apple silicon must match (`write` contract)

See [READ.md](READ.md) for the separate read assumptions.

The claim: take a real run of a single-threaded Rattle process on Apple silicon macOS. Whenever the process invokes the `libSystem.B.dylib` symbol `_write` with `Darwin.Call.Requires` satisfied (16-byte-aligned `SP` and `Darwin.Call.StackWindowNoWrap s space`), if the call returns then the entry and exit states satisfy `Darwin.Call.CallContract` **for some reply**, for the `lib`, `space` and `maxErrno` chosen by whoever uses the contract. Choosing them is assuming that the stack really has at least `space` bytes of usable room, that `space` is enough, that `_write` changes no non-library byte outside the stack window `[sp - space, sp)`, and that `_write` sets no `errno` above `maxErrno`; none of these are defined or proved in Lean. This claim holds as long as the assumptions below hold.

The contract is an assumption about returning library calls. [The write proof](WRITE.md) applies it to a particular linked stub. The proof covers the stub instructions under the listed assumptions. The rest of the compiler, the loader and the implementation of libSystem remain outside that theorem.

The claim is one-sided and about safety alone: `CallContract` does not promise that a call returns, that a blocking call ends, or that a call succeeds. In particular, non-returning outcomes — process termination by `SIGPIPE`, blocking forever, or POSIX cancellation — trivially satisfy the relation. The clauses below are **trusted assumptions** informed by Apple's documentation and only partially exercised by the **cases measured here** in `probes/output/` (`probes/README.md` lists what no probe backs); none of them are proved against XNU or `libSystem` source.

## How a real run is read

- **Call start (`Requires s space`).** `s` is the processor state at the callee's first instruction, after `X30` is set. `Requires` states the caller's obligations: 16-byte-aligned `SP` (`s.sp.toNat % 16 = 0`) and `StackWindowNoWrap s space` (`space ≤ s.sp.toNat`, which says only that `s.sp.toNat - space` does not truncate at `0`).
- **Call return (`CallContract`).** `t` is the state immediately after `_write` returns to `s.regs 30` (`LR`). Results are read at the row's C return width (`Width.long`: full 64-bit `X0`; `Width.int`: low 32 bits `W0` only, upper 32 bits of `X0` unconstrained). On failure (`-1` at the row's width), the thread's 4-byte `errno` cell at `*___error()` (`errnoAddr`) holds a positive Darwin `errno` bounded by the chosen `maxErrno` (and `< 2^31`).
- **Buffers.** For `read`, `filled` on success contains one byte list of exactly the returned length. `replyBytes` ties each byte to `t.mem`. For `write`, `filledBuffers = []` and `filled = []`.

## What is assumed (trusted)

1. **The `write` row (`Darwin/Rows.lean`).** Trusted to describe Apple's `libSystem.B.dylib` `_write` symbol (`ssize_t write(int, const void *, size_t)`). In `Darwin.Call.countBounds`, a success reply is bounded by `min (argReg s 2) darwinIntMax` (`0x7fff_ffff`): `write_reply_bounds` derives and returns `count ≤ darwinIntMax`, and the construction theorems `write_of_a64Returns` and `ret_satisfies_write_ok` take `hMax : count ≤ darwinIntMax` as a hypothesis. Note that the contract **permits** a bounded success count (`≤ darwinIntMax`) even for an oversized request (`nbyte > INT_MAX`) and does **not** encode a mandatory `EINVAL`; Darwin `write(2)` returning `EINVAL` above `INT_MAX` is an observed behavior noted beside the contract, not a clause of `CallContract`.
2. **External call boundary.** The `libSystem` call happens outside `A64`; `A64` remains an OS-agnostic processor model.
3. **System-library-private memory (`lib : Nat → Prop`).** There exists a fixed address set `lib` owned by macOS system libraries (dyld shared-cache writable data, per-thread TLS including the 4-byte `errno` cell at `errnoAddr`, and legacy global `errno`) that is disjoint from the program's Mach-O image (`__TEXT`, `__DATA`, `__DATA_CONST` import pointer table), heap, and active caller stack. `_write` may read or write `lib` (which may lie at any address, including below `s.sp - space`) and its stack window `[s.sp - space, s.sp)`, and changes no non-library byte outside `[s.sp - space, s.sp)`.
4. **Stack room.** Assume the caller has at least `space` usable bytes below `s.sp`, that this suffices for `_write`, and that the call changes no non-library byte outside `[s.sp - space, s.sp)`. `StackWindowNoWrap` only establishes `space ≤ s.sp.toNat`. The [probe limitations](probes/README.md#what-no-probe-backs) explain why the measurements cannot set this bound.
5. **Darwin `errno` bound (`maxErrno` parameter of `CallContract`).** Choosing `maxErrno` is assuming that `_write` sets no Darwin `errno` above `maxErrno` (and no non-positive `errno`). `CallContract` takes `maxErrno : Nat` as a parameter rather than hardcoding a single SDK's `ELAST` (`probes/output/p2.txt` measured `ELAST = 107` on macOS 27.0.1 / Apple clang 21.0.0; `106` on older SDKs is not checked here).
6. **No signal handlers and `SIGPIPE` disposition.** The process installs no user signal handler; returning `-1` / `EPIPE` on a broken pipe relies on `SIGPIPE` being ignored (`SIG_IGN`) before `write` is called (observed in `probes/output/p2.txt`: `S4_WRITE_BROKEN_PIPE=-1 ERRNO=32 (EPIPE=32)`). With the default disposition and the signal not blocked, `SIGPIPE` terminates the process, which does not return and trivially satisfies safety.
7. **No interposition or hooks.** `DYLD_INSERT_LIBRARIES` and other dyld interposition mechanisms are not active; bound symbols resolve to Apple's `libSystem.B.dylib`.
8. **Single-threaded scope.** Multi-threaded runs and Apple silicon weak memory ordering are outside this claim.

## What the `write` contract does not say

- **Partial writes.** A success reply may carry any count from `0` to `min(nbyte, INT_MAX)` (`Darwin.Call.countBounds`: `count ≤ X2` at entry and `count ≤ darwinIntMax`), so a partial write satisfies the contract exactly as a full one does. The contract says nothing about which bytes were written: `A64.State` has no file, pipe or descriptor state, and for `write` the reply records no transferred data (`filledBuffers = []`).
- **`EINTR`.** A call that returns `-1` with `errno = EINTR` is one error reply among those with `1 ≤ e ≤ maxErrno` (provided the chosen `maxErrno` is at least `EINTR`). The contract does not model interruption by a signal or a restart of the call.
- **The buffer.** `Requires` places no condition on the buffer `[X1, X1 + X2)`: the contract neither requires that range to be readable nor concludes from a success reply that it was read.

## Outside `A64.State` (backend obligations and unmodeled hardware)

`arm64-model/A64/State.lean` models 64-bit general-purpose registers, `SP`, `PC`, `NZCV`, and separate partial `code` and `mem` maps. The following properties cannot be stated in `A64.State`:

- **`X18` (platform register).** Apple forbids user code from reading or writing `X18` and does not promise that calls or the kernel leave it unchanged. `CallContract` therefore does **not** constrain `X18`; **compiled code must never read or write `X18`**.
- **Floating-point and vector registers.** The model includes `A64.State.vregs`. This contract leaves all of them unconstrained, including the low halves of V8 through V15. A proof using this contract cannot rely on those values surviving the call.
- **Stack alignment.** `Requires` demands 16-byte alignment at call entry. For a modeled load or store through an unaligned SP, `A64.spFault` makes `A64.step` return `none`. The probes do not test hardware trap delivery or the system register settings.
- **Unified address space and page permissions.** `A64.State` keeps `code` and `mem` separate and does not model 16 KiB page faults or `__PAGEZERO` hardware traps.

## Note on 32-bit `int` returns (not relied upon by any contract or proof)

`Width.int` promises only the low 32 bits (`W0`) and says nothing about the upper 32 bits of `X0`, because that is what Apple's ARM64 ABI promises. No row, hypothesis, or lemma in `Darwin` assumes anything about the upper 32 bits of `X0` for `int`-returning functions.

For historical reference only, distinguishing **cases measured here** from external reports: on **macOS 27.0.1 (26A434)** on Apple M5 Pro, `probes/output/p2.txt` reproduces full 64-bit `-1` (`0xffff_ffff_ffff_ffff`) in `X0` after failure for **`close` and `openat` only** (`S1_CLOSE_X0=0xffffffffffffffff ERRNO=9`, `S1_OPENAT_X0=0xffffffffffffffff ERRNO=2`). Separately, another run on **macOS 27.0.1** was reported to observe **43 `libSystem` functions** leaving full 64-bit `-1` in `X0`; those underlying measurements are **not in this commit**, and older macOS versions and other calls were not measured. **No proof or contract uses either observation.**

## Testing

Recorded verbatim in `probes/output/` (`source-sha256.txt`, `versions.txt`, `build.txt`, `status.txt`, `p2.txt`, `p3.txt`, `images-extra.txt`, `NOTES.md`, `SHA256SUMS`) from running `probes/run.sh` on 25 Dec 2026 (Run 4) on the four write-study sources named in `probes/output/source-sha256.txt` (verified via `shasum -a 256 -c probes/output/source-sha256.txt`):

- **macOS version:** `macOS 27.0.1` (`BuildVersion: 26A434`)
- **Chip:** `Apple M5 Pro`
- **Compiler:** `Apple clang version 21.0.0 (clang-2100.5.3.3)` (`Target: arm64-apple-darwin27.0.0`, `Thread model: posix`), zero warnings (`build.txt` is empty)
- **Probes:** `probes/probe_write_call.S` + `probes/probe_write_abi.c` (`probes/output/p3.txt`, exit 0) and `probes/probe_syscalls_call.S` + `probes/probe_syscalls.c` (`probes/output/p2.txt`, exit 0), driven by `probes/run.sh`. See `probes/README.md` for build commands, pass/fail/inconclusive rules, the filled field-to-probe table, and what no probe backs.
