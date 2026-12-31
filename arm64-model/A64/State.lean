-- Copyright 2026 Liam Harris
-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
module

public section

namespace A64

/-! Machine state for the first A64 cut: 31 general-purpose registers with
XZR handling, SP, PC, and partial maps for code and data. The scope and the
choices this cut makes are in `../README.md`. -/

/-- A 64-bit machine word. -/
abbrev Word := BitVec 64

/-- The condition flags NZCV: negative, zero, carry, overflow. Only the
flag-setting instructions write them, and only `B.cond` reads them. -/
structure Flags where
  n : Bool := false
  z : Bool := false
  c : Bool := false
  v : Bool := false
  deriving DecidableEq

/-- Machine state.

`regs` holds X0..X31. What index 31 means depends on the field, as in
real A64: in most fields it is XZR, so a read yields zero and a write is
discarded (`readReg`, `writeReg`); in the fields that name SP (the base of
a load or store (single or pair), `Rd` and `Rn` of ADD and SUB immediate and extended
register, and `Rd` of AND, ORR and EOR immediate) it is `sp`
(`readRegSP`, `writeRegSP`). `regs 31` itself is never read.

`code` and `mem` are partial maps: `none` is an unmapped location. `code`
is keyed by 4-aligned instruction addresses and holds 32-bit instruction
words; `mem` holds one byte per address, and a doubleword is eight of them
(`readMem`, `writeMem`). Code and data are separate maps in this cut; one
address space comes later.

`flags` is NZCV; it starts clear when a literal leaves it out.

`vregs` holds V0..V31, the registers of floating point; they start as zero
when a literal leaves them out. -/
structure State where
  regs : Fin 32 → Word
  sp : Word
  pc : Word
  code : Nat → Option (BitVec 32)
  mem : Nat → Option (BitVec 8)
  flags : Flags := {}
  vregs : Fin 32 → BitVec 128 := fun _ => 0

/-- Read a register. Index 31 is XZR: it reads as zero. -/
def readReg (s : State) (r : Fin 32) : Word :=
  if r.val == 31 then 0 else s.regs r

/-- Write a register. Writes to index 31 (XZR) are discarded. -/
def writeReg (s : State) (r : Fin 32) (w : Word) : State :=
  if r.val == 31 then s else { s with regs := fun i => if i = r then w else s.regs i }

/-- Read a register in a field where index 31 is SP. -/
def readRegSP (s : State) (r : Fin 32) : Word :=
  if r.val == 31 then s.sp else s.regs r

/-- Write a register in a field where index 31 is SP. -/
def writeRegSP (s : State) (r : Fin 32) (w : Word) : State :=
  if r.val == 31 then { s with sp := w } else writeReg s r w

/-- Read the byte at an address. An unmapped byte reads as zero. -/
def readByte (s : State) (addr : Word) : BitVec 8 :=
  match s.mem addr.toNat with
  | some b => b
  | none => 0

/-- Read the doubleword at an address, aligned or not: eight bytes, the
lowest address in the lowest bits (little-endian). Addresses wrap at 2^64. -/
def readMem (s : State) (addr : Word) : Word :=
  readByte s (addr + 7) ++ readByte s (addr + 6) ++ readByte s (addr + 5) ++
    readByte s (addr + 4) ++ readByte s (addr + 3) ++ readByte s (addr + 2) ++
    readByte s (addr + 1) ++ readByte s addr

/-- Write the doubleword at an address, aligned or not: byte `i` of `w` goes
to `addr + i`, for the eight addresses that `readMem` reads. -/
def writeMem (s : State) (addr w : Word) : State :=
  { s with mem := fun a =>
      let i := (BitVec.ofNat 64 a - addr).toNat
      if a < 2 ^ 64 ∧ i < 8 then some (w.extractLsb' (8 * i) 8) else s.mem a }

/-- The low `bits` bits of a floating-point register. -/
def readFloat (s : State) (bits : Nat) (r : Fin 32) : Nat := (s.vregs r).toNat % (1 <<< bits)

/-- Write a floating-point register. The bits above `x` become zero. -/
def writeFloat (s : State) (r : Fin 32) (x : Nat) : State :=
  { s with vregs := fun i => if i = r then BitVec.ofNat 128 x else s.vregs i }

-- Memory lemmas from test/A64Test/Memory.lean at e753ae2385.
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

end A64

end -- public section
