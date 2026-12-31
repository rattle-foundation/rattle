-- SPDX-License-Identifier: Apache-2.0
import Darwin.CheckedRetry
import Darwin.WriteSearch

open Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch Darwin.WriteSearch
open Darwin.Interrupted

def main (args : List String) : IO Unit := do
  let [path] := args | throw (IO.userError "expected file-sum")
  let b ← IO.FS.readBinFile path
  unless b.size == 215312 && b.extract 0x1c724 0x1c726 == ByteArray.mk #[4,0] &&
      b.extract 0x1c7f2 0x1c7f4 == ByteArray.mk #[107,4] do
    throw (IO.userError "unexpected table")
  -- Change EINTR itself, then just the high byte of the unused entry for errno 107.
  for (image,ordinary,checked) in [(b,true,true),(b.set! 0x1c724 9,false,false),
      (b.set! 0x1c7f3 0,true,false)] do
    let some s := bootBySearch image | throw (IO.userError "boot")
    let some t := readToWrite s 65535 | throw (IO.userError "first write")
    unless checkLine t 510 do throw (IO.userError "line")
    let some u := seekBoundary (fun _ => true) 2048 (reply t 1) | throw (IO.userError "after one byte")
    let rest := (lineBytes 510).drop 1
    unless stdout rest u do throw (IO.userError "remainder")
    unless (retry rest u).isSome == ordinary do throw (IO.userError "unexpected ordinary replay")
    let result := checkedRetry rest u
    if checked then
      let some a := seekBoundary (fun v => callAt v errnoTarget) 10 (failed u)
        | throw (IO.userError "errno call")
      let w := reply a cell
      unless Darwin.Write.Wide.checkReturn w 4 do throw (IO.userError "intact return")
      -- Remove a zero byte so ordinary zero-filled reads cannot detect its absence.
      for addr in [w.sp.toNat + 15, (w.regs 0).toNat + 3] do
        unless w.mem addr == some 0 do throw (IO.userError "expected a present zero")
        let hole := { w with mem := fun i => if i == addr then none else w.mem i }
        if Darwin.Write.Wide.checkReturn hole 4 then throw (IO.userError "missing byte accepted")
    unless result.isSome == checked do throw (IO.userError "unexpected checked replay")
    if let some z := result then
      unless (observedDynamic [1,2] z).isSome do throw (IO.userError "finish")
    IO.println s!"PASS ordinary={ordinary}, checked={checked}"
