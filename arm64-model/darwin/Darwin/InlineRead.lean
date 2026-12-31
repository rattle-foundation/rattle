-- SPDX-License-Identifier: Apache-2.0
import Darwin.ReadSearch

namespace Darwin.InlineRead
open A64 Darwin.Stream Darwin.StartupSearch Darwin.ReadSearch

/-! Some optimized Darwin file-sum images load the two input bytes directly
after close. The earlier read search follows the buffer address in X0.
Here the witnesses are two executed byte loads in order. The register
holding the address may differ between them. -/

def byteLoad (a : Nat) (s : State) : Bool :=
  match s.code s.pc.toNat >>= decode with
  | some (.ldrPart size rt rn imm) =>
    size.val == 0 && rt.val != 31 && (dataAddress s rn (BitVec.ofNat 64 imm)).toNat == a
  | _ => false

def received (addr : Nat) (s t : State) : Bool :=
  match s.code s.pc.toNat >>= decode, s.mem addr with
  | some (.ldrPart _ rt _ _), some v => t.regs rt == v.zeroExtend 64
  | _, _ => false

def one (buf addr : Nat) (s : State) : Option State := do
  let p ← untilChecked buf (byteLoad addr) 1024 s
  let q ← step p
  guard (received addr p q && checked buf 2 p)
  return q

/-- The decoded load, effective address and value in the destination register. -/
def ReadByte (addr : Nat) (p q : State) : Prop :=
  ∃ size rt rn imm v, (p.code p.pc.toNat >>= decode) = some (.ldrPart size rt rn imm) ∧
    size.val = 0 ∧ rt.val ≠ 31 ∧ (dataAddress p rn (BitVec.ofNat 64 imm)).toNat = addr ∧
    p.mem addr = some v ∧ q.regs rt = v.zeroExtend 64

theorem read_byte {addr : Nat} {p q : State}
    (hit : byteLoad addr p = true) (result : received addr p q = true) : ReadByte addr p q := by
  unfold byteLoad at hit
  split at hit
  · rename_i size rt rn imm op
    simp only [Bool.and_eq_true, beq_iff_eq, bne_iff_ne] at hit
    unfold received at result
    rw [op] at result
    cases h : p.mem addr with
    | none => simp [h] at result
    | some v =>
      exact ⟨size,rt,rn,imm,v,op,hit.1.1,hit.1.2,hit.2,h,by simpa [h] using result⟩
  · contradiction

def Load (buf addr : Nat) (s q : State) : Prop :=
  ∃ p, (∃ k < 1024, run k s = some p) ∧ step p = some q ∧ ReadByte addr p q ∧
    ∀ i < 2, p.mem (buf+i) = s.mem (buf+i) ∧ q.mem (buf+i) = s.mem (buf+i)

theorem one_sound {buf addr : Nat} {s q : State} (h : one buf addr s = some q) :
    Load buf addr s q := by
  simp [one,guard,Option.bind_eq_some_iff] at h
  obtain ⟨p,scanOk,stepOk,loadOk,frame⟩ := h
  obtain ⟨runs,stop,keep⟩ := until_sound _ _ _ _ _ scanOk
  have hit : scan buf 2 1 p = some q := by simp [scan,frame,stepOk]
  refine ⟨p,runs,stepOk,read_byte stop loadOk,fun i hi => ⟨keep i hi,?_⟩⟩
  exact ((scan_sound _ _ _ _ _ hit).2 i hi).trans (keep i hi)

def consume (buf : Nat) (s : State) : Option State := do
  let e ← untilChecked buf (atEOF buf) 1024 s
  let c ← untilChecked buf atClose 1024 (reply e 0)
  let a ← one buf buf (reply c 0)
  one buf (buf+1) a

/-- Both input bytes survive the scripted calls and the two loads. -/
def Moves (buf : Nat) (s u : State) : Prop :=
  ∃ e c a, (∃ k < 1024, run k s = some e) ∧ atEOF buf e = true ∧
    (∃ k < 1024, run k (reply e 0) = some c) ∧ atClose c = true ∧
    Load buf buf (reply c 0) a ∧ Load buf (buf+1) a u ∧
    ∀ i < 2, u.mem (buf+i) = s.mem (buf+i)

theorem consume_sound {buf : Nat} {s u : State} (ok : consume buf s = some u) : Moves buf s u := by
  simp [consume,Option.bind_eq_some_iff] at ok
  obtain ⟨e,h1,c,h2,a,h3,h4⟩ := ok
  obtain ⟨p1,r1,m1⟩ := until_sound _ _ _ _ _ h1
  obtain ⟨p2,r2,m2⟩ := until_sound _ _ _ _ _ h2
  refine ⟨e,c,a,p1,r1,p2,r2,one_sound h3,one_sound h4,?_⟩
  obtain ⟨_,_,_,_,m3⟩ := one_sound h3
  obtain ⟨_,_,_,_,m4⟩ := one_sound h4
  exact fun i hi => (m4 i hi).2.trans ((m3 i hi).2.trans ((m2 i hi).trans (m1 i hi)))

def toOutput (s : State) (w : Word) : Option State := do
  let u ← consume (s.regs 1).toNat (pair s w)
  seekBoundary (fun t => callAt t writeTarget) 7136 u

theorem output_sound {s t : State} {w : Word} (ok : toOutput s w = some t) :
    ∃ u, Moves (s.regs 1).toNat (pair s w) u ∧
      (∃ k < 7136, run k u = some t) ∧ callAt t writeTarget = true := by
  simp [toOutput,Option.bind_eq_some_iff] at ok
  obtain ⟨u,h,pass⟩ := ok
  obtain ⟨k,lt,steps,_,atWrite⟩ := Darwin.StartupSearch.seek_sound _ _ _ _ pass
  exact ⟨u,consume_sound h,⟨k,lt,steps⟩,atWrite⟩

open Darwin.Call Darwin.PairSum Darwin.Write

/-- Check both ends of the interval, including the requested decimal line. -/
def sumRequest (s : State) (w : Word) : Option State := do
  guard (atReadRequest s)
  let t ← toOutput s w
  guard (checkLine t (sumOf w))
  return t

theorem sum_request_sound {s t : State} {w : Word} (h : sumRequest s w = some t) :
    atReadRequest s = true ∧
    ReadReturn privateCell 4096 107 s (pair s w) cell
      (.ok 2 [[w.extractLsb' 0 8,w.extractLsb' 8 8]]) ∧
    (∃ u, Moves (s.regs 1).toNat (pair s w) u ∧
      (∃ k < 7136, run k u = some t) ∧ callAt t writeTarget = true) ∧
    request t (lineBytes (sumOf w)) := by
  simp [sumRequest,guard,Option.bind_eq_some_iff] at h
  obtain ⟨ready,path,line⟩ := h
  refine ⟨ready,?_,output_sound path,line_sound line⟩
  simp [atReadRequest] at ready
  exact pair_return _ w ready.1.2 (read_ready s ready.1.2 ready.2)

end Darwin.InlineRead
