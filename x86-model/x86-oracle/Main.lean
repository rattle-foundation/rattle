-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import X86.Chip.Claim
import X86.Cycle
import X86.Decode.Encodable

/-! Runs instructions, one or a few in a row, on the model, for `compare.py`. An input line is `CODE LAND FLAGS R0 ..
R15 M0 .. M3` in hexadecimal: the bytes of the instructions with a dot between two of them, where the last may jump to
(which only `cpu.c` needs), RFLAGS, the registers in the order of their numbers, and 32 bytes of memory from `window` on
as four little-endian numbers.

The argument says what the model is held to, as `Evidence` does. A vendor (`intel`, `amd`) means its
manual, which leaves some flags open. A chip (`zen3`) means that chip as `Chip/Standing` and `Chip/Results`
describe it, which leaves nothing open here.

The output line is `RULES EXCEPTION FLAGS R0 .. M3 RIP FLAGS R0 .. M3 RIP`. RULES are `RULE.OPCODE` for each
instruction that ran, with commas between: the number of the line in the model's opcode maps that decoded it, and
which of the opcodes of that line it has, from 0.
EXCEPTION is `none`, or the vector in decimal of the one that the instruction raises. The first half of the
numbers has the bits that are 1 in every outcome that the model allows, the second those that are 1 in at least one,
so a bit on which they differ is open. How open bits depend on each other is lost. If the model has no answer, the
line is `!` and why.

`x86-oracle family SIGNATURE` prints the chip that the model takes a CPUID signature for, or `none`.
`x86-oracle rules` prints a line `COUNT TEXT` for each line of the opcode maps, in order: how many opcodes it has,
and the opcodes with what selects the line. -/

open X86

def chips : List (String × Chip) :=
  [("skylake", .skylake), ("cascadeLake", .cascadeLake), ("iceLake", .iceLake),
   ("sapphireRapids", .sapphireRapids), ("emeraldRapids", .emeraldRapids),
   ("graniteRapids", .graniteRapids), ("zen1", .zen1), ("zen2", .zen2), ("zen3", .zen3),
   ("zen4", .zen4), ("zen5", .zen5)]

/-- What the model is held to: a processor for each way to fill in undefined bits, and the profile. -/
structure Held where
  cpus : List CpuModel
  profile : Profile

def processor (vendor : Vendor) (result : ChipResult → (n : Nat) → List Nat → Bits n) : CpuModel where
  vendor := vendor
  cpuid _ _ := ⟨0#32, 0#32, 0#32, 0#32⟩
  result := result
  lacksMsr _ := true
  features := vendor.chipFeatures.contains
  vmx := .absent

/-- Undefined bits are all 0 or all 1. -/
def manual (vendor : Vendor) : Held where
  cpus := [processor vendor fun _ n _ => 0#n, processor vendor fun _ n _ => Bits.allOnes n]
  profile := vendor.profile

def measured (chip : Chip) : Held :=
  let vendor : Vendor := if chip.isIntel then .intel else .amd
  { cpus := [processor vendor fun u n inputs => ((Evidence.measured chip).knownResult u n inputs).getD 0#n]
    profile := vendor.profile.seenOn chip }

def held (name : String) : Option Held :=
  match name with
  | "intel" => some (manual .intel)
  | "amd" => some (manual .amd)
  | _ => (chips.lookup name).map measured

/-- Where `cpu.c` puts the instruction. -/
def codeStart : Nat := 0x20000000

/-- The data that a case has: 16 bytes at the end of one page and 16 at the start of the next. -/
def window : Loc := List.range' 0x20010FF0 32

/-- User code in 64-bit mode. -/
def registers (gpr : List (Bits 64)) (rflags : Bits 64) : Regs :=
  let data := Segment.flatData (.ofBits 0x2B#16) ring3
  { gpr := gpr.zipIdx.foldl (fun t x => t.set (.ofNumber x.2) x.1) (.const 0#64)
    vec := .const 0#512, mask := .const 0#64, rip := Bits.ofNat 64 codeStart, flags := .ofBits rflags
    systemFlags := .ofBits 0x202#64
    mxcsr := .initial, pkru := 0#32, ssp := 0#64, x87 := .initial, tiles := .initial
    cs := .flatCode64 (.ofBits 0x33#16) ring3
    ss := data, ds := data, es := data, fs := data, gs := data
    ldtr := .empty (.null ring0), tr := ⟨⟨.null ring0, ⟨0#64, 0xFFFF#32⟩, 0x8B#16⟩, .b32⟩
    gdtr := ⟨0#64, 0#16⟩, idtr := ⟨0#64, 0#16⟩, cpl := ring3
    cr0 := .ofBits 0x80000011#64, cr2 := 0#64, cr3 := .ofBits 0#64
    cr4 := .ofBits 0x20#64, cr8 := 0#4, xcr0 := (Xcr0.ofBits 1#64).get rfl
    efer := .known 0x500#64, debug := .initial, xss := 0#64
    xfd := 0#64, xfdErr := 0#64, pkrs := 0#32, uintr := .initial, virt := .initial
    pasid := 0#64, userMsrCtl := 0#64
    star := .ofBits 0#64, lstar := 0#64, cstar := 0#64, fmask := 0#64, kernelGsBase := 0#64
    sysenter := ⟨.null ring0, 0#64, 0#64, 0#16⟩, tscAux := 0#32, tscAdjust := 0#64
    cet := .initial, fred := .initial
    pat := 0x0007040600070406#64, hidden := .initial }

/-- Whether a choice is only about the pieces of a memory access and their order. -/
def aboutPieces : Choice → Bool
  | .tearInLine | .tearAligned16 | .tearUnpromised | .tearInsideLine | .storeTearsMidLine | .tearInsideWord
  | .tearIntoBytes | .accessesReorder | .loadsReorder | .storesReorder | .laterFaultFirst
  | .linesTranslatedApart | .pagesTranslatedTwice => true
  | _ => false

/-- What is there at the end: the vector of the exception, if there is one, the registers and the memory. -/
abbrev Ending := Option Nat × Regs × Contents

/-- The outcomes for each way to answer that the profile admits. An exception leaves the registers as they were
`before` the instruction, and the memory as it is by then. The processor's own function gives an undefined flag,
so that a result is `free` is never taken up: `manual` tries both values anyway. An address is its own
translation, and nothing else uses the memory, so a store lands at once. An instruction that asks for other memory
or anything else gets no answer.

The ways to cut an access into pieces and to order them are too many to try, so `torn` picks one of two: whole
and in order, or as many pieces as the profile admits, the last first. A way left out here can show as a
difference, but can't hide one. -/
def outcomes (p : Profile) (before : Regs) (torn : Bool) (m : Contents) : Prog Regs → Except String (List Ending)
  | .ret r => .ok [(none, r, m)]
  | .exit (.raise e) => .ok [(some e.vector.toNat, before, m)]
  | .exit (.stuck _) => .error "the model makes no claim about it"
  | .exit _ => .error "it stops the processor"
  | .ask (.choice d) k => do
    if aboutPieces d then return ← outcomes p before torn m (k (if (p d).admits torn then torn else !torn))
    let no ← if (p d).admits false then outcomes p before torn m (k false) else pure []
    let taken := (p d).admits true && !(d matches .free _ && (p d).admits false)
    let yes ← if taken then outcomes p before torn m (k true) else pure []
    return no ++ yes
  | .ask (.any bound) k => outcomes p before torn m (k (if torn then bound else 0))
  | .ask (.translate la _) k => outcomes p before torn m (k (.ok la.toNat))
  | .ask (.load loc) k => do
    inWindow loc
    outcomes p before torn m (k (m.read _ loc))
  | .ask (.store _ bytes) k => do
    inWindow bytes.loc
    outcomes p before torn (m.write bytes) (k ())
  | .ask (.rmw _ loc f) k => do
    inWindow loc
    let old := m.read _ loc
    outcomes p before torn (m.write (loc.place (f old))) (k old)
  -- A jump drops prefetched code that was rewritten. Here none was.
  | .ask (.fence .discardRewritten) k => outcomes p before torn m (k ())
  | .ask _ _ => .error "it asks for more than registers and memory"
where
  inWindow (loc : Loc) : Except String Unit :=
    if loc.all window.contains then .ok () else .error "it reaches memory outside the window"

def parseHex (s : String) : Option Nat :=
  if s.isEmpty then none else
    s.toList.foldlM (init := 0) fun n c =>
      if c.isDigit then some (16 * n + (c.toNat - '0'.toNat))
      else if 'a' ≤ c && c ≤ 'f' then some (16 * n + (c.toNat - 'a'.toNat + 10))
      else none

def parseBytes : List Char → Option (List Byte)
  | [] => some []
  | a :: b :: rest => do
    let x ← parseHex (.ofList [a, b])
    return Bits.ofNat 8 x :: (← parseBytes rest)
  | _ => none

def hex (x : Bits 64) : String := .ofList (Nat.toDigits 16 x.toNat)

/-- The window as four numbers. -/
def words (m : Contents) : List (Bits 64) :=
  (List.range 4).map fun n => m.read 64 ((window.drop (8 * n)).take 8)

def filled (words : List (Bits 64)) : Contents :=
  words.zipIdx.foldl (fun m x => m.write (Loc.place ((window.drop (8 * x.2)).take 8) x.1)) (.const 0#8)

def numbers (r : Regs) (m : Contents) : List (Bits 64) :=
  r.flags.toBits :: ((List.range 16).map fun n => r.gpr.get (.ofNumber n)) ++ words m ++ [r.rip]

/-! ## The rules that a case reaches

A rule is a line of the opcode maps, `Decode/Map`: some opcodes, what selects the line, and the instruction that it
gives, with where its operands come from. -/

/-- The conditions as the manuals write them. Features and vector lengths are left out. -/
def conditionText : Decode.When → Option String
  | .mandatory .np => some "NP"
  | .mandatory .p66 => some "66"
  | .mandatory .pF3 => some "F3"
  | .mandatory .pF2 => some "F2"
  | .noRep => some "no F2 or F3"
  | .w .w0 => some "W0"
  | .w .w1 => some "W1"
  | .w .size32 => some "no REX.W"
  | .w .size64 => some "REX.W"
  | .rexB => some "REX.B"
  | .digit n => some s!"/{n}"
  | .modrm byte => some s!"ModRM {hexNat byte}"
  | .register => some "register"
  | .memory => some "memory"
  | .only64 => some "64-bit mode only"
  | .not64 => some "not in 64-bit mode"
  | .amd => some "AMD"
  | .intel => some "Intel"
  | _ => none
where
  hexNat (n : Nat) : String := (String.ofList (Nat.toDigits 16 n)).toUpper

def ruleText (l : Decode.Line) : String :=
  let hexNat := conditionText.hexNat
  let opcodes := hexNat l.first ++ if l.count == 1 then "" else "-" ++ hexNat ((l.first + l.count - 1) % 256)
  let encodings := (l.variants.map fun v =>
    match v.encoding with | .legacy => "legacy" | .vex => "VEX" | .evex => "EVEX").eraseDups
  let conditions := match l.variants with
    | [] => []
    | v :: rest => (v.conditions.filter fun c => rest.all (·.conditions.contains c)).filterMap conditionText
  " ".intercalate ([opcodes] ++ (if encodings == ["legacy"] then [] else ["/".intercalate encodings])
    ++ conditions.map ("(" ++ · ++ ")"))

/-- The rules that can fit each opcode byte, with their numbers. As `Decode.linesByByte`. -/
def rulesByByte : Array (List (Decode.Line × Nat)) :=
  (Array.range 256).map fun byte =>
    Decode.lines.zipIdx.filter fun l => l.1.first % 256 ≤ byte && byte < l.1.first % 256 + l.1.count

/-- What a parser makes of `bytes`, and the bytes that it leaves. -/
def feed {α : Type} : Decode.Parser α → (bytes : List Byte) → Option (α × List Byte)
  | .ret a, rest => some (a, rest)
  | .next k, b :: rest => feed (k b) rest
  | .mayReject _ p, rest | .reserved _ p, rest => feed p rest
  | _, _ => none

/-- The number of the line that gives the instruction `code`, and which of the line's opcodes it has. The decoder's own
`firstFit` gets one line at a time, and the first that makes an instruction of all the bytes is the one. With all lines
it takes the first whose conditions hold, and if that line can't read its operands there is no instruction. So the two
agree wherever the decoder gives an instruction by a line. -/
def ruleOf (d : Decode.Dialect) (code : List Byte) : Option (Nat × Nat) := do
  let (h, rest) ← feed (Decode.Head.parse d Decode.maxLength .empty) code
  let (l, n) ← (rulesByByte.getD h.opcode.toNat []).find? fun (l, _) =>
    match feed (Decode.firstFit (Decode.candidates h [l]) ⟨d, h, .unscaled, none, h.setFields⟩) rest with
    | some (_, []) => true
    | _ => false
  return (n, h.opcode.toNat - l.first % 256)

def dialect (r : Regs) (cpu : CpuModel) : Decode.Dialect :=
  { cpu, mode := r.mode, apxEnabled := false, allSegments := false }

/-- One way that the instructions can go: how it stands, the exception that ended it, and the rules used. -/
structure Path where
  exception : Option Nat
  regs : Regs
  memory : Contents
  rules : List (Nat × Nat)
  /-- `numbers regs memory`, kept since paths are compared often. -/
  numbers : List (Bits 64)

/-- The memory is made new from the window, or each byte would be looked up among all that was ever stored. -/
def Path.of (exception : Option Nat) (r : Regs) (m : Contents) (rules : List (Nat × Nat)) : Path :=
  { exception, regs := r, memory := filled (words m), rules, numbers := _root_.numbers r m }

/-- Paths that stand alike are one from there on, so that their number stays small. It has the rules of all. -/
def merged (all : List Path) : List Path :=
  all.foldl (init := []) fun kept o =>
    let same (k : Path) := k.exception == o.exception && k.numbers == o.numbers
    if kept.any same then
      kept.map fun k => if same k && k.rules != o.rules then { k with rules := (k.rules ++ o.rules).eraseDups } else k
    else kept ++ [o]

/-- After one instruction the `paths` may only differ in flags, which are then undefined. `manual` tried all of them as
0 and all as 1. A later instruction may use them, so here is a path for each way to choose them one by one. -/
def withEachFlag (paths : List Path) : List Path :=
  match paths with
  | [] => []
  | first :: rest =>
    let differ := rest.foldl (fun x o => x ||| (o.regs.flags.toBits ^^^ first.regs.flags.toBits)) 0#64
    (List.range 64).foldl (init := [first]) fun paths n =>
      if differ.getLsbD n then
        paths.flatMap fun o =>
          let r := { o.regs with flags := .ofBits (o.regs.flags.toBits ^^^ (1#64 <<< n)) }
          [o, .of o.exception r o.memory o.rules]
      else paths

/-- One instruction, which is all of `code`. If it leaves a register or the memory open there is no answer: a store in
pieces, say, has to come to the same as a whole one. -/
def runOne (h : Held) (code : List Byte) (o : Path) : Except String (List Path) := do
  if h.cpus.any fun cpu => (decodeBytes (dialect o.regs cpu) code).isNone then
    .error "the model does not decode it, or not with this length"
  let some rule := h.cpus.head?.bind fun cpu => ruleOf (dialect o.regs cpu) code
    | .error "no line of the opcode maps gives it"
  let past := { o.regs with rip := o.regs.rip + Bits.ofNat 64 code.length }
  let ends ← h.cpus.mapM fun cpu => do
    let some i := decodeBytes (dialect o.regs cpu) code | .error "the model does not decode it"
    -- The registers when the instruction began, and those that it works on.
    let run := (i.runWithTraps o.regs ⟨cpu, o.regs⟩ past).bind fun x => .ret x.2
    return (← outcomes h.profile o.regs false o.memory run) ++ (← outcomes h.profile o.regs true o.memory run)
  let paths := merged (ends.flatten.map fun (exception, r, m) => .of exception r m (o.rules ++ [rule]).eraseDups)
  if paths.any fun x => paths.any fun y => x.exception != y.exception || x.numbers.tail != y.numbers.tail then
    .error "one instruction leaves more open than flags"
  return paths

/-- Runs `paths` on, each until an instruction raises an exception or goes on outside of the code. `code` has each
instruction with its address. The model has to take just these bytes for it, no more and no fewer. `most` is how many
instructions may run. That and the limit on the paths are far above what the cases need, and end a wrong model that
loops. -/
def runAll (h : Held) (code : List (Nat × List Byte)) (codeEnd most : Nat) (paths : List Path) : Except String (List Path) :=
  let (done, running) := paths.partition fun o =>
    o.exception.isSome || o.regs.rip.toNat < codeStart || codeEnd ≤ o.regs.rip.toNat
  if running.isEmpty then .ok done else
    if paths.length > 500 then .error "it can go in too many ways" else
    match most with
    | 0 => .error "it runs too long"
    | n + 1 => do
      let next ← running.mapM fun o => do
        let some one := code.lookup o.regs.rip.toNat | .error "it goes on in the middle of an instruction"
        return withEachFlag (← runOne h one o)
      runAll h code codeEnd n (merged (done ++ next.flatten))

def answer (h : Held) (line : String) : Except String String := do
  let code :: _ :: rest := line.splitOn " " | .error "a line without two fields"
  let some parts := (code.splitOn ".").mapM (parseBytes ·.toList) | .error "the bytes cannot be read"
  let (codeEnd, code) := parts.foldl (init := (codeStart, [])) fun (at_, all) one => (at_ + one.length, all ++ [(at_, one)])
  let some (flags :: state) := rest.mapM parseHex | .error "a number cannot be read"
  if state.length != 20 then .error "not 16 registers and 4 numbers of memory"
  let (gpr, memory) := (state.map (Bits.ofNat 64)).splitAt 16
  let all ← runAll h code codeEnd 40 [.of none (registers gpr (Bits.ofNat 64 flags)) (filled memory) []]
  let exception :: others := all.map (·.exception) | .error "no outcome"
  if others.any (· != exception) then .error "it may raise an exception or not"
  let first :: more := all.map (·.numbers) | .error "no outcome"
  let both := more.foldl (·.zipWith (· &&& ·) ·) first
  let either := more.foldl (·.zipWith (· ||| ·) ·) first
  let rules := (all.flatMap (·.rules)).eraseDups.map fun (rule, opcode) => s!"{rule}.{opcode}"
  return " ".intercalate (",".intercalate rules :: (exception.map toString).getD "none" :: (both ++ either).map hex)

partial def loop (h : Held) (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  match answer h line.trimAscii.toString with
  | .ok s => output.putStrLn s
  | .error e => output.putStrLn ("! " ++ e)
  loop h input output

def main : List String → IO UInt32
  | ["family", signature] => do
    let some x := parseHex signature | IO.eprintln "the signature is not hexadecimal"; return 2
    IO.println (((chips.find? (·.2.includes (Bits.ofNat 32 x))).map (·.1)).getD "none")
    return 0
  | ["rules"] => do
    for l in Decode.lines do IO.println s!"{l.count} {ruleText l}"
    return 0
  | [name] => do
    let some h := held name | IO.eprintln s!"no vendor or chip {name}"; return 2
    loop h (← IO.getStdin) (← IO.getStdout)
    return 0
  | _ => do
    IO.eprintln "usage: x86-oracle VENDOR|CHIP, x86-oracle family SIGNATURE, or x86-oracle rules"
    return 2
