-- SPDX-License-Identifier: Apache-2.0
import Darwin.Interrupted
import Darwin.WriteSearch

open A64 Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch Darwin.WriteSearch
open Darwin.Interrupted

def main (args : List String) : IO Unit := do
  let [path] := args | throw (IO.userError "expected the file-sum addition image")
  let b ← IO.FS.readBinFile path
  -- The wide stub's table starts at 0x1c71c. Map EINTR to EBADF instead.
  unless b.size == 215312 && b.extract 0x1c724 0x1c726 == ByteArray.mk #[4,0] do
    throw (IO.userError "unexpected layout")
  for (image,original) in [(b,true),(b.set! 0x1c724 9,false)] do
    let some s := bootBySearch image | throw (IO.userError "boot")
    let some t := readToWrite s 65535 | throw (IO.userError "first write")
    unless checkLine t 510 do throw (IO.userError "line")
    -- A successful write never exercises the changed table entry.
    unless (observedDynamic [1,3] t).isSome do throw (IO.userError "ordinary path")
    let some u := seekBoundary (fun _ => true) 2048 (reply t 1) |
      throw (IO.userError "after one byte")
    let rest := (lineBytes 510).drop 1
    unless stdout rest u do throw (IO.userError "expected 10 and LF")
    if original then
      let some v := retry rest u | throw (IO.userError "retry")
      unless (observedDynamic [1,2] v).isSome do throw (IO.userError "finish")
      IO.println "PASS one byte, EINTR, retry 10 and LF, one byte, two bytes, exit zero"
    else
      let some v := nextCall u | throw (IO.userError "missing control boundary")
      unless callAt v exitTarget && v.regs 0 == 0 && (retry rest u).isNone do
        throw (IO.userError "lost retry not detected")
      IO.println "PASS changed errno table reaches exit zero without retry and is rejected"
