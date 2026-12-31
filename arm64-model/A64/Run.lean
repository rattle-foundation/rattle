-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
module

public import A64.Exec
public import A64.State

public section

namespace A64

/-! Multi-step execution, loaded instruction words, and the function-return relation. -/

/-- A finite budget. -/
def run : Nat → State → Option State
  | 0, s => some s
  | n+1, s => step s >>= run n

/-- Take one step from the fetched word when decoding succeeds and the
stack check allows the instruction. No platform ABI is required. -/
theorem run_of_decode {s : State} {w : BitVec 32} {i : Instr} (n : Nat)
    (hw : s.code s.pc.toNat = some w) (hi : decode w = some i)
    (ok : spFault s i = false) :
    run (n+1) s = run n (exec s i) := by
  rw [run, step_of_decode hw hi ok]
  rfl

/-- Concatenate successful runs at the exact intermediate state. -/
theorem run_join {s t u : State} {m n : Nat}
    (first : run m s = some t) (second : run n t = some u) :
    run (m + n) s = some u := by
  induction m generalizing s with
  | zero =>
    simp [run] at first
    subst s
    simpa using second
  | succ k ih =>
    rw [Nat.succ_add,run]
    rw [run] at first
    cases h : step s with
    | none => simp [h] at first
    | some a =>
      simp [h] at first
      exact ih first

def loaded (code : Nat → Option (BitVec 32)) : Word → List (BitVec 32) → Prop
  | _, [] => True
  | pc, w :: ws => code pc.toNat = some w ∧ loaded code (pc + 4) ws

/-- The caller can observe every register, the flags, and all memory
outside the space used by the callee. -/
structure Returns (s t : State) (result : Word) (space : Nat) : Prop where
  value : t.regs 0 = result
  other : ∀ i, i ≠ 0 → t.regs i = s.regs i
  pc : t.pc = s.regs 30
  sp : t.sp = s.sp
  flags : t.flags = s.flags
  code : t.code = s.code
  mem : ∀ a : Nat, a < s.sp.toNat - space ∨ s.sp.toNat ≤ a → t.mem a = s.mem a

end A64

end -- public section
