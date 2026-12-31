-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Stage

/-! Error return after the errno accessor for the 340-byte Darwin stubs.
The first PC here is the return address of the errno accessor, 72 bytes into the stub.
The in-range result is read from the two bytes at the actual table address.
The wider epilogue adds 1024 for numbers beyond the table. -/

open A64 Darwin.Call
namespace Darwin.Write.Wide

set_option maxRecDepth 4096

def guardWords : List (BitVec 32) := [0xf101ac1f,0x540007a8]
theorem range_guard {u : State} (h : loaded u.code u.pc guardWords) :
    ∃ v, run 2 u = some v ∧
      v.pc = (if 107 < (u.regs 0).toNat then u.pc + 248 else u.pc + 8) ∧
      v.regs 0 = u.regs 0 ∧ v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0xf101ac1f#32 = some (.subsImm 31 0 107) := by decide
  have db : decode 0x540007a8#32 = some (.bCond 8 61) := by decide
  rw [advance 1 a da rfl,advance (s := exec u (.subsImm 31 0 107)) 0 b db rfl]
  let r := exec u (.subsImm 31 0 107)
  have taken : condHolds r.flags 8 = true ↔ 107 < (u.regs 0).toNat := guard_hi _
  change ∃ v, some (exec r (.bCond 8 61)) = some v ∧ _
  rw [exec]
  by_cases hi : 107 < (u.regs 0).toNat
  · rw [if_pos (taken.mpr hi),if_pos hi]
    refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl⟩
    change u.pc + 4 + 244 = u.pc + 248
    rw [BitVec.add_assoc]; rfl
  · rw [if_neg (mt taken.mp hi),if_neg hi]
    refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl⟩
    change u.pc + 4 + 4 = u.pc + 8
    rw [BitVec.add_assoc]; rfl

def addressWords : List (BitVec 32) := [0x10000049,0x14000037]
theorem table_addr {u : State} (h : loaded u.code u.pc addressWords) :
    ∃ v, run 2 u = some v ∧ v.pc = u.pc + 224 ∧ v.regs 9 = u.pc + 8 ∧
      v.regs 0 = u.regs 0 ∧ v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  obtain ⟨a,b,_⟩ := h
  have da : decode 0x10000049#32 = some (.adr 9 8) := by decide
  have db : decode 0x14000037#32 = some (.b 55) := by decide
  rw [advance 1 a da rfl,advance (s := exec u (.adr 9 8)) 0 b db rfl]
  refine ⟨_,rfl,?_,rfl,rfl,rfl,rfl,rfl⟩
  change u.pc + 4 + 220 = u.pc + 224
  rw [BitVec.add_assoc]; rfl

def lookupWords : List (BitVec 32) := [0x8b000129,0x8b000129,0x79400120,0x14000002]

theorem table_lookup {u : State} (h : loaded u.code u.pc lookupWords) :
    ∃ v, run 4 u = some v ∧ v.pc = u.pc + 20 ∧
      v.regs 0 = load u 1 (u.regs 9 + u.regs 0 + u.regs 0) ∧
      v.mem = u.mem ∧ v.sp = u.sp ∧ v.code = u.code := by
  obtain ⟨a,b,c,d,_⟩ := h
  have add : decode 0x8b000129#32 = some (.addReg 9 9 0 0) := by decide
  have get : decode 0x79400120#32 = some (.ldrPart 1 0 9 0) := by decide
  have jump : decode 0x14000002#32 = some (.b 2) := by decide
  let x := exec u (.addReg 9 9 0 0)
  let y := exec x (.addReg 9 9 0 0)
  let z := exec y (.ldrPart 1 0 9 0)
  rw [advance 3 a add rfl,advance (s := x) 2 b add rfl,
      advance (s := y) 1 c get rfl,advance (s := z) 0 d jump rfl]
  refine ⟨_,rfl,?_,?_,rfl,rfl,rfl⟩
  · change u.pc + 4 + 4 + 4 + 8 = _
    simp only [BitVec.add_assoc]; rfl
  · change load y 1 (y.regs 9 + 0#64) = _
    have reg : y.regs 9 = u.regs 9 + u.regs 0 + u.regs 0 := by
      change u.regs 9 + (u.regs 0 <<< (0 : Nat)) + (u.regs 0 <<< (0 : Nat)) = _
      simp
    rw [reg, BitVec.add_zero]
    rfl

structure Tail (w : State) : Prop where
  cell : w.code w.pc.toNat = some 0xb9400000#32
  guard : loaded w.code (w.pc+4) guardWords
  address : loaded w.code (w.pc+12) addressWords
  lookup : loaded w.code (w.pc+236) lookupWords
  offset : w.code (w.pc+252).toNat = some 0x91100000#32
  negative : w.code (w.pc+256).toNat = some negateWord
  leave : loaded w.code (w.pc+260) returnWords

def translated (w : State) (e : Nat) : Word :=
  if 107 < e then BitVec.ofNat 64 e + 1024
  else load w 1 (w.pc + 20 + BitVec.ofNat 64 e + BitVec.ofNat 64 e)

theorem translate {w : State} {e : Nat} {addr : Word}
    (text : Tail w) (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31) :
    ∃ v, run (if 107 < e then 5 else 10) w = some v ∧ v.pc = w.pc + 260 ∧
      v.regs 0 = -translated w e ∧ v.mem = w.mem ∧ v.sp = w.sp ∧ v.code = w.code := by
  obtain ⟨x,rx,value,xp,xm,xs,xc⟩ := fetch_error text.cell ptr cell fit small
  have h : loaded x.code x.pc guardWords := by rw [xc,xp]; exact text.guard
  obtain ⟨y,ry,yp,yv,ym,ys,yc⟩ := range_guard h
  rw [value,BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega),xp] at yp
  have two : run 3 w = some y := (follow rx 2).trans ry
  have before : ∃ z, run (if 107 < e then 4 else 9) w = some z ∧ z.pc = w.pc + 256 ∧
      z.regs 0 = translated w e ∧ z.mem = w.mem ∧ z.sp = w.sp ∧ z.code = w.code := by
    unfold translated
    by_cases hi : 107 < e
    · rw [if_pos hi,if_pos hi]
      rw [if_pos hi,BitVec.add_assoc] at yp
      have off : y.code y.pc.toNat = some 0x91100000#32 := by
        rw [yc,xc,yp]; exact text.offset
      have d : decode 0x91100000#32 = some (.addImm 0 0 1024) := by decide
      refine ⟨exec y (.addImm 0 0 1024),(follow two 1).trans (advance 0 off d rfl),?_,?_,
        ym.trans xm,ys.trans xs,yc.trans xc⟩
      · change y.pc + 4 = _
        rw [yp,BitVec.add_assoc]; rfl
      · change y.regs 0 + 1024 = _
        rw [yv,value]
    rw [if_neg hi,if_neg hi]
    rw [if_neg hi,BitVec.add_assoc] at yp
    have ya : loaded y.code y.pc addressWords := by rw [yc,xc,yp]; exact text.address
    obtain ⟨a,ra,ap,base,av,am,asp,ac⟩ := table_addr ya
    have al : loaded a.code a.pc lookupWords := by
      rw [ac,yc,xc,ap,yp,BitVec.add_assoc]; exact text.lookup
    obtain ⟨b,rb,bp,bv,bm,bs,bc⟩ := table_lookup al
    refine ⟨b,(follow two 6).trans ((follow ra 4).trans rb),?_,?_,bm.trans (am.trans (ym.trans xm)),
            bs.trans (asp.trans (ys.trans xs)),bc.trans (ac.trans (yc.trans xc))⟩
    · rw [bp,ap,yp,BitVec.add_assoc,BitVec.add_assoc]; rfl
    · rw [yp,BitVec.add_assoc] at base
      rw [bv,base,av,yv,value]
      simp only [load,readByte,am,ym,xm]
      rfl
  obtain ⟨z,rz,zp,zv,zm,zs,zc⟩ := before
  have zn : z.code z.pc.toNat = some negateWord := by rw [zc,zp]; exact text.negative
  obtain ⟨v,rv,vp,vv,vm,vs,vc⟩ := negate zn
  refine ⟨v,?_,?_,by rw [vv,zv],vm.trans zm,vs.trans zs,vc.trans zc⟩
  · have endRun := (follow rz 1).trans rv
    rw [show (if 107 < e then 5 else 10) = (if 107 < e then 4 else 9) + 1 by split <;> rfl]
    exact endRun
  · rw [vp,zp,BitVec.add_assoc]; rfl

theorem finish_error {w s : State} {e : Nat} {addr : Word}
    (text : Tail w) (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31)
    (align : w.sp.toNat % 16 = 0) (sp : w.sp = s.sp - 16)
    (fp : readMem w w.sp = s.regs 29) (lr : readMem w (w.sp+8) = s.regs 30) :
    ∃ y, run ((if 107 < e then 5 else 10)+2) w = some y ∧ y.pc = s.regs 30 ∧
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

-- File-sum bytes at both write sites, starting at the errno load. See WRITE.md.
def tailBytes : List (BitVec 8) := [
  0, 0, 64, 185, 31, 172, 1, 241, 168, 7, 0, 84, 73, 0, 0, 16,
  55, 0, 0, 20, 0, 0, 1, 0, 2, 0, 3, 0, 4, 0, 5, 0,
  6, 0, 7, 0, 8, 0, 9, 0, 10, 0, 35, 0, 12, 0, 13, 0,
  14, 0, 15, 0, 16, 0, 17, 0, 18, 0, 19, 0, 20, 0, 21, 0,
  22, 0, 23, 0, 24, 0, 25, 0, 26, 0, 27, 0, 28, 0, 29, 0,
  30, 0, 31, 0, 32, 0, 33, 0, 34, 0, 11, 0, 115, 0, 114, 0,
  88, 0, 89, 0, 90, 0, 91, 0, 92, 0, 93, 0, 94, 0, 95, 0,
  96, 0, 97, 0, 98, 0, 99, 0, 100, 0, 101, 0, 102, 0, 103, 0,
  104, 0, 105, 0, 106, 0, 107, 0, 108, 0, 109, 0, 110, 0, 111, 0,
  40, 0, 36, 0, 112, 0, 113, 0, 39, 0, 67, 4, 87, 0, 122, 0,
  116, 0, 66, 0, 72, 4, 73, 4, 74, 4, 75, 4, 76, 4, 37, 0,
  38, 0, 79, 4, 80, 4, 81, 4, 82, 4, 83, 4, 75, 0, 85, 4,
  86, 4, 87, 4, 88, 4, 125, 0, 43, 0, 42, 0, 84, 0, 93, 4,
  74, 0, 72, 0, 61, 0, 67, 0, 63, 0, 60, 0, 71, 0, 62, 0,
  95, 0, 103, 4, 131, 0, 130, 0, 106, 4, 107, 4, 41, 1, 0, 139,
  41, 1, 0, 139, 32, 1, 64, 121, 2, 0, 0, 20, 0, 0, 16, 145,
  224, 3, 0, 203, 253, 123, 193, 168, 192, 3, 95, 214]

-- ERRORS in tools/library/test_darwin_numbers.py at 9c4bdb2a9, with 1024 + e for a dash.
def reference : List Nat := [
  0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 35,
  12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
  24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 11,
  115, 114, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97,
  98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109,
  110, 111, 40, 36, 112, 113, 39, 1091, 87, 122, 116, 66,
  1096, 1097, 1098, 1099, 1100, 37, 38, 1103, 1104, 1105, 1106, 1107,
  75, 1109, 1110, 1111, 1112, 125, 43, 42, 84, 1117, 74, 72,
  61, 67, 63, 60, 71, 62, 95, 1127, 131, 130, 1130, 1131]

private theorem layout : pack tailBytes =
    [0xb9400000] ++ guardWords ++ addressWords ++ pack ((tailBytes.drop 20).take 216) ++
    lookupWords ++ [0x91100000] ++ [negateWord] ++ returnWords := by decide

theorem instructions {w : State} (fetch : loaded w.code w.pc (pack tailBytes)) : Tail w := by
  rw [layout] at fetch
  obtain ⟨a,leave⟩ := split_loaded fetch
  obtain ⟨a,neg⟩ := split_loaded a
  obtain ⟨a,offset⟩ := split_loaded a
  obtain ⟨a,lookup⟩ := split_loaded a
  obtain ⟨a,_⟩ := split_loaded a
  obtain ⟨a,addr⟩ := split_loaded a
  obtain ⟨cell,guard⟩ := split_loaded a
  exact ⟨cell.1,guard,addr,lookup,offset.1,neg.1,leave⟩

def linuxResult (e : Nat) : Word :=
  if 107 < e then BitVec.ofNat 64 e + 1024 else BitVec.ofNat 64 (reference[e]?.getD 0)

private def byteAt (i : Nat) := (tailBytes[i]?.getD 0).toNat

private theorem table : ∀ i : Fin 108,
    256 * byteAt (20 + i.val + i.val + 1) + byteAt (20 + i.val + i.val) =
      reference[i.val]?.getD 0 := by decide +kernel

theorem table_result {w : State} (room : w.pc.toNat + 268 ≤ 2^64)
    (mem : ∀ i : Nat, 20 ≤ i → i < 236 → w.mem (w.pc.toNat + i) = tailBytes[i]?)
    (e : Nat) : translated w e = linuxResult e := by
  unfold translated linuxResult
  split
  · rfl
  · have small : e < 108 := by omega
    let a := w.pc + 20 + BitVec.ofNat 64 e + BitVec.ofNat 64 e
    have byte (k : Nat) (hk : k < 2) :
        (readByte w (a + BitVec.ofNat 64 k)).toNat = byteAt (20 + e + e + k) := by
      have pos : (a + BitVec.ofNat 64 k).toNat = w.pc.toNat + (20 + e + e + k) := by
        simp only [a,BitVec.toNat_add,BitVec.toNat_ofNat,show (20 : Word).toNat = 20 by rfl]
        omega
      unfold readByte byteAt
      rw [pos,mem _ (by omega) (by omega)]
      cases tailBytes[20+e+e+k]? <;> rfl
    change load w 1 a = _
    simp only [load,show List.range (1 <<< (1 : Fin 4).val) = [0,1] by decide,List.foldr]
    rw [byte 0 (by decide),byte 1 (by decide)]
    simp only [Nat.mul_zero,Nat.zero_add,Nat.add_zero]
    exact congrArg (BitVec.ofNat 64) (table ⟨e,small⟩)

/-- From the return of the errno accessor, with the table still present in data memory.
    Only the result and the return registers below are specified. -/
theorem file_sum_return {w s : State} {e : Nat} {addr : Word}
    (fetch : loaded w.code w.pc (pack tailBytes)) (room : w.pc.toNat + 268 ≤ 2^64)
    (mem : ∀ i : Nat, 20 ≤ i → i < 236 → w.mem (w.pc.toNat + i) = tailBytes[i]?)
    (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31)
    (align : w.sp.toNat % 16 = 0) (sp : w.sp = s.sp - 16)
    (fp : readMem w w.sp = s.regs 29) (lr : readMem w (w.sp+8) = s.regs 30) :
    ∃ y, run (if 107 < e then 7 else 12) w = some y ∧ y.pc = s.regs 30 ∧
      y.sp = s.sp ∧ y.regs 29 = s.regs 29 ∧ y.regs 30 = s.regs 30 ∧
      y.regs 0 = -linuxResult e := by
  have result := finish_error (instructions fetch) ptr cell fit small align sp fp lr
  rw [table_result room mem] at result
  split <;> rename_i h <;> simpa only [h,if_true,if_false] using result

end Darwin.Write.Wide
