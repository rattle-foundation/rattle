-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Entry

/-! The linked entry tail transfers control to C exit. The terminal service
assumption is separate from the five machine steps and supplies no return state. -/
open A64 Darwin.Call Darwin.Write
set_option maxRecDepth 4096

namespace Darwin.Exit

def exitSlot : Reloc :=
  ⟨0xd2880010,0xf2a06e30,0x4000,0x371,0x3714000,by decide,by decide,by decide⟩

def linked : List (BitVec 32) :=
  [0xd2880010,0xf2a06e30,0x8b100370,0xf9400210,0xd63f0200,0xd4200000]

theorem transfer (s : State) (target : Word) (h : loaded s.code s.pc linked)
    (bind : readMem s (s.regs 27 + 0x3714000) = target) :
    ∃ t, run 5 s = some t ∧ t.pc = target ∧ t.regs 0 = s.regs 0 ∧
      t.sp = s.sp ∧ t.mem = s.mem ∧ t.code = s.code ∧
      t.regs 30 = s.pc + 20 ∧ loaded t.code (t.regs 30) [0xd4200000] := by
  simp only [linked, loaded] at h
  obtain ⟨a,b,c,d,e,f,_⟩ := h
  refine ⟨called exitSlot s, execute_call (p := exitSlot) s ⟨a,b,c,d,e,trivial⟩,
    (call_pc (p := exitSlot) s).trans bind, rfl, rfl, rfl, rfl, call_lr s, ?_⟩
  rw [call_lr]
  simp only [BitVec.add_assoc] at f
  exact ⟨f,trivial⟩

inductive Outcome where
  | normal (observed : BitVec 8)
  | interrupted
  | diverged
  | returned (state : State)

/-- Assume normal completion preserves the low byte of the C argument.
Handlers may interfere with completion. No case licenses a return. -/
def service (arg : BitVec 32) : Outcome → Prop
  | .normal status => status = arg.extractLsb' 0 8
  | .interrupted | .diverged => True
  | .returned _ => False

/-- Transport every permitted service outcome across the linked tail.
The contract at the service boundary remains a host assumption. -/
theorem outcomes (s : State) (target : Word) (h : loaded s.code s.pc linked)
    (bind : readMem s (s.regs 27 + 0x3714000) = target)
    (t : State) (steps : run 5 s = some t) (outcome : Outcome) :
    service ((t.regs 0).extractLsb' 0 32) outcome ↔
    service ((s.regs 0).extractLsb' 0 32) outcome := by
  obtain ⟨u,runEq,_,arg,_⟩ := transfer s target h bind
  rw [steps] at runEq
  cases Option.some.inj runEq
  rw [arg]

theorem status (s : State) (target : Word) (h : loaded s.code s.pc linked)
    (bind : readMem s (s.regs 27 + 0x3714000) = target)
    (t : State) (steps : run 5 s = some t) (observed : BitVec 8)
    (normal : service ((t.regs 0).extractLsb' 0 32) (.normal observed)) :
    observed = (s.regs 0).extractLsb' 0 8 := by
  simpa [service] using (outcomes s target h bind t steps (.normal observed)).mp normal

theorem no_return (arg : BitVec 32) (t : State) : ¬ service arg (.returned t) := by
  exact id

/-- A synthetic loaded state at the preferred image base. All eight
slot bytes are present. The destination stands for an external call. -/
def demo : State := {
  regs := fun i => if i = 27 then 0x100000000 else if i = 0 then 0xdeadbeef0000002a else 0
  sp := 0x200010000
  pc := 0x10009028c
  code := fun a => if a < 0x10009028c then none else linked[(a - 0x10009028c) / 4]?
  mem := fun a => if a = 0x103714000 then some 128 else
    if 0x103714000 < a ∧ a < 0x103714008 then some 0 else none
}

theorem demo_status :
    loaded demo.code demo.pc linked ∧
    (∀ i < 8, (demo.mem (0x103714000 + i)).isSome) ∧
    ∃ t, run 5 demo = some t ∧ t.pc = 0x80 ∧
      service ((t.regs 0).extractLsb' 0 32) (.normal 42) ∧
      ¬ service ((t.regs 0).extractLsb' 0 32) (.normal 43) := by
  have code : loaded demo.code demo.pc linked := by
    repeat' first | exact True.intro | refine And.intro rfl ?_
  have binding : readMem demo (demo.regs 27 + 0x3714000) = 0x80 := by rfl
  obtain ⟨t,steps,pc,_⟩ := transfer demo 0x80 code binding
  refine ⟨code,?_,t,steps,pc,?_,?_⟩
  · intro i hi
    simp only [demo]
    repeat' first | rfl | omega | split
  · exact (outcomes _ _ code binding t steps _).mpr rfl
  · intro wrong
    have eq := status demo 0x80 code binding t steps 43 wrong
    exact (by decide : (43 : BitVec 8) ≠ 42) eq

/-- The last five instructions of the stage-a main function. -/
def epilogue : List (BitVec 32) :=
  [0xd3401c00,0xa97ed3b3,0x910003bf,0xa8c17bfd,0xd65f03c0]

theorem low_byte (x : Word) :
    bitfield false x 0 7 = (x.extractLsb' 0 8).zeroExtend 64 := by
  simp [bitfield]
  ext i hi
  simp [BitVec.getLsbD_shiftLeft]
  simp [show 56 + i < 64 ↔ i < 8 by omega, show ¬ 56 + i < 56 by omega]

theorem main_return (s : State) (h : loaded s.code s.pc epilogue)
    (aligned : (s.regs 29).toNat % 16 = 0) :
    ∃ t, run 5 s = some t ∧ t.pc = readMem s (s.regs 29 + 8) ∧
      t.regs 0 = ((s.regs 0).extractLsb' 0 8).zeroExtend 64 ∧
      t.sp = s.regs 29 + 16 ∧ t.regs 27 = s.regs 27 ∧ t.mem = s.mem ∧ t.code = s.code := by
  simp only [epilogue,loaded] at h
  obtain ⟨ha,hb,hc,hd,he,_⟩ := h
  have da : decode 0xd3401c00#32 = some (.ubfm 0 0 0 7) := by decide
  have db : decode 0xa97ed3b3#32 = some (.ldp 19 20 29 2 125) := by decide
  have dc : decode 0x910003bf#32 = some (.addImm 31 29 0) := by decide
  have dd : decode 0xa8c17bfd#32 = some (.ldp 29 30 31 1 2) := by decide
  have de : decode 0xd65f03c0#32 = some (.ret 30) := by decide
  let a := exec s (.ubfm 0 0 0 7)
  let b := exec a (.ldp 19 20 29 2 125)
  let c := exec b (.addImm 31 29 0)
  let d := exec c (.ldp 29 30 31 1 2)
  have sp : c.sp = s.regs 29 := by
    change s.regs 29 + 0 = _
    simp
  have safe : spFault c (.ldp 29 30 31 1 2) = false := by
    simp [spFault, baseOf,sp,aligned]
  rw [run_of_decode 4 ha da rfl, run_of_decode (s := a) 3 hb db rfl,
    run_of_decode (s := b) 2 hc dc rfl, run_of_decode (s := c) 1 hd dd safe,
    run_of_decode (s := d) 0 he de rfl]
  refine ⟨exec d (.ret 30),rfl,?_,low_byte _,?_,rfl,rfl,rfl⟩
  · change readMem c (c.sp + 8) = _
    rw [sp]
    rfl
  · change c.sp + 16 = _
    rw [sp]

theorem return_to_exit (s : State) (target : Word)
    (h : loaded s.code s.pc epilogue)
    (aligned : (s.regs 29).toNat % 16 = 0)
    (tail : loaded s.code (readMem s (s.regs 29 + 8)) linked)
    (bind : readMem s (s.regs 27 + 0x3714000) = target) :
    ∃ t, run 10 s = some t ∧ t.pc = target ∧
      t.sp = s.regs 29 + 16 ∧ t.mem = s.mem ∧ t.code = s.code ∧
      t.regs 0 = ((s.regs 0).extractLsb' 0 8).zeroExtend 64 ∧
      (∀ outcome, service ((t.regs 0).extractLsb' 0 32) outcome ↔
        service (((s.regs 0).extractLsb' 0 8).zeroExtend 32) outcome) ∧
      (∀ status, service ((t.regs 0).extractLsb' 0 32) (.normal status) →
        status = (s.regs 0).extractLsb' 0 8) := by
  obtain ⟨u,ret,pc,value,sp,base,mem,code⟩ := main_return s h aligned
  have body : loaded u.code u.pc linked := by rw [code,pc]; exact tail
  have slot : readMem u (u.regs 27 + 0x3714000) = target := by
    rw [base]
    simpa only [readMem,readByte,mem] using bind
  obtain ⟨t,steps,dest,arg,stack,memory,image,_⟩ := transfer u target body slot
  have result := arg.trans value
  refine ⟨t,run_join ret steps,dest,stack.trans sp,memory.trans mem,image.trans code,result,?_,?_⟩
  · intro outcome
    rw [result]
    have low (x : BitVec 8) : (x.zeroExtend 64).extractLsb' 0 32 = x.zeroExtend 32 := by
      ext i hi
      simp [show i < 64 by omega]
    rw [low]
  · intro observed normal
    rw [status _ _ body slot _ steps _ normal,value]
    ext i hi
    simp [hi, show i < 64 by omega]


/-- Model the last instructions of stage-a with a synthetic stack frame,
a saved return address and the same external exit slot as demo. -/
def frameDemo : State :=
  let s := { demo with
    pc := 0x100090048
    regs := fun i => if i = 29 then 0x2000100c0 else demo.regs i
    code := fun a => if 0x100090048 ≤ a ∧ a < 0x10009005c then
        epilogue[(a - 0x100090048) / 4]?
      else demo.code a
    mem := fun a => if 0x2000100a8 ≤ a ∧ a < 0x2000100d0 then some 0 else demo.mem a }
  writeMem s 0x2000100c8 0x10009028c

theorem frame_result :
    readMem frameDemo (frameDemo.regs 29 + 8) = 0x10009028c ∧
    ∃ t, run 10 frameDemo = some t ∧ t.pc = 0x80 ∧ t.regs 0 = 42 ∧
      service ((t.regs 0).extractLsb' 0 32) (.normal 42) ∧
      ¬ service ((t.regs 0).extractLsb' 0 32) (.normal 43) := by
  have finish : loaded frameDemo.code frameDemo.pc epilogue := by
    repeat' first | exact True.intro | refine And.intro rfl ?_
  have tail : loaded frameDemo.code (readMem frameDemo (frameDemo.regs 29 + 8)) linked := by
    repeat' first | exact True.intro | refine And.intro rfl ?_
  obtain ⟨t,steps,dest,_,_,_,value,_,_⟩ := return_to_exit frameDemo 0x80 finish rfl tail rfl
  have eq : t.regs 0 = 42 := value
  refine ⟨rfl,t,steps,dest,eq,?_,?_⟩
  · rw [eq]
    rfl
  · rw [eq]
    exact (by decide : (43 : BitVec 8) ≠ 42)


def invoke : List (BitVec 32) :=
  [0xd2800010,0xf2a00130,0x8b100370,0xd63f0200]

theorem call_main (s : State) (h : loaded s.code s.pc invoke) :
    ∃ t, run 4 s = some t ∧ t.pc = s.regs 27 + 0x90000 ∧
      t.regs 30 = s.pc + 16 ∧ t.regs 27 = s.regs 27 ∧
      t.sp = s.sp ∧ t.mem = s.mem ∧ t.code = s.code := by
  simp only [invoke,loaded] at h
  obtain ⟨ha,hb,hc,hd,_⟩ := h
  have da : decode 0xd2800010#32 = some (.movZ 16 0 0) := by decide
  have db : decode 0xf2a00130#32 = some (.movK 16 9 1) := by decide
  have dc : decode 0x8b100370#32 = some (.addReg 16 27 16 0) := by decide
  have dd : decode 0xd63f0200#32 = some (.blr 16) := by decide
  let a := exec s (.movZ 16 0 0)
  let b := exec a (.movK 16 9 1)
  let c := exec b (.addReg 16 27 16 0)
  rw [run_of_decode 3 ha da rfl, run_of_decode (s := a) 2 hb db rfl,
    run_of_decode (s := b) 1 hc dc rfl, run_of_decode (s := c) 0 hd dd rfl]
  refine ⟨exec c (.blr 16),rfl,?_,?_,rfl,rfl,rfl,rfl⟩
  · change readReg b 27 + (readReg b 16 <<< 0) = _
    have imm : readReg b 16 = 0x90000 := by
      change ((0#64 &&& ~~~(0xffff#64 <<< 16)) ||| (9#64 <<< 16)) = _
      decide
    rw [imm,BitVec.shiftLeft_zero]
    rfl
  change s.pc + 4 + 4 + 4 + 4 = s.pc + 16
  simp only [BitVec.add_assoc]
  rfl

theorem bad_frame :
    run 5 { frameDemo with regs := fun i => if i = 29 then 0x2000100c1 else frameDemo.regs i } = none := by
  rfl


/-- The body can make host calls. Its obligation here is to reach the
epilogue with the call's link saved in its frame and the code intact. -/
theorem linked_return (s : State) (call : loaded s.code s.pc invoke)
    (tail : loaded s.code (s.pc + 16) linked) :
    ∃ entry, run 4 s = some entry ∧ entry.pc = s.regs 27 + 0x90000 ∧
      entry.regs 30 = s.pc + 16 ∧
      ∀ (r : State) (target : Word),
        r.code = entry.code → r.regs 27 = entry.regs 27 →
        r.pc = entry.pc + 0x48 → loaded entry.code (entry.pc + 0x48) epilogue →
        (r.regs 29).toNat % 16 = 0 → readMem r (r.regs 29 + 8) = entry.regs 30 →
        readMem r (entry.regs 27 + 0x3714000) = target →
        ∃ t, run 10 r = some t ∧ t.pc = target ∧
          t.regs 0 = ((r.regs 0).extractLsb' 0 8).zeroExtend 64 ∧
          ∀ status, service ((t.regs 0).extractLsb' 0 32) (.normal status) →
            status = (r.regs 0).extractLsb' 0 8 := by
  obtain ⟨entry,steps,pc,lr,_,_,_,code⟩ := call_main s call
  refine ⟨entry,steps,pc,lr,?_⟩
  intro r target unchanged base pos finish aligned saved slot
  rw [← pos, ← unchanged] at finish
  have next : loaded r.code (readMem r (r.regs 29 + 8)) linked := by
    rw [unchanged,code,saved,lr]
    exact tail
  rw [← base] at slot
  obtain ⟨t,runEq,dest,_,_,_,value,_,normal⟩ := return_to_exit r target finish aligned next slot
  exact ⟨t,runEq,dest,value,normal⟩

end Darwin.Exit
