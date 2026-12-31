-- SPDX-License-Identifier: Apache-2.0
import Darwin.PositiveWrites

open A64 Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch Darwin.WriteSearch

private def patch (b : ByteArray) (pos : Nat) (bytes : List UInt8) : ByteArray :=
  bytes.foldl (fun (p, a) x => (p+1, a.set! p x)) (pos, b) |>.2

def main (args : List String) : IO Unit := do
  let [orig,xorFile] := args | throw (IO.userError "expected addition and XOR images")
  for n in [0,1,2,3,4] do
    let ps := Darwin.PositiveWrites.schedules n
    unless ps.length == 2^(n-1) && ps.eraseDups.length == ps.length do throw (IO.userError "count")
  let b ← IO.FS.readBinFile orig
  unless b.size == 215312 && b.extract 0x1c6ec 0x1c6f0 == ByteArray.mk #[31,4,0,177] &&
      b.extract 0x2bfe8 0x2c000 == ByteArray.mk (Array.replicate 24 0) do throw (IO.userError "layout")
  let moved := patch (patch b 0x1c6ec [65,62,0,20]) 0x2bff0 [31,4,0,177,191,193,255,23]
  for (name,image) in [("original",b),("moved",moved)] do
    unless allPositive image 65535 do throw (IO.userError name)
    IO.println s!"PASS {name} 510 LF, all eight positive schedules"
  let x ← IO.FS.readBinFile xorFile
  let some start := bootBySearch x | throw (IO.userError "XOR boot")
  let some write := readToWrite start 65535 | throw (IO.userError "XOR write")
  unless checkLine write 0 && !checkLine write 510 do throw (IO.userError "XOR line")
  if allPositive x 65535 then throw (IO.userError "XOR")
  IO.println "PASS XOR reaches 0 and is rejected"
  -- Return to padding. Compare X0 with 3. If equal, skip to a zero word.
  -- Otherwise run the displaced instruction and branch back.
  let sel := patch (patch b 0x1c6ec [63,62,0,20]) 0x2bfe8
    [31,12,0,241,96,0,0,84,31,4,0,177,191,193,255,23]
  let some s := bootBySearch sel | throw (IO.userError "boot")
  let some t := readToWrite s 65535 | throw (IO.userError "before write")
  unless checkLine t 510 do throw (IO.userError "line")
  for plan in Darwin.PositiveWrites.schedules 4 do
    let accepted := (observedDynamic plan t).isSome
    unless accepted == (!(plan.contains 3)) do throw (IO.userError "unexpected acceptance")
  if allPositive sel 65535 then throw (IO.userError "missed reply of three")
  IO.println "PASS only [3,1] and [1,3] fail on the changed image, allPositive rejects it"
