-- SPDX-License-Identifier: Apache-2.0
import A64Test.Memory
import A64Test.Functions

/-! Correctness of the small function generator, through fetch and decode.
The code can start anywhere. Only the bytes below the entry SP that are
needed by the frames may change. The model has no faults or stack limit, with one
exception: a load or store through SP stops when SP is not a multiple of 16
(`spFault`), so the theorem says that SP is a multiple of 16 at the entry. -/

namespace A64Test.Functions
open A64

private theorem loadedOfIndex (code : Nat → Option (BitVec 32)) (pc : Nat)
    (words : List (BitVec 32)) (fits : pc + 4 * words.length ≤ 2^64)
    (get : ∀ i, i < words.length → code (pc + 4*i) = words[i]?) :
    loaded code (BitVec.ofNat 64 pc) words := by
  induction words generalizing pc with
  | nil => exact True.intro
  | cons w ws ih =>
    simp only [List.length_cons] at fits get
    constructor
    · rw [BitVec.toNat_ofNat, Nat.mod_eq_of_lt (by omega)]
      simpa using get 0 (by omega)
    · have shift : BitVec.ofNat 64 pc + 4 = BitVec.ofNat 64 (pc+4) := by
        rw [BitVec.ofNat_add]; rfl
      rw [shift]
      apply ih _ (by omega)
      intro i hi
      rw [show pc + 4 + 4*i = pc + 4*(i+1) by omega, get (i+1) (by omega)]
      rfl

/-- The array used by the hardware comparison meets the theorem's load
hypothesis at every aligned base where the code fits. -/
theorem loadedImage (pc : Nat) (words : Array (BitVec 32)) (aligned : pc % 4 = 0)
    (fits : pc + 4 * words.size ≤ 2^64) :
    loaded (imageAt pc words) (BitVec.ofNat 64 pc) words.toList := by
  apply loadedOfIndex _ _ _ (by simpa using fits)
  intro i _
  have ok : (pc + 4*i) % 4 = 0 := by omega
  simp [imageAt, ok, show ¬pc + 4*i < pc by omega]

private theorem fetch {s : State} {i : Instr} (word : s.code s.pc.toNat = some (encode i))
    (roundtrip : decode (encode i) = some i) (sp : spFault s i = false) (n : Nat) :
    run (n+1) s = run n (exec s i) := by
  simp [run, step, word, roundtrip, sp]

private theorem appendRun (n m : Nat) (s : State) :
    run (n+m) s = run n s >>= run m := by
  induction n generalizing s with
  | zero => simp [run]
  | succ n ih =>
    rw [Nat.succ_add, run, run]
    cases step s <;> simp [ih]

private theorem saved (s : State) (a : Word) (x y : Word) :
    let t := writeMem (writeMem s a x) (a + 8) y
    readMem t a = x ∧ readMem t (a + 8) = y := by
  dsimp
  have eight : (8#64).toNat = 8 := rfl
  rw [readMem_writeMem_apart, readMem_writeMem, readMem_writeMem]
  · exact ⟨rfl, rfl⟩
  · simp only [BitVec.toNat_sub, BitVec.toNat_add]; omega
  · simp only [BitVec.toNat_sub, BitVec.toNat_add]; omega

private theorem unchanged (s : State) (b v : Word) (a : Nat)
    (bound : b.toNat + 8 ≤ 2 ^ 64) (out : a < b.toNat ∨ b.toNat + 8 ≤ a) :
    (writeMem s b v).mem a = s.mem a := by
  simp only [writeMem, BitVec.toNat_sub, BitVec.toNat_ofNat]
  split <;> first | rfl | omega

private theorem restoreRead {s t : State} {v : Word} {n : Nat}
    (h : Returns s t v n) (a : Word) (lo : s.sp.toNat ≤ a.toNat)
    (hi : a.toNat + 8 ≤ 2 ^ 64) : readMem t a = readMem s a := by
  have eq (k : Word) (hk : k.toNat < 8) : readByte t (a+k) = readByte s (a+k) := by
    rw [readByte, readByte, h.mem _ (.inr (by simp only [BitVec.toNat_add]; omega))]
  have eq0 : readByte t a = readByte s a := by rw [readByte, readByte, h.mem _ (.inr lo)]
  rw [readMem, readMem, eq 7 (by decide), eq 6 (by decide), eq 5 (by decide),
      eq 4 (by decide), eq 3 (by decide), eq 2 (by decide), eq 1 (by decide), eq0]

private def enter (s : State) : State :=
  let a := s.sp - 16
  { s with sp := a, pc := s.pc + 24
           regs := fun i => if i = 30 then s.pc + 12 else if i = 29 then a else s.regs i
           mem := (writeMem (writeMem s a (s.regs 29)) (a+8) (s.regs 30)).mem }

private def leave (t : State) : State :=
  { t with sp := t.sp + 16, pc := readMem t (t.sp + 8)
           regs := fun i => if i = 30 then readMem t (t.sp + 8)
                            else if i = 29 then readMem t t.sp
                            else if i = 0 then t.regs 0 + t.regs 1 else t.regs i }

private theorem frame (s t : State) (v : Word) (n : Nat)
    (space : n + 16 ≤ s.sp.toNat) (sub : Returns (enter s) t v n) :
    Returns s (leave t) (v + s.regs 1) (n+16) := by
  let a := s.sp - 16
  have ha : a.toNat + 16 = s.sp.toNat := by
    simp only [a, BitVec.toNat_sub, show (16 : Word).toNat = 16 from rfl]; omega
  have hb : (a+8).toNat = a.toNat + 8 := by
    simp only [BitVec.toNat_add, show (8 : Word).toNat = 8 from rfl]; omega
  have hsp : (enter s).sp = a := rfl
  have st := saved s a (s.regs 29) (s.regs 30)
  have p : readMem t t.sp = s.regs 29 := by
    rw [sub.sp, hsp, restoreRead sub a (by rw [hsp]; omega) (by omega)]
    exact st.1
  have q : readMem t (t.sp+8) = s.regs 30 := by
    rw [sub.sp, hsp, restoreRead sub (a+8) (by rw [hsp]; omega) (by omega)]
    exact st.2
  have value : (leave t).regs 0 = v + s.regs 1 := by
    change t.regs 0 + t.regs 1 = _
    rw [sub.value, sub.other 1 (by decide)]; rfl
  refine ⟨value, ?_, q, ?_, sub.flags, sub.code, ?_⟩
  · intro i hi
    simp only [leave, p, q, sub.other i hi, enter, if_neg hi]
    split <;> subst_vars <;> first | rfl | split <;> subst_vars <;> rfl
  · change t.sp + 16 = s.sp
    rw [sub.sp, hsp, BitVec.sub_add_cancel]
  · intro i hi
    rw [show (leave t).mem = t.mem from rfl, sub.mem i (by rw [hsp]; omega)]
    change (writeMem (writeMem s a _) (a+8) _).mem i = _
    rw [unchanged _ (a+8) _ i (by omega) (by omega),
        unchanged _ a _ i (by omega) (by omega)]

private theorem push (s : State) :
    exec (exec (exec s (.stp 29 30 31 3 126)) (.addImm 29 31 0)) (.bl 4) = enter s := by
  have sub16 : s.sp + pairOffset 126 = s.sp - 16 := by
    rw [show pairOffset 126 = -16 from by decide, BitVec.sub_eq_add_neg]
  have jump : branchTarget (s.pc + 4 + 4) 4 = s.pc + 24 := by
    change s.pc + 4 + 4 + 16 = _
    rw [BitVec.add_assoc, BitVec.add_assoc]
    rfl
  simp only [exec, nextPc, readReg, readRegSP, writeRegSP, writeReg,
    show ((31 : Fin 32).val == 31) = true from rfl,
    show ((29 : Fin 32).val == 31) = false from rfl,
    show ((30 : Fin 32).val == 31) = false from rfl,
    show ((3 : Fin 4).val == 1) = false from rfl,
    show ((3 : Fin 4).val == 2) = false from rfl,
    Bool.false_eq_true, if_false, if_true, sub16,
    show BitVec.ofNat 64 4 = 4 from rfl, show BitVec.ofNat 64 0 = 0 from rfl,
    writeMem, show ∀ x : Word, x + 0 = x from fun x => BitVec.add_zero x, jump, enter]
  simp only [BitVec.add_assoc]
  rfl

private theorem pop (s : State) :
    exec (exec (exec s (.addReg 0 0 1 0)) (.ldp 29 30 31 1 2)) (.ret 30) = leave s := by
  simp only [exec, BitVec.shiftLeft_zero]
  rfl

private def advance (s : State) (v : Word) : State :=
  { s with pc := s.pc + 4, regs := fun i => if i = 0 then v else s.regs i }

private theorem arithmetic (s : State) (op : Op) (h : op ≠ .call) :
    ∃ i, lower op = [i] ∧ decode (encode i) = some i ∧ spFault s i = false ∧
      exec s i = advance s (applyOp (s.regs 0) (s.regs 1) op) := by
  cases op <;> first | contradiction | refine ⟨_, rfl, by decide, rfl, ?_⟩
  all_goals first | rfl | (simp only [exec, BitVec.shiftLeft_zero]; rfl)

/-- The precise machine words, fetched from any base, compute the source
result and preserve the caller's state for any nesting that fits the stack. -/
theorem correct (ops : List Op) (s : State)
    (image : loaded s.code s.pc (emit ops)) (space : stackBytes ops ≤ s.sp.toNat)
    (aligned : s.sp.toNat % 16 = 0) :
    ∃ t, run (emit ops).length s = some t ∧
      Returns s t (eval ops (s.regs 0) (s.regs 1)) (stackBytes ops) := by
  induction ops generalizing s with
  | nil =>
    change loaded _ _ [encode (.ret 30)] at image
    change ∃ t, run (0+1) s = some t ∧ _
    rw [fetch image.1 (by decide) rfl]
    exact ⟨_, rfl, rfl, fun _ _ => rfl, rfl, rfl, rfl, rfl, fun _ _ => rfl⟩
  | cons op ops ih =>
    by_cases call : op = .call
    · subst op
      have size : stackBytes (.call :: ops) = stackBytes ops + 16 := by
        simp [stackBytes, Nat.mul_add]
      rw [size] at space ⊢
      have layout : emit (.call :: ops) =
          encode (.stp 29 30 31 3 126) :: encode (.addImm 29 31 0) ::
          encode (.bl 4) :: encode (.addReg 0 0 1 0) ::
          encode (.ldp 29 30 31 1 2) :: encode (.ret 30) :: emit ops := by
        simp [emit, lower]
      rw [layout] at image ⊢
      simp only [loaded] at image
      obtain ⟨h0, h1, h2, h3, h4, h5, rest⟩ := image
      have pc (a b : Word) : s.pc + a + b = s.pc + (a+b) := BitVec.add_assoc _ _ _
      simp only [pc] at h2 h3 h4 h5 rest
      have alignedEnter : (enter s).sp.toNat % 16 = 0 := by
        change (s.sp - 16).toNat % 16 = 0
        simp only [BitVec.toNat_sub, show (16 : Word).toNat = 16 from rfl]; omega
      obtain ⟨t, ht, result⟩ := ih (enter s) rest (by
        change stackBytes ops ≤ (s.sp - 16).toNat
        simp only [BitVec.toNat_sub, show (16 : Word).toNat = 16 from rfl]; omega) alignedEnter
      simp only [eval, if_true]
      refine ⟨leave t, ?_, frame s t _ _ space result⟩
      simp only [List.length_cons]
      rw [fetch h0 (by decide) (by simp [spFault, baseOf, aligned])]
      rw [fetch (i := .addImm 29 31 0) (word := by exact h1) (by decide) rfl]
      rw [fetch (i := .bl 4) (word := by
        change s.code (s.pc + 4 + 4).toNat = _
        rw [pc]; exact h2) (by decide) rfl, push]
      rw [appendRun (emit ops).length 3, ht]
      change run 3 t = _
      have back : t.pc = s.pc + 12 := result.pc
      have same : t.code = s.code := result.code
      have alignedT : t.sp.toNat % 16 = 0 := by rw [result.sp]; exact alignedEnter
      rw [fetch (i := .addReg 0 0 1 0) (word := by rw [same, back]; exact h3) (by decide) rfl]
      rw [fetch (i := .ldp 29 30 31 1 2) (word := by
        change t.code (t.pc + 4).toNat = _
        rw [same, back, pc]; exact h4) (by decide)
        (by have same_sp : (exec t (.addReg 0 0 1 0)).sp = t.sp := rfl
            simp [spFault, baseOf, same_sp, alignedT])]
      rw [fetch (i := .ret 30) (word := by
        change t.code (t.pc + 4 + 4).toNat = _
        rw [same, back, pc, pc]; exact h5) (by decide) rfl, pop]
      rfl
    · obtain ⟨i, hi, dec, nofault, sem⟩ := arithmetic s op call
      have layout : emit (op :: ops) = encode i :: emit ops := by simp [emit, hi]
      have size : stackBytes (op :: ops) = stackBytes ops := by simp [stackBytes, call]
      rw [size] at space ⊢
      rw [layout] at image ⊢
      rw [List.length_cons, fetch image.1 dec nofault, sem]
      obtain ⟨t, ht, result⟩ := ih (advance s (applyOp (s.regs 0) (s.regs 1) op)) image.2 space aligned
      simp only [eval, if_neg call]
      refine ⟨t, ht, result.value, ?_, result.pc, result.sp, result.flags, result.code, result.mem⟩
      intro j hj
      rw [result.other j hj]
      simp [advance, hj]

end A64Test.Functions
