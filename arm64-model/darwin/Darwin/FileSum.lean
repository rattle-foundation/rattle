-- SPDX-License-Identifier: Apache-2.0
import Darwin.Exit
import Darwin.Startup
import Darwin.Write.Success
import Darwin.Read
import Darwin.Write.Entry

/-! A bounded replay for one two-byte Darwin program. See FILE-SUM.md for the
image layout, simulated calls and the exact scope of the conditional theorem. -/

open A64 Darwin.Call Darwin.Write

namespace Darwin.PairSum
def request (s : State) (bs : List (BitVec 8)) : Prop :=
  s.regs 0 = 1 ∧ (s.regs 2).toNat = bs.length ∧
  ∀ i, (hi : i < bs.length) → s.mem ((s.regs 1).toNat + i) = some bs[i]
end Darwin.PairSum
namespace Darwin.Decimal
set_option maxRecDepth 4096
set_option maxHeartbeats 1000000

def ascii (d : Nat) := 48 + d

def pair (n : Nat) : List Nat := [ascii (n / 10), ascii (n % 10)]

def decimal (n : Nat) : List Nat :=
  if n < 10 then [ascii n]
  else if n < 100 then pair n
  else ascii (n / 100) :: pair (n % 100)

def value : List Nat → Nat
  | [a] => a-48
  | [a,b] => (a-48)*10+(b-48)
  | [a,b,c] => (a-48)*100+(b-48)*10+(c-48)
  | _ => 0

theorem canonical (n : Nat) (bound : n ≤ 510) :
    value (decimal n) = n ∧ (∀ d ∈ decimal n, 48 ≤ d ∧ d ≤ 57) ∧
    (decimal n).length = (if n < 10 then 1 else if n < 100 then 2 else 3) ∧
    (0 < n → (decimal n).head? ≠ some 48) := by
  unfold decimal
  split
  · simp [value,ascii]; omega
  · split
    · simp [pair,ascii,value]
      omega
    · simp [pair,ascii,value]
      omega

end Darwin.Decimal
namespace Darwin.Stream
set_option maxHeartbeats 1500000

def away (i : Nat) (a : Word) (bytes : Nat) : Bool :=
  decide (¬ (i < 2^64 ∧ (BitVec.ofNat 64 i - a).toNat < bytes))

def clear (s : State) (i : Nat) : Instr → Bool
  | .stp _ _ rn idx imm =>
    let base := readRegSP s rn
    let a := if idx.val == 1 then base else base + pairOffset imm
    away i a 8 && away i (a+8) 8
  | .str _ rn imm => away i (readRegSP s rn + BitVec.ofNat 64 (imm*8)) 8
  | .strPart size _ rn imm =>
    away i (dataAddress s rn (BitVec.ofNat 64 (imm <<< size.castSucc.val))) (1 <<< size.castSucc.val)
  | .stur size _ rn imm => away i (dataAddress s rn (signedImm 9 imm)) (1 <<< size.val)
  | .stlr size _ rn | .swpal size _ _ rn | .ldaddal size _ _ rn
  | .ldclral size _ _ rn | .ldeoral size _ _ rn | .ldsetal size _ _ rn
  | .ldsmaxal size _ _ rn | .ldsminal size _ _ rn | .ldumaxal size _ _ rn
  | .lduminal size _ _ rn | .casal size _ _ rn =>
    away i (dataAddress s rn 0) (1 <<< size.val)
  | _ => true

theorem reg (s : State) (r : Fin 32) (v : Word) : (writeReg s r v).mem = s.mem := by
  unfold writeReg; split <;> rfl

theorem rsp (s : State) (r : Fin 32) (v : Word) : (writeRegSP s r v).mem = s.mem := by
  unfold writeRegSP; split
  · rfl
  · exact reg _ _ _

theorem frame (s : State) (i : Nat) (op : Instr) (h : clear s i op = true) :
    (exec s op).mem i = s.mem i := by
  cases op <;> simp only [clear,away,Bool.and_eq_true,decide_eq_true_eq] at h <;>
    simp only [exec,atomic,reg,rsp,nextPc] <;> try rfl
  all_goals try split <;> simp only [rsp,reg] <;> rfl
  all_goals try simp only [store,writeMem,if_neg h]
  case stp =>
    split <;> simp only [rsp,writeMem,if_neg h.1,if_neg h.2]
  all_goals simp only [toRegister,reg,nextPc]

def checked (a n : Nat) (s : State) : Bool :=
  match s.code s.pc.toNat with
  | none => false
  | some w =>
    match decode w with
    | none => false
    | some op => (List.range n).all (fun j => clear s (a+j) op)

def scan (a n : Nat) : Nat → State → Option State
  | 0, s => some s
  | k+1, s => if checked a n s then step s >>= scan a n k else none

theorem scan_sound (a n k : Nat) (s t : State) (pass : scan a n k s = some t) :
    run k s = some t ∧ ∀ j < n, t.mem (a+j) = s.mem (a+j) := by
  induction k generalizing s with
  | zero =>
    simp [scan] at pass
    subst s
    exact ⟨rfl,by simp⟩
  | succ k ih =>
    rw [scan] at pass
    split at pass
    · rename_i good
      cases next : step s with
      | none => simp [next] at pass
      | some u =>
        simp [next] at pass
        obtain ⟨r,m⟩ := ih u pass
        refine ⟨by simp [run,next,r],?_⟩
        intro j hj
        rw [m j hj]
        cases fetch : s.code s.pc.toNat with
        | none => simp [checked,fetch] at good
        | some w =>
          cases decoded : decode w with
          | none => simp [checked,fetch,decoded] at good
          | some op =>
            simp [checked,fetch,decoded] at good
            simp [step,fetch,decoded] at next
            rw [← next.2]
            exact frame s _ op (good j hj)
    · contradiction
end Darwin.Stream
namespace Darwin.Stream
open Darwin.Decimal Darwin.PairSum

def lineBytes (v : Nat) : List (BitVec 8) :=
  (decimal v).map (BitVec.ofNat 8) ++ [10]

theorem from_request {s : State} {a b : List (BitVec 8)}
    (one : request s a) (two : request s b) : a = b := by
  apply List.ext_getElem
  · exact one.2.1.symm.trans two.2.1
  · intro i ia ib
    exact Option.some.inj ((one.2.2 i ia).symm.trans (two.2.2 i ib))

theorem recover (v : Nat) (hv : v ≤ 510) :
    ((decimal v).map (BitVec.ofNat 8)).map BitVec.toNat = decimal v := by
  rw [List.map_map]
  conv => rhs; rw [← List.map_id (decimal v)]
  apply List.map_congr_left
  intro d hd
  have le := ((canonical v hv).2.1 d hd).2
  change (BitVec.ofNat 8 d).toNat = d
  rw [BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega)]

theorem unique_sum {s : State} {x y : Nat} (hx : x ≤ 510) (hy : y ≤ 510)
    (rx : request s (lineBytes x)) (ry : request s (lineBytes y)) : x = y := by
  have eq := from_request rx ry
  unfold lineBytes at eq
  have digits := congrArg (List.map BitVec.toNat) (List.append_cancel_right eq)
  rw [recover x hx,recover y hy] at digits
  exact (canonical x hx).1.symm.trans ((congrArg value digits).trans (canonical y hy).1)

theorem reject_other_sum (s : State) (a b : BitVec 8) (wrong : Nat)
    (bound : wrong ≤ 510) (ne : a.toNat + b.toNat ≠ wrong)
    (out : request s (lineBytes (a.toNat + b.toNat))) :
    ¬ request s (lineBytes wrong) := by
  intro contrary
  exact ne (unique_sum (by omega) bound out contrary)
end Darwin.Stream
namespace Darwin.Stream
open Darwin.Decimal Darwin.PairSum Darwin.Call
def reply (s : State) (r : Word) : State :=
  { s with
    pc := s.regs 30
    regs := fun i => if i.val == 0 then r else
      if 19 ≤ i.val ∧ i.val ≤ 29 then s.regs i else
      0x55aa000000000000 + BitVec.ofNat 64 i.val
    flags := ⟨true,false,true,true⟩
    vregs := fun i => if 8 ≤ i.val ∧ i.val ≤ 15 then s.vregs i else
      0xabababababababababababababababab }

def readTarget : Word := 9227875636482146306
def closeTarget : Word := 9227875636482146309

def feed (buf : Nat) (after : State) : Option State := do
  let eof ← scan buf 2 268 after
  if eof.pc = readTarget ∧ eof.code eof.pc.toNat = none ∧
      eof.regs 0 = 3 ∧ (eof.regs 1).toNat = buf + 2 ∧ eof.regs 2 = 6 then
    let closeCall ← scan buf 2 221 (reply eof 0)
    if closeCall.pc = closeTarget ∧ closeCall.code closeCall.pc.toNat = none ∧
        closeCall.regs 0 = 3 then
      let src ← scan buf 2 136 (reply closeCall 0)
      if (src.regs 0).toNat = buf then some src else none
    else none
  else none

def ReadPath (buf : Nat) (after src : State) : Prop :=
  ∃ eof closeCall,
    run 268 after = some eof ∧ eof.pc = readTarget ∧ eof.code eof.pc.toNat = none ∧
    eof.regs 0 = 3 ∧ (eof.regs 1).toNat = buf + 2 ∧ eof.regs 2 = 6 ∧
    run 221 (reply eof 0) = some closeCall ∧ closeCall.pc = closeTarget ∧
    closeCall.code closeCall.pc.toNat = none ∧ closeCall.regs 0 = 3 ∧
    run 136 (reply closeCall 0) = some src ∧ (src.regs 0).toNat = buf ∧
    ∀ i < 2, src.mem (buf+i) = after.mem (buf+i)

def writeTarget : Word := 9227875636482146307
def exitTarget : Word := 9227875636482146304

def bytesMatch (s : State) (bs : List (BitVec 8)) : Bool :=
  (List.range bs.length).all fun i => s.mem ((s.regs 1).toNat+i) == bs[i]?

def finish : List Nat → List (BitVec 8) → State → Option State
  | [],bs,s =>
    if bs = [] ∧ s.pc = exitTarget ∧ s.code s.pc.toNat = none ∧ s.regs 0 = 0 ∧
       s.sp.toNat % 16 = 0 then some s else none
  | n::ns,bs,s =>
    if s.pc = writeTarget ∧ s.code s.pc.toNat = none ∧ s.regs 0 = 1 ∧
       s.sp.toNat % 16 = 0 ∧ 4096 ≤ s.sp.toNat ∧
       (s.regs 1).toNat + bs.length ≤ 2^64 ∧
       (s.regs 2).toNat = bs.length ∧ 0 < n ∧ n ≤ bs.length ∧ n ≤ 4 ∧ bytesMatch s bs then
      run (if n = bs.length then 1284 else 331) (reply s (BitVec.ofNat 64 n)) >>=
        finish ns (bs.drop n)
    else none
/-- Rule out a bad first write before running its continuation. -/
theorem reject_bad_write (s : State) (n : Nat) (ns : List Nat) (bs : List (BitVec 8))
    (bad : ¬ Requires s 4096 ∨ 2^64 < (s.regs 1).toNat + bs.length) :
    finish (n::ns) bs s = none := by
  rw [finish]
  split
  · rename_i args
    obtain ⟨_,_,_,align,room,fits,_⟩ := args
    exact False.elim (bad.elim (fun denied => denied ⟨align,room⟩) (Nat.not_lt.mpr fits))
  · rfl

def snapshot (s : State) : List (BitVec 8) :=
  List.ofFn (fun i : Fin (s.regs 2).toNat => (s.mem ((s.regs 1).toNat + i.val)).getD 0)

def observedFinish (plan : List Nat) (s : State) : Option State :=
  if (s.regs 2).toNat ≤ 4 then finish plan (snapshot s) s else none
theorem saves (s : State) (r : Word) (i : Fin 32) (a : 19 ≤ i.val) (b : i.val ≤ 29) :
    (reply s r).regs i = s.regs i := by
  have nz : i ≠ 0 := by intro h; subst i; simp at a
  simp [reply,a,b,nz]

theorem accepted_write (s : State) (lib : Nat → Prop) (space err n : Nat) (cell : Word)
    (len : n ≤ (s.regs 2).toNat) (small : n ≤ 4) :
    CallContract lib Rows.write space err s (reply s (BitVec.ofNat 64 n)) cell (.ok n []) := by
  refine ⟨rfl,rfl,saves _ _ ,rfl,fun _ _ _ _ => rfl,?_⟩
  exact ⟨⟨len,by unfold darwinIntMax; omega,trivial⟩,trivial,by omega,rfl⟩

inductive Output : State → List Nat → List (BitVec 8) → State → Prop where
  | done (s : State) (pc : s.pc = exitTarget) (unmapped : s.code s.pc.toNat = none)
      (zero : s.regs 0 = 0) (aligned : s.sp.toNat % 16 = 0) : Output s [] [] s
  | write {s u next last : State} {n : Nat} {ns : List Nat} {bs tail : List (BitVec 8)}
      (pc : s.pc = writeTarget) (unmapped : s.code s.pc.toNat = none)
      (ready : Requires s 4096) (fits : (s.regs 1).toNat + bs.length ≤ 2^64)
      (req : request s bs) (positive : 0 < n) (count : n ≤ bs.length)
      (contract : ∀ (lib : Nat → Prop) (space err : Nat) (cell : Word),
        CallContract lib Rows.write space err s u cell (.ok n []))
      (steps : run (if n = bs.length then 1284 else 331) u = some next)
      (rest : Output next ns tail last) :
      Output s (n::ns) (bs.take n ++ tail) last

theorem bytes_ok (s : State) (bs : List (BitVec 8)) (h : bytesMatch s bs = true)
    (i : Nat) (hi : i < bs.length) :
    s.mem ((s.regs 1).toNat+i) = some bs[i] := by
  simp [bytesMatch,List.all_eq_true] at h
  simpa [List.getElem?_eq_getElem hi] using h i hi

theorem finish_sound (plan : List Nat) (bs : List (BitVec 8)) (s t : State)
    (ok : finish plan bs s = some t) : Output s plan bs t := by
  induction plan generalizing s bs with
  | nil =>
    simp [finish] at ok
    obtain ⟨⟨rfl,pc,missing,status,aligned⟩,rfl⟩ := ok
    exact .done _ pc missing status aligned
  | cons n ns ih =>
    rw [finish] at ok
    split at ok
    · rename_i pass
      obtain ⟨pc,missing,fd,align,room,fits,len,pos,cap,small,bytes⟩ := pass
      obtain ⟨next,steps,rest⟩ := Option.bind_eq_some_iff.mp ok
      have req : request s bs := ⟨fd,len,bytes_ok _ _ bytes⟩
      have contract := fun lib space err cell =>
        accepted_write s lib space err n cell (by omega) small
      have out := Output.write pc missing ⟨align,room⟩ fits req pos cap contract steps (ih _ _ rest)
      rw [List.take_append_drop] at out
      exact out
    · contradiction

theorem counts {s t : State} {ns : List Nat} {bs : List (BitVec 8)}
    (h : Output s ns bs t) :
    ns.sum = bs.length ∧ t.pc = exitTarget ∧ t.regs 0 = 0 := by
  induction h with
  | done s pc _ status _ => exact ⟨rfl,pc,status⟩
  | write _ _ _ _ _ _ count _ _ _ ih =>
    refine ⟨?_,ih.2⟩
    rw [List.sum_cons,List.length_append,List.length_take,Nat.min_eq_left count,ih.1]

theorem normal_status {s t : State} {ns : List Nat} {bs : List (BitVec 8)}
    (h : Output s ns bs t) (observed : BitVec 8)
    (normal : Darwin.Exit.service ((t.regs 0).extractLsb' 0 32) (.normal observed)) :
    observed = 0 := by
  rw [(counts h).2.2] at normal
  exact normal
theorem exact_snapshot {s : State} {bs : List (BitVec 8)} (req : request s bs) :
    snapshot s = bs := by
  apply List.ext_getElem
  · simp [snapshot,req.2.1]
  · intro i hi hi'
    simp [snapshot,req.2.2 i hi']

def Completed (plan : List Nat) (bs : List (BitVec 8)) (s t : State) : Prop :=
  Output s plan bs t ∧ plan.sum = bs.length ∧ t.pc = exitTarget ∧ t.regs 0 = 0 ∧
  ∀ status, Darwin.Exit.service ((t.regs 0).extractLsb' 0 32) (.normal status) → status = 0

theorem complete {s t : State} {plan : List Nat} {bs : List (BitVec 8)}
    (req : request s bs) (ok : observedFinish plan s = some t) : Completed plan bs s t := by
  unfold observedFinish at ok
  split at ok
  · rw [exact_snapshot req] at ok
    have result := finish_sound _ _ _ _ ok
    obtain ⟨total,target,status⟩ := counts result
    exact ⟨result,total,target,status,normal_status result⟩
  · contradiction
def pair (s : State) (w : Word) := reply (store s 1 (s.regs 1) w) 2

theorem accepted_read (s : State) (lib : Nat → Prop) (space err : Nat) (cell w : Word)
    (len : 2 ≤ (s.regs 2).toNat) (room : (s.regs 1).toNat + 2 ≤ 2^64) :
    CallContract lib Rows.read space err s (pair s w) cell
      (.ok 2 [[w.extractLsb' 0 8,w.extractLsb' 8 8]]) := by
  refine ⟨rfl,rfl,saves (store s 1 (s.regs 1) w) 2,rfl,?_,?_⟩
  · intro a _ _ outside
    have no : ¬ ((s.regs 1).toNat ≤ a ∧ a < (s.regs 1).toNat + (s.regs 2).toNat) :=
      fun hit => outside ⟨_,List.mem_singleton_self _,hit⟩
    simp only [pair,reply,store]
    rw [if_neg]
    intro bad
    have d : (BitVec.ofNat 64 a - s.regs 1).toNat < 2 := bad.2
    rw [BitVec.toNat_sub,BitVec.toNat_ofNat] at d
    omega
  · refine ⟨⟨len,trivial⟩,⟨rfl,len,?_⟩,by decide,rfl⟩
    intro i hi
    change i < 2 at hi
    have delta : (BitVec.ofNat 64 ((s.regs 1).toNat + i) - s.regs 1).toNat = i := by
      rw [BitVec.toNat_sub,BitVec.toNat_ofNat]
      omega
    have valid : (s.regs 1).toNat + i < 2^64 := by omega
    change (store s 1 (s.regs 1) w).mem ((s.regs 1).toNat+i) = _
    simp only [store,delta,valid]
    match i with
    | 0 => rfl
    | 1 => rfl
    | _+2 => omega

/-- Concrete private cell for this single-threaded synthetic environment. -/
def cell : Word := 0x230000000
def privateCell (a : Nat) : Prop := cell.toNat ≤ a ∧ a < cell.toNat + 4

def present (s : State) (a n : Nat) : Bool :=
  (List.range n).all fun i => (s.mem (a+i)).isSome

theorem present_at {s : State} {a n : Nat} (h : present s a n = true) (i : Nat)
    (hi : i < n) : (s.mem (a+i)).isSome := by
  exact List.all_eq_true.mp h i (List.mem_range.mpr hi)

/-- Check the full request, even though the first reply supplies only two bytes. -/
def readReady (s : State) : Bool :=
  decide (s.sp.toNat % 16 = 0 ∧ 4096 ≤ s.sp.toNat ∧ s.sp.toNat ≤ (s.regs 1).toNat ∧
    (s.regs 1).toNat + 8 ≤ cell.toNat) &&
  present s (s.regs 1).toNat 8 && present s cell.toNat 4

theorem read_ready (s : State) (cap : s.regs 2 = 8) (h : readReady s = true) :
    ReadRequires privateCell 4096 s cell := by
  simp only [readReady,Bool.and_eq_true,decide_eq_true_eq] at h
  obtain ⟨⟨⟨align,space,above,below⟩,buf⟩,err⟩ := h
  have count : (s.regs 2).toNat = 8 := by rw [cap]; rfl
  refine ⟨⟨align,space⟩,?_,?_,by decide,?_⟩
  · omega
  · intro a inside
    simp only [inBuffer,count] at inside
    have mem := present_at buf (a - (s.regs 1).toNat) (by omega)
    rw [Nat.add_sub_of_le inside.1] at mem
    exact ⟨mem,fun bad => (by unfold privateCell at bad; omega),Or.inr (by omega)⟩
  · intro i hi
    exact ⟨by unfold privateCell; omega,present_at err i hi⟩

theorem pair_return (s : State) (w : Word) (cap : s.regs 2 = 8)
    (pre : ReadRequires privateCell 4096 s cell) :
    ReadReturn privateCell 4096 107 s (pair s w) cell
      (.ok 2 [[w.extractLsb' 0 8,w.extractLsb' 8 8]]) := by
  have count : (s.regs 2).toNat = 8 := by rw [cap]; rfl
  have fits := pre.fits
  have keep : ∀ a, (s.mem a).isSome → ((pair s w).mem a).isSome := by
    intro a was
    simp only [pair,reply,store]
    split
    · rfl
    · exact was
  exact ⟨accepted_read s privateCell 4096 107 cell w (by omega) (by omega),
    fun a ha => keep a (pre.destination a ha).1,
    fun i hi => keep _ (pre.errnoCell i hi).2⟩

/-- Synthetic mapping for the example executable. -/
def base : Nat := 0x100000000
def init (b : ByteArray) : State :=
  let code := fun (a : Nat) =>
    if base+0xc000 ≤ a ∧ a+4 ≤ base+0x2c000 ∧ a+4 ≤ base+b.size then
      some (BitVec.ofNat 32 ((List.range 4).foldr
        (fun i v => 256*v + b[a-base+i]!.toNat) 0))
    else none
  let s : State := {
    pc := BitVec.ofNat 64 (base+0xc314), sp := 0x200010000, code,
    mem := fun a => if cell.toNat ≤ a ∧ a < cell.toNat+4 then some 0
      else if base ≤ a ∧ a < base+b.size then some b[a-base]!.toBitVec else none
    regs := fun i => match i.val with
      | 0 => 1
      | 1 => 0x210000000
      | 2 => 0x210000010
      | _ => 0 }
  let s := writeMem (writeMem (writeMem s 0x210000000 0x210000100) 0x210000008 0) 0x210000010 0
  writeMem s 0x210000100 0x006d7573

open Darwin.PairSum

def statReply (s : State) : State :=
  let p := s.regs 1
  let st := (List.range 18).foldl (fun a j => writeMem a (p+BitVec.ofNat 64 (j*8)) 0) s
  let st := store st 1 (p+4) 0x81a4
  let st := store st 1 (p+6) 1
  reply (writeMem (writeMem st (p+96) 2) (p+112) 4096) 0

inductive Event where
  | mapping (len whereAt : Word)
  | signal
  | openFile
  | metadata

def callAt (s : State) (target : Word) : Bool :=
  s.pc == target && (s.code s.pc.toNat).isNone && s.sp.toNat % 16 == 0

def accepts (s : State) : Event → Bool
  | .mapping len _ => callAt s 9227875636482146310 &&
    s.regs 0 == 0 && s.regs 1 == len && s.regs 2 == 3 && s.regs 3 == 4098 &&
    s.regs 4 == 0xffffffffffffffff && s.regs 5 == 0
  | .signal => callAt s 9227875636482146398 && s.regs 0 == 13 && s.regs 1 == 1
  | .openFile => callAt s 9227875636482146308 && s.regs 0 == 0xfffffffffffffffe &&
    s.regs 2 == 16908288 && s.regs 3 == 0 && bytesMatch s [112,97,105,114,46,98,105,110,0]
  | .metadata => callAt s 9227875636482146315 && s.regs 0 == 3

def respond (s : State) : Event → State
  | .mapping _ addr => reply s addr
  | .signal => reply s 0
  | .openFile => reply s 3
  | .metadata => statReply s

def startup : List (Nat × Event) :=
  [(124,.mapping 44 0x220000000),(69,.signal),(3038,.mapping 2104 0x221000000),
   (21714,.mapping 2097136 0x222000000),(10946,.openFile),(2021,.metadata)]

def drive : List (Nat × Event) → State → Option State
  | [],s => run 4713 s
  | (k,e)::es,s => do
    let t ← run k s
    if accepts t e then drive es (respond t e) else none

def prefixMatches (code : Nat → Option (BitVec 32)) : Word → List (BitVec 32) → Bool
  | _, [] => true
  | pc, x :: xs => code pc.toNat == some x && prefixMatches code (pc + 4) xs

theorem matches_loaded (code : Nat → Option (BitVec 32)) (pc : Word)
    (ws : List (BitVec 32)) (ok : prefixMatches code pc ws = true) : loaded code pc ws := by
  induction ws generalizing pc with
  | nil => simp [loaded]
  | cons x xs ih =>
    simp [prefixMatches] at ok
    exact And.intro ok.1 (ih _ ok.2)

def boot (b : ByteArray) : Option State := do
  guard (prefixMatches (init b).code (init b).pc (Startup.words 0xd2986289 0xf2a00009))
  let s ← drive startup (init b)
  if callAt s readTarget && s.regs 0 == 3 && s.regs 2 == 8 && readReady s then some s else none

def sumOf (w : Word) := (w.extractLsb' 0 8).toNat + (w.extractLsb' 8 8).toNat

def seek : Nat → State → Option State
  | 0,_ => none
  | k+1,s => if callAt s writeTarget then some s else step s >>= seek k

def toWrite (s : State) (w : Word) : Option State := do
  let src ← feed (s.regs 1).toNat (pair s w)
  seek 7000 src

def checkLine (s : State) (n : Nat) : Bool :=
  n ≤ 510 && s.regs 0 == 1 && (s.regs 2).toNat == (lineBytes n).length && bytesMatch s (lineBytes n)

/-- Keep everything after the first read request common to both startup checks. -/
def replayFrom (start : Option State) (w : Word) (plan : List Nat) : Option State := do
  let s ← start
  let t ← toWrite s w
  if checkLine t (sumOf w) then observedFinish plan t else none

/-- Replay a successful read, positive write acknowledgements and an exit request.
The low two bytes of w supply the file contents in little-endian order. -/
def verdict (b : ByteArray) (w : Word) (plan : List Nat) : Option State :=
  replayFrom (boot b) w plan

end Darwin.Stream
namespace Darwin.Stream
open Darwin.PairSum

inductive StartupPath : List (Nat × Event) → State → State → Prop where
  | reach {s t} (steps : run 4713 s = some t) : StartupPath [] s t
  | call {k e es s u t} (steps : run k s = some u) (args : accepts u e = true)
      (tail : StartupPath es (respond u e) t) : StartupPath ((k,e)::es) s t

theorem drive_sound (es : List (Nat × Event)) (s t : State) (ok : drive es s = some t) :
    StartupPath es s t := by
  induction es generalizing s with
  | nil => exact .reach ok
  | cons item es ih =>
    obtain ⟨k,e⟩ := item
    simp [drive,Option.bind_eq_some_iff] at ok
    obtain ⟨u,steps,args,tail⟩ := ok
    exact .call steps args (ih _ tail)

theorem seek_sound (n : Nat) (s t : State) (ok : seek n s = some t) :
    ∃ k < n, run k s = some t ∧ callAt t writeTarget = true := by
  induction n generalizing s with
  | zero => simp [seek] at ok
  | succ n ih =>
    rw [seek] at ok
    split at ok
    · rename_i here
      cases Option.some.inj ok
      exact ⟨0,by omega,rfl,here⟩
    · obtain ⟨u,st,tail⟩ := Option.bind_eq_some_iff.mp ok
      obtain ⟨k,lt,path,atWrite⟩ := ih u tail
      exact ⟨k+1,by omega,by simp [run,st,path],atWrite⟩

theorem feed_sound {a s : State} {buf : Nat} (ok : feed buf a = some s) :
    ReadPath buf a s := by
  simp [feed,Option.bind_eq_some_iff] at ok
  obtain ⟨eof,h1,⟨pc1,c1,fd1,p1,len1⟩,cl,h2,⟨pc2,c2,fd2⟩,h3,ptr⟩ := ok
  obtain ⟨a,ma⟩ := scan_sound _ _ _ _ _ h1
  obtain ⟨b,mb⟩ := scan_sound _ _ _ _ _ h2
  obtain ⟨c,mc⟩ := scan_sound _ _ _ _ _ h3
  exact ⟨eof,cl,a,pc1,c1,fd1,p1,len1,b,pc2,c2,fd2,c,ptr,
    fun i hi => (mc i hi).trans ((mb i hi).trans (ma i hi))⟩

theorem line_sound {t : State} {n : Nat} (ok : checkLine t n = true) :
    request t (lineBytes n) := by
  simp only [checkLine,Bool.and_eq_true,beq_iff_eq] at ok
  exact ⟨ok.1.1.2,ok.1.2,bytes_ok _ _ ok.2⟩

/-- The completion predicate records the obligations after the first write request. -/
def TraceWith (completion : List Nat → List (BitVec 8) → State → State → Prop)
    (moves : Nat → State → State → Prop) (budget : Nat) (route : State → State → Prop) (b : ByteArray) (w : Word) (plan : List Nat) (last : State) : Prop :=
  ∃ s src t,
    Startup.Result (init b) 0xc314 ∧
    route (init b) s ∧ callAt s readTarget = true ∧ s.regs 0 = 3 ∧
    s.regs 2 = 8 ∧
    ReadRequires privateCell 4096 s cell ∧
    ReadReturn privateCell 4096 107 s (pair s w) cell
      (.ok 2 [[w.extractLsb' 0 8,w.extractLsb' 8 8]]) ∧
    (∀ lib space err cell, CallContract lib Rows.read space err s (pair s w) cell
      (.ok 2 [[w.extractLsb' 0 8,w.extractLsb' 8 8]])) ∧
    moves (s.regs 1).toNat (pair s w) src ∧
    (∃ k < budget, run k src = some t ∧ callAt t writeTarget = true) ∧
    request t (lineBytes (sumOf w)) ∧
    (∀ n ≤ 510, request t (lineBytes n) → sumOf w = n) ∧
    completion plan (lineBytes (sumOf w)) t last

def TraceFor := TraceWith Completed

def EvidenceFor := TraceFor ReadPath 7000

def Evidence (b : ByteArray) (w : Word) (plan : List Nat) (last : State) : Prop :=
  EvidenceFor (StartupPath startup) b w plan last

def atReadRequest (s : State) : Bool :=
  callAt s readTarget && s.regs 0 == 3 && s.regs 2 == 8 && readReady s

theorem trace_with {completion : List Nat → List (BitVec 8) → State → State → Prop}
    {moves : Nat → State → State → Prop} {budget : Nat} {route : State → State → Prop} {b : ByteArray}
    {s t last : State} {w : Word} {plan : List Nat}
    (entryOk : prefixMatches (init b).code (init b).pc
      (Startup.words 0xd2986289 0xf2a00009) = true)
    (steps : route (init b) s) (rdy : atReadRequest s = true)
    (reach : ∃ u, moves (s.regs 1).toNat (pair s w) u ∧
      (∃ k < budget, run k u = some t) ∧ callAt t writeTarget = true)
    (check : checkLine t (sumOf w) = true)
    (done : request t (lineBytes (sumOf w)) → completion plan (lineBytes (sumOf w)) t last) :
    TraceWith completion moves budget route b w plan last := by
  simp [atReadRequest] at rdy
  obtain ⟨⟨⟨atRead,fd⟩,cap⟩,room⟩ := rdy
  obtain ⟨src,feedOk,⟨k,lt,runs⟩,called⟩ := reach
  have pre := read_ready s cap room
  have req := line_sound check
  refine ⟨s,src,t,Startup.file_sum_entry _ (matches_loaded _ _ _ entryOk),
    steps,atRead,fd,cap,pre,pair_return _ w cap pre,?_,feedOk,
    ⟨k,lt,runs,called⟩,req,?_,done req⟩
  · intro lib space err cell
    have len : 2 ≤ (s.regs 2).toNat := by rw [cap]; decide
    exact accepted_read s lib space err cell w len (Nat.le_trans (Nat.add_le_add_left len _) pre.fits)
  · intro n bound other
    exact unique_sum (by unfold sumOf; omega) bound req other

theorem finish_trace {moves : Nat → State → State → Prop} {budget : Nat} {route : State → State → Prop} {b : ByteArray}
    {s t last : State} {w : Word} {plan : List Nat}
    (entryOk : prefixMatches (init b).code (init b).pc
      (Startup.words 0xd2986289 0xf2a00009) = true)
    (steps : route (init b) s) (rdy : atReadRequest s = true)
    (reach : ∃ u, moves (s.regs 1).toNat (pair s w) u ∧
      (∃ k < budget, run k u = some t) ∧ callAt t writeTarget = true)
    (check : checkLine t (sumOf w) = true)
    (done : observedFinish plan t = some last) : TraceFor moves budget route b w plan last := by
  exact trace_with entryOk steps rdy reach check (fun req => complete req done)

theorem finish_evidence {route : State → State → Prop} {b : ByteArray}
    {s t last : State} {w : Word} {plan : List Nat}
    (entryOk : prefixMatches (init b).code (init b).pc
      (Startup.words 0xd2986289 0xf2a00009) = true)
    (steps : route (init b) s) (rdy : atReadRequest s = true)
    (reach : toWrite s w = some t) (check : checkLine t (sumOf w) = true)
    (done : observedFinish plan t = some last) : EvidenceFor route b w plan last := by
  simp [toWrite,Option.bind_eq_some_iff] at reach
  obtain ⟨src,feedOk,seekOk⟩ := reach
  obtain ⟨k,lt,runs,called⟩ := Darwin.Stream.seek_sound _ _ _ seekOk
  exact finish_trace (moves := ReadPath) (budget := 7000) entryOk steps rdy
    ⟨src,feed_sound feedOk,⟨k,lt,runs⟩,called⟩ check done

theorem verdict_sound (b : ByteArray) (w : Word) (plan : List Nat) (last : State)
    (ok : verdict b w plan = some last) : Evidence b w plan last := by
  simp [verdict,replayFrom,Option.bind_eq_some_iff] at ok
  obtain ⟨s,hboot,t,reach,check,done⟩ := ok
  simp [boot,guard,Option.bind_eq_some_iff] at hboot
  obtain ⟨pre,steps,⟨⟨atRead,fd⟩,cap⟩,room⟩ := hboot
  have h : atReadRequest s = true := by simp [atReadRequest,atRead,fd,cap,room]
  exact finish_evidence pre (Darwin.Stream.drive_sound _ _ _ steps) h reach check done
end Darwin.Stream
namespace Darwin.Stream
theorem false_claim_refused {t : State} {w : Word} {claim : Nat}
    (correct : checkLine t (sumOf w) = true) (different : sumOf w ≠ claim) :
    checkLine t claim = false := by
  cases bad : checkLine t claim with
  | false => rfl
  | true =>
    have h := line_sound bad
    have valid := line_sound correct
    simp only [checkLine,Bool.and_eq_true,decide_eq_true_eq] at bad
    exact (different (unique_sum (by unfold sumOf; omega) bad.1.1.1 valid h)).elim

theorem refused_at_output {b : ByteArray} {s t : State} {w : Word}
    (start : boot b = some s) (executes : toWrite s w = some t)
    (mismatch : checkLine t (sumOf w) = false) (plan : List Nat) :
    verdict b w plan = none := by
  simp [verdict,replayFrom,start,executes,mismatch]
end Darwin.Stream
