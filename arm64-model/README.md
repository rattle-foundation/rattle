# AArch64 (A64) model

A Lean 4 model of 64-bit A64 user mode, integer, floating point and the atomics as one thread sees them, in the style of `x86-model/x86/lean`. It
has no dependencies beyond Lean core. Tracking issue: [#31](https://github.com/rattle-foundation/rattle/issues/31).

## Scope

64-bit A64, user mode. Decode, encode and execute for:

- `ADD`/`SUB`, immediate and register variants (the register variant takes
  an LSL shift amount only)
- `ADD`/`SUB` immediate shifted by 12, `ADR`, `MOVZ`/`MOVK`/`MOVN`
- `ADC`/`ADCS`/`SBC`/`SBCS`, `MADD`/`MSUB` (so `MUL`), `UMULH`/`SMULH`,
  `UDIV`/`SDIV`
- `UBFM`/`SBFM` (so shifts by a constant and `UXTB`, `SXTW` and kin),
  `LSLV`/`LSRV`/`ASRV`/`RORV`, `CLZ`, `RBIT`, `REV`, and in 32 bits `RORV`,
  `REV` and `REV16`
- `CSEL`/`CSINC` (so `CSET`)
- `LDR`/`STR` of 8, 16, 32 and 64 bits, unsigned offset scaled by the width,
  and `LDUR`/`STUR` of the same widths; the narrow loads fill with zeros
- `LDAR`/`STLR`, and `SWPAL`, `CASAL`, `LDADDAL`, `LDCLRAL`, `LDEORAL`,
  `LDSETAL` and signed and unsigned `LDMAXAL`/`LDMINAL`, of every width, as one
  thread sees them
- `LDP`/`STP`, 64-bit, signed offset, pre-index and post-index (imm7
  scaled by 8), so `stp x29, x30, [sp, #-16]!` and `ldp x29, x30, [sp],
  #16`; the CONSTRAINED UNPREDICTABLE encodings (writeback onto `Rt` or
  `Rt2`, `LDP` into one register twice) do not decode
- `B`, `BL`, `RET`, `BR`, `BLR`
- `NOP`, `YIELD` and `DMB ISH`, which change nothing that one thread sees
- `ADDS`/`SUBS`, immediate and register (LSL only), which set NZCV;
  `CMP` and `CMN` are these with `Rd = 31`
- `AND`/`ORR`/`EOR`/`ANDS`, shifted register (LSL only); `MOV Xd, Xm`
  is `ORR Xd, XZR, Xm` and `TST` is `ANDS` with `Rd = 31`; also `ORN`, so
  `MVN`
- `B.cond` (all sixteen condition codes), `CBZ`/`CBNZ`, `TBZ`/`TBNZ`
- `AND`/`ORR`/`EOR`/`ANDS`, immediate: any 64-bit bitmask immediate
  (`and x0, x1, #0xff`, `mov x0, #0x5555555555555555`, `tst x1, #0xf0`);
  encodings that name no mask do not decode
- `ADD`/`SUB`/`ADDS`/`SUBS`, extended register: `Rm` zero- or
  sign-extended from a byte, halfword, word or doubleword, then shifted
  left by 0 to 4 (so `add x0, x1, w2, sxtw #3` and `add sp, sp, x1`)

- In double and single precision: `FADD`, `FSUB`, `FMUL`, `FDIV`, `FMADD`,
  `FMAX`/`FMIN`, `FMAXNM`/`FMINNM`, `FABS`, `FNEG`, `FSQRT`,
  `FRINTN`/`FRINTP`/`FRINTM`/`FRINTZ`/`FRINTA`, `FCMP` of two registers,
  `FCVT` between the two, `FMOV` to and from a general register, and
  `FCVTZS`/`FCVTZU`/`SCVTF`/`UCVTF` with W and X registers
- `CNT Vd.8B`, `ADDV Bd, Vn.8B` and `UMOV Wd, Vn.B[0]`, which together count
  the bits of a register

State: NZCV, 31 general-purpose registers, 32 vector registers of 128 bits, SP,
PC, and two partial maps: `code`, keyed by 4-aligned instruction addresses, and
`mem`, one byte per address. A load or store of any width reads or writes its
bytes, little-endian, at any address, so accesses that overlap see each other.
`step` yields `none` on a fetch miss or an undecodable word; no faults are
modelled. A load reads an unmapped byte as zero.

Floating point (`A64/Float.lean`) is exact arithmetic on integers, rounded once,
as FPCR = 0 asks for: to nearest with ties to even, with subnormal numbers, and
with the NaN of an operand handed on (a signaling one first, and made quiet). A
result clears the bits of its register above the number. FPSR, which collects
the inexact, underflow and other flags, isn't part of the state, and no other
FPCR is modelled.

Register 31 means what real A64 says for each field. It is SP as the base
of every load and store, as `Rd` or `Rn` of `ADD`/`SUB` immediate or extended
register (so `MOV` to and from SP), as `Rn` of `ADDS`/`SUBS` immediate or
extended register (so `CMP SP, #n`), and as `Rd` of `AND`/`ORR`/`EOR`
immediate (so `and sp, x1, #0xfffffffffffffff0`). Everywhere else it is XZR: reads
yield zero and writes are discarded.

A load or store whose base is SP stops, like an instruction the model does not
know (`step` is `none`), when SP is not a multiple of 16. The processor takes
an SP alignment fault there (Arm ARM, `CheckSPAlignment`), and Linux turns the
check on for user programs (`SCTLR_EL1.SA0`). The check reads SP before the
instruction, also for pre- and post-index, and covers every form with a base
register in `baseOf` (`A64/Exec.lean`, `usesSp` in `antt/src/Step.antt`;
`antt/tools/sp_tie.py` compares the two lists). A base that is not SP, and an
instruction that is not a load or store (`add sp, sp, #16`, `mov x29, sp`), is
not asked. So a theorem about a program that keeps its frames in SP needs "SP
is a multiple of 16" as a premise, and the proofs in `antt/` have it
(`Start.align`). Nothing here proves that the premise holds at entry: it is
taken from the convention of the system that starts the program: on Linux the
kernel rounds the initial SP of a program down to a multiple of 16
(`arch_align_stack` in the arm64 kernel, `STACK_ROUND` in `fs/binfmt_elf.c`), and
the AAPCS64 asks for it at every call. That Linux claim rests on the kernel source.
We have not tested Linux entry alignment on a chip or under an emulator here.
On macOS, [a native entry probe](darwin/probes/entry/README.md) observed
16-byte alignment before the first frame in 16 launches on one Apple
silicon Mac. The ARM64 functions checked in `antt/` still rely on their
caller for alignment at entry. The frames that the compiler writes (`sub sp, sp, #n`, `stp x29, x30, [sp, #-16]!`,
with `n` a multiple of 16) keep it, and the proofs of `main`, `sum`, `largest`
and their mended forms show that for every store and load through SP.

Out of scope: other 32-bit variants, shifted-register
forms beyond LSL, the inverted logical forms `BIC`, `EON` and `BICS`,
other loads and stores (`LDNP`/`STNP`, sign-extending loads, register
offsets, pre- and post-index `LDR`/`STR`), exclusive loads and stores
(`LDAXR`, `STLXR`, `CLREX`: the state has no monitor), `SVC` and the rest of
the system instructions, other orderings of the atomic forms, floating point
in half precision and on vectors, `FMSUB`, `FNMADD`, `FCSEL`, `FCMPE` and the
other floating-point and SIMD forms not listed above, the rule that
Linux drops the top byte of an address (see below), and faults other than the
SP alignment one: an atomic form at an unaligned address (`LDAR`, `STLR` and
the atomics fault on the chip; the model reads and writes), and an access to an
address that is not mapped (the model reads zero and writes the byte, where
the chip faults).

## The top byte of an address

On Linux the processor ignores the top byte of a user address, for loads and
stores and for the target of `RET`, `BR` and `BLR`. This model does not drop it: an
access through a tagged address reads and writes the address as it is. Whether
macOS does the same is not settled, so the rule is left out of the model until
`oracle/tag_probe.c` has run on `macos-15` (see `oracle/README.md`). Programs
that keep a tag in a pointer are outside what is proved.

## Encodings

The field layouts follow the A64 encoding space. Test anchors are in
`test/A64Test/Anchors.lean`. The forms in scope also match instructions
assembled with llvm-mc (LLVM, Apache 2.0 WITH LLVM-exception), used only as
a check. No specification text is copied.

## Building and testing

With elan and the pinned toolchain:

    lake build

The tests are Lean theorems: the anchors, encode/decode round-trips for
every form, and execution sequences with hand-computed results — checked
when `A64Test` builds, in the style of x86-model's example library.

## Co-simulation

Two comparisons with a processor, which complement each other:

- `oracle/` runs random instructions of the forms of the first cut (integer,
  64-bit loads and stores, pairs, branches) and whole functions with nested
  calls on a processor and asks the model about the same cases: `lake build
  a64-oracle`, then `python3 oracle/compare.py` on an ARM64 machine (see
  `oracle/README.md`). `.github/workflows/arm64-oracle.yml` does this on
  `ubuntu-24.04-arm` and `macos-15`.
- `test/hardware/` replays 35 single instructions recorded on one ARM64
  processor under Linux, whenever `A64Test` builds. A larger run, from
  `test/hardware/inputs.py`, takes 2000 cases of each form of the model, with
  operands and states from a fixed seed (edges, near one, NaNs of both kinds),
  records them with `record.c` on an AArch64 Linux machine and compares every
  register, NZCV and the 256 bytes of memory with `lake build a64-compare`:

      python3 -B test/hardware/inputs.py 2000 > inputs
      cc -O2 -fno-stack-protector -o record test/hardware/record.c
      ./record inputs records
      .lake/build/bin/a64-compare records

  It fails if a form of the model has no case. FPSR is recorded and not compared.
  The cases stay inside the model's scope: no faults, except a branch to where
  nothing is mapped, and no tagged addresses.

The forms were also checked against Arm's own description of the instructions
(`sail-arm`, `arm-v9.4-a/src/instrs64.sail`): the encoding of every form, and the
semantics of each, by reading; `docs/CHECKED.md` has the list. A comparison of
whole programs against Sail-arm is not done yet. Tracked in #7 and #136.
