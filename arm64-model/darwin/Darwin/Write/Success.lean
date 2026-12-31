-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Entry

/-! Preserve the saved pair across a write and restore it on either success layout.
A short write and a zero return are both successes. -/

open A64 Darwin.Call
set_option maxRecDepth 4096

namespace Darwin.Write

-- Saved-pair lemma from Foundation test/A64Test/Calls.lean (Apache-2.0).
private theorem saved (s : State) (a : Word) (x y : Word) :
    let t := writeMem (writeMem s a x) (a + 8) y
    readMem t a = x ∧ readMem t (a + 8) = y := by
  dsimp
  have eight : (8#64).toNat = 8 := rfl
  rw [readMem_writeMem_apart, readMem_writeMem, readMem_writeMem]
  · exact ⟨rfl, rfl⟩
  · simp only [BitVec.toNat_sub, BitVec.toNat_add]; omega
  · simp only [BitVec.toNat_sub, BitVec.toNat_add]; omega

theorem intact {s t u : State} {lib : Nat → Prop} {space err : Nat} {addr : Word} {reply : Reply}
    (h : CallContract lib Rows.write space err t u addr reply)
    (room : 16 ≤ s.sp.toNat) (sp : t.sp = s.sp - 16) (mem : t.mem = (framed s).mem)
    (sep : ∀ i, t.sp.toNat ≤ i → i < s.sp.toNat → ¬lib i) :
    readMem u u.sp = s.regs 29 ∧ readMem u (u.sp+8) = s.regs 30 := by
  have ha : t.sp.toNat + 16 = s.sp.toNat := by
    rw [sp, BitVec.toNat_sub,show (16 : Word).toNat = 16 by rfl]; omega
  have hb : (t.sp+8).toNat = t.sp.toNat + 8 := by
    rw [BitVec.toNat_add,show (8 : Word).toNat = 8 by rfl]; omega
  have intactWord (a : Word) (lo : t.sp.toNat ≤ a.toNat) (hi : a.toNat+8 ≤ s.sp.toNat) :
      readMem u a = readMem (framed s) a := by
    apply read_same
    intro k hk
    have ab : (a+k).toNat = a.toNat + k.toNat := by
      rw [BitVec.toNat_add, Nat.mod_eq_of_lt (by omega)]
    rw [write_preserves_program_mem h _ (Or.inr (by omega)) (sep _ (by omega) (by omega)),mem]
  rw [h.sp,intactWord t.sp (by omega) (by omega),intactWord (t.sp+8) (by omega) (by omega),sp]
  exact saved s (s.sp-16) (s.regs 29) (s.regs 30)

def returnWords : List (BitVec 32) := [0xa8c17bfd,0xd65f03c0]

theorem restore_preserving {u : State} (h : loaded u.code u.pc returnWords) (aligned : u.sp.toNat % 16 = 0) :
    ∃ v, run 2 u = some v ∧ v.sp = u.sp + 16 ∧ v.regs 29 = readMem u u.sp ∧
      v.regs 30 = readMem u (u.sp+8) ∧ v.pc = v.regs 30 ∧ v.regs 0 = u.regs 0 ∧
      v.mem = u.mem ∧ v.code = u.code := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0xa8c17bfd#32 = some (.ldp 29 30 31 1 2) := by decide
  have db : decode 0xd65f03c0#32 = some (.ret 30) := by decide
  have ok : spFault u (.ldp 29 30 31 1 2) = false := by simp [spFault, baseOf, aligned]
  rw [advance 1 a da ok, advance (s := exec u (.ldp 29 30 31 1 2)) 0 b db rfl]
  exact ⟨_,rfl,rfl,rfl,rfl,rfl,rfl,rfl,rfl⟩

theorem restore {u : State} (h : loaded u.code u.pc returnWords) (aligned : u.sp.toNat % 16 = 0) :
    ∃ v, run 2 u = some v ∧ v.sp = u.sp + 16 ∧ v.regs 29 = readMem u u.sp ∧
      v.regs 30 = readMem u (u.sp+8) ∧ v.pc = v.regs 30 ∧ v.regs 0 = u.regs 0 := by
  obtain ⟨v,path,sp,fp,lr,pc,value,_⟩ := restore_preserving h aligned
  exact ⟨v,path,sp,fp,lr,pc,value⟩

inductive Shape where
  | wide
  | compact

def Shape.jump : Shape → BitVec 32
  | .wide => 0x540008e1
  | .compact => 0x54000521

def Shape.imm : Shape → Nat
  | .wide => 71
  | .compact => 41

def Shape.exitOffset : Shape → Word
  | .wide => 332
  | .compact => 212

def checkWords (shape : Shape) : List (BitVec 32) := [0xb100041f,shape.jump]

theorem nonerror (x : Word) (h : x.toNat ≤ 0x7ffff000) :
    condHolds (addFlags x 1 0) 1 = true := by
  have ne : x + 1 ≠ 0 := by
    intro eq
    have eq := congrArg BitVec.toNat eq
    rw [BitVec.toNat_add,show (1 : Word).toNat = 1 by rfl,Nat.mod_eq_of_lt (by omega),
        show (0 : Word).toNat = 0 by rfl] at eq
    omega
  change (!(x + 1 + 0 == (0 : Word))) = true
  simp
  exact ne

theorem branch {shape : Shape} {u : State} (h : loaded u.code u.pc (checkWords shape))
    (small : (u.regs 0).toNat ≤ 0x7ffff000) :
    ∃ v, run 2 u = some v ∧ v.pc = branchTarget19 (u.pc + 4) shape.imm ∧ v.code = u.code ∧
      v.mem = u.mem ∧ v.sp = u.sp ∧ v.regs 0 = u.regs 0 := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0xb100041f#32 = some (.addsImm 31 0 1) := by decide
  have db : decode shape.jump = some (.bCond 1 shape.imm) := by cases shape <;> decide
  rw [advance 1 a da rfl, advance (s := exec u (.addsImm 31 0 1)) 0 b db rfl]
  let r := exec u (.addsImm 31 0 1)
  have taken : condHolds r.flags 1 = true := nonerror _ small
  change ∃ v, some (exec r (.bCond 1 shape.imm)) = some v ∧ _
  rw [exec,if_pos taken]
  exact ⟨_,rfl,rfl,rfl,rfl,rfl,rfl⟩

theorem landing (x : Word) (shape : Shape) :
    branchTarget19 (x + 44 + 4) shape.imm = x + shape.exitOffset := by
  cases shape
  · change x + 44 + 4 + 284 = x + 332
    rw [BitVec.add_assoc,BitVec.add_assoc]; rfl
  · change x + 44 + 4 + 164 = x + 212
    rw [BitVec.add_assoc,BitVec.add_assoc]; rfl

variable {p : Reloc}

theorem write_success {shape : Shape} {s : State} {target : Word} {space : Nat}
    (entryCode : loaded s.code s.pc (frameWords ++ words ++ callWords p))
    (checkCode : loaded s.code (s.pc + 44) (checkWords shape))
    (returnCode : loaded s.code (s.pc + shape.exitOffset) returnWords)
    (ready : Requires s (space+16))
    (below : (slotAddr p s).toNat + 8 + 16 ≤ s.sp.toNat)
    (slot : readMem s (slotAddr p s) = target) :
    ∃ t, run 11 s = some t ∧ Requires t space ∧ t.pc = target ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      ∀ (u : State) (lib : Nat → Prop) (err n : Nat) (addr : Word),
        (∀ i, (s.sp-16).toNat ≤ i → i < s.sp.toNat → ¬lib i) →
        CallContract lib Rows.write space err t u addr (.ok n []) →
        n ≤ (s.regs 2).toNat ∧ n ≤ 0x7ffff000 ∧
        ∃ v, run 4 u = some v ∧ v.pc = s.regs 30 ∧ v.sp = s.sp ∧
          v.regs 29 = s.regs 29 ∧ v.regs 30 = s.regs 30 ∧ v.regs 0 = BitVec.ofNat 64 n := by
  obtain ⟨t,ran,r,pc,lr,x,y,len,sp,mem,code,_⟩ := write_entry entryCode ready below slot
  refine ⟨t,ran,r,pc,x,y,len,?_⟩
  intro u lib err n addr sep reply
  have b : n ≤ (t.regs 2).toNat ∧ n ≤ darwinIntMax ∧ _ ∧ _ := write_reply_bounds reply
  have count := b.1
  rw [len] at count
  have req := Nat.le_trans count (Nat.min_le_left _ _)
  have cap := Nat.le_trans count (Nat.min_le_right _ _)
  have val : u.regs 0 = BitVec.ofNat 64 n := b.2.2.2
  have small : (u.regs 0).toNat ≤ 0x7ffff000 := by
    rw [val,BitVec.toNat_ofNat]; exact Nat.le_trans (Nat.mod_le _ _) cap
  have check : loaded u.code u.pc (checkWords shape) := by
    rw [reply.code,code,reply.pc,lr]; exact checkCode
  obtain ⟨w,go,wp,wc,wm,ws,wx⟩ := branch check small
  have ret : loaded w.code w.pc returnWords := by
    rw [wc,reply.code,code,wp,reply.pc,lr,landing]; exact returnCode
  have aligned : w.sp.toNat % 16 = 0 := by rw [ws,reply.sp]; exact r.spAligned
  obtain ⟨v,doneStep,vs,fp,link,dst,res⟩ := restore ret aligned
  obtain ⟨lo,hi⟩ := intact reply (by omega) sp mem (by rw [sp]; exact sep)
  have same (a : Word) : readMem w a = readMem u a := by
    apply read_same; intro k hk; rw [wm]
  rw [ws,same,lo] at fp
  rw [ws,same,hi] at link
  refine ⟨req,cap,v,(follow go 2).trans doneStep,dst.trans link,?_,fp,link,res.trans (wx.trans val)⟩
  rw [vs,ws,reply.sp,sp,BitVec.sub_add_cancel]

end Darwin.Write
