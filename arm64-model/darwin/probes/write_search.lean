-- SPDX-License-Identifier: Apache-2.0
import Darwin.WriteSearch

open A64 Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch Darwin.WriteSearch

private def patch (b : ByteArray) (pos : Nat) (bytes : List UInt8) : ByteArray :=
  bytes.foldl (fun (p, a) x => (p+1, a.set! p x)) (pos, b) |>.2

-- A synthetic writer restores the LF before asking again.
private def restoringWriter (lf : BitVec 8) : State :=
  { init ByteArray.empty with
    pc := writeTarget
    regs := fun i => match i.val with
      | 0 => 1
      | 1 => 4096
      | 2 => 3
      | 19 => exitTarget - 4
      | 20 => writeTarget
      | 30 => 0x10000
      | _ => 0
    mem := fun a => match a with
      | 4096 => some 49
      | 4097 => some 48
      | 4098 => some lf
      | _ => none
    -- On return, point X1 at the last two bytes, set X2 to two, store LF,
    -- set LR for the exit path and branch to the second write.
    code := fun a => if a == exitTarget.toNat - 4 then some 0xd2800000 else
      match a with
      | 0x10000 => some 0xd2820021
      | 0x10004 => some 0xd2800042
      | 0x10008 => some 0xd2800143
      | 0x1000c => some 0x39000423
      | 0x10010 => some 0xaa1303fe
      | 0x10014 => some 0xd61f0280
      | _ => none }

def main (args : List String) : IO Unit := do
  let [orig,xorFile] := args | throw (IO.userError "expected addition and XOR images")
  for lf in [0,10] do
    let writer := restoringWriter lf
    let some next := follow [1] writer | throw (IO.userError "return")
    unless bytesMatch writer [49] && bytesMatch next [48,10] &&
        (dynamicFinish [2] [48,10] next).isSome do throw (IO.userError "restored tail")
    unless (dynamicFinish [1,2] [49,48,10] writer).isSome == (lf == 10) do
      throw (IO.userError "transient byte")
  IO.println "PASS changed LF rejected even when restored before the next request"
  let b ← IO.FS.readBinFile orig
  unless b.size == 215312 && b.extract 0x1c6ec 0x1c6f0 == ByteArray.mk #[31,4,0,177] &&
      b.extract 0x2bff0 0x2bff8 == ByteArray.mk (Array.replicate 8 0) do
    throw (IO.userError "unexpected layout")
  -- Relocate the first instruction after each write to padding and return.
  let moved := patch (patch b 0x1c6ec [65, 62, 0, 20]) 0x2bff0 [31, 4, 0, 177, 191, 193, 255, 23]
  for (image,old) in [(b,true),(moved,false)] do
    let some s := bootBySearch image | throw (IO.userError "boot")
    let some t := readToWrite s 0xffff | throw (IO.userError "write")
    unless checkLine t 510 do throw (IO.userError "line")
    unless (observedFinish [1,2,1] t).isSome == old do throw (IO.userError "fixed result")
    for plan in [[4],[1,2,1],[1,1,1,1]] do
      let some last := observedDynamic plan t | throw (IO.userError "finish")
      unless last.pc == exitTarget && last.regs 0 == 0 do throw (IO.userError "exit")
    for plan in [[],[0,4],[3],[5],[2,3],[4,1]] do
      if (observedDynamic plan t).isSome then throw (IO.userError "invalid plan")
    -- Only one byte of the second request will be acknowledged. Change its last byte.
    let some u := follow [1] t | throw (IO.userError "second write")
    let remaining := (snapshot t).drop 1
    unless (dynamicFinish [1,2] remaining u).isSome do throw (IO.userError "valid suffix")
    let addr := (u.regs 1).toNat + 2
    let changed : State := { u with mem := fun a => if a == addr then some 0 else u.mem a }
    unless bytesMatch changed (remaining.take 1) && !bytesMatch changed remaining &&
        (dynamicFinish [1,2] remaining changed).isNone do throw (IO.userError "changed suffix")
    IO.println s!"PASS fixed={old}, 510 LF, 3 valid plans and 6 invalid plans, exit zero requested"
  unless (Darwin.WriteSearch.replay moved 0xffff [1,2,1]).isSome do throw (IO.userError "full replay")
  let x ← IO.FS.readBinFile xorFile
  let some s := bootBySearch x | throw (IO.userError "XOR boot")
  let some u := readToWrite s 0xffff | throw (IO.userError "XOR write")
  unless checkLine u 0 && !checkLine u 510 do throw (IO.userError "XOR value")
  IO.println "PASS extended full replay, XOR control reaches 0 and fails the 510 check"
