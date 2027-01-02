-- SPDX-License-Identifier: Apache-2.0
import Darwin.Acknowledged

open Darwin.Selected Darwin.Acknowledged

/-- Use the two pinned images from FILE-SUM.md as data, with pair.bin = ff ff. -/
def main (args : List String) : IO Unit := do
  let [good, bad] := args | throw (IO.userError "expected addition and XOR images")
  let add ← IO.FS.readBinFile good
  let xorImage ← IO.FS.readBinFile bad
  unless combined add 65535 do throw (IO.userError "addition refused")
  let line : List (BitVec 8) := [53,49,48,10]
  unless observeLine add 65535 [1,2,1] == some line do
    throw (IO.userError "expected 510 and a newline")
  IO.println "PASS addition acknowledged 5, 10, LF"
  -- Establish that the altered program also reaches a write. Its two-byte
  -- output needs a different plan from the four-byte sum.
  unless combinedValue (fun _ => 0) xorImage 65535 do
    throw (IO.userError "XOR failed its own zero-output replay")
  unless observeLine xorImage 65535 [1,1] == some [48,10] do
    throw (IO.userError "expected XOR to produce 0 and a newline")
  if combined xorImage 65535 then throw (IO.userError "XOR accepted")
  IO.println "PASS XOR acknowledged 0, LF and failed the sum check"
