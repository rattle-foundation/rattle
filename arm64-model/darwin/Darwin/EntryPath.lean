-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileSum
open A64 Darwin.Stream
set_option maxRecDepth 4096
namespace Darwin.EntryPath

/-! Replay two fixed layouts with the one-argument initial state in FileSum.
The two successful host replies are modeled. No loader or OS is executed. -/

inductive Image where
  | compiler
  | sum

def offset : Image → Word
  | .compiler => 0x9005c
  | .sum => 0xc314

def prefixWords : Image → List (BitVec 32)
  | .compiler => Startup.words 0xd2800b89 0xf2a00129
  | .sum => Startup.words 0xd2986289 0xf2a00009

def destination : Image → Word
  | .compiler => 0x90000
  | .sum => 0xc000

def firstWord : Image → BitVec 32
  | .compiler => 0xd10343e9
  | .sum => 0xd10f83e9

/-- The two loops visit 2496 and 6 relocation records respectively.
Each extra record takes nine instructions. -/
def afterPrefix : Image → Nat
  | .compiler => 22528
  | .sum => 118

/-- Six words delimit the copied strings and pointer arrays. -/
def table : Image → Nat
  | .compiler => 0x3725090
  | .sum => 0x35090

def expected : List Word :=
  [0x220000018,0x22000001c,0x22000001c,0x220000000,0x220000010,0x220000018]

def bytes (x : Word) : List (BitVec 8) :=
  (List.range 8).map fun i => x.extractLsb' (8*i) 8

/-- One argument "sum", a null argv sentinel and an empty environment. -/
def contents : List (BitVec 8) :=
  bytes 0x220000018 ++ bytes 0 ++ bytes 0 ++ [115,117,109,0]

def checkBytes (s : State) (addr : Nat) (bs : List (BitVec 8)) : Bool :=
  (List.range bs.length).all fun i => s.mem (addr+i) == bs[i]?

def hasBytes (s : State) (addr : Nat) (bs : List (BitVec 8)) : Prop :=
  ∀ i, (hi : i < bs.length) → s.mem (addr+i) = some bs[i]

theorem checkBytes_sound {s : State} {addr : Nat} {bs : List (BitVec 8)}
    (h : checkBytes s addr bs = true) : hasBytes s addr bs := by
  intro i hi
  have eq := List.all_eq_true.mp h i (List.mem_range.mpr hi)
  simpa [List.getElem?_eq_getElem hi] using eq

abbrev arrived (img : Image) (s t : State) : Prop :=
  s.pc = BitVec.ofNat 64 base + offset img ∧
  t.code t.pc.toNat = some (firstWord img) ∧
  0x1e00000 ≤ s.sp.toNat ∧
  t.pc = s.pc - offset img + destination img ∧ t.regs 30 = s.pc + 560 ∧
  t.regs 27 = s.pc - offset img ∧ t.sp = s.sp ∧ t.sp.toNat % 16 = 0 ∧
  t.regs 26 = 0 ∧ t.regs 29 = 0 ∧ t.regs 28 = s.sp - 0x1e00000

def accepted (img : Image) (s t : State) : Bool :=
  decide (arrived img s t)

def enterAt (boundsOffset : Nat) (img : Image) (s : State) : Option State := do
  guard (prefixMatches s.code s.pc (prefixWords img))
  let p ← run 6 s
  let m ← run (afterPrefix img) p
  guard (accepts m (.mapping 44 0x220000000))
  let sig ← run 69 (reply m 0x220000000)
  guard (accepts sig .signal)
  let t ← run 8 (reply sig 0)
  guard (checkBytes t (base + boundsOffset) (expected.flatMap bytes))
  guard (checkBytes t 0x220000000 contents)
  if accepted img s t then some t else none

def TraceAt (boundsOffset : Nat) (img : Image) (s t : State) : Prop :=
    Startup.Result s (offset img) ∧
    ∃ m sig, run (6 + afterPrefix img) s = some m ∧
      accepts m (.mapping 44 0x220000000) = true ∧
      run 69 (reply m 0x220000000) = some sig ∧ accepts sig .signal = true ∧
      run 8 (reply sig 0) = some t ∧ arrived img s t ∧
      hasBytes t (base + boundsOffset) (expected.flatMap bytes) ∧
      hasBytes t 0x220000000 contents

/-- A successful check certifies one finite trace from the supplied state.
It does not quantify over other host replies or prove the body of main. -/
theorem soundAt {boundsOffset : Nat} {img : Image} {s t : State} (ok : enterAt boundsOffset img s = some t) :
    TraceAt boundsOffset img s t := by
  simp [enterAt,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨pre,p,six,m,remaining,request,sig,copy,signal,last,finish,bounds,data,done,eq⟩ := ok
  subst last
  have words := matches_loaded _ _ _ pre
  refine ⟨?_,m,sig,run_join six remaining,request,copy,signal,finish,?_,
    checkBytes_sound bounds,checkBytes_sound data⟩
  · cases img with
    | compiler => exact Startup.compiler_entry s words
    | sum => exact Startup.file_sum_entry s words
  · exact of_decide_eq_true done

/-- Existing probes use the original offsets. -/
def enter (img : Image) (s : State) : Option State := enterAt (table img) img s

def Trace (img : Image) (s t : State) : Prop := TraceAt (table img) img s t

theorem sound {img : Image} {s t : State} (ok : enter img s = some t) :
    Trace img s t := soundAt ok

/-- Use the file sum mapping unchanged. Limit the compiler to main through the exit tail.
The addresses are relative to the preferred base, not parsed from a header. -/
def input (b : ByteArray) (img : Image) : State :=
  if let .sum := img then init b else
  let s := init b
  let entry := (offset img).toNat
  let code := fun (a : Nat) =>
    if base+(destination img).toNat ≤ a ∧ a+4 ≤ base+entry+584 ∧ a+4 ≤ base+b.size then
      some (BitVec.ofNat 32 ((List.range 4).foldr
        (fun i v => 256*v + b[a-base+i]!.toNat) 0))
    else none
  {s with pc := BitVec.ofNat 64 (base+entry),code}

/-- Check the four little-endian bytes at the destination in the original file. -/
def mainBytes (img : Image) (b : ByteArray) : Bool :=
  (List.range 4).all fun i =>
    b[(destination img).toNat + i]? == some ((firstWord img).extractLsb' (8*i) 8).toNat.toUInt8

def replayAt (boundsOffset : Nat) (img : Image) (b : ByteArray) : Option State :=
  if mainBytes img b then enterAt boundsOffset img (input b img) else none

/-- The file supplying the first word also supplies the starting state of the trace. -/
theorem replayAt_sound {boundsOffset : Nat} {img : Image} {b : ByteArray} {t : State}
    (ok : replayAt boundsOffset img b = some t) :
    TraceAt boundsOffset img (input b img) t ∧
    ∀ i, i < 4 → b[(destination img).toNat + i]? =
      some ((firstWord img).extractLsb' (8*i) 8).toNat.toUInt8 := by
  unfold replayAt at ok
  split at ok
  · rename_i h
    refine ⟨soundAt ok, ?_⟩
    intro i hi
    exact of_decide_eq_true (by
      simpa using List.all_eq_true.mp h i (List.mem_range.mpr hi))
  · contradiction

def replay (img : Image) (b : ByteArray) : Option State := replayAt (table img) img b

theorem replay_sound {img : Image} {b : ByteArray} {t : State}
    (ok : replay img b = some t) :
    Trace img (input b img) t ∧
    ∀ i, i < 4 → b[(destination img).toNat + i]? =
      some ((firstWord img).extractLsb' (8*i) 8).toNat.toUInt8 := replayAt_sound ok

private theorem suffixRun {s t u : State} {m n : Nat}
    (first : run m s = some t) (allSteps : run (m+n) s = some u) :
    run n t = some u := by
  induction m generalizing s with
  | zero =>
    simp [run] at first
    subst s
    simpa using allSteps
  | succ m ih =>
    rw [Nat.succ_add, run] at allSteps
    rw [run] at first
    cases h : step s with
    | none => simp [h] at first
    | some a =>
      simp [h] at first allSteps
      exact ih first allSteps

private theorem afterCall {s t u : State} {n : Nat} {e : Event} {es : List (Nat × Event)}
    (path : StartupPath ((n,e)::es) s u) (steps : run n s = some t) :
    StartupPath es (respond t e) u := by
  cases path with
  | call whole _ rest =>
    rw [steps] at whole
    cases whole
    exact rest

/-- When both checks succeed on the same bytes, the file sum startup path
continues from exactly the state at main, with eight steps already taken
in the third segment. No replacement of memory, code or registers. -/
theorem from_main {b : ByteArray} {t r : State}
    (atMain : replay .sum b = some t) (path : StartupPath startup (init b) r) :
    StartupPath ((3030, .mapping 2104 0x221000000) :: startup.drop 3) t r := by
  obtain ⟨_, m, sig, mapping, _, signal, _, last, _⟩ := (replay_sound atMain).1
  have p := afterCall path mapping
  have q := afterCall p signal
  cases q with
  | call steps args rest =>
    exact .call (suffixRun (m := 8) (n := 3030) last steps) args rest

end Darwin.EntryPath
