-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import X86.Chip.Claim
import X86.Cycle
import X86.Decode.Encodable

/-! Runs instructions, one or a few in a row, on the model, for `compare.py`. An input line is `CODE LAND FLAGS R0 ..
R15 M0 .. M9` in hexadecimal: the bytes of the instructions with a dot between two of them, where the last may jump to
(which only `cpu.c` needs), RFLAGS, the registers in the order of their numbers, and 80 bytes of memory from `window` on
as ten little-endian numbers. MXCSR and the lower 256 bits of 16 vector registers may follow, as `X V0 .. V15`, or MXCSR,
all 32 vector registers of 512 bits and the 8 masks, as `X V0 .. V31 K0 .. K7`. For MMX the x87 state follows V15, as
`S P0 .. P7`: the status word, above it 16 bits with one for each register in use, and above them the control word, and
then all 80 bits of the registers, by number and not from the top on. For an estimate `=` may follow, with the register
that the real processor gave.

`32:` or `16:` in front of CODE says that it is code of that size. `cpu.c` gives it segments of its own, and LAND, RIP and
every address in a register are offsets in these.

The argument says what the model is held to, as `Evidence` does. A vendor (`intel`, `amd`) means its
manual, which leaves some flags open. A chip (`zen3`) means that chip as `Chip/Standing` and `Chip/Results`
describe it, which leaves nothing open here. After it may come what CPUID reports, as `cpu.c` prints it, for the
features that the processor has.

The output line is `RULES EXCEPTION FLAGS R0 .. M9 RIP FLAGS R0 .. M9 RIP`, and with vectors X V0 .. after each RIP.
RULES are `RULE.OPCODE` for each instruction that ran, with commas between: the number of the line in the model's
opcode maps that decoded it, and which of the opcodes of that line it has, from 0. EXCEPTION is `none`, or the vector
in decimal of the one that the instruction raises. The first half of the numbers has the bits that are 1 in every
outcome that the model allows, the second those that are 1 in at least one, so a bit on which they differ is open. How
open bits depend on each other is lost. If the model has no answer, the line is `!` and why. If the manual lets the
processor choose between whole outcomes, there is such a line for each, with ` | ` between them.

`x86-oracle family SIGNATURE` prints the chip that the model takes a CPUID signature for, or `none`.
`x86-oracle rules` prints a line `COUNT TEXT` for each line of the opcode maps, in order: how many opcodes it has,
and the opcodes with what selects the line.
`x86-oracle encodings VENDOR CPUID` prints `RULE FIRST COUNT ENCODING PREFIX W LENGTH DIGIT MODRM PLACE SCALE ELEMENT`
for each way in 64-bit code, or with `short` after it in 32- and 16-bit code, to encode a vector instruction with MMX, SSE, VEX or EVEX that the processor has the features for.
`x86-oracle length VENDOR CPUID` reads code and prints how long its first instruction is, or 0. -/

open X86

def chips : List (String × Chip) :=
  [("skylake", .skylake), ("cascadeLake", .cascadeLake), ("iceLake", .iceLake),
   ("sapphireRapids", .sapphireRapids), ("emeraldRapids", .emeraldRapids),
   ("graniteRapids", .graniteRapids), ("zen1", .zen1), ("zen2", .zen2), ("zen3", .zen3),
   ("zen4", .zen4), ("zen5", .zen5)]

/-- What the model is held to: a processor for each way to fill in undefined bits, and the profile. -/
structure Held where
  cpus : List CpuModel
  /-- More of them, which only differ in the NaN that a dot product gives. -/
  forDotProducts : List CpuModel := []
  /-- More of them for an estimate, whose error the manual only bounds. Each takes one element of the register that the
  real processor gave for its own result. The model takes that only within the bound, or else the exact result. -/
  forEstimates : (register bits : Nat) → List CpuModel := fun _ _ => []
  profile : Profile

/-- What CPUID gives for each leaf and subleaf that `cpu.c` asked for. -/
abbrev Leaves := List ((Nat × Nat) × CpuidResult)

def processor (leaves : Leaves) (vendor : Vendor) (result : ChipResult → (n : Nat) → List Nat → Bits n) : CpuModel where
  vendor := vendor
  cpuid leaf subleaf := (leaves.lookup (leaf, subleaf)).getD ⟨0#32, 0#32, 0#32, 0#32⟩
  result := result
  lacksMsr _ := true
  features f := vendor.chipFeatures.contains f ||
    (((leaves.lookup (f.leaf, f.subleaf)).map fun r => (r.get f.reg).bit f.bit).getD false)
  vmx := .absent

/-- Undefined bits are all 0 or all 1. A dot product may give any NaN among its inputs, of which there are at most 8
after the number of the lane. -/
def manual (leaves : Leaves) (vendor : Vendor) : Held where
  cpus := [processor leaves vendor fun _ n _ => 0#n, processor leaves vendor fun _ n _ => Bits.allOnes n]
  forDotProducts := (List.range' 1 8).map fun k =>
    processor leaves vendor fun u n inputs => if u matches .dotNan then Bits.ofNat n (inputs.getD k 0) else 0#n
  forEstimates register bits := (List.range (512 / bits)).map fun k =>
    processor leaves vendor fun _ n _ => Bits.ofNat n (register >>> (bits * k))
  profile := vendor.profile

def measured (leaves : Leaves) (chip : Chip) : Held :=
  let vendor : Vendor := if chip.isIntel then .intel else .amd
  { cpus := [processor leaves vendor fun u n inputs => ((Evidence.measured chip).knownResult u n inputs).getD 0#n]
    profile := vendor.profile.seenOn chip }

def held (leaves : Leaves) (name : String) : Option Held :=
  match name with
  | "intel" => some (manual leaves .intel)
  | "amd" => some (manual leaves .amd)
  | _ => (chips.lookup name).map (measured leaves)

/-- Where `cpu.c` puts the instruction, as RIP has it. The segment of 32- and 16-bit code starts 32 KB before. -/
def codeStart : CodeSize → Nat
  | .code16 | .code32 => 0x8000
  | _ => 0x20000000

/-- The data that a case has: 16 bytes at the end of one page and 64 at the start of the next. -/
def window : Loc := List.range' 0x20010FF0 80

/-- How many numbers of 64 bits the window is. -/
def windowWords : Nat := window.length / 8

/-- The vector registers that a case has: none, those of AVX, those and the x87 registers, which MMX uses, or those of
AVX-512 with its masks. -/
inductive Vectors | none | avx | mmx | avx512
  deriving DecidableEq

def Vectors.registers : Vectors → Nat
  | .none => 0
  | .avx | .mmx => 16
  | .avx512 => 32

/-- How many numbers describe them, with MXCSR, the x87 state and the masks. -/
def Vectors.count : Vectors → Nat
  | .none => 0
  | .avx => 1 + 16
  | .mmx => 1 + 16 + 1 + 8
  | .avx512 => 1 + 32 + 8

/-- The x87 state from the words, that is status, registers in use and control, and the registers. -/
def x87Of (values : List Nat) : X87 :=
  let words := Bits.ofNat 48 (values.headD 0)
  { (X87.initial.withShortTags (words.slice 16 8)) with
    status := .ofBits (words.slice 0 16), control := .ofBits (words.slice 32 16)
    reg := .ofFn fun n => Bits.ofNat 80 ((values.drop (1 + n.toNat)).headD 0) }

/-- As `x87Of` reads it. -/
def x87Numbers (x : X87) : List Nat :=
  (x.control.toBits ++ (0#8 ++ x.shortTags) ++ x.statusWord).toNat ::
    (List.range 8).map fun n => (x.reg.get (Bits.ofNat 3 n)).toNat

/-- The code segment, and the one for data and the stack, that code of this size has. For 64-bit code they are those of
Linux. For the others `cpu.c` makes them in the local table: the first has all 4 GB, the second 64 KB. -/
def segments : CodeSize → Segment × Segment
  | .code32 => pair .code32 0x07#16 0x0F#16
  | .code16 => pair .code16 0x17#16 0x1F#16
  | _ => (.flatCode64 (.ofBits 0x33#16) ring3, .flatData (.ofBits 0x2B#16) ring3)
where
  pair (size : CodeSize) (code data : Bits 16) : Segment × Segment :=
    ({ Segment.flatCode32 (.ofBits code) ring3 with
        base := 0x1FFF8000#64, kind := .codeSegment size (readable := true) (conforming := false) },
      { Segment.flatData (.ofBits data) ring3 with
        base := 0x20010000#64, limit := 0xFFFF#32, spareBits := Segment.accessedBit
        kind := .dataSegment (big := size matches .code32) (writable := true) (expandsDown := false) })

/-- User code in long mode, where the system has enabled SSE, AVX and, if the case has it, AVX-512. `values` is
MXCSR, the vector registers and the x87 state or the masks, or empty. -/
def registers (gpr : List (Bits 64)) (rflags : Bits 64) (vectors : Vectors) (values : List Nat)
    (size : CodeSize := .code64) : Regs :=
  let (code, data) := segments size
  let masks := if vectors = .avx512 then values.drop (1 + vectors.registers) else []
  { gpr := gpr.zipIdx.foldl (fun t x => t.set (.ofNumber x.2) x.1) (.const 0#64)
    vec := ((values.drop 1).take vectors.registers).zipIdx.foldl (fun t x => t.set (Bits.ofNat 5 x.2) (Bits.ofNat 512 x.1))
      (.const 0#512)
    mask := masks.zipIdx.foldl (fun t x => t.set ⟨Bits.ofNat 3 x.2⟩ (Bits.ofNat 64 x.1))
      (.const 0#64)
    rip := Bits.ofNat 64 (codeStart size), flags := .ofBits rflags
    systemFlags := .ofBits 0x202#64
    mxcsr := (values.head?.map fun x => .ofBits (Bits.ofNat 32 x)).getD .initial, pkru := 0#32, ssp := 0#64
    x87 := (if vectors = .mmx then x87Of (values.drop (1 + vectors.registers)) else .initial), tiles := .initial
    cs := code
    ss := data, ds := data, es := data, fs := data, gs := data
    ldtr := .empty (.null ring0), tr := ⟨⟨.null ring0, ⟨0#64, 0xFFFF#32⟩, 0x8B#16⟩, .b32⟩
    gdtr := ⟨0#64, 0#16⟩, idtr := ⟨0#64, 0#16⟩, cpl := ring3
    cr0 := .ofBits 0x80000033#64, cr2 := 0#64, cr3 := .ofBits 0#64
    cr4 := .ofBits 0x40620#64, cr8 := 0#4, xcr0 := (if vectors = .avx512 then (Xcr0.ofBits 0xE7#64).get rfl else (Xcr0.ofBits 7#64).get rfl)
    efer := .known 0x500#64, debug := .initial, xss := 0#64
    xfd := 0#64, xfdErr := 0#64, pkrs := 0#32, uintr := .initial, virt := .initial
    pasid := 0#64, userMsrCtl := 0#64
    star := .ofBits 0#64, lstar := 0#64, cstar := 0#64, fmask := 0#64, kernelGsBase := 0#64
    sysenter := ⟨.null ring0, 0#64, 0#64, 0#16⟩, tscAux := 0#32, tscAdjust := 0#64
    cet := .initial, fred := .initial
    pat := 0x0007040600070406#64, hidden := .initial }

/-- Whether a choice is only about the pieces of a memory access, their order and whether one is done twice, or about what
else is translated or tried, such as a lane that the mask leaves out. All memory that an answer may reach is there, and
nothing else uses it. AMD's manual lets a scatter store overlapping lanes in any order, but its cases have none. -/
def aboutPieces : Choice → Bool
  | .tearInLine | .tearAligned16 | .tearUnpromised | .tearInsideLine | .storeTearsMidLine | .tearInsideWord
  | .tearIntoBytes | .accessesReorder | .loadsReorder | .storesReorder | .laterFaultFirst
  | .linesTranslatedApart | .pagesTranslatedTwice | .partOrderFree | .partialStoreOnFault | .repeatedLoads
  | .upperHalfApart | .wideStoreHalvesApart | .vmovddupReadsLess | .laterLanesTried
  | .unselectedLaneTranslated | .maskedTriedWhole | .maskedMadeWhole | .maskedRangeFirst | .maskedStoreProbesEnds
  | .maskedFaultAnywhere | .maskmovChecksAll | .maskmovHalvesChecked | .maskmovUpperFirst
  | .scatterOverlapReorders | .wideStoresRepeat | .gatherElementTears => true
  | _ => false

/-- What is there at the end: the vector of the exception, if there is one, the registers and the memory. -/
abbrev Ending := Option Nat × Regs × Contents

/-- The outcomes for each way to answer that the profile admits. An exception leaves the registers as they were
`before` the instruction, but for what the instruction asks to `persist`, such as the flags of MXCSR,
and the memory as it is by then. The processor's own function gives an undefined flag,
so that a result is `free` is never taken up: `manual` tries both values anyway. An address is its own
translation, and nothing else uses the memory, so a store lands at once. An instruction that asks for other memory
or anything else gets no answer. That a load like MOVNTDQA passes others makes no difference here either, though the
model then allows it any value.

The ways to cut an access into pieces and to order them are too many to try, so `torn` picks one of two: whole
and in order, or as many pieces as the profile admits, the last first. A way left out here can show as a
difference, but can't hide one.

A choice between two halves the `ways` that are left for each, so that no instruction takes all the memory. -/
def outcomes (p : Profile) (before : Regs) (torn : Bool) (ways : Nat) (m : Contents) :
    Prog Regs → Except String (List Ending)
  | .ret r => .ok [(none, r, m)]
  | .exit (.raise e) => .ok [(some e.vector.toNat, before, m)]
  | .exit (.stuck _) => .error "the model makes no claim about it"
  | .exit _ => .error "it stops the processor"
  | .ask (.choice d) k => do
    if d matches .nonTemporalLoadsReorder then return ← outcomes p before torn ways m (k (!(p d).admits false))
    -- A processor may round an estimate that others give exactly. The model still allows the exact one then.
    if d matches .estimateOnlyBounded then return ← outcomes p before torn ways m (k ((p d).admits true))
    -- Any of the lanes may flag what they would if masked. All that this adds is PE, so none and all give every outcome.
    if d matches .halfFaultFlagsFree then return ← outcomes p before torn ways m (k (if (p d).admits torn then torn else !torn))
    if aboutPieces d then return ← outcomes p before torn ways m (k (if (p d).admits torn then torn else !torn))
    let taken := (p d).admits true && !(d matches .free _ && (p d).admits false)
    let ways := if taken && (p d).admits false then ways / 2 else ways
    if ways == 0 then .error "it can go in too many ways"
    let no ← if (p d).admits false then outcomes p before torn ways m (k false) else pure []
    let yes ← if taken then outcomes p before torn ways m (k true) else pure []
    return no ++ yes
  | .ask (.any bound) k => outcomes p before torn ways m (k (if torn then bound else 0))
  | .ask (.translate la _) k => outcomes p before torn ways m (k (.ok la.toNat))
  | .ask (.load loc) k => do
    inWindow loc
    outcomes p before torn ways m (k (m.read _ loc))
  | .ask (.store _ bytes) k => do
    inWindow bytes.loc
    outcomes p before torn ways (m.write bytes) (k ())
  | .ask (.rmw _ loc f) k => do
    inWindow loc
    let old := m.read _ loc
    outcomes p before torn ways (m.write (loc.place (f old))) (k old)
  -- A jump drops prefetched code that was rewritten. Here none was.
  | .ask (.fence .discardRewritten) k => outcomes p before torn ways m (k ())
  | .ask (.persist f) k => outcomes p (f before) torn ways m (k ())
  | .ask _ _ => .error "it asks for more than registers and memory"
where
  inWindow (loc : Loc) : Except String Unit :=
    if loc.all window.contains then .ok () else .error "it reaches memory outside the window"

/-- Sixteen digits at a time, since a number of the machine is much faster than a longer one. -/
def parseHex (s : String) : Option Nat :=
  if s.isEmpty then none else go s.toList (s.length % 16) 0 0
where
  go : List Char → (left : Nat) → UInt64 → Nat → Option Nat
    | [], _, word, high => some (high + word.toNat)
    | c :: rest, left, word, high => do
      let digit ← if '0' ≤ c && c ≤ '9' then some (c.val - '0'.val).toUInt64
        else if 'a' ≤ c && c ≤ 'f' then some (c.val - 'a'.val + 10).toUInt64 else none
      if left == 0 then go rest 15 digit ((high + word.toNat) <<< 64) else go rest (left - 1) (16 * word + digit) high

def parseBytes : List Char → Option (List Byte)
  | [] => some []
  | a :: b :: rest => do
    let x ← parseHex (.ofList [a, b])
    return Bits.ofNat 8 x :: (← parseBytes rest)
  | _ => none

def hex (n : Nat) : String :=
  .ofList (go (n.log2 / 64 + 1) n [])
where
  /-- The digits of `most` words, the lowest last, before `rest`. The highest word has no zeros in front. -/
  go : (most : Nat) → Nat → List Char → List Char
    | 0, _, rest => rest
    | most + 1, n, rest =>
      let high := n >>> 64
      go most high (digits (if high == 0 then 1 else 16) 16 n.toUInt64 rest)
  digits (least : Nat) : (most : Nat) → UInt64 → List Char → List Char
    | 0, _, rest => rest
    | most + 1, word, rest =>
      if word == 0 && 16 - (most + 1) ≥ least then rest else
        digits least most (word >>> 4) (Nat.digitChar (word &&& 15).toNat :: rest)

/-- The window as numbers of 64 bits. -/
def words (m : Contents) : List (Bits 64) :=
  (List.range windowWords).map fun n => m.read 64 ((window.drop (8 * n)).take 8)

def filled (words : List (Bits 64)) : Contents :=
  words.zipIdx.foldl (fun m x => m.write (Loc.place ((window.drop (8 * x.2)).take 8) x.1)) (.const 0#8)

/-- All of a state that is compared, in the order of the output. -/
def numbers (r : Regs) (m : Contents) (vectors : Vectors) : List Nat :=
  r.flags.toBits.toNat :: ((List.range 16).map fun n => (r.gpr.get (.ofNumber n)).toNat) ++ (words m).map (·.toNat)
    ++ [r.rip.toNat] ++ (if vectors = .none then [] else [r.mxcsr.toBits.toNat])
    ++ ((List.range vectors.registers).map fun n =>
      let whole := (r.vec.get (Bits.ofNat 5 n)).toNat
      if vectors = .avx512 then whole else whole % 2 ^ 256)
    ++ (if vectors = .mmx then x87Numbers r.x87 else [])
    ++ if vectors = .avx512 then (List.range 8).map fun n => (r.mask.get ⟨Bits.ofNat 3 n⟩).toNat else []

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

/-- The first opcode of a rule. -/
def firstOpcode (rule : Nat × Nat) : Nat :=
  (Decode.lines[rule.1]?.map (·.first)).getD 0

/-- Whether `v` has an operand in an MMX register, or is EMMS. Where a line also has a form with 66, the one without a
prefix is on MMX registers. -/
def usesMmx (l : Decode.Line) (v : Decode.Variant) : Bool :=
  let has (p : Decode.MandatoryPrefix) (x : Decode.Variant) :=
    x.encoding == .legacy && x.conditions.contains (.mandatory p)
  has .np v && (l.variants.any (has .p66) || [0x0F2A, 0x0F2C, 0x0F2D, 0x0F6E, 0x0F6F, 0x0F70, 0x0F77, 0x0F7E, 0x0F7F,
      0x0FC4, 0x0FC5, 0x0FD7, 0x0FE7, 0x0FF7].contains l.first)
    || has .p66 v && [0x0F2A, 0x0F2C, 0x0F2D].contains l.first
    || (has .pF3 v || has .pF2 v) && l.first == 0x0FD6

/-- The bits of an element, if the rule is a dot product, DPPS or DPPD. Each element may be any NaN among its inputs. -/
def dotProduct (rule : Nat × Nat) : Option Nat :=
  [(0x0F3A40, 32), (0x0F3A41, 64)].lookup (firstOpcode rule)

/-- The bits of an element, if the rule is an estimate of `1 / x` or `1 / √x`. Each element has an error of its own. -/
def estimate (rule : Nat × Nat) : Option Nat :=
  let first := firstOpcode rule
  if [0x0F52, 0x0F53].contains first then some 32
  else if [0x0F384C, 0x0F384D, 0x0F384E, 0x0F384F].contains first then
    let wide := (Decode.lines[rule.1]?.map fun l => l.variants.any (·.conditions.contains (.w .w1))).getD false
    some (if wide then 64 else 32)
  else if [0x64C, 0x64D, 0x64E, 0x64F].contains first then some 16
  else none

/-- The bits of an element, if the manual allows each element several values, whatever the others have. -/
def openElement (rule : Nat × Nat) : Option Nat := dotProduct rule <|> estimate rule

/-- Whether the manual leaves part of a vector open: a dot product, an estimate, or EXTRQ and INSERTQ, which leave the
upper half of the register undefined. -/
def leavesVectorOpen (rule : Nat × Nat) : Bool :=
  (openElement rule).isSome || [0x0F78, 0x0F79].contains (firstOpcode rule)

def dialect (r : Regs) (cpu : CpuModel) : Decode.Dialect :=
  { cpu, mode := r.mode, apxEnabled := false, allSegments := false }

/-- How the instruction `code` is written: with VEX, EVEX or neither. -/
def encodingOf (d : Decode.Dialect) (code : List Byte) : Option Insn.Encoding :=
  (feed (Decode.Head.parse d Decode.maxLength .empty) code).map (·.1.encoding)

/-- Whether the manual lets a processor choose between whole outcomes. PUSH of a segment register with 32 bits may write
all of them or only the lower half. On AMD, AAA and AAS may carry from AL into AH or not. CVTPI2PS and CVTPI2PD from
memory may use the MMX unit or not, which shows in the x87 state. The others are instructions with EVEX. An aligned move
whose mask has no lane may fault or not if its operand is misaligned. VFIXUPIMM may treat its exceptions as masked.
VREDUCE and VSCALEF may flag one more or less in MXCSR. -/
def choosesOutcome (d : Decode.Dialect) (rule : Nat × Nat) (code : List Byte) : Bool :=
  match encodingOf d code with
  | some .legacy => [0x06, 0x0E, 0x16, 0x1E].contains (firstOpcode rule) ||
    d.cpu.vendor == .amd && [0x37, 0x3F].contains (firstOpcode rule) ||
    firstOpcode rule == 0x0F2A && Decode.lines[rule.1]?.any fun l => l.variants.any (usesMmx l)
  | some .evex =>
    [0x0F28, 0x0F29, 0x0F6F, 0x0F7F, 0x0F3A54, 0x0F3A55, 0x0F3A56, 0x0F3A57, 0x0F382C, 0x0F382D, 0x62C,
      0x62D].contains (firstOpcode rule)
  | _ => false

/-- Whether the results of the rule are 16-bit floats that can overflow or underflow. Conversions with FP16 share opcodes
with those to other formats, and the prefix or W tells them apart. -/
def roundsToHalf (rule : Nat × Nat) : Bool :=
  let has (c : Decode.When) := (Decode.lines[rule.1]?.map fun l => l.variants.all (·.conditions.contains c)).getD false
  match firstOpcode rule with
  | 0x0F3A1D | 0x0F3867 | 0x51D | 0x52A | 0x551 | 0x558 | 0x559 | 0x55C | 0x55E => true
  | 0x55A => has (.w .w1)
  | 0x55B => has (.mandatory .np)
  | 0x57A => has (.mandatory .pF2)
  | 0x57B => has (.mandatory .pF3)
  | 0x57D => has (.mandatory .pF3) || has (.mandatory .pF2)
  | first => [0x656, 0x657, 0x6D6, 0x6D7].contains first || 0x696 ≤ first && first ≤ 0x6BF

/-- Whether an instruction that faults may flag more in MXCSR than what it faults for. AMD's manual lets the SSE
instructions of several steps do so: HADDPS, HSUBPD and the like, DPPS and DPPD. An instruction with VEX or EVEX that
rounds to 16 bits may flag what it would if the exception were masked. -/
def mayFlagMore (d : Decode.Dialect) (rule : Nat × Nat) (code : List Byte) : Bool :=
  match encodingOf d code with
  | some .legacy => d.cpu.vendor == .amd && [0x0F7C, 0x0F7D, 0x0F3A40, 0x0F3A41].contains (firstOpcode rule)
  | some .vex | some .evex => roundsToHalf rule
  | none => false

/-- One way that the instructions can go: how it stands, the exception that ended it, and the rules used. -/
structure Path where
  exception : Option Nat
  regs : Regs
  memory : Contents
  rules : List (Nat × Nat)
  /-- `numbers regs memory vectors`, kept since paths are compared often. -/
  numbers : List Nat
  /-- What `numbers` has of the vectors. -/
  vectors : Vectors

/-- The memory is made new from the window, or each byte would be looked up among all that was ever stored. -/
def Path.of (exception : Option Nat) (r : Regs) (m : Contents) (rules : List (Nat × Nat))
    (vectors : Vectors) : Path :=
  { exception, regs := r, memory := filled (words m), rules, numbers := _root_.numbers r m vectors, vectors }

/-- Whether two outcomes of one instruction are the same but for the status flags. With `mayFlag` the flags of MXCSR may
differ too after #XM. -/
def Path.agrees (mayFlag : Bool) (x y : Path) : Bool :=
  let rest (o : Path) :=
    if mayFlag && o.exception == some 19 then
      let mxcsr := { o.regs.mxcsr with raised := Table.const false }
      (_root_.numbers { o.regs with mxcsr } o.memory o.vectors).tail
    else o.numbers.tail
  x.exception == y.exception && rest x == rest y

/-- Paths that stand alike are one from there on, so that their number stays small. It has the rules of all. -/
def merged (all : List Path) : List Path :=
  all.foldl (init := []) fun kept o =>
    let same (k : Path) := k.exception == o.exception && k.numbers == o.numbers
    if kept.any same then
      kept.map fun k => if same k && k.rules != o.rules then { k with rules := (k.rules ++ o.rules).eraseDups } else k
    else kept ++ [o]

/-- After one instruction, `paths` that only differ in flags leave these undefined. `manual` tried all of them as 0 and
all as 1. A later instruction may use them, so here is a path for each way to choose them one by one. Paths that differ
in more are apart. -/
def withEachFlag (paths : List Path) : List Path :=
  let alike (x y : Path) := x.exception == y.exception && x.numbers.tail == y.numbers.tail
  let firsts := paths.foldl (init := []) fun kept o => if kept.any (alike o) then kept else kept ++ [o]
  firsts.flatMap fun first => eachFlag first (paths.filter (alike first))
where
  eachFlag (first : Path) (rest : List Path) : List Path :=
    let differ := rest.foldl (fun x o => x ||| (o.regs.flags.toBits ^^^ first.regs.flags.toBits)) 0#64
    (List.range 64).foldl (init := [first]) fun paths n =>
      if differ.getLsbD n then
        paths.flatMap fun o =>
          let r := { o.regs with flags := .ofBits (o.regs.flags.toBits ^^^ (1#64 <<< n)) }
          [o, .of o.exception r o.memory o.rules o.vectors]
      else paths

/-- What `once` comes to from `r` and `m`. AMD's manual lets an instruction do a part, such as its flags, and then start
again. That is a run which ends where it began, and here it goes on until the instruction is done. An instruction that
only ever starts again gets no answer. -/
def untilDone (once : Regs → Contents → Except String (List Ending)) (r : Regs) (m : Contents) :
    Except String (List Ending) := do
  let all ← go 8 [] r m
  if all.isEmpty then .error "it starts again and never ends" else return all
where
  /-- From a state that was there before nothing new can come, so a way back to one adds no ending. `most` is far above
  the number of states that a case needs. -/
  go (most : Nat) (seen : List (List Nat)) (r : Regs) (m : Contents) : Except String (List Ending) := do
    let state (r : Regs) (m : Contents) := r.systemFlags.toBits.toNat :: numbers r m .avx512
    let ends ← once r m
    let (again, done) := ends.partition fun (exception, after, _) => exception.isNone && after.rip == r.rip
    let seen := state r m :: seen
    let next := again.foldl (init := []) fun kept (_, r, m) =>
      if (seen ++ kept.map (·.1)).contains (state r m) then kept else kept ++ [(state r m, r, m)]
    match most with
    | 0 => .error "it starts again too often"
    | n + 1 => return done ++ (← next.mapM fun (_, r, m) => go n seen r m).flatten

/-- One instruction, which is all of `code`. If it leaves a register or the memory open on one processor there is no
answer: a store in pieces, say, has to come to the same as a whole one. `given` is the register that the real processor
gave for an estimate. -/
def runOne (h : Held) (code : List Byte) (given : Option Nat) (o : Path) : Except String (List Path) := do
  if h.cpus.any fun cpu => (decodeBytes (dialect o.regs cpu) code).isNone then
    .error "the model does not decode it, or not with this length"
  let some rule := h.cpus.head?.bind fun cpu => ruleOf (dialect o.regs cpu) code
    | .error "no line of the opcode maps gives it"
  let chooses := h.cpus.any fun cpu => choosesOutcome (dialect o.regs cpu) rule code
  let mayFlag := h.cpus.any fun cpu => mayFlagMore (dialect o.regs cpu) rule code
  let cpus := h.cpus ++ (if (dotProduct rule).isSome then h.forDotProducts else [])
    ++ match given, estimate rule with
      | some register, some bits => h.forEstimates register bits
      | _, _ => []
  let ends ← cpus.mapM fun cpu => do
    let some i := decodeBytes (dialect o.regs cpu) code | .error "the model does not decode it"
    -- The registers when the instruction began, and those that it works on.
    let once (r : Regs) (m : Contents) := do
      let past := { r with rip := r.rip + Bits.ofNat 64 code.length }
      let run := (i.runWithTraps r ⟨cpu, r⟩ past).bind fun x => .ret x.2
      return (← outcomes h.profile r false 65536 m run) ++ (← outcomes h.profile r true 65536 m run)
    let all ← if o.vectors ≠ .none then untilDone once o.regs o.memory else once o.regs o.memory
    let paths := merged (all.map fun (exception, r, m) => .of exception r m (o.rules ++ [rule]).eraseDups o.vectors)
    if !chooses && paths.any fun x => paths.any fun y => !x.agrees mayFlag y then
      .error "one instruction leaves more open than flags"
    return paths
  let paths := merged ends.flatten
  if !chooses && !leavesVectorOpen rule && paths.any fun x => paths.any fun y => !x.agrees mayFlag y then
    .error "one instruction leaves more open than flags"
  return paths

/-- Runs `paths` on, each until an instruction raises an exception or goes on outside of the code. `code` has each
instruction with its address, and `given` is as in `runOne`. The model has to take just these bytes for it, no more
and no fewer. `most` is how many instructions may run. That and the limit on the paths are far above what the cases
need, and end a wrong model that loops. -/
def runAll (h : Held) (code : List (Nat × List Byte)) (given : Option Nat) (codeEnd most : Nat) (paths : List Path) :
    Except String (List Path) :=
  let (done, running) := paths.partition fun o =>
    o.exception.isSome || o.regs.rip.toNat < codeStart o.regs.cs.codeSize || codeEnd ≤ o.regs.rip.toNat
  if running.isEmpty then .ok done else
    if paths.length > 500 then .error "it can go in too many ways" else
    match most with
    | 0 => .error "it runs too long"
    | n + 1 => do
      let next ← running.mapM fun o => do
        let some one := code.lookup o.regs.rip.toNat | .error "it goes on in the middle of an instruction"
        return withEachFlag (← runOne h one given o)
      runAll h code given codeEnd n (merged (done ++ next.flatten))

/-- An answer that all these outcomes have together. -/
def together (vectors : Vectors) (all : List Path) : Except String String := do
  let exception :: others := all.map (·.exception) | .error "no outcome"
  if others.any (· != exception) then .error "it may raise an exception or not"
  if vectors matches .avx | .avx512 && all.any (·.regs.x87.inUse.get 0#3) then .error "it uses the MMX registers"
  let first :: more := all.map (·.numbers) | .error "no outcome"
  let both := more.foldl (·.zipWith (· &&& ·) ·) first
  let either := more.foldl (·.zipWith (· ||| ·) ·) first
  let rules := (all.flatMap (·.rules)).eraseDups.map fun (rule, opcode) => s!"{rule}.{opcode}"
  -- An element that is a mix of two is neither of them, so here is each outcome too.
  let outcomes := match vectors != .none, all.findSome? (·.rules.findSome? openElement) with
    | true, some bits => toString bits :: (first :: more).flatten.map hex
    | _, _ => []
  return " ".intercalate (",".intercalate rules :: (exception.map toString).getD "none" :: (both ++ either).map hex ++ outcomes)

/-- The size that is in front of the code, and the code. -/
def sizeAndCode (s : String) : CodeSize × String :=
  match s.splitOn ":" with
  | ["32", code] => (.code32, code)
  | ["16", code] => (.code16, code)
  | _ => (.code64, s)

def answer (h : Held) (line : String) : Except String String := do
  let code :: _ :: rest := line.splitOn " " | .error "a line without two fields"
  let (size, code) := sizeAndCode code
  let some parts := (code.splitOn ".").mapM (parseBytes ·.toList) | .error "the bytes cannot be read"
  let (codeEnd, code) := parts.foldl (init := (codeStart size, [])) fun (at_, all) one => (at_ + one.length, all ++ [(at_, one)])
  let (given, rest) := match rest.getLast?.map (·.toList) with
    | some ('=' :: register) => (parseHex (.ofList register), rest.dropLast)
    | _ => (none, rest)
  let some (flags :: state) := rest.mapM parseHex | .error "a number cannot be read"
  let some kind := [Vectors.none, .avx, .mmx, .avx512].find? fun v => state.length == 16 + windowWords + v.count
    | .error s!"not 16 registers, {windowWords} numbers of memory, and none, 17, 26 or 41 of vectors"
  let (gpr, more) := state.splitAt 16
  let (memory, vectors) := more.splitAt windowWords
  let regs := registers (gpr.map (Bits.ofNat 64)) (Bits.ofNat 64 flags) kind vectors size
  let start := Path.of none regs (filled (memory.map (Bits.ofNat 64))) [] kind
  let all ← runAll h code given codeEnd 40 [start]
  let chooses := match code with
    | [(_, one)] => h.cpus.any fun cpu =>
      let d := dialect start.regs cpu
      (ruleOf d one).any (choosesOutcome d · one)
    | _ => false
  -- Each outcome is an answer of its own then.
  if chooses then return " | ".intercalate (← all.mapM fun o => together kind [o])
  together kind all

/-- `LEAF.SUBLEAF.EAX.EBX.ECX.EDX` with commas between, in hexadecimal. -/
def parseLeaves (s : String) : Option Leaves :=
  (s.splitOn ",").mapM fun one => do
    let [leaf, subleaf, a, b, c, d] ← (one.splitOn ".").mapM parseHex | none
    return ((leaf, subleaf), ⟨Bits.ofNat 32 a, Bits.ofNat 32 b, Bits.ofNat 32 c, Bits.ofNat 32 d⟩)

def masks : List Feature := [.avx512f, .avx512bw, .avx512dq]

def tilesOrApx : List Feature :=
  [.amxTile, .amxInt8, .amxBf16, .amxFp16, .amxComplex, .amxFp8, .amxAvx512, .amxMovrs, .apxNciNddNf]

/-- The lengths of vectors that `v` has in 64-bit code, or with `short` in 32- and 16-bit code, if `cpu` has the features. What works on tiles or needs APX has
none: `registers` has that state disabled, whatever the system does. -/
def vectorLengths (cpu : CpuModel) (short : Bool) (l : Decode.Line) (v : Decode.Variant) : List Insn.Length :=
  let known (length : Insn.Length) := v.conditions.all fun
    | .has f => cpu.has f && !tilesOrApx.contains f
    | .hasUnless512 f => length matches .v512 || cpu.has f
    | .avx10v2 => 2 ≤ cpu.avx10Version
    | .avx10Aux => 2 ≤ cpu.avx10Version || cpu.has .avx10 && cpu.has .avx10Aux
    | .amd => cpu.vendor == .amd
    | .intel => cpu.vendor == .intel
    | .not64 => short
    | .only64 | .w .size64 => !short
    | .apx | .rex2 => false
    | _ => true
  -- Map 4 is all of APX.
  if l.first / 256 == 4 then [] else
    ((v.conditions.findSome? fun | .lengthIn x => some x | _ => none).getD []).filter known

/-- What a displacement of one byte counts, and the bytes of an element if the operand can be a broadcast one. -/
def displacements (length : Insn.Length) (v : Decode.Variant) : List String :=
  if v.encoding != .evex then ["1", "-"] else
    [toString (Decode.DecodeM.operandBytes (16 * 2 ^ length.code) v.tuple),
      ((Decode.DecodeM.broadcastBytes v.tuple).map toString).getD "-"]

def encodings (cpu : CpuModel) (short : Bool) : List String :=
  -- An MMX form that needs one of two features is two variants, which are the same here.
  Decode.lines.zipIdx.flatMap fun (l, n) => List.eraseDups <| l.variants.flatMap fun v =>
    (vectorLengths cpu short l v).map fun length =>
      let pick (f : Decode.When → Option String) := (v.conditions.findSome? f).getD "-"
      let onMasks := v.encoding == .vex && masks.any fun f => v.conditions.contains (.has f)
      " ".intercalate ([toString n, conditionText.hexNat l.first, toString l.count,
        if onMasks then "mask" else if usesMmx l v then "mmx" else
          match v.encoding with | .legacy => "sse" | .vex => "vex" | .evex => "evex",
        pick fun | .mandatory .np => some "np" | .mandatory .p66 => some "66" | .mandatory .pF3 => some "F3"
                 | .mandatory .pF2 => some "F2" | _ => none,
        pick fun | .w .w0 | .w .size32 => some "0" | .w .w1 | .w .size64 => some "1" | _ => none,
        toString length.code,
        pick fun | .digit d => some (toString d) | _ => none,
        pick fun | .modrm b => some (conditionText.hexNat b) | _ => none,
        pick fun | .register => some "r" | .memory => some "m" | _ => none] ++ displacements length v)

def lengthOf (cpu : CpuModel) (line : String) : Nat :=
  let (size, code) := sizeAndCode line
  let code := (parseBytes code.toList).getD []
  let d := dialect (registers [] 0#64 .avx512 [] size) cpu
  ((List.range' 1 (min code.length Decode.maxLength)).find? fun n => (decodeBytes d (code.take n)).isSome).getD 0

partial def loop (answer : String → String) (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  output.putStrLn (answer line.trimAscii.toString)
  loop answer input output

def answered (h : Held) (line : String) : String :=
  match answer h line with
  | .ok s => s
  | .error e => "! " ++ e

def main (arguments : List String) : IO UInt32 := do
  let start (name cpuid : String) (go : Held → IO Unit) : IO UInt32 := do
    let some leaves := if cpuid.isEmpty then some [] else parseLeaves cpuid
      | IO.eprintln "what CPUID reports cannot be read"; return 2
    let some h := held leaves name | IO.eprintln s!"no vendor or chip {name}"; return 2
    go h
    return 0
  let streams (f : String → String) : IO Unit := do loop f (← IO.getStdin) (← IO.getStdout)
  match arguments with
  | ["family", signature] => do
    let some x := parseHex signature | IO.eprintln "the signature is not hexadecimal"; return 2
    IO.println (((chips.find? (·.2.includes (Bits.ofNat 32 x))).map (·.1)).getD "none")
    return 0
  | ["rules"] => do
    for l in Decode.lines do IO.println s!"{l.count} {ruleText l}"
    return 0
  | ["encodings", name, cpuid] =>
    start name cpuid fun h => h.cpus.head?.forM fun cpu => (encodings cpu false).forM IO.println
  | ["encodings", name, cpuid, "short"] =>
    start name cpuid fun h => h.cpus.head?.forM fun cpu => (encodings cpu true).forM IO.println
  | ["length", name, cpuid] => start name cpuid fun h => h.cpus.head?.forM fun cpu => streams (toString ∘ lengthOf cpu)
  | [name] => start name "" (streams ∘ answered)
  | [name, cpuid] => start name cpuid (streams ∘ answered)
  | _ => do
    IO.eprintln "usage: x86-oracle VENDOR|CHIP [CPUID], \
      family SIGNATURE, rules, encodings VENDOR CPUID [short], or length VENDOR CPUID"
    return 2
