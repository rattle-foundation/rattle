-- SPDX-License-Identifier: Apache-2.0
import Darwin.ReadSearch

open A64 Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch

private def patch (b : ByteArray) (pos : Nat) (bytes : List UInt8) : ByteArray :=
  bytes.foldl (fun (p, a) x => (p+1, a.set! p x)) (pos, b) |>.2

private def controls : IO Unit := do
  let s := init ByteArray.empty
  let buf := (s.regs 1).toNat
  -- strb w0,[x1,#imm] followed by a missing instruction.
  for n in [0,1,2] do
    let state : State := { s with
      regs := fun i => if i.val == 0 then 86 else s.regs i
      code := fun a =>
        if a == s.pc.toNat then some (BitVec.ofNat 32 (0x39000020 + 1024*n)) else none }
    let some changed := step state | throw (IO.userError "store failed to execute")
    unless changed.mem (buf+n) == some 86 && state.mem (buf+n) != some 86 do
      throw (IO.userError "store failed to change its destination")
    let reached := untilChecked buf (fun t => t.pc == s.pc + 4) 2 state
    unless reached.isSome == (n == 2) do throw (IO.userError "wrong write exclusion")
  IO.println "PASS stores to either input byte refused, adjacent store allowed"
  -- The pointer marker holds both at the beginning and after 136 branches.
  let early : State := { s with
    regs := fun i => if i.val == 0 then s.regs 1 else s.regs i
    code := fun a => if a < s.pc.toNat+4*136 then some 0x14000001 else none }
  let some t := untilChecked buf (handoff buf) 1024 early | throw (IO.userError "marker missed")
  let some full := scan buf 2 136 early | throw (IO.userError "scan failed")
  unless t.pc == early.pc && full.pc == t.pc+544 && handoff buf full do
    throw (IO.userError "wrong handoff")
  IO.println "PASS early pointer match leaves 136 steps to the old handoff"
  let eof : State := { s with
    pc := readTarget
    regs := fun i => if i.val == 0 then 3 else if i.val == 1 then s.regs 1 + 2 else 6 }
  let close : State := { eof with pc := closeTarget }
  let wrong : State := { eof with regs := fun i => if i.val == 0 then 4 else eof.regs i }
  let wrongClose : State := { wrong with pc := closeTarget }
  unless (untilChecked buf (atEOF buf) 1024 eof).isSome &&
      (untilChecked buf atClose 1024 close).isSome &&
      (untilChecked buf (atEOF buf) 1024 wrong).isNone &&
      (untilChecked buf atClose 1024 wrongClose).isNone do
    throw (IO.userError "descriptor mismatch")
  IO.println "PASS read and close accept descriptor 3 and reject descriptor 4"

def main (args : List String) : IO Unit := do
  let [add, xorFile] := args | throw (IO.userError "expected the addition and XOR images")
  controls
  let b ← IO.FS.readBinFile add
  unless b.size == 215312 && b.extract 0x15548 0x1554c == ByteArray.mk #[1,0,128,210] &&
      b.extract 0xd9a4 0xd9a8 == ByteArray.mk #[0,0,128,210] &&
      b.extract 0x2bfd0 0x2bfe8 == ByteArray.mk (Array.replicate 24 0) do
    throw (IO.userError "unexpected layout")
  -- Move one instruction on both read returns and one on the close return.
  let m := patch (patch b 0x15548 [166,90,0,20]) 0x2bfe0 [1,0,128,210,90,165,255,23]
  let longer := patch (patch m 0xd9a4 [139,121,0,20]) 0x2bfd0 [0,0,128,210,117,134,255,23]
  let some s := bootBySearch longer | throw (IO.userError "read not reached")
  unless (toWrite s 0xffff).isNone do throw (IO.userError "fixed schedule unexpectedly matched")
  IO.println "PASS extended image reaches read and fixed read schedule rejects"
  for image in [b, longer] do
    let some t := replay image 0xffff [1,2,1] | throw (IO.userError "sum rejected")
    unless t.pc == exitTarget && t.regs 0 == 0 do throw (IO.userError "unexpected exit")
  IO.println "PASS both request 510 LF in three writes and exit zero"
  let x ← IO.FS.readBinFile xorFile
  let some sx := bootBySearch x | throw (IO.userError "missing XOR startup")
  let some u := readToWrite sx 0xffff | throw (IO.userError "missing XOR write")
  unless checkLine u 0 && !checkLine u 510 do throw (IO.userError "wrong XOR result")
  IO.println "REJECT XOR reaches line 0 instead of 510"
