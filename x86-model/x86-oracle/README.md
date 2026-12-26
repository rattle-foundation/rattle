# The x86 model against a processor

Runs x86-64 instructions, one or a few in a row, on the processor of this machine and in the Lean model, and compares
the exception, the status flags, the registers, the vector registers, RIP and 32 bytes of memory
after them. Anyone can run it, and the report names the processor. Issue [#137](https://github.com/rattle-foundation/rattle/issues/137).

    lake build                                          # in x86-model/x86-oracle/
    python3 compare.py                                  # 500 cases for each form, seed 1
    python3 compare.py --form sar_i --count 5000 --seed 7
    python3 plant.py                                    # 31 planted bugs in the model, all must be found
    python3 plant.py --part 1/3                         # the first of each three

It needs Lean (through elan), Python 3.10 or later and a C compiler that takes GNU assembly (`gcc` or `clang`),
on Linux or Windows. On Windows, git must check out symbolic links, since parts of the model are links.

| File | Contents |
|---|---|
| `cpu.c` | Sets the flags, registers and memory, runs the instructions of a case, and prints them after it |
| `Main.lean` | Decodes the same bytes with the model, runs them in 64-bit user mode, and prints what it allows |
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

    rules of the model of intel: 512 of 1739 reached, with 606 of their 2055 opcodes
      0-1                                1230 cases: add_rr add_mr add_mr_lock
      2-3                                 770 cases: add_rr add_rm
      4-5                                 185 cases: add_ri
      ...

The total also counts the rules of 16- and 32-bit code, of EVEX, of system instructions and of the other vendor. How many
are reached depends on the features of the processor.

A case that has several instructions counts once for each rule, and a case that the model has no answer for counts for
none. The number of a rule comes from the decoder's own functions, which get one line of the maps at a time.

A rule that was reached is not one that was tested in full. A line covers every operand size, and both registers and
memory unless it says otherwise. The count does not say which of these the cases had, nor which parts of the
instruction's meaning ran.

## What is compared

Whether the instruction raises an exception and which, all six status flags, all 16 registers, RIP, and 32 bytes of
memory, for 32 mnemonics in 139 forms and in 8, 16, 32 and 64 bits. `--list` names the forms.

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
and `vex_0f3a`, for the opcode maps 0F, 0F 38 and 0F 3A. See [Vectors](#vectors).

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
32 bytes of memory. In every other case it is the program's own, and the comparison only sees whether it moved.

The memory is 16 bytes at the end of a page and 16 at the start of the next, and an operand is anywhere in it, so
many are misaligned or lie in both pages. With LOCK they stay inside one page, since Linux may slow down or stop a
program that locks across two cache lines. The address is a base, an index with a scale, both, a constant or relative
to RIP, with a displacement of no, one or four bytes, in 64 and in 32 bits. The registers of the address may be
operands too. `cpu.c` also checks that nothing else in the two pages changed.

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

## Vectors

These cases are not written by hand. `x86-oracle encodings` lists each way to encode an instruction with SSE or VEX in the
opcode maps, by prefix, W, vector length and digit, if CPUID reports its features. `compare.py` fills in the opcode,
registers or memory, and a constant. There are at least 8 cases for each encoding, or one for each 50 of `--count`. That
includes BMI, AES, SHA and the like, as far as they are written that way.

A case has MXCSR and the lower 256 bits of all 16 vector registers, and these are compared too. The lanes have 8 to 64
bits, often with a number at an edge: zeros, denormals, infinities, NaNs, or numbers near 1 that round. MXCSR has any
rounding, DAZ, FTZ, flags that are already set, and at times an exception unmasked, which then raises #XM. A misaligned
operand of an SSE instruction raises #GP.

The model says how long an instruction is and whether it stays in the registers and the 32 bytes, and only then it runs.
A case that is left out for that could hide a bug, so an operand that has to stay inside, at the start of the window or
of a gather, is compared even if the model says that it does not. The report ends with the encodings that have too few
cases, and why. One without any case counts as a difference, unless it is among those that `NO_CASES` in `compare.py`
expects. A line that is not in the opcode maps at all is not noticed.

Only two kinds of instructions may leave a part of a vector open (`open: registers or memory`). A dot product may give
any NaN among its inputs, and each element of the result has to be one that the model allows, not a mix of two. After
EXTRQ and INSERTQ the upper half of the register is undefined, and all of it if the field passes bit 63. Every other case
that the model leaves open is a difference, but for PCMPESTRM and PCMPESTRI with VEX: AMD's processors may take the lengths
from 32 or 64 bits there, so only cases where that comes to the same are kept.

AMD's manual lets some instructions do a part, such as setting flags, and then start again. The model does, and the
comparison follows it to the end.

## What is not

RSP as an operand, FS and GS, every exception but that of a division and those of vectors above, far jumps, 16- and 32-bit code, and the
order of memory accesses. So a jump to an address that is not canonical, which faults, is left out, and so is one with
the prefix 66: AMD then cuts RIP to 16 bits, where no program can have code. That LOCK is atomic can't be seen either,
since nothing else uses the memory. The model starts from the decoded bytes, and each address is its own translation,
so its fetch and its page walks are not reached.

Of vectors, that is EVEX with its masks and 512 bits, MMX, AMX, the estimates RCP and RSQRT, for which the manual only bounds
the error, and MASKMOVDQU, which the model can do in too many ways to try. The upper half of a 512-bit register is not
looked at. No case has vectors in a row of instructions, an operand relative to RIP with a vector, or bit 17 of MXCSR,
which only AMD has.
