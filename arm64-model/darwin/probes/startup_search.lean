-- SPDX-License-Identifier: Apache-2.0
import Darwin.StartupSearch

open Darwin.Stream Darwin.StartupSearch

private def patch (b : ByteArray) (pos : Nat) (bytes : List UInt8) : ByteArray :=
  bytes.foldl (fun (p, a) x => (p+1, a.set! p x)) (pos, b) |>.2

/-- Read the addition fixture as data. The altered bytes exist only in the model. -/
def main (args : List String) : IO Unit := do
  let [image] := args | throw (IO.userError "expected the addition image")
  let b ← IO.FS.readBinFile image
  unless b.size == 215312 && b.extract 0xc32c 0xc330 == ByteArray.mk #[9,0,136,210] &&
      b.extract 0x2bfc0 0x2bfc8 == ByteArray.mk (Array.replicate 8 0) do
    throw (IO.userError "unexpected layout")
  -- Move the seventh instruction into padding. Branch there, then back to the eighth.
  let extended := patch (patch b 0xc32c [0x25,0x7f,0,0x14]) 0x2bfc0
    [9,0,136,210,0xdb,0x80,0xff,0x17]
  unless (boot b).isSome && (boot extended).isNone do
    throw (IO.userError "expected only original to match the fixed schedule")
  IO.println "PASS fixed schedule distinguishes original from two extra steps"
  for image in [b, extended] do
    let some t := verdictBySearch image 0xffff [1,2,1] | throw (IO.userError "sum rejected")
    unless t.pc == exitTarget && t.regs 0 == 0 do throw (IO.userError "wrong exit")
  IO.println "PASS search accepts both, 510 and LF in three writes, exit zero requested"
  if (bootBySearch (b.set! 0xc314 0)).isSome then throw (IO.userError "accepted changed prefix")
  if (bootBySearch (patch b 0xc32c [0,0,0,0x14])).isSome then throw (IO.userError "accepted loop")
  IO.println "REJECT altered prefix and loop"
