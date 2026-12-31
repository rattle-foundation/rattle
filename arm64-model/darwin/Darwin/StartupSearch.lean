-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileSum
open A64 Darwin.Stream
namespace Darwin.StartupSearch

/-! Stop at the first missing instruction. The expected event must match
there. A missing word elsewhere or exhausted fuel rejects the trace. -/

def seekBoundary (ok : State → Bool) : Nat → State → Option State
  | 0, _ => none
  | n+1, s =>
    if (s.code s.pc.toNat).isNone then
      if ok s then some s else none
    else step s >>= seekBoundary ok n

theorem seek_sound (ok : State → Bool) (n : Nat) (s t : State)
    (h : seekBoundary ok n s = some t) :
    ∃ k < n, run k s = some t ∧ t.code t.pc.toNat = none ∧ ok t = true := by
  induction n generalizing s with
  | zero => simp [seekBoundary] at h
  | succ n ih =>
    rw [seekBoundary] at h
    split at h
    · rename_i missing
      split at h
      · rename_i good
        cases Option.some.inj h
        exact ⟨0,by omega,rfl,by simpa using missing,good⟩
      · contradiction
    · obtain ⟨u,st,tail⟩ := Option.bind_eq_some_iff.mp h
      obtain ⟨k,lt,path,boundary,good⟩ := ih u tail
      exact ⟨k+1,by omega,by simp [run,st,path],boundary,good⟩

def driveUntil (fuel : Nat) : List Event → State → Option State
  | [], s => seekBoundary atReadRequest fuel s
  | e::es, s => do
    let u ← seekBoundary (fun t => accepts t e) fuel s
    driveUntil fuel es (respond u e)

inductive Path (fuel : Nat) : List Event → State → State → Prop where
  | finish {s t k} (lt : k < fuel) (steps : run k s = some t)
      (ok : atReadRequest t = true) : Path fuel [] s t
  | next {e es s u t k} (lt : k < fuel) (steps : run k s = some u)
      (ok : accepts u e = true) (rest : Path fuel es (respond u e) t) :
      Path fuel (e::es) s t

theorem drive_sound (fuel : Nat) (es : List Event) (s t : State)
    (h : driveUntil fuel es s = some t) : Path fuel es s t := by
  induction es generalizing s with
  | nil =>
    obtain ⟨_,lt,path,_,good⟩ := seek_sound atReadRequest fuel s t h
    exact .finish lt path good
  | cons e es ih =>
    rw [driveUntil] at h
    obtain ⟨u,first,rest⟩ := Option.bind_eq_some_iff.mp h
    obtain ⟨_,lt,path,_,good⟩ := seek_sound (fun t => accepts t e) fuel s u first
    exact .next lt path good (ih _ rest)

theorem seek_complete {ok : State → Bool} {s t : State} {k n : Nat}
    (lt : k < n) (steps : run k s = some t) (missing : t.code t.pc.toNat = none)
    (good : ok t = true) : seekBoundary ok n s = some t := by
  induction k generalizing s n with
  | zero =>
    simp [run] at steps
    subst s
    cases n with
    | zero => omega
    | succ n => simp [seekBoundary,missing,good]
  | succ k ih =>
    cases n with
    | zero => omega
    | succ n =>
      rw [run] at steps
      obtain ⟨a,st,rest⟩ := Option.bind_eq_some_iff.mp steps
      have hit : (s.code s.pc.toNat).isNone = false := by
        cases h : s.code s.pc.toNat with
        | none => simp [step,h] at st
        | some w => rfl
      rw [seekBoundary,hit]
      simpa [st] using ih (n := n) (by omega) rest

theorem drive_complete {fuel : Nat} {es : List Event} {s t : State}
    (p : Path fuel es s t) : driveUntil fuel es s = some t := by
  induction p with
  | finish lt steps ok =>
    have missing := ok
    simp [atReadRequest,callAt] at missing
    exact seek_complete lt steps (by grind) ok
  | @next e es s u t k lt steps ok rest ih =>
    have missing : u.code u.pc.toNat = none := by
      cases e <;> simp [accepts,callAt] at ok <;> grind
    have first := seek_complete (ok := fun a => accepts a e) lt steps missing ok
    simp [driveUntil,first,ih]

theorem drive_iff (fuel : Nat) (es : List Event) (s t : State) :
    driveUntil fuel es s = some t ↔ Path fuel es s t :=
  ⟨drive_sound fuel es s t,drive_complete⟩

theorem of_schedule {fuel : Nat} {es : List (Nat × Event)} {s t : State}
    (old : StartupPath es s t) (done : atReadRequest t = true)
    (fits : ∀ p ∈ es, p.1 < fuel) (last : 4713 < fuel) :
    Path fuel (es.map Prod.snd) s t := by
  induction old with
  | reach steps => exact .finish last steps done
  | @call k e es s u t steps args tail ih =>
    exact .next (fits (k,e) (by simp)) steps args
      (ih done (fun p hp => fits p (List.mem_cons_of_mem _ hp)))

theorem keep_boot {b : ByteArray} {t : State} (old : boot b = some t) :
    driveUntil 32768 (startup.map Prod.snd) (init b) = some t := by
  simp [boot,guard,Option.bind_eq_some_iff] at old
  obtain ⟨_,path,⟨⟨atRead,fd⟩,cap⟩,room⟩ := old
  have done : atReadRequest t = true := by simp [atReadRequest,atRead,fd,cap,room]
  exact drive_complete (of_schedule (Darwin.Stream.drive_sound _ _ _ path) done
    (by simp [startup]) (by decide))

def bootBySearch (b : ByteArray) : Option State := do
  guard (prefixMatches (init b).code (init b).pc (Darwin.Startup.words 0xd2986289 0xf2a00009))
  driveUntil 32768 (startup.map Prod.snd) (init b)

theorem preserves_boot {b : ByteArray} {t : State} (old : boot b = some t) :
    bootBySearch b = some t := by
  have found := keep_boot old
  simp [boot,guard,Option.bind_eq_some_iff] at old
  simp [bootBySearch,guard,old.1,found]

theorem search_spec {b : ByteArray} {t : State} :
    bootBySearch b = some t ↔
    prefixMatches (init b).code (init b).pc (Darwin.Startup.words 0xd2986289 0xf2a00009) = true ∧
    Path 32768 (startup.map Prod.snd) (init b) t := by
  simp [bootBySearch,guard,Option.bind_eq_some_iff,drive_iff]

def verdictBySearch (b : ByteArray) (w : Word) (plan : List Nat) : Option State :=
  replayFrom (bootBySearch b) w plan

/-- All plans and outcomes after a previously successful boot, including rejections. -/
theorem same_after_boot {b : ByteArray} {s : State} (old : boot b = some s)
    (w : Word) (plan : List Nat) :
    verdictBySearch b w plan = verdict b w plan := by
  simp [verdictBySearch, verdict, preserves_boot old, old]

theorem preserves_verdict {b : ByteArray} {w : Word} {plan : List Nat} {last : State}
    (old : verdict b w plan = some last) :
    verdictBySearch b w plan = some last := by
  cases h : boot b with
  | none => simp [verdict,replayFrom,h] at old
  | some s => exact (same_after_boot h w plan).trans old

theorem reaches_read {fuel : Nat} {es : List Event} {s t : State}
    (p : Path fuel es s t) : atReadRequest t = true := by
  induction p with
  | finish _ _ h => exact h
  | next _ _ _ _ ih => exact ih

theorem search_sound {b : ByteArray} {w : Word} {plan : List Nat} {last : State}
    (ok : verdictBySearch b w plan = some last) :
    EvidenceFor (Path 32768 (startup.map Prod.snd)) b w plan last := by
  simp [verdictBySearch,replayFrom,Option.bind_eq_some_iff] at ok
  obtain ⟨s,hboot,t,reach,check,done⟩ := ok
  obtain ⟨pre,steps⟩ := search_spec.mp hboot
  exact finish_evidence pre steps (reaches_read steps) reach check done

end Darwin.StartupSearch
