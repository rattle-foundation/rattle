-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryLayout

open Darwin.EntryPath Darwin.EntryLayout

/-- Check the image hashes separately. The compiler images have different
bounds locations even though their entry offsets coincide. -/
def main (args : List String) : IO Unit := do
  let [small, old, fresh] := args
    | throw (IO.userError "expected addition, original compiler and moved compiler")
  for (file, img, want) in [(small, Image.sum, 0x35090), (old, Image.compiler, 0x3725090),
                           (fresh, Image.compiler, 0x3729090)] do
    let b ← IO.FS.readBinFile file
    unless bounds b == want && layout img b do
      throw (IO.userError s!"unexpected layout in {file}")
    let e := (offset img).toNat
    let changes := [0x108, 0x118, 0x128, 0x130, 0x1a0, 0x1c0, 0x2c0, e+0x128, e+0x12c, e+0x130]
    for p in changes do
      if layout img (b.set! p (b[p]! ^^^ 1)) then
        throw (IO.userError s!"accepted changed byte at {p}")
    if layout img (b.extract 0 (e+583)) then throw (IO.userError "accepted truncated input")
    let some t := layoutReplay img b | throw (IO.userError s!"entry failed for {file}")
    IO.println s!"PASS {file} bounds={bounds b} pc={t.pc}, {changes.length} changes and truncation rejected"
