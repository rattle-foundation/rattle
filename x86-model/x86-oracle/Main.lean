-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import X86.Chip.Claim
import X86.Cycle
import X86.Decode.Encodable

/-! Runs instructions, one or a few in a row, on the model, for `compare.py`. An input line is `CODE LAND FLAGS R0 ..
R15 M0 .. M3` in hexadecimal: the bytes of the instructions with a dot between two of them, where the last may jump to
(which only `cpu.c` needs), RFLAGS, the registers in the order of their numbers, and 32 bytes of memory from `window` on
as four little-endian numbers. MXCSR and the lower 256 bits of the 16 vector registers may follow, as `X V0 .. V63`.

The argument says what the model is held to, as `Evidence` does. A vendor (`intel`, `amd`) means its
manual, which leaves some flags open. A chip (`zen3`) means that chip as `Chip/Standing` and `Chip/Results`
describe it, which leaves nothing open here. After it may come what CPUID reports, as `cpu.c` prints it, for the
features that the processor has.

The output line is `RULES EXCEPTION FLAGS R0 .. M3 RIP FLAGS R0 .. M3 RIP`, and with vectors X V0 .. V63 after
each RIP. RULES are `RULE.OPCODE` for each instruction that ran, with commas between: the number of the line in the model's opcode maps that decoded it, and
which of the opcodes of that line it has, from 0.
EXCEPTION is `none`, or the vector in decimal of the one that the instruction raises. The first half of the
numbers has the bits that are 1 in every outcome that the model allows, the second those that are 1 in at least one,
so a bit on which they differ is open. How open bits depend on each other is lost. If the model has no answer, the
line is `!` and why.

`x86-oracle family SIGNATURE` prints the chip that the model takes a CPUID signature for, or `none`.
`x86-oracle rules` prints a line `COUNT TEXT` for each line of the opcode maps, in order: how many opcodes it has,
and the opcodes with what selects the line.
`x86-oracle encodings VENDOR CPUID` prints `RULE FIRST COUNT ENCODING PREFIX W L256 DIGIT MODRM PLACE` for each way to
encode a vector instruction with SSE or VEX that the processor has the features for.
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

/-- Where `cpu.c` puts the instruction. -/
def codeStart : Nat := 0x20000000

/-- The data that a case has: 16 bytes at the end of one page and 16 at the start of the next. -/
def window : Loc := List.range' 0x20010FF0 32

/-- User code in 64-bit mode, where the system has enabled SSE and AVX. `vectors` is MXCSR and then four numbers for
each vector register, or empty. -/
def registers (gpr : List (Bits 64)) (rflags : Bits 64) (vectors : List (Bits 64)) : Regs :=
  let data := Segment.flatData (.ofBits 0x2B#16) ring3
  { gpr := gpr.zipIdx.foldl (fun t x => t.set (.ofNumber x.2) x.1) (.const 0#64)
    vec := (List.range (vectors.length / 4)).foldl (init := .const 0#512) fun t n =>
      t.set (Bits.ofNat 5 n) (((vectors.drop (1 + 4 * n)).take 4).zipIdx.foldl (fun x w => x.splice (64 * w.2) w.1) 0#512)
    mask := .const 0#64, rip := Bits.ofNat 64 codeStart, flags := .ofBits rflags
    systemFlags := .ofBits 0x202#64
    mxcsr := (vectors.head?.map fun x => .ofBits (x.zext 32)).getD .initial, pkru := 0#32, ssp := 0#64
    x87 := .initial, tiles := .initial
    cs := .flatCode64 (.ofBits 0x33#16) ring3
    ss := data, ds := data, es := data, fs := data, gs := data
    ldtr := .empty (.null ring0), tr := ⟨⟨.null ring0, ⟨0#64, 0xFFFF#32⟩, 0x8B#16⟩, .b32⟩
    gdtr := ⟨0#64, 0#16⟩, idtr := ⟨0#64, 0#16⟩, cpl := ring3
    cr0 := .ofBits 0x80000013#64, cr2 := 0#64, cr3 := .ofBits 0#64
    cr4 := .ofBits 0x40620#64, cr8 := 0#4, xcr0 := (Xcr0.ofBits 7#64).get rfl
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

def numbers (r : Regs) (m : Contents) (vectors : Bool) : List (Bits 64) :=
  r.flags.toBits :: ((List.range 16).map fun n => r.gpr.get (.ofNumber n)) ++ words m ++ [r.rip]
    ++ if !vectors then [] else
      r.mxcsr.toBits.zext 64 :: (List.range 16).flatMap fun n => (List.range 4).map ((r.vec.get (Bits.ofNat 5 n)).lane 64)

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

/-- The bits of an element, if the rule is a dot product, DPPS or DPPD. Each element may be any NaN among its inputs. -/
def dotProduct (rule : Nat × Nat) : Option Nat :=
  [(0x0F3A40, 32), (0x0F3A41, 64)].lookup (firstOpcode rule)

/-- Whether the manual leaves part of a vector open: a dot product, or EXTRQ and INSERTQ, which leave the upper half of
the register undefined. -/
def leavesVectorOpen (rule : Nat × Nat) : Bool :=
  (dotProduct rule).isSome || [0x0F78, 0x0F79].contains (firstOpcode rule)

def dialect (r : Regs) (cpu : CpuModel) : Decode.Dialect :=
  { cpu, mode := r.mode, apxEnabled := false, allSegments := false }

/-- One way that the instructions can go: how it stands, the exception that ended it, and the rules used. -/
structure Path where
  exception : Option Nat
  regs : Regs
  memory : Contents
  rules : List (Nat × Nat)
  /-- `numbers regs memory vectors`, kept since paths are compared often. -/
  numbers : List (Bits 64)
  /-- Whether the case has vectors. If not, `numbers` leaves them out. -/
  vectors : Bool

/-- The memory is made new from the window, or each byte would be looked up among all that was ever stored. -/
def Path.of (exception : Option Nat) (r : Regs) (m : Contents) (rules : List (Nat × Nat))
    (vectors : Bool) : Path :=
  { exception, regs := r, memory := filled (words m), rules, numbers := _root_.numbers r m vectors, vectors }

/-- Paths that stand alike are one from there on, so that their number stays small. It has the rules of all. -/
def merged (all : List Path) : List Path :=
  all.foldl (init := []) fun kept o =>
    let same (k : Path) := k.exception == o.exception && k.numbers == o.numbers
    if kept.any same then
      kept.map fun k => if same k && k.rules != o.rules then { k with rules := (k.rules ++ o.rules).eraseDups } else k
    else kept ++ [o]

/-- After one instruction the `paths` differ in flags, which are then undefined, or else in a vector. `manual`
tried all of them as
0 and all as 1. A later instruction may use them, so here is a path for each way to choose them one by one. -/
def withEachFlag (paths : List Path) : List Path :=
  match paths with
  | [] => []
  | first :: rest =>
    if rest.any (·.numbers.tail != first.numbers.tail) then paths else
    let differ := rest.foldl (fun x o => x ||| (o.regs.flags.toBits ^^^ first.regs.flags.toBits)) 0#64
    (List.range 64).foldl (init := [first]) fun paths n =>
      if differ.getLsbD n then
        paths.flatMap fun o =>
          let r := { o.regs with flags := .ofBits (o.regs.flags.toBits ^^^ (1#64 <<< n)) }
          [o, .of o.exception r o.memory o.rules o.vectors]
      else paths

/-- What `once` comes to from `r` and `m`. AMD's manual lets an instruction do a part, such as its flags, and then start
again. That is a run which ends where it began, and here it goes on until the instruction is done. From a state that was
there before nothing new can come. `most` is far above the number of states that a case needs. -/
def untilDone (once : Regs → Contents → Except String (List Ending)) (most : Nat) (seen : List (List (Bits 64)))
    (r : Regs) (m : Contents) : Except String (List Ending) := do
  let state (r : Regs) (m : Contents) := r.systemFlags.toBits.zext 64 :: numbers r m true
  let ends ← once r m
  let (again, done) := ends.partition fun (exception, after, _) => exception.isNone && after.rip == r.rip
  let seen := state r m :: seen
  let next := again.foldl (init := []) fun kept (_, r, m) =>
    if (seen ++ kept.map (·.1)).contains (state r m) then kept else kept ++ [(state r m, r, m)]
  match most with
  | 0 => .error "it starts again too often"
  | n + 1 => return done ++ (← next.mapM fun (_, r, m) => untilDone once n seen r m).flatten

/-- One instruction, which is all of `code`. If it leaves a register or the memory open on one processor there is no
answer: a store in pieces, say, has to come to the same as a whole one. -/
def runOne (h : Held) (code : List Byte) (o : Path) : Except String (List Path) := do
  if h.cpus.any fun cpu => (decodeBytes (dialect o.regs cpu) code).isNone then
    .error "the model does not decode it, or not with this length"
  let some rule := h.cpus.head?.bind fun cpu => ruleOf (dialect o.regs cpu) code
    | .error "no line of the opcode maps gives it"
  let cpus := if (dotProduct rule).isSome then h.cpus ++ h.forDotProducts else h.cpus
  let ends ← cpus.mapM fun cpu => do
    let some i := decodeBytes (dialect o.regs cpu) code | .error "the model does not decode it"
    -- The registers when the instruction began, and those that it works on.
    let once (r : Regs) (m : Contents) := do
      let past := { r with rip := r.rip + Bits.ofNat 64 code.length }
      let run := (i.runWithTraps r ⟨cpu, r⟩ past).bind fun x => .ret x.2
      return (← outcomes h.profile r false 65536 m run) ++ (← outcomes h.profile r true 65536 m run)
    let all ← if o.vectors then untilDone once 8 [] o.regs o.memory else once o.regs o.memory
    let paths := merged (all.map fun (exception, r, m) => .of exception r m (o.rules ++ [rule]).eraseDups o.vectors)
    if paths.any fun x => paths.any fun y => x.exception != y.exception || x.numbers.tail != y.numbers.tail then
      .error "one instruction leaves more open than flags"
    return paths
  let paths := merged ends.flatten
  if !leavesVectorOpen rule && paths.any fun x => paths.any fun y =>
      x.exception != y.exception || x.numbers.tail != y.numbers.tail then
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
  if ![20, 85].contains state.length then .error "not 16 registers, 4 numbers of memory, and 65 or none of vectors"
  let (gpr, more) := (state.map (Bits.ofNat 64)).splitAt 16
  let (memory, vectors) := more.splitAt 4
  let start := Path.of none (registers gpr (Bits.ofNat 64 flags) vectors) (filled memory) [] !vectors.isEmpty
  let all ← runAll h code codeEnd 40 [start]
  let exception :: others := all.map (·.exception) | .error "no outcome"
  if others.any (· != exception) then .error "it may raise an exception or not"
  if !vectors.isEmpty && all.any (·.regs.x87.inUse.get 0#3) then .error "it uses the MMX registers"
  let first :: more := all.map (·.numbers) | .error "no outcome"
  let both := more.foldl (·.zipWith (· &&& ·) ·) first
  let either := more.foldl (·.zipWith (· ||| ·) ·) first
  let rules := (all.flatMap (·.rules)).eraseDups.map fun (rule, opcode) => s!"{rule}.{opcode}"
  -- An element that is a mix of two NaNs is none of them, so here is each outcome too.
  let outcomes := match all.findSome? (·.rules.findSome? dotProduct) with
    | some bits => toString bits :: (first :: more).flatten.map hex
    | none => []
  return " ".intercalate (",".intercalate rules :: (exception.map toString).getD "none" :: (both ++ either).map hex ++ outcomes)

/-- `LEAF.SUBLEAF.EAX.EBX.ECX.EDX` with commas between, in hexadecimal. -/
def parseLeaves (s : String) : Option Leaves :=
  (s.splitOn ",").mapM fun one => do
    let [leaf, subleaf, a, b, c, d] ← (one.splitOn ".").mapM parseHex | none
    return ((leaf, subleaf), ⟨Bits.ofNat 32 a, Bits.ofNat 32 b, Bits.ofNat 32 c, Bits.ofNat 32 d⟩)

def masksOrTiles : List Feature :=
  [.avx512f, .avx512bw, .avx512dq, .amxTile, .amxInt8, .amxBf16, .amxFp16, .amxComplex, .amxFp8, .amxAvx512, .amxMovrs]

/-- The lengths of vectors that `v` has with SSE or VEX in 64-bit mode, if `cpu` has the features. A form on MMX
registers has none: it has no prefix, on a line that also has a form with 66. Nor does what works on masks or tiles:
`registers` has that state disabled, whatever the system does. -/
def vectorLengths (cpu : CpuModel) (l : Decode.Line) (v : Decode.Variant) : List Insn.Length :=
  let has66 := l.variants.any fun x => x.encoding == .legacy && x.conditions.contains (.mandatory .p66)
  let onMmx := v.encoding == .legacy && v.conditions.contains (.mandatory .np) && has66
  let known := v.conditions.all fun
    | .has f => cpu.has f && !masksOrTiles.contains f
    | .amd => cpu.vendor == .amd
    | .intel => cpu.vendor == .intel
    | .not64 => false
    | _ => true
  if v.encoding == .evex || onMmx || !known then [] else
    (v.conditions.findSome? fun | .lengthIn x => some x | _ => none).getD []

def encodings (cpu : CpuModel) : List String :=
  Decode.lines.zipIdx.flatMap fun (l, n) => l.variants.flatMap fun v =>
    (vectorLengths cpu l v).map fun length =>
      let pick (f : Decode.When → Option String) := (v.conditions.findSome? f).getD "-"
      " ".intercalate [toString n, conditionText.hexNat l.first, toString l.count,
        if v.encoding == .vex then "vex" else "sse",
        pick fun | .mandatory .np => some "np" | .mandatory .p66 => some "66" | .mandatory .pF3 => some "F3"
                 | .mandatory .pF2 => some "F2" | _ => none,
        pick fun | .w .w0 | .w .size32 => some "0" | .w .w1 | .w .size64 => some "1" | _ => none,
        if length matches .v256 then "1" else "0",
        pick fun | .digit d => some (toString d) | _ => none,
        pick fun | .modrm b => some (conditionText.hexNat b) | _ => none,
        pick fun | .register => some "r" | .memory => some "m" | _ => none]

def lengthOf (cpu : CpuModel) (line : String) : Nat :=
  let code := (parseBytes line.toList).getD []
  let d := dialect (registers [] 0#64 []) cpu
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
  | ["encodings", name, cpuid] => start name cpuid fun h => h.cpus.head?.forM fun cpu => (encodings cpu).forM IO.println
  | ["length", name, cpuid] => start name cpuid fun h => h.cpus.head?.forM fun cpu => streams (toString ∘ lengthOf cpu)
  | [name] => start name "" (streams ∘ answered)
  | [name, cpuid] => start name cpuid (streams ∘ answered)
  | _ => do
    IO.eprintln "usage: x86-oracle VENDOR|CHIP [CPUID], \
      family SIGNATURE, rules, encodings VENDOR CPUID, or length VENDOR CPUID"
    return 2
