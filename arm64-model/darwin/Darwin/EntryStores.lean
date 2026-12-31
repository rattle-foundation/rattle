-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryLayout
open A64 Darwin.EntryPath Darwin.EntryLayout Darwin.Stream
namespace Darwin.EntryStores

/-! Observe the six table stores between the mapping and signal replies.
The addresses and instruction counts describe these linked examples only.
The memory guarantee applies to each observed step in isolation. -/

/-- Count from the mapping reply. The PC displacement is relative to entry. -/
structure Site where
  count : Nat
  rel : Nat
  word : BitVec 32
  reg : Fin 32
  slot : Nat
  value : Word

def sites : List Site :=
  [⟨7,0x134,0xf90001d8,24,0,0x220000018⟩,
   ⟨8,0x138,0xf9000dd7,23,3,0x220000000⟩,
   ⟨50,0x190,0xf90005d8,24,1,0x22000001c⟩,
   ⟨51,0x194,0xf90011d7,23,4,0x220000010⟩,
   ⟨60,0x1ec,0xf90009d8,24,2,0x22000001c⟩,
   ⟨61,0x1f0,0xf90015d7,23,5,0x220000018⟩]

def Seen (loc addr : Nat) (s : State) (p : Site) : Prop :=
  ∃ u v, run p.count s = some u ∧ step u = some v ∧
    u.pc.toNat = loc+p.rel ∧ u.code u.pc.toNat = some p.word ∧
    (u.regs 14).toNat = addr ∧ u.regs p.reg = p.value ∧
    hasBytes v (addr+8*p.slot) (bytes p.value)

/-- Reference observation of the stores without running to the next host call. -/
def walk (loc addr : Nat) : Nat → State → List Site → Bool
  | _, _, [] => true
  | n, s, p :: ps =>
    if p.count < n then false else
    match run (p.count - n) s with
    | none => false
    | some u =>
      match step u with
      | none => false
      | some v =>
        u.pc.toNat == loc+p.rel && u.code u.pc.toNat == some p.word &&
        (u.regs 14).toNat == addr && u.regs p.reg == p.value &&
        checkBytes v (addr+8*p.slot) (bytes p.value) &&
        walk loc addr (p.count+1) v ps

theorem walk_sound {loc addr : Nat} {start cur : State} {n : Nat} {ps : List Site}
    (pre : run n start = some cur) (ok : walk loc addr n cur ps = true) :
    ∀ p ∈ ps, Seen loc addr start p := by
  induction ps generalizing n cur with
  | nil => simp
  | cons p ps ih =>
    rw [walk] at ok
    split at ok
    · contradiction
    · rename_i order
      split at ok
      · contradiction
      · rename_i u gap
        split at ok
        · contradiction
        · rename_i v one
          simp only [Bool.and_eq_true, beq_iff_eq] at ok
          obtain ⟨⟨⟨⟨⟨pc,word⟩,dest⟩,reg⟩,data⟩,rest⟩ := ok
          have reached := run_join pre gap
          rw [Nat.add_sub_of_le (Nat.le_of_not_gt order)] at reached
          have next : run 1 u = some v := by simp [run, one]
          intro q h
          rcases List.mem_cons.mp h with rfl|later
          · exact ⟨u,v,reached,one,pc,word,dest,reg,checkBytes_sound data⟩
          · exact ih (run_join reached next) rest q later

def witnessed (img : Image) (b : ByteArray) : Option State := do
  let m ← run (6 + afterPrefix img) (input b img)
  guard (walk (base+(offset img).toNat) (base+bounds b) 0 (reply m 0x220000000) sites)
  layoutReplay img b

theorem witnessed_sound {img : Image} {b : ByteArray} {t : State}
    (h : witnessed img b = some t) :
    layoutReplay img b = some t ∧
    ∃ m, run (6 + afterPrefix img) (input b img) = some m ∧
      accepts m (.mapping 44 0x220000000) = true ∧
      ∀ p ∈ sites, Seen (base+(offset img).toNat) (base+bounds b) (reply m 0x220000000) p := by
  simp [witnessed, guard, Option.bind_eq_some_iff] at h
  obtain ⟨m,hm,ok,ht⟩ := h
  obtain ⟨_,m',_,hm',acc,_⟩ := (checked_sound ht).2.1
  rw [hm] at hm'
  cases hm'
  exact ⟨ht,m,hm,acc,walk_sound (n := 0) rfl ok⟩
theorem run_split (m n : Nat) (s : State) :
    run (m+n) s = (run m s >>= run n) := by
  induction m generalizing s with
  | zero => simp [run]
  | succ m ih =>
    rw [Nat.succ_add,run,run]
    cases h : step s with
    | none => rfl
    | some t => exact ih t

def scan (loc addr : Nat) : Nat → State → List Site → Option State
  | n,s,[] => run (69-n) s
  | n,s,p::ps => do
    let u ← run (p.count-n) s
    let v ← step u
    guard (u.pc.toNat == loc+p.rel && u.code u.pc.toNat == some p.word &&
      (u.regs 14).toNat == addr && u.regs p.reg == p.value &&
      checkBytes v (addr+8*p.slot) (bytes p.value))
    scan loc addr (p.count+1) v ps

def fits : Nat → List Site → Bool
  | n,[] => n ≤ 69
  | n,p::ps => n ≤ p.count && fits (p.count+1) ps

theorem fits_le {n : Nat} {ps : List Site} (h : fits n ps = true) : n ≤ 69 := by
  induction ps generalizing n with
  | nil => simpa [fits] using h
  | cons p ps ih =>
    simp [fits] at h
    have := ih h.2
    omega

theorem guard_bind (a b : Prop) [Decidable a] [Decidable b] (r : Option State) :
    ((if a then some () else failure).bind fun _ => if b then r else none)
      = (if a ∧ b then r else none) := by
  by_cases ha : a
  · rw [if_pos ha]
    by_cases hb : b <;> simp [ha,hb]
  · rw [if_neg ha, if_neg (fun h : a ∧ b => ha h.1)]
    rfl

theorem scan_eq (loc addr : Nat) (n : Nat) (s : State) (ps : List Site)
    (h : fits n ps = true) :
    scan loc addr n s ps = if walk loc addr n s ps then run (69-n) s else none := by
  induction ps generalizing n s with
  | nil => simp [scan,walk]
  | cons p ps ih =>
    simp [fits] at h
    have := fits_le h.2
    have splitLen : 69-n = p.count-n + (69-(p.count+1)+1) := by omega
    rw [scan,walk,splitLen,run_split]
    cases hg : run (p.count-n) s with
    | none => simp [Nat.not_lt.mpr h.1]
    | some u =>
      cases hv : step u with
      | none => simp [Nat.not_lt.mpr h.1,hv]
      | some v =>
        simp only [Option.bind_eq_bind,Option.bind_some,hv]
        rw [ih _ v h.2]
        simp [Nat.not_lt.mpr h.1,run,hv,guard]
        exact guard_bind _ _ _

/-- Check stores on the way to the signal call, sharing the entry replay. -/
def fused (img : Image) (b : ByteArray) : Option State := do
  let s := input b img
  guard (layout img b)
  guard (mainBytes img b)
  guard (prefixMatches s.code s.pc (prefixWords img))
  let p ← run 6 s
  let m ← run (afterPrefix img) p
  guard (accepts m (.mapping 44 0x220000000))
  let sig ← scan (base+(offset img).toNat) (base+bounds b) 0 (reply m 0x220000000) sites
  guard (accepts sig .signal)
  let t ← run 8 (reply sig 0)
  guard (checkBytes t (base + bounds b) (expected.flatMap bytes))
  guard (checkBytes t 0x220000000 contents)
  if accepted img s t then some t else none

theorem fused_eq (img : Image) (b : ByteArray) : fused img b = witnessed img b := by
  unfold fused witnessed layoutReplay replayAt enterAt
  rw [run_split]
  cases hp : run 6 (input b img) with
  | none => simp [hp,guard] <;> repeat' first | split | simp
  | some p =>
    cases hm : run (afterPrefix img) p with
    | none => simp [hp,hm,guard] <;> repeat' first | split | simp
    | some m =>
      simp only [Option.bind_eq_bind,Option.bind_some,hp,hm]
      rw [scan_eq _ _ 0 _ sites (by decide)]
      simp [guard]
      repeat' first | rfl | split | simp_all

theorem instructions (p : Site) (hp : p ∈ sites) :
    decode p.word = some (.str p.reg 14 p.slot) ∧ p.reg.val ≠ 31 ∧ p.slot < 6 := by
  simp only [sites,List.mem_cons,List.not_mem_nil,or_false] at hp
  rcases hp with rfl|rfl|rfl|rfl|rfl|rfl <;> decide

def Writes (loc addr : Nat) (s : State) (p : Site) : Prop :=
  ∃ u v, run p.count s = some u ∧ step u = some v ∧
    u.pc.toNat = loc + p.rel ∧ u.code u.pc.toNat = some p.word ∧
    decode p.word = some (.str p.reg 14 p.slot) ∧
    v = writeMem (nextPc u) (BitVec.ofNat 64 (addr + 8*p.slot)) p.value ∧
    hasBytes v (addr+8*p.slot) (bytes p.value)

theorem effects {loc addr : Nat} {s : State} {p : Site}
    (hp : p ∈ sites) (h : Seen loc addr s p) : Writes loc addr s p := by
  obtain ⟨u,v,pre,one,pc,word,dest,reg,data⟩ := h
  obtain ⟨dec,nz,_⟩ := instructions p hp
  refine ⟨u,v,pre,one,pc,word,dec,?_,data⟩
  have he := step_of_decode word dec (by rfl)
  rw [one] at he
  rw [Option.some.inj he]
  have reg14 : readRegSP u 14 = u.regs 14 := rfl
  have src : readReg u p.reg = p.value := by simp [readReg,nz,reg]
  simp only [exec,reg14,src,← dest,Nat.mul_comm p.slot 8,BitVec.ofNat_add,BitVec.ofNat_toNat]

  simp

theorem replay_writes {img : Image} {b : ByteArray} {t : State}
    (h : witnessed img b = some t) :
    layoutReplay img b = some t ∧
    ∃ m, run (6 + afterPrefix img) (input b img) = some m ∧
      accepts m (.mapping 44 0x220000000) = true ∧
      ∀ p ∈ sites, Writes (base+(offset img).toNat) (base+bounds b) (reply m 0x220000000) p := by
  obtain ⟨ht,m,hm,acc,all⟩ := witnessed_sound h
  exact ⟨ht,m,hm,acc,fun p hp => effects hp (all p hp)⟩

theorem write_frame (u : State) (a : Nat) (w : Word) (limit : a+8 ≤ 2^64)
    (x : Nat) (outside : x < a ∨ a+8 ≤ x) :
    (writeMem (nextPc u) (BitVec.ofNat 64 a) w).mem x = u.mem x := by
  simp only [writeMem, nextPc]
  rw [if_neg]
  rintro ⟨hx,delta⟩
  have ha : a < 2^64 := by omega
  rw [BitVec.toNat_sub,BitVec.toNat_ofNat,BitVec.toNat_ofNat,Nat.mod_eq_of_lt hx,
      Nat.mod_eq_of_lt ha] at delta
  omega

def WritesOnly (s : State) (addr : Nat) (p : Site) : Prop :=
  let a := addr + 8*p.slot
  a+8 ≤ 2^64 ∧
  ∃ u v, run p.count s = some u ∧ step u = some v ∧
    u.code u.pc.toNat = some p.word ∧ decode p.word = some (.str p.reg 14 p.slot) ∧
    v = writeMem (nextPc u) (BitVec.ofNat 64 a) p.value ∧
    hasBytes v a (bytes p.value) ∧
    ∀ x, x < a ∨ a+8 ≤ x → v.mem x = u.mem x

/-- Every slot has its own store with the expected value. Each such step
preserves every byte outside that slot, even when the slot was prefilled. -/
theorem all_slots {img : Image} {b : ByteArray} {t : State}
    (h : fused img b = some t) :
    layoutReplay img b = some t ∧
    ∃ m, run (6 + afterPrefix img) (input b img) = some m ∧
      accepts m (.mapping 44 0x220000000) = true ∧
      ∀ i : Fin 6, ∃ p ∈ sites, p.slot = i.val ∧ expected[i.val]? = some p.value ∧
        WritesOnly (reply m 0x220000000) (base+bounds b) p := by
  obtain ⟨ht,m,hm,acc,all⟩ := replay_writes ((fused_eq img b) ▸ h)
  have limit := (bounds_agree ht).2.2.1
  refine ⟨ht,m,hm,acc,?_⟩
  intro i
  have full : ∀ k : Fin 6, k.val ∈ sites.map Site.slot := by decide
  obtain ⟨p,hp,eq⟩ := List.mem_map.mp (full i)
  obtain ⟨u,v,pre,one,_,code,dec,store,data⟩ := all p hp
  have fits : base+bounds b+8*p.slot+8 ≤ 2^64 := by omega
  have values : ∀ q ∈ sites, expected[q.slot]? = some q.value := by decide
  refine ⟨p,hp,eq,by rw [← eq]; exact values p hp,fits,u,v,pre,one,code,dec,store,data,?_⟩
  rw [store]
  exact write_frame u _ _ fits

end Darwin.EntryStores
