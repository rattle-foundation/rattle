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

end A64Test
