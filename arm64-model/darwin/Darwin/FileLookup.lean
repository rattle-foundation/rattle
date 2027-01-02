-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileKernel

namespace Darwin.FileDigits
open A64 Darwin.Stream Darwin.Decimal

/-- Check the 100 two-digit rows in the fixture's literal data. An
    absent byte fails the check, including at the end of the table. -/
def table (b : ByteArray) (off : Nat) :=
  (List.range 100).all fun n =>
    b[off+2*n]? == some (UInt8.ofNat (48+n/10)) &&
    b[off+2*n+1]? == some (UInt8.ofNat (48+n%10))

theorem row {b : ByteArray} {off : Nat} (ok : table b off = true)
    (n : Nat) (h : n < 100) :
    b[off+2*n]? = some (UInt8.ofNat (48+n/10)) ∧
    b[off+2*n+1]? = some (UInt8.ofNat (48+n%10)) := by
  have pass := List.all_eq_true.mp ok n (List.mem_range.mpr h)
  simpa only [Bool.and_eq_true, beq_iff_eq] using pass

private theorem division (x : Word) :
    (x / 100).toNat = x.toNat / 100 ∧
    (x - (x / 100) * 100).toNat = x.toNat % 100 := by
  have quot : (x / 100).toNat = x.toNat / 100 := rfl
  refine ⟨quot,?_⟩
  rw [BitVec.toNat_sub,BitVec.toNat_mul,quot,show (100 : Word).toNat = 100 by rfl]
  omega

/-- The two words at file offset 0x1315c in the example. The quotient
    and remainder are computed using the actual UDIV and MSUB semantics. -/
theorem hundred (s : State)
    (code : loaded s.code s.pc [0x9ac10802,0x9b018040])
    (den : s.regs 1 = 100) :
    ∃ t, run 2 s = some t ∧ t.mem = s.mem ∧ t.code = s.code ∧
      (t.regs 2).toNat = (s.regs 0).toNat / 100 ∧
      (t.regs 0).toNat = (s.regs 0).toNat % 100 := by
  obtain ⟨a,b,_⟩ := code
  have da : decode 0x9ac10802 = some (.udiv 2 0 1) := by decide
  have db : decode 0x9b018040 = some (.msub 0 2 1 0) := by decide
  let p := exec s (.udiv 2 0 1)
  rw [run_of_decode 1 a da rfl, run_of_decode (s := p) 0 b db rfl]
  refine ⟨_,rfl,rfl,rfl,?_⟩
  change (s.regs 0 / s.regs 1).toNat = _ ∧
    (s.regs 0 - (s.regs 0 / s.regs 1) * s.regs 1).toNat = _
  rw [den]
  exact division _

/-- When the three-digit branch is taken, the quotient gives the first
    digit. The two bytes at the remainder's row give exactly the tail.
    This is about the file bytes, not yet their runtime mapping. -/
theorem digits {b : ByteArray} {off : Nat} (valid : table b off = true)
    (s : State) (code : loaded s.code s.pc [0x9ac10802,0x9b018040])
    (den : s.regs 1 = 100) (h : 100 ≤ (s.regs 0).toNat)
    (bound : (s.regs 0).toNat ≤ 510) :
    ∃ t a z, run 2 s = some t ∧ 1 ≤ (t.regs 2).toNat ∧ (t.regs 2).toNat ≤ 5 ∧
      b[off+2*(t.regs 0).toNat]? = some a ∧
      b[off+2*(t.regs 0).toNat+1]? = some z ∧
      decimal (s.regs 0).toNat = [48+(t.regs 2).toNat,a.toNat,z.toNat] := by
  obtain ⟨t,steps,_,_,q,r⟩ := hundred s code den
  have lt : (t.regs 0).toNat < 100 := by omega
  obtain ⟨a,z⟩ := row valid _ lt
  refine ⟨t,_,_,steps,by omega,by omega,a,z,?_⟩
  have digit (v : Nat) (hv : v < 10) : (UInt8.ofNat (48+v)).toNat = 48+v := by
    change (48+v) % 256 = 48+v
    omega
  rw [digit _ (by omega : (t.regs 0).toNat / 10 < 10),
    digit _ (by omega : (t.regs 0).toNat % 10 < 10)]
  rw [q,r,decimal,if_neg (by omega),if_neg (by omega)]
  rfl

end Darwin.FileDigits

namespace Darwin.FileLookup
open A64 Darwin.Stream Darwin.FileOperands Darwin.FileDigits
open Darwin.FileReport Darwin.StartupSearch Darwin.PositiveWrites Darwin.WriteSearch
open Darwin.PairSum Darwin.ReadSearch Darwin.Selected Darwin.Write
set_option maxHeartbeats 1100000

/-- One observed byte transfer. The load and store have to be the
    fetched instructions, and the seven intervening steps preserve X9. -/
def copy (off keep : Nat) (v : UInt8) (s : State) : Option (State × Nat) := do
  guard (s.mem (base+off) == some v.toBitVec)
  let r ← fetch9 (base+off) s
  let p ← carry keep 9 9 7 r
  let t ← expect (.strPart 0 9 0 0) p
  return (t,(p.regs 0).toNat)

def Copied (off keep dst : Nat) (v : UInt8) (s t : State) : Prop :=
  ∃ r p, (s.regs 0).toNat = base+off ∧ s.mem (base+off) = some v.toBitVec ∧
    fetch9 (base+off) s = some r ∧ r.regs 9 = v.toBitVec.zeroExtend 64 ∧
    carry keep 9 9 7 r = some p ∧ p.regs 9 = r.regs 9 ∧
    (p.regs 0).toNat = dst ∧ expect (.strPart 0 9 0 0) p = some t ∧
    t.mem dst = some v.toBitVec

theorem copied {off keep dst : Nat} {v : UInt8} {s t : State}
    (ok : copy off keep v s = some (t,dst)) :
    run 9 s = some t ∧ Copied off keep dst v s t ∧
    (keep < dst → t.mem keep = s.mem keep) := by
  simp [copy,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨mapped,r,load,p,gap,u,save,rfl,rfl⟩ := ok
  obtain ⟨first,x,_,mem⟩ := fetch9_sound load mapped
  obtain ⟨mid,same,_,untouched⟩ := carry_sound gap
  obtain ⟨last,stored⟩ := expect_sound save
  have addr : (s.regs 0).toNat = base+off := by
    simp [fetch9,guard,Option.bind_eq_some_iff] at load
    exact load.1
  have eq : u = store (nextPc p) 0 (p.regs 0) (p.regs 9) := by
    rw [stored]
    change store (nextPc p) 0 (p.regs 0 + 0) (p.regs 9) = _
    simp
  have fits : (p.regs 0).toNat + (1 <<< (0 : Fin 4).val) ≤ 2^64 := by
    change (p.regs 0).toNat + 1 ≤ 2^64
    omega
  refine ⟨run_join (run_join first mid) last,
    ⟨r,p,addr,mapped,load,x,gap,same,rfl,save,?_⟩,?_⟩
  · rw [eq]
    refine (store_byte (nextPc p) 0 _ (p.regs 9) 0 fits (by decide)).trans ?_
    rw [same,x]
    rw [BitVec.extractLsb'_setWidth_of_le (by decide)]
    simp
  · intro h
    rw [eq,store_outside _ _ _ _ _ fits (.inl h)]
    exact (untouched 0 (by decide)).trans (congrFun mem keep)

/-- The two digits have distinct source and destination addresses, even
    when their values are equal. -/
def both (off : Nat) (a z : UInt8) (s : State) : Option (State × Nat) := do
  let (u,dst) ← copy off 0 a s
  let w ← scan dst 1 18 u
  let (t,last) ← copy (off+1) dst z w
  guard (last == dst+1)
  return (t,dst)

def Both (off dst : Nat) (a z : UInt8) (s t : State) : Prop :=
  ∃ u w, Copied off 0 dst a s u ∧ run 18 u = some w ∧
    Copied (off+1) dst (dst+1) z w t ∧
    t.mem dst = some a.toBitVec ∧ t.mem (dst+1) = some z.toBitVec

theorem both_sound {off dst : Nat} {a z : UInt8} {s t : State}
    (ok : both off a z s = some (t,dst)) :
    run 36 s = some t ∧ Both off dst a z s t := by
  simp [both,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨u,d,one,w,gap,v,last,two,adj,rfl,rfl⟩ := ok
  change last = d+1 at adj
  subst last
  obtain ⟨left,lc,_⟩ := copied one
  obtain ⟨mid,preserved⟩ := scan_sound _ _ _ _ _ gap
  obtain ⟨right,rc,untouched⟩ := copied two
  refine ⟨run_join (run_join left mid) right,u,w,lc,mid,rc,?_,?_⟩
  · rw [untouched (by omega)]
    refine (preserved 0 (by decide)).trans ?_
    obtain ⟨_,_,_,_,_,_,_,_,_,_,e⟩ := lc
    exact e
  · obtain ⟨_,_,_,_,_,_,_,_,_,_,e⟩ := rc
    exact e

def divWords : List (BitVec 32) := [0x9ac10802,0x9b018040]
def offsetFor (r : Nat) := 0x82c0 + 2*r

/-- Only the three-digit branch of the original unoptimized example.
    Use the executed remainder to choose a row. No caller-supplied
    intermediate register, address, digit or step count. -/
def walk (b : ByteArray) (q : State) : Option (State × Nat) := do
  let n := (q.regs 0).toNat
  guard (decide (100 ≤ n ∧ n ≤ 510) && table b 0x82c0)
  let s ← run 3001 q
  guard ((s.regs 0 == q.regs 0) && (s.regs 1 == 100) && prefixMatches s.code s.pc divWords)
  let r ← run 2 s
  let off := offsetFor (r.regs 0).toNat
  let a ← b[off]?
  let z ← b[off+1]?
  let u ← run 34 r
  both off a z u

def Path (b : ByteArray) (q t : State) (n dst : Nat) (a z : UInt8) : Prop :=
  ∃ s r u,
    run 3001 q = some s ∧ (s.regs 0).toNat = n ∧ s.regs 1 = 100 ∧
    loaded s.code s.pc divWords ∧ run 2 s = some r ∧
    (r.regs 0).toNat = n%100 ∧ (r.regs 2).toNat = n/100 ∧
    b[offsetFor (n%100)]? = some a ∧ b[offsetFor (n%100)+1]? = some z ∧
    Darwin.Decimal.decimal n = [48+n/100,a.toNat,z.toNat] ∧
    run 34 r = some u ∧ Both (offsetFor (n%100)) dst a z u t

theorem walk_sound {b : ByteArray} {q t : State} {dst : Nat} (ok : walk b q = some (t,dst)) :
    run 3073 q = some t ∧ ∃ a z, Path b q t (q.regs 0).toNat dst a z ∧
      t.mem dst = some a.toBitVec ∧ t.mem (dst+1) = some z.toBitVec := by
  simp [walk,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨lo,hi,tab⟩,s,before,⟨input,den,words⟩,r,divide,a,first,z,second,
    u,toLoad,done⟩ := ok
  have code := matches_loaded _ _ _ words
  obtain ⟨w,runW,_,_,quot,rem⟩ := hundred s code den
  have ew := Option.some.inj (runW.symm.trans divide)
  subst w
  rw [input] at quot rem
  obtain ⟨p,x,y,runP,_,_,ax,zy,dec⟩ := digits tab s code den
    (by rw [input]; exact lo) (by rw [input]; exact hi)
  have ep := Option.some.inj (runP.symm.trans divide)
  subst p
  unfold offsetFor at first second
  have ex := Option.some.inj (ax.symm.trans first)
  subst x
  have ey := Option.some.inj (zy.symm.trans second)
  subst y
  rw [input,quot] at dec
  obtain ⟨copySteps,result⟩ := both_sound done
  rw [rem] at result first second
  refine ⟨run_join (run_join before divide) (run_join toLoad copySteps),
    a,z,⟨s,r,u,before,congrArg BitVec.toNat input,den,code,divide,rem,quot,first,second,dec,toLoad,result⟩,?_⟩
  obtain ⟨_,_,_,_,_,h⟩ := result
  exact h

end Darwin.FileLookup
