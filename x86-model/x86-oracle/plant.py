#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Plants bugs in a copy of the model, one at a time, and requires compare.py to find each.

    plant.py [--part N/M] [compare.py options, e.g. --cc clang]

A comparison that has never failed has not shown that it can. Run `lake build` first: the copy starts from
what is built. `--part 1/3` takes the first bug of each three, so that three runs can share the work. Exit
status 0 if every bug is found in a form that it can reach and the forms with several instructions notice one
or more, if there are bugs for them in this part, 1 if not, 2 if a bug cannot be planted."""
import argparse, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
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
     "(← regs).rip + offset", "(← startRegs).rip + offset", "j|loop|call"),
    ("JLE and JG leave out ZF", "Arith/Scalar.lean",
     "| .lessOrEqual => f.zf || f.sf != f.of", "| .lessOrEqual => f.sf != f.of", "jcc_"),
    ("LOOPNE does not look at ZF", "Arith/Scalar.lean", "| .loopne => !f.zf", "| .loopne => true", "loopne"),
    ("JECXZ tests all of RCX", "Insn/General/Branch.lean",
     "(← readGpr counter.size .rcx).toNat == 0", "(← readGpr .b64 .rcx).toNat == 0", "jrcxz"),
    ("CALL saves its own address", "Insn/General/Branch.lean",
     "let next := Bits.zext size.bits r.rip", "let next := Bits.zext size.bits (← startRegs).rip", "call"),
    ("RET n takes only the address off the stack", "Insn/General/Branch.lean",
     "moveStack (Bits.zext 64 popBytes)", "moveStack 0#64", "ret_i"),
    ("a division raises #UD", "State/Interrupt.lean", ".divideError => 0#8", ".divideError => 6#8", "div_"),
    ("a constant of four bytes is read as two, so the instruction ends too early", "Decode/Parser.lean",
     "Bits.sext 64 (Bits.ofBytes bits (← bytes (bits / 8)))", "Bits.sext 64 (Bits.ofBytes bits (← bytes (min (bits / 8) 2)))",
     "no answer: the model does not decode it, or not with this length"),
]
VECTOR_BUGS = [
    ("an SSE instruction clears the upper half of the register", "Insn/Simd/VecOperand.lean",
     "if encoding == .legacy then readVec 512 v else pure 0#512", "if encoding != encoding then readVec 512 v else pure 0#512", "sse_"),
    ("a VEX instruction keeps the upper half of the register", "Insn/Simd/VecOperand.lean",
     "if encoding == .legacy then readVec 512 v else pure 0#512", "readVec 512 v", "vex_"),
    ("a misaligned operand of an SSE instruction does not fault", "Insn/Simd/VecOperand.lean",
     "when (!(← regs).mxcsr.allowsMisaligned) (requireAligned a 16)", "pure ()", "sse_"),
    ("signed saturation stops one above the lowest number", "Arith/Lanes.lean",
     "clamp (-Int.ofNat (2 ^ (w - 1)))", "clamp (-Int.ofNat (2 ^ (w - 1) - 1))", ""),
    ("a tie is rounded away from zero", "Arith/Ieee.lean",
     "(b == twice && a / b % 2 == 1)", "b == twice", ""),
    ("a denormal result is flushed to zero by DAZ", "Arith/Ieee.lean",
     "tiny && c.flushToZero", "tiny && c.denormalsAreZero", ""),
    ("an unmasked operand exception does not hide those of rounding", "Insn/Simd/FloatEnv.lean",
     "if early.all r.mxcsr.masked.get then raised else early", "raised", ""),
    ("a gather zero-extends its indices", "Insn/Simd/MaskedMove.lean",
     "let index := Bits.sext 64", "let index := Bits.zext 64", "vex_0f38"),
    ("the result of LDDQU is undefined", "Insn/Simd/SimdMove.lean",
     "writeLanes shape dst (← loadVec shape .move shape.bits src)", "writeLanes shape dst ((← undefinedResult .extrq shape.bits) [])",
     "no answer: one instruction leaves more open than flags"),
    ("no instruction with a register in its last byte is decoded", "Decode/Field.lean",
     "def is4 : DecodeM VReg := vec (do reachable ((← imm8).field 4 4))", "def is4 : DecodeM VReg := vec invalid",
     "no case: the model does not decode it"),
]


def forms_of(vectors):
    """The forms with vectors, or those without."""
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "compare.py"), "--list"], capture_output=True, text=True,
                       encoding="utf-8", check=True)
    return ["--form", *(n for n in r.stdout.split() if n.startswith(("sse_", "vex_")) == vectors)]


def look(program, given, *options):
    """Runs the comparison. Its result, and the first difference in two lines: the case, and what differs."""
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "compare.py"), "--count", "200", *given, *options,
                        "--oracle", program], capture_output=True, text=True, encoding="utf-8")
    lines = r.stdout.splitlines()
    at = next((n for n, line in enumerate(lines) if line.startswith("DIFFERENCE ")), None)
    return r, "" if at is None else "\n        ".join([lines[at], lines[at + 1].strip()])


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
    bugs = [(bug, number >= len(BUGS)) for number, bug in enumerate(BUGS + VECTOR_BUGS)][n - 1::m]
    rows_expected = any(not vectors for _, vectors in bugs)
    found = in_rows = 0
    with tempfile.TemporaryDirectory() as folder:
        for part in (("x86", "lean"), ("x86-oracle",)):
            shutil.copytree(os.path.join(HERE, "..", *part), os.path.join(folder, *part))
        ours = os.path.join(folder, "x86-oracle")
        program = os.path.join(ours, ".lake", "build", "bin", "x86-oracle" + ".exe" * (os.name == "nt"))
        for (name, source, old, new, forms), vectors in bugs:
            path = os.path.join(folder, "x86", "lean", "X86", *source.split("/"))
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
            if text.count(old) != 1:
                print(f"`{old}` is in {source} {text.count(old)} times, not once", file=sys.stderr)
                return 2
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text.replace(old, new))
            b = subprocess.run(["lake", "build"], cwd=ours, capture_output=True, text=True, encoding="utf-8")
            if b.returncode:
                print(f"the model does not build with this bug: {name}\n{b.stdout[-3000:]}{b.stderr[-1000:]}", file=sys.stderr)
                return 2
            r, first = look(program, given, *forms_of(vectors))
            case, _, what = first.partition("\n        ")
            hit = case.split(" in ")[-1].split(":")[0]
            ok = r.returncode == 1 and first and (re.search(forms, hit) or forms and forms == what)
            found += bool(ok)
            print(f"{'FOUND ' if ok else 'MISSED'}  {name}\n        exit {r.returncode}; {first or 'no difference'}", flush=True)
            if not vectors:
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
