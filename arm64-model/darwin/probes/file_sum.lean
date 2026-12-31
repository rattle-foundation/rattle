-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileSum

open Darwin.Stream

/-- Read both images as data. Never invoke either as a host program. -/
def main (args : List String) : IO Unit := do
  let [add, xorImage] := args | throw (IO.userError "expected ADD and XOR file names")
  let b ← IO.FS.readBinFile add
  let m ← IO.FS.readBinFile xorImage
  unless b.size == 215312 && m.size == 215312 do throw (IO.userError "wrong fixture sizes")
  let changed := b.set! 0xc314 0
  if (boot changed).isSome then throw (IO.userError "altered entry accepted")
  IO.println "REJECT altered first instruction"
  let some last := verdict b 0xffff [1,2,1] | throw (IO.userError "split write")
  unless last.pc == exitTarget && last.regs 0 == 0 do throw (IO.userError "exit")
  if (finish [] [] {last with sp := last.sp + 1}).isSome then
    throw (IO.userError "misaligned exit accepted")
  IO.println "PASS 510 with writes of 1, 2 and 1 byte"
  let some s := boot b | throw (IO.userError "startup")
  let missing := fun (a : Nat) => {s with mem := fun i => if i = a then none else s.mem i}
  for i in List.range 8 do
    if readReady (missing ((s.regs 1).toNat+i)) then throw (IO.userError "missing destination")
  for i in List.range 4 do
    if readReady (missing (cell.toNat+i)) then throw (IO.userError "missing errno cell")
  if readReady {s with sp := s.sp + 1} then throw (IO.userError "misaligned stack")
  IO.println "REJECT 8 destination holes, 4 errno holes and misaligned stack"
  for (w,n) in [(0,0),(9,9),(10,10),(99,99),(100,100),(0xff,255),
                (0x1ff,256),(0xfeff,509),(0xffff,510)] do
    let some t := toWrite s w | throw (IO.userError s!"missing write for {n}")
    unless sumOf w == n && checkLine t n do throw (IO.userError s!"wrong output for {n}")
    if n == 510 then
      let line := lineBytes n
      for sp in [t.sp+1,16] do
        if (finish [4] line {t with sp := sp}).isSome then
          throw (IO.userError "invalid write stack accepted")
      IO.println "REJECT misaligned exit, misaligned write and short stack"
    let wrong := if n == 510 then 0 else n+1
    if checkLine t wrong then throw (IO.userError "wrong claim accepted")
    let k := (t.regs 2).toNat
    for plan in [[k],List.replicate k 1] do
      let some endState := observedFinish plan t | throw (IO.userError s!"finish {n} {plan}")
      unless endState.pc == exitTarget && endState.regs 0 == 0 do throw (IO.userError "status")
    for bad in [[],[0,k],[k+1],[k,1]] do
      if (observedFinish bad t).isSome then throw (IO.userError s!"bad plan {bad}")
    IO.println s!"PASS {n} with full and single-byte writes"
  let some ms := boot m | throw (IO.userError "XOR failed before read")
  let some mt := toWrite ms 0xffff | throw (IO.userError "XOR failed before output")
  unless checkLine mt 0 && !(checkLine mt 510) do throw (IO.userError "unexpected XOR output")
  if (verdict m 0xffff [2]).isSome then throw (IO.userError "accepted XOR")
  IO.println "REJECT XOR reached 0 instead of 510"
