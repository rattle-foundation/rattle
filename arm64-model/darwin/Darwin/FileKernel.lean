-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileReport
import Darwin.FileOperands
import Darwin.ReadWrite

/-! A file sum can agree with XOR on one input. Check the operation on
    the replay path as well as the bytes acknowledged by the writes. -/
namespace Darwin.FileKernel
open A64 Darwin.Stream Darwin.ReadSearch Darwin.Selected Darwin.StartupSearch
open Darwin.FileReport Darwin.Acknowledged Darwin.Selected.Commands

/-- Zero-extend both arguments from u8, move the second byte, add,
    and narrow the result to u16. These are fetched instruction words. -/
def words : List (BitVec 32) :=
  [0xd3401c11,0xd3401c28,0xaa0803e1,0x8b080220,0xd3403c00]

def byte (x : Word) := x.extractLsb' 0 8

/-- The arithmetic works for every pair of byte arguments. The high
    bits of either incoming register are unconstrained. -/
theorem computes (s : State) (code : loaded s.code s.pc words) :
    ∃ t, run 5 s = some t ∧ t.mem = s.mem ∧ t.code = s.code ∧
      (t.regs 0).toNat = (byte (s.regs 0)).toNat + (byte (s.regs 1)).toNat := by
  simp only [words,loaded] at code
  obtain ⟨a,b,c,d,e,_⟩ := code
  have da : decode 0xd3401c11 = some (.ubfm 17 0 0 7) := by decide
  have db : decode 0xd3401c28 = some (.ubfm 8 1 0 7) := by decide
  have dc : decode 0xaa0803e1 = some (.orrReg 1 31 8 0) := by decide
  have dd : decode 0x8b080220 = some (.addReg 0 17 8 0) := by decide
  have de : decode 0xd3403c00 = some (.ubfm 0 0 0 15) := by decide
  let p := exec s (.ubfm 17 0 0 7)
  let q := exec p (.ubfm 8 1 0 7)
  let r := exec q (.orrReg 1 31 8 0)
  let u := exec r (.addReg 0 17 8 0)
  have sum : (u.regs 0).toNat =
      (byte (s.regs 0)).toNat + (byte (s.regs 1)).toNat := by
    change (bitfield false (s.regs 0) 0 7 + (bitfield false (s.regs 1) 0 7 <<< 0)).toNat = _
    simp [Darwin.Exit.low_byte,byte,BitVec.toNat_add,BitVec.toNat_setWidth]
    omega
  rw [run_of_decode 4 a da rfl,run_of_decode (s := p) 3 b db rfl,
      run_of_decode (s := q) 2 c dc rfl,run_of_decode (s := r) 1 d dd rfl,
      run_of_decode (s := u) 0 e de rfl]
  refine ⟨_,rfl,rfl,rfl,?_⟩
  change (bitfield false (u.regs 0) 0 15).toNat = _
  rw [Darwin.ReadWrite.trim _ (by omega),sum]

open Darwin.WriteSearch Darwin.PositiveWrites

/-- The unoptimized FILE-SUM example reaches the two casts 115 steps
    after the buffer handoff. Derive both arguments from the two loads.
    Continue from the computed register, with the original total budget. -/
def afterAdd (image : ByteArray) (lo hi : BitVec 8) : Option State := do
  guard (validate image && (replayEntry image).isSome)
  let s ← bootSelected image
  let u ← transfer (s.regs 1).toNat (pair s (pack lo hi))
  let p ← FileOperands.operands (s.regs 1).toNat u
  guard (prefixMatches p.code p.pc words)
  run 5 p

def follow (image : ByteArray) (lo hi : BitVec 8) : Option Nat := do
  let q ← afterAdd image lo hi
  let n := (q.regs 0).toNat
  let t ← seekBoundary (fun x => callAt x writeTarget) (7136 - 120) q
  guard (checkLine t n && (schedules (lineBytes n).length).all fun plan =>
    (observedDynamic plan t).isSome)
  return n

/-- Same image, read, handoff and first write as the output checker.
    There is no independent register state or predicted sum supplied
    by the user. This establishes value agreement on this path, not
    a dependency of every instruction in the formatter on X0. -/
theorem follow_sound {image : ByteArray} {lo hi : BitVec 8} {n : Nat}
    (ok : follow image lo hi = some n) :
    n = lo.toNat + hi.toNat ∧ report image [lo,hi] = some (stdout n) ∧
    ∃ s u p q t, bootSelected image = some s ∧
      transfer (s.regs 1).toNat (pair s (pack lo hi)) = some u ∧
      FileOperands.operands (s.regs 1).toNat u = some p ∧
      run 115 u = some p ∧ byte (p.regs 0) = lo ∧ byte (p.regs 1) = hi ∧
      loaded p.code p.pc words ∧ run 5 p = some q ∧ (q.regs 0).toNat = n ∧
      (∃ k < 7016, run k q = some t) ∧ readToWrite s (pack lo hi) = some t ∧
      checkLine t n = true := by
  simp [follow,afterAdd,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨q,⟨⟨valid,entry⟩,s,boot,u,hand,p,operands,matched,steps⟩,t,seek,
    ⟨line,all⟩,rfl⟩ := ok
  obtain ⟨before,x,y⟩ := FileOperands.from_read boot hand operands
  have low (v : BitVec 8) : byte (v.zeroExtend 64) = v := by
    unfold byte
    rw [BitVec.extractLsb'_setWidth_of_le (by decide)]
    simp
  have left : byte (p.regs 0) = lo := by rw [x,low]
  have right : byte (p.regs 1) = hi := by rw [y,low]
  have code := matches_loaded _ _ _ matched
  obtain ⟨r,runOK,_,_,value⟩ := computes p code
  have eq := Option.some.inj (runOK.symm.trans steps)
  subst r
  rw [left,right] at value
  obtain ⟨k,lt,tail,missing,hit⟩ := Darwin.StartupSearch.seek_sound _ _ _ _ seek
  have write : readToWrite s (pack lo hi) = some t := by
    have bound : 115 + 5 + k < 7136 := by omega
    have path := run_join (run_join before steps) tail
    have found := seek_complete (ok := fun x => callAt x writeTarget) bound path missing hit
    simp [readToWrite,hand,found]
  have check : Commands.checked image (pack lo hi) = true := by
    simp [Commands.checked,verify,combinedValue,checkValue,valid,Option.isSome_iff_ne_none,entry,boot,write,
      sum,← value,line]
    exact all
  exact ⟨value,report_iff.mpr ⟨lo,hi,rfl,check,congrArg stdout value⟩,
    s,u,p,q,t,boot,hand,operands,before,left,right,code,steps,rfl,⟨k,lt,tail⟩,write,line⟩

end Darwin.FileKernel
