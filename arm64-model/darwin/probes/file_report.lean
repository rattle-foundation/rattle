-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileResult
import Darwin.FileRelay

/-! Internal protocol for file_report.py. The numbers below are model
    outputs only. The adapter attaches the input identity and assumptions. -/
private def bytes (b : ByteArray) := b.data.toList.map UInt8.toBitVec

def main (args : List String) : IO Unit := do
  let [mode, image, input, expected] := args | throw (IO.userError "use file_report.py")
  let b ← IO.FS.readBinFile image
  let [lo, hi] := bytes (← IO.FS.readBinFile input) | throw (IO.userError "expected two bytes")
  let claim := bytes (← IO.FS.readBinFile expected)
  if mode == "lookup" then
    match Darwin.FileRelay.check b lo hi with
    | none => IO.println "noLookup"
    | some n => IO.println s!"lookup {n}"
    return
  if mode == "add" then
    match Darwin.FileKernel.follow b lo hi with
    | none => IO.println "noPath"
    | some n => IO.println s!"add {n}"
    return
  unless mode == "output" do throw (IO.userError "unknown mode")
  match Darwin.FileReport.classify b lo hi claim with
  | .unknown => IO.println "unknown"
  | .wrongSum n => IO.println s!"wrongSum {n}"
  | .wrongClaim n => IO.println s!"wrongClaim {n}"
  | .agrees n => IO.println s!"agrees {n}"
