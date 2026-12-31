-- SPDX-License-Identifier: Apache-2.0
import Darwin.ThroughMain

open Darwin.EntryPath Darwin.EntryLayout Darwin.EntryStores Darwin.WriteSearch

/-- Model inputs only. As in entry_stores.lean, omit one store but arrange
for the bytes at main to have the expected value anyway. -/
private def prefill (b : ByteArray) (p : Site) : IO ByteArray := do
  let pc := (offset .sum).toNat + p.rel
  unless b.size ≤ bounds b && bounds b < 2^20 && pc+4 ≤ b.size &&
      field b pc 4 == p.word.toNat do throw (IO.userError "unexpected layout")
  let nop := b.extract 0 pc ++ ByteArray.mk #[31,32,3,213] ++ b.extract (pc+4) b.size
  let padded := nop ++ ByteArray.mk (Array.replicate (bounds b+48-b.size) 0)
  let word := bytes p.value
  return (List.range word.length).foldl (fun out i =>
    out.set! (bounds b + 8*p.slot + i) (word[i]!).toNat.toUInt8) padded

def main (args : List String) : IO Unit := do
  let [orig,xorFile] := args | throw (IO.userError "expected addition and XOR images")
  let b ← IO.FS.readBinFile orig
  let x ← IO.FS.readBinFile xorFile
  unless Darwin.ThroughMain.check b 65535 do throw (IO.userError "addition rejected")
  IO.println "PASS addition from entry through main, 510 LF, all eight schedules"
  unless (fused .sum x).isSome && !(Darwin.ThroughMain.check x 65535) do
    throw (IO.userError "expected XOR to pass entry and fail the sum")
  IO.println "PASS XOR accepted at entry but refused by the combined check"
  let p :: _ := sites | throw (IO.userError "no sites")
  let pre ← prefill b p
  unless (layoutReplay .sum pre).isSome && allPositive pre 65535 &&
      !(Darwin.ThroughMain.check pre 65535) do throw (IO.userError "missing store control")
  IO.println s!"PASS prefilled slot {p.slot} passed layout and all writes but failed the combined check"
