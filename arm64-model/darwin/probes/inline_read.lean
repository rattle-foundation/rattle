-- SPDX-License-Identifier: Apache-2.0
import Darwin.InlineRead
open A64 Darwin.InlineRead

-- LDRB W9, [X10] then LDRB W11, [X10, #1].
def sample (first second : BitVec 32) (v : BitVec 8) : State :=
  { pc := 0, sp := 0, regs := fun i => if i.val == 10 then 64 else 0,
    code := fun pc => if pc == 0 then some first else if pc == 4 then some second else none,
    mem := fun i => if i == 64 then some 255 else if i == 65 then some v else none }

def both (s : State) : Option State := do
  let a ← one 64 64 s
  one 64 65 a

def main : IO Unit := do
  let s := sample 0x39400149 0x3940054b 7
  let some t := both s | throw (IO.userError "missed valid loads")
  unless t.pc == 8 && t.regs 9 == 255 && t.regs 11 == 7 do
    throw (IO.userError "wrong registers")
  -- Equal bytes make a duplicate read invisible in the result registers.
  let duplicate := sample 0x39400149 0x3940014b 255
  let some u := run 2 duplicate | throw (IO.userError "duplicate did not execute")
  unless u.regs 9 == 255 && u.regs 11 == 255 do throw (IO.userError "wrong control")
  let absent := { s with mem := fun i => if i == 64 then some 255 else none }
  for bad in [duplicate, absent, sample 0x3940015f 0x3940054b 7,
      sample 0x79400149 0x3940054b 7, sample 0x39400149 0x3900054b 7] do
    if (both bad).isSome then throw (IO.userError "accepted invalid loads")
  IO.println "PASS byte loads"
