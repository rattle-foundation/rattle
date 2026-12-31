-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import Main

/-! Checks of `Main.lean` itself, for what no case can show while the model and the processor agree. `lake build` runs
them, and one that fails stops the build. -/

open X86

namespace Checks

/-- A processor with every feature. -/
def cpu (vendor : Vendor) : CpuModel :=
  { processor [] vendor fun _ n _ => 0#n with features := fun _ => true }

def start : Regs := registers (.replicate 16 0#64) 2#64 .none []

def memory : Contents := filled (.replicate windowWords 0#64)

/-! Numbers of any length are read and written in hexadecimal. -/

#guard [0, 1, 0xABC, 2 ^ 64 - 1, 2 ^ 64, 2 ^ 68 + 5, 2 ^ 128, 2 ^ 512 - 1, 3 ^ 300].all fun n =>
  hex n == .ofList (Nat.toDigits 16 n) && parseHex (hex n) == some n
#guard ["", "g", "12x", "A", " 1"].all fun s => parseHex s == none

/-! After #XM the flags of MXCSR may differ, but not its masks or its rounding. -/

def afterXM (mxcsr : Nat) : Path :=
  .of (some 19) { start with mxcsr := .ofBits (Bits.ofNat 32 mxcsr) } memory [] .avx

#guard (afterXM 0x1F80).agrees true (afterXM 0x1FBF)
#guard !(afterXM 0x1F80).agrees false (afterXM 0x1FBF)
#guard !(afterXM 0x1F80).agrees true (afterXM 0x1F00)
#guard !(afterXM 0x1F80).agrees true (afterXM 0x3F80)
#guard !(afterXM 0x1F80).agrees true (afterXM 0x1FC0)

/-! Only AMD's SSE instructions may flag more, and those that round to 16 bits. -/

/-- `mayFlagMore`, or `none` if the model does not decode the instruction. -/
def flagsMore (vendor : Vendor) (code : List Byte) : Option Bool :=
  let d := dialect start (cpu vendor)
  (ruleOf d code).map (mayFlagMore d · code)

/-- HADDPD xmm0, xmm1. -/
def haddpd : List Byte := [0x66#8, 0x0F#8, 0x7C#8, 0xC1#8]

/-- VHADDPD xmm0, xmm0, [rax]. -/
def vhaddpd : List Byte := [0xC5#8, 0xF9#8, 0x7C#8, 0x00#8]

/-- VCVTPS2PH [rax], xmm0, 0. -/
def vcvtps2ph : List Byte := [0xC4#8, 0xE3#8, 0x79#8, 0x1D#8, 0x00#8, 0x00#8]

#guard flagsMore .amd haddpd == some true
#guard flagsMore .intel haddpd == some false
#guard flagsMore .amd vhaddpd == some false
#guard flagsMore .amd (0x67#8 :: vhaddpd) == some false
#guard [Vendor.amd, .intel].all fun v => flagsMore v vcvtps2ph == some true
#guard [Vendor.amd, .intel].all fun v => flagsMore v (0x67#8 :: vcvtps2ph) == some true

/-- An instruction with EVEX on zmm0, zmm0 and zmm1, or on parts of them. -/
def evex (map prefixAndW opcode : Byte) (more : List Byte := []) : List Byte :=
  [0x62#8, 0xF0#8 ||| map, 0x7C#8 ||| prefixAndW, 0x48#8, opcode, 0xC1#8] ++ more

-- VCVTPS2PH, VCVTPD2PH, VCVTSD2SH, VCVTDQ2PH, VCVTUW2PH, VADDPH, VFMADD132PH and VFMULCPH.
#guard [evex 3 1 0x1D [0#8], evex 5 0x81 0x5A, evex 5 0x83 0x5A, evex 5 0 0x5B, evex 5 3 0x7D, evex 5 0 0x58,
  evex 6 1 0x98, evex 6 2 0xD6].all fun code => [Vendor.amd, .intel].all fun v => flagsMore v code == some true
-- VCVTPH2PD, VCVTPH2DQ, VCVTPH2UW, VCVTPH2PSX, VADDPS and VFMADD132PS do not round to 16 bits.
#guard [evex 5 0 0x5A, evex 5 1 0x5B, evex 5 0 0x7D, evex 6 1 0x13, evex 1 0 0x58, evex 2 1 0x98].all fun code =>
  [Vendor.amd, .intel].all fun v => flagsMore v code == some false

/-- What MXCSR may be after #XM from `code`, if zmm0 has `x` in each element of 32 bits and `mxcsr` leaves an exception
unmasked. -/
def flagged (code : List Byte) (mxcsr x : Nat) : Except String (List Nat) := do
  let all := (List.range 16).foldl (fun all k => all ||| x <<< (32 * k)) 0
  let start := .of none (registers (.replicate 16 0#64) 2#64 .avx512 [mxcsr, all]) memory [] .avx512
  let paths ← runOne { cpus := [cpu .intel], profile := Vendor.intel.profile } code none start
  return (paths.filter (·.exception == some 19)).map (·.regs.mxcsr.toBits.toNat)

-- Underflow is unmasked, and VCVTPS2PH ymm1, zmm0, 0 gets 2 ^ -20 + 2 ^ -30, which only a denormal result has to round.
-- It flags UE, and PE or not.
#guard (flagged (evex 3 1 0x1D [0#8]) 0x1780 0x35802000) matches .ok [0x1790, 0x17B0]
-- Overflow is unmasked, and VADDPH zmm0, zmm0, zmm0 overflows in all 32 elements. It flags OE, and PE or not.
#guard (flagged [0x62#8, 0xF5#8, 0x7C#8, 0x48#8, 0x58#8, 0xC0#8] 0x1B80 0x7BFF7BFF) matches .ok [0x1B88, 0x1BA8]

/-! An instruction may start again, if it can also end. -/

/-- How many endings an instruction has that takes RAX from `n` to one of `next n`, and ends where that is `none`. -/
def endings (next : Nat → List (Option Nat)) : Except String Nat := do
  let once (r : Regs) (m : Contents) : Except String (List Ending) :=
    .ok ((next (r.gpr.get (.ofNumber 0)).toNat).map fun
      | some n => (none, { r with gpr := r.gpr.set (.ofNumber 0) (Bits.ofNat 64 n) }, m)
      | none => (none, { r with rip := r.rip + 1#64 }, m))
  return (← untilDone once start memory).length

def fails (e : Except String Nat) : Bool := e matches .error _

#guard endings (fun _ => [none]) matches .ok 1
#guard fails (endings fun _ => [some 0])
#guard fails (endings fun n => [some (1 - n)])
-- From 1 it only goes back to 0, where it can end.
#guard endings (fun n => if n == 0 then [none, some 1] else [some 0]) matches .ok 1
#guard endings (fun n => if n == 0 then [some 1] else [none, some 0]) matches .ok 1
#guard fails (endings fun n => [some (n + 1)])

/-! A dot product gives each of its outcomes, but only if the case has vectors. -/

/-- How many numbers the answer has for DPPS xmm0, xmm1, 0xFF. -/
def dotProductNumbers (vectors : List String) : Except String Nat := do
  let held : Held := { cpus := [cpu .amd], profile := Vendor.amd.profile }
  let state := "2" :: List.replicate (16 + windowWords) "0" ++ vectors
  return ((← answer held (" ".intercalate ("660f3a40c1ff" :: "0" :: state))).splitOn " ").length - 2

#guard dotProductNumbers [] matches .ok 56
#guard dotProductNumbers ("1f80" :: List.replicate 16 "0") matches .ok 136

/-! The x87 state comes back as it was given, and each register keeps its number wherever the top is. -/

#guard [0x037F00000000, 0x1F7F00FF7F7F, 0x0C4000A5B8BF].all fun words =>
  let values := words :: (List.range 8).map (· + 0xABCD0000000000000000)
  x87Numbers (x87Of values) == values

/-! CVTPI2PS from memory may use the MMX unit or not. Else only some EVEX instructions leave the processor a choice
between whole outcomes. -/

def chooses (code : List Byte) : Option Bool :=
  let d := dialect (registers (.replicate 16 0#64) 2#64 .avx512 []) (cpu .intel)
  (ruleOf d code).map (choosesOutcome d · code)

-- VMOVAPS zmm0{k1}, [rax], and with VEX VMOVAPS xmm0, [rax].
#guard chooses [0x62#8, 0xF1#8, 0x7C#8, 0x49#8, 0x28#8, 0x00#8] == some true
#guard chooses [0xC5#8, 0xF8#8, 0x28#8, 0x00#8] == some false
-- CVTPI2PS xmm0, [rax], and CVTSI2SS xmm0, [rax].
#guard chooses [0x0F#8, 0x2A#8, 0x00#8] == some true
#guard chooses [0xF3#8, 0x0F#8, 0x2A#8, 0x00#8] == some false

-- PUSH ES in 32-bit code, and AAA there, for each vendor.
#guard [[0x06#8], [0x37#8]].map (fun code => [Vendor.intel, .amd].map fun vendor =>
  let d := dialect (registers [] 0#64 .none [] .code32) (cpu vendor)
  (ruleOf d code).map (choosesOutcome d · code)) == [[some true, some true], [some false, some true]]

/-! Flags that an instruction leaves undefined may each be 0 or 1, also if it has more than one result. -/

/-- The flags and AX that AAS may leave in 32-bit code on AMD, if AX is 0x1F02 and AF is set. -/
def aas : Except String (List (List String)) := do
  let state := "10" :: "1f02" :: List.replicate (15 + windowWords) "0"
  let all ← answer (manual [] .amd) (" ".intercalate ("32:3f" :: "0" :: state))
  return (all.splitOn " | ").map fun one => ((one.splitOn " ").drop 2).take 2

-- CF and AF are set. PF, ZF, SF and OF are open, for both results.
#guard match aas with
  | .error _ => false
  | .ok all => all.eraseDups.length == 32 && ["1d0c", "1e0c"].all fun ax =>
    ["11", "15", "51", "91", "811", "8d5"].all fun flags => all.contains [flags, ax]

/-! Code has the mode and the segments that `cpu.c` gives it. -/

#guard [(CodeSize.code64, Mode.long64), (.code32, .compat32), (.code16, .compat16)].all fun (size, mode) =>
  (registers [] 0#64 .none [] size).mode == mode

/-! An estimate may be what the processor gave, if that is within the bound of the manual, and else only the exact one. -/

/-- The elements that RCPPS xmm0, xmm1 may give for 3 in the lowest one, if the processor gave `given`. -/
def estimates (given : Nat) : Except String (List Nat) := do
  let all := Bits.allOnes 32
  let start := .of none (registers (.replicate 16 0#64) 2#64 .avx [0x1F80, 0, 0x40400000]) memory [] .avx
  let paths ← runOne (manual [((1, 0), ⟨all, all, all, all⟩)] .intel) [0x0F#8, 0x53#8, 0xC1#8] (some given) start
  return (paths.map fun o => (o.regs.vec.get 0#5).toNat % 2 ^ 32).eraseDups

-- 1 / 3 is 0x3EAAAAAB. 0x3EAAA000 is off by less than 1.5 / 2 ^ 12, and 0x3EAA0000 by more.
#guard (estimates 0x3EAAA000) matches .ok [0x3EAAAAAB, 0x3EAAA000]
#guard (estimates 0x3EAA0000) matches .ok [0x3EAAAAAB]

end Checks
