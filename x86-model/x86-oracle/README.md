# The x86 model against a processor

Runs single x86-64 instructions on the processor of this machine and in the Lean model, and compares the
exception, the status flags, the registers and 32 bytes of memory after them. Anyone can run it, and the report
names the processor. Issue [#137](https://github.com/rattle-foundation/rattle/issues/137).

    lake build                                          # in x86-model/x86-oracle/
    python3 compare.py                                  # 500 cases for each form, seed 1
    python3 compare.py --form sar_i --count 5000 --seed 7
    python3 plant.py                                    # fourteen planted bugs in the model, all must be found

It needs Lean (through elan), Python 3.10 or later and a C compiler that takes GNU assembly (`gcc` or `clang`),
on Linux or Windows. On Windows, git must check out symbolic links, since parts of the model are links.

| File | Contents |
|---|---|
| `cpu.c` | Sets the flags, registers and memory, runs one instruction, and prints them after it |
| `Main.lean` | Decodes the same bytes with the model, runs them in 64-bit user mode, and prints what it allows |
| `compare.py` | Makes the cases, runs both, compares, and reports by form |
| `plant.py` | Checks that a wrong model is noticed |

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

    rules of the model: 75 of 1739 reached, with 139 of their 2055 opcodes
      0-1                                1230 cases: add_rr add_mr add_mr_lock
      2-3                                 770 cases: add_rr add_rm
      4-5                                 185 cases: add_ri
      ...

The total also counts the rules of 16- and 32-bit code, of vectors, of system instructions and of the other vendor.

A rule that was reached is not one that was tested in full. A line covers every operand size, and both registers and
memory unless it says otherwise. The count does not say which of these the cases had, nor which parts of the
instruction's meaning ran.

## What is compared

Whether the instruction raises an exception and which, all six status flags, all 16 registers except RSP, and 32
bytes of memory, for 24 mnemonics in 124 forms and in 8, 16, 32 and 64 bits. `--list` names the forms.

| Forms | Operands |
|---|---|
| `add` `or` `adc` `sbb` `and` `sub` `xor` `cmp` `test` | `_rr` two registers, `_ri` a register and a constant, in each encoding |
| `inc` `dec` `not` `neg` | a register |
| `rol` `ror` `rcl` `rcr` `shl` `shr` `sar` | `_1` by one, `_i` by a constant, `_cl` by CL; counts above the width too |
| `mul` `imul` | `_r` into RDX:RAX; `imul_rr`; `imul_rri` |
| `div` `idiv` | `_r` divides RDX:RAX |

Each of these but `imul_rr` also has its operand in memory, with an `m` in place of an `r`, or before the count of
a shift: `add_mr`, `add_rm`, `add_mi`, `inc_m`, `sar_mcl`. `_lock` is the same with the LOCK prefix, for the
instructions that may have it.

Registers include AH, CH, DH and BH, and R8 to R15. Values are often at an edge: 0, all ones, the sign bit,
and pairs that carry, overflow or cancel exactly.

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

## What is not

RSP, FS and GS, every exception but that of a division, jumps, vectors, sequences, 16- and 32-bit code, and the
order of memory accesses. That LOCK is atomic can't be seen either, since nothing else uses the memory. RIP is not
compared, but an instruction has to be as long for the processor as it is for the model, or the next bytes stop the
run. The model starts from the decoded bytes, and each address is its own translation, so its fetch and its page
walks are not reached.
