-- SPDX-License-Identifier: Apache-2.0
import Darwin.Interrupted
import Darwin.Write.Wide

open A64 Darwin.Call
namespace Darwin.Write.Wide

/-- The extra 1024 in the wide stub lowers the largest safe errno. -/
theorem error_band_iff {e : Nat} (fits : e < 2^31) :
    (-4095 ≤ (-linuxResult e).toInt ∧ (-linuxResult e).toInt ≤ -1) ↔
    1 ≤ e ∧ e ≤ 3071 := by
  by_cases small : e ≤ 107
  · have low : ∀ k : Fin 108,
        (-4095 ≤ (-linuxResult k.val).toInt ∧ (-linuxResult k.val).toInt ≤ -1) ↔
        1 ≤ k.val ∧ k.val ≤ 3071 := by decide +kernel
    exact low ⟨e,by omega⟩
  rw [linuxResult,if_pos (by omega),BitVec.toInt_eq_toNat_cond,BitVec.toNat_neg,
    BitVec.toNat_add,BitVec.toNat_ofNat,show (1024 : Word).toNat = 1024 by rfl]
  simp only [Nat.reducePow]
  split <;> omega

example : (-linuxResult 0).toInt = 0 := by decide
example : (-linuxResult 107).toInt = -1131 := by decide
example : (-linuxResult 108).toInt = -1132 := by decide
example : (-linuxResult 3071).toInt = -4095 := by decide
example : (-linuxResult 3072).toInt = -4096 := by decide

/-- Equality is with the state after the accessor returns. Earlier calls have their own effects. -/
theorem tail_preserves {w y : State} {e : Nat} {addr : Word}
    (text : Tail w) (ptr : w.regs 0 = addr) (cell : readU32 w addr = BitVec.ofNat 32 e)
    (fit : addr.toNat + 4 ≤ 2^64) (small : e < 2^31)
    (align : w.sp.toNat % 16 = 0)
    (path : run (if 107 < e then 7 else 12) w = some y) :
    y.mem = w.mem ∧ y.code = w.code := by
  obtain ⟨v,rv,vp,_,vm,vs,vc⟩ := translate text ptr cell fit small
  have l : loaded v.code v.pc returnWords := by rw [vc,vp]; exact text.leave
  rw [show (if 107 < e then 7 else 12) = (if 107 < e then 5 else 10)+2 by split <;> rfl,
    follow rv 2] at path
  obtain ⟨z,rz,_,_,_,_,_,mem,code⟩ := restore_preserving l (by rw [vs]; exact align)
  cases Option.some.inj (rz.symm.trans path)
  exact ⟨mem.trans vm,code.trans vc⟩

/-- The errno seen by the retry test must be EINTR in both directions. -/
theorem eintr_iff {e : Nat} (fits : e < 2^31) : -linuxResult e = -4 ↔ e = 4 := by
  by_cases small : e ≤ 107
  · have low : ∀ i : Fin 108, -linuxResult i.val = -4 ↔ i.val = 4 := by decide +kernel
    exact low ⟨e,by omega⟩
  rw [linuxResult,if_pos (by omega)]
  have neq : -(BitVec.ofNat 64 e + 1024) ≠ (-4 : Word) := by
    intro eq
    have n := congrArg BitVec.toNat eq
    rw [BitVec.toNat_neg,BitVec.toNat_add,BitVec.toNat_ofNat,
      show (1024 : Word).toNat = 1024 by rfl,show (-4 : Word).toNat = 2^64-4 by rfl] at n
    omega
  exact iff_of_false neq (by omega)

private def fetches (code : Nat → Option (BitVec 32)) : Word → List (BitVec 32) → Bool
  | _, [] => true
  | pc, op :: rest => code pc.toNat == some op && fetches code (pc+4) rest

private theorem fetches_ok {code : Nat → Option (BitVec 32)} {pc : Word} {xs : List (BitVec 32)}
    (ok : fetches code pc xs = true) : loaded code pc xs := by
  induction xs generalizing pc with
  | nil => trivial
  | cons x xs ih =>
    simp only [fetches,Bool.and_eq_true,beq_iff_eq] at ok
    exact ⟨ok.1,ih ok.2⟩

/-- Check a model state immediately after the accessor. Require both memory views,
    including the entire table, even for an entry that this execution never reads.
    Missing cell or frame bytes must not pass by reading as zero. -/
def checkReturn (w : State) (e : Nat) : Bool :=
  decide (w.pc.toNat + 268 ≤ 2^64 ∧ w.pc.toNat % 4 = 0 ∧
    w.sp.toNat % 16 = 0 ∧ w.sp.toNat + 16 < 2^64 ∧ (w.regs 0).toNat + 4 ≤ 2^64 ∧ e < 2^31) &&
  fetches w.code w.pc (pack tailBytes) &&
  (List.range 216).all (fun i => w.mem (w.pc.toNat + (20+i)) == tailBytes[20+i]?) &&
  (List.range 16).all (fun i => (w.mem (w.sp.toNat+i)).isSome) &&
  (List.range 4).all (fun i => (w.mem ((w.regs 0).toNat+i)).isSome) &&
  readU32 w (w.regs 0) == BitVec.ofNat 32 e

theorem checkReturn_sound {w : State} {e : Nat} (pass : checkReturn w e = true) :
    ∃ y, run (if 107 < e then 7 else 12) w = some y ∧
      y.pc = readMem w (w.sp+8) ∧ y.sp = w.sp + 16 ∧
      y.regs 29 = readMem w w.sp ∧ y.regs 30 = readMem w (w.sp+8) ∧
      y.mem = w.mem ∧ y.code = w.code ∧ y.regs 0 = -linuxResult e ∧
      ((-4095 ≤ (y.regs 0).toInt ∧ (y.regs 0).toInt ≤ -1) ↔ 1 ≤ e ∧ e ≤ 3071) ∧
      (y.regs 0 = -4 ↔ e = 4) := by
  simp only [checkReturn,Bool.and_eq_true,decide_eq_true_eq,List.all_eq_true,List.mem_range,beq_iff_eq] at pass
  obtain ⟨⟨⟨⟨⟨⟨room,_,align,_,fit,small⟩,fetch⟩,table⟩,_⟩,_⟩,cell⟩ := pass
  let s := { w with sp := w.sp + 16, regs := fun i => if i = 29 then readMem w w.sp else readMem w (w.sp+8) }
  have mem (i : Nat) (lo : 20 ≤ i) (hi : i < 236) : w.mem (w.pc.toNat + i) = tailBytes[i]? := by
    have h := table (i-20) (by omega)
    rwa [Nat.add_sub_of_le lo] at h
  obtain ⟨y,path,pc,sp,fp,lr,result⟩ :=
    file_sum_return (s := s) (fetches_ok fetch) room mem rfl cell fit small align
      (by simp [s,BitVec.add_sub_cancel]) rfl rfl
  obtain ⟨memory,code⟩ := tail_preserves (instructions (fetches_ok fetch)) rfl cell fit small align path
  exact ⟨y,path,pc,sp,fp,lr,memory,code,result,
    by rw [result]; exact error_band_iff small,by rw [result]; exact eintr_iff small⟩

end Darwin.Write.Wide

open Darwin.Stream Darwin.StartupSearch
namespace Darwin.Interrupted

/-- A successful run never crosses an absent instruction. Its steps can be
    charged against the original boundary search without skipping an event. -/
private theorem seek_after {s y : State} {n : Nat} (path : run n s = some y)
    (accept : State → Bool) (fuel : Nat) :
    seekBoundary accept (fuel+n) s = seekBoundary accept fuel y := by
  induction n generalizing s with
  | zero =>
    simp only [run,Option.some.injEq] at path
    rw [path,Nat.add_zero]
  | succ n ih =>
    rw [run] at path
    obtain ⟨u,next,rest⟩ := Option.bind_eq_some_iff.mp path
    have present : (s.code s.pc.toNat).isNone = false := by
      cases word : s.code s.pc.toNat with
      | none => simp [step,word] at next
      | some => rfl
    rw [Nat.add_succ,seekBoundary,present,if_neg (by decide),next]
    exact ih rest

/-- Same synthetic host responses as retry. Check the precise state at the errno load. -/
def checkedRetry (bs : List (BitVec 8)) (s : State) : Option State := do
  if !stdout bs s then none else
    let t ← seekBoundary (fun v => callAt v errnoTarget) 10 (failed s)
    let w := reply t cell
    if !Write.Wide.checkReturn w 4 then none else
      let v ← seekBoundary (fun _ => true) 2048 w
      if stdout bs v then some v else none

theorem checkedRetry_sound {s v : State} {bs : List (BitVec 8)}
    (pass : checkedRetry bs s = some v) :
    retry bs s = some v ∧ ready bs s ∧ ready bs v ∧
    CallContract privateCell Rows.write 4096 107 s (failed s) cell (.err 4) ∧
    ∃ t w y i j, i < 10 ∧ run i (failed s) = some t ∧ callAt t errnoTarget = true ∧
      Write.ErrorReturn t w cell ∧ readU32 w cell = 4 ∧ Write.Wide.checkReturn w 4 = true ∧
      run 12 w = some y ∧ y.regs 0 = -4 ∧ y.mem = w.mem ∧ y.code = w.code ∧
      y.pc = readMem w (w.sp+8) ∧ y.sp = w.sp+16 ∧
      j < 2036 ∧ run j y = some v := by
  unfold checkedRetry at pass
  split at pass
  · contradiction
  rename_i first
  obtain ⟨t,call,rest⟩ := Option.bind_eq_some_iff.mp pass
  dsimp only at rest
  split at rest
  · contradiction
  rename_i checked
  have ok : Write.Wide.checkReturn (reply t cell) 4 = true := by simpa using checked
  obtain ⟨last,go,done⟩ := Option.bind_eq_some_iff.mp rest
  split at done
  · rename_i final
    cases Option.some.inj done
    have orig : retry bs s = some v := by
      rw [retry,if_neg first,nextCall,call]
      simp [go,final]
    obtain ⟨init,lastReady,_⟩ := retry_sound orig
    obtain ⟨i,lt,hi,_,target⟩ := seek_sound _ _ _ _ call
    obtain ⟨y,path,pc,sp,_,_,mem,code,_,_,eintr⟩ := Write.Wide.checkReturn_sound ok
    change run 12 (reply t cell) = some y at path
    have remaining := (seek_after path (fun _ => true) 2036).symm.trans go
    obtain ⟨j,bound,tail,_,_⟩ := seek_sound _ _ _ _ remaining
    have back : Write.ErrorReturn t (reply t cell) cell :=
      ⟨rfl,rfl,rfl,rfl,rfl,fun _ _ _ => rfl⟩
    have err : readU32 (reply t cell) cell = 4 := by
      simp only [Write.Wide.checkReturn,Bool.and_eq_true,beq_iff_eq] at ok
      exact ok.2
    exact ⟨orig,init,lastReady,failure s,t,reply t cell,y,i,j,lt,hi,target,back,err,ok,
      path,eintr.mpr rfl,mem,code,pc,sp,bound,tail⟩
  · contradiction
end Darwin.Interrupted
