-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Failure
import Darwin.Read

/-! The stage-a read site differs from the two write sites only in the import offset. The proof uses them for both instruction
fetch and the embedded errno table. See WRITE.md for the extraction and assumptions. -/

open A64 Darwin.Call
set_option maxRecDepth 4096

namespace Darwin.Write

def stageWriteSlot : Reloc := ⟨0xd2880310,0xf2a06e30,0x4018,0x371,0x3714018,by decide,by decide,by decide⟩

def errorSlot : Reloc :=
  ⟨0xd2880110,0xf2a06e30,0x4008,0x371,0x3714008,by decide,by decide,by decide⟩
-- Reference table from ethaenall, Foundation #842 (5dcec99d13d1), Apache-2.0.
def reference : List (BitVec 8) := [
  0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 35,
  12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
  24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 11,
  115, 114, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97,
  98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109,
  110, 111, 40, 36, 112, 113, 39, 11, 87, 122, 116, 66,
  71, 71, 71, 71, 71, 37, 38, 22, 13, 13, 5, 5,
  75, 8, 8, 8, 8, 125, 43, 42, 84, 61, 74, 72,
  61, 67, 63, 60, 71, 62, 95, 38, 131, 130, 105, 1]
def stageBytes : List (BitVec 8) := [
  253, 123, 191, 169, 253, 3, 0, 145, 9, 0, 158, 210,
  233, 255, 175, 242, 95, 0, 9, 235, 66, 144, 137, 154,
  16, 3, 136, 210, 48, 110, 160, 242, 112, 3, 16, 139,
  16, 2, 64, 249, 0, 2, 63, 214, 31, 4, 0, 177,
  33, 5, 0, 84, 16, 1, 136, 210, 48, 110, 160, 242,
  112, 3, 16, 139, 16, 2, 64, 249, 0, 2, 63, 214,
  0, 0, 64, 185, 31, 172, 1, 241, 8, 4, 0, 84,
  73, 0, 0, 16, 28, 0, 0, 20, 0, 1, 2, 3,
  4, 5, 6, 7, 8, 9, 10, 35, 12, 13, 14, 15,
  16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27,
  28, 29, 30, 31, 32, 33, 34, 11, 115, 114, 88, 89,
  90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101,
  102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 40, 36,
  112, 113, 39, 11, 87, 122, 116, 66, 71, 71, 71, 71,
  71, 37, 38, 22, 13, 13, 5, 5, 75, 8, 8, 8,
  8, 125, 43, 42, 84, 61, 74, 72, 61, 67, 63, 60,
  71, 62, 95, 38, 131, 130, 105, 1, 41, 1, 0, 139,
  32, 1, 64, 57, 224, 3, 0, 203, 253, 123, 193, 168,
  192, 3, 95, 214]

def little (x : BitVec 32) : List (BitVec 8) :=
  [x.extractLsb' 0 8, x.extractLsb' 8 8, x.extractLsb' 16 8, x.extractLsb' 24 8]

inductive Op where
  | write
  | read

def readSlot : Reloc := ⟨0xd2880210,0xf2a06e30,0x4010,0x371,0x3714010,by decide,by decide,by decide⟩

def Op.slot : Op → Reloc
  | .write => stageWriteSlot
  | .read => readSlot

def Op.bytes : Op → List (BitVec 8)
  | .write => stageBytes
  | .read => stageBytes.set 25 2

/-- The IO import and the errno accessor move together. These choices are
    specific to the compact, byte-table stubs in the two linked layouts. -/
inductive Placement where
  | original
  | moved

def Placement.io : Placement → Op → Reloc
  | .original, op => op.slot
  | .moved, .read => ⟨0xd2900210,0xf2a06e30,0x8010,0x371,0x3718010,by decide,by decide,by decide⟩
  | .moved, .write => ⟨0xd2900310,0xf2a06e30,0x8018,0x371,0x3718018,by decide,by decide,by decide⟩

abbrev Placement.errno : Placement → Reloc
  | .original => errorSlot
  | .moved => ⟨0xd2900110,0xf2a06e30,0x8008,0x371,0x3718008,by decide,by decide,by decide⟩

abbrev Placement.bytes : Placement → Op → List (BitVec 8)
  | .original, op => op.bytes
  | .moved, op => (op.bytes.set 26 0x90).set 54 0x90

variable {place : Placement}

def prefixWords (op : Op) (place : Placement := .original) : List (BitVec 32) :=
  frameWords ++ words ++ callWords (place.io op) ++ checkWords .compact ++ callWords place.errno ++
  [0xb9400000] ++ guardWords ++ addressWords

def suffixWords : List (BitVec 32) := lookupWords ++ [negateWord] ++ returnWords

theorem image_match (op : Op) (place : Placement := .original) :
    (place.bytes op) = (prefixWords op place).flatMap little ++ reference ++ suffixWords.flatMap little := by
  cases place <;> cases op <;> decide

def mapped (op : Op) (s : State) (place : Placement := .original) : Prop :=
  ∀ i : Nat, i < 220 → s.mem (s.pc.toNat + i) = (place.bytes op)[i]?

variable {op : Op}

theorem mapped_byte {s : State} (image : mapped op s place) {e : Nat} (inRange : e < 108) :
    s.mem (s.pc.toNat + 92 + e) = reference[e]? := by
  rw [Nat.add_assoc,image _ (by omega),image_match op place]
  have len : ((prefixWords op place).flatMap little).length = 92 := by
    cases place <;> cases op <;> decide
  rw [List.append_assoc,List.getElem?_append_right (by omega),len,Nat.add_sub_cancel_left,
    List.getElem?_append_left (show e < reference.length from inRange)]

def linuxResult (e : Nat) : Word :=
  if 107 < e then BitVec.ofNat 64 e
  else BitVec.ofNat 64 (reference[e]?.getD 0).toNat

theorem table_binding {s w : State} (image : mapped op s place)
    (bound : s.pc.toNat + 220 ≤ 2^64) (pc : w.pc = s.pc + 72)
    (unchanged : ∀ i, s.pc.toNat + 92 ≤ i → i < s.pc.toNat + 200 → w.mem i = s.mem i)
    (e : Nat) : translated w e = linuxResult e := by
  unfold translated linuxResult
  split
  · rfl
  · have he : e < 108 := by omega
    have addr : (w.pc + 20 + BitVec.ofNat 64 e).toNat = s.pc.toNat + 92 + e := by
      rw [pc,BitVec.add_assoc s.pc,show (72 : Word) + 20 = 92 by decide,
          BitVec.toNat_add,BitVec.toNat_add,show (92 : Word).toNat = 92 by rfl,
          BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega),Nat.mod_eq_of_lt (by omega),
          Nat.mod_eq_of_lt (by omega)]
    rw [readByte,addr,unchanged _ (by omega) (by omega),mapped_byte image he]
    cases reference[e]? <;> rfl

def pack : List (BitVec 8) → List (BitVec 32)
  | a::b::c::d::xs => (d ++ c ++ b ++ a) :: pack xs
  | _ => []

theorem word_match (op : Op) (place : Placement := .original) : pack (place.bytes op) = prefixWords op place ++ pack reference ++ suffixWords := by
  cases place <;> cases op <;> decide

theorem split_loaded {code : Nat → Option (BitVec 32)} {pc : Word}
    {xs ys : List (BitVec 32)} (h : loaded code pc (xs ++ ys)) :
    loaded code pc xs ∧ loaded code (pc + BitVec.ofNat 64 (4 * xs.length)) ys := by
  induction xs generalizing pc with
  | nil =>
    simpa [loaded] using h
  | cons x xs ih =>
    rw [List.cons_append,loaded] at h
    obtain ⟨a,b⟩ := ih h.2
    refine ⟨⟨h.1,a⟩,?_⟩
    rw [List.length_cons,Nat.mul_succ,Nat.add_comm,BitVec.ofNat_add,← BitVec.add_assoc]
    exact b

structure Sections (op : Op) (s : State) (place : Placement := .original) : Prop where
  enter : loaded s.code s.pc (frameWords ++ words ++ callWords (place.io op))
  test : loaded s.code (s.pc+44) (checkWords .compact)
  accessor : loaded s.code (s.pc+52) (callWords place.errno)
  exitPair : loaded s.code (s.pc+212) returnWords
  tail : ∀ w : State, w.pc = s.pc+72 → w.code = s.code → Tail w

theorem sections_at {s : State} (fetch : loaded s.code s.pc (pack (place.bytes op))) : Sections op s place := by
  rw [word_match op place,prefixWords,suffixWords] at fetch
  obtain ⟨before,finish⟩ := split_loaded fetch
  obtain ⟨initial,_⟩ := split_loaded before
  obtain ⟨head,adr⟩ := split_loaded initial
  obtain ⟨head,guard⟩ := split_loaded head
  obtain ⟨head,cell⟩ := split_loaded head
  obtain ⟨head,acc⟩ := split_loaded head
  obtain ⟨entry,test⟩ := split_loaded head
  change loaded s.code (s.pc+200) (lookupWords ++ [negateWord] ++ returnWords) at finish
  obtain ⟨lookupNeg,restorePair⟩ := split_loaded finish
  obtain ⟨lookup,neg⟩ := split_loaded lookupNeg
  rw [BitVec.add_assoc] at restorePair neg
  refine ⟨entry,test,acc,restorePair,?_⟩
  intro w pc code
  constructor <;> rw [pc,code] <;> try rw [BitVec.add_assoc]
  · exact cell.1
  · exact guard
  · exact adr
  · exact lookup
  · exact neg.1
  · exact restorePair

theorem sections {s : State} (fetch : loaded s.code s.pc (pack op.bytes)) : Sections op s :=
  sections_at (place := .original) (op := op) fetch

/-- An external caller supplies the file offset, operation and placement.
    No search for bytes or inference of a symbol binding. -/
def stubBytes (image : ByteArray) (start : Nat) :=
  (image.extract start (start+220)).data.toList.map UInt8.toBitVec

def matchesStub (image : ByteArray) (start : Nat) (op : Op) (place : Placement) : Bool :=
  decide (start + 220 ≤ image.size ∧ stubBytes image start = place.bytes op)

/-- Connect a checked file slice to the instruction sections and the data
    mapping. The caller still supplies the loader and fetch assumptions. -/
theorem matched_sections {image : ByteArray} {start : Nat} {s : State}
    (ok : matchesStub image start op place = true)
    (fetch : loaded s.code s.pc (pack (stubBytes image start)))
    (data : ∀ i : Nat, i < 220 → s.mem (s.pc.toNat + i) = (stubBytes image start)[i]?) :
    start + 220 ≤ image.size ∧ Sections op s place ∧ mapped op s place := by
  obtain ⟨bound,eq⟩ := of_decide_eq_true ok
  rw [eq] at fetch data
  exact ⟨bound,sections_at fetch,data⟩

theorem preserved_below {s t u : State} {space err e i : Nat} {lib : Nat → Prop}
    {addr : Word} (sp : t.sp = s.sp - 16) (mem : t.mem = (framed s).mem)
    (reply : CallContract lib Rows.write space err t u addr (.err e))
    (below : i + 16 + space < s.sp.toNat) (privateFree : ¬lib i) :
    u.mem i = s.mem i := by
  have hp : t.sp.toNat + 16 = s.sp.toNat := by
    rw [sp,BitVec.toNat_sub,show (16 : Word).toNat = 16 by rfl]; omega
  rw [write_preserves_program_mem reply i (Or.inl (by omega)) privateFree,
      mem,frame_other (by omega) i (Or.inl (by omega))]

def inTable (s : State) (i : Nat) : Prop := s.pc.toNat+92 ≤ i ∧ i < s.pc.toNat+200
def inSlot (s : State) (i : Nat) (place : Placement := .original) : Prop :=
  (slotAddr place.errno s).toNat ≤ i ∧ i < (slotAddr place.errno s).toNat+8

structure LoadedIO (op : Op) (s : State) (space : Nat) (lib : Nat → Prop)
    (place : Placement := .original) : Prop where
  instructions : loaded s.code s.pc (pack (place.bytes op))
  data : mapped op s place
  bounded : s.pc.toNat + 220 + 16 + space ≤ s.sp.toNat
  slotSpace : (slotAddr place.errno s).toNat + 8 + 16 + space ≤ s.sp.toNat
  callSpace : (slotAddr (place.io op) s).toNat + 8 + 16 ≤ s.sp.toNat
  saved : ∀ i, (s.sp-16).toNat ≤ i → i < s.sp.toNat → ¬lib i
  shared : ∀ i, inTable s i ∨ inSlot s i place → ¬lib i

abbrev LoadedStage (s : State) (space : Nat) (lib : Nat → Prop) := LoadedIO .write s space lib

def restored (s y : State) (result : Word) : Prop :=
  y.pc = s.regs 30 ∧ y.sp = s.sp ∧ y.regs 29 = s.regs 29 ∧ y.regs 30 = s.regs 30 ∧
  y.regs 0 = result

theorem stage_transfer {s : State} {space : Nat} {lib : Nat → Prop}
    (image : LoadedIO op s space lib place) (ready : Requires s (space+16)) :
    ∃ t, run 11 s = some t ∧ Requires t space ∧ t.pc = readMem s (slotAddr (place.io op) s) ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      (∀ u err addr n filled, CallContract lib Rows.write space err t u addr (.ok n filled) →
        n ≤ (s.regs 2).toNat ∧ n ≤ 0x7ffff000 ∧
        ∃ y, run 4 u = some y ∧ restored s y (BitVec.ofNat 64 n)) ∧
      (∀ u err addr e, CallContract lib Rows.write space err t u addr (.err e) →
        addr.toNat + 4 ≤ 2^64 →
        ∃ v, run 7 u = some v ∧ v.pc = readMem s (slotAddr place.errno s) ∧
          v.regs 30 = s.pc + 72 ∧ v.sp = t.sp ∧
          ∀ w, ErrorReturn v w addr → (∀ i, inTable s i → w.mem i = v.mem i) →
            ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧
              restored s y (-linuxResult e)) := by
  have code := sections_at image.instructions
  obtain ⟨t,runT,r,target,lr,x,y,len,sp,mem,tc,base⟩ :=
    write_entry code.enter ready image.callSpace rfl
  refine ⟨t,runT,r,target,x,y,len,?_,?_⟩
  · obtain ⟨z,rz,_,_,_,_,_,success⟩ :=
      write_success code.enter code.test code.exitPair ready image.callSpace rfl
    have eq := Option.some.inj (runT.symm.trans rz)
    subst z
    intro u err addr n filled reply
    have empty : filled = [] := by
      have shape := reply.result.2.1
      rw [write_filledBuffers_empty] at shape
      cases filled with
      | nil => rfl
      | cons => exact False.elim shape
    subst filled
    exact success u lib err n addr image.saved reply
  intro u err addr e reply fit
  have pc := reply.pc.trans lr
  have uc := reply.code.trans tc
  have h : loaded u.code u.pc (checkWords .compact) := by rw [uc,pc]; exact code.test
  have c : loaded u.code (u.pc+8) (callWords place.errno) := by
    rw [uc,pc,BitVec.add_assoc]; exact code.accessor
  have bound := image.bounded
  have room := image.slotSpace
  obtain ⟨v,rv,vp,vl,vs,vc,vm,finish⟩ :=
    failed_write sp mem r.spAligned (by omega) (by rw [sp];exact image.saved) reply h c fit
  rw [pc,BitVec.add_assoc] at vl
  refine ⟨v,rv,?_,vl,vs,?_⟩
  · rw [vp,base]
    change readMem u (slotAddr place.errno s) = _
    apply read_same
    intro k hk
    rw [BitVec.toNat_add,Nat.mod_eq_of_lt (by omega)]
    apply preserved_below sp mem reply (by omega)
    exact image.shared _ (Or.inr (by unfold inSlot;omega))
  intro w ret ro
  have wp : w.pc = s.pc + 72 := ret.pc.trans vl
  have tail := code.tail w wp (ret.code.trans (vc.trans tc))
  obtain ⟨z,rz,pz,sz,fz,lz,az⟩ := finish w ret tail
  refine ⟨z,rz,pz,sz,fz,lz,?_⟩
  rw [az,table_binding image.data (by omega) wp]
  intro i lo hi
  rw [ro i ⟨lo,hi⟩,vm]
  exact preserved_below sp mem reply (by omega) (image.shared i (Or.inl ⟨lo,hi⟩))

theorem stage_write {s : State} {space : Nat} {lib : Nat → Prop}
    (image : LoadedIO .write s space lib place) (ready : Requires s (space+16)) :
    ∃ t, run 11 s = some t ∧ Requires t space ∧ t.pc = readMem s (slotAddr (place.io .write) s) ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      (∀ u err addr n filled, CallContract lib Rows.write space err t u addr (.ok n filled) →
        n ≤ (s.regs 2).toNat ∧ n ≤ 0x7ffff000 ∧
        ∃ y, run 4 u = some y ∧ restored s y (BitVec.ofNat 64 n)) ∧
      (∀ u err addr e, CallContract lib Rows.write space err t u addr (.err e) →
        addr.toNat + 4 ≤ 2^64 →
        ∃ v, run 7 u = some v ∧ v.pc = readMem s (slotAddr place.errno s) ∧
          v.regs 30 = s.pc + 72 ∧ v.sp = t.sp ∧
          ∀ w, ErrorReturn v w addr → (∀ i, inTable s i → w.mem i = v.mem i) →
            ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧
              restored s y (-linuxResult e)) := by
  exact stage_transfer (op := .write) image ready

/-- Exclude the requested output range as well as library-private memory when
reusing the common frame and error path. The second register is capped at entry. -/
def exceptOutput (s : State) (lib : Nat → Prop) (a : Nat) : Prop :=
  lib a ∨ inBuffer a ⟨s.regs 1,(s.regs 2).toNat⟩

theorem read_frame {s t u : State} {lib : Nat → Prop} {space err : Nat} {addr : Word}
    {reply : Reply} (h : CallContract lib Rows.read space err t u addr reply)
    (buf : t.regs 1 = s.regs 1) (len : (t.regs 2).toNat ≤ (s.regs 2).toNat)
    (a : Nat) (stack : a < t.sp.toNat - space ∨ t.sp.toNat ≤ a)
    (protectedByte : ¬ exceptOutput s lib a) : u.mem a = t.mem a := by
  have notLib : ¬ lib a := fun ha => protectedByte (.inl ha)
  have outside : ¬ inBuffer a ⟨s.regs 1,(s.regs 2).toNat⟩ := fun ha => protectedByte (.inr ha)
  apply read_outside h a stack notLib
  simp only [inBuffer] at outside
  rw [buf]
  omega

/-- The compact success tail does not change the bytes reported by the read. -/
theorem success_memory {u y : State}
    (check : loaded u.code u.pc (checkWords .compact))
    (exitPair : loaded u.code (branchTarget19 (u.pc+4) Shape.compact.imm) returnWords)
    (aligned : u.sp.toNat % 16 = 0) (small : (u.regs 0).toNat ≤ 0x7ffff000)
    (runs : run 4 u = some y) : y.mem = u.mem := by
  obtain ⟨w,r,p,c,m,sp,_⟩ := branch check small
  have ret : loaded w.code w.pc returnWords := by rw [c,p]; exact exitPair
  have align : w.sp.toNat % 16 = 0 := by rw [sp]; exact aligned
  have da : decode 0xa8c17bfd#32 = some (.ldp 29 30 31 1 2) := by decide
  have db : decode 0xd65f03c0#32 = some (.ret 30) := by decide
  have ok : spFault w (.ldp 29 30 31 1 2) = false := by simp [spFault,baseOf,align]
  have run2 : run 2 w = some y := (follow r 2).symm.trans runs
  rw [advance 1 ret.1 da ok,advance (s:=exec w (.ldp 29 30 31 1 2)) 0 ret.2.1 db rfl] at run2
  have eq : exec (exec w (.ldp 29 30 31 1 2)) (.ret 30) = y := Option.some.inj run2
  subst y
  exact m

theorem stage_read {s : State} {space : Nat} {lib : Nat → Prop}
    (image : LoadedIO .read s space (exceptOutput s lib) place) (ready : Requires s (space+16)) :
    ∃ t, run 11 s = some t ∧ Requires t space ∧ t.pc = readMem s (slotAddr (place.io .read) s) ∧
      t.regs 0 = s.regs 0 ∧ t.regs 1 = s.regs 1 ∧
      (t.regs 2).toNat = min (s.regs 2).toNat 0x7ffff000 ∧
      (∀ u err addr n filled, CallContract lib Rows.read space err t u addr (.ok n filled) →
        n ≤ (s.regs 2).toNat ∧ n ≤ 0x7ffff000 ∧
        ∃ y bs, run 4 u = some y ∧ restored s y (BitVec.ofNat 64 n) ∧
          filled = [bs] ∧ bs.length = n ∧ y.mem = u.mem ∧
          ∀ i, (hi : i < bs.length) → y.mem ((s.regs 1).toNat+i) = some bs[i]) ∧
      (∀ u err addr e, CallContract lib Rows.read space err t u addr (.err e) →
        addr.toNat + 4 ≤ 2^64 →
        ∃ v, run 7 u = some v ∧ v.pc = readMem s (slotAddr place.errno s) ∧
          v.regs 30 = s.pc + 72 ∧ v.sp = t.sp ∧
          ∀ w, ErrorReturn v w addr → (∀ i, inTable s i → w.mem i = v.mem i) →
            ∃ y, run ((if 107 < e then 4 else 8)+2) w = some y ∧
              restored s y (-linuxResult e)) := by
  obtain ⟨t,r,req,pc,fd,buf,len,success,failure⟩ := stage_transfer (op:=.read) image ready
  have le : (t.regs 2).toNat ≤ (s.regs 2).toNat := by rw [len]; exact Nat.min_le_left _ _
  refine ⟨t,r,req,pc,fd,buf,len,?_,?_⟩
  · intro u err addr n filled reply
    obtain ⟨bound,fit,value,bs,eq,size,bytes⟩ := read_success reply
    have cap := bound
    rw [len] at cap
    have limit := Nat.le_trans cap (Nat.min_le_right _ _)
    have projected : CallContract (exceptOutput s lib) Rows.write space err t u addr (.ok n []) :=
      ⟨reply.pc,reply.sp,reply.calleeSaved,reply.code,
        fun a stack free _ => read_frame reply buf le a stack free,
        ⟨⟨bound, Nat.le_trans limit (by decide), trivial⟩,trivial,fit,value⟩⟩
    obtain ⟨maxReq,maxCap,y,ran,back⟩ := success u err addr n [] projected
    refine ⟨maxReq,maxCap,y,bs,ran,back,eq,size,?_⟩
    have code := sections_at image.instructions
    obtain ⟨t',r',_,_,lr,_,_,_,_,_,tc,_⟩ := write_entry code.enter ready image.callSpace rfl
    have same := Option.some.inj (r.symm.trans r')
    subst t'
    have check : loaded u.code u.pc (checkWords .compact) := by
      rw [reply.code,tc,reply.pc,lr]; exact code.test
    have exitPair : loaded u.code (branchTarget19 (u.pc+4) Shape.compact.imm) returnWords := by
      rw [reply.code,tc,reply.pc,lr,landing]; exact code.exitPair
    have small : (u.regs 0).toNat ≤ 0x7ffff000 := by
      rw [value,BitVec.toNat_ofNat]; exact Nat.le_trans (Nat.mod_le _ _) limit
    have aligned : u.sp.toNat % 16 = 0 := by rw [reply.sp]; exact req.spAligned
    have sameMem := success_memory check exitPair aligned small ran
    refine ⟨sameMem,?_⟩
    rw [sameMem,← buf]
    exact bytes
  · intro u err addr e reply
    apply failure u err addr e
    exact ⟨reply.pc,reply.sp,reply.calleeSaved,reply.code,
      fun a stack free _ => read_frame reply buf le a stack free,reply.result⟩
/-- Carry the returning-call guarantee through the four success instructions.
The full capped destination stays mapped. Only the reported prefix has known values. -/
theorem read_caller {s t u : State} {lib : Nat → Prop} {space err n : Nat}
    {addr : Word} {bs : List (BitVec 8)}
    (image : LoadedIO .read s space (exceptOutput s lib) place) (ready : Requires s (space+16))
    (enter : run 11 s = some t) (pre : ReadRequires lib space t addr)
    (post : ReadReturn lib space err t u addr (.ok n [bs])) :
    ∃ y, run 4 u = some y ∧ restored s y (BitVec.ofNat 64 n) ∧
      bs.length = n ∧ n ≤ min (s.regs 2).toNat 0x7ffff000 ∧
      (∀ i, (hi : i < bs.length) →
        readByte y (s.regs 1 + BitVec.ofNat 64 i) = bs[i]) ∧
      (∀ a, inBuffer a ⟨s.regs 1, min (s.regs 2).toNat 0x7ffff000⟩ →
        (y.mem a).isSome) := by
  obtain ⟨t',rt,_,_,_,buf,len,success,_⟩ := stage_read image ready
  have same := Option.some.inj (rt.symm.trans enter)
  subst t'
  obtain ⟨bound,cap,y,_,ran,back,_,_,mem,_⟩ := success u err addr n _ post.toCallContract
  obtain ⟨size,bytes⟩ := read_bytes pre post
  refine ⟨y,ran,back,size,Nat.le_min.mpr ⟨bound,cap⟩,?_,?_⟩
  · intro i hi
    unfold readByte
    rw [mem,← buf]
    exact bytes i hi
  · intro a inside
    rw [mem]
    apply post.destination
    rw [buf,len]
    exact inside

/-- Byte 25 selects the low offset of the import slot. A loader binding a
wrong symbol at the right address remains outside this image check. -/
theorem wrong_read_slot {s : State} (wrong : mapped .write s place) : ¬ mapped .read s place := by
  intro expected
  have eq := (wrong 25 (by decide)).symm.trans (expected 25 (by decide))
  exact (by cases place <;> decide : (place.bytes .write)[25]? ≠ (place.bytes .read)[25]?) eq

theorem wrong_placement {s : State} (wrong : mapped op s .original) : ¬ mapped op s .moved := by
  intro expected
  have eq := (wrong 26 (by decide)).symm.trans (expected 26 (by decide))
  exact (by cases op <;> decide : (Placement.original.bytes op)[26]? ≠ (Placement.moved.bytes op)[26]?) eq


/-- Every positive Darwin table index has a positive translated errno.
The image_match theorem binds this reference to the linked data. -/
theorem translated_range {e : Nat} (lo : 1 ≤ e) (hi : e ≤ 107) :
    1 ≤ (linuxResult e).toNat ∧ (linuxResult e).toNat ≤ 131 := by
  have table : ∀ k : Fin 108, 1 ≤ k.val →
      1 ≤ (linuxResult k.val).toNat ∧ (linuxResult k.val).toNat ≤ 131 := by decide
  exact table ⟨e,by omega⟩ lo

/-- The signed error interval used in rattle/library/std/src/os/linux.rt.
The upper bound is needed in the path that bypasses the table. -/
theorem error_band {e : Nat} (lo : 1 ≤ e) (hi : e ≤ 4095) :
    -4095 ≤ (-linuxResult e).toInt ∧ (-linuxResult e).toInt ≤ -1 := by
  have bound : 1 ≤ (linuxResult e).toNat ∧ (linuxResult e).toNat ≤ 4095 := by
    by_cases small : e ≤ 107
    · have := translated_range lo small
      omega
    · rw [linuxResult,if_pos (by omega),BitVec.toNat_ofNat,Nat.mod_eq_of_lt (by omega)]
      exact ⟨lo,hi⟩
  rw [BitVec.toInt_eq_toNat_cond,BitVec.toNat_neg]
  simp only [Nat.reducePow]
  split <;> omega

example : (-linuxResult 4096).toInt < -4095 := by decide

/-- Compose the errno bound from a returning call with the observed result.
The declared maximum is a premise supplied by the host model. -/
theorem restored_error_band {row : Darwin.Signature} {s t u y : State} {lib : Nat → Prop} {space limit e : Nat}
    {addr : Word} (bound : limit ≤ 4095)
    (reply : CallContract lib row space limit t u addr (.err e))
    (back : restored s y (-linuxResult e)) :
    -4095 ≤ (y.regs 0).toInt ∧ (y.regs 0).toInt ≤ -1 := by
  rw [back.2.2.2.2]
  exact error_band reply.result.1 (Nat.le_trans reply.result.2.1 bound)

end Darwin.Write
