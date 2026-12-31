-- SPDX-License-Identifier: Apache-2.0
import A64
open A64
set_option maxRecDepth 4096
namespace Darwin.Startup
def words (low high : BitVec 32) : List (BitVec 32) := [0x1000001b,low,high,0xcb09037b,0xaa0103f3,0xaa0203f4]
/-- Given the loaded prefix, X19 and X20 receive X1 and X2, and X27
receives the entry PC minus the offset. The entry ABI gives the two
inputs their meaning as argv and envp. Calling X27 the image base
also requires the loader to place the entry at that offset. -/
def Result (s : State) (offset : Word) : Prop :=
    ∃ t, run 6 s = some t ∧ t.regs 27 = s.pc - offset ∧
      t.regs 19 = s.regs 1 ∧ t.regs 20 = s.regs 2 ∧
      t.regs 18 = s.regs 18 ∧ t.sp = s.sp ∧ t.mem = s.mem ∧
      t.code = s.code ∧ t.pc = s.pc + 24

theorem startup_prefix (s : State) (low high : BitVec 32) (lo hi : Nat) (offset : Word)
    (h : loaded s.code s.pc (words low high))
    (db : decode low = some (.movZ 9 lo 0))
    (dc : decode high = some (.movK 9 hi 1))
    (imm : ((BitVec.ofNat 64 (lo &&& 0xffff) <<< 0) &&& ~~~(0xffff#64 <<< 16)) |||
      (BitVec.ofNat 64 (hi &&& 0xffff) <<< 16) = offset) : Result s offset := by
  unfold Result
  simp only [words, loaded] at h
  obtain ⟨ha,hb,hc,hd,he,hf,_⟩ := h
  have da : decode 0x1000001b#32 = some (.adr 27 0) := by decide
  have dd : decode 0xcb09037b#32 = some (.subReg 27 27 9 0) := by decide
  have de : decode 0xaa0103f3#32 = some (.orrReg 19 31 1 0) := by decide
  have df : decode 0xaa0203f4#32 = some (.orrReg 20 31 2 0) := by decide
  let a := exec s (.adr 27 0)
  let b := exec a (.movZ 9 lo 0)
  let c := exec b (.movK 9 hi 1)
  let d := exec c (.subReg 27 27 9 0)
  let e := exec d (.orrReg 19 31 1 0)
  rw [run_of_decode 5 ha da rfl, run_of_decode (s := a) 4 hb db rfl,
    run_of_decode (s := b) 3 hc dc rfl, run_of_decode (s := c) 2 hd dd rfl,
    run_of_decode (s := d) 1 he de rfl, run_of_decode (s := e) 0 hf df rfl]
  refine ⟨exec e (.orrReg 20 31 2 0), rfl, ?_, ?_, ?_, rfl, rfl, rfl, rfl, ?_⟩
  · change s.pc + signedImm 21 0 - _ = _
    rw [show signedImm 21 0 = 0#64 by decide]
    have val : readReg c 9 = offset := imm
    rw [val]
    simp
  · change (0#64 ||| (s.regs 1 <<< 0)) = _
    simp
  · change (0#64 ||| (s.regs 2 <<< 0)) = _
    simp
  · change s.pc + 4 + 4 + 4 + 4 + 4 + 4 = _
    simp [BitVec.add_assoc]

theorem compiler_entry (s : State)
    (h : loaded s.code s.pc (words 0xd2800b89 0xf2a00129)) : Result s 0x9005c :=
  startup_prefix s _ _ 0x5c 9 _ h (by decide) (by decide) (by decide)

theorem file_sum_entry (s : State)
    (h : loaded s.code s.pc (words 0xd2986289 0xf2a00009)) : Result s 0xc314 :=
  startup_prefix s _ _ 0xc314 0 _ h (by decide) (by decide) (by decide)

end Darwin.Startup
