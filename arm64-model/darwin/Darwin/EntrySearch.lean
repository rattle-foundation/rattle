-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryStores
import Darwin.StartupSearch
open A64 Darwin.EntryPath Darwin.EntryLayout Darwin.Stream
open Darwin.EntryStores

namespace Darwin.EntrySearch
open Darwin.StartupSearch

/-- Search after the six fixed prefix instructions. One unit of fuel is needed
for the boundary itself. Keep the subsequent store and signal checks. -/
def check (fuel : Nat) (img : Image) (b : ByteArray) : Option State := do
  let s := input b img
  guard (layout img b)
  guard (mainBytes img b)
  guard (prefixMatches s.code s.pc (prefixWords img))
  let p ← run 6 s
  let m ← seekBoundary (fun x => accepts x (.mapping 44 0x220000000)) fuel p
  let sig ← Darwin.EntryStores.scan (base+(offset img).toNat) (base+bounds b) 0 (reply m 0x220000000) sites
  guard (accepts sig .signal)
  let t ← run 8 (reply sig 0)
  guard (checkBytes t (base + bounds b) (expected.flatMap bytes))
  guard (checkBytes t 0x220000000 contents)
  if accepted img s t then some t else none

theorem sound {fuel : Nat} {img : Image} {b : ByteArray} {t : State}
    (pass : check fuel img b = some t) :
    let s := input b img
    layout img b = true ∧ mainBytes img b = true ∧ Startup.Result s (offset img) ∧
    ∃ k < fuel, ∃ m sig, run (6+k) s = some m ∧ m.code m.pc.toNat = none ∧
      accepts m (.mapping 44 0x220000000) = true ∧
      run 69 (reply m 0x220000000) = some sig ∧ accepts sig .signal = true ∧
      run 8 (reply sig 0) = some t ∧ arrived img s t ∧
      hasBytes t (base+bounds b) (expected.flatMap bytes) ∧ hasBytes t 0x220000000 contents ∧
      ∀ p ∈ sites, Writes (base+(offset img).toNat) (base+bounds b) (reply m 0x220000000) p := by
  simp [check,guard,Option.bind_eq_some_iff] at pass
  obtain ⟨layoutOK,mainOK,pre,p,six,m,seek,sig,copy,signal,last,finish,table,data,done,eq⟩ := pass
  subst last
  obtain ⟨k,lt,path,missing,req⟩ := seek_sound _ _ _ _ seek
  rw [scan_eq _ _ 0 _ sites (by decide)] at copy
  split at copy
  · rename_i walked
    have words := matches_loaded _ _ _ pre
    refine ⟨layoutOK,mainOK,?_,k,lt,m,sig,run_join six path,missing,req,copy,signal,finish,
      of_decide_eq_true done,checkBytes_sound table,checkBytes_sound data,?_⟩
    · cases img with
      | compiler => exact Startup.compiler_entry _ words
      | sum => exact Startup.file_sum_entry _ words
    · intro q h
      exact effects h (walk_sound (n:=0) (by rfl) walked q h)
  · contradiction

/-- Sufficient search fuel keeps the exact final state of the fixed-count replay. -/
theorem preserves {fuel : Nat} {img : Image} {b : ByteArray} {t : State}
    (room : afterPrefix img < fuel) (old : fused img b = some t) :
    check fuel img b = some t := by
  simp [fused,guard,Option.bind_eq_some_iff] at old
  obtain ⟨layoutOK,mainOK,pre,p,six,m,path,request,sig,copy,signal,last,finish,table,data,done,eq⟩ := old
  have missing : m.code m.pc.toNat = none := by
    simp only [accepts,callAt,Bool.and_eq_true,Option.isNone_iff_eq_none] at request
    exact request.1.1.1.1.1.1.1.2
  have seek := seek_complete (ok := fun x => accepts x (.mapping 44 0x220000000)) room path missing request
  simp [check,guard,Option.bind_eq_some_iff]
  exact ⟨layoutOK,mainOK,pre,p,six,m,seek,sig,copy,signal,last,finish,table,data,done,eq⟩

/-- The first host call may occur later on a larger image. The same six
store effects and outside-slot preservation apply after the modeled reply. -/
theorem all_slots {fuel : Nat} {img : Image} {b : ByteArray} {t : State}
    (pass : check fuel img b = some t) :
    ∃ k < fuel, ∃ m, run (6+k) (input b img) = some m ∧
      accepts m (.mapping 44 0x220000000) = true ∧
      ∀ i : Fin 6, ∃ p ∈ sites, p.slot = i.val ∧ expected[i.val]? = some p.value ∧
        WritesOnly (reply m 0x220000000) (base+bounds b) p := by
  obtain ⟨ok,_,_,k,lt,m,_,hm,_,acc,_,_,_,_,_,_,all⟩ := sound pass
  have valid := of_decide_eq_true (show decide _ = true from ok)
  have limit : base + bounds b + 48 ≤ 2^64 := by unfold bounds; omega
  refine ⟨k,lt,m,hm,acc,?_⟩
  intro i
  have full : ∀ k : Fin 6, k.val ∈ sites.map Site.slot := by decide
  obtain ⟨p,hp,eq⟩ := List.mem_map.mp (full i)
  obtain ⟨u,v,pre,one,_,code,dec,store,data⟩ := all p hp
  have fits : base+bounds b+8*p.slot+8 ≤ 2^64 := by omega
  have values : ∀ q ∈ sites, expected[q.slot]? = some q.value := by decide
  refine ⟨p,hp,eq,by rw [← eq]; exact values p hp,fits,u,v,pre,one,code,dec,store,data,?_⟩
  rw [store]
  exact write_frame u _ _ fits
end Darwin.EntrySearch
