-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileReport

/-! A failed check does not identify a counterexample. Recover a candidate
    number at the first write and validate it, including the command walk
    and every positive split. The requested number is never a replay input. -/
namespace Darwin.FileReport
open A64 Darwin.Stream Darwin.Selected Darwin.Selected.Commands
open Darwin.Acknowledged Darwin.ReadSearch Darwin.WriteSearch Darwin.PositiveWrites

/-- Never form an unbounded snapshot from the requested count. Decimal.value
    is only a guess. In particular its default zero still has to pass checkLine. -/
private def candidate (s : State) : Nat :=
  if (s.regs 2).toNat ≤ 4 then
    Darwin.Decimal.value ((snapshot s).dropLast.map BitVec.toNat)
  else 0

private theorem candidate_eq {s : State} {n : Nat} (ok : checkLine s n = true) :
    candidate s = n := by
  have req := line_sound ok
  have bound := line_bound ok
  have len := (Darwin.Decimal.canonical n bound).2.2.1
  have small : (s.regs 2).toNat ≤ 4 := by
    rw [req.2.1]
    simp only [lineBytes, List.length_append, List.length_map, List.length_cons, List.length_nil]
    split at len <;> try split at len
    all_goals omega
  rw [candidate, if_pos small, exact_snapshot req, lineBytes, List.dropLast_concat,
    recover n bound]
  exact (Darwin.Decimal.canonical n bound).1

private def finishValue (s : State) (n : Nat) :=
  checkLine s n && (schedules (lineBytes n).length).all fun p => (observedDynamic p s).isSome

private def inferValue (s : State) : Option Nat :=
  let n := candidate s
  if finishValue s n then some n else none

private theorem infer_iff (s : State) (n : Nat) :
    inferValue s = some n ↔ finishValue s n = true := by
  constructor
  · unfold inferValue
    dsimp only
    split
    · rename_i ok
      intro eq
      exact Option.some.inj eq ▸ ok
    · simp
  · intro ok
    have eq := candidate_eq (show checkLine s n = true from (Bool.and_eq_true_iff.mp ok).1)
    simp [inferValue,eq,ok]

def observedValue (image : ByteArray) (w : Word) : Option Nat := do
  guard (validate image && (replayEntry image).isSome)
  let s ← bootSelected image
  let t ← readToWrite s w
  inferValue t

/-- One replay recovers exactly the numbers validated by the original checker. -/
theorem observed_iff (image : ByteArray) (w : Word) (value : Word → Nat) :
    observedValue image w = some (value w) ↔ verify value image w = true := by
  cases hs : bootSelected image with
  | none => simp [observedValue,verify,combinedValue,checkValue,hs,guard]
  | some s =>
    cases ht : readToWrite s w with
    | none => simp [observedValue,verify,combinedValue,checkValue,hs,ht,guard]
    | some t =>
      simp [observedValue,verify,combinedValue,checkValue,hs,ht,guard,Option.bind_eq_some_iff,
        infer_iff,finishValue,Option.isSome_iff_ne_none,and_assoc]

inductive Result where
  | unknown
  | wrongSum (observed : Nat)
  | wrongClaim (observed : Nat)
  | agrees (observed : Nat)

def classify (image : ByteArray) (lo hi : BitVec 8) (claim : List (BitVec 8)) : Result :=
  match observedValue image (pack lo hi) with
  | none => .unknown
  | some n =>
    if n ≠ lo.toNat + hi.toNat then .wrongSum n
    else if stdout n ≠ claim then .wrongClaim n
    else .agrees n

/-- A sum counterexample needs a validated alternative, not a failed replay.
    A claim mismatch requires the original sum check to have succeeded. -/
theorem classify_sound (image : ByteArray) (lo hi : BitVec 8) (claim : List (BitVec 8)) :
    let w := pack lo hi
    match classify image lo hi claim with
    | .unknown => ∀ n, verify (fun _ => n) image w = false
    | .wrongSum n => verify (fun _ => n) image w = true ∧ n ≠ sumOf w ∧
        checked image w = false
    | .wrongClaim n => report image [lo, hi] = some (stdout n) ∧ stdout n ≠ claim
    | .agrees n => report image [lo, hi] = some claim ∧ claim = stdout n ∧ n = sumOf w := by
  dsimp only
  unfold classify
  cases h : observedValue image (pack lo hi) with
  | none =>
    intro n
    exact Bool.eq_false_iff.mpr fun ok => by
      have impossible := (observed_iff image (pack lo hi) (fun _ => n)).mpr ok
      rw [h] at impossible
      contradiction
  | some n =>
    dsimp only
    have sum_eq := sum lo hi
    by_cases bad : n ≠ lo.toNat + hi.toNat
    · rw [if_pos bad]
      have good := (observed_iff image (pack lo hi) (fun _ => n)).mp h
      have ne : n ≠ sumOf (pack lo hi) := by rwa [sum_eq]
      exact ⟨good,ne,Bool.eq_false_iff.mpr fun ok => ne (one_result good (g := sumOf) ok)⟩
    · rw [if_neg bad]
      have value : n = sumOf (pack lo hi) := by omega
      have good := (observed_iff image (pack lo hi) sumOf).mp (by rwa [← value])
      have line : report image [lo, hi] = some (stdout n) :=
        report_iff.mpr ⟨lo,hi,rfl,good,by rw [value, sum_eq]⟩
      by_cases same : stdout n = claim
      · rw [if_neg (fun ne => ne same)]
        exact ⟨same ▸ line,same.symm,value⟩
      · rw [if_pos same]
        exact ⟨line,same⟩

/-- Both a matching sum and a counterexample use acknowledged bytes. -/
theorem observed_writes {image : ByteArray} {w : Word} {n : Nat}
    (ok : observedValue image w = some n) (plan : List Nat)
    (total : plan.sum = (stdout n).length) (pos : ∀ count ∈ plan, 0 < count) :
    observeLine image w plan = some (stdout n) := by
  have pass := (observed_iff image w (fun _ => n)).mp ok
  exact observeValue_eq (value := fun _ => n) (Bool.and_eq_true_iff.mp pass).2 plan total pos

end Darwin.FileReport
