-- SPDX-License-Identifier: Apache-2.0
import Darwin.WriteSearch

namespace Darwin.PositiveWrites

/-- Positive counts adding up to n. Only used on lines of at most four bytes. -/
def schedules (n : Nat) : List (List Nat) :=
  if n = 0 then [[]] else
    (List.range n).flatMap fun i =>
      if h : i < n then (schedules (n - (i+1))).map (fun xs => (i+1)::xs) else []
termination_by n

theorem mem_schedules (xs : List Nat) (n : Nat) :
    xs ∈ schedules n ↔ xs.sum = n ∧ ∀ x ∈ xs, 0 < x := by
  induction xs generalizing n with
  | nil =>
    rw [schedules]
    split
    · simp_all
    · simp [List.mem_flatMap]
      grind
  | cons a xs ih =>
    rw [schedules]
    split
    · simp_all
    · rw [List.mem_flatMap]
      constructor
      · rintro ⟨i,hi,h⟩
        have lt := List.mem_range.mp hi
        rw [dif_pos lt,List.mem_map] at h
        obtain ⟨ys,hy,e⟩ := h
        cases e
        obtain ⟨sum,pos⟩ := (ih _).mp hy
        refine ⟨by rw [List.sum_cons]; omega,?_⟩
        intro x hx
        rcases List.mem_cons.mp hx with eq|mem
        · omega
        · exact pos x mem
      · rintro ⟨total,allpos⟩
        have ha := allpos a (by simp)
        rw [List.sum_cons] at total
        have lt : a-1 < n := by omega
        refine ⟨a-1,List.mem_range.mpr lt,?_⟩
        rw [dif_pos lt,List.mem_map]
        exact ⟨xs,(ih _).mpr ⟨by omega,fun x hx => allpos x (by simp [hx])⟩,by simp [Nat.sub_add_cancel ha]⟩
end Darwin.PositiveWrites

namespace Darwin.WriteSearch
open A64 Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch PositiveWrites

/-- Run to the first write once. Try every ordered split of the expected
line into positive counts, starting each schedule from that same state. -/
def allPositive (b : ByteArray) (w : Word) : Bool :=
  match bootBySearch b with
  | none => false
  | some s =>
    match readToWrite s w with
    | none => false
    | some t =>
      checkLine t (sumOf w) &&
        (schedules (lineBytes (sumOf w)).length).all fun plan =>
          (observedDynamic plan t).isSome

-- The reverse direction needs at least one schedule to recover the shared
-- execution. A single full write suffices because the line includes LF.
theorem allPositive_iff (b : ByteArray) (w : Word) :
    allPositive b w = true ↔
      ∀ plan : List Nat, plan.sum = (lineBytes (sumOf w)).length →
        (∀ x ∈ plan, 0 < x) → ∃ t, replay b w plan = some t := by
  have nonempty : ∃ plan : List Nat, plan.sum = (lineBytes (sumOf w)).length ∧
      ∀ x ∈ plan, 0 < x := by
    exact ⟨[(lineBytes (sumOf w)).length],by simp,by simp [lineBytes]⟩
  constructor
  · intro ok plan sum pos
    unfold allPositive at ok
    split at ok
    · contradiction
    · rename_i s boot
      split at ok
      · contradiction
      · rename_i u rd
        simp only [Bool.and_eq_true] at ok
        obtain ⟨good,all⟩ := ok
        have hit := List.all_eq_true.mp all plan ((mem_schedules ..).mpr ⟨sum,pos⟩)
        simpa [replay,boot,rd,good] using Option.isSome_iff_exists.mp hit
  · intro ok
    obtain ⟨plan,sum,pos⟩ := nonempty
    obtain ⟨t,h⟩ := ok plan sum pos
    simp [replay,Option.bind_eq_some_iff] at h
    obtain ⟨s,boot,u,rd,good,_⟩ := h
    unfold allPositive
    rw [boot]
    simp only [rd,good,Bool.true_and,List.all_eq_true]
    intro p hp
    obtain ⟨sum',pos'⟩ := (mem_schedules ..).mp hp
    simpa [replay,boot,rd,good,Option.isSome_iff_exists] using ok p sum' pos'

theorem allPositive_sound {b : ByteArray} {w : Word} (ok : allPositive b w = true)
    (plan : List Nat) (sum : plan.sum = (lineBytes (sumOf w)).length)
    (pos : ∀ n ∈ plan, 0 < n) :
    ∃ t, TraceWith ExactRequests ReadMoves 7136 (Path 32768 (startup.map Prod.snd)) b w plan t := by
  obtain ⟨t,hit⟩ := (allPositive_iff b w).mp ok plan sum pos
  exact ⟨t,replay_requests hit⟩

end Darwin.WriteSearch
