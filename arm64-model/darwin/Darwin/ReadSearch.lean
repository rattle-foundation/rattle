-- SPDX-License-Identifier: Apache-2.0
import Darwin.StartupSearch
open A64 Darwin.Stream
namespace Darwin.ReadSearch

/-! Continue from the checked first read through the first write request.
The model supplies two bytes, then zero for EOF and close. Search checks
the original two bytes until the buffer pointer is passed on in X0. -/

def untilChecked (buf : Nat) (stop : State → Bool) : Nat → State → Option State
  | 0, _ => none
  | n+1, s =>
    if stop s then some s
    else if checked buf 2 s then step s >>= untilChecked buf stop n else none

theorem until_sound (buf : Nat) (stop : State → Bool) (n : Nat) (s t : State)
    (h : untilChecked buf stop n s = some t) :
    (∃ k < n, run k s = some t) ∧ stop t = true ∧
    ∀ i < 2, t.mem (buf+i) = s.mem (buf+i) := by
  suffices ∃ k < n, scan buf 2 k s = some t ∧ stop t = true by
    obtain ⟨k,lt,path,good⟩ := this
    obtain ⟨steps,frame⟩ := scan_sound _ _ _ _ _ path
    exact ⟨⟨k,lt,steps⟩,good,frame⟩
  induction n generalizing s with
  | zero => simp [untilChecked] at h
  | succ n ih =>
    rw [untilChecked] at h
    split at h
    · rename_i good
      cases Option.some.inj h
      exact ⟨0,by omega,rfl,good⟩
    · split at h
      · rename_i ok
        obtain ⟨u,st,tail⟩ := Option.bind_eq_some_iff.mp h
        obtain ⟨k,lt,path,good⟩ := ih u tail
        exact ⟨k+1,by omega,by simp [scan,ok,st,path],good⟩
      · contradiction

/-- A scan to a host call cannot stop at another missing fetch earlier. -/
theorem found_boundary {buf k fuel : Nat} {s t : State} {stop : State → Bool}
    (pass : scan buf 2 k s = some t) (limit : k < fuel) (ok : stop t = true)
    (boundary : ∀ u, stop u = true → u.code u.pc.toNat = none) :
    untilChecked buf stop fuel s = some t := by
  induction k generalizing s fuel with
  | zero =>
    simp [scan] at pass
    subst s
    cases fuel with
    | zero => omega
    | succ n => simp [untilChecked,ok]
  | succ k ih =>
    cases fuel with
    | zero => omega
    | succ fuel =>
      rw [scan] at pass
      split at pass
      · rename_i good
        obtain ⟨u,stepOk,rest⟩ := Option.bind_eq_some_iff.mp pass
        have no : stop s = false := by
          cases h : stop s with
          | false => rfl
          | true => simp [step,boundary s h] at stepOk
        simp [untilChecked,no,good,stepOk,ih rest (show k < fuel by omega)]
      · contradiction

/-- An internal marker can match before the original stop. Keep the remaining steps. -/
theorem found_inside {buf k fuel : Nat} {s t : State} {stop : State → Bool}
    (pass : scan buf 2 k s = some t) (limit : k < fuel) (ok : stop t = true) :
    ∃ u j, untilChecked buf stop fuel s = some u ∧ j ≤ k ∧ run j u = some t := by
  induction k generalizing s fuel with
  | zero =>
    simp [scan] at pass
    subst s
    cases fuel with
    | zero => omega
    | succ n => exact ⟨t,0,by simp [untilChecked,ok],by omega,rfl⟩
  | succ k ih =>
    cases fuel with
    | zero => omega
    | succ fuel =>
      cases h : stop s with
      | true => exact ⟨s,k+1,by simp [untilChecked,h],Nat.le_refl _,(scan_sound _ _ _ _ _ pass).1⟩
      | false =>
        rw [scan] at pass
        split at pass
        · rename_i good
          obtain ⟨u,stepOk,rest⟩ := Option.bind_eq_some_iff.mp pass
          obtain ⟨v,j,hit,le,tail⟩ := ih rest (show k < fuel by omega)
          exact ⟨v,j,by simp [untilChecked,h,good,stepOk,hit],by omega,tail⟩
        · contradiction

def atEOF (buf : Nat) (s : State) : Bool :=
  decide (s.pc = readTarget ∧ s.code s.pc.toNat = none ∧
    s.regs 0 = 3 ∧ (s.regs 1).toNat = buf + 2 ∧ s.regs 2 = 6)

def atClose (s : State) : Bool :=
  decide (s.pc = closeTarget ∧ s.code s.pc.toNat = none ∧ s.regs 0 = 3)

def handoff (buf : Nat) (s : State) : Bool := (s.regs 0).toNat == buf

def transfer (buf : Nat) (s : State) : Option State := do
  let e ← untilChecked buf (atEOF buf) 1024 s
  let c ← untilChecked buf atClose 1024 (reply e 0)
  untilChecked buf (handoff buf) 1024 (reply c 0)

theorem preserves_feed {buf : Nat} {s t : State} (old : feed buf s = some t) :
    ∃ u j, transfer buf s = some u ∧ j ≤ 136 ∧ run j u = some t := by
  simp [feed,Option.bind_eq_some_iff] at old
  obtain ⟨e,h1,ok1,c,h2,ok2,h3,ptr⟩ := old
  have first := found_boundary (stop := atEOF buf) h1 (show 268 < 1024 by decide)
    (decide_eq_true ok1) (fun u hu => (of_decide_eq_true hu).2.1)
  have second := found_boundary (stop := atClose) h2 (show 221 < 1024 by decide)
    (decide_eq_true ok2) (fun u hu => (of_decide_eq_true hu).2.1)
  obtain ⟨u,j,hit,le,tail⟩ := found_inside (stop := handoff buf) h3
    (show 136 < 1024 by decide) (by simp [handoff,ptr])
  exact ⟨u,j,by simp [transfer,first,second,hit],le,tail⟩

def readToWrite (s : State) (w : Word) : Option State := do
  let u ← transfer (s.regs 1).toNat (pair s w)
  Darwin.StartupSearch.seekBoundary (fun t => callAt t writeTarget) 7136 u

theorem preserves_write {s t : State} {w : Word} (old : toWrite s w = some t) :
    readToWrite s w = some t := by
  simp [toWrite,Option.bind_eq_some_iff] at old
  obtain ⟨src,read,write⟩ := old
  obtain ⟨u,j,h,le,tail⟩ := preserves_feed read
  obtain ⟨k,lt,steps,atWrite⟩ := seek_sound _ _ _ write
  have absent : t.code t.pc.toNat = none := by simp [callAt] at atWrite; exact atWrite.1.2
  have r := Darwin.StartupSearch.seek_complete (ok := fun a => callAt a writeTarget)
    (show j + k < 7136 by omega) (run_join tail steps) absent atWrite
  simp [readToWrite,h,r]

def ReadMoves (buf : Nat) (s u : State) : Prop :=
  ∃ e c, (∃ k < 1024, run k s = some e) ∧ atEOF buf e = true ∧
    (∃ k < 1024, run k (reply e 0) = some c) ∧ atClose c = true ∧
    (∃ k < 1024, run k (reply c 0) = some u) ∧ (u.regs 0).toNat = buf ∧
    ∀ i < 2, u.mem (buf+i) = s.mem (buf+i)

theorem transfer_sound {buf : Nat} {s u : State} (ok : transfer buf s = some u) :
    ReadMoves buf s u := by
  simp [transfer,Option.bind_eq_some_iff] at ok
  obtain ⟨e,h1,c,h2,h3⟩ := ok
  obtain ⟨p1,r1,m1⟩ := until_sound _ _ _ _ _ h1
  obtain ⟨p2,r2,m2⟩ := until_sound _ _ _ _ _ h2
  obtain ⟨p3,r3,m3⟩ := until_sound _ _ _ _ _ h3
  exact ⟨e,c,p1,r1,p2,r2,p3,eq_of_beq r3,
    fun i hi => (m3 i hi).trans ((m2 i hi).trans (m1 i hi))⟩

theorem write_sound {s t : State} {w : Word} (ok : readToWrite s w = some t) :
    ∃ u, ReadMoves (s.regs 1).toNat (pair s w) u ∧
      (∃ k < 7136, run k u = some t) ∧ callAt t writeTarget = true := by
  simp [readToWrite,Option.bind_eq_some_iff] at ok
  obtain ⟨u,h,pass⟩ := ok
  obtain ⟨k,lt,steps,_,atWrite⟩ := Darwin.StartupSearch.seek_sound _ _ _ _ pass
  exact ⟨u,transfer_sound h,⟨k,lt,steps⟩,atWrite⟩

open Darwin Darwin.Call Darwin.PairSum Darwin.Write Darwin.StartupSearch
def replay (b : ByteArray) (w : Word) (plan : List Nat) : Option State := do
  let s ← bootBySearch b
  let t ← readToWrite s w
  if checkLine t (sumOf w) then observedFinish plan t else none

theorem replay_sound {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (pass : replay b w plan = some t) :
    TraceFor ReadMoves 7136 (Path 32768 (startup.map Prod.snd)) b w plan t := by
  simp [replay,Option.bind_eq_some_iff] at pass
  obtain ⟨s,bootOk,u,writeOk,check,exitOk⟩ := pass
  obtain ⟨pre,path⟩ := search_spec.mp bootOk
  exact finish_trace pre path (reaches_read path) (write_sound writeOk) check exitOk

theorem preserves_search {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (success : verdictBySearch b w plan = some t) : replay b w plan = some t := by
  simp [verdictBySearch,replayFrom,Option.bind_eq_some_iff] at success
  obtain ⟨s,h,u,k,check,exitOk⟩ := success
  simp [replay,h,preserves_write k,check,exitOk]

theorem preserves_original {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (success : verdict b w plan = some t) : replay b w plan = some t :=
  preserves_search (preserves_verdict success)

end Darwin.ReadSearch
