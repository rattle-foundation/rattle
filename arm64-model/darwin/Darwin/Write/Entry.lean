-- SPDX-License-Identifier: Apache-2.0
import Darwin.Call

/-! From STP through BLR. The offset comes from two checked instructions.
The caller supplies the resolved slot and stack window. -/

open A64 Darwin.Call
set_option maxRecDepth 4096

namespace Darwin.Write

def limit : Word := 0x7ffff000#64

theorem ls (x : Word) :
    condHolds (addFlags x (~~~limit) 1) 9 = true ↔ x.toNat ≤ limit.toNat := by
  have hh (f : Flags) : condHolds f 9 = (!(f.c && !f.z)) := by rfl
  rw [hh, show ~~~limit = 18446744071562072063#64 by decide]
  simp only [addFlags, Bool.not_eq_true', Bool.and_eq_false_imp, decide_eq_true_eq,
    Bool.not_eq_false', beq_iff_eq]
  have h : (x + 18446744071562072063#64 + 1#64 = 0) ↔ x.toNat = 2147479552 := by
    rw [show (0 : Word) = limit + 18446744071562072063#64 + 1#64 by decide,
      BitVec.add_left_inj, BitVec.add_left_inj, ← BitVec.toNat_inj]
    rfl
  rw [h, show limit.toNat = 2147479552 by rfl, show (18446744071562072063#64).toNat = 18446744071562072063 by rfl]
  omega

def words : List (BitVec 32) := [0xd29e0009,0xf2afffe9,0xeb09005f,0x9a899042]

theorem decode_cap : words.map decode =
    [some (.movZ 9 0xf000 0), some (.movK 9 0x7fff 1),
     some (.subsReg 31 2 9 0), some (.csel 2 2 9 9)] := by decide

def capped (s : State) : State :=
 let a := exec s (.movZ 9 0xf000 0)
 let b := exec a (.movK 9 0x7fff 1)
 let c := exec b (.subsReg 31 2 9 0)
 exec c (.csel 2 2 9 9)

theorem count (s : State) :
    ((capped s).regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 := by
  have v : (capped s).regs 2 =
      (if condHolds (addFlags (s.regs 2) (~~~limit) 1) 9 then s.regs 2 else limit) := by
    simp [capped, exec, writeReg, nextPc, readReg, limit, show (31 : Fin 32).val = 31 by rfl, show (9 : Fin 32).val = 9 by rfl, show (2 : Fin 32) ≠ 9 by decide]
    rfl
  rw [v]
  simp only [ls]
  split
  · exact (Nat.min_eq_left ‹_›).symm
  · exact (Nat.min_eq_right (Nat.le_of_not_ge ‹_›)).symm

theorem advance {s : State} {w : BitVec 32} {i : Instr} (n : Nat)
    (hw : s.code s.pc.toNat = some w) (hi : decode w = some i)
    (ok : spFault s i = false) :
    run (n+1) s = run n (exec s i) :=
  A64.run_of_decode n hw hi ok

theorem execute (s : State) (h : loaded s.code s.pc words) :
    run 4 s = some (capped s) := by
  simp only [words, loaded] at h
  obtain ⟨ha,hb,hc,hd,_⟩ := h
  have da : decode 0xd29e0009#32 = some (.movZ 9 0xf000 0) := by decide
  have db : decode 0xf2afffe9#32 = some (.movK 9 0x7fff 1) := by decide
  have dc : decode 0xeb09005f#32 = some (.subsReg 31 2 9 0) := by decide
  have dd : decode 0x9a899042#32 = some (.csel 2 2 9 9) := by decide
  rw [advance 3 ha da rfl]
  rw [advance (s := exec s (.movZ 9 0xf000 0)) 2 hb db rfl]
  let b := exec (exec s (.movZ 9 0xf000 0)) (.movK 9 0x7fff 1)
  rw [advance (s := b) 1 hc dc rfl]
  rw [advance (s := exec b (.subsReg 31 2 9 0)) 0 hd dd rfl]
  rfl

theorem cap_at_entry (s : State) (h : loaded s.code s.pc words) :
    ∃ t, run 4 s = some t ∧ (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧ t.sp = s.sp ∧ t.mem = s.mem ∧
      t.code = s.code ∧ t.regs 27 = s.regs 27 ∧ t.pc = s.pc + 16 := by
  refine ⟨capped s, execute s h, count s, rfl, rfl, rfl, rfl, rfl, rfl, ?_⟩
  change s.pc + 4#64 + 4#64 + 4#64 + 4#64 = s.pc + 16
  simp only [BitVec.add_assoc]
  rfl

/-- The two instruction words must decode to the low and high halves of
the same import offset. The loader must resolve the slot separately. -/
structure Reloc where
  low : BitVec 32
  high : BitVec 32
  lo : Nat
  hi : Nat
  offset : Word
  first : decode low = some (.movZ 16 lo 0)
  second : decode high = some (.movK 16 hi 1)
  value : ((BitVec.ofNat 64 (lo &&& 0xffff) &&& ~~~(0xffff#64 <<< 16)) |||
    (BitVec.ofNat 64 (hi &&& 0xffff) <<< 16)) = offset

def callWords (p : Reloc) : List (BitVec 32) := [p.low,p.high,0x8b100370,0xf9400210,0xd63f0200]

variable {p : Reloc}

def called (p : Reloc) (s : State) : State :=
 let a := exec s (.movZ 16 p.lo 0)
 let b := exec a (.movK 16 p.hi 1)
 let c := exec b (.addReg 16 27 16 0)
 let d := exec c (.ldr 16 16 0)
 exec d (.blr 16)

theorem execute_call (s : State) (h : loaded s.code s.pc (callWords p)) :
    run 5 s = some (called p s) := by
  simp only [callWords, loaded] at h
  obtain ⟨ha,hb,hc,hd,he,_⟩ := h
  have da : decode p.low = some (.movZ 16 p.lo 0) := p.first
  have db : decode p.high = some (.movK 16 p.hi 1) := p.second
  have dc : decode 0x8b100370#32 = some (.addReg 16 27 16 0) := by decide
  have dd : decode 0xf9400210#32 = some (.ldr 16 16 0) := by decide
  have de : decode 0xd63f0200#32 = some (.blr 16) := by decide
  let a := exec s (.movZ 16 p.lo 0)
  let b := exec a (.movK 16 p.hi 1)
  let c := exec b (.addReg 16 27 16 0)
  let d := exec c (.ldr 16 16 0)
  rw [advance 4 ha da rfl, advance (s := a) 3 hb db rfl,
      advance (s := b) 2 hc dc rfl, advance (s := c) 1 hd dd rfl,
      advance (s := d) 0 he de rfl]
  rfl

theorem call_pc (s : State) :
    (called p s).pc = readMem s (s.regs 27 + p.offset) := by
  have read_eq (t : State) (a b : Word) (m : t.mem = s.mem) (e : a = b) :
      readMem t a = readMem s b := by
    subst b
    simp only [readMem,readByte,m]
  apply read_eq _ _ _ rfl
  simp [exec,readRegSP,readReg,nextPc,writeReg,
    show (16 : Fin 32).val = 16 by rfl, show (27 : Fin 32).val = 27 by rfl,
    show (27 : Fin 32) ≠ 16 by decide]
  simpa using p.value

theorem call_lr (s : State) : (called p s).regs 30 = s.pc + 20 := by
  change s.pc + 4#64 + 4#64 + 4#64 + 4#64 + 4#64 = _
  simp only [BitVec.add_assoc]
  rfl

theorem follow {s t : State} {n : Nat} (h : run n s = some t) (k : Nat) :
    run (n+k) s = run k t := by
  induction n generalizing s with
  | zero =>
    simp only [run, Option.some.injEq] at h
    rw [Nat.zero_add, h]
  | succ n ih =>
    rw [Nat.succ_add, run]
    rw [run] at h
    cases e : step s with
    | none => rw [e] at h; contradiction
    | some a =>
      rw [e] at h
      exact ih h

theorem nine (s : State) (h : loaded s.code s.pc (words ++ callWords p)) :
    run 9 s = some (called p (capped s)) := by
  change loaded _ _ (_ :: _ :: _ :: _ :: callWords p) at h
  rw [loaded, loaded, loaded, loaded] at h
  have head : loaded s.code s.pc words :=
    ⟨h.1,h.2.1,h.2.2.1,h.2.2.2.1,True.intro⟩
  exact (follow (execute s head) 5).trans (execute_call (capped s) h.2.2.2.2)

theorem preserved (p : Reloc) (s : State) :
    (called p s).regs 0 = s.regs 0 ∧ (called p s).regs 1 = s.regs 1 ∧
    (called p s).regs 2 = s.regs 2 ∧ (called p s).sp = s.sp ∧
    (called p s).mem = s.mem ∧ (called p s).code = s.code ∧
    (called p s).regs 27 = s.regs 27 := by
  exact ⟨rfl,rfl,rfl,rfl,rfl,rfl,rfl⟩

theorem entry_facts (s t : State) (h : loaded s.code s.pc (words ++ callWords p))
    (ran : run 9 s = some t) :
    t.pc = readMem s (s.regs 27 + p.offset) ∧
    t.regs 30 = s.pc + 36 ∧ t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
    (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
    t.sp = s.sp ∧ t.mem = s.mem ∧ t.code = s.code ∧ t.regs 27 = s.regs 27 := by
  have he := Option.some.inj (ran.symm.trans (nine s h))
  have hc : loaded s.code s.pc words := by
    rw [words, List.cons_append, List.cons_append, List.cons_append, List.cons_append,
        loaded, loaded, loaded, loaded] at h
    exact ⟨h.1,h.2.1,h.2.2.1,h.2.2.2.1,True.intro⟩
  obtain ⟨u,hu,len,a,b,sp,mem,code,base,pc⟩ := cap_at_entry s hc
  have eq := Option.some.inj ((execute s hc).symm.trans hu)
  rw [eq] at he
  subst t
  obtain ⟨x,y,z,d,e,f,g⟩ := preserved p u
  refine ⟨?_,?_,x.trans a,y.trans b,?_,d.trans sp,e.trans mem,f.trans code,g.trans base⟩
  · rw [call_pc,base]
    simp only [readMem,readByte,mem]
  · rw [call_lr,pc,BitVec.add_assoc]
    rfl
  · rw [z,len]
-- Start after the stack frame has been reserved. The pointer value in
-- the linked image is a premise, not a theorem about the dynamic linker.
theorem enter_write {s : State} {space : Nat} {target : Word}
    (h : loaded s.code s.pc (words ++ callWords p))
    (ready : Requires s space)
    (slot : readMem s (s.regs 27 + p.offset) = target) :
    ∃ t, run 9 s = some t ∧ Requires t space ∧ t.pc = target ∧
      t.regs 30 = s.pc + 36 ∧ t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      t.sp = s.sp ∧ t.mem = s.mem ∧ t.code = s.code ∧ t.regs 27 = s.regs 27 := by
  obtain ⟨t,ht⟩ : ∃ t, run 9 s = some t := ⟨_,nine s h⟩
  obtain ⟨pc,lr,a,b,n,sp,rest⟩ := entry_facts s t h ht
  refine ⟨t,ht,?_,pc.trans slot,lr,a,b,n,sp,rest⟩
  constructor
  · rw [sp]; exact ready.spAligned
  · unfold StackWindowNoWrap; rw [sp]; exact ready.stackRoom
-- Frame arithmetic follows A64Test.Calls (Foundation, Apache-2.0).
def frameWords : List (BitVec 32) := [0xa9bf7bfd, 0x910003fd]
def framed (s : State) : State :=
  let a := s.sp - 16
  {s with sp := a, pc := s.pc + 4 + 4,
          regs := fun i => if i = 29 then a else s.regs i,
          mem := (writeMem (writeMem s a (s.regs 29)) (a+8) (s.regs 30)).mem}

theorem frame_run {s : State} (h : loaded s.code s.pc frameWords)
    (hs : s.sp.toNat % 16 = 0) : run 2 s = some (framed s) := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0xa9bf7bfd#32 = some (.stp 29 30 31 3 126) := by decide
  have db : decode 0x910003fd#32 = some (.addImm 29 31 0) := by decide
  have ok : spFault s (.stp 29 30 31 3 126) = false := by simp [spFault, baseOf, hs]
  rw [advance 1 a da ok, advance (s := exec s (.stp 29 30 31 3 126)) 0 b db rfl]
  have sub : s.sp + pairOffset 126 = s.sp - 16 := by
    rw [show pairOffset 126 = -16 by decide, BitVec.sub_eq_add_neg]
  simp only [run, exec, nextPc, readReg, readRegSP, writeRegSP, writeReg,
    show ((31 : Fin 32).val == 31) = true from rfl,
    show ((29 : Fin 32).val == 31) = false from rfl,
    show ((30 : Fin 32).val == 31) = false from rfl,
    show ((3 : Fin 4).val == 1) = false from rfl,
    show ((3 : Fin 4).val == 2) = false from rfl,
    Bool.false_eq_true, if_false, if_true, sub,
    show BitVec.ofNat 64 4 = 4 from rfl, show BitVec.ofNat 64 0 = 0 from rfl,
    writeMem, show ∀ x : Word, x + 0 = x from fun x => BitVec.add_zero x, framed]

theorem frame_sp (s : State) : (framed s).sp = s.sp - 16 := rfl

theorem frame_space {s : State} {space : Nat} (ready : Requires s (space+16)) :
    Requires (framed s) space := by
  have h := ready.stackRoom
  unfold StackWindowNoWrap at h
  have ha := ready.spAligned
  have eq : (framed s).sp.toNat + 16 = s.sp.toNat := by
    rw [frame_sp,BitVec.toNat_sub,show (16 : Word).toNat = 16 by rfl]
    omega
  exact ⟨by omega,by unfold StackWindowNoWrap; omega⟩

theorem full_run {s : State} {space : Nat} (h : loaded s.code s.pc (frameWords ++ words ++ callWords p))
    (ready : Requires s (space+16)) :
    ∃ t, run 11 s = some t ∧ run 9 (framed s) = some t ∧
      loaded (framed s).code (framed s).pc (words ++ callWords p) := by
  rw [List.append_assoc, frameWords, List.cons_append, List.cons_append, List.nil_append, loaded, loaded] at h
  have two := frame_run (s := s) ⟨h.1,h.2.1,True.intro⟩ ready.spAligned
  have rest : loaded (framed s).code (framed s).pc (words ++ callWords p) := by
    have pc : (framed s).pc = s.pc + 4 + 4 := by rfl
    have code : (framed s).code = s.code := by rfl
    rw [pc,code]
    exact h.2.2
  exact ⟨_,(follow two 9).trans (nine _ rest),nine _ rest,rest⟩

-- The eight-byte import slot must not overlap the two saved words.
def slotAddr (p : Reloc) (s : State) : Word := s.regs 27 + p.offset

theorem outside_store (s : State) (addr value : Word) (i : Nat)
    (hi : addr.toNat + 8 ≤ 2^64) (outside : i < addr.toNat ∨ addr.toNat + 8 ≤ i) :
    (writeMem s addr value).mem i = s.mem i := by
  simp only [writeMem, BitVec.toNat_sub, BitVec.toNat_ofNat]
  split <;> first | rfl | omega

theorem frame_other {s : State} (room : 16 ≤ s.sp.toNat) (i : Nat)
    (outside : i + 16 < s.sp.toNat ∨ s.sp.toNat ≤ i) :
    (framed s).mem i = s.mem i := by
  let a := s.sp - 16
  have ha : a.toNat + 16 = s.sp.toNat := by
    simp only [a,BitVec.toNat_sub,show (16 : Word).toNat = 16 by rfl]; omega
  have hb : (a+8).toNat = a.toNat + 8 := by
    simp only [BitVec.toNat_add,show (8 : Word).toNat = 8 by rfl]; omega
  change (writeMem (writeMem s a (s.regs 29)) (a+8) (s.regs 30)).mem i = _
  rw [outside_store _ (a+8) _ i (by omega) (by omega),outside_store _ a _ i (by omega) (by omega)]

theorem read_same {a : Word} {s t : State}
    (same : ∀ k : Word, k.toNat < 8 → t.mem (a+k).toNat = s.mem (a+k).toNat) :
    readMem t a = readMem s a := by
  have eq (k : Word) (hk : k.toNat < 8) :
      readByte t (a+k) = readByte s (a+k) := by
    rw [readByte, readByte, same k hk]
  have zero := eq 0#64 (by decide)
  rw [BitVec.add_zero] at zero
  rw [readMem,readMem,eq 7 (by decide),eq 6 (by decide),eq 5 (by decide),
      eq 4 (by decide),eq 3 (by decide),eq 2 (by decide),eq 1 (by decide),zero]

theorem slot_safe {s : State} (room : 16 ≤ s.sp.toNat)
    (disjoint : (slotAddr p s).toNat + 8 + 16 ≤ s.sp.toNat) :
    readMem (framed s) (slotAddr p (framed s)) = readMem s (slotAddr p s) := by
  have slot : slotAddr p (framed s) = slotAddr p s := by
    unfold slotAddr
    rw [show (framed s).regs 27 = s.regs 27 by rfl]
  rw [slot]
  apply read_same
  intro k hk
  apply frame_other room
  left
  rw [BitVec.toNat_add]
  have upper := Nat.mod_le ((slotAddr p s).toNat + k.toNat) (2^64)
  omega

theorem write_entry {s : State} {space : Nat} {target : Word}
    (loadedStub : loaded s.code s.pc (frameWords ++ words ++ callWords p))
    (ready : Requires s (space+16))
    (below : (slotAddr p s).toNat + 8 + 16 ≤ s.sp.toNat)
    (slot : readMem s (slotAddr p s) = target) :
    ∃ t, run 11 s = some t ∧ Requires t space ∧ t.pc = target ∧
      t.regs 30 = s.pc + 44 ∧ t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      t.sp = s.sp - 16 ∧ t.mem = (framed s).mem ∧ t.code = s.code ∧ t.regs 27 = s.regs 27 := by
  obtain ⟨t,ht,ran,rest⟩ := full_run loadedStub ready
  have addr := (slot_safe (s := s) (by omega) below).trans slot
  obtain ⟨u,hu,r,pc,lr,x,y,n,sp,m,c,b⟩ := enter_write rest (frame_space ready) addr
  have eq := Option.some.inj (ran.symm.trans hu)
  subst u
  refine ⟨t,ht,r,pc,?_,x,y,n,sp,m,c,b⟩
  rw [lr,show (framed s).pc = s.pc + 4 + 4 by rfl,BitVec.add_assoc,BitVec.add_assoc]
  rfl

end Darwin.Write
