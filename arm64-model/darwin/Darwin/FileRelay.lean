-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileLookup

namespace Darwin.FileRelay
open A64 Darwin.Stream Darwin.FileOperands Darwin.FileLookup
open Darwin.StartupSearch Darwin.FileReport Darwin.Acknowledged
open Darwin.PairSum Darwin.WriteSearch Darwin.PositiveWrites
set_option maxHeartbeats 1400000

/-- Take an actual LDRB/STRB pair. Both addresses are full, non-wrapping
    natural addresses. A register loaded from missing memory cannot be
    used to justify the transfer of a byte. -/
def moveByte (src dst : Nat) (s : State) : Option State := do
  guard ((s.regs 11).toNat == src && (s.regs 10).toNat == dst)
  let u ← expect (.ldrPart 0 9 11 0) s
  expect (.strPart 0 9 10 0) u

theorem move_sound {src dst : Nat} {s t : State} {v : BitVec 8}
    (ok : moveByte src dst s = some t) (mapped : s.mem src = some v) :
    run 2 s = some t ∧ t.mem dst = some v ∧
      ∀ x, x ≠ dst → t.mem x = s.mem x := by
  simp [moveByte,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨⟨rfl,rfl⟩,u,fetch,save⟩ := ok
  obtain ⟨one,ldr⟩ := expect_sound fetch
  obtain ⟨two,str⟩ := expect_sound save
  have live : u.regs 9 = v.zeroExtend 64 := by
    rw [ldr]
    change load s 0 (s.regs 11 + 0) = _
    simp only [show ∀ w : Word, w + 0 = w from by intro w; simp]
    change BitVec.ofNat 64 (0 + (readByte s (s.regs 11 + 0)).toNat) = _
    simp [readByte,mapped] <;> rfl
  have eq : t = store (nextPc u) 0 (s.regs 10) (u.regs 9) := by
    rw [str]
    change store (nextPc u) 0 (u.regs 10 + 0) (u.regs 9) = _
    simp only [show ∀ w : Word, w + 0 = w from by intro w; simp,ldr]
    rfl
  have fits : (s.regs 10).toNat + (1 <<< (0 : Fin 4).val) ≤ 2^64 := by
    change (s.regs 10).toNat + 1 ≤ 2^64
    omega
  refine ⟨run_join one two,?_,?_⟩
  · rw [eq]
    refine (store_byte (nextPc u) 0 _ (u.regs 9) 0 fits (by decide)).trans ?_
    rw [live,BitVec.extractLsb'_setWidth_of_le (by decide)]
    simp
  · intro x different
    have out : x < (s.regs 10).toNat ∨ (s.regs 10).toNat + 1 ≤ x := by omega
    rw [eq,store_outside _ _ _ _ _ fits out,ldr]
    rfl

def Holds (s : State) (p : Nat) (a z : UInt8) :=
  s.mem p = some a.toBitVec ∧ s.mem (p+1) = some z.toBitVec

/-- The five loop instructions between transfers must preserve the
    first destination byte as well as the unread second source byte.
    Both frame checks start from the same state. -/
def movePair (n src : Nat) (s : State) : Option (State × Nat) := do
  let u ← scan src 2 n s
  let dst := (u.regs 10).toNat
  guard (dst != src+1)
  let v ← moveByte src dst u
  let w ← scan dst 1 5 v
  guard ((scan (src+1) 1 5 v).isSome)
  let t ← moveByte (src+1) (dst+1) w
  return (t,dst)

theorem pair_sound {n src dst : Nat} {s t : State} {a z : UInt8}
    (ok : movePair n src s = some (t,dst)) (live : Holds s src a z) :
    run (n+9) s = some t ∧ Holds t dst a z := by
  simp [movePair,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨u,start,diff,v,first,w,gap,other,x,last,rfl,rfl⟩ := ok
  obtain ⟨r0,before⟩ := scan_sound _ _ _ _ _ start
  obtain ⟨r1,stored,apart⟩ := move_sound first ((before 0 (by decide)).trans live.1)
  obtain ⟨r2,keep⟩ := scan_sound _ _ _ _ _ gap
  obtain ⟨y,second⟩ := Option.isSome_iff_exists.mp (Option.isSome_iff_ne_none.mpr other)
  obtain ⟨ry,protect⟩ := scan_sound _ _ _ _ _ second
  have same := Option.some.inj (ry.symm.trans r2)
  subst y
  have unread : w.mem (src+1) = some z.toBitVec := by
    refine (protect 0 (by decide)).trans ?_
    rw [apart _ (Ne.symm diff)]
    exact (before 1 (by decide)).trans live.2
  obtain ⟨r3,final,safe⟩ := move_sound last unread
  exact ⟨run_join r0 (run_join r1 (run_join r2 r3)),
    (safe _ (by omega)).trans ((keep 0 (by decide)).trans stored), final⟩

/-- After the second decimal pair store, follow both copy loops and
    require that the final pair is still live at stdout offsets 1, 2. -/
def deliver (dst : Nat) (t : State) : Option State := do
  let (u,tmp) ← movePair 943 dst t
  let (v,out) ← movePair 2370 tmp u
  let w ← scan out 2 469 v
  guard (out == (w.regs 1).toNat+1)
  return w

def Route (dst : Nat) (a z : UInt8) (t w : State) : Prop :=
  ∃ u tmp v out, Holds t dst a z ∧
    movePair 943 dst t = some (u,tmp) ∧ Holds u tmp a z ∧
    movePair 2370 tmp u = some (v,out) ∧ Holds v out a z ∧
    scan out 2 469 v = some w ∧ out = (w.regs 1).toNat+1 ∧ Holds w out a z

theorem deliver_sound {dst : Nat} {a z : UInt8} {t w : State}
    (ok : deliver dst t = some w) (live : Holds t dst a z) :
    run 3800 t = some w ∧ Route dst a z t w := by
  simp [deliver,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨u,tmp,left,v,right,tail⟩ := ok
  obtain ⟨r1,h1⟩ := pair_sound left live
  obtain ⟨r2,h2⟩ := pair_sound right h1
  obtain ⟨r3,frame⟩ := scan_sound _ _ _ _ _ tail
  exact ⟨run_join (run_join r1 r2) r3,
    u,tmp,v,_,live,left,h1,right,h2,tail,rfl,
    (frame 0 (by decide)).trans h2.1, (frame 1 (by decide)).trans h2.2⟩

def check (b : ByteArray) (lo hi : BitVec 8) : Option Nat := do
  let q ← FileKernel.afterAdd b lo hi
  let n := (q.regs 0).toNat
  let (t,dst) ← walk b q
  let w ← deliver dst t
  guard ((w.code w.pc.toNat).isNone && callAt w writeTarget && checkLine w n &&
    (schedules (lineBytes n).length).all fun plan => (observedDynamic plan w).isSome)
  return n

theorem check_sound {b : ByteArray} {lo hi : BitVec 8} {n : Nat}
    (ok : check b lo hi = some n) :
    n = lo.toNat + hi.toNat ∧ FileKernel.follow b lo hi = some n ∧
    report b [lo,hi] = some (stdout n) ∧
    ∃ q t dst a z w, FileKernel.afterAdd b lo hi = some q ∧
      Path b q t n dst a z ∧ run 3073 q = some t ∧
      Route dst a z t w ∧ run 3800 t = some w ∧
      seekBoundary (fun x => callAt x writeTarget) 7016 q = some w ∧
      request w (stdout n) := by
  simp [check,guard,Option.bind_eq_some_iff] at ok
  obtain ⟨q,entry,t,dst,path,w,send,⟨missing,hit,line,all⟩,rfl⟩ := ok
  obtain ⟨steps,a,z,live,mapped⟩ := walk_sound path
  obtain ⟨tail,route⟩ := deliver_sound send (show Holds t dst a z from mapped)
  have found := seek_complete (ok := fun x => callAt x writeTarget)
    (show 3073 + 3800 < 7016 by decide) (run_join steps tail) missing hit
  have previous : FileKernel.follow b lo hi = some (q.regs 0).toNat := by
    change seekBoundary _ (7136-120) q = some w at found
    simp [FileKernel.follow,entry,found,line,guard,Option.isSome_iff_ne_none]
    rw [if_pos all]
    rfl
  obtain ⟨value,out,_⟩ := FileKernel.follow_sound previous
  have req := line_sound line
  rw [decimal_utf8 _ (line_bound line)] at req
  exact ⟨value,previous,out,q,t,dst,a,z,w,entry,live,steps,route,tail,found,req⟩

end Darwin.FileRelay
