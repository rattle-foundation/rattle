-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryStores
import Darwin.PositiveWrites

namespace Darwin.ThroughMain
open A64 Darwin.Stream Darwin.StartupSearch Darwin.EntryPath Darwin.EntryLayout Darwin.EntryStores
open Darwin.ReadSearch Darwin.WriteSearch

/-- A known call at the end of a run must be the next event of the path. -/
theorem consume {s u t : State} {k fuel : Nat} {e : Event} {es : List Event}
    (path : Path fuel (e::es) s t) (lt : k < fuel)
    (steps : run k s = some u) (ok : accepts u e = true) :
    Path fuel es (respond u e) t := by
  have missing : u.code u.pc.toNat = none := by
    cases e <;> simp [accepts,callAt] at ok <;> grind
  have first := seek_complete (ok := fun a => accepts a e) lt steps missing ok
  have h := drive_complete path
  rw [driveUntil,first] at h
  exact drive_sound _ _ _ _ h

/-- Remove a known prefix from the run before the next call. The time
already spent is charged against the original search budget. -/
theorem split_call {s u v : State} {k n : Nat}
    (pre : run n s = some u) (whole : run k s = some v)
    (missing : v.code v.pc.toNat = none) :
    ∃ r, k = n+r ∧ run r u = some v := by
  by_cases le : n ≤ k
  · have eq : k = n+(k-n) := by omega
    refine ⟨k-n,eq,?_⟩
    rw [eq,run_split,pre] at whole
    exact whole
  · have eq : n = k+((n-k-1)+1) := by omega
    rw [eq,run_split,whole,Option.bind_eq_bind,Option.bind_some,run] at pre
    simp [step,missing] at pre

def rest : List Event :=
  [.mapping 2097136 0x222000000,.openFile,.metadata]

def viaMain (b : ByteArray) (s t : State) : Prop :=
  ∃ m sig main alloc,
    run 124 s = some m ∧ accepts m (.mapping 44 0x220000000) = true ∧
    (∀ i : Fin 6, ∃ p ∈ sites, p.slot = i.val ∧ expected[i.val]? = some p.value ∧
      WritesOnly (reply m 0x220000000) (base+bounds b) p) ∧
    run 69 (reply m 0x220000000) = some sig ∧ accepts sig .signal = true ∧
    run 8 (reply sig 0) = some main ∧ arrived .sum s main ∧
    hasBytes main (base+bounds b) (expected.flatMap bytes) ∧
    hasBytes main 0x220000000 contents ∧
    ∃ r, 8+r < 32768 ∧ run r main = some alloc ∧
      accepts alloc (.mapping 2104 0x221000000) = true ∧
      Path 32768 rest (reply alloc 0x221000000) t

theorem splice {b : ByteArray} {u t : State}
    (hit : fused .sum b = some u)
    (path : Path 32768 (startup.map Prod.snd) (init b) t) :
    viaMain b (init b) t := by
  obtain ⟨layout,m,steps,acc,slots⟩ := all_slots hit
  obtain ⟨_,⟨_,other,sig,steps',_,signal,ok,enter,main,table,data⟩,_⟩ := checked_sound layout
  rw [steps] at steps'
  cases steps'
  have one := consume path (k:=124) (by decide) steps acc
  have two := consume one (k:=69) (by decide) signal ok
  cases two with
  | @next e es start alloc last k lt runTo req afterCall =>
    have missing : alloc.code alloc.pc.toNat = none := by
      simp [accepts,callAt] at req
      exact req.1.1.1.1.1.1.1.2
    obtain ⟨r,eq,tail⟩ := split_call enter runTo missing
    exact ⟨m,sig,u,alloc,steps,acc,slots,signal,ok,enter,main,table,data,r,
      by omega,tail,req,afterCall⟩

/-- Require the entry stores on the same file as the positive-write replay. -/
def check (b : ByteArray) (w : Word) : Bool :=
  (fused .sum b).isSome && allPositive b w

theorem sound {b : ByteArray} {w : Word} (pass : check b w = true)
    (plan : List Nat) (sum : plan.sum = (lineBytes (sumOf w)).length)
    (pos : ∀ n ∈ plan, 0 < n) :
    ∃ t, TraceWith ExactRequests ReadMoves 7136 (viaMain b) b w plan t := by
  simp only [check,Bool.and_eq_true] at pass
  obtain ⟨present,ok⟩ := pass
  obtain ⟨u,hit⟩ := Option.isSome_iff_exists.mp present
  obtain ⟨t,s,src,write,initial,path,rest⟩ := allPositive_sound ok plan sum pos
  exact ⟨t,s,src,write,initial,splice hit path,rest⟩

end Darwin.ThroughMain
