-- SPDX-License-Identifier: Apache-2.0
import Darwin.ReadSearch

namespace Darwin.WriteSearch
open A64 Darwin.Stream Darwin.ReadSearch
open Darwin Darwin.Call Darwin.PairSum Darwin.Write Darwin.StartupSearch

theorem is_boundary {ns : List Nat} {bs : List (BitVec 8)} {s t : State}
    (ok : finish ns bs s = some t) : s.code s.pc.toNat = none := by
  cases ns with
  | nil =>
    rw [finish] at ok
    split at ok
    · rename_i h
      exact h.2.2.1
    · contradiction
  | cons n ns =>
    rw [finish] at ok
    split at ok
    · rename_i h
      exact h.2.1
    · contradiction

def dynamicFinish : List Nat → List (BitVec 8) → State → Option State
  | [],bs,s =>
    if bs = [] ∧ s.pc = exitTarget ∧ s.code s.pc.toNat = none ∧ s.regs 0 = 0 ∧
       s.sp.toNat % 16 = 0 then some s else none
  | n::ns,bs,s =>
    if s.pc = writeTarget ∧ s.code s.pc.toNat = none ∧ s.regs 0 = 1 ∧
       s.sp.toNat % 16 = 0 ∧ 4096 ≤ s.sp.toNat ∧
       (s.regs 1).toNat + bs.length ≤ 2^64 ∧
       (s.regs 2).toNat = bs.length ∧ 0 < n ∧ n ≤ bs.length ∧ n ≤ 4 ∧ bytesMatch s bs then
      seekBoundary (fun _ => true) 2048 (reply s (BitVec.ofNat 64 n)) >>=
        dynamicFinish ns (bs.drop n)
    else none

theorem preserves_finish {ns : List Nat} {bs : List (BitVec 8)} {s t : State}
    (ok : finish ns bs s = some t) : dynamicFinish ns bs s = some t := by
  induction ns generalizing bs s with
  | nil => exact ok
  | cons n ns ih =>
    rw [finish] at ok
    split at ok
    · rename_i pass
      obtain ⟨u,runs,rest⟩ := Option.bind_eq_some_iff.mp ok
      have lt : (if n = bs.length then 1284 else 331) < 2048 := by split <;> decide
      have hit := seek_complete (ok := fun _ => true) lt runs (is_boundary rest) rfl
      rw [dynamicFinish,if_pos pass,hit]
      exact ih rest
    · contradiction

def observedDynamic (plan : List Nat) (s : State) : Option State :=
  if (s.regs 2).toNat ≤ 4 then dynamicFinish plan (snapshot s) s else none

theorem preserves_observed {ns : List Nat} {s t : State}
    (ok : observedFinish ns s = some t) : observedDynamic ns s = some t := by
  unfold observedFinish at ok
  split at ok
  · rename_i lim
    rw [observedDynamic,if_pos lim]
    exact preserves_finish ok
  · contradiction

inductive DynamicOutput : State → List Nat → List (BitVec 8) → State → Prop where
  | done (s : State) (pc : s.pc = exitTarget) (unmapped : s.code s.pc.toNat = none)
      (zero : s.regs 0 = 0) (aligned : s.sp.toNat % 16 = 0) : DynamicOutput s [] [] s
  | write {s u next last : State} {n : Nat} {ns : List Nat} {bs tail : List (BitVec 8)}
      (pc : s.pc = writeTarget) (unmapped : s.code s.pc.toNat = none)
      (ready : Requires s 4096) (fits : (s.regs 1).toNat + bs.length ≤ 2^64)
      (req : request s bs) (positive : 0 < n) (count : n ≤ bs.length)
      (contract : ∀ (lib : Nat → Prop) (space err : Nat) (cell : Word),
        CallContract lib Rows.write space err s u cell (.ok n []))
      (steps : ∃ k < 2048, run k u = some next)
      (rest : DynamicOutput next ns tail last) :
      DynamicOutput s (n::ns) (bs.take n ++ tail) last

theorem dynamicFinish_sound (plan : List Nat) (bs : List (BitVec 8)) (s t : State)
    (ok : dynamicFinish plan bs s = some t) : DynamicOutput s plan bs t := by
  induction plan generalizing s bs with
  | nil =>
    simp [dynamicFinish] at ok
    obtain ⟨⟨rfl,pc,missing,status,aligned⟩,rfl⟩ := ok
    exact .done _ pc missing status aligned
  | cons n ns ih =>
    rw [dynamicFinish] at ok
    split at ok
    · rename_i pass
      obtain ⟨pc,missing,fd,align,room,fits,len,pos,cap,small,bytes⟩ := pass
      obtain ⟨next,steps,rest⟩ := Option.bind_eq_some_iff.mp ok
      have req : request s bs := ⟨fd,len,bytes_ok _ _ bytes⟩
      have contract := fun lib space err cell =>
        accepted_write s lib space err n cell (by omega) small
      obtain ⟨k,lt,runs,_,_⟩ := Darwin.StartupSearch.seek_sound _ _ _ _ steps
      have out := DynamicOutput.write pc missing ⟨align,room⟩ fits req pos cap contract ⟨k,lt,runs⟩ (ih _ _ rest)
      rw [List.take_append_drop] at out
      exact out
    · contradiction

theorem dynamicCounts {s t : State} {ns : List Nat} {bs : List (BitVec 8)}
    (h : DynamicOutput s ns bs t) :
    ns.sum = bs.length ∧ t.pc = exitTarget ∧ t.regs 0 = 0 := by
  induction h with
  | done s pc _ status _ => exact ⟨rfl,pc,status⟩
  | write _ _ _ _ _ _ count _ _ _ ih =>
    refine ⟨?_,ih.2⟩
    rw [List.sum_cons,List.length_append,List.length_take,Nat.min_eq_left count,ih.1]

theorem dynamicStatus {s t : State} {ns : List Nat} {bs : List (BitVec 8)}
    (h : DynamicOutput s ns bs t) (observed : BitVec 8)
    (normal : Darwin.Exit.service ((t.regs 0).extractLsb' 0 32) (.normal observed)) :
    observed = 0 := by
  rw [(dynamicCounts h).2.2] at normal
  exact normal
def DynamicCompleted (plan : List Nat) (bs : List (BitVec 8)) (s t : State) : Prop :=
  DynamicOutput s plan bs t ∧ plan.sum = bs.length ∧ t.pc = exitTarget ∧ t.regs 0 = 0 ∧
  ∀ status, Darwin.Exit.service ((t.regs 0).extractLsb' 0 32) (.normal status) → status = 0

theorem completeDynamic {s t : State} {plan : List Nat} {bs : List (BitVec 8)}
    (req : request s bs) (ok : observedDynamic plan s = some t) : DynamicCompleted plan bs s t := by
  unfold observedDynamic at ok
  split at ok
  · rw [exact_snapshot req] at ok
    have result := dynamicFinish_sound _ _ _ _ ok
    obtain ⟨total,target,status⟩ := dynamicCounts result
    exact ⟨result,total,target,status,dynamicStatus result⟩
  · contradiction

/-- Follow each positive acknowledgement to the next missing instruction.
The next write or exit must match the script there. -/
def replay (b : ByteArray) (w : Word) (plan : List Nat) : Option State := do
  let s ← bootBySearch b
  let t ← readToWrite s w
  if checkLine t (sumOf w) then observedDynamic plan t else none

private theorem replay_with
    {completion : List Nat → List (BitVec 8) → State → State → Prop}
    {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (pass : replay b w plan = some t)
    (finishOk : ∀ u, request u (lineBytes (sumOf w)) → observedDynamic plan u = some t →
      completion plan (lineBytes (sumOf w)) u t) :
    TraceWith completion ReadMoves 7136 (Path 32768 (startup.map Prod.snd)) b w plan t := by
  simp [replay,Option.bind_eq_some_iff] at pass
  obtain ⟨s,bootOk,u,writeOk,check,exitOk⟩ := pass
  obtain ⟨pre,path⟩ := search_spec.mp bootOk
  refine trace_with pre path (reaches_read path) (write_sound writeOk) check ?_
  exact fun req => finishOk u req exitOk

theorem replay_sound {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (pass : replay b w plan = some t) :
    TraceWith DynamicCompleted ReadMoves 7136 (Path 32768 (startup.map Prod.snd)) b w plan t := by
  exact replay_with pass (fun _ req ok => completeDynamic req ok)

/-- Follow the supplied acknowledgements without inspecting the expected line. -/
def follow : List Nat → State → Option State
  | [], s => some s
  | n::ns,s => seekBoundary (fun _ => true) 2048 (reply s (BitVec.ofNat 64 n)) >>= follow ns

/-- After every strict prefix, the next request covers exactly the unacknowledged
suffix, including bytes the next reply might leave unacknowledged again. -/
theorem suffix_request (pre : List Nat) {n : Nat} {ns : List Nat} {bs : List (BitVec 8)}
    {s t : State} (ok : dynamicFinish (pre ++ n::ns) bs s = some t) :
    ∃ u, follow pre s = some u ∧ request u (bs.drop pre.sum) ∧
      dynamicFinish (n::ns) (bs.drop pre.sum) u = some t := by
  induction pre generalizing bs s with
  | nil =>
    simp only [List.nil_append] at ok
    refine ⟨s,rfl,?_,by simpa using ok⟩
    rw [dynamicFinish] at ok
    split at ok
    · rename_i pass
      obtain ⟨_,_,fd,_,_,_,len,_,_,_,bytes⟩ := pass
      simpa using (show request s bs from ⟨fd,len,bytes_ok _ _ bytes⟩)
    · contradiction
  | cons m ms ih =>
    rw [List.cons_append,dynamicFinish] at ok
    split at ok
    · obtain ⟨v,steps,rest⟩ := Option.bind_eq_some_iff.mp ok
      obtain ⟨u,path,req,last⟩ := ih rest
      rw [List.sum_cons,← List.drop_drop]
      exact ⟨u,by rw [follow,steps]; exact path,req,last⟩
    · contradiction

def ExactRequests (plan : List Nat) (bs : List (BitVec 8)) (s t : State) : Prop :=
  DynamicCompleted plan bs s t ∧
  ∀ pre n ns, plan = pre ++ n::ns →
    ∃ u, follow pre s = some u ∧ request u (bs.drop pre.sum) ∧
      dynamicFinish (n::ns) (bs.drop pre.sum) u = some t

theorem replay_requests {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (pass : replay b w plan = some t) :
    TraceWith ExactRequests ReadMoves 7136 (Path 32768 (startup.map Prod.snd)) b w plan t := by
  refine replay_with pass ?_
  intro u req exitOk
  refine ⟨completeDynamic req exitOk,?_⟩
  intro prior n ns eq
  subst plan
  unfold observedDynamic at exitOk
  split at exitOk
  · rw [exact_snapshot req] at exitOk
    exact suffix_request prior exitOk
  · contradiction

theorem preserves_read {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (success : ReadSearch.replay b w plan = some t) : replay b w plan = some t := by
  simp [ReadSearch.replay,Option.bind_eq_some_iff] at success
  obtain ⟨s,h,u,k,check,exitOk⟩ := success
  simp [replay,h,k,check,preserves_observed exitOk]

theorem preserves_original {b : ByteArray} {w : Word} {plan : List Nat} {t : State}
    (success : verdict b w plan = some t) : replay b w plan = some t :=
  preserves_read (ReadSearch.preserves_original success)

end Darwin.WriteSearch
