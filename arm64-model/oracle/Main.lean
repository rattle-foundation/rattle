-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import A64

/-! The model half of the processor comparison (`compare.py`, `cpu.c`).

Each input line is one case, resolved by the harness (all numbers hex):

    WORD PC DATA SP NZCV X0 ... X29

`WORD` sits at `PC` and nothing else is mapped as code. The 256 bytes at
`DATA` hold `i * 37 + 11 (mod 256)` at offset `i`, as in `cpu.c`; every
other address is unmapped. The output line is

    WORD PCAFTER NZCV X0 ... X29 BYTES | MODEL'S VIEW OF THE WORD

with `BYTES` the 256 bytes at `DATA` after the step, in 512 hex digits.
A word that does not decode prints `WORD none`. -/

open A64

deriving instance Repr for Instr

def hexDigit (c : Char) : Option Nat :=
  if '0' ≤ c ∧ c ≤ '9' then some (c.toNat - '0'.toNat)
  else if 'a' ≤ c ∧ c ≤ 'f' then some (c.toNat - 'a'.toNat + 10)
  else if 'A' ≤ c ∧ c ≤ 'F' then some (c.toNat - 'A'.toNat + 10)
  else none

def parseHex (s : String) : Option Nat :=
  s.toList.foldl (fun acc c => do
    let a ← acc
    let d ← hexDigit c
    pure (a * 16 + d)) (some 0)

def showHex (n : Nat) : String := String.ofList (Nat.toDigits 16 n)

/-- The byte at offset `i` of the data block. -/
def initByte (i : Nat) : Nat := (i * 37 + 11) % 256

structure Case where
  word : Nat
  pc : Nat
  data : Nat
  sp : Nat
  nzcv : Nat
  x : Array Nat

def parseCase (line : String) : Option Case := do
  let fields := (line.splitOn " ").filter (· ≠ "")
  guard (fields.length == 35)
  let nums ← fields.mapM parseHex
  pure { word := nums[0]!, pc := nums[1]!, data := nums[2]!, sp := nums[3]!,
         nzcv := nums[4]!, x := (nums.drop 5).toArray }

def reg (i : Nat) : Fin 32 := ⟨i % 32, Nat.mod_lt _ (by decide)⟩

def mkState (c : Case) : State :=
  { regs := fun i => if i.val < 30 then BitVec.ofNat 64 c.x[i.val]! else 0
    sp := BitVec.ofNat 64 c.sp
    pc := BitVec.ofNat 64 c.pc
    code := fun a => if a == c.pc then some (BitVec.ofNat 32 c.word) else none
    mem := fun a =>
      if c.data ≤ a ∧ a < c.data + 256 then some (BitVec.ofNat 8 (initByte (a - c.data)))
      else none
    flags := { n := c.nzcv &&& 8 != 0, z := c.nzcv &&& 4 != 0,
               c := c.nzcv &&& 2 != 0, v := c.nzcv &&& 1 != 0 } }

def nzcvOf (f : Flags) : Nat :=
  (if f.n then 8 else 0) + (if f.z then 4 else 0) + (if f.c then 2 else 0)
    + (if f.v then 1 else 0)

/-- The data block after the step. -/
def finalBytes (c : Case) (s : State) : List Nat :=
  (List.range 256).map fun i => (readByte s (BitVec.ofNat 64 (c.data + i))).toNat

def pad2 (n : Nat) : String :=
  let s := showHex n
  if s.length < 2 then "0" ++ s else s

def runCase (c : Case) : String :=
  let s := mkState c
  let w := BitVec.ofNat 32 c.word
  match step s with
  | none => s!"{showHex c.word} none"
  | some s' =>
    let xs := (List.range 30).map fun i => showHex (s'.regs (reg i)).toNat
    let bytes := String.join ((finalBytes c s').map pad2)
    let view := match decode w with
      | some i => reprStr i
      | none => "?"
    s!"{showHex c.word} {showHex s'.pc.toNat} {showHex (nzcvOf s'.flags)} " ++
      s!"{" ".intercalate xs} {bytes} | {view}"

partial def loop (h : IO.FS.Stream) (out : IO.FS.Stream) : IO Unit := do
  let line ← h.getLine
  if line.isEmpty then return
  let line := line.trimAscii.toString
  if line.isEmpty then loop h out else
  match parseCase line with
  | none => out.putStrLn s!"bad line: {line}"
  | some c => out.putStrLn (runCase c)
  loop h out

def main : IO UInt32 := do
  loop (← IO.getStdin) (← IO.getStdout)
  return 0
