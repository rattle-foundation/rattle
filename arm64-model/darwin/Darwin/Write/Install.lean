-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Stage
open A64 Darwin.Call

namespace Darwin.Write

theorem loaded_of_index {code : Nat → Option (BitVec 32)} {pc : Word}
    {ws : List (BitVec 32)} (bound : pc.toNat + 4 * ws.length ≤ 2^64)
    (fetch : ∀ i, i < ws.length → code (pc.toNat + 4*i) = ws[i]?) :
    loaded code pc ws := by
  induction ws generalizing pc with
  | nil => trivial
  | cons w ws ih =>
    constructor
    · simpa using fetch 0 (by simp)
    cases ws with
    | nil => trivial
    | cons x xs =>
      simp only [List.length_cons] at bound
      have step : (pc + 4).toNat = pc.toNat + 4 := by
        rw [BitVec.toNat_add, show (4 : Word).toNat = 4 by rfl, Nat.mod_eq_of_lt (by omega)]
      apply ih
      · rw [step, List.length_cons]; omega
      · intro i hi
        rw [step, show pc.toNat + 4 + 4*i = pc.toNat + 4*(i+1) by omega]
        exact fetch (i+1) (by simpa using hi)

/-- Install the file slice in a model state, keeping all bytes outside it.
    Only four-byte offsets from the supplied PC are populated. -/
def install (s : State) (image : ByteArray) (start : Nat) : State :=
  let b := stubBytes image start
  let words := pack b
  { s with
    code := fun a => if s.pc.toNat ≤ a ∧ a < s.pc.toNat+220 then
      if (a - s.pc.toNat) % 4 = 0 then words[(a - s.pc.toNat)/4]? else none
      else s.code a
    mem := fun a => if s.pc.toNat ≤ a ∧ a < s.pc.toNat+220 then
      b[a - s.pc.toNat]? else s.mem a }

/-- Check the PC and, for reads, the entire requested output range. This is
    stricter than checking just the count passed to the host after capping.
    A zero-sized range may start within the code. -/
def entryFits (s : State) (op : Op) : Bool :=
  let a := (s.regs 1).toNat
  let n := (s.regs 2).toNat
  decide (s.pc.toNat % 4 = 0 ∧ s.pc.toNat + 220 ≤ 2^64) &&
    match op with
    | .write => true
    | .read => decide (a + n ≤ 2^64 ∧
        (n = 0 ∨ a + n ≤ s.pc.toNat ∨ s.pc.toNat + 220 ≤ a))

theorem read_separate {s : State} (ok : entryFits s .read = true)
    {i : Nat} (lo : s.pc.toNat ≤ i) (hi : i < s.pc.toNat+220) :
    ¬inBuffer i ⟨s.regs 1,(s.regs 2).toNat⟩ := by
  simp only [entryFits, Bool.and_eq_true, decide_eq_true_eq] at ok
  simp only [inBuffer]
  omega

theorem installed {s : State} {image : ByteArray} {start : Nat} {op : Op} {place : Placement}
    (ok : matchesStub image start op place = true)
    (bound : s.pc.toNat + 220 ≤ 2^64) :
    start + 220 ≤ image.size ∧
    loaded (install s image start).code s.pc (pack (place.bytes op)) ∧
    mapped op (install s image start) place := by
  obtain ⟨size,eq⟩ := of_decide_eq_true ok
  refine ⟨size,?_,?_⟩
  · have len : (pack (place.bytes op)).length = 55 := by cases place <;> cases op <;> decide
    apply loaded_of_index (by rw [len]; exact bound)
    intro i hi
    rw [len] at hi
    simp only [install, if_pos (show s.pc.toNat ≤ s.pc.toNat + 4*i ∧
      s.pc.toNat + 4*i < s.pc.toNat+220 by omega), Nat.add_sub_cancel_left, eq]
    simp
  · intro i hi
    simp only [install, if_pos (show s.pc.toNat ≤ s.pc.toNat + i ∧
      s.pc.toNat + i < s.pc.toNat+220 by omega), Nat.add_sub_cancel_left, eq]

theorem installed_read {s : State} {image : ByteArray} {start : Nat} {a : Word}
    (bound : a.toNat + 8 ≤ 2^64)
    (outside : a.toNat + 8 ≤ s.pc.toNat ∨ s.pc.toNat + 220 ≤ a.toNat) :
    readMem (install s image start) a = readMem s a := by
  have byte (k : Word) (h : k.toNat < 8) :
      readByte (install s image start) (a+k) = readByte s (a+k) := by
    have addr : (a+k).toNat = a.toNat+k.toNat := by
      rw [BitVec.toNat_add, Nat.mod_eq_of_lt (by omega)]
    simp only [readByte, install, addr, if_neg (show ¬(s.pc.toNat ≤ a.toNat+k.toNat ∧
      a.toNat+k.toNat < s.pc.toNat+220) by omega)]
  have zero : readByte (install s image start) a = readByte s a := by simpa using byte 0 (by decide)
  unfold readMem
  rw [byte 7 (by decide), byte 6 (by decide), byte 5 (by decide), byte 4 (by decide),
      byte 3 (by decide), byte 2 (by decide), byte 1 (by decide), zero]

/-- A matching file slice supplies both views of the bytes for stage_read and
    stage_write. The caller supplies the initial PC, stack and library layout.
    The two import pointers are preserved, whatever their original values.
    No claim about the system loader or the identity of either callee. -/
theorem install_io {s : State} {image : ByteArray} {start space : Nat} {op : Op}
    {place : Placement} {lib : Nat → Prop}
    (ok : matchesStub image start op place = true)
    (fits : entryFits s op = true)
    (bounded : s.pc.toNat + 220 + 16 + space ≤ s.sp.toNat)
    (slotSpace : (slotAddr place.errno s).toNat + 8 + 16 + space ≤ s.sp.toNat)
    (callSpace : (slotAddr (place.io op) s).toNat + 8 + 16 ≤ s.sp.toNat)
    (saved : ∀ i, (s.sp-16).toNat ≤ i → i < s.sp.toNat → ¬lib i)
    (shared : ∀ i, inTable s i ∨ inSlot s i place → ¬lib i)
    (sep : ∀ a, a = slotAddr (place.io op) s ∨ a = slotAddr place.errno s →
      a.toNat + 8 ≤ s.pc.toNat ∨ s.pc.toNat + 220 ≤ a.toNat) :
    start + 220 ≤ image.size ∧ s.pc.toNat % 4 = 0 ∧
    LoadedIO op (install s image start) space lib place ∧
    readMem (install s image start) (slotAddr (place.io op) s) = readMem s (slotAddr (place.io op) s) ∧
    readMem (install s image start) (slotAddr place.errno s) = readMem s (slotAddr place.errno s) := by
  have top := s.sp.isLt
  obtain ⟨size,fetch,data⟩ := installed (s := s) ok (by omega)
  simp only [entryFits, Bool.and_eq_true, decide_eq_true_eq] at fits
  have align := fits.1.1
  exact ⟨size,align,⟨fetch,data,bounded,slotSpace,callSpace,saved,shared⟩,
    installed_read (by omega) (sep _ (.inl rfl)), installed_read (by omega) (sep _ (.inr rfl))⟩

theorem install_read {s : State} {image : ByteArray} {start space : Nat}
    {place : Placement} {lib : Nat → Prop}
    (ok : matchesStub image start .read place = true)
    (fits : entryFits s .read = true)
    (ready : Requires s (space+16))
    (bounded : s.pc.toNat + 220 + 16 + space ≤ s.sp.toNat)
    (slotSpace : (slotAddr place.errno s).toNat + 8 + 16 + space ≤ s.sp.toNat)
    (callSpace : (slotAddr (place.io .read) s).toNat + 8 + 16 ≤ s.sp.toNat)
    (saved : ∀ i, (s.sp-16).toNat ≤ i → i < s.sp.toNat → ¬(exceptOutput s lib) i)
    (table : ∀ i, inTable s i → ¬lib i)
    (slot : ∀ i, inSlot s i place → ¬exceptOutput s lib i)
    (sep : ∀ a, a = slotAddr (place.io .read) s ∨ a = slotAddr place.errno s →
      a.toNat + 8 ≤ s.pc.toNat ∨ s.pc.toNat + 220 ≤ a.toNat) :
    ∃ t, run 11 (install s image start) = some t ∧ Requires t space ∧ t.pc = readMem s (slotAddr (place.io .read) s) ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      (∀ u err addr n filled, CallContract lib Rows.read space err t u addr (.ok n filled) →
        n ≤ (s.regs 2).toNat ∧ n ≤ 0x7ffff000 ∧
        ∃ y bs, run 4 u = some y ∧ restored s y (BitVec.ofNat 64 n) ∧
          filled = [bs] ∧ bs.length = n ∧ y.mem = u.mem ∧
          ∀ i, (hi : i < bs.length) → y.mem ((s.regs 1).toNat+i) = some bs[i]) ∧
      (∀ u err addr e, CallContract lib Rows.read space err t u addr (.err e) →
        addr.toNat + 4 ≤ 2^64 →
        ∃ v, run 7 u = some v ∧ v.pc = readMem s (slotAddr place.errno s) ∧
          v.regs 30 = s.pc + 72 ∧ v.sp = t.sp ∧
          ∀ w, ErrorReturn v w addr → (∀ i, inTable s i → w.mem i = v.mem i) →
            ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧
              restored s y (-linuxResult e)) := by
  have shared : ∀ i, inTable s i ∨ inSlot s i place → ¬exceptOutput s lib i := by
    intro i h
    rcases h with h | h
    · have outside := table i h
      unfold inTable at h
      exact fun hit => hit.elim outside (read_separate fits (by omega) (by omega))
    · exact slot i h
  obtain ⟨_,_,io,callee,errno⟩ := install_io ok fits bounded slotSpace callSpace saved shared sep
  have req : Requires (install s image start) (space+16) := ⟨ready.spAligned,ready.stackRoom⟩
  obtain ⟨t,run11,space',pc,x,y,n,success,failure⟩ := stage_read (lib := lib) io req
  refine ⟨t,run11,space',pc.trans ?_,x,y,n,success,?_⟩
  · exact callee
  intro u err addr e reply fit
  obtain ⟨v,run7,accessor,rest⟩ := failure u err addr e reply fit
  refine ⟨v,run7,accessor.trans ?_,rest⟩
  exact errno

theorem install_write {s : State} {image : ByteArray} {start space : Nat}
    {place : Placement} {lib : Nat → Prop}
    (ok : matchesStub image start .write place = true)
    (fits : entryFits s .write = true)
    (ready : Requires s (space+16))
    (bounded : s.pc.toNat + 220 + 16 + space ≤ s.sp.toNat)
    (slotSpace : (slotAddr place.errno s).toNat + 8 + 16 + space ≤ s.sp.toNat)
    (callSpace : (slotAddr (place.io .write) s).toNat + 8 + 16 ≤ s.sp.toNat)
    (saved : ∀ i, (s.sp-16).toNat ≤ i → i < s.sp.toNat → ¬lib i)
    (shared : ∀ i, inTable s i ∨ inSlot s i place → ¬lib i)
    (sep : ∀ a, a = slotAddr (place.io .write) s ∨ a = slotAddr place.errno s →
      a.toNat + 8 ≤ s.pc.toNat ∨ s.pc.toNat + 220 ≤ a.toNat) :
    ∃ t, run 11 (install s image start) = some t ∧ Requires t space ∧ t.pc = readMem s (slotAddr (place.io .write) s) ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      (∀ u err addr n filled, CallContract lib Rows.write space err t u addr (.ok n filled) →
        n ≤ (s.regs 2).toNat ∧ n ≤ 0x7ffff000 ∧
        ∃ y, run 4 u = some y ∧ restored s y (BitVec.ofNat 64 n)) ∧
      (∀ u err addr e, CallContract lib Rows.write space err t u addr (.err e) →
        addr.toNat + 4 ≤ 2^64 →
        ∃ v, run 7 u = some v ∧ v.pc = readMem s (slotAddr place.errno s) ∧
          v.regs 30 = s.pc + 72 ∧ v.sp = t.sp ∧
          ∀ w, ErrorReturn v w addr → (∀ i, inTable s i → w.mem i = v.mem i) →
            ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧
              restored s y (-linuxResult e)) := by
  obtain ⟨_,_,io,callee,errno⟩ := install_io ok fits bounded slotSpace callSpace saved shared sep
  have req : Requires (install s image start) (space+16) := ⟨ready.spAligned,ready.stackRoom⟩
  obtain ⟨t,run11,space',pc,x,y,n,success,failure⟩ := stage_write (lib := lib) io req
  refine ⟨t,run11,space',pc.trans ?_,x,y,n,success,?_⟩
  · exact callee
  intro u err addr e reply fit
  obtain ⟨v,run7,accessor,rest⟩ := failure u err addr e reply fit
  refine ⟨v,run7,accessor.trans ?_,rest⟩
  exact errno

end Darwin.Write
