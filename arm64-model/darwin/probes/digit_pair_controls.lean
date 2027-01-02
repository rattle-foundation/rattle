-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileRelay

/-! The same two ASCII zeroes can arrive through four different paths.
    Every variant must execute all nine instructions. Only one should
    validate both transfers without an intervening overwrite. -/
open A64 Darwin.FileRelay

private def initial (gap inc : BitVec 32) : State :=
  let words : List (BitVec 32) := [0x39400169,0x39000149,gap,inc,
    0x9100054a,0xd503201f,0xd503201f,0x39400169,0x39000149]
  { regs := fun i => if i = 10 then 256 else if i = 11 then 128 else 0
    sp := 4096
    pc := 0
    code := fun a => if a % 4 = 0 then words[a/4]? else none
    mem := fun a => if a = 128 ∨ a = 129 then some 48 else none }

def main : IO Unit := do
  for (name,gap,inc,want) in
      ([("ordinary",0xd503201f,0x9100056b,true),
        ("repeated source",0xd503201f,0xd503201f,false),
        ("first destination overwritten",0x39000149,0x9100056b,false),
        ("second source overwritten",0x39000569,0x9100056b,false)]
        : List (String × BitVec 32 × BitVec 32 × Bool)) do
    let s := initial gap inc
    let some t := run 9 s | throw (IO.userError s!"{name} stopped early")
    unless t.mem 256 == some 48 && t.mem 257 == some 48 do
      throw (IO.userError s!"{name} failed the output control")
    let accept := (movePair 0 128 s).isSome
    unless accept == want do throw (IO.userError s!"{name} unexpected transfer verdict")
    IO.println s!"{name}, same output 00, pair accepted {accept}"
