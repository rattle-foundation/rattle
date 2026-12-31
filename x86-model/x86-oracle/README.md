# The x86 model against a processor

Runs x86 instructions, one or a few in a row, in 64-, 32- and 16-bit code, on the processor of this machine and in the
Lean model, and compares the exception, the status flags, the registers, the vector registers, RIP and 80 bytes of
memory after them. Anyone can run it, and the report names the processor. Issue
[#137](https://github.com/rattle-foundation/rattle/issues/137).

    lake build                                          # in x86-model/x86-oracle/
    python3 compare.py                                  # 500 cases for each form, 250 in 32- and 16-bit code, seed 1
    python3 compare.py --form sar_i --count 5000 --seed 7
    python3 plant.py                                    # 53 planted bugs in the model, all must be found
    python3 plant.py --part 1/3                         # the first of each three

It needs Lean (through elan), Python 3.10 or later and a C compiler that takes GNU assembly (`gcc` or `clang`), on Linux
or Windows. `plant.py` also needs a processor with AVX and AVX2, and leaves out seven bugs if it has no AVX-512, and
ten where 32- and 16-bit code does not run. On Windows, git must check out symbolic links, since parts of the model
are links.

| File | Contents |
|---|---|
| `cpu.c` | Sets the flags, registers and memory, runs the instructions of a case, and prints them after it |
| `Main.lean` | Decodes the same bytes with the model, runs them as a user program, and prints what it allows |
| `Checks.lean` | Checks `Main.lean` itself where no case can show a mistake, each time it is built |
| `compare.py` | Makes the cases, runs both, compares, and reports by form |
| `plant.py` | Checks that a wrong model is noticed, and that the forms with several instructions notice some too |

## The two comparisons

The model is asked for each of the two levels of evidence in `x86/lean/X86/Chip/Claim.lean`.

- **The vendor's manual.** The manuals leave some flags undefined, such as AF after AND. The model then allows
  either value, and so does the comparison. The report counts these for each form (`open: AF 500`), because a
  model that leaves too much open would still agree. Read these counts too.
- **The processor's family**, if the model describes it (`Chip.includes`). The model then says what each
  undefined flag is, so nothing is open and every bit has to agree.

`--chip zen3` holds the model to a family that the processor does not report. The model claims nothing for
such a processor, so a difference there is no bug.

## Which rules were reached

The report ends with the rules of the model that decoded a case, by how many cases and from which forms. A rule is a
line of the opcode maps in `x86/lean/X86/Decode/Map`: some opcodes, what else selects the line, and the instruction
that it gives. `--unreached` names the others too, and `./.lake/build/bin/x86-oracle rules` lists all.

    rules of the model of intel: 805 of 1739 reached, with 899 of their 2055 opcodes
      0-1                                1230 cases: add_rr add_mr add_mr_lock
      2-3                                 770 cases: add_rr add_rm
      4-5                                 185 cases: add_ri
      ...

The total also counts the rules of APX, of system instructions and of the other vendor. How many
are reached depends on the features of the processor.

A case that has several instructions counts once for each rule, and a case that the model has no answer for counts for
none. The number of a rule comes from the decoder's own functions, which get one line of the maps at a time.

A rule that was reached is not one that was tested in full. A line covers every operand size, and both registers and
memory unless it says otherwise. The count does not say which of these the cases had, nor which parts of the
instruction's meaning ran.

## What is compared

Whether the instruction raises an exception and which, all six status flags, all 16 registers, RIP, and 80 bytes of
memory, for 32 mnemonics in 139 forms of 64-bit code and in 8, 16, 32 and 64 bits. `--list` names the forms.

| Forms | Operands |
|---|---|
| `add` `or` `adc` `sbb` `and` `sub` `xor` `cmp` `test` | `_rr` two registers, `_ri` a register and a constant, in each encoding |
| `inc` `dec` `not` `neg` | a register |
| `rol` `ror` `rcl` `rcr` `shl` `shr` `sar` | `_1` by one, `_i` by a constant, `_cl` by CL; counts above the width too |
| `mul` `imul` | `_r` into RDX:RAX; `imul_rr`; `imul_rri` |
| `div` `idiv` | `_r` divides RDX:RAX |
| `jcc` | `_short` and `_near`, by an offset of 8 or 32 bits, for all 16 conditions |
| `loop` `loope` `loopne` `jrcxz` | on RCX or ECX, with and without F2 or F3 |
| `jmp` `call` | by an offset, or `_r` and `_m` to an address in a register or in memory |
| `ret` | alone, and `_i` with a number of bytes to take off the stack |

Four more forms have several of these instructions in a row, picked at random, and compare what is there at the end:

| Form | Instructions |
|---|---|
| `row` | two to six, some behind a conditional jump that may skip them |
| `row_div` | a division among others; if it faults, those after it do not run |
| `row_loop` | a loop of up to four rounds, by LOOP, LOOPE, LOOPNE, or DEC and JNE |
| `row_call` | a call, code after it, and the code that it calls, which returns |

SSE and VEX instructions have six forms, by how they are encoded: `sse_0f`, `sse_0f38`, `sse_0f3a`, `vex_0f`, `vex_0f38`
and `vex_0f3a`, for the opcode maps 0F, 0F 38 and 0F 3A. Those with an MMX register, and EMMS, are `mmx_0f`, `mmx_0f38`
and `mmx_0f3a`. Those with EVEX are `evex_0f`, `evex_0f38` and `evex_0f3a`, and
`evex_map5` and `evex_map6` for FP16 and AVX10.2. See [Vectors](#vectors).

Each of these up to `idiv` but `imul_rr` also has its operand in memory, with an `m` in place of an `r`, or before the
count of a shift: `add_mr`, `add_rm`, `add_mi`, `inc_m`, `sar_mcl`. `_lock` is the same with the LOCK prefix, for the
instructions that may have it.

The model gets the bytes of each instruction by itself, and has to take all of them for one instruction. If it reads an
instruction as shorter or longer there is no answer, and the case counts as a difference.

Registers include AH, CH, DH and BH, and R8 to R15. Values are often at an edge: 0, all ones, the sign bit,
and pairs that carry, overflow or cancel exactly.

A jump lands on code that notes which of the two places it is: the next instruction, or where the case says that the
instruction may go. That is up to 64 KB before or after it, or in a page that only an offset of 32 bits or a full
address reaches. Anywhere else are INT3 instructions, which stop the run. For a call or a return, RSP points into the
80 bytes of memory. In every other case it is the program's own, and the comparison only sees whether it moved.

The memory is 16 bytes at the end of a page and 64 at the start of the next. An operand is anywhere in it, but more
often near the end of the page or aligned, so many are misaligned or lie in both pages, and each size can also be
aligned. With LOCK they stay inside one page, since Linux may slow down or stop a program that locks across two cache
lines. The address is a base, an index with a scale, both, a constant or relative to RIP, with a displacement of no, one
or four bytes, in 64 and in 32 bits. The registers of the address may be operands too. `cpu.c` also checks that nothing
else in the two pages changed.

A division by zero, or with a quotient that does not fit, raises #DE. About a third of the divisions do, and many
of the others have the largest or the lowest quotient that fits. The system gives `cpu.c` the registers and flags
as they were at the fault, and these are compared too: the instruction must have changed nothing. A fault at any
other address than the instruction's ends the run. The report counts the faults for each form (`faults: 486`).

The model may do a misaligned access in pieces, in many orders. Only two ways are tried: whole, and in as many
pieces as the model admits, the last first. A way that is left out can show as a difference, but can't hide one.

In a row, a flag that one instruction leaves undefined may be an operand of a later one. The model then follows a path
for each way to choose such flags, and the processor has to agree with the paths bit by bit: a bit on which they
differ may be either. The report counts the cases where that is so for more than the flags (`open: registers or
memory 57`). No instruction in a row writes the registers that addresses are made from, so each address is known when
the case is made.

## 32- and 16-bit code

Every form is there two more times, for code of these sizes: `add_rr_32`, `add_rr_16`, and `sse_0f_32` for
[vectors](#vectors). So are these, for what
64-bit code has not:

| Forms | Instructions |
|---|---|
| `inc_short` `dec_short` | with the register in the opcode, 40 to 4F |
| `add_ri82` `add_mi82` and so on | the opcode 82, which does the same as 80 |
| `daa` `das` `aaa` `aas` `aam` `aad` | on decimal digits; `aam` by 0 raises #DE |
| `salc` `sahf` `lahf` | on AL or AH and the flags |
| `push_seg` `pusha` `popa` | with 16 or 32 bits |
| `bound` | raises #BR if a register is outside of two limits in memory, and is often at one of them |
| `arpl_rr` `arpl_mr` | on two selectors |
| `into` | only with OF clear, where it does nothing |

The program itself is 64-bit code. For such a case it makes two segments in its local table with `modify_ldt`, goes to the
code by a far jump, and comes back by another. The code segment starts 32 KB before the code, and the one for data and
the stack at the first of the two pages, so RIP and addresses are offsets that differ from what they stand for. The
second has 64 KB, and its stack is at SP in 16-bit code and at ESP in 32-bit code. An address may have 16 or 32 bits in
both, and a jump may cut RIP to 16 bits. A case has 8 registers of 32 bits, and the comparison also sees whether their
upper halves and R8 to R15 stay 0. Only that of RSP is left out, since an interrupt may change it: on the way back to a
16-bit stack, Linux leaves a part of an address of its own there.

This needs Linux, and a kernel that lets programs make such segments. Elsewhere the report says that it is left out.

The manual lets PUSH of a segment register with 32 bits write all of them or only the lower half, and AMD's lets AAA and
AAS carry from AL into AH or not. The case then has to end in one of the ways that the model has, as a whole.

With vectors, such code can name 8 registers, and the case has all 16 or 32, since the others have to stay as they are.
Some bits of a VEX or EVEX prefix belong to register numbers above 7, and the processor ignores them here. Some cases
have one of these changed.

## Vectors

These cases are not written by hand. `x86-oracle encodings` lists each way to encode an instruction with MMX, SSE, VEX or
EVEX in the opcode maps, by prefix, W, vector length and digit, if CPUID reports its features. The forms `mask_` are the
VEX instructions that work on the masks of AVX-512. `compare.py` fills in the opcode, registers or memory, and a
constant. There are at least 8 cases for each encoding, or one for each 50 of `--count`, and half as many in 32- and
16-bit code. That includes BMI, AES, SHA and the like, as far as they are written that way.

A case has MXCSR, all 32 vector registers of 512 bits and the 8 masks, and these are compared too. So an SSE instruction
has to keep the bits above 128, and one with VEX to clear them. Without AVX-512 it is the lower 256 bits of 16
registers, and the report says so. The lanes have 8 to 64 bits, often with a number at an edge: zeros, denormals,
infinities, NaNs, or numbers near 1 that round. MXCSR has any rounding, DAZ, FTZ, flags that are already set, and at
times an exception unmasked, which then raises #XM. A misaligned operand of an SSE instruction raises #GP.

An MMX instruction works on the low 64 bits of the x87 registers. So its cases have these in place of the state of
AVX-512: all 80 bits of each, which are in use, the status word with the top of the stack, and the control word. The
instruction has to set the 16 bits above its result, mark all registers as in use or, for EMMS, none, and reset the top.
Some cases have an x87 exception that waits, for which it raises #MF. CVTPI2PS and CVTPI2PD from memory may do all that or
not by the manual.

MASKMOVQ and MASKMOVDQU store at RDI, which then is an address in the 80 bytes.

With EVEX a case may also have a mask, which zeroes the other lanes or keeps them, one element of memory for all
lanes, a rounding mode of its own, registers 16 to 31, and a displacement of one byte that counts whole operands or
elements. A gather or scatter has an address in the 80 bytes for each lane. AMD's manual lets a scatter store lanes
that overlap in any order, so there they don't. And an instruction with EVEX does not read RSP there as a number to
move into a vector, since some of AMD's processors may misread it (erratum 1513).

The model says how long an instruction is and whether it stays in the registers and the 80 bytes, and only then it runs.
A case that is left out for that could hide a bug, so an operand that has to stay inside is compared even if the model
says that it does not. That is one of a gather, or one where a whole vector would fit in the window. The report ends
with the encodings that have too few cases, and why. One without any case counts as a difference, unless it is among
those that `NO_CASES` in `compare.py` expects. A line that is not in the opcode maps at all
is not noticed.

Only three kinds of instructions may leave a part of a vector open (`open: registers or memory`). A dot product may
give any NaN among its inputs, and each element of the result has to be one that the model allows, not a mix of two.
For an estimate, RCP or RSQRT and their forms with 14 bits, the manual only bounds the error. So the model gets the
processor's result, and takes each element only if it is within the bound. A family has an exact result here too.
After EXTRQ and INSERTQ the upper half of the register is undefined, and all of it if the field passes bit 63. Every
other case that the model leaves open is a difference, but for PCMPESTRM and PCMPESTRI with VEX: AMD's processors may
take the lengths from 32 or 64 bits there, so only cases where that comes to the same are kept.

AMD's manual lets some instructions do a part, such as setting flags, and then start again. The model does, and the
comparison follows it to the end. If one of these faults with #XM on AMD (HADDPS, HSUBPD and the like, DPPS, DPPD), it may
have flagged more in MXCSR than what it faults for. So may VCVTPS2PH and the instructions of FP16 that round to 16 bits.
The flags of MXCSR may then be any that the model allows.

For a few instructions with EVEX the manual lets the processor choose, and the case has to end in one of the ways that
the model has, as a whole. An aligned move whose mask has no lane may fault or not if its operand is misaligned.
VFIXUPIMM may treat its exceptions as masked. VREDUCE and VSCALEF may flag one more or less in MXCSR.

## What is not

RSP as an operand, FS and GS, every exception but that of a division, of BOUND and those of vectors above, far jumps, and
the order of memory accesses. So a jump to an address that is not canonical, which faults, is left out, and so is one
with the prefix 66 in 64-bit code: AMD then cuts RIP to 16 bits, where no program can have code. That LOCK is atomic
can't be seen either, since nothing else uses the memory. In 32- and 16-bit code there is no access
beyond the end of a segment, and nothing that loads a segment register. The model runs it in long mode, not in the
protected or real mode of a 32-bit system. The model starts from the decoded bytes, and each
address is its own translation, so its fetch and its page walks are not reached.

Of vectors, that is AMX and APX. Nor are x87 instructions, or the pointers to the last one of these. No case has vectors
in a row of instructions, an operand relative to RIP with a vector, or bit 17 of MXCSR, which only AMD has. FP16 has run
on Granite Rapids, but AVX10.2 on no processor yet. Some of what that adds has no answer from the model where its manual
leaves a choice, and would count as a difference there.
