-- SPDX-License-Identifier: Apache-2.0
import Darwin.Write.Install

open A64 Darwin.Write

-- Distinct synthetic function pointers at both sets of import slots.
def seed (pos count : Nat) : State := {
  regs := fun i => if i = 27 then 0x100000000 else if i = 30 then 0x100004000
    else if i = 2 then BitVec.ofNat 64 count else if i = 1 then 0x300001000 else 1
  sp := 0x16f000000
  pc := BitVec.ofNat 64 (0x100000000+pos)
  code := fun _ => none
  mem := fun a => if a = 0x103718018 then some 0x80 else
    if a = 0x103718010 then some 0x70 else
    if a = 0x103718008 then some 0x40 else
    if a = 0x103714008 then some 0x48 else
    if a = 0x103714010 then some 0x88 else
    if a = 0x103714018 then some 0x98 else
    if (0x103714008 < a ∧ a < 0x103714020) ∨ (0x103718008 < a ∧ a < 0x103718020)
      then some 0 else none
}

-- Exercise the modeled stub using synthetic replies, including the table boundary.
def exercise (op : Op) (layout : Placement) (b : ByteArray) (pos target err : Nat) : IO Unit := do
  let entry := seed pos 1
  for delta in [1,2,3] do
    if entryFits (seed (pos+delta) 1) op then throw (IO.userError "unaligned PC")
  if entryFits {entry with pc := 0xfffffffffffffffc} op then throw (IO.userError "wrap")
  let range := fun a n => {entry with regs := fun i =>
    if i = 1 then a else if i = 2 then n else entry.regs i}
  let pc := entry.pc
  if entryFits (range pc 92) .read || entryFits (range (pc+219) 1) .read ||
     entryFits (range (pc-1) 2) .read || entryFits (range 0xffffffffffffffff 2) .read ||
     entryFits (seed pos 0xffffffffffffffff) .read then throw (IO.userError "output range")
  unless entryFits (range pc 0) .read && entryFits (range (pc-1) 1) .read &&
    entryFits (range (pc+220) 1) .read && entryFits (range pc 92) .write do
    throw (IO.userError "adjacent or empty output")
  for count in [0,1,0x7fffefff,0x7ffff000,0x7ffff001,0x80000000] do
    unless entryFits (seed pos count) op do throw (IO.userError "entry")
    let s := install (seed pos count) b pos
    let some t := run 11 s | throw (IO.userError "entry")
    unless t.pc.toNat == target && (t.regs 2).toNat == min count 0x7ffff000 &&
      (readMem s (slotAddr layout.errno s)).toNat == err &&
      t.regs 0 == 1 && t.regs 1 == 0x300001000 do throw (IO.userError "bad call")
    let ok : State := {t with pc := t.regs 30, regs := fun i => if i = 0 then 0 else t.regs i}
    let some y := run 4 ok | throw (IO.userError "success")
    unless y.regs 0 == 0 && y.pc == s.regs 30 && y.sp == s.sp do throw (IO.userError "restore")
    if count > 1 then
      let short : State := {ok with
        regs := fun i => if i = 0 then 1 else ok.regs i
        mem := match op with
          | .read => fun a => if a = 0x300001000 then some 42 else ok.mem a
          | .write => ok.mem}
      let some r := run 4 short | throw (IO.userError "short")
      unless r.regs 0 == 1 && r.pc == s.regs 30 && r.sp == s.sp &&
        r.mem 0x300001000 == (match op with | .read => some 42 | .write => none) do
        throw (IO.userError "short return")
    for (e,result) in [(60,110),(107,1),(108,108)] do
      let u : State := {t with
        pc := t.regs 30
        regs := fun i => if i = 0 then 0xffffffffffffffff else t.regs i
        mem := fun a => if a = 0x200000000 then some (BitVec.ofNat 8 e)
          else if 0x200000000 < a ∧ a < 0x200000004 then some 0 else t.mem a }
      let some v := run 7 u | throw (IO.userError "errno accessor")
      unless v.pc.toNat == err do throw (IO.userError "wrong accessor")
      let w : State := {v with pc := v.regs 30, regs := fun i => if i = 0 then 0x200000000 else v.regs i}
      let some z := run (if e > 107 then 6 else 10) w | throw (IO.userError "error return")
      unless z.regs 0 == -(BitVec.ofNat 64 result) && z.pc == s.regs 30 && z.sp == s.sp &&
        z.regs 29 == s.regs 29 && z.regs 30 == s.regs 30 do throw (IO.userError "bad errno")

def main (args : List String) : IO Unit := do
  let [old, middle, latest] := args | throw (IO.userError "expected three compiler paths")
  for (file,r,layout,other) in [(old,0xa89c10,Placement.original,Placement.moved),
      (middle,0xa8a76c,.moved,.original),(latest,0xa8b490,.moved,.original)] do
    let b ← IO.FS.readBinFile file
    for (offset,op,wrong) in [(r,Op.read,Op.write),(0xb46b4,.write,.read),(0xf9f20,.write,.read)] do
      let slice := b.extract offset (offset+220)
      unless matchesStub b offset op layout do throw (IO.userError s!"missing stub in {file} at {offset}")
      if matchesStub b offset wrong layout || matchesStub b offset op other ||
         matchesStub (slice.extract 0 219) 0 op layout then throw (IO.userError "selection")
      let (rd,wr,err) := match layout with
        | .original => (0x88,0x98,0x48)
        | .moved => (0x70,0x80,0x40)
      exercise op layout b offset (match op with | .read => rd | .write => wr) err
      for i in [26,54] do
        let mixed := slice.set! i (slice[i]! ^^^ 0x18)
        if matchesStub mixed 0 op layout || matchesStub mixed 0 op other then
          throw (IO.userError "mixed placement")
      for i in [:220] do
        if matchesStub (slice.set! i (slice[i]! ^^^ 1)) 0 op layout then
          throw (IO.userError s!"accepted change {i}")
      IO.println s!"PASS {file} {offset} entry bounds, 6 calls, 28 returns, mixed placements, wrong operation, layout, truncation and 220 changes rejected"
