-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0

/-! Minimal processor-level signature shapes for macOS Apple silicon `libSystem.B.dylib` calls.

Inspired by `x86-model/x86-user/lean/X86User/Linux/External/Signature.lean` (cut down to a
Darwin-specific minimal subset containing only the fields that `Darwin.Call` reads). New `Param`
cases and `Signature` fields are added only alongside the row that first needs them and the clause
in `Darwin.Call` that reads them. -/

namespace Darwin

/-- Positive Darwin `errno` value stored in `*___error()`.

The upper bound `maxErrno : Nat` is a parameter of `Darwin.Call.CallContract` rather than a
single hardcoded SDK constant: `ELAST` varies across macOS SDKs (probed by
`probes/probe_syscalls.c`; `probes/output/p2.txt` records `ELAST=107` on Apple M5 Pro, macOS
27.0.1 (26A434), Apple clang 21.0.0; `106` on older SDKs is not checked here). -/
abbrev Errno := Nat

/-- Darwin `INT_MAX` (`2^31 - 1`): **trusted** upper bound on a successful `write` count in
`countBounds`. Separately, one failed oversized request was observed in `probes/output/p2.txt`
(`S2_WRITE_GT_INTMAX=-1 ERRNO=22 (EINVAL=22 EAGAIN=35)`); `CallContract` does not encode
mandatory `EINVAL` for requests above `INT_MAX`, and that single observation does not establish
a universal successful-count bound. -/
def darwinIntMax : Nat := 0x7fff_ffff

/-- C return width of a `libSystem.B.dylib` entry point on Apple silicon ARM64.
`int` promises the low 32 bits (`W0`) only and says nothing about the upper 32 bits of `X0`. -/
inductive Width where
  /-- 32-bit `int` returned in `W0`; upper 32 bits of `X0` are unconstrained by the contract. -/
  | int
  /-- 64-bit `long` / `ssize_t` returned in full `X0`. -/
  | long
  deriving DecidableEq, Repr

/-- Parameter shapes read by `Darwin.Call` for the current row table (`write` and `read`).
Additional cases (e.g., `cString` for `openat`) are added alongside
their rows. -/
inductive Param where
  /-- A file descriptor passed in the low 32 bits of an argument register. -/
  | fd
  /-- Input buffer pointer whose length is in argument register `lenArg`; on success the return
  count is at most `min (argReg s lenArg) darwinIntMax`. -/
  | inCounted (lenArg : Nat)
  /-- A single output buffer whose valid prefix has the returned byte count. -/
  | outReceived (lenArg : Nat)
  /-- A 64-bit `size_t` / `long` argument. -/
  | long
  deriving DecidableEq, Repr

/-- One row of the macOS `libSystem.B.dylib` table. Every field here is read by `Darwin.Call`
or row lookup (`symbol`, `mirName`, `width`, `params`).

**Trusted:** See `CLAIM.md` for write and `READ.md` for read. -/
structure Signature where
  /-- Mach-O imported symbol name in `libSystem.B.dylib` (e.g. `"_write"`). -/
  symbol : String
  /-- Existing Rattle MIR / `linux_calls` name mapped to `symbol` by the ARM64 macOS backend. -/
  mirName : String
  /-- C ABI return width (`int` or `long`). -/
  width : Width
  /-- Argument shapes in register order (`X0`, `X1`, ...). -/
  params : List Param
  deriving DecidableEq, Repr

end Darwin
