-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryPath
open A64 Darwin.EntryPath

def check (file : String) (img : Image) (size : Nat) : IO Unit := do
  let b ← IO.FS.readBinFile file
  unless b.size == size do throw (IO.userError "wrong image size")
  let some t := replay img b | throw (IO.userError "entry did not reach main")
  IO.println s!"PASS pc={t.pc} lr={t.regs 30} x27={t.regs 27} limit={t.regs 28}"
  for i in List.range 4 do
    let pos := (destination img).toNat + i
    if mainBytes img (b.extract 0 pos) then throw (IO.userError "truncated word accepted")
    if (replay img (b.set! pos (b[pos]! ^^^ 1))).isSome then
      throw (IO.userError "changed destination accepted")
  IO.println "REJECT 4 truncated and 4 modified destination words"
  for i in List.range 28 do
    let missing := {t with mem := fun a => if a == 0x220000000 + i then none else t.mem a}
    if checkBytes missing 0x220000000 contents then throw (IO.userError "missing byte accepted")
  for i in List.range 48 do
    let addr := Darwin.Stream.base + table img
    let missing := {t with mem := fun a => if a == addr + i then none else t.mem a}
    if checkBytes missing addr (expected.flatMap bytes) then throw (IO.userError "missing bound accepted")
  IO.println "REJECT 28 missing argument bytes and 48 missing bounds bytes"
  if let .sum := img then
    for i in [0, 12, 64, 125, 136, 139] do
      let pos := (offset img).toNat + 4*i
      let altered := b.set! pos 0xff
      if (replay img altered).isSome then throw (IO.userError s!"accepted mutation {i}")
      IO.println s!"REJECT changed word {i}"

/-- The probe reads both binaries as data. Check their hashes separately. -/
def main (args : List String) : IO Unit := do
  let [compiler, fileSum] := args | throw (IO.userError "expected stage-a and file sum")
  check fileSum .sum 215312
  check compiler .compiler 57943712
