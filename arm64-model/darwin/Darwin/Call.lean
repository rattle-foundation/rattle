-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import A64
import Darwin.Signature
import Darwin.Rows

/-! Processor-level call contract (`CallContract`) and caller obligations (`Requires`) for macOS
Apple silicon `libSystem.B.dylib` symbols `_write` and `_read`.

Imports `A64` (`A64.run`, `A64.loaded`, `A64.Returns`) directly — never `A64Test`. The library-row
relation is named `CallContract` (not `Returns`) so it does not shadow `A64.Returns`.

### Design choices (see `CLAIM.md` for write and `READ.md` for read)

- **External call outside `A64`:** `A64` stays a processor model that knows nothing about an
  operating system; external calls are joined by `CallContract` at call boundaries.
- `StackWindowNoWrap` only rules out arithmetic underflow. For the trusted stack assumptions
  see `CLAIM.md`, item 4 for write, and `READ.md` for read.
- **Parameterized `maxErrno : Nat`:** The `errno` upper bound is a parameter of `CallContract`
  rather than a hardcoded SDK `ELAST` (`probes/output/p2.txt` records `ELAST=107` on macOS
  27.0.1 / Apple clang 21.0.0; `106` on older SDKs is not checked here). `resultMatches` also
  requires `e < 2 ^ 31` so `e` fits in a positive signed 32-bit C `int` without wrapping
  `BitVec.ofNat 32 e`.
- **Caller obligations (`Requires s space`):** 16-byte `SP` alignment (`s.sp.toNat % 16 = 0`) and
  `StackWindowNoWrap s space` belong to the caller, not the callee's postcondition.
- **Two-sided stack window + `lib : Nat → Prop`:** `CallContract` preserves every non-library byte
  `a` outside the callee's stack window `[s.sp - space, s.sp)` (`a < s.sp.toNat - space ∨
  s.sp.toNat ≤ a`), outside `lib` (trusted system-library-private memory holding dyld shared-cache
  data, TLS / `*___error()`, and legacy global `errno`), and outside `filledBuffers row s`.
- **Weak `int` return contract:** `Width.int` constrains only the low 32 bits (`W0`) and says
  nothing about the upper 32 bits of `X0`. On macOS 27.0.1 (26A434), `probes/output/p2.txt`
  records `S1_CLOSE_X0=0xffffffffffffffff ERRNO=9 (EBADF=9)` and
  `S1_OPENAT_X0=0xffffffffffffffff ERRNO=2 (ENOENT=2)` (reproducing 64-bit `-1` for `close` and
  `openat` only); no row, hypothesis, or proof uses that observation (see `CLAIM.md`, section
  "Note on 32-bit `int` returns").
- **`X18` and `D8`–`D15`:** `CallContract` does NOT constrain `X18` (Apple forbids user code from
  reading or writing `X18` and does not promise preservation across calls; "compiled code never
  reads or writes `X18`" is a backend obligation). `CallContract` leaves `A64.State.vregs` unconstrained.
  A caller cannot use this contract to justify preserving a live vector register across a call.
- **No wrap mismatch:** `readU32` reads `s.mem (addr.toNat + k)` for `k = 0..3` (non-wrapping in
  `Nat`). -/

namespace Darwin
namespace Call
open A64

/-- A byte range in memory (`[start, start + len)`). -/
structure Buffer where
  start : Word
  len : Nat
  deriving DecidableEq, Repr

/-- Whether byte address `a` falls inside `b` (non-wrapping in `Nat`). -/
def inBuffer (a : Nat) (b : Buffer) : Prop :=
  b.start.toNat ≤ a ∧ a < b.start.toNat + b.len

/-- Whether byte address `a` falls inside any buffer in `bs`. -/
def inAnyBuffer (a : Nat) (bs : List Buffer) : Prop :=
  ∃ b ∈ bs, inBuffer a b

/-- Read byte at natural-number address `a` (unmapped reads as `0`, matching `A64.readByte`
without 64-bit address wrap). -/
def readByteNat (s : State) (a : Nat) : BitVec 8 :=
  match s.mem a with
  | some b => b
  | none => 0#8

/-- Read a 32-bit little-endian word from `s.mem` at `addr.toNat .. addr.toNat + 3`
(non-wrapping in `Nat`, matching the 4-byte `errno` cell addresses). -/
def readU32 (s : State) (addr : Word) : BitVec 32 :=
  readByteNat s (addr.toNat + 3) ++ readByteNat s (addr.toNat + 2) ++
    readByteNat s (addr.toNat + 1) ++ readByteNat s addr.toNat

/-- Argument register `k` (`X0`..`X7`) at call entry, or `0` past `X7`. -/
def argReg (s : State) (k : Nat) : Word :=
  if h : k < 8 then s.regs ⟨k, by omega⟩ else 0#64

/-- On any return the memory guarantee excludes the entire requested output range.
Only the returned prefix has specified contents on success. -/
def filledBuffers (row : Signature) (s : State) : List Buffer :=
  row.params.zipIdx.flatMap fun (param, index) =>
    match param with
    | .fd => []
    | .inCounted _ => []
    | .outReceived lenArg => [⟨argReg s index, (argReg s lenArg).toNat⟩]
    | .long => []

/-- Every byte reported in `bytes` is actually present in `t.mem` at the prefix of `b`
(`b.start.toNat + i` for `i < bytes.length`), and `bytes.length ≤ b.len`. -/
def bufferBytes (t : State) (b : Buffer) (bytes : List (BitVec 8)) : Prop :=
  bytes.length ≤ b.len ∧
  ∀ i : Nat, (hi : i < bytes.length) →
    t.mem (b.start.toNat + i) = some bytes[i]

/-- Checks byte lists against buffers in the examples in Checks.lean.
The contract uses replyBytes below to check the returned count as well. -/
def filledBytesMatch (t : State) : List Buffer → List (List (BitVec 8)) → Prop
  | [], [] => True
  | b :: bs, bytes :: rest => bufferBytes t b bytes ∧ filledBytesMatch t bs rest
  | _, _ => False

/-- Both counted buffer kinds bound the result by the requested size. Only `inCounted` adds a Darwin INT_MAX bound.
`write_reply_bounds` derives and returns `count ≤ darwinIntMax`, and the construction theorems
`write_of_a64Returns` and `ret_satisfies_write_ok` take `hMax : count ≤ darwinIntMax`. Note that
`CallContract` permits a bounded success count (`≤ min (argReg s lenArg).toNat darwinIntMax`) even
for an oversized request (`nbyte > INT_MAX`) and does **not** encode a mandatory `EINVAL` (Darwin
`write(2)` returning `EINVAL` above `INT_MAX` is an observed behavior noted beside the contract,
not a clause of `CallContract`). -/
def countBounds (s : State) : List Param → Nat → Prop
  | [], _ => True
  | .inCounted lenArg :: rest, count =>
      count ≤ (argReg s lenArg).toNat ∧ count ≤ darwinIntMax ∧ countBounds s rest count
  | .outReceived lenArg :: rest, count =>
      count ≤ (argReg s lenArg).toNat ∧ countBounds s rest count
  | .fd :: rest, count => countBounds s rest count
  | .long :: rest, count => countBounds s rest count

/-- Output rows currently describe one buffer. Reject multiple outputs until a
distribution rule for their counts has been specified. -/
def replyBytes (t : State) (count : Nat) : List Buffer → List (List (BitVec 8)) → Prop
  | [], [] => True
  | [b], [bs] => bs.length = count ∧ bufferBytes t b bs
  | _, _ => False

/-- Abstract reply of one `libSystem` call. -/
inductive Reply where
  | ok (count : Nat) (filled : List (List (BitVec 8)))
  | err (errno : Errno)
  deriving DecidableEq, Repr

/-- Says only that `s.sp.toNat - space` does not truncate at `0`, so the window
`[s.sp - space, s.sp)` of `CallContract.mem` has `space` bytes. It does not say these bytes are
mapped, writable or unused, nor that `space` is enough. The stack-room assumptions themselves are
trusted, not defined: the stack actually has that much usable room, `space` is enough, and
`_write` changes no non-library byte outside the stack window `[s.sp - space, s.sp)`
(`CallContract.mem`, `CLAIM.md` item 4). The stub proof also takes `space` as a parameter. -/
def StackWindowNoWrap (s : State) (space : Nat) : Prop :=
  space ≤ s.sp.toNat

/-- Caller obligations at the callee's first instruction, after `X30` is set. -/
structure Requires (s : State) (space : Nat) : Prop where
  /-- `SP` is 16-byte aligned at call entry. Independently, `A64.step` checks alignment
  on each modeled load or store through SP. -/
  spAligned : s.sp.toNat % 16 = 0
  /-- `s.sp.toNat - space` does not truncate at `0`, so `[s.sp - space, s.sp)` has `space` bytes. -/
  stackRoom : StackWindowNoWrap s space

/-- How `t.regs 0` (at `row.width`), `filled` memory bytes, and `*errnoAddr` represent `reply`.
`maxErrno` is a parameterized SDK upper bound on Darwin `errno` (not hardcoded to a single SDK's
`ELAST`); `e < 2 ^ 31` ensures `e` fits in a positive signed 32-bit C `int`. -/
def resultMatches (row : Signature) (maxErrno : Nat) (s t : State) (errnoAddr : Word)
    (reply : Reply) : Prop :=
  match reply with
  | .ok count filled =>
      countBounds s row.params count ∧
      replyBytes t count (filledBuffers row s) filled ∧
      match row.width with
      | .long => count < 2 ^ 63 ∧ t.regs 0 = BitVec.ofNat 64 count
      | .int => count < 2 ^ 31 ∧ (t.regs 0).extractLsb' 0 32 = BitVec.ofNat 32 count
  | .err e =>
      1 ≤ e ∧ e ≤ maxErrno ∧ e < 2 ^ 31 ∧
      readU32 t errnoAddr = BitVec.ofNat 32 e ∧
      match row.width with
      | .long => t.regs 0 = 0xffff_ffff_ffff_ffff#64
      | .int => (t.regs 0).extractLsb' 0 32 = 0xffff_ffff#32

/-- Call-boundary contract for a `libSystem.B.dylib` symbol `row` returning from entry state `s`
to exit state `t` with `reply`.

- `lib : Nat → Prop`: trusted predicate for system-library-private memory (holding `*errnoAddr`,
  dyld shared-cache writable data, and legacy global `errno`).
- `space : Nat`: callee stack window `[s.sp - space, s.sp)` bounded by what the modeled calls use.
- `maxErrno : Nat`: parameterized upper bound on Darwin `errno` for the target SDK (e.g. `ELAST`
  was measured as `107` on macOS 27.0.1 / Apple clang 21.0.0; not hardcoded in the contract).
- Preserves `t.pc = s.regs 30`, `t.sp = s.sp`, `X19`..`X29`, `code`, and every byte `a` outside
  `[s.sp - space, s.sp)`, `lib`, and `filledBuffers row s`.
- Does NOT constrain `X18` (backend obligation: compiled code never reads or writes `X18`) and is
  silent on the contents of `A64.State.vregs`, including `D8`–`D15`. -/
structure CallContract (lib : Nat → Prop) (row : Signature) (space maxErrno : Nat)
    (s t : State) (errnoAddr : Word) (reply : Reply) : Prop where
  pc : t.pc = s.regs 30
  sp : t.sp = s.sp
  calleeSaved : ∀ i : Fin 32, 19 ≤ i.val → i.val ≤ 29 → t.regs i = s.regs i
  code : t.code = s.code
  mem : ∀ a : Nat,
    (a < s.sp.toNat - space ∨ s.sp.toNat ≤ a) →
    ¬ lib a →
    ¬ inAnyBuffer a (filledBuffers row s) →
    t.mem a = s.mem a
  result : resultMatches row maxErrno s t errnoAddr reply

/-- Any pure function meeting `A64.Returns` for stack window `space` whose return count fits
`Rows.write`'s bounds satisfies `CallContract` for the `write` row on a success reply (for any
`lib`, `maxErrno`, and `errnoAddr`). -/
theorem write_of_a64Returns {lib : Nat → Prop} {s t : State} {count space maxErrno : Nat}
    {errnoAddr : Word}
    (h : A64.Returns s t (BitVec.ofNat 64 count) space)
    (hLen : count ≤ (s.regs 2).toNat)
    (hMax : count ≤ darwinIntMax) :
    CallContract lib Rows.write space maxErrno s t errnoAddr (.ok count []) := by
  refine ⟨h.pc, h.sp, ?_, h.code, ?_, ?_⟩
  · intro i hlo _
    exact h.other i (by intro heq; subst heq; omega)
  · intro a hwin _ _
    exact h.mem a hwin
  · refine ⟨⟨hLen, hMax, trivial⟩, trivial, ?_, h.value⟩
    exact Nat.lt_of_le_of_lt hMax (by decide)

/-- `Rows.write` has no filled output buffers. -/
theorem write_filledBuffers_empty (s : State) : filledBuffers Rows.write s = [] := rfl

/-- `Rows.write` leaves every non-`lib` byte outside `[s.sp - space, s.sp)` unchanged (including
the program's image and import pointer table below `s.sp - space`). -/
theorem write_preserves_program_mem {lib : Nat → Prop} {space maxErrno : Nat} {s t : State}
    {errnoAddr : Word} {reply : Reply}
    (h : CallContract lib Rows.write space maxErrno s t errnoAddr reply) (a : Nat)
    (hwin : a < s.sp.toNat - space ∨ s.sp.toNat ≤ a) (hnotlib : ¬ lib a) :
    t.mem a = s.mem a := by
  apply h.mem a hwin hnotlib
  rintro ⟨b, hb, _⟩
  cases hb

/-- Machine-to-MIR reply consequence for `Rows.write`: every return satisfying
`CallContract lib Rows.write space maxErrno` yields either a count `≤ min len darwinIntMax` (with
`filled = []` and `X0 = count`) or a positive Darwin `errno` bounded by `maxErrno` (and `< 2^31`),
with `X0 = -1` and `readU32 t errnoAddr = e`. Does not depend on any fixed SDK `ELAST`. -/
theorem write_reply_bounds {lib : Nat → Prop} {space maxErrno : Nat} {s t : State}
    {errnoAddr : Word} {reply : Reply}
    (h : CallContract lib Rows.write space maxErrno s t errnoAddr reply) :
    match reply with
    | .ok count filled =>
        count ≤ (s.regs 2).toNat ∧ count ≤ darwinIntMax ∧ filled = [] ∧
          t.regs 0 = BitVec.ofNat 64 count
    | .err e =>
        1 ≤ e ∧ e ≤ maxErrno ∧ e < 2 ^ 31 ∧
          t.regs 0 = 0xffff_ffff_ffff_ffff#64 ∧
          readU32 t errnoAddr = BitVec.ofNat 32 e := by
  cases reply with
  | ok count filled =>
      obtain ⟨⟨hLen, hMax, _⟩, hFill, _, hReg⟩ := h.result
      have hEmpty : filled = [] := by
        cases filled with
        | nil => rfl
        | cons _ _ => cases hFill
      exact ⟨hLen, hMax, hEmpty, hReg⟩
  | err e =>
      obtain ⟨hLo, hHi, hInt, hCell, hReg⟩ := h.result
      exact ⟨hLo, hHi, hInt, hReg, hCell⟩

/-- Composing `A64.run` and `A64.loaded` with `CallContract`: running a single `RET X30` loaded
at `s.pc` produces a valid success return for `Rows.write` when `X0` holds a bounded count. -/
theorem ret_satisfies_write_ok {lib : Nat → Prop} (s : State) (space maxErrno count : Nat)
    (errnoAddr : Word)
    (hLoaded : A64.loaded s.code s.pc [encode (.ret 30)])
    (hX0 : s.regs 0 = BitVec.ofNat 64 count)
    (hLen : count ≤ (s.regs 2).toNat)
    (hMax : count ≤ darwinIntMax) :
    ∃ t, A64.run 1 s = some t ∧
      CallContract lib Rows.write space maxErrno s t errnoAddr (.ok count []) := by
  have hRet : decode (encode (.ret 30)) = some (.ret 30) := by decide
  refine ⟨exec s (.ret 30), ?_, ?_⟩
  · have hNoFault : spFault s (.ret 30) = false := rfl
    simp [A64.run, step, hLoaded.1, hRet, hNoFault]
  · refine ⟨rfl, rfl, fun _ _ _ => rfl, rfl, fun _ _ _ _ => rfl, ?_⟩
    refine ⟨⟨hLen, hMax, trivial⟩, trivial, ?_, hX0⟩
    exact Nat.lt_of_le_of_lt hMax (by decide)

end Call
end Darwin
