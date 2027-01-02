-- SPDX-License-Identifier: Apache-2.0
import Darwin.Acknowledged
import Darwin.Commands

/-! A pointwise check of a Darwin image and a supplied two-byte file.
    A match says nothing about another input, even for the same image. -/
namespace Darwin.FileReport
open A64 Darwin.Stream Darwin.Selected Darwin.Selected.Commands
open Darwin.Acknowledged Darwin.ReadSearch Darwin.WriteSearch

/-- File order is low byte first. Do not silently keep a prefix of a longer file. -/
def pack (lo hi : BitVec 8) : Word := (hi ++ lo).zeroExtend 64

theorem bytes (lo hi : BitVec 8) :
    (pack lo hi).extractLsb' 0 8 = lo ∧ (pack lo hi).extractLsb' 8 8 = hi := by
  unfold pack
  rw [BitVec.extractLsb'_setWidth_of_le (by decide), BitVec.extractLsb'_setWidth_of_le (by decide),
      BitVec.extractLsb'_append_eq_right, BitVec.extractLsb'_append_eq_left]
  exact ⟨rfl, rfl⟩

theorem sum (lo hi : BitVec 8) : sumOf (pack lo hi) = lo.toNat + hi.toNat := by
  rw [sumOf, (bytes lo hi).1, (bytes lo hi).2]

/-- Take the reported bytes from a modeled write, with one full acknowledgement.
    Require the command walk and the checked trace for all positive splits. -/
def report (image : ByteArray) (input : List (BitVec 8)) : Option (List (BitVec 8)) :=
  match input with
  | [lo, hi] =>
    let w := pack lo hi
    if checked image w then observeLine image w [(lineBytes (sumOf w)).length] else none
  | _ => none

theorem report_iff {image : ByteArray} {input line : List (BitVec 8)} :
    report image input = some line ↔
      ∃ lo hi, input = [lo, hi] ∧ checked image (pack lo hi) = true ∧
        line = stdout (lo.toNat + hi.toNat) := by
  match input with
  | [] | [_] | _ :: _ :: _ :: _ => simp [report]
  | [lo, hi] =>
    let w := pack lo hi
    have digits := decimal_utf8 (sumOf w) (by unfold sumOf; omega)
    have len : 0 < (lineBytes (sumOf w)).length := by simp [lineBytes]
    by_cases pass : checked image w = true
    · have ok : combined image w = true := (Bool.and_eq_true_iff.mp pass).2
      have obs := observeLine_eq ok [(lineBytes (sumOf w)).length]
        (by simp [digits]) (by simpa using len)
      change (if checked image w then observeLine image w [(lineBytes (sumOf w)).length] else none) = some line ↔ _
      rw [if_pos pass, obs, Option.some.injEq, eq_comm]
      change checked image (pack lo hi) = true at pass
      simp [w, sum, and_assoc, pass]
    · simp [report, show checked image (pack lo hi) ≠ true from pass]

/-- Every positive split of the reported bytes has a trace from this
    image's entry, agrees at the writes and requests exit zero. -/
theorem all_splits {image : ByteArray} {lo hi : BitVec 8} {line : List (BitVec 8)}
    (ok : report image [lo, hi] = some line)
    (plan : List Nat) (total : plan.sum = line.length) (pos : ∀ n ∈ plan, 0 < n) :
    Layout image ∧ observeLine image (pack lo hi) plan = some line ∧
    ∃ t, TraceFrom ExactRequests ReadMoves 7136 (viaMain image) (start image)
      (delta image) (pack lo hi) plan t ∧ t.pc = exitTarget ∧ t.regs 0 = 0 ∧
      ∀ status, Darwin.Exit.service ((t.regs 0).extractLsb' 0 32) (.normal status) → status = 0 := by
  obtain ⟨a,b,eq,pass,out⟩ := report_iff.mp ok
  cases eq
  rw [← sum] at out
  have digits := decimal_utf8 (sumOf (pack lo hi)) (by unfold sumOf; omega)
  have agree := observeLine_eq (b := image) (w := pack lo hi)
    (Bool.and_eq_true_iff.mp pass).2 plan (by rwa [out] at total) pos
  obtain ⟨layout,_,_,t,trace⟩ := checked_sound pass plan (by rwa [digits, ← out]) pos
  refine ⟨layout, by rwa [out], t, trace, ?_⟩
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,done⟩ := trace
  exact done.1.2.2

/-- No wrong line, truncated line or extra byte can match this pair. -/
theorem reject_wrong {image : ByteArray} {lo hi : BitVec 8} {claim : List (BitVec 8)}
    (bad : claim ≠ stdout (lo.toNat + hi.toNat)) :
    report image [lo, hi] ≠ some claim := by
  intro ok
  obtain ⟨a,b,eq,_,out⟩ := report_iff.mp ok
  cases eq
  exact bad out

/-- One concrete positive schedule exists for every report. -/
theorem full_write {image : ByteArray} {lo hi : BitVec 8} {line : List (BitVec 8)}
    (ok : report image [lo, hi] = some line) :
    0 < line.length ∧ observeLine image (pack lo hi) [line.length] = some line := by
  obtain ⟨a,b,eq,_,out⟩ := report_iff.mp ok
  cases eq
  have pos : 0 < line.length := by
    rw [out, ← decimal_utf8 _ (by omega)]
    simp [lineBytes]
  exact ⟨pos, (all_splits ok [line.length] (by simp) (by simpa using pos)).2.1⟩

open Darwin.Call Darwin.Write

/-- Track the file order through the reply, EOF and close. -/
theorem input_order {image : ByteArray} {lo hi : BitVec 8} {line : List (BitVec 8)}
    (ok : report image [lo, hi] = some line) :
    ∃ s src, viaMain image (start image) s ∧
      ReadReturn privateCell 4096 107 s (pair s (pack lo hi)) cell (.ok 2 [[lo, hi]]) ∧
      ReadMoves (s.regs 1).toNat (pair s (pack lo hi)) src ∧
      src.mem (s.regs 1).toNat = some lo ∧ src.mem ((s.regs 1).toNat + 1) = some hi := by
  have pos := (full_write ok).1
  obtain ⟨_,_,_,trace,_⟩ := all_splits ok [line.length] (by simp) (by simpa using pos)
  obtain ⟨s,src,_,_,route,_,_,_,_,rd,_,moves,_⟩ := trace
  rw [(bytes lo hi).1, (bytes lo hi).2] at rd
  refine ⟨s,src,route,rd,moves,?_⟩
  obtain ⟨_,_,_,bs,eq,_,data⟩ := read_success rd.toCallContract
  simp at eq
  subst bs
  obtain ⟨_,_,_,_,_,_,_,_,kept⟩ := moves
  exact ⟨(kept 0 (by decide)).trans (data 0 (by simp)),
         (kept 1 (by decide)).trans (data 1 (by simp))⟩

end Darwin.FileReport
