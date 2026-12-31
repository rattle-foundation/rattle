#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Plants bugs in a copy of the model, one at a time, and requires compare.py to find each.

    plant.py [--part N/M] [compare.py options, e.g. --cc clang]

A comparison that has never failed has not shown that it can. Run `lake build` first: the copy starts from
what is built. `--part 1/3` takes the first bug of each three, so that three runs can share the work. Exit
status 0 if every bug is found in a form that it can reach and the forms with several instructions notice one
or more, if there are at least four bugs for them in this part, 1 if not, 2 if a bug cannot be planted or the
model already differs without one. The bugs in vectors need a processor with AVX and AVX2, and
those that need AVX-512 too are left out without it. So are those in 32- and 16-bit code on a system that does not run it."""
import argparse, functools, operator, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)  # `python3 -I` leaves it out
import compare  # noqa: E402
MEMORY = r"_r?m"
ROWS = ["row", "row_div", "row_loop", "row_call"]
# what the bug is, the file under X86/, the text, its replacement, a pattern for the form that shows it, or
# for what differs
BUGS = [
    ("OF after an addition looks at the operands only", "Arith/Scalar.lean",
     "of := Bits.msb ((a ^^^ x) &&& (b ^^^ x)) }", "of := Bits.msb ((a ^^^ b) &&& (b ^^^ x)) }", r"(add|adc|inc)_"),
    ("PF leaves out bit 7", "Arith/Scalar.lean",
     "pf := ((List.range 8).filter", "pf := ((List.range 7).filter", ""),
    ("INC changes CF", "Arith/Scalar.lean",
     "{ addFlags a 1#n x f with cf := f.cf }", "addFlags a 1#n x f", "inc_"),
    ("a 64-bit shift uses five bits of its count", "Arith/Scalar.lean",
     "| .b64 => 6", "| .b64 => 5", "(ro|rc|sh|sa)[lr]_"),
    ("a 32-bit result keeps the upper half of the register", "Insn/ReadWrite.lean",
     "setGpr g (if sz.bits <ᵇ 32 then", "setGpr g (if sz.bits ≤ᵇ 32 then", ""),
    ("AH, CH, DH and BH are taken for SPL, BPL, SIL and DIL and the reverse", "Decode/Field.lean",
     "let high := if (← head).rex then none", "let high := if !(← head).rex then none", ""),
    ("REX.X does not reach the index register", "Decode/DecodeM.lean",
     "some (sib.field 3 3 + h.x) else none", "some (sib.field 3 3) else none", MEMORY),
    ("a 32-bit address keeps its upper half", "Insn/ReadWrite.lean",
     "Bits.zext 64 (Bits.zext a.width (a.origin.value (← regs) + a.disp))", "a.origin.value (← regs) + a.disp", MEMORY),
    ("each piece of a store in pieces gets the lowest bytes", "Sem/Physical.lean",
     "p.loc.place (v >>> (8 * p.offset))", "p.loc.place v", MEMORY),
    ("an instruction with LOCK stores what it read", "Insn/ReadWrite.lean",
     "lockedRmw (← locateLocked a (n / 8)) f", "lockedRmw (← locateLocked a (n / 8)) id", "_lock"),
    ("DIV and IDIV cut off a quotient that does not fit", "Insn/General/Arithmetic.lean",
     "raiseIf (b.toNat == 0 || sign.overflows size.bits quotient)", "raiseIf (b.toNat == 0)", "div_"),
    ("DIV and IDIV refuse the lowest quotient that fits", "Insn/General/Arithmetic.lean",
     "sign.overflows size.bits quotient)", "sign.overflows size.bits quotient || sign.overflows size.bits (quotient - 1))",
     "div_"),
    ("the remainder of IDIV has the sign of the divisor", "Insn/General/Arithmetic.lean",
     "negateIf (sign.negative a) (dividend % divisor)", "negateIf (sign.negative b) (dividend % divisor)", "idiv_"),
    ("an offset counts from the start of the jump", "Insn/General/Branch.lean",
     "(← regs).rip + offset", "(← startRegs).rip + offset", "^(j|loop|call)"),
    ("JLE and JG leave out ZF", "Arith/Scalar.lean",
     "| .lessOrEqual => f.zf || f.sf != f.of", "| .lessOrEqual => f.sf != f.of", "jcc_"),
    ("LOOPNE does not look at ZF", "Arith/Scalar.lean", "| .loopne => !f.zf", "| .loopne => true", "loopne"),
    ("JECXZ tests all of RCX", "Insn/General/Branch.lean",
     "(← readGpr counter.size .rcx).toNat == 0", "(← readGpr .b64 .rcx).toNat == 0", "jrcxz"),
    ("CALL saves its own address", "Insn/General/Branch.lean",
     "let next := Bits.zext size.bits r.rip", "let next := Bits.zext size.bits (← startRegs).rip", "^call"),
    ("RET n takes only the address off the stack", "Insn/General/Branch.lean",
     "moveStack (Bits.zext 64 popBytes)", "moveStack 0#64", "ret_i"),
    ("a division raises #UD", "State/Interrupt.lean", ".divideError => 0#8", ".divideError => 6#8", "div_"),
    ("a constant of four bytes is read as two, so the instruction ends too early", "Decode/Parser.lean",
     "Bits.sext 64 (Bits.ofBytes bits (← bytes (bits / 8)))", "Bits.sext 64 (Bits.ofBytes bits (← bytes (min (bits / 8) 2)))",
     "no answer: the model does not decode it, or not with this length"),
]
# These need a system that runs 32- and 16-bit code.
SHORT_BUGS = [
    ("a 16-bit address with BP and SI is read as one with BX and SI", "Decode/DecodeM.lean",
     "[Gpr.rbx, .rbx, .rbp, .rbp,", "[Gpr.rbx, .rbx, .rbx, .rbp,", "_r?m.*_(32|16)$"),
    ("a push in 16-bit code uses all of ESP", "Sem/Stack.lean",
     "if r.ss.big then 32 else 16", "if r.ss.big then 32 else 32", "^(push|pop|call|ret).*_16$"),
    ("a 16-bit target of a jump is sign-extended", "Insn/General/Branch.lean",
     "jump (Bits.zext 64 target)", "jump (Bits.sext 64 target)", "^(j|loop|call|ret).*_(32|16)$"),
    ("DAA, DAS, AAA and AAS do not look at AF", "Insn/General/Decimal.lean",
     "0 4 || (← regs).flags.af)", "0 4)", "^(daa|das|aaa|aas)_"),
    ("AAM exchanges the digits", "Insn/General/Arithmetic.lean", "(a / base) (a % base)", "(a % base) (a / base)", "^aam_"),
    ("PUSHA and POPA exchange EDX and EBX", "Insn/General/StackInstr.lean",
     "[.rax, .rcx, .rdx, .rbx, .rsp,", "[.rax, .rcx, .rbx, .rdx, .rsp,", "^(pusha|popa)_"),
    ("BOUND refuses the upper limit itself", "Insn/System/FarInstr.lean",
     "Bits.slt (← readMem size.size (bounds.plus size.size.bytes)) x", "!Bits.slt x (← readMem size.size (bounds.plus size.size.bytes))",
     "^bound_"),
    ("ARPL says that it raised a level that was already as high", "Insn/General/SegmentInstr.lean",
     "setFlag .zf raised", "setFlag .zf (Bits.ule s.rpl level)", "^arpl_"),
]
SHORT_VECTOR_BUGS = [
    ("VZEROALL clears more registers than 32-bit code has", "Insn/Xsave/StateInstr.lean",
     "(List.range (← regs).mode.lowVectors)", "(List.range 16)", "^vex_0f_"),
    ("32-bit code has the registers that the bit B of VEX and EVEX adds", "Decode/Head.lean",
     "b := if d.is64Bit then 8 * inverted p 5 1 else 0,", "b := 8 * inverted p 5 1,", "^e?vex_"),
]
VECTOR_BUGS = [
    ("an SSE instruction clears the upper half of the register", "Insn/Simd/VecOperand.lean",
     "if encoding == .legacy then readVec 512 v else pure 0#512", "if encoding != encoding then readVec 512 v else pure 0#512", "sse_"),
    ("a VEX instruction keeps the upper half of the register", "Insn/Simd/VecOperand.lean",
     "if encoding == .legacy then readVec 512 v else pure 0#512", "readVec 512 v", "^vex_"),
    ("a misaligned operand of an SSE instruction does not fault", "Insn/Simd/VecOperand.lean",
     "when (!(← regs).mxcsr.allowsMisaligned) (requireAligned a 16)", "pure ()", "sse_"),
    ("signed saturation stops one above the lowest number", "Arith/Lanes.lean",
     "clamp (-Int.ofNat (2 ^ (w - 1)))", "clamp (-Int.ofNat (2 ^ (w - 1) - 1))", "^(sse|vex)_"),
    ("a tie is rounded away from zero", "Arith/Ieee.lean",
     "(b == twice && a / b % 2 == 1)", "b == twice", "^(sse|vex)_"),
    ("a denormal result is flushed to zero by DAZ", "Arith/Ieee.lean",
     "tiny && c.flushToZero", "tiny && c.denormalsAreZero", "^(sse|vex)_"),
    ("an unmasked operand exception does not hide those of rounding", "Insn/Simd/FloatEnv.lean",
     "if early.all r.mxcsr.masked.get then raised else early", "raised", "^(sse|vex)_"),
    ("a gather zero-extends its indices", "Insn/Simd/MaskedMove.lean",
     "let index := Bits.sext 64", "let index := Bits.zext 64", "^vex_0f38"),
    ("an MMX instruction keeps the top of the x87 stack", "Insn/Simd/MmxOperand.lean",
     "resetTop { r with x87.inUse := Table.const true }", "{ r with x87.inUse := Table.const true }", "mmx_"),
    ("an MMX instruction does not mark the x87 registers as in use", "Insn/Simd/MmxOperand.lean",
     "resetTop { r with x87.inUse := Table.const true }", "resetTop r", "mmx_"),
    ("a write to an MMX register clears the bits above it", "Insn/Simd/MmxOperand.lean",
     "(Bits.allOnes 16 ++ x)", "(0#16 ++ x)", "mmx_"),
    ("an MMX instruction ignores an x87 exception that waits", "Insn/Simd/MmxOperand.lean",
     "  x87Wait\n  modifyRegs enterMmx", "  modifyRegs enterMmx", "mmx_"),
    ("MASKMOVQ and MASKMOVDQU store all bytes", "Insn/Simd/MaskedMove.lean",
     "(List.range (n / 8)).filter (laneSign 8 mask)", "List.range (n / 8)", "^(mmx|sse|vex)_0f$"),
    ("the result of LDDQU is undefined", "Insn/Simd/SimdMove.lean",
     "writeLanes shape dst (← loadVec shape .move shape.bits src)", "writeLanes shape dst ((← undefinedResult .extrq shape.bits) [])",
     "no answer: one instruction leaves more open than flags"),
    ("no instruction with a register in its last byte is decoded", "Decode/Field.lean",
     "def is4 : DecodeM VReg := vec (do reachable ((← imm8).field 4 4))", "def is4 : DecodeM VReg := vec invalid",
     "no case: the model does not decode it"),
]
# These need a processor with AVX-512 too.
WIDE_BUGS = [
    ("a VEX instruction clears no more than 256 bits", "Insn/Simd/VecOperand.lean",
     "if encoding == .legacy then readVec 512 v else pure 0#512",
     "if encoding == .legacy then readVec 512 v else pure ((← readVec 512 v) &&& Bits.allOnes 512 <<< 256)", "^vex_"),
    ("KUNPCK swaps its halves", "Insn/Simd/Opmask.lean",
     "(← readLowMask half.size.bits high) ++ (← readLowMask half.size.bits low)",
     "(← readLowMask half.size.bits low) ++ (← readLowMask half.size.bits high)", "mask_"),
    ("zeroing keeps the lanes that the mask leaves out", "Insn/Simd/VecOperand.lean",
     "| .zero _ => pure 0#n", "| .zero _ => readVec n dst", "evex_"),
    ("a displacement of one byte counts whole vectors although the operand is one element", "Decode/DecodeM.lean",
     "if h.evexB then (broadcastBytes t).getD whole else whole", "whole", "evex_"),
    ("a rounding mode in the instruction is always to nearest", "Decode/Field.lean",
     "pure (meaning (RoundMode.ofBits (← head).ll))", "pure (meaning (RoundMode.ofBits 0#2))", "evex_"),
    ("a scatter stores the lowest element in each place", "Insn/Simd/MaskedMove.lean",
     "pure ⟨List.range' offset.toNat lane.bytes, i * lane.bytes, loc⟩",
     "pure ⟨List.range' offset.toNat lane.bytes, 0, loc⟩", "evex_0f38"),
    ("an estimate has no error", "Insn/Simd/Estimate.lean", "| .fine _ => 1\n", "| .fine _ => 0\n", "evex_0f38"),
]


def forms_of(kind, expected):
    """The forms for a bug of this kind: those with or without vectors, in 64-bit code or in 32- and 16-bit code. Except for
    one of BUGS there are many, so if `expected` is for forms and not for what differs, they are only those that it is for."""
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "compare.py"), "--list"], capture_output=True, text=True,
                       encoding="utf-8", check=True)
    vectors, short = kind in ("vector", "wide", "short vector"), kind.startswith("short")
    some = [n for n in r.stdout.split() if n.startswith(("mmx_", "sse_", "mask_", "vex_", "evex_")) == vectors
            and (compare.size_of(n) < 64) == short]
    return ["--form", *(kind != "general" and [n for n in some if re.search(expected, n)] or some)]


def look(program, given, *options):
    """Runs the comparison. Its result, and the first difference in two lines: the case, and what differs."""
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "compare.py"), "--count", "200", *given, *options,
                        "--oracle", program], capture_output=True, text=True, encoding="utf-8")
    lines = r.stdout.splitlines()
    at = next((n for n, line in enumerate(lines) if line.startswith("DIFFERENCE ")), None)
    return r, "" if at is None else "\n        ".join([lines[at], lines[at + 1].strip()])


def refused(outcomes, processor):
    """Whether compare.py refuses what the processor gave for a dot product of 32-bit elements. Both arguments name only
    the numbers that are not 0, and the model allows each of the `outcomes`."""
    def state(numbers):
        return [0] + [numbers.get(name, 0) for name in compare.names(compare.AVX)]
    states = [state(o) for o in outcomes]
    every, some = ([functools.reduce(op, column) for column in zip(*states)] for op in (operator.and_, operator.or_))
    return bool(compare.differences(("none", state(processor)), ("none", every, some, [], (32, states), []))[0])


def dot_products_are_checked():
    """The checks of compare.py that no bug in the model reaches. An element is one of the NaNs that the model allows, and
    not a mix of two, but the elements of a lane may have theirs from different outcomes. MXCSR is that of one outcome."""
    low, top, a, b = "ymm3", "ymm15", 0x7FC00001, 0x7FC00002
    nans, lanes, flags = [{low: a}, {low: b}], [{top: (a << 32 | a) << 192}, {top: (b << 32 | b) << 192}], [{"mxcsr": 0x1F81}, {"mxcsr": 0x1F82}]
    return (not any(refused(all_, one) for all_ in (nans, lanes, flags) for one in all_)
            and not refused(lanes, {top: (a << 32 | b) << 192})
            and refused(nans, {low: a | b}) and refused(flags, {"mxcsr": 0x1F83}) and refused(flags, {"mxcsr": 0x1F80}))


def choices_are_counted():
    """Whether compare.py says what is open if the processor may choose between outcomes: the flags on which they differ, and
    whether they differ in more. The processor has to agree with one of them as a whole."""
    def compared(processor, *outcomes):
        """Each argument is an exception, the flags and RAX."""
        states = [(raised, [flags, rax] + [0] * (len(compare.names(0)) - 1)) for raised, flags, rax in (processor, *outcomes)]
        ways = [(raised, state, state, [], None, []) for raised, state in states[1:]]
        wrong, free, more = compare.differences(states[0], (*ways[0][:5], ways[1:]))
        return not wrong, free, more
    none = ("none", 0, 1)
    return (compared(none, none, ("none", 0x44, 1)) == (True, 0x44, False)
            and compared(none, none, ("none", 4, 2)) == (True, 4, True)
            and compared(none, none, ("13", 0, 1)) == (True, 0, True)
            and not compared(("none", 4, 1), none, ("none", 4, 2))[0])


def short_states_are_refused():
    """Whether compare.py takes only the whole state of a case from cpu.c, with the vectors that the case has."""
    def taken(vectors, count):
        case = compare.Case("form", b"\x90", "nop", [], 0, vectors=[0] * vectors)
        try:
            return len(compare.state_after(case, "none" + " 0" * count)[1]) == count
        except compare.HarnessError:
            return False
    whole = {n: 1 + len(compare.names(n)) for n in compare.VECTOR_NAMES}
    return all(taken(n, count) == (count == whole[n]) for n in whole for count in (*whole.values(), whole[n] - 1, whole[n] + 1))


def part_of(text):
    m = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", text)
    if not m or int(m[1]) > int(m[2]):
        raise argparse.ArgumentTypeError(f"{text} is not N/M with N from 1 to M")
    return int(m[1]), int(m[2])


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    p.add_argument("--part", type=part_of, default=(1, 1), metavar="N/M", help="only the Nth of each M bugs")
    a, given = p.parse_known_args()
    n, m = a.part
    every = [(bug, kind) for kind, some in [("general", BUGS), ("short", SHORT_BUGS), ("short vector", SHORT_VECTOR_BUGS),
                                        ("vector", VECTOR_BUGS), ("wide", WIDE_BUGS)]
             for bug in some]
    if n > len(every):
        p.error(f"part {n} of {m} has none of the {len(every)} bugs")
    bugs = every[n - 1::m]
    # A single bug may well not show in a random row.
    rows_expected = sum(kind == "general" for _, kind in bugs) >= 4
    if not dot_products_are_checked():
        print("compare.py takes a wrong dot product for a right one, or a right one for a wrong one")
        return 1
    if not choices_are_counted():
        print("compare.py takes a mix of two outcomes for one of them, or does not say what they leave open")
        return 1
    if not short_states_are_refused():
        print("compare.py takes a state from cpu.c that is not whole, or refuses one that is")
        return 1
    found = in_rows = 0
    with tempfile.TemporaryDirectory() as folder:
        for part in (("x86", "lean"), ("x86-oracle",)):
            shutil.copytree(os.path.join(HERE, "..", *part), os.path.join(folder, *part))
        ours = os.path.join(folder, "x86-oracle")
        program = os.path.join(ours, ".lake", "build", "bin", "x86-oracle" + ".exe" * (os.name == "nt"))
        # Only the program, since `Checks.lean` is about the model without a bug.
        build = ["lake", "build", "x86-oracle"]
        b = subprocess.run(build, cwd=ours, capture_output=True, text=True, encoding="utf-8")
        if b.returncode:
            print(f"the model does not build:\n{b.stdout[-3000:]}{b.stderr[-1000:]}", file=sys.stderr)
            return 2
        r, first = look(program, given)
        if r.returncode:
            print(f"the model without a bug already differs or does not run:\n{first}\n{r.stderr[-1000:]}", file=sys.stderr)
            return 2
        without = {"wide": "the processor has no AVX-512, or the system does not enable it"} if compare.NO_AVX512 in r.stdout else {}
        no_code = [bits for bits in (32, 16) if compare.NOT_RUN.format(bits) in r.stdout]
        some = []
        for bug, kind in bugs:
            why = without.get(kind)
            # Without 16-bit code there may still be 32-bit code, so it depends on the forms that the bug is for.
            if no_code and kind.startswith("short") and all(compare.size_of(n) in no_code for n in forms_of(kind, bug[4])[1:]):
                why = "this system does not run code of the size that it is for"
            if why:
                print(f"NOT RUN  {bug[0]}\n        {why}")
            else:
                some.append((bug, kind))
        bugs = some
        for (name, source, old, new, forms), kind in bugs:
            path = os.path.join(folder, "x86", "lean", "X86", *source.split("/"))
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
            if text.count(old) != 1:
                print(f"`{old}` is in {source} {text.count(old)} times, not once", file=sys.stderr)
                return 2
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text.replace(old, new))
            b = subprocess.run(build, cwd=ours, capture_output=True, text=True, encoding="utf-8")
            if b.returncode:
                print(f"the model does not build with this bug: {name}\n{b.stdout[-3000:]}{b.stderr[-1000:]}", file=sys.stderr)
                return 2
            r, first = look(program, given, *forms_of(kind, forms))
            case, _, what = first.partition("\n        ")
            hit = case.split(" in ")[-1].split(":")[0]
            ok = r.returncode == 1 and first and (re.search(forms, hit) or forms and forms == what)
            found += bool(ok)
            print(f"{'FOUND ' if ok else 'MISSED'}  {name}\n        exit {r.returncode}; {first or 'no difference'}", flush=True)
            if kind == "general":
                again, in_row = look(program, given, "--form", *ROWS)
                in_rows += again.returncode == 1 and bool(in_row)
                print(f"        in a row of instructions: exit {again.returncode}; {in_row or 'no difference'}", flush=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
    print(f"{found} of {len(bugs)} planted bugs found, {in_rows} of them also in a row of instructions")
    if rows_expected and not in_rows:
        print("the forms with several instructions noticed none")
    return 0 if found == len(bugs) and (in_rows or not rows_expected) else 1


if __name__ == "__main__":
    sys.exit(main())
