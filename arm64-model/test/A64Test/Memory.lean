-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0

import A64
import A64Test.Execute
import A64Test.Flags

namespace A64Test

/-! Loads and stores that overlap without starting at the same address
(issue #194). Expected values were worked out by hand from the byte
layout: a doubleword at A is the bytes A to A+7, the lowest first. -/

open A64

def mem11 : State := (initSt 0) |> withMem 0x1000 0x1111111111111111

-- STR X1, [X3] with X3 = 0x1004, then LDR X2, [X4] with X4 = 0x1000:
-- bytes 0x1000 to 0x1003 are the old ones, 0x1004 to 0x1007 are the low
-- four bytes of X1.
def upperHalf : State :=
  mem11 |> withReg 1 0xAABBCCDDEEFF0011 |> withReg 3 0x1004 |> withReg 4 0x1000
  |> withCode 0 0xF9000061
  |> withCode 4 0xF9400082

theorem storeIntoUpperHalf :
    check (runN 2 upperHalf) (fun s => readReg s 2 == 0xEEFF001111111111) = true := by decide

-- The other way round: with X3 = 0xFFD the upper five bytes of X1 land at
-- 0x1000 to 0x1004.
theorem storeIntoLowerBytes :
    check (runN 2 (upperHalf |> withReg 3 0xFFD))
      (fun s => readReg s 2 == 0x111111AABBCCDDEE) = true := by decide

-- An unaligned load across two doublewords: LDR X2, [X4] with X4 = 0x1003
-- takes five bytes of the first and three of the second.
theorem loadAcrossTwo :
    check (runN 1 ((initSt 0) |> withMem 0x1000 0x8877665544332211
        |> withMem 0x1008 0x00FFEEDDCCBBAA99 |> withReg 4 0x1003 |> withCode 0 0xF9400082))
      (fun s => readReg s 2 == 0xBBAA998877665544) = true := by decide

-- STP X1, X2, [X3] with X3 = 0x1004, then LDP X5, X6, [X4] with
-- X4 = 0x1000: the pair lands four bytes further on.
theorem pairOverlap :
    check (runN 2 (mem11 |> withMem 0x1008 0x2222222222222222
        |> withReg 1 0xA7A6A5A4A3A2A1A0 |> withReg 2 0xB7B6B5B4B3B2B1B0
        |> withReg 3 0x1004 |> withReg 4 0x1000
        |> withCode 0 (encode (.stp 1 2 3 2 0)) |> withCode 4 (encode (.ldp 5 6 4 2 0))))
      (fun s => readReg s 5 == 0xA3A2A1A011111111 && readReg s 6 == 0xB3B2B1B0A7A6A5A4
        && s.mem 0x1013 == some 0xB7 && s.mem 0x1014 == none) = true := by decide

-- A store writes its eight bytes and no other.
theorem storeWritesEightBytes :
    check (runN 1 (upperHalf |> withReg 3 0x2000))
      (fun s => memIs s 0x2000 0xAABBCCDDEEFF0011 && s.mem 0x1FFF == none
        && s.mem 0x2008 == none && memIs s 0x1000 0x1111111111111111) = true := by decide

/-! The same for every state, address and value. -/

/-- The byte at `b` after a store at `a`. -/
theorem readByte_writeMem (s : State) (a w b : Word) :
    readByte (writeMem s a w) b =
      if (b - a).toNat < 8 then w.extractLsb' (8 * (b - a).toNat) 8 else readByte s b := by
  have hb : b.toNat < 2 ^ 64 := b.isLt
  by_cases h : (b - a).toNat < 8 <;>
    simp only [readByte, writeMem, BitVec.ofNat_toNat, BitVec.setWidth_eq, hb, h, and_self,
      and_false, if_true, if_false]

/-- A load gives back what was stored at the same address. -/
theorem readMem_writeMem (s : State) (a w : Word) : readMem (writeMem s a w) a = w := by
  have off (k : Word) : a + k - a = k := by rw [BitVec.add_comm, BitVec.add_sub_cancel]
  have zero : a - a = 0 := BitVec.sub_self a
  have cut (k : Word) (hk : k.toNat < 8) :
      readByte (writeMem s a w) (a + k) = w.extractLsb' (8 * k.toNat) 8 := by
    rw [readByte_writeMem, off, if_pos hk]
  have cut0 : readByte (writeMem s a w) a = w.extractLsb' 0 8 := by
    rw [readByte_writeMem, zero]; rfl
  rw [readMem, cut 7 (by decide), cut 6 (by decide), cut 5 (by decide), cut 4 (by decide),
    cut 3 (by decide), cut 2 (by decide), cut 1 (by decide), cut0]
  apply BitVec.eq_of_getLsbD_eq
  intro i hi
  simp only [BitVec.getLsbD_append, BitVec.getLsbD_extractLsb']
  have pick (n j : Nat) (hj : j < 8) (e : n + j = i) :
      (decide (j < 8) && w.getLsbD (n + j)) = w.getLsbD i := by simp [hj, e]
  repeat' split
  all_goals exact pick _ _ (by omega) (by simp <;> omega)

/-- A store does not change a doubleword that it does not overlap. -/
theorem readMem_writeMem_apart (s : State) (a b w : Word)
    (h : 8 ≤ (a - b).toNat) (h' : 8 ≤ (b - a).toNat) :
    readMem (writeMem s b w) a = readMem s a := by
  have out (k : Word) (hk : k.toNat < 8) : ¬ (a + k - b).toNat < 8 := by
    simp only [BitVec.toNat_sub, BitVec.toNat_add] at *
    omega
  have out0 : ¬ (a - b).toNat < 8 := by omega
  simp only [readMem, readByte_writeMem, out _ (by decide : (7 : Word).toNat < 8),
    out _ (by decide : (6 : Word).toNat < 8), out _ (by decide : (5 : Word).toNat < 8),
    out _ (by decide : (4 : Word).toNat < 8), out _ (by decide : (3 : Word).toNat < 8),
    out _ (by decide : (2 : Word).toNat < 8), out _ (by decide : (1 : Word).toNat < 8),
    out0, if_false]

end A64Test
