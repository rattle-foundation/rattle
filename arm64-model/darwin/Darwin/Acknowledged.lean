-- SPDX-License-Identifier: Apache-2.0
import Darwin.Selected

/-! Recover the bytes acknowledged by a successful file-sum replay on
Darwin ARM64. The observer uses the scripted write replies. It says
nothing about delivery to a terminal or persistent storage. -/
namespace Darwin.Acknowledged
open Darwin.Selected
open A64 Darwin.Stream Darwin.StartupSearch Darwin.EntryLayout
open Darwin.PositiveWrites Darwin.ReadSearch Darwin.WriteSearch Darwin.Call Darwin.PairSum Darwin.Write

def stdout (v : Nat) : List (BitVec 8) :=
  (toString v ++ "\n").toUTF8.data.toList.map UInt8.toBitVec

set_option maxRecDepth 4096 in
set_option maxHeartbeats 1600000 in
private theorem byteSums : ∀ n : Fin 511, lineBytes n.val = stdout n.val := by
  decide +kernel

theorem decimal_utf8 (n : Nat) (h : n ≤ 510) : lineBytes n = stdout n :=
  byteSums ⟨n,by omega⟩

/-- Observe acknowledged prefixes at the actual boundaries. This is an
    observer of an already validated replay, not a validator. It receives
    neither the input bytes nor an expected decimal string. -/
def collect : List Nat → State → Option (List (BitVec 8) × State)
  | [], s => some ([],s)
  | n :: ns, s => do
    guard ((s.regs 2).toNat ≤ 4)
    let u ← seekBoundary (fun _ => true) 2048 (reply s (BitVec.ofNat 64 n))
    let (tail,last) ← collect ns u
    return ((snapshot s).take n ++ tail,last)

theorem collect_finish {plan : List Nat} {bs : List (BitVec 8)} {s t : State}
    (pass : dynamicFinish plan bs s = some t) (small : bs.length ≤ 4) :
    collect plan s = some (bs,t) := by
  induction plan generalizing s bs with
  | nil =>
    simp [dynamicFinish] at pass
    obtain ⟨⟨rfl,_,_,_,_⟩,rfl⟩ := pass
    rfl
  | cons n ns ih =>
    rw [dynamicFinish] at pass
    split at pass
    · rename_i ok
      obtain ⟨_,_,fd,_,_,_,len,_,_,_,bytes⟩ := ok
      have req : request s bs := ⟨fd,len,bytes_ok _ _ bytes⟩
      obtain ⟨u,step,rest⟩ := Option.bind_eq_some_iff.mp pass
      have tail := ih rest (by simp; omega)
      have bound : (s.regs 2).toNat ≤ 4 := by omega
      simp [collect,guard,bound,step,tail,exact_snapshot req]
    · contradiction

/-- No expected sum, output bytes or verdict as input. For arbitrary plans
    this function alone cannot establish that a write or exit occurred. -/
def observeLine (b : ByteArray) (w : Word) (plan : List Nat) : Option (List (BitVec 8)) := do
  let s ← bootSelected b
  let u ← readToWrite s w
  let (seen,_) ← collect plan u
  return seen

/-- The output observer also applies when the checked value differs from the sum. -/
theorem observeValue_eq {b : ByteArray} {w : Word} {value : Word → Nat}
    (pass : combinedValue value b w = true)
    (plan : List Nat) (total : plan.sum = (stdout (value w)).length)
    (pos : ∀ n ∈ plan, 0 < n) :
    observeLine b w plan = some (stdout (value w)) := by
  have ok : checkValue value b w = true := (Bool.and_eq_true_iff.mp pass).2
  unfold checkValue at ok
  split at ok
  · contradiction
  · rename_i s boot
    split at ok
    · contradiction
    · rename_i u first
      obtain ⟨good,all⟩ := Bool.and_eq_true_iff.mp ok
      have digits := decimal_utf8 (value w) (line_bound good)
      rw [← digits] at total ⊢
      have hit := List.all_eq_true.mp all plan ((mem_schedules ..).mpr ⟨total,pos⟩)
      obtain ⟨last,done⟩ := Option.isSome_iff_exists.mp hit
      have req := line_sound good
      unfold observedDynamic at done
      split at done
      · rename_i le
        rw [exact_snapshot req] at done
        rw [req.2.1] at le
        simp [observeLine,boot,first,collect_finish done le]
      · contradiction

/-- Every positive split covering the line must give the decimal sum and
    a newline. Input is the low two bytes of w, as in combined_sound. -/
theorem observeLine_eq {b : ByteArray} {w : Word} (pass : combined b w = true)
    (plan : List Nat) (total : plan.sum = (stdout (sumOf w)).length)
    (pos : ∀ n ∈ plan, 0 < n) :
    observeLine b w plan = some (stdout (sumOf w)) :=
  observeValue_eq (value := sumOf) pass plan total pos

theorem rejectWrongOutput {b : ByteArray} {w : Word} {plan : List Nat}
    (total : plan.sum = (stdout (sumOf w)).length)
    (pos : ∀ n ∈ plan, 0 < n)
    (wrong : observeLine b w plan ≠ some (stdout (sumOf w))) :
    combined b w = false :=
  Bool.eq_false_iff.mpr fun ok => wrong (observeLine_eq ok plan total pos)

end Darwin.Acknowledged
