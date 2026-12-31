-- SPDX-License-Identifier: Apache-2.0
import Darwin.StartupSearch
import Darwin.Write.Failure

open A64 Darwin.Call Darwin.Stream Darwin.StartupSearch Darwin.PairSum
namespace Darwin.Interrupted

/-! One EINTR at a write in the file-sum model. As in the read replay,
use the synthetic private errno cell and one choice of volatile registers.
The two host returns are separate from the instructions between them. -/

def failed (s : State) : State := reply (store s 2 cell 4) (-1)

theorem failure (s : State) :
    CallContract privateCell Rows.write 4096 107 s (failed s) cell (.err 4) := by
  refine ⟨rfl,rfl,saves (store s 2 cell 4) (-1),rfl,?_,?_⟩
  · intro a _ outside _
    simp only [failed,reply,store]
    rw [if_neg]
    intro bad
    have d : (BitVec.ofNat 64 a - cell).toNat < 4 := bad.2
    rw [BitVec.toNat_sub,BitVec.toNat_ofNat] at d
    unfold privateCell at outside
    have fit := bad.1
    have base : cell.toNat = 0x230000000 := rfl
    omega
  · refine ⟨by decide,by decide,by decide,?_,rfl⟩
    simp +decide [readU32,readByteNat,failed,reply,store,cell]

def errnoTarget : Word := 9227875636482146305

def stdout (bs : List (BitVec 8)) (s : State) : Bool :=
  callAt s writeTarget && s.regs 0 == 1 && (s.regs 2).toNat == bs.length &&
    decide (4096 ≤ s.sp.toNat ∧ (s.regs 1).toNat + bs.length ≤ cell.toNat) &&
    present s cell.toNat 4 && bytesMatch s bs

def ready (bs : List (BitVec 8)) (s : State) : Prop :=
  callAt s writeTarget = true ∧ Requires s 4096 ∧ request s bs ∧
    (s.regs 1).toNat + bs.length ≤ cell.toNat ∧ present s cell.toNat 4 = true

theorem stdout_ready {s : State} {bs : List (BitVec 8)} (ok : stdout bs s = true) :
    ready bs s := by
  simp only [stdout,Bool.and_eq_true,beq_iff_eq,decide_eq_true_eq] at ok
  obtain ⟨⟨⟨⟨⟨call,fd⟩,len⟩,room,fit⟩,mem⟩,matchBytes⟩ := ok
  have aligned := call
  simp only [callAt,Bool.and_eq_true,beq_iff_eq] at aligned
  exact ⟨call,⟨aligned.2,room⟩,⟨fd,len,bytes_ok _ _ matchBytes⟩,fit,mem⟩

/-- Stop at the next boundary, even if it is not the expected retry. -/
def nextCall (s : State) : Option State := do
  let t ← seekBoundary (fun v => callAt v errnoTarget) 10 (failed s)
  seekBoundary (fun _ => true) 2048 (reply t cell)

def retry (bs : List (BitVec 8)) (s : State) : Option State := do
  if !stdout bs s then none else
    let v ← nextCall s
    if stdout bs v then some v else none

theorem retry_sound {s v : State} {bs : List (BitVec 8)} (pass : retry bs s = some v) :
    ready bs s ∧ ready bs v ∧
    ∃ f t u i j, CallContract privateCell Rows.write 4096 107 s f cell (.err 4) ∧
      i < 10 ∧ run i f = some t ∧ callAt t errnoTarget = true ∧
      Write.ErrorReturn t u cell ∧ j < 2048 ∧ run j u = some v := by
  unfold retry at pass
  split at pass
  · contradiction
  rename_i initial
  obtain ⟨w,go,rest⟩ := Option.bind_eq_some_iff.mp pass
  split at rest
  · rename_i finalOk
    have eq := Option.some.inj rest
    subst w
    obtain ⟨t,first,second⟩ := Option.bind_eq_some_iff.mp go
    obtain ⟨i,lt,steps,_,atErr⟩ := seek_sound _ _ _ _ first
    obtain ⟨j,bound,path,_,_⟩ := seek_sound _ _ _ _ second
    have back : Write.ErrorReturn t (reply t cell) cell :=
      ⟨rfl,rfl,rfl,rfl,rfl,fun _ _ _ => rfl⟩
    exact ⟨stdout_ready (by simpa using initial),stdout_ready finalOk,
      _,t,_,i,j,failure s,lt,steps,atErr,back,bound,path⟩
  · contradiction
end Darwin.Interrupted
