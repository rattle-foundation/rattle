-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Success

/-! The compact error path calls the errno accessor. ErrorReturn lists the separate
assumptions on that call. The table result here refers to actual data memory. -/

open A64 Darwin.Call
set_option maxRecDepth 4096

namespace Darwin.Write

theorem fail_branch {shape : Shape} {u : State} (h : loaded u.code u.pc (checkWords shape))
    (failed : u.regs 0 = 0xffffffffffffffff#64) :
    ∃ v, run 2 u = some v ∧ v.pc = u.pc + 8 ∧ v.code = u.code ∧
      v.mem = u.mem ∧ v.sp = u.sp ∧ v.regs 27 = u.regs 27 := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0xb100041f#32 = some (.addsImm 31 0 1) := by decide
  have db : decode shape.jump = some (.bCond 1 shape.imm) := by cases shape <;> decide
  rw [advance 1 a da rfl, advance (s := exec u (.addsImm 31 0 1)) 0 b db rfl]
  let r := exec u (.addsImm 31 0 1)
  have skip : condHolds r.flags 1 ≠ true := by
    change condHolds (addFlags (u.regs 0) 1 0) 1 ≠ true
    rw [failed]; decide
  change ∃ v, some (exec r (.bCond 1 shape.imm)) = some v ∧ _
  rw [exec,if_neg skip]
  refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl⟩
  change u.pc + 4 + 4 = u.pc + 8
  rw [BitVec.add_assoc]; rfl

theorem to_error {shape : Shape} {q : Reloc} {t u : State} {lib : Nat → Prop}
    {space maxErrno e : Nat} {addr : Word}
    (h : loaded u.code u.pc (checkWords shape))
    (c : loaded u.code (u.pc+8) (callWords q))
    (reply : CallContract lib Rows.write space maxErrno t u addr (.err e)) :
    ∃ v, run 7 u = some v ∧ v.pc = readMem u (t.regs 27 + q.offset) ∧
      v.regs 30 = u.pc + 28 ∧ v.sp = t.sp ∧ v.code = t.code ∧ v.mem = u.mem ∧
      readU32 v addr = BitVec.ofNat 32 e ∧ 1 ≤ e ∧ e ≤ maxErrno ∧ e < 2^31 := by
  have bounds : 1 ≤ e ∧ e ≤ maxErrno ∧ e < 2^31 ∧ u.regs 0 = 0xffffffffffffffff#64 ∧
      readU32 u addr = BitVec.ofNat 32 e := write_reply_bounds reply
  obtain ⟨lo,hi,fit,failed,cell⟩ := bounds
  obtain ⟨w,go,pc,code,mem,sp,base⟩ := fail_branch h failed
  have l : loaded w.code w.pc (callWords q) := by rw [code,pc]; exact c
  obtain ⟨_,_,_,vs,vm,vc,_⟩ := preserved q w
  refine ⟨called q w,(follow go 5).trans (execute_call w l),?_,?_,vs.trans (sp.trans reply.sp),
          vc.trans (code.trans reply.code),vm.trans mem,?_,lo,hi,fit⟩
  · rw [call_pc,base,reply.calleeSaved 27 (by decide) (by decide)]
    apply read_same; intro k hk; rw [mem]
  · rw [call_lr,pc,BitVec.add_assoc]; rfl
  · rw [← cell]; simp only [readU32,readByteNat,vm,mem]

theorem appendByte {n : Nat} (x : BitVec n) (b : BitVec 8) :
    (x ++ b).toNat = 256 * x.toNat + b.toNat := by
  rw [BitVec.toNat_append, ← Nat.shiftLeft_add_eq_or_of_lt b.isLt, Nat.shiftLeft_eq,
      Nat.mul_comm]

theorem read_cell (s : State) (a : Word) (fits : a.toNat + 4 ≤ 2^64) :
    load s 2 a = BitVec.ofNat 64 (readU32 s a).toNat := by
  have byte (i : Nat) (hi : i < 4) :
      readByte s (a + BitVec.ofNat 64 i) = readByteNat s (a.toNat+i) := by
    rw [readByte,readByteNat,BitVec.toNat_add,BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega),
      Nat.mod_eq_of_lt (by omega)]
    rfl
  rw [load,show List.range (1 <<< (2 : Fin 4).val) = [0,1,2,3] by decide]
  simp only [List.foldr,byte 0 (by decide),byte 1 (by decide),byte 2 (by decide),
    byte 3 (by decide),Nat.mul_zero,Nat.zero_add,Nat.add_zero,readU32,appendByte]

-- Separate obligation of the libSystem accessor, beyond the write contract.
structure ErrorReturn (v w : State) (addr : Word) : Prop where
  pc : w.pc = v.regs 30
  sp : w.sp = v.sp
  code : w.code = v.code
  pointer : w.regs 0 = addr
  cell : readU32 w addr = readU32 v addr
  frame : ∀ i, w.sp.toNat ≤ i → i < w.sp.toNat+16 → w.mem i = v.mem i

theorem fetch_error {w : State} {e : Nat} {addr : Word}
    (word : w.code w.pc.toNat = some 0xb9400000#32)
    (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31) :
    ∃ v, run 1 w = some v ∧ v.regs 0 = BitVec.ofNat 64 e ∧
      v.pc = w.pc + 4 ∧ v.mem = w.mem ∧ v.sp = w.sp ∧ v.code = w.code := by
  have d : decode 0xb9400000#32 = some (.ldrPart 2 0 0 0) := by decide
  rw [advance 0 word d rfl]
  refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl⟩
  change load w 2 (w.regs 0 + 0#64) = _
  rw [BitVec.add_zero,ptr,read_cell w addr fit,cell,BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega)]

theorem guard_hi (x : Word) :
    condHolds (addFlags x (~~~107#64) 1) 8 = true ↔ 107 < x.toNat := by
  have hh (f : Flags) : condHolds f 8 = (f.c && !f.z) := rfl
  rw [hh, show ~~~107#64 = 18446744073709551508#64 by decide]
  simp only [addFlags, Bool.and_eq_true, decide_eq_true_eq,
    Bool.not_eq_true', beq_eq_false_iff_ne]
  have h : (x + 18446744073709551508#64 + 1#64 = 0) ↔ x.toNat = 107 := by
    rw [show (0 : Word) = 107#64 + 18446744073709551508#64 + 1#64 by decide,
      BitVec.add_left_inj, BitVec.add_left_inj, ← BitVec.toNat_inj]
    rfl
  rw [show (18446744073709551508#64).toNat = 18446744073709551508 by rfl]
  rw [Ne, h]
  omega

def guardWords : List (BitVec 32) := [0xf101ac1f,0x54000408]
theorem range_guard {u : State} (h : loaded u.code u.pc guardWords) :
    ∃ v, run 2 u = some v ∧
      v.pc = (if 107 < (u.regs 0).toNat then u.pc + 132 else u.pc + 8) ∧
      v.regs 0 = u.regs 0 ∧ v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0xf101ac1f#32 = some (.subsImm 31 0 107) := by decide
  have db : decode 0x54000408#32 = some (.bCond 8 32) := by decide
  rw [advance 1 a da rfl,advance (s := exec u (.subsImm 31 0 107)) 0 b db rfl]
  let r := exec u (.subsImm 31 0 107)
  have taken : condHolds r.flags 8 = true ↔ 107 < (u.regs 0).toNat := guard_hi _
  change ∃ v, some (exec r (.bCond 8 32)) = some v ∧ _
  rw [exec]
  by_cases hi : 107 < (u.regs 0).toNat
  · rw [if_pos (taken.mpr hi),if_pos hi]
    refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl⟩
    change u.pc + 4 + 128 = u.pc + 132
    rw [BitVec.add_assoc]; rfl
  · rw [if_neg (mt taken.mp hi),if_neg hi]
    refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl⟩
    change u.pc + 4 + 4 = u.pc + 8
    rw [BitVec.add_assoc]; rfl

def addressWords : List (BitVec 32) := [0x10000049,0x1400001c]
def lookupWords : List (BitVec 32) := [0x8b000129,0x39400120]
def negateWord : BitVec 32 := 0xcb0003e0

theorem table_addr {u : State} (h : loaded u.code u.pc addressWords) :
    ∃ v, run 2 u = some v ∧ v.pc = u.pc + 116 ∧ v.regs 9 = u.pc + 8 ∧
      v.regs 0 = u.regs 0 ∧ v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0x10000049#32 = some (.adr 9 8) := by decide
  have db : decode 0x1400001c#32 = some (.b 28) := by decide
  rw [advance 1 a da rfl,advance (s := exec u (.adr 9 8)) 0 b db rfl]
  refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl,rfl⟩
  change u.pc + 4 + 112 = u.pc + 116
  rw [BitVec.add_assoc]; rfl

theorem table_lookup {u : State} (h : loaded u.code u.pc lookupWords) :
    ∃ v, run 2 u = some v ∧ v.pc = u.pc + 8 ∧
      v.regs 0 = BitVec.ofNat 64 (readByte u (u.regs 9 + u.regs 0)).toNat ∧
      v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0x8b000129#32 = some (.addReg 9 9 0 0) := by decide
  have db : decode 0x39400120#32 = some (.ldrPart 0 0 9 0) := by decide
  rw [advance 1 a da rfl,advance (s := exec u (.addReg 9 9 0 0)) 0 b db rfl]
  refine ⟨_,rfl,?_,?_,rfl,rfl,rfl⟩
  · change u.pc + 4 + 4 = u.pc + 8
    rw [BitVec.add_assoc]; rfl
  · let r := exec u (.addReg 9 9 0 0)
    change load r 0 (r.regs 9 + 0#64) = _
    have reg : r.regs 9 = u.regs 9 + u.regs 0 := by
      change u.regs 9 + (u.regs 0 <<< (0 : Nat)) = _
      simp
    rw [reg,BitVec.add_zero,load,show List.range (1 <<< (0 : Fin 4).val) = [0] by decide]
    simp only [List.foldr,Nat.mul_zero,Nat.zero_add,BitVec.add_zero]
    rfl

theorem negate {u : State} (h : u.code u.pc.toNat = some negateWord) :
    ∃ v, run 1 u = some v ∧ v.pc = u.pc + 4 ∧ v.regs 0 = -u.regs 0 ∧
      v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  have d : decode negateWord = some (.subReg 0 31 0 0) := by decide
  rw [advance 0 h d rfl]
  refine ⟨_,rfl,rfl,?_,rfl,rfl,rfl⟩
  change 0#64 - (u.regs 0 <<< (0 : Nat)) = _
  simp

-- Addresses relative to the instruction following BLR to ___error.
structure Tail (w : State) : Prop where
  cell : w.code w.pc.toNat = some 0xb9400000#32
  guard : loaded w.code (w.pc+4) guardWords
  address : loaded w.code (w.pc+12) addressWords
  lookup : loaded w.code (w.pc+128) lookupWords
  negative : w.code (w.pc+136).toNat = some negateWord
  leave : loaded w.code (w.pc+140) returnWords

def translated (w : State) (e : Nat) : Word :=
  if 107 < e then BitVec.ofNat 64 e
  else BitVec.ofNat 64 (readByte w (w.pc + 20 + BitVec.ofNat 64 e)).toNat

theorem translate {w : State} {e : Nat} {addr : Word}
    (text : Tail w) (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31) :
    ∃ v, run (if 107 < e then 4 else 8) w = some v ∧ v.pc = w.pc + 140 ∧
      v.regs 0 = -translated w e ∧ v.mem = w.mem ∧ v.sp = w.sp ∧ v.code = w.code := by
  obtain ⟨x,rx,value,xp,xm,xs,xc⟩ := fetch_error text.cell ptr cell fit small
  have h : loaded x.code x.pc guardWords := by rw [xc,xp]; exact text.guard
  obtain ⟨y,ry,yp,yv,ym,ys,yc⟩ := range_guard h
  rw [value,BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega),xp] at yp
  have two : run 3 w = some y := (follow rx 2).trans ry
  have before : ∃ z, run (if 107 < e then 3 else 7) w = some z ∧ z.pc = w.pc + 136 ∧
      z.regs 0 = translated w e ∧ z.mem = w.mem ∧ z.sp = w.sp ∧ z.code = w.code := by
    unfold translated
    by_cases hi : 107 < e
    · rw [if_pos hi,if_pos hi]
      rw [if_pos hi,BitVec.add_assoc] at yp
      exact ⟨y,two,yp,yv.trans value,ym.trans xm,ys.trans xs,yc.trans xc⟩
    rw [if_neg hi,if_neg hi]
    rw [if_neg hi,BitVec.add_assoc] at yp
    have ya : loaded y.code y.pc addressWords := by rw [yc,xc,yp]; exact text.address
    obtain ⟨a,ra,ap,base,av,am,asp,ac⟩ := table_addr ya
    have al : loaded a.code a.pc lookupWords := by
      rw [ac,yc,xc,ap,yp,BitVec.add_assoc]; exact text.lookup
    obtain ⟨b,rb,bp,bv,bm,bs,bc⟩ := table_lookup al
    refine ⟨b,(follow two 4).trans ((follow ra 2).trans rb),?_,?_,bm.trans (am.trans (ym.trans xm)),
            bs.trans (asp.trans (ys.trans xs)),bc.trans (ac.trans (yc.trans xc))⟩
    · rw [bp,ap,yp,BitVec.add_assoc,BitVec.add_assoc]; rfl
    · rw [yp,BitVec.add_assoc] at base
      rw [bv,base,av,yv,value]
      simp only [readByte,am,ym,xm]
      rfl
  obtain ⟨z,rz,zp,zv,zm,zs,zc⟩ := before
  have zn : z.code z.pc.toNat = some negateWord := by rw [zc,zp]; exact text.negative
  obtain ⟨v,rv,vp,vv,vm,vs,vc⟩ := negate zn
  refine ⟨v,?_,?_,by rw [vv,zv],vm.trans zm,vs.trans zs,vc.trans zc⟩
  · have endRun := (follow rz 1).trans rv
    rw [show (if 107 < e then 4 else 8) = (if 107 < e then 3 else 7) + 1 by split <;> rfl]
    exact endRun
  · rw [vp,zp,BitVec.add_assoc]; rfl

theorem finish_error {w s : State} {e : Nat} {addr : Word}
    (text : Tail w) (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31)
    (align : w.sp.toNat % 16 = 0) (sp : w.sp = s.sp - 16)
    (fp : readMem w w.sp = s.regs 29) (lr : readMem w (w.sp+8) = s.regs 30) :
    ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧ y.pc = s.regs 30 ∧
      y.sp = s.sp ∧ y.regs 29 = s.regs 29 ∧ y.regs 30 = s.regs 30 ∧
      y.regs 0 = -translated w e := by
  obtain ⟨v,rv,vp,vv,vm,vs,vc⟩ := translate text ptr cell fit small
  have l : loaded v.code v.pc returnWords := by rw [vc,vp]; exact text.leave
  obtain ⟨y,ry,ys,yf,yl,yp,yv⟩ := restore l (by rw [vs]; exact align)
  have same (a : Word) : readMem v a = readMem w a := by
    apply read_same; intro k hk; rw [vm]
  rw [vs,same,fp] at yf
  rw [vs,same,lr] at yl
  refine ⟨y,(follow rv 2).trans ry,yp.trans yl,?_,yf,yl,yv.trans vv⟩
  rw [ys,vs,sp,BitVec.sub_add_cancel]

theorem frame_cell {w v : State} {addr a : Word} (ret : ErrorReturn v w addr)
    (room : w.sp.toNat + 16 ≤ 2^64) (lo : w.sp.toNat ≤ a.toNat)
    (hi : a.toNat+8 ≤ w.sp.toNat+16) : readMem w a = readMem v a := by
  apply read_same
  intro k hk
  rw [BitVec.toNat_add,Nat.mod_eq_of_lt (by omega)]
  exact ret.frame _ (by omega) (by omega)

theorem failed_write {s t u : State} {space err e : Nat} {lib : Nat → Prop}
    {addr : Word} {q : Reloc}
    (sp : t.sp = s.sp - 16) (mem : t.mem = (framed s).mem)
    (align : t.sp.toNat % 16 = 0) (room : 16 ≤ s.sp.toNat)
    (sep : ∀ i, t.sp.toNat ≤ i → i < s.sp.toNat → ¬lib i)
    (reply : CallContract lib Rows.write space err t u addr (.err e))
    (h : loaded u.code u.pc (checkWords .compact))
    (c : loaded u.code (u.pc+8) (callWords q))
    (fit : addr.toNat + 4 ≤ 2^64) :
    ∃ v, run 7 u = some v ∧ v.pc = readMem u (t.regs 27 + q.offset) ∧
      v.regs 30 = u.pc + 28 ∧ v.sp = t.sp ∧ v.code = t.code ∧ v.mem = u.mem ∧
      ∀ w, ErrorReturn v w addr → Tail w →
        ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧ y.pc = s.regs 30 ∧
          y.sp = s.sp ∧ y.regs 29 = s.regs 29 ∧ y.regs 30 = s.regs 30 ∧
          y.regs 0 = -translated w e := by
  obtain ⟨v,rv,vp,vl,vs,vc,vm,cell,_,_,small⟩ := to_error h c reply
  refine ⟨v,rv,vp,vl,vs,vc,vm,?_⟩
  intro w ret text
  have ws := ret.sp.trans vs
  have size : w.sp.toNat + 16 = s.sp.toNat := by
    rw [ws,sp,BitVec.toNat_sub,show (16 : Word).toNat = 16 by rfl]; omega
  have up : (w.sp+8).toNat = w.sp.toNat+8 := by
    rw [BitVec.toNat_add,show (8 : Word).toNat = 8 by rfl]; omega
  obtain ⟨lo,hi⟩ := intact reply room sp mem sep
  have same (a : Word) : readMem v a = readMem u a := by
    apply read_same; intro k hk; rw [vm]
  apply finish_error text ret.pointer (ret.cell.trans cell) fit small (by rw [ws]; exact align) (ws.trans sp)
  · rw [frame_cell ret (by omega) (by omega) (by omega),same,ws,← reply.sp,lo]
  · rw [frame_cell ret (by omega) (by omega) (by omega),same,ws,← reply.sp,hi]

end Darwin.Write
