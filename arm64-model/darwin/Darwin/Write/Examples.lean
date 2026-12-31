-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Stage

/-! Non-vacuity checks for the actual stub with synthetic libSystem calls. -/

open A64 Darwin.Call
set_option maxRecDepth 4096

namespace Darwin.Write

-- Concrete test state, with synthetic resolved targets and library memory.
def demo : State := {
  regs := fun i => if i = 27 then 0x100000000 else if i = 30 then 0x100004000
    else if i = 2 then 10 else if i = 1 then 0x100001000 else 1
  sp := 0x16f000000
  pc := 0x1000b46b4
  code := fun a => (pack stageBytes)[(a - 0x1000b46b4) / 4]?
  mem := fun a => if a = 0x103714018 then some 0x80 else
    if a = 0x103714008 then some 0x40 else
    if (0x103714018 < a ∧ a < 0x103714020) ∨ (0x103714008 < a ∧ a < 0x103714010) then some 0 else
    if a < 0x1000b46b4 then none else stageBytes[a - 0x1000b46b4]?
}

def privateArea (i : Nat) : Prop := 0x200000000 ≤ i
theorem demo_image : LoadedStage demo 4096 privateArea := by
  constructor
  · change loaded demo.code demo.pc (pack stageBytes)
    repeat' first | exact True.intro | refine And.intro rfl ?_
  · intro i hi
    change demo.mem (0x1000b46b4+i) = _
    simp only [demo,Nat.add_sub_cancel_left]
    repeat' first | rfl | omega | split
  · decide
  · decide
  · decide
  · intro i _ hi
    change i < 0x16f000000 at hi
    unfold privateArea; omega
  · intro i hi
    have aux : (slotAddr errorSlot demo).toNat = 0x103714008 := rfl
    have pc : demo.pc.toNat = 0x1000b46b4 := rfl
    simp only [inTable,inSlot,aux,pc] at hi
    unfold privateArea; omega

theorem demo_error (t : State) : ∃ u, CallContract privateArea Rows.write 4096 107 t u
    0x200000000 (.err 60) := by
  let u : State := { t with
    pc := t.regs 30
    regs := fun i => if i = 0 then 0xffffffffffffffff else t.regs i
    mem := fun a => if a = 0x200000000 then some 60
      else if 0x200000000 < a ∧ a < 0x200000004 then some 0 else t.mem a }
  refine ⟨u,rfl,rfl,?_,rfl,?_,?_⟩
  · intro i lo _
    have ne : i ≠ 0 := by intro he; subst i; omega
    simp [u,ne]
  · intro a _ out _
    unfold privateArea at out
    simp only [u]; repeat' first | rfl | omega | split
  · refine ⟨by decide,by decide,by decide,?_,rfl⟩
    simp [readU32,readByteNat,u] <;> decide

theorem demo_result : ∃ t u v w y, run 11 demo = some t ∧ t.pc = 0x80 ∧
    CallContract privateArea Rows.write 4096 107 t u 0x200000000 (.err 60) ∧
    run 7 u = some v ∧ v.pc = 0x40 ∧ ErrorReturn v w 0x200000000 ∧
    run 10 w = some y ∧ restored demo y (-110) := by
  have ready : Requires demo (4096+16) := ⟨by decide,by unfold StackWindowNoWrap; decide⟩
  obtain ⟨t,rt,_,pc,_,_,_,_,failed⟩ := stage_write demo_image ready
  obtain ⟨u,reply⟩ := demo_error t
  obtain ⟨v,rv,vp,_,_,finish⟩ := failed u 107 _ 60 reply (by decide)
  let w : State := {v with pc := v.regs 30, regs := fun i => if i = 0 then 0x200000000 else v.regs i}
  have back : ErrorReturn v w 0x200000000 := ⟨rfl,rfl,rfl,rfl,rfl,fun _ _ _ => rfl⟩
  obtain ⟨y,ry,result⟩ := finish w back (fun _ _ => rfl)
  exact ⟨t,u,v,w,y,rt,pc,reply,rv,vp,back,ry,result⟩

theorem demo_short : ∃ t u y, run 11 demo = some t ∧ (t.regs 2).toNat = 10 ∧
    CallContract privateArea Rows.write 4096 107 t u 0x200000000 (.ok 3 []) ∧
    run 4 u = some y ∧ restored demo y 3 := by
  have ready : Requires demo (4096+16) := ⟨by decide,by unfold StackWindowNoWrap; decide⟩
  obtain ⟨t,rt,_,_,_,_,len,success,_⟩ := stage_write demo_image ready
  have ten : (t.regs 2).toNat = 10 := len
  let u : State := {t with pc := t.regs 30, regs := fun i => if i = 0 then 3 else t.regs i}
  have reply : CallContract privateArea Rows.write 4096 107 t u 0x200000000 (.ok 3 []) := by
    refine ⟨rfl,rfl,?_,rfl,fun _ _ _ _ => rfl,?_⟩
    · intro i lo _
      have ne : i ≠ 0 := by intro he; subst i; omega
      simp [u,ne]
    · refine ⟨⟨?_,by decide,True.intro⟩,True.intro,by decide,rfl⟩
      change 3 ≤ (t.regs 2).toNat
      omega
  obtain ⟨_,_,y,ry,result⟩ := success u 107 _ 3 _ reply
  exact ⟨t,u,y,rt,ten,reply,ry,result⟩

def readDemo : State := {
  regs := fun i => if i = 27 then 0x100000000 else if i = 30 then 0x100004000
    else if i = 2 then 10 else if i = 1 then 0x100001000 else 1
  sp := 0x16f000000
  pc := 0x100a89c10
  code := fun a => (pack Op.read.bytes)[(a - 0x100a89c10) / 4]?
  mem := fun a =>
    if (0x100001000 ≤ a ∧ a < 0x10000100a) ∨ (0x200000000 ≤ a ∧ a < 0x200000004) then some 0 else
    if a = 0x103714010 then some 0x80 else
    if a = 0x103714008 then some 0x40 else
    if (0x103714010 < a ∧ a < 0x103714018) ∨ (0x103714008 < a ∧ a < 0x103714010) then some 0 else
    if a < 0x100a89c10 then none else Op.read.bytes[a - 0x100a89c10]?
}


theorem readDemo_image : LoadedIO .read readDemo 4096 (exceptOutput readDemo privateArea) := by
  constructor
  · change loaded readDemo.code readDemo.pc (pack Op.read.bytes)
    repeat' first | exact True.intro | refine And.intro rfl ?_
  · intro i hi
    change readDemo.mem (0x100a89c10+i) = _
    simp only [readDemo,Nat.add_sub_cancel_left]
    repeat' first | rfl | omega | split
  · decide
  · decide
  · decide
  · intro i lo hi
    change 0x16efffff0 ≤ i at lo
    change i < 0x16f000000 at hi
    change ¬(privateArea i ∨ (0x100001000 ≤ i ∧ i < 0x100001000 + 10))
    unfold privateArea; omega
  · intro i hi
    have aux : (slotAddr errorSlot readDemo).toNat = 0x103714008 := rfl
    have pc : readDemo.pc.toNat = 0x100a89c10 := rfl
    simp only [inTable,inSlot,aux,pc] at hi
    change ¬(privateArea i ∨ (0x100001000 ≤ i ∧ i < 0x100001000 + 10))
    unfold privateArea; omega

theorem demo_read_byte : ∃ t u y, run 11 readDemo = some t ∧ (t.regs 2).toNat = 10 ∧
    ReadRequires privateArea 4096 t 0x200000000 ∧
    ReadReturn privateArea 4096 107 t u 0x200000000 (.ok 1 [[65]]) ∧
    run 4 u = some y ∧ restored readDemo y 1 ∧ y.mem 0x100001000 = some 65 := by
  have ready : Requires readDemo (4096+16) := ⟨by decide,by unfold StackWindowNoWrap; decide⟩
  obtain ⟨t,rt,_,_,_,buf,len,success,_⟩ := stage_read readDemo_image ready
  have ten : (t.regs 2).toNat = 10 := len
  have pos : (t.regs 1).toNat = 0x100001000 := by rw [buf]; rfl
  let u : State := {t with
    pc := t.regs 30
    regs := fun i => if i = 0 then 1 else t.regs i
    mem := fun i => if i = 0x100001000 then some 65 else t.mem i}
  have reply : CallContract privateArea Rows.read 4096 107 t u 0x200000000 (.ok 1 [[65]]) := by
    refine ⟨rfl,rfl,?_,rfl,?_,?_⟩
    · intro i lo _
      have ne : i ≠ 0 := by intro he; subst i; omega
      simp [u,ne]
    · intro i _ _ outside
      have ne : i ≠ 0x100001000 := by
        intro he
        apply outside
        rw [read_buffers]
        refine ⟨_,List.mem_singleton_self _,?_⟩
        simp only [inBuffer,pos,ten]
        omega
      simp [u,ne]
    · refine ⟨⟨?_,trivial⟩,?_,by decide,rfl⟩
      · change 1 ≤ (t.regs 2).toNat
        omega
      · rw [read_buffers]
        refine ⟨rfl,?_,?_⟩
        · change 1 ≤ (t.regs 2).toNat
          omega
        · intro i hi
          have z : i = 0 := by simp at hi; omega
          subst i
          simp [u,pos]
  have code := sections readDemo_image.instructions
  obtain ⟨v,rv,req,_,_,_,_,_,sp,mem,_,_⟩ :=
    write_entry code.enter ready readDemo_image.callSpace rfl
  have same := Option.some.inj (rt.symm.trans rv)
  subst v
  have mappedBytes : ∀ a, (0x100001000 ≤ a ∧ a < 0x10000100a) ∨
      (0x200000000 ≤ a ∧ a < 0x200000004) → t.mem a = some 0 := by
    intro a inside
    rw [mem,frame_other (by decide) a (by change a + 16 < 0x16f000000 ∨ 0x16f000000 ≤ a; omega)]
    exact if_pos inside
  have pre : ReadRequires privateArea 4096 t 0x200000000 := by
    refine ⟨req,?_,?_,by decide,?_⟩
    · rw [pos,ten]; decide
    · intro a inside
      simp only [inBuffer,pos,ten] at inside
      change 0x100001000 ≤ a ∧ a < 0x100001000 + 10 at inside
      rw [mappedBytes a (by omega),sp]
      refine ⟨rfl,?_,Or.inl ?_⟩
      · unfold privateArea; omega
      · change a < 0x16efffff0 - 4096; omega
    · intro i hi
      change 0x200000000 ≤ 0x200000000 + i ∧ (t.mem (0x200000000 + i)).isSome
      rw [mappedBytes _ (by omega)]
      exact ⟨by omega,rfl⟩
  have post : ReadReturn privateArea 4096 107 t u 0x200000000 (.ok 1 [[65]]) := by
    refine ⟨reply,?_,?_⟩
    · intro a inside
      change (if a = 0x100001000 then some (65 : BitVec 8) else t.mem a).isSome
      split
      · rfl
      · exact (pre.destination a inside).1
    · intro i hi
      change (if 0x200000000 + i = 0x100001000 then some (65 : BitVec 8) else t.mem (0x200000000 + i)).isSome
      rw [if_neg (by omega)]
      exact (pre.errnoCell i hi).2
  obtain ⟨_,_,y,bs,ry,result,eq,_,_,bytes⟩ := success u 107 _ 1 _ post.toCallContract
  cases eq
  exact ⟨t,u,y,rt,ten,pre,post,ry,result,bytes 0 (by decide)⟩

/-- The same call state admits an error that changes a destination byte.
The accessor is a second synthetic reply with an unchanged table. -/
theorem demo_read_error : ∃ t u v w y, run 11 readDemo = some t ∧
    ReadRequires privateArea 4096 t 0x200000000 ∧
    ReadReturn privateArea 4096 107 t u 0x200000000 (.err 60) ∧
    t.mem 0x100001000 = some 0 ∧ u.mem 0x100001000 = some 99 ∧
    run 7 u = some v ∧ v.pc = 0x40 ∧ ErrorReturn v w 0x200000000 ∧
    run 10 w = some y ∧ restored readDemo y (-110) := by
  have ready : Requires readDemo (4096+16) := ⟨by decide,by unfold StackWindowNoWrap; decide⟩
  obtain ⟨t,rt,_,_,_,buf,len,_,failed⟩ := stage_read readDemo_image ready
  obtain ⟨t',_,_,rt',_,pre,_⟩ := demo_read_byte
  have same := Option.some.inj (rt.symm.trans rt')
  subst t'
  have pos : (t.regs 1).toNat = 0x100001000 := by rw [buf]; rfl
  have ten : (t.regs 2).toNat = 10 := len
  let u : State := {t with
    pc := t.regs 30
    regs := fun i => if i = 0 then 0xffffffffffffffff else t.regs i
    mem := fun a => if a = 0x100001000 then some 99 else
      if a = 0x200000000 then some 60 else
      if 0x200000000 < a ∧ a < 0x200000004 then some 0 else t.mem a}
  have keep : ∀ a, (t.mem a).isSome → (u.mem a).isSome := by
    intro a h
    simp only [u]
    repeat' first | rfl | exact h | split
  have post : ReadReturn privateArea 4096 107 t u 0x200000000 (.err 60) := by
    refine ⟨⟨rfl,rfl,?_,rfl,?_,?_⟩,fun a h => keep a (pre.destination a h).1,
      fun i hi => keep _ (pre.errnoCell i hi).2⟩
    · intro i lo _
      have ne : i ≠ 0 := by intro he; subst i; omega
      simp [u,ne]
    · intro a _ out outside
      have ne : a ≠ 0x100001000 := by
        intro eq
        apply outside
        rw [read_buffers]
        refine ⟨_,List.mem_singleton_self _,?_⟩
        simp only [inBuffer,pos,ten,eq]; omega
      unfold privateArea at out
      simp only [u]; repeat' first | rfl | omega | split
    · refine ⟨by decide,by decide,by decide,?_,rfl⟩
      simp [readU32,readByteNat,u] <;> decide
  obtain ⟨v,rv,vp,_,_,finish⟩ := failed u 107 _ 60 post.toCallContract pre.errnoFits
  let w : State := {v with pc := v.regs 30, regs := fun i => if i = 0 then 0x200000000 else v.regs i}
  have back : ErrorReturn v w 0x200000000 := ⟨rfl,rfl,rfl,rfl,rfl,fun _ _ _ => rfl⟩
  obtain ⟨y,ry,result⟩ := finish w back (fun _ _ => rfl)
  have code := sections readDemo_image.instructions
  obtain ⟨t',r',_,_,_,_,_,_,_,mem,_,_⟩ :=
    write_entry code.enter ready readDemo_image.callSpace rfl
  have eq := Option.some.inj (rt.symm.trans r')
  subst t'
  have before : t.mem 0x100001000 = some 0 := by
    rw [mem,frame_other (by decide) _ (by decide)]
    rfl
  exact ⟨t,u,v,w,y,rt,pre,post,before,rfl,rv,vp,back,ry,result⟩

end Darwin.Write
