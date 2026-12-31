-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntrySearch

open Darwin.EntryPath Darwin.EntrySearch

def main (args : List String) : IO Unit := do
  let file :: compilers := args | throw (IO.userError "expected file sum")
  let b ← IO.FS.readBinFile file
  unless (check 118 .sum b).isNone && (check 119 .sum b).isSome do
    throw (IO.userError "fuel boundary")
  let stop := (offset .sum).toNat + 24
  let bad := (List.range 4).foldl (fun out i => out.set! (stop+i) 0) b
  unless (check 32768 .sum bad).isNone do throw (IO.userError "invalid instruction")
  IO.println "PASS file sum, 118 rejected, 119 accepted, invalid instruction rejected"
  for path in compilers do
    let data ← IO.FS.readBinFile path
    let some t := check 32768 .compiler data | throw (IO.userError s!"rejected {path}")
    IO.println s!"PASS {path} six stores and entry PC {t.pc}"
