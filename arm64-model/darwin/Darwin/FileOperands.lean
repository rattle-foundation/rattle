-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileReport

/-! The unoptimized file example loads both bytes into X9, saving the
    first in X24 across calls. Check the actual instructions in the gap.
    No callee-save rule is assumed. -/
namespace Darwin.FileOperands
open A64 Darwin.Stream Darwin.ReadSearch Darwin.FileReport
open Darwin.Selected Darwin.StartupSearch Darwin.Call Darwin.Write

/-- Conservative even for pair instructions without writeback.
    Reject any unhandled instruction in a protected interval. -/
def keeps (r : Fin 32) : Instr → Bool
  | .orrReg d .. | .addImm d .. | .subImm d .. | .movZ d .. | .movK d ..
  | .subsReg d .. | .subReg d .. | .addReg d .. | .ldr d .. | .ldur _ d .. => r != d
  | .ldp d e a .. => r != d && r != e && r != a
  | .stp _ _ a .. => r != a
  | .bl .. => r != 30
  | .str .. | .stur .. | .bCond .. | .ret .. => true
  | _ => false

private theorem other (s : State) (r d : Fin 32) (v : Word) (ne : r ≠ d) :
    (writeReg s d v).regs r = s.regs r := by
  unfold writeReg
  split <;> simp [ne]

private theorem otherSP (s : State) (r d : Fin 32) (v : Word) (ne : r ≠ d) :
    (writeRegSP s d v).regs r = s.regs r := by
  unfold writeRegSP
  split
  · rfl
  · exact other _ _ _ _ ne

theorem keeps_sound {r : Fin 32} {i : Instr} (s : State) (h : keeps r i = true) :
    (exec s i).regs r = s.regs r := by
  cases i <;> simp only [keeps,Bool.and_eq_true,bne_iff_ne,Bool.false_eq_true] at h <;>
    try contradiction
  all_goals simp only [exec]
  case ldp =>
    split
    · rw [other _ _ _ _ h.1.2,other _ _ _ _ h.1.1]; rfl
    · rw [otherSP _ _ _ _ h.2,other _ _ _ _ h.1.2,other _ _ _ _ h.1.1]; rfl
  case stp =>
    split
    · rfl
    · rw [otherSP _ _ _ _ h] <;> rfl
  all_goals first | rfl | (rw [other _ _ _ _ h] <;> rfl) | (rw [otherSP _ _ _ _ h] <;> rfl) | (split <;> rfl)

/-- Follow actual control flow, keeping both file bytes and the named registers. -/
def carry (buf : Nat) (x y : Fin 32) : Nat → State → Option State
  | 0, s => some s
  | n+1, s => do
    let w ← s.code s.pc.toNat
    let i ← decode w
    guard (checked buf 2 s && keeps x i && keeps y i)
    let u ← step s
    carry buf x y n u

theorem carry_sound {buf n : Nat} {x y : Fin 32} {s t : State}
    (ok : carry buf x y n s = some t) :
    run n s = some t ∧ t.regs x = s.regs x ∧ t.regs y = s.regs y ∧
      ∀ j < 2, t.mem (buf+j) = s.mem (buf+j) := by
  induction n generalizing s with
  | zero =>
    simp [carry] at ok
    subst t
    exact ⟨rfl,rfl,rfl,fun _ _ => rfl⟩
  | succ n ih =>
    simp [carry,guard,Option.bind_eq_some_iff] at ok
    obtain ⟨w,fetch,i,dec,⟨safe,hx,hy⟩,u,st,more⟩ := ok
    have eq : exec s i = u := by
      simp [step,fetch,dec] at st
      exact st.2
    subst u
    have one : scan buf 2 1 s = some (exec s i) := by simp [scan,safe,st]
    obtain ⟨runs,left,right,mem⟩ := ih more
    exact ⟨by simp [run,st,runs],left.trans (keeps_sound s hx),
      right.trans (keeps_sound s hy),fun j hj => (mem j hj).trans ((scan_sound _ _ _ _ _ one).2 j hj)⟩

def expect (i : Instr) (s : State) : Option State := do
  guard ((s.code s.pc.toNat >>= decode) == some i)
  step s

theorem expect_sound {s t : State} {i : Instr} (ok : expect i s = some t) :
    run 1 s = some t ∧ t = exec s i := by
  simp [expect,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨w,fetch,dec⟩,st⟩ := ok
  refine ⟨by simp [run,st],?_⟩
  simp [step,fetch,dec] at st
  exact st.2.symm

/-- LDRB W9,[X0]. The value follows from mapped memory and the ISA. -/
def fetch9 (addr : Nat) (s : State) : Option State := do
  guard ((s.regs 0).toNat == addr)
  expect (.ldrPart 0 9 0 0) s

theorem fetch9_sound {addr : Nat} {s t : State} {v : BitVec 8}
    (ok : fetch9 addr s = some t) (atAddr : s.mem addr = some v) :
    run 1 s = some t ∧ t.regs 9 = v.zeroExtend 64 ∧
      t.regs 24 = s.regs 24 ∧ t.mem = s.mem := by
  simp [fetch9,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨addrOK,hit⟩ := ok
  obtain ⟨one,rfl⟩ := expect_sound hit
  refine ⟨one,?_,rfl,rfl⟩
  change load s 0 (s.regs 0 + 0) = _
  simp only [show ∀ w : Word, w + 0 = w from by intro w; simp]
  change BitVec.ofNat 64 (0 + (readByte s (s.regs 0 + 0)).toNat) = _
  simp [readByte,addrOK,atAddr] <;> rfl

/-- Fetch both bytes from the original buffer. The two calls in the
    59-step interval may write the stack but must leave X24 and the
    two bytes alone. The last seven steps enter the arithmetic callee. -/
def operands (buf : Nat) (s : State) : Option State := do
  let a ← scan buf 2 43 s
  let b ← fetch9 buf a
  let c ← expect (.orrReg 24 31 9 0) b
  let d ← carry buf 24 24 59 c
  let e ← fetch9 (buf+1) d
  let f ← expect (.orrReg 17 31 9 0) e
  let g ← expect (.orrReg 0 31 24 0) f
  let h ← expect (.orrReg 1 31 9 0) g
  carry buf 0 1 7 h

theorem operands_sound {buf : Nat} {s p : State} {lo hi : BitVec 8}
    (ok : operands buf s = some p)
    (first : s.mem buf = some lo) (second : s.mem (buf+1) = some hi) :
    run 115 s = some p ∧ p.regs 0 = lo.zeroExtend 64 ∧ p.regs 1 = hi.zeroExtend 64 := by
  simp [operands,Option.bind_eq_some_iff] at ok
  obtain ⟨a,sa,b,ab,c,bc,d,cd,e,de,f,ef,g,fg,h,gh,hp⟩ := ok
  obtain ⟨r1,m1⟩ := scan_sound _ _ _ _ _ sa
  obtain ⟨r2,x,_,m2⟩ := fetch9_sound ab ((m1 0 (by decide)).trans first)
  obtain ⟨r3,save⟩ := expect_sound bc
  have saved : c.regs 24 = b.regs 9 := by
    rw [save]
    change (0 : Word) ||| (b.regs 9 <<< 0) = _
    simp
  have m3 : c.mem = b.mem := by rw [save]; rfl
  obtain ⟨r4,safe,_,m4⟩ := carry_sound cd
  have live : d.mem (buf+1) = some hi := by
    rw [m4 1 (by decide),m3,m2,m1 1 (by decide),second]
  obtain ⟨r5,y,still,_⟩ := fetch9_sound de live
  obtain ⟨r6,stash⟩ := expect_sound ef
  obtain ⟨r7,left⟩ := expect_sound fg
  obtain ⟨r8,right⟩ := expect_sound gh
  obtain ⟨r9,keep0,keep1,_⟩ := carry_sound hp
  refine ⟨run_join (run_join (run_join (run_join r1 r2) (run_join r3 r4))
    (run_join (run_join r5 r6) (run_join r7 r8))) r9,?_,?_⟩
  · rw [keep0,right,left,stash]
    change (0 : Word) ||| (e.regs 24 <<< 0) = _
    simp [still,safe,saved,x]
  · rw [keep1,right,left,stash]
    change (0 : Word) ||| (e.regs 9 <<< 0) = _
    simp [y]

/-- Tie the operand proof to the very same read and transfer used by
    the output checker. The read contract supplies two mapped bytes. -/
theorem from_read {image : ByteArray} {s u p : State} {lo hi : BitVec 8}
    (boot : bootSelected image = some s)
    (hand : transfer (s.regs 1).toNat (pair s (pack lo hi)) = some u)
    (op : operands (s.regs 1).toNat u = some p) :
    run 115 u = some p ∧ p.regs 0 = lo.zeroExtend 64 ∧ p.regs 1 = hi.zeroExtend 64 := by
  simp [bootSelected,guard,Option.bind_eq_some_iff] at boot
  have ready := reaches_read (Darwin.StartupSearch.drive_sound _ _ _ _ boot.2)
  simp [atReadRequest] at ready
  have rd := pair_return s (pack lo hi) ready.1.2 (read_ready s ready.1.2 ready.2)
  rw [(bytes lo hi).1,(bytes lo hi).2] at rd
  obtain ⟨_,_,_,bs,eq,_,data⟩ := read_success rd.toCallContract
  simp at eq
  subst bs
  obtain ⟨_,_,_,_,_,_,_,_,kept⟩ := transfer_sound hand
  exact operands_sound op ((kept 0 (by decide)).trans (data 0 (by simp)))
    ((kept 1 (by decide)).trans (data 1 (by simp)))

end Darwin.FileOperands
