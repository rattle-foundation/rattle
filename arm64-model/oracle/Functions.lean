-- SPDX-License-Identifier: Apache-2.0
import A64Test.Functions

/-! Read the output of functions.c. Compare the linked words to the ones
covered by the proof, then run those linked words at their actual PC.
In particular, neither SP nor the two saved registers are invented. -/
open A64 A64Test.Functions

def parseOp : Char → Option Op
  | 'a' => some .add
  | 's' => some .sub
  | 'x' => some .xor
  | 'f' => some .fold
  | 't' => some .scale
  | 'm' => some .mix
  | 'c' => some .call
  | _ => none

def numbers (fields : List String) : IO (Array Nat) := do
  let some xs := fields.mapM String.toNat? | throw (IO.userError "expected a decimal number")
  return xs.toArray

def fields (line : String) := line.trimAscii.toString.splitOn " "

def verify (name : String) (ops : List Op) (pc : Nat) (words : Array (BitVec 32))
    (row : Array Nat) : IO Unit := do
  unless row.size == 12 && row.all (· < 2^64) && row[2]! < 16 do
    throw (IO.userError "invalid observation")
  let x := row[0]!
  let y := row[1]!
  let f := row[2]!
  let sp := row[3]!
  unless sp % 16 == 0 && stackBytes ops ≤ sp do throw (IO.userError "invalid stack")
  let s : State := {
    regs := fun i => BitVec.ofNat 64 (match i.val with
      | 0 => x | 1 => y | 29 => row[4]! | 30 => row[5]! | _ => 0)
    pc := BitVec.ofNat 64 pc
    sp := BitVec.ofNat 64 sp
    flags := { n := f &&& 8 != 0, z := f &&& 4 != 0, c := f &&& 2 != 0, v := f &&& 1 != 0 }
    code := imageAt pc words
    mem := fun _ => none }
  let tag := s!"{name} x={x} y={y} nzcv={f}"
  let some t := run words.size s | throw (IO.userError s!"DIFFERENCE {tag}: step failed")
  let flags := (if t.flags.n then 8 else 0) + (if t.flags.z then 4 else 0) +
               (if t.flags.c then 2 else 0) + (if t.flags.v then 1 else 0)
  let model := #[(t.regs 0).toNat, (t.regs 1).toNat, t.sp.toNat, (t.regs 29).toNat,
                 (t.regs 30).toNat, flags <<< 28, t.pc.toNat]
  let chip := (row.extract 6 12).push row[5]!
  let spec := #[(eval ops (s.regs 0) (s.regs 1)).toNat, y, sp, row[4]!, row[5]!, f <<< 28, row[5]!]
  let names := #["x0", "x1", "sp", "fp", "lr", "nzcv", "pc"]
  for i in [:names.size] do
    unless model[i]! == chip[i]! && model[i]! == spec[i]! do
      throw (IO.userError s!"DIFFERENCE {tag} {names[i]!}: spec={spec[i]!} model={model[i]!} chip={chip[i]!}")

def main : IO Unit := do
  let input ← IO.getStdin
  let mut programs := 0
  let mut cases := 0
  let mut steps := 0
  repeat
    let header ← input.getLine
    if header.isEmpty then break
    let name :: rest := fields header | throw (IO.userError "missing program")
    let some ops := (if name == "-" then [] else name.toList).mapM parseOp
      | throw (IO.userError s!"unknown program {name}")
    let nums ← numbers rest
    unless nums.size ≥ 3 && nums[0]! > 0 do throw (IO.userError "invalid header")
    let count := nums[0]!
    let pc := nums[1]!
    let image := nums.extract 2 nums.size
    unless pc % 4 == 0 && pc + 4 * image.size ≤ 2^64 && image.all (· < 2^32) do
      throw (IO.userError "invalid instruction image")
    let words := image.map (BitVec.ofNat 32)
    unless words.toList == emit ops do
      throw (IO.userError s!"DIFFERENCE {name}: linked words differ from emit")
    for _ in [:count] do
      verify name ops pc words (← numbers (fields (← input.getLine)))
    programs := programs + 1
    cases := cases + count
    steps := steps + words.size * count
  if cases == 0 then throw (IO.userError "no observations")
  IO.println s!"{programs} functions, {cases} cases, {steps} model steps: all agree"
