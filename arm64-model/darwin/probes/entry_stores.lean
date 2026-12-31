-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryStores

open Darwin.EntryPath Darwin.EntryLayout Darwin.EntryStores

private def putBytes (b : ByteArray) (off : Nat) (xs : List (BitVec 8)) : ByteArray :=
  (List.range xs.length).foldl (fun out i => out.set! (off+i) (xs[i]!).toNat.toUInt8) b

/-- Synthetic model controls only. Replace one store at a time with NOP.
The padding puts bytes in the raw model's initial memory. This does not
describe the loader's treatment of a real zero-fill section. -/
def main (args : List String) : IO Unit := do
  let file :: compilers := args | throw (IO.userError "expected the file sum image")
  let b ← IO.FS.readBinFile file
  unless (fused .sum b).isSome do throw (IO.userError "file sum rejected")
  unless b.size ≤ bounds b && bounds b < 2^20 do throw (IO.userError "unexpected table")
  for site in sites do
    let pc := (offset .sum).toNat + site.rel
    unless field b pc 4 == site.word.toNat do throw (IO.userError "unexpected store")
    let skip := putBytes b pc [0x1f,0x20,0x03,0xd5]
    let padded := skip ++ ByteArray.mk (Array.replicate (bounds b+48-skip.size) 0)
    let pre := putBytes padded (bounds b + 8*site.slot) (bytes site.value)
    if (layoutReplay .sum padded).isSome then throw (IO.userError "padding alone")
    unless (layoutReplay .sum pre).isSome do throw (IO.userError "endpoint rejected")
    if (fused .sum pre).isSome then throw (IO.userError "missing store accepted")
    IO.println s!"PASS missing store at slot {site.slot} rejected despite matching endpoint"
  for path in compilers do
    let data ← IO.FS.readBinFile path
    let some t := fused .compiler data | throw (IO.userError s!"rejected {path}")
    IO.println s!"PASS {path} six stores and entry PC {t.pc}"
