-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import A64
import Darwin.Signature
import Darwin.Rows
import Darwin.Call

/-! Named satisfiability witnesses and counter-witness refutations for `Darwin.Call`.

Every check here is a named `theorem` (not an anonymous `example`) so `Darwin.Axioms` gates all
of them during `lake build`. -/

namespace Darwin
namespace Checks
open A64 Darwin.Call

/-- Example system-library memory region for witnesses: a 4 KiB page at `0x2_0000_0000`. -/
def sampleLib (a : Nat) : Prop :=
  0x2_0000_0000 ≤ a ∧ a < 0x2_0000_1000

def sampleErrnoAddr : Word := 0x2_0000_0000#64

/-- Sample callee stack-depth bound used in concrete witnesses (`64 KiB`; not a claim about real
macOS — actual `space` is a parameter to be settled when the first real stub is proved). -/
def sampleSpace : Nat := 65536

/-- Sample Darwin `errno` upper bound used in concrete witnesses (`107`, matching `ELAST=107`
recorded in `probes/output/p2.txt` on macOS 27.0.1 / Apple clang 21.0.0; not a fixed constant of
`CallContract`). -/
def sampleMaxErrno : Nat := 107

/-! ## Positive satisfiability witnesses -/

/-- `Requires` (using `StackWindowNoWrap`) and `CallContract lib Rows.write` are satisfiable on an
error reply (`EAGAIN = 35`) with `-1` in `X0` and `35` stored little-endian in `sampleErrnoAddr`
(inside `sampleLib`). -/
theorem write_err_satisfiable :
    ∃ (s t : State),
      Requires s sampleSpace ∧
      CallContract sampleLib Rows.write sampleSpace sampleMaxErrno s t sampleErrnoAddr (.err 35) := by
  let s : State := {
    regs := fun i =>
      if i = 0 then 1#64
      else if i = 1 then 0x1_0000_0000#64
      else if i = 2 then 10#64
      else if i = 30 then 0x1_0000_4000#64
      else 0#64
    sp := 0x1_6f00_0000#64
    pc := 0x1_0000_8000#64
    code := fun _ => none
    mem := fun _ => none
  }
  let t : State := {
    s with
    pc := 0x1_0000_4000#64
    regs := fun i => if i = 0 then 0xffff_ffff_ffff_ffff#64 else s.regs i
    mem := fun a =>
      if a = sampleErrnoAddr.toNat then some 35#8
      else if a = sampleErrnoAddr.toNat + 1 then some 0#8
      else if a = sampleErrnoAddr.toNat + 2 then some 0#8
      else if a = sampleErrnoAddr.toNat + 3 then some 0#8
      else s.mem a
  }
  refine ⟨s, t, ⟨by decide, by unfold StackWindowNoWrap; decide⟩, rfl, rfl, ?_, rfl, ?_, ?_⟩
  · intro i hlo _
    have hne : i ≠ 0 := by intro h; subst h; omega
    simp [t, hne]
  · intro a _ hnotlib _
    simp only [sampleLib] at hnotlib
    have he : sampleErrnoAddr.toNat = 0x2_0000_0000 := rfl
    have h0 : a ≠ sampleErrnoAddr.toNat := by intro h; apply hnotlib; omega
    have h1 : a ≠ sampleErrnoAddr.toNat + 1 := by intro h; apply hnotlib; omega
    have h2 : a ≠ sampleErrnoAddr.toNat + 2 := by intro h; apply hnotlib; omega
    have h3 : a ≠ sampleErrnoAddr.toNat + 3 := by intro h; apply hnotlib; omega
    simp [t, h0, h1, h2, h3]
  · refine ⟨by decide, by decide, by decide, ?_, rfl⟩
    show readU32 t sampleErrnoAddr = 35#32
    decide

/-- `CallContract` is parameterized by `maxErrno` rather than hardcoded to a single SDK's `ELAST`:
an error above the 108-byte stub table (`e = 108`, with `maxErrno = 108`) is satisfiable. -/
theorem write_err_above_table_satisfiable :
    ∃ (s t : State),
      Requires s sampleSpace ∧
      CallContract sampleLib Rows.write sampleSpace 108 s t sampleErrnoAddr (.err 108) := by
  let s : State := {
    regs := fun i => if i = 30 then 0x1_0000_4000#64 else 0#64
    sp := 0x1_6f00_0000#64
    pc := 0x1_0000_8000#64
    code := fun _ => none
    mem := fun _ => none
  }
  let t : State := {
    s with
    pc := 0x1_0000_4000#64
    regs := fun i => if i = 0 then 0xffff_ffff_ffff_ffff#64 else s.regs i
    mem := fun a =>
      if a = sampleErrnoAddr.toNat then some 108#8
      else if a = sampleErrnoAddr.toNat + 1 then some 0#8
      else if a = sampleErrnoAddr.toNat + 2 then some 0#8
      else if a = sampleErrnoAddr.toNat + 3 then some 0#8
      else s.mem a
  }
  refine ⟨s, t, ⟨by decide, by unfold StackWindowNoWrap; decide⟩, rfl, rfl, ?_, rfl, ?_, ?_⟩
  · intro i hlo _
    have hne : i ≠ 0 := by intro h; subst h; omega
    simp [t, hne]
  · intro a _ hnotlib _
    simp only [sampleLib] at hnotlib
    have he : sampleErrnoAddr.toNat = 0x2_0000_0000 := rfl
    have h0 : a ≠ sampleErrnoAddr.toNat := by intro h; apply hnotlib; omega
    have h1 : a ≠ sampleErrnoAddr.toNat + 1 := by intro h; apply hnotlib; omega
    have h2 : a ≠ sampleErrnoAddr.toNat + 2 := by intro h; apply hnotlib; omega
    have h3 : a ≠ sampleErrnoAddr.toNat + 3 := by intro h; apply hnotlib; omega
    simp [t, h0, h1, h2, h3]
  · refine ⟨by decide, by decide, by decide, ?_, rfl⟩
    show readU32 t sampleErrnoAddr = 108#32
    decide

/-- Non-degenerate witness: a failing `_write` (`EBADF = 9`) with mapped memory above 4 GiB, live
`X19`–`X29`, and a callee that clobbers `X1`–`X18`, `flags`, `sampleSpace` bytes below `SP`, a
library global in `sampleLib`, and the `errno` cell. -/
theorem realistic_write_ebadf :
    let sCall : State :=
      { sp := 0x1_6eff_ffc0#64
        pc := 0x1_0000_8000#64
        code := fun _ => none
        mem := fun a => if 0x1_0000_0000 ≤ a then some 0#8 else none
        regs := fun i =>
          if i = 0 then 7#64 else if i = 1 then 0x1_0000_c000#64 else if i = 2 then 10#64
          else if i = 30 then 0x1_0000_4010#64 else BitVec.ofNat 64 (1000 + i.val) }
    let tCall : State :=
      { sCall with
        pc := 0x1_0000_4010#64
        flags := { n := true }
        regs := fun i =>
          if 19 ≤ i.val ∧ i.val ≤ 29 then sCall.regs i
          else if i = 0 then 0xffff_ffff_ffff_ffff#64 else 0xdead#64
        mem := fun a =>
          if a = 0x2_0000_0000 then some 9#8
          else if a = 0x2_0000_0001 ∨ a = 0x2_0000_0002 ∨ a = 0x2_0000_0003 then some 0#8
          else if a = 0x2_0000_0800 then some 1#8
          else if 0x1_6eff_ffc0 - sampleSpace ≤ a ∧ a < 0x1_6eff_ffc0 then some 0xaa#8
          else sCall.mem a }
    Requires sCall sampleSpace ∧
    CallContract sampleLib Rows.write sampleSpace sampleMaxErrno sCall tCall sampleErrnoAddr (.err 9) ∧
    tCall.regs 18 ≠ sCall.regs 18 ∧ tCall.flags ≠ sCall.flags := by
  intro sCall tCall
  refine ⟨⟨by decide, by unfold StackWindowNoWrap; decide⟩, ⟨rfl, rfl, ?_, rfl, ?_, ?_⟩, by decide, by decide⟩
  · intro i lo hi
    simp [tCall, lo, hi]
  · intro a hwin hnl _
    have hs : sCall.sp.toNat = 0x1_6eff_ffc0 := rfl
    have hz : sampleSpace = 65536 := rfl
    rw [hs] at hwin
    simp only [sampleLib] at hnl
    have h0 : a ≠ 0x2_0000_0000 := by omega
    have h1 : ¬ (a = 0x2_0000_0001 ∨ a = 0x2_0000_0002 ∨ a = 0x2_0000_0003) := by omega
    have h2 : a ≠ 0x2_0000_0800 := by omega
    simp [tCall, h0, h1, h2]
    omega
  · refine ⟨by decide, by decide, by decide, ?_, rfl⟩
    show readU32 tCall sampleErrnoAddr = 9#32
    decide

/-! ## Named refutation theorems (all gated by `Darwin.Axioms`) -/

/-- **Refused:** A return from `write` CANNOT clobber a byte at `0x1_0000_8000` (inside the
program's image / import pointer table below `s.sp - space` and outside `sampleLib`). -/
theorem w1_data_below_sp_refused :
    let s0 : State :=
      { regs := fun _ => 0#64, sp := 0x1_6f00_0000#64, pc := 0#64,
        code := fun _ => none, mem := fun _ => none }
    let t0 : State :=
      { s0 with mem := fun a => if a = 0x1_0000_8000 then some 0xff#8 else none }
    ¬ CallContract sampleLib Rows.write sampleSpace sampleMaxErrno s0 t0 sampleErrnoAddr (.ok 0 []) := by
  intro s0 t0 h
  have heq : t0.mem 0x1_0000_8000 = s0.mem 0x1_0000_8000 := by
    apply write_preserves_program_mem h 0x1_0000_8000
    · left; decide
    · simp only [sampleLib]; omega
  have hneq : t0.mem 0x1_0000_8000 ≠ s0.mem 0x1_0000_8000 := by decide
  exact hneq heq

/-- **Refused:** Caller `SP` alignment is in `Requires`, NOT a conclusion of `CallContract`. -/
theorem w2_spAligned_not_forced :
    ¬ (∀ (lib : Nat → Prop) (row : Signature) (space maxErrno : Nat) (s t : State) (e : Word)
          (r : Reply),
        CallContract lib row space maxErrno s t e r → s.sp.toNat % 16 = 0) := by
  intro hall
  let s : State :=
    { regs := fun _ => 0#64, sp := 0x1_6f00_0008#64, pc := 0#64,
      code := fun _ => none, mem := fun _ => none }
  have hret :
      CallContract sampleLib Rows.write sampleSpace sampleMaxErrno s s sampleErrnoAddr (.ok 0 []) :=
    ⟨rfl, rfl, fun _ _ _ => rfl, rfl, fun _ _ _ _ => rfl,
     ⟨⟨by decide, by decide, trivial⟩, trivial, by decide, rfl⟩⟩
  have hmod :=
    hall sampleLib Rows.write sampleSpace sampleMaxErrno s s sampleErrnoAddr (.ok 0 []) hret
  have hbad : s.sp.toNat % 16 ≠ 0 := by decide
  exact hbad hmod

/-- **Refused (part 1 — `filled` bytes tied to memory):** Two different byte payloads (`[[0#8]]`
vs `[[0xff#8]]`) CANNOT both match `t.mem` for any buffer `⟨0#64, 1⟩`, and an unmapped state `t1`
refuses `[[0#8]]` outright. -/
theorem w3_filled_bytes_tied_to_mem :
    let t1 : State :=
      { regs := fun i => if i = 0 then 1#64 else if i = 2 then 1#64 else 0#64,
        sp := 0x1_6f00_0000#64, pc := 0#64, code := fun _ => none, mem := fun _ => none }
    ¬ filledBytesMatch t1 [⟨0#64, 1⟩] [[0#8]] ∧
    ∀ t : State, ¬ (filledBytesMatch t [⟨0#64, 1⟩] [[0#8]] ∧
                    filledBytesMatch t [⟨0#64, 1⟩] [[0xff#8]]) := by
  intro t1
  constructor
  · rintro ⟨⟨_, hmem⟩, _⟩
    have h0 := hmem 0 (by decide)
    simp [t1] at h0
  · rintro t ⟨⟨⟨_, h1⟩, _⟩, ⟨⟨_, h2⟩, _⟩⟩
    have e1 := h1 0 (by decide)
    have e2 := h2 0 (by decide)
    rw [e1] at e2
    have hneq : some (0#8) ≠ some (0xff#8) := by decide
    exact hneq e2

/-- **Refused (part 2 — `write` rejects non-empty `filled`):** -/
theorem w3_write_nonempty_filled_refused :
    let s1 : State :=
      { regs := fun i => if i = 2 then 1#64 else 0#64, sp := 0x1_6f00_0000#64, pc := 0#64,
        code := fun _ => none, mem := fun _ => none }
    let t1 : State := { s1 with regs := fun i => if i = 0 then 1#64 else s1.regs i }
    ¬ CallContract sampleLib Rows.write sampleSpace sampleMaxErrno s1 t1 sampleErrnoAddr
        (.ok 1 [[0#8]]) := by
  intro s1 t1 h
  obtain ⟨_, _, hEmpty, _⟩ := write_reply_bounds h
  cases hEmpty

/-- **X18 check:** `CallContract` does NOT constrain `X18` — a return that clears `X18` is
accepted (leaving "compiled code never reads or writes `X18`" as a backend obligation). -/
theorem x18_unconstrained_by_contract :
    let s : State :=
      { regs := fun i => if i = 18 then 0x1234#64 else 0#64,
        sp := 0x1_6f00_0000#64, pc := 0#64, code := fun _ => none, mem := fun _ => none }
    let t : State := { s with regs := fun i => if i = 18 then 0#64 else s.regs i }
    CallContract sampleLib Rows.write sampleSpace sampleMaxErrno s t sampleErrnoAddr (.ok 0 []) := by
  intro s t
  refine ⟨rfl, rfl, ?_, rfl, fun _ _ _ _ => rfl,
    ⟨⟨by decide, by decide, trivial⟩, trivial, by decide, rfl⟩⟩
  intro i hlo _
  have hne : i ≠ 18 := by intro h; subst h; omega
  simp [t, hne]

/-- **Int-width upper half free:** An `int`-width row accepts arbitrary upper 32 bits in `X0` on
failure (`0x0000_0000_ffff_ffff`), matching the weak C ABI contract. -/
theorem w6_int_upper_half_free :
    let closeRow : Signature :=
      { symbol := "_close", mirName := "close", width := .int, params := [.fd] }
    let s : State :=
      { regs := fun _ => 0#64, sp := 0x1_6f00_0000#64, pc := 0#64,
        code := fun _ => none, mem := fun _ => none }
    let t : State :=
      { s with
        regs := fun i => if i = 0 then 0x0000_0000_ffff_ffff#64 else 0#64
        mem := fun a =>
          if a = sampleErrnoAddr.toNat then some 9#8
          else if a = sampleErrnoAddr.toNat + 1 then some 0#8
          else if a = sampleErrnoAddr.toNat + 2 then some 0#8
          else if a = sampleErrnoAddr.toNat + 3 then some 0#8
          else none }
    CallContract sampleLib closeRow sampleSpace sampleMaxErrno s t sampleErrnoAddr (.err 9) := by
  intro closeRow s t
  refine ⟨rfl, rfl, ?_, rfl, ?_, ?_⟩
  · intro i hlo _
    have hne : i ≠ 0 := by intro h; subst h; omega
    simp [t, s, hne]
  · intro a _ hnotlib _
    simp only [sampleLib] at hnotlib
    have he : sampleErrnoAddr.toNat = 0x2_0000_0000 := rfl
    have h0 : a ≠ sampleErrnoAddr.toNat := by intro h; apply hnotlib; omega
    have h1 : a ≠ sampleErrnoAddr.toNat + 1 := by intro h; apply hnotlib; omega
    have h2 : a ≠ sampleErrnoAddr.toNat + 2 := by intro h; apply hnotlib; omega
    have h3 : a ≠ sampleErrnoAddr.toNat + 3 := by intro h; apply hnotlib; omega
    simp [t, s, h0, h1, h2, h3]
  · refine ⟨by decide, by decide, by decide, ?_, ?_⟩
    · show readU32 t sampleErrnoAddr = 9#32
      decide
    · show (t.regs 0).extractLsb' 0 32 = 0xffff_ffff#32
      decide

end Checks
end Darwin
