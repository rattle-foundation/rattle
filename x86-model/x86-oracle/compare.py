#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs x86-64 instructions on this processor (cpu.c) and on the Lean model (Main.lean), and compares.

    compare.py [--count N] [--seed S] [--form NAME ...] [--chip CHIP] [--cc CC] [--oracle PATH] [--show K]
               [--list] [--unreached]

For each form (a mnemonic with an operand shape, say `add_rr`) it makes N random cases from the seed, and half as many
for one of 32- or 16-bit code (`add_rr_32`). It runs them on both, and compares the exception, the six status flags,
the registers, 80 bytes of memory and RIP.
A form with vectors (`sse_0f`) is all instructions of an opcode map, with fewer cases for each, and compares
MXCSR and the vector registers too.
It asks the model twice:
- held to the manual of the processor's vendor. A flag that this leaves open may have either value, and
  the report counts those by form;
- held to the processor's own family, if it is one that the model describes. This leaves nothing open.
  `--chip zen3` asks for a family that the processor does not report, which the model does not claim.
It prints the first difference with the bytes, the text and the states, and at the end the rules of the model that
decoded a case, with how many cases and of which forms. A rule is a line of the model's opcode maps.

Exit status: 0 if every case agrees, 1 if one differs or the model has no answer for it, 2 if the
comparison itself fails (a build, a missing program, the processor stopped on a case)."""
import argparse, functools, operator, os, random, re, shlex, subprocess, sys, tempfile, traceback
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
FLAGS = {"CF": 1, "PF": 4, "AF": 0x10, "ZF": 0x40, "SF": 0x80, "OF": 0x800}
STATUS = sum(FLAGS.values())
SIZES = (8, 16, 32, 64)
NAMES = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
NUMBERS = [n for n in range(16) if n != 4]  # RSP is only the stack pointer; 0 stands for a stack of cpu.c's own
# The same addresses as in cpu.c and Main.lean: the instruction, and the memory that a case has, 16 bytes at the
# end of a page and 64 at the start of the next. A state is the 16 registers, then this window as ten numbers, and
# after the instruction also RIP.
CODE, WINDOW, WORDS, EDGE = 0x20000000, 0x20010FF0, 10, 16  # EDGE is where in the window the next page starts
NAMES += [f"[{WINDOW + 8 * n:#x}]" for n in range(WORDS)] + ["rip"]
# What a case may have of vectors, by how many numbers that is: MXCSR, the registers, and with AVX-512 the masks.
AVX, AVX512 = 1 + 16, 1 + 32 + 8
WITH_MMX = AVX + 1 + 8  # and the x87 state: one number for the status, the registers in use and the control, and then these
VECTOR_NAMES = {0: [], AVX: ["mxcsr", *(f"ymm{n}" for n in range(16))],
                WITH_MMX: ["mxcsr", *(f"ymm{n}" for n in range(16)), "x87", *(f"mm{n}" for n in range(8))],
                AVX512: ["mxcsr", *(f"zmm{n}" for n in range(32)), *(f"k{n}" for n in range(8))]}
# Where a jump may land: around the instruction, or in a page that only an offset of 32 bits or a full address reaches.
# cpu.c needs PAD bytes there and after the instruction.
AROUND, FAR_PAGE, HIGH_PAGE = (CODE - 0x10000, 0x20000), (0x90000000, 0x1000), (0x345678900000, 0x1000)
PAD = 18
rnd = random.Random()


CODE_BASE, DATA_BASE = CODE - 0x8000, 0x20010000


class Setting:
    """What differs with the size of the code. RIP and the addresses in registers are offsets in the segments that cpu.c
    makes for 32- and 16-bit code."""

    def __init__(self, bits, code_base, data_base):
        self.bits, self.code, self.window = bits, CODE - code_base, WINDOW - data_base
        self.near = min(bits, 32)  # how wide a jump and an operand are without a prefix
        self.sizes = tuple(size for size in SIZES if size <= max(bits, 32))
        self.numbers = NUMBERS if bits == 64 else [n for n in NUMBERS if n < 8]
        self.around, self.far_page = (AROUND[0] - code_base, AROUND[1]), (FAR_PAGE[0] - code_base, FAR_PAGE[1])
        if bits < 64:  # what is before the segment is not in reach, and 0 stands for no jump
            self.around = 1, AROUND[1] + self.around[0] - 1


def size_of(form):
    """The size of the code that a form is for."""
    return 32 if form.endswith("_32") else 16 if form.endswith("_16") else 64


NOT_RUN = "no {}-bit code is compared, since this system does not run it"
SETTINGS = {64: Setting(64, 0, 0), 32: Setting(32, CODE_BASE, DATA_BASE), 16: Setting(16, CODE_BASE, DATA_BASE)}
now = SETTINGS[64]  # the one of the case that is being made
row = None  # the Row that the instructions being made belong to, if they are more than one


class HarnessError(Exception):
    pass


class Reg:
    """A register operand: its number in the encoding, its size, and whether it is one of AH, CH, DH and BH."""

    def __init__(self, number, size, high=False):
        self.number, self.size, self.high = number, size, high

    def __str__(self):
        name = NAMES[self.number]
        if self.high:
            return name[1] + "h"
        if self.number >= 8:
            return name + {8: "b", 16: "w", 32: "d", 64: ""}[self.size]
        if self.size == 8:
            return name[1] + "l" if self.number < 4 else name[1:] + "l"
        return {16: name[1:], 32: "e" + name[1:], 64: name}[self.size]

    def code(self):
        return self.number + 4 if self.high else self.number

    def rex(self):
        return self.code() >> 3

    def modrm(self, digit, length):
        return bytes([0xC0 | (digit & 7) << 3 | self.code() & 7])

    def get(self, regs):
        return regs[self.number] >> (8 if self.high else 0) & (1 << self.size) - 1

    def put(self, regs, value):
        shift = 8 if self.high else 0
        mask = (1 << self.size) - 1 << shift
        regs[self.number] = regs[self.number] & ~mask | value << shift & mask


def fill(regs, at, size, value):
    """Puts a value of `size` bits at byte `at` of the window."""
    window = sum(w << 64 * n for n, w in enumerate(regs[16:]))
    window &= ~((1 << size) - 1 << 8 * at)
    window |= value << 8 * at
    regs[16:] = [window >> 64 * n & (1 << 64) - 1 for n in range(WORDS)]


class Mem:
    """An operand in the window, addressed in any way that code of this size has without RSP and without FS or GS.
    Making it changes the registers of its address, so the other operands come first."""

    def __init__(self, regs, size, plain=False, whole=False, step=1):
        """`plain`: only registers that need no REX prefix, which AH, CH, DH and BH exclude. `whole`: inside one
        cache line, since Linux may slow down or stop a program that locks across two. `step`: what a displacement
        of one byte counts, as with EVEX."""
        self.size, length, self.step = size, size // 8, step
        places = [at for at in range(8 * WORDS - length + 1) if not whole or not at < EDGE < at + length]
        # Often near the end of the page, where an operand may lie in both, or aligned, as some instructions need.
        near = [at for at in places if at < 2 * EDGE]
        aligned = [at for at in places if (WINDOW + at) % length == 0]
        self.at = rnd.choice(rnd.choice([places, near, near, aligned]))
        usable = [n for n in now.numbers if n < 8 or not plain]
        self.kind = rnd.choice(["base", "base", "both", "both", "both", "index", "rip", "constant"])
        self.narrow = rnd.random() < .15  # the prefix 0x67: 32-bit addresses in 64- and 16-bit code, and 16-bit in 32-bit
        self.bits = ({64: 32, 32: 16, 16: 32} if self.narrow else {64: 64, 32: 32, 16: 16})[now.bits]
        self.start = row.start() if row else now.code  # of the instruction
        self.base = (row.base if row else rnd.choice(usable)) if self.kind in ("base", "both") else None
        self.index = (row.index if row else rnd.choice(usable)) if self.kind in ("index", "both") else None
        self.shift = rnd.randrange(4)
        self.wide = self.base is None or rnd.random() < .4  # a displacement of four bytes, not of one or none
        if self.bits == 16:  # BX or BP, SI or DI, one of each, or neither, without a scale, and a displacement of two
            self.shift = 0
            self.wide = self.kind in ("rip", "constant") or rnd.random() < .4
            if not row:
                self.base = {"base": rnd.choice([3, 5]), "both": rnd.choice([3, 5])}.get(self.kind)
                self.index = {"index": rnd.choice([6, 7]), "both": rnd.choice([6, 7])}.get(self.kind)
        self.disp = self.aim(regs)

    def aim(self, regs):
        """Makes the registers give the address. The displacement that this needs."""
        address, scale = now.window + self.at, 1 << self.shift
        if self.base is None and self.index is None:
            return address  # for RIP, `modrm` takes off where the instruction ends
        if row:  # its registers stay as they are
            disp = address - sum(regs[n] * by for n, by in ((self.base, 1), (self.index, scale)) if n is not None)
            self.wide |= not -128 <= disp < 128
            return disp
        bits, unit = (min(self.bits, 32), 1) if self.wide else (8, self.step)
        disp = rnd.choice([0, number(bits), rnd.getrandbits(bits)])
        disp = (disp - ((disp >> bits - 1) << bits)) * unit
        if self.kind == "both" and self.base != self.index:
            regs[self.base] = address - disp - regs[self.index] * scale
        else:  # one register counts `times`, so the displacement gives way until that divides the rest
            times = {"base": 1, "index": scale, "both": 1 + scale}[self.kind]
            steps = [n * (unit if disp < 0 else -unit) for n in range(times)]
            disp += next((n for n in steps if (address - disp - n) % times == 0), 0)
            if (address - disp) % times:  # no displacement of one byte does it
                self.wide = True
                return self.aim(regs)
            only = self.index if self.base is None else self.base
            regs[only] = (address - disp) // times
            if self.kind == "index":  # the scale shifts the highest bits out
                regs[only] += rnd.randrange(scale) << self.bits - self.shift
        for n in {self.base, self.index} - {None}:
            regs[n] %= 1 << self.bits
            if self.bits < max(now.bits, 32):  # the upper half does not count
                regs[n] |= rnd.getrandbits(self.bits) << self.bits
        return disp

    def rex(self):
        return (self.index or 0) >> 3 << 1 | (self.base or 0) >> 3

    def modrm(self, digit, length):
        """ModRM, SIB and the displacement. `length` is how long the rest of the instruction is."""
        reg = (digit & 7) << 3
        if self.bits == 16:
            rm = {(3, 6): 0, (3, 7): 1, (5, 6): 2, (5, 7): 3, (None, 6): 4, (None, 7): 5, (5, None): 6, (None, None): 6,
                  (3, None): 7}[self.base, self.index]
            mod = 0 if self.kind in ("rip", "constant") else 2 if self.wide else 1 if self.disp or rm == 6 else 0
            disp = little(self.disp, 16) if self.wide else little(self.disp // self.step, 8) if mod else b""
            return bytes([mod << 6 | reg | rm]) + disp
        if self.kind == "rip" and now.bits < 64:  # there this is a constant too
            return bytes([reg | 5]) + little(self.disp, 32)
        if self.kind == "rip":
            return bytes([reg | 5]) + little(self.disp - self.start - length - 5, 32)
        low = 5 if self.base is None else self.base & 7
        if self.kind == "base" and low != 4:
            rm = [low]
        else:
            rm = [4, self.shift << 6 | (4 if self.index is None else self.index & 7) << 3 | low]
        if self.base is None:
            mod = 0
        elif self.wide:
            mod = 2
        else:
            mod = 1 if self.disp or low == 5 else 0
        disp = little(self.disp, 32) if self.wide else little(self.disp // self.step, 8) if mod else b""
        return bytes([mod << 6 | reg | rm[0], *rm[1:]]) + disp

    def get(self, regs):
        return sum(w << 64 * n for n, w in enumerate(regs[16:])) >> 8 * self.at & (1 << self.size) - 1

    def put(self, regs, value):
        fill(regs, self.at, self.size, value)

    def __str__(self):
        parts = [str(Reg(self.base, self.bits))] if self.base is not None else []
        parts += [f"{Reg(self.index, self.bits)}*{1 << self.shift}"] if self.index is not None else []
        parts += [f"{self.disp:#x}"] if self.disp or not parts else []
        how = "rip-relative " * (self.kind == "rip" and now.bits == 64) + f"{self.bits}-bit " * self.narrow
        size = {8: "byte", 16: "word", 32: "dword", 64: "qword", 128: "xmmword", 256: "ymmword", 512: "zmmword"}[self.size]
        return f"{size} {how}[{' + '.join(parts)}]"


class Case:
    def __init__(self, form, code, text, regs, flags, land=0, starts=(0,), vectors=()):
        """`land` is where the instruction may jump to, or 0. `starts` is where in `code` each instruction starts.
        `vectors` is what `VECTOR_NAMES` says, for one of its numbers."""
        self.starts, self.vectors, self.bits = starts, list(vectors), now.bits
        self.estimate, self.given = None, ""  # the vector register for one, and what it had after the processor ran
        self.form, self.code, self.text, self.regs, self.flags, self.land = form, code, text, regs, flags, land

    def size(self):
        """What is in front of code that is not 64-bit code."""
        return "" if self.bits == 64 else f"{self.bits}:"

    def line(self):
        ends = [*self.starts[1:], len(self.code)]
        code = ".".join(self.code[a:b].hex() for a, b in zip(self.starts, ends, strict=True))
        numbers = " ".join(f"{r:x}" for r in self.regs + self.vectors)
        return f"{self.size()}{code} {self.land:x} {self.flags:x} {numbers}{self.given}"


def number(size):
    """A value of `size` bits: near a boundary, small, or any."""
    top = 1 << size
    edges = [0, 1, 2, top - 1, top - 2, top // 2, top // 2 - 1, top // 2 + 1, 15, 16, 255 % top]
    return rnd.choice([rnd.choice(edges), rnd.getrandbits(size), rnd.getrandbits(rnd.randint(1, size))])


def partner(size, b):
    """A value that carries, borrows, overflows or cancels with `b` exactly at the edge, or any."""
    top = 1 << size
    return rnd.choice([number(size), number(size), b, -b % top, (-b - 1) % top, (b - 1) % top, (b + 1) % top,
                       (top // 2 - b) % top, (b + top // 2) % top, ~b % top])


def registers():
    """The state before a case: 16 registers and the window. The instructions of a row have one together."""
    if row:
        return row.regs
    regs = [number(64) for _ in range(16 + WORDS)]
    if now.bits < 64:  # which has only 8 registers of 32 bits
        regs[:16] = [number(32) for _ in range(8)] + [0] * 8
    regs[4] = 0
    return regs


def flags():
    return rnd.getrandbits(12) & STATUS


def pick(size, count):
    """`count` register operands that one instruction can have: AH, CH, DH and BH exclude a REX prefix."""
    usable = [n for n in now.numbers if not row or n not in row.kept]
    if size == 8 and (rnd.random() < .3 or now.bits < 64):
        return [Reg(rnd.choice([n for n in usable if n < 4]), 8, rnd.random() < .6) for _ in range(count)]
    return [Reg(rnd.choice(usable), size) for _ in range(count)]


def sized(size):
    """The prefix 0x66, if an operand of `size` bits needs it."""
    return b"\x66" * (size in (16, 32) and size != now.near)


def encode(size, opcode, rm, reg, imm=b"", lock=False):
    """`opcode` with `rm`, a register or memory. `reg` is a register, or the digit that extends the opcode."""
    digit = reg if isinstance(reg, int) else reg.code()
    rex = (size == 64) << 3 | (digit >> 3) << 2 | rm.rex()
    # SPL, BPL, SIL and DIL are those only with a REX prefix, which is otherwise there at random.
    low = [r for r in (rm, reg) if isinstance(r, Reg) and r.size == 8 and not r.high and 4 <= r.number < 8]
    high = [r for r in (rm, reg) if isinstance(r, Reg) and r.high]
    want = now.bits == 64 and (rex or low or (not high and rnd.random() < .1))
    start = (b"\xF0" * lock + b"\x67" * (isinstance(rm, Mem) and rm.narrow) + sized(size)
             + (bytes([0x40 | rex]) if want else b"") + opcode)
    return start + rm.modrm(digit, len(start) + len(imm)) + imm


def little(value, size):
    return (value % (1 << size)).to_bytes(size // 8, "little")


# By the name of a form, which ends with `_32` or `_16` for code of that size: how to make a case.
FORMS, MAKERS = {}, {}


def form(name, make, settings=(64, 32, 16), known=STATUS):
    """`known` are the status flags that may be set before."""
    MAKERS[name] = make

    def in_setting(full_name, bits):
        def case():
            global now
            now = SETTINGS[bits]
            try:
                code, text, regs, *more = make(rnd.choice(now.sizes))
                return Case(full_name, code, text, regs, flags() & known, *more)
            finally:
                now = SETTINGS[64]
        return case
    for bits in settings:
        full_name = name if bits == 64 else f"{name}_{bits}"
        FORMS[full_name] = in_setting(full_name, bits)


def in_register(regs, size):
    a, = pick(size, 1)
    a.put(regs, number(size))
    return a


def in_memory(regs, size):
    a = Mem(regs, size)
    a.put(regs, number(size))
    return a


def in_memory_locked(regs, size):
    a = Mem(regs, size, whole=True)
    a.put(regs, number(size))
    return a


def places(locks):
    """Where the operand that an instruction changes can be: a letter for the form, how to make it, LOCK."""
    return [("r", in_register, False), ("m", in_memory, False)] + [("m", in_memory_locked, True)] * locks


def two_registers(mnemonic, base, swapped=True):
    """`base` with a byte or a full operand, and at base + 2 the same with the operands exchanged."""
    def make(size):
        regs, (a, b) = registers(), pick(size, 2)
        y = number(size)
        b.put(regs, y)
        if (a.number, a.high) != (b.number, b.high):
            a.put(regs, partner(size, y))
        if swapped and rnd.random() < .5:
            code = encode(size, bytes([base + 2 + (size > 8)]), b, a)
        else:
            code = encode(size, bytes([base + (size > 8)]), a, b)
        return code, f"{mnemonic} {a}, {b}", regs
    form(mnemonic + "_rr", make)


def register_and_memory(mnemonic, opcode, first, lock=False, least=8):
    """`opcode` is a function of the size. `first` says which operand the text has first, "m" or "r"."""
    def make(size):
        size = max(size, least)
        regs = registers()
        a = in_register(regs, size)
        m = Mem(regs, size, plain=a.high, whole=lock)
        m.put(regs, partner(size, a.get(regs)))
        text = f"{m}, {a}" if first == "m" else f"{a}, {m}"
        return encode(size, opcode(size), m, a, lock=lock), "lock " * lock + f"{mnemonic} {text}", regs
    form(mnemonic + ("_mr" if first == "m" else "_rm") + "_lock" * lock, make)


def constant(size, group, shape):
    """The opcode, the value and its bytes. ADD and the like also have 0x83, a sign-extended byte."""
    if shape == "short" and group == 0x80 and size > 8:
        value = number(8)
        value -= (value >> 7) << 8
        return b"\x83", value, little(value, 8)
    wide = min(size, 32)
    value = number(wide)
    value -= (value >> wide - 1) << wide if size == 64 else 0
    return bytes([group + (size > 8)]), value, little(value, wide)


def with_constant(mnemonic, group, digit, accumulator, locks):
    """`group` is the opcode for bytes."""
    def for_place(place, lock):
        def make(size):
            regs, shape = registers(), rnd.choice(["full", "short"] + ["accumulator"] * (place is in_register))
            opcode, value, imm = constant(size, group, shape)
            if shape == "accumulator":
                a = Reg(0, size)
                code = sized(size) + b"\x48" * (size == 64) + bytes([accumulator + (size > 8)]) + imm
            else:
                a = place(regs, size)
                code = encode(size, opcode, a, digit, imm, lock)
            a.put(regs, partner(size, value % (1 << size)))
            return code, "lock " * lock + f"{mnemonic} {a}, {value:#x}", regs
        return make
    for name, place, lock in places(locks):
        form(f"{mnemonic}_{name}i" + "_lock" * lock, for_place(place, lock))


def one_operand(mnemonic, group, digit, locks):
    def for_place(place, lock):
        def make(size):
            regs = registers()
            Reg(0, size).put(regs, number(size))  # for MUL and IMUL
            a = place(regs, size)
            code = encode(size, bytes([group + (size > 8)]), a, digit, lock=lock)
            return code, "lock " * lock + f"{mnemonic} {a}", regs
        return make
    for name, place, lock in places(locks):
        form(f"{mnemonic}_{name}" + "_lock" * lock, for_place(place, lock))


def shift(mnemonic, digit):
    def count(size):
        return rnd.choice([0, 1, 2, size - 1, size, size + 1, 31, 32, 63, 64, 255, rnd.getrandbits(8)]) % 256

    def for_place(place):
        def by_one(size):
            regs = registers()
            a = place(regs, size)
            return encode(size, bytes([0xD0 + (size > 8)]), a, digit), f"{mnemonic} {a}, 1", regs

        def by_constant(size):
            regs, n = registers(), count(size)
            a = place(regs, size)
            return encode(size, bytes([0xC0 + (size > 8)]), a, digit, bytes([n])), f"{mnemonic} {a}, {n}", regs

        def by_cl(size):
            regs, n = registers(), count(size)
            Reg(1, 8).put(regs, n)
            a = place(regs, size)
            if isinstance(a, Reg):  # it may be CL; an address with RCX has to keep it
                Reg(1, 8).put(regs, n)
            return encode(size, bytes([0xD2 + (size > 8)]), a, digit), f"{mnemonic} {a}, cl", regs
        return ("1", by_one), ("i", by_constant), ("cl", by_cl)
    for before, place in ("", in_register), ("m", in_memory):
        for name, make in for_place(place):
            form(f"{mnemonic}_{before}{name}", make)


for digit, mnemonic in enumerate("add or adc sbb and sub xor cmp".split()):
    base, locks = digit << 3, mnemonic != "cmp"
    two_registers(mnemonic, base)
    register_and_memory(mnemonic, lambda size, base=base: bytes([base + (size > 8)]), "m")
    register_and_memory(mnemonic, lambda size, base=base: bytes([base + 2 + (size > 8)]), "r")
    if locks:
        register_and_memory(mnemonic, lambda size, base=base: bytes([base + (size > 8)]), "m", lock=True)
    with_constant(mnemonic, 0x80, digit, base | 4, locks)
two_registers("test", 0x84, swapped=False)
register_and_memory("test", lambda size: bytes([0x84 + (size > 8)]), "m")
with_constant("test", 0xF6, 0, 0xA8, locks=False)
for mnemonic, group, digit in [("inc", 0xFE, 0), ("dec", 0xFE, 1), ("not", 0xF6, 2), ("neg", 0xF6, 3)]:
    one_operand(mnemonic, group, digit, locks=True)
for digit, mnemonic in [(0, "rol"), (1, "ror"), (2, "rcl"), (3, "rcr"), (4, "shl"), (5, "shr"), (7, "sar")]:
    shift(mnemonic, digit)
one_operand("mul", 0xF6, 4, locks=False)
one_operand("imul", 0xF6, 5, locks=False)


def divide(mnemonic, digit, signed):
    """The quotient is any that fits or one around the limits, so that some cases fault by one. A divisor that
    shares a register with the dividend, itself or by its address, leaves both as they come."""
    def dividend(size, divisor):
        top = 1 << size
        low, high = (-top // 2, top // 2) if signed else (0, top)
        if signed:
            divisor -= (divisor >> size - 1) << size
        quotient = rnd.choice([low + number(size), low + number(size), number(size - 1), low, high - 1, high,
                               low - signed])
        rest = rnd.choice([0, abs(divisor) - 1, rnd.randrange(abs(divisor))])
        negative = quotient * divisor < 0 or signed and not quotient and rnd.random() < .5
        return quotient * divisor + (-rest if negative else rest)

    def for_place(place):
        def make(size):
            regs = registers()
            a = place(regs, size)
            divisor = a.get(regs)
            used = {a.number} if isinstance(a, Reg) else {a.base, a.index}
            if divisor and not used & ({0} if size == 8 else {0, 2}):
                value = dividend(size, divisor)
                Reg(0, size).put(regs, value)
                (Reg(0, 8, high=True) if size == 8 else Reg(2, size)).put(regs, value >> size)
            return encode(size, bytes([0xF6 + (size > 8)]), a, digit), f"{mnemonic} {a}", regs
        return make
    form(mnemonic + "_r", for_place(in_register))
    form(mnemonic + "_m", for_place(in_memory))


divide("div", 6, signed=False)
divide("idiv", 7, signed=True)


def imul_rr(size):
    size = max(size, 16)
    regs, (a, b) = registers(), pick(size, 2)
    a.put(regs, number(size))
    b.put(regs, number(size))
    return encode(size, b"\x0F\xAF", b, a), f"imul {a}, {b}", regs


def imul_with_constant(place):
    def make(size):
        size = max(size, 16)
        regs, (a,) = registers(), pick(size, 1)
        b = place(regs, size)
        wide = rnd.choice([8, min(size, 32)])
        value = number(wide)
        value -= (value >> wide - 1) << wide
        code = encode(size, b"\x6B" if wide == 8 else b"\x69", b, a, little(value, wide))
        return code, f"imul {a}, {b}, {value:#x}", regs
    return make


form("imul_rr", imul_rr)
register_and_memory("imul", lambda size: b"\x0F\xAF", "r", least=16)
form("imul_rri", imul_with_constant(in_register))
form("imul_rmi", imul_with_constant(in_memory))


ALONE = list(MAKERS)  # what goes on with the next instruction


def landing(length, bits):
    """An address to jump to with an offset of `bits` bits from the end of an instruction of `length` bytes, or with 64
    any. It is the next instruction, or far enough from this one for the code that cpu.c puts at both. With 16 RIP is cut
    to that, which only 32- and 16-bit code can do."""
    next_one = now.code + length
    if bits == 8:
        return next_one + rnd.choice([0, 127, -128, rnd.randint(PAD, 127), rnd.randint(-128, -length - PAD)])
    start, size = rnd.choice([now.around, now.around, now.far_page] + [HIGH_PAGE] * (bits == 64))
    if bits == 16:
        start, size = now.around[0], 0x10000 - now.around[0]
    while True:
        at = rnd.choice([next_one, next_one + 127, next_one + 128, next_one - 128, next_one - 129,
                         start, start + size - PAD, start + rnd.randrange(size - PAD + 1)])
        if at == next_one or not now.code - PAD < at < next_one + PAD:
            return at


CONDITIONS = "o no b ae e ne be a s ns p np l ge le g".split()


def relative(prefix, opcode, bits):
    """A jump by an offset of one byte, or if `bits` is not 8 of as many as an operand has: its bytes and where it lands."""
    if now.bits < 64:
        size = rnd.choice([16, 32])
        prefix, bits = sized(size) + prefix, 8 if bits == 8 else size
    length = len(prefix + opcode) + bits // 8
    land = landing(length, bits)
    return prefix + opcode + little(land - now.code - length, bits), land


def conditional_jump(bits):
    def make(size):
        n = rnd.randrange(16)
        code, land = relative(b"", bytes([0x70 + n]) if bits == 8 else bytes([0x0F, 0x80 + n]), bits)
        return code, f"j{CONDITIONS[n]} {land:#x}", registers(), land
    return make


def counting_jump(mnemonic, opcode):
    """LOOP and JRCXZ, on RCX or with the prefix 0x67 on ECX. In 32-bit code that is ECX or CX, and in 16-bit code CX or
    ECX. F2 and F3 mean nothing on Intel; AMD's LOOPE and LOOPNE obey them."""
    def make(size):
        regs = registers()
        narrow = rnd.random() < .5
        counter = Reg(1, (now.bits, {64: 32, 32: 16, 16: 32}[now.bits])[narrow])
        half = max(now.bits, 32) // 2
        regs[1] = rnd.choice([0, 1, 2, number(2 * half), rnd.getrandbits(half) << half | rnd.randrange(3)])
        rep = rnd.choice([b"", b"", b"\xF2", b"\xF3"])
        code, land = relative(b"\x67" * narrow + rep, bytes([opcode]), 8)
        name = {b"": "", b"\xF2": "repne ", b"\xF3": "rep "}[rep] + mnemonic
        return code, f"{name} {land:#x}, {counter}", regs, land
    return make


def with_stack(regs, below, above):
    """Points RSP into the window, with that many bytes of it below and above. Where the byte is that it points to. 16-bit
    code has its stack at SP, and the upper half of ESP does not count."""
    at = rnd.randint(below, 8 * WORDS - above)
    regs[4] = now.window + at + ((rnd.getrandbits(16) << 16) if now.bits == 16 else 0)
    return at


def direct_jump(mnemonic, opcode, bits):
    def make(size):
        regs = registers()
        if mnemonic == "call":
            with_stack(regs, 8, 0)
        code, land = relative(b"", opcode, bits)
        return code, f"{mnemonic} {land:#x}", regs, land
    return make


def indirect_jump(mnemonic, digit, place):
    def make(size):
        regs = registers()
        if mnemonic == "call":
            with_stack(regs, 8, 0)
        size = 64 if now.bits == 64 else rnd.choice([16, 32])
        a = place(regs, size)
        code = encode(rnd.choice([32, 64]) if size == 64 else size, b"\xFF", a, digit)  # REX.W changes nothing
        land = landing(len(code), size)
        a.put(regs, land)
        return code, f"{mnemonic} {a}", regs, land
    return make


def ret(with_count):
    def make(size):
        regs = registers()
        at = with_stack(regs, 0, 8)
        size = 64 if now.bits == 64 else rnd.choice([16, 32])
        count = number(16) if with_count else 0
        code = sized(size) + (b"\xC2" + little(count, 16) if with_count else b"\xC3")
        land = landing(len(code), size)
        fill(regs, at, size, land)
        return code, f"ret {count:#x}" if with_count else "ret", regs, land
    return make


form("jcc_short", conditional_jump(8))
form("jcc_near", conditional_jump(32))
for opcode, mnemonic in enumerate(["loopne", "loope", "loop", "jrcxz"], 0xE0):
    form(mnemonic, counting_jump(mnemonic, opcode))
form("jmp_short", direct_jump("jmp", b"\xEB", 8))
form("jmp_near", direct_jump("jmp", b"\xE9", 32))
form("call", direct_jump("call", b"\xE8", 32))
for digit, mnemonic in (4, "jmp"), (2, "call"):
    form(mnemonic + "_r", indirect_jump(mnemonic, digit, in_register))
    form(mnemonic + "_m", indirect_jump(mnemonic, digit, in_memory))
form("ret", ret(False))
form("ret_i", ret(True))


class Row:
    """Instructions one after the other. They share a state, which is the one before the first. No instruction writes
    the two registers that every address in memory is made from, so each address is known although nothing here
    computes what the instructions do."""

    def __init__(self, kept=()):
        """`kept`: more registers that only `add` may name."""
        self.code, self.texts, self.starts, self.regs = b"", [], [], registers()
        # These need no REX prefix, and no instruction implies them. 16-bit addresses have only some pairs.
        self.base, self.index = rnd.sample([5, 6, 7], 2) if now.bits == 64 else (5, rnd.choice([6, 7]))
        self.regs[self.base] = now.window + rnd.randint(-200, 200)
        self.regs[self.index] = rnd.randrange(32)
        self.kept = {self.base, self.index, *kept}

    def start(self):
        return now.code + len(self.code)

    def add(self, code, text):
        """Adds one instruction."""
        self.starts.append(len(self.code))
        self.code += code
        self.texts.append(text)

    def some(self, count, forms):
        """Adds `count` instructions of these forms, some behind a jump that may skip them."""
        while count:
            skipped = rnd.randint(1, count) if rnd.random() < .3 else 0
            if skipped:
                n = rnd.randrange(16)
                over = self.jump(bytes([0x70 + n]), f"j{CONDITIONS[n]}", 8)
                self.straight(skipped, forms)
                self.land(over)
            else:
                self.straight(1, forms)
            count -= skipped or 1

    def straight(self, count, forms):
        for _ in range(count):
            code, text, _ = MAKERS[rnd.choice(forms)](rnd.choice(now.sizes))
            self.add(code, text)

    def jump(self, opcode, mnemonic, bits):
        """Adds a jump to a place further on, which `land` gives."""
        self.add(opcode + bytes(bits // 8), mnemonic)
        return len(self.code), len(self.texts) - 1, bits

    def land(self, jump):
        """What is added next is where `jump` goes."""
        end, line, bits = jump
        self.code = self.code[:end - bits // 8] + little(len(self.code) - end, bits) + self.code[end:]
        self.texts[line] += f" {self.start():#x}"


# Without a division, since a flag that is undefined may decide whether that faults, by the registers or by a jump.
PLAIN = [n for n in ALONE if not n.startswith(("div", "idiv"))]
# What takes no flag as an operand, so that a division after it either faults or does not.
KNOWN = [n for n in ALONE if not n.startswith(("adc", "sbb", "rcl", "rcr"))]
DIVIDE = ["div_r", "div_m", "idiv_r", "idiv_m"]


def rows(name, fill_row, **kept):
    """A form of several instructions. `fill_row` adds them."""
    def make(size):
        global row
        row = Row(**kept)
        try:
            fill_row(row)
            return row.code, "; ".join(row.texts), row.regs, 0, row.starts
        finally:
            row = None
    form(name, make)


def with_division(r):
    r.straight(rnd.randint(1, 3), KNOWN)
    r.straight(1, DIVIDE)
    r.straight(rnd.randint(1, 2), KNOWN)


def with_loop(r):
    """A body that runs up to four times, by LOOP and the like or by DEC and JNZ."""
    r.regs[1] = rnd.randint(1, 4)
    top = r.start()
    r.some(rnd.randint(1, 3), [n for n in PLAIN if not n.endswith("cl")])
    *counts, (code, text) = rnd.choice([[(b"\xE0", "loopne")], [(b"\xE1", "loope")], [(b"\xE2", "loop")], [(b"\xE2", "loop")],
                                        [(b"\x48\xFF\xC9", "dec rcx") if now.bits == 64 else (b"\x49", f"dec {Reg(1, now.near)}"),
                                         (b"\x75", "jne")],
                                        [(b"\xFF\xC9", f"dec {Reg(1, now.near)}"), (b"\x75", "jne")]])
    for one in counts:
        r.add(*one)
    r.add(code + little(top - r.start() - len(code) - 1, 8), f"{text} {top:#x}")


def with_call(r):
    """A call of code further on, which returns. That code only uses registers, or it could change its return address."""
    with_stack(r.regs, 8, 0)
    r.some(rnd.randint(0, 2), PLAIN)
    call = r.jump(b"\xE8", "call", now.near)
    r.some(rnd.randint(0, 2), PLAIN)
    end = r.jump(b"\xEB", "jmp", 8)
    r.land(call)
    r.some(rnd.randint(1, 2), [n for n in PLAIN if "m" not in n.split("_", 1)[1]])
    count = rnd.choice([0, number(16)])
    r.add(b"\xC2" + little(count, 16) if count else b"\xC3", f"ret {count:#x}" if count else "ret")
    r.land(end)


# What 64-bit code has not, where some of these opcodes mean something else.
OLD = (32, 16)


def one_byte(opcode, mnemonic, constants=None):
    """An instruction on AL and AH, with a constant or without. The digits in AL and AH are often close to 9."""
    def make(size):
        regs = registers()
        digits = [0, 5, 6, 8, 9, 10, 15]
        regs[0] = rnd.choice([regs[0], regs[0] >> 16 << 16 | sum(rnd.choice(digits) << 4 * n for n in range(4))])
        imm = bytes([rnd.choice([*constants, rnd.getrandbits(8)])]) if constants else b""
        return bytes([opcode]) + imm, mnemonic + (f" {imm[0]:#x}" if imm else ""), regs
    return make


def in_opcode(mnemonic, first):
    """INC or DEC with the register in the opcode."""
    def make(size):
        size = max(size, 16)
        regs = registers()
        a = in_register(regs, size)
        return sized(size) + bytes([first + a.number]), f"{mnemonic} {a}", regs
    return make


def second_group(mnemonic, digit, place):
    """The opcode 0x82, which does the same as 0x80."""
    def make(size):
        regs, value = registers(), number(8)
        a = place(regs, 8)
        a.put(regs, partner(8, value))
        return encode(8, b"\x82", a, digit, bytes([value])), f"{mnemonic} {a}, {value:#x}", regs
    return make


def push_segment(size):
    regs, size = registers(), max(size, 16)
    with_stack(regs, 8, 0)
    opcode, name = rnd.choice([(0x06, "es"), (0x0E, "cs"), (0x16, "ss"), (0x1E, "ds")])
    return sized(size) + bytes([opcode]), f"push {name}, {size}-bit", regs


def all_registers(mnemonic, opcode, below, above):
    def make(size):
        regs, size = registers(), max(size, 16)
        with_stack(regs, below, above)
        return sized(size) + bytes([opcode]), f"{mnemonic}, {size}-bit", regs
    return make


def bound(size):
    """BOUND raises #BR if the register is not within the two limits in memory. It often is at one of them, or next to it."""
    regs, size = registers(), max(size, 16)
    a = in_register(regs, size)
    m = Mem(regs, 2 * size)
    x = a.get(regs)
    low, high = (rnd.choice([number(size), x, x + side, x - side, (x + side * rnd.getrandbits(size // 2))]) for side in (-1, 1))
    m.put(regs, high % (1 << size) << size | low % (1 << size))
    return encode(size, b"\x62", m, a), f"bound {a}, {m}", regs


def arpl(place):
    def make(size):
        regs, (a,) = registers(), pick(16, 1)
        a.put(regs, number(16))
        b = place(regs, 16)
        return encode(rnd.choice([16, 32]), b"\x63", b, a), f"arpl {b}, {a}", regs
    return make


for opcode, mnemonic in [(0x27, "daa"), (0x2F, "das"), (0x37, "aaa"), (0x3F, "aas"), (0xD6, "salc"), (0x9E, "sahf"), (0x9F, "lahf")]:
    form(mnemonic, one_byte(opcode, mnemonic), OLD)
form("aam", one_byte(0xD4, "aam", [10, 10, 0, 16]), OLD)  # by 0 it raises #DE
form("aad", one_byte(0xD5, "aad", [10, 10, 0, 16]), OLD)
form("inc_short", in_opcode("inc", 0x40), OLD)
form("dec_short", in_opcode("dec", 0x48), OLD)
for digit, mnemonic in enumerate("add or adc sbb and sub xor cmp".split()):
    form(mnemonic + "_ri82", second_group(mnemonic, digit, in_register), OLD)
    form(mnemonic + "_mi82", second_group(mnemonic, digit, in_memory), OLD)
form("push_seg", push_segment, OLD)
form("pusha", all_registers("pusha", 0x60, 32, 0), OLD)
form("popa", all_registers("popa", 0x61, 0, 32), OLD)
form("bound", bound, OLD)
form("arpl_rr", arpl(in_register), OLD)
form("arpl_mr", arpl(in_memory), OLD)
form("into", one_byte(0xCE, "into"), OLD, known=STATUS & ~FLAGS["OF"])  # with OF it goes to the system's handler

rows("row", lambda r: r.some(rnd.randint(2, 6), PLAIN))
rows("row_div", with_division)
rows("row_loop", with_loop, kept=[1])
rows("row_call", with_call)


class Encoding:
    """One way to write a vector instruction, as `x86-oracle encodings` prints it."""

    def __init__(self, line):
        rule, first, count, self.kind, self.prefix, self.w, long, digit, modrm, self.place, step, element = line.split()
        self.bits = now.bits  # of the code
        self.rule, self.first, self.count, self.long = int(rule), int(first, 16), int(count), int(long)
        self.digit = None if digit == "-" else int(digit)
        self.modrm = None if modrm == "-" else int(modrm, 16)
        self.step, self.element = int(step), None if element == "-" else int(element)
        # Each lane has an address of its own. With VEX a vector register says which lanes, and with EVEX a mask.
        self.gathers = self.kind in ("vex", "evex") and self.first in (*range(0xF3890, 0xF3894), *SCATTERS)
        self.escape = {0xF: b"\x0F", 0xF38: b"\x0F\x38", 0xF3A: b"\x0F\x3A"}.get(self.first >> 8)

    def form(self):
        name = self.kind + "_" + (self.escape.hex() if self.escape else f"map{self.first >> 8}")
        return name if self.bits == 64 else f"{name}_{self.bits}"

    def __str__(self):
        written = {"mmx": "MMX", "sse": "SSE"}.get(self.kind) or f"{'EVEX' if self.kind == 'evex' else 'VEX'}.{128 << self.long}"
        parts = [f"{self.first:X}", written, self.prefix.upper()]
        parts += [f"{self.bits}-bit code"] * (self.bits < 64)
        parts += [f"W{self.w}"] * (self.w != "-") + [f"/{self.digit}"] * (self.digit is not None)
        return " ".join(parts + [{"r": "register", "m": "memory", "-": ""}[self.place]]).strip()


# MASKMOVQ and MASKMOVDQU: no operand names their memory, which is at RDI.
AT_RDI = 0xFF7
# Estimates of 1 / x and 1 / sqrt(x), for which the manual only bounds the error. The model gets the processor's result.
ESTIMATES = (0xF52, 0xF53, 0xF384C, 0xF384D, 0xF384E, 0xF384F, 0x64C, 0x64D, 0x64E, 0x64F)
SCATTERS = range(0xF38A0, 0xF38A4)
# These read a general register. With EVEX some of AMD's processors may misread RSP (erratum 1513), so it is none there.
FROM_GENERAL = (0xF2A, 0xF6E, 0xF7B, 0xFC4, 0xF387A, 0xF387B, 0xF387C, 0xF3A20, 0xF3A22, 0x52A, 0x56E, 0x57B)
# What may have no cases, by the reason. Intel's manual lets a scalar instruction with VEX.L set do anything, and AMD's has
# VPERMQ and VPERMPD only with W set, so the model does not decode these. AMD's also lets a processor refuse VPEXTRD and
# VPINSRD with W set in 32- and 16-bit code.
SCALAR = (0xF10, 0xF11, 0xF2A, 0xF2C, 0xF2D, 0xF51, 0xF58, 0xF59, 0xF5A, 0xF5C, 0xF5D, 0xF5E, 0xF5F, 0xFC2)
NO_CASES = {
    "the model does not decode it": lambda e: e.kind == "vex" and e.long and (
        e.first in SCALAR and e.prefix in ("F3", "F2") or e.first in (0xF2E, 0xF2F) or e.first in (0xF3A00, 0xF3A01) and e.w == "0")
        or e.kind == "vex" and e.bits < 64 and e.first in (0xF3A16, 0xF3A22) and e.w == "1",
    "it asks for more than registers and memory": lambda e: e.first in (0x7F6, 0x7F8)}  # other registers of the system
# PCMPESTRM and PCMPESTRI with VEX: AMD's processors may take the lengths from 32 bits although W is set.
LENGTH_OPEN = (0xF3A60, 0xF3A61)
NO_AVX512 = "no masks or 512-bit registers are compared, since the processor has no AVX-512 or the system does not enable it"
# As in Main.lean. A candidate without an answer for any other reason than the first two is a difference.
OUTSIDE = "it reaches memory outside the window"
OTHER_STATE, MORE_OPEN = "it asks for more than registers and memory", "one instruction leaves more open than flags"
VECTOR_FORMS = ["mmx_0f", "mmx_0f38", "mmx_0f3a", "sse_0f", "sse_0f38", "sse_0f3a", "mask_0f", "mask_0f3a",
                "vex_0f", "vex_0f38", "vex_0f3a", "vex_map5", "vex_map6", "vex_map7",
                "evex_0f", "evex_0f38", "evex_0f3a", "evex_map5", "evex_map6"]
VECTOR_FORMS += [name + size for size in ("_32", "_16") for name in VECTOR_FORMS]


def float_number(size):
    """A floating-point number of 16, 32 or 64 bits: a special one, one near 1, or any."""
    fraction = {16: 10, 32: 23, 64: 52}[size]
    ones, one = (1 << size - 1 - fraction) - 1, (1 << size - 2 - fraction) - 1  # the exponents of infinity and of 1
    exponent, low = rnd.choice([(0, 0), (0, 1), (0, (1 << fraction) - 1), (1, 0), (ones - 1, (1 << fraction) - 1), (ones, 0),
                                (ones, 1 << fraction - 1), (ones, 1), (one, 0), (one, 1 << fraction - 1),
                                (one + rnd.randint(-3, 3), rnd.getrandbits(fraction)),
                                (one + rnd.randint(0, min(66, one)), rnd.getrandbits(fraction)),
                                (rnd.randrange(ones), rnd.getrandbits(fraction))])
    return rnd.getrandbits(1) << size - 1 | exponent << fraction | low


def names(count):
    """The names of the numbers after the flags in the state of a case that has `count` numbers of vectors."""
    return NAMES + VECTOR_NAMES[count]


def vector(bits):
    """That many bits, in lanes of one size."""
    size = rnd.choice([8, 16, 32, 32, 64, 64])
    make = number if size == 8 or rnd.random() < .4 else float_number
    return sum(make(size) << at for at in range(0, bits, size))


def control():
    """MXCSR: as a program starts with it, or with any rounding, flags that are set, and some exceptions unmasked. Its bit
    17 stays 0, since only AMD has it."""
    if rnd.random() < .4:
        return 0x1F80
    masks = sum(1 << 7 + n for n in range(6) if rnd.random() < .9)
    return masks | rnd.randrange(4) << 13 | (rnd.random() < .2) << 6 | (rnd.random() < .2) << 15 | rnd.getrandbits(6)


def x87_state():
    """The x87 state that an MMX instruction finds, and whether an exception waits there, for which it raises #MF. The top
    of the stack, the registers in use, the rounding and the precision are any, since MMX has to set or to keep them."""
    masked, raised = 0x3F, rnd.getrandbits(6) if rnd.random() < .5 else 0
    if rnd.random() < .1:
        masked = rnd.getrandbits(6)
    waits = raised & ~masked & 0x3F != 0
    conditions = rnd.getrandbits(3) << 8 | rnd.getrandbits(1) << 14
    status = raised | rnd.getrandbits(1) << 6 | waits * 0x8080 | conditions | rnd.randrange(8) << 11
    control = masked | 0x40 | rnd.choice([0, 2, 3]) << 8 | rnd.randrange(4) << 10 | rnd.getrandbits(1) << 12
    in_use = rnd.choice([0, 0xFF, rnd.getrandbits(8)])
    return [control << 32 | in_use << 16 | status] + [rnd.getrandbits(16) << 64 | vector(64) for _ in range(8)], waits


def registers_of(e):
    """How many vector registers an instruction can name."""
    return 8 if e.bits < 64 else 32 if e.kind == "evex" else 16


def gathered(e, regs, vectors, w, mask, apart):
    """ModRM without the register field and SIB for a gather or scatter, the numbers of the base and the index, and whether
    each lane has an address in the window. With VEX it has unless the index register is also `mask`, which picks lanes by
    their highest bits. `apart`: no two lanes overlap."""
    base, shift = rnd.choice([n for n in now.numbers if n & 7 != 5]), rnd.randrange(4)
    index, bits = rnd.randrange(registers_of(e)), 128 << e.long if e.kind == "evex" else 256
    size, wide = 64 if e.first & 1 else 32, 64 if w else 32  # of an index and of a lane
    at = rnd.randint(0, 8 * WORDS - wide // 8)
    lanes = [rnd.randint(-(at >> shift), 8 * WORDS - wide // 8 - at >> shift) % (1 << size) for _ in range(bits // size)]
    if apart:
        used, shift = bits // max(size, wide), min(shift, 2)
        places = rnd.sample(range(8 * WORDS // (wide // 8)), used)
        at = rnd.randrange(8 * WORDS // (wide // 8)) * wide // 8
        lanes[:used] = [(place * wide // 8 - at >> shift) % (1 << size) for place in places]
        at += rnd.randint(0, 8 * WORDS - (max(places) + 1) * wide // 8)
    regs[base] = now.window + at
    picked = [rnd.getrandbits(1) << wide - 1 | rnd.getrandbits(wide - 1) for _ in range(256 // wide)]
    for n, values, lane in [(index, lanes, size)] + [(mask, picked, wide)] * (e.kind == "vex"):
        vectors[1 + n] = vectors[1 + n] >> bits << bits | sum(v << lane * i for i, v in enumerate(values))
    return bytes([4, shift << 6 | (index & 7) << 3 | base & 7]), base, index, e.kind == "evex" or index != mask


def ignored(start):
    """VEX or EVEX with one of the bits changed that 32- and 16-bit code has no use for: B, the highest of vvvv, or with
    EVEX R'."""
    at, bit = rnd.choice({0xC4: [(1, 5), (2, 6)], 0x62: [(1, 5), (1, 4), (2, 6)]}.get(start[0], [(0, None)]))
    return start if bit is None else start[:at] + bytes([start[at] ^ 1 << bit]) + start[at + 1:]


def candidate(e, count, amd=False):
    """A case with `count` numbers of vectors for the encoding `e`, perhaps one that is no instruction or reaches other
    memory, and whether it is known to stay in the window: a whole vector would fit there, whatever the operand is. AMD's
    manual lets a scatter store lanes that overlap in any order, so with `amd` none do. The code ends with four bytes that
    may be too many, since only the model knows here whether the instruction has a constant, or two as EXTRQ does. A case for
    MMX has the x87 state in place of what AVX-512 has."""
    if e.kind == "mmx":
        count = WITH_MMX
    wide = count == AVX512
    regs, size = registers(), 512 if wide else 256
    vectors = [control()] + [rnd.getrandbits(size) for _ in range(32 if wide else 16)]
    if e.kind == "mmx":
        x87, waits = x87_state()
        vectors += x87
        if waits:
            vectors[0] = 0x1F80  # Windows does not say whether an exception is from x87 or SSE
    vectors += [number(64) for _ in range(count - len(vectors))]
    opcode = bytes([(e.first + rnd.randrange(e.count)) & 0xFF])
    evex, some = e.kind == "evex", registers_of(e)
    in_memory = not e.gathers and e.modrm is None and (e.place == "m" or e.place == "-" and rnd.random() < .5)
    plain = rnd.random() < .2  # an operand less, and nothing else that some encodings refuse
    third = 0 if plain and not e.gathers else rnd.choice([0, rnd.randrange(some)])  # vvvv; two operands need 0
    w = rnd.getrandbits(1) if e.w == "-" else int(e.w)
    # EVEX has a mask, and zeroes the other lanes or keeps them. Its bit b is a broadcast or, on registers, a rounding mode in
    # place of the length, which is then 512 bits or that of a scalar.
    mask = rnd.randrange(8) if e.gathers or not plain and rnd.random() < .7 else 0
    zero, special, length = mask and rnd.random() < .4, not plain and rnd.random() < .35, e.long
    if in_memory:
        special = special and e.element is not None
    elif special and evex:
        length = rnd.randrange(4)
    upper = 0  # the highest bit of a register number in the place of ModRM.rm, or of an index
    if e.gathers:
        address, base, index, inside = gathered(e, regs, vectors, w, third, amd and e.first in SCATTERS)
        extended, upper = (index >> 3 & 1) << 1 | base >> 3, index >> 4
        third = 0 if evex else third
    elif in_memory:
        step = e.element if special else e.step
        rm = Mem(regs, 8 * step if evex else rnd.choice([8, 32, 64, 128, 256, 256, 256]), step=step)
        while rm.kind == "rip" and now.bits == 64:  # that counts from the end of the instruction, which is not known yet
            rm = Mem(regs, rm.size, step=step)
        inside, extended = rm.at + (16 << e.long) <= 8 * WORDS, rm.rex()
        if rnd.random() < .7:
            fill(regs, 0, 64 * WORDS, vector(64 * WORDS))
    else:
        inside, number_of_rm = True, rnd.randrange(some) if e.modrm is None else e.modrm & 7
        if amd and evex and e.first in FROM_GENERAL and number_of_rm & 15 == 4:
            number_of_rm += 1
        extended = (number_of_rm >> 4) << 1 | number_of_rm >> 3 & 1
        if e.first == AT_RDI:
            regs[NAMES.index("rdi")] = now.window + rnd.randint(0, 8 * WORDS - 16)
    reg = rnd.randrange(some) if e.digit is None else e.digit
    if e.modrm is not None:
        reg = e.modrm >> 3 & 7
    # The operands have lanes near an edge, and register 0, which some instructions take without a field for it. Those of
    # a gather are made already, but for the vector that it changes. The others hold any bits, which is much faster.
    for n in {reg} if e.gathers else {0, reg, third} if in_memory else {0, reg, third, number_of_rm}:
        if not e.gathers or n not in (index, third):
            vectors[1 + n] = vector(size)
    prefix = ["np", "66", "F3", "F2"].index(e.prefix)
    if e.kind in ("mmx", "sse"):
        rex = w << 3 | reg >> 3 << 2 | extended
        start = {"66": b"\x66", "F3": b"\xF3", "F2": b"\xF2"}.get(e.prefix, b"")
        start += (bytes([0x40 | rex]) if now.bits == 64 and (rex or rnd.random() < .1) else b"") + e.escape
    else:
        number_of_map = {b"\x0F": 1, b"\x0F\x38": 2, b"\x0F\x3A": 3}.get(e.escape, e.first >> 8)
        high, low = (reg >> 3 & 1 ^ 1) << 7 | (extended ^ 3) << 5, (third & 15 ^ 15) << 3 | prefix
        if evex:
            start = bytes([0x62, high | (reg >> 4 ^ 1) << 4 | number_of_map, w << 7 | low | 4,
                           bool(zero) << 7 | length << 5 | special << 4 | ((upper | third >> 4) ^ 1) << 3 | mask])
        elif e.escape == b"\x0F" and not w and not extended and rnd.random() < .5:
            start = bytes([0xC5, high & 0x80 | low | e.long << 2])
        else:
            start = bytes([0xC4, high | number_of_map, w << 7 | low | e.long << 2])
        if now.bits < 64 and rnd.random() < .3:  # these are more bits of register numbers, but there are no more registers
            start = ignored(start)
    # A gather needs an SIB byte, which 16-bit addresses have not.
    start = b"\x67" * (in_memory and rm.narrow or e.gathers and now.bits == 16) + start + opcode
    if e.gathers:
        code = start + bytes([address[0] | (reg & 7) << 3, address[1]])
    elif in_memory:
        code = start + rm.modrm(reg, 0)
    else:
        code = start + bytes([0xC0 | (reg & 7) << 3 | number_of_rm & 7 if e.modrm is None else e.modrm])
    # A register 4 may be RSP, which cpu.c only leaves alone if it is not 0.
    if 4 in (reg & 15, third & 15) or not in_memory and not e.gathers and number_of_rm & 15 == 4:
        regs[4] = number(max(now.bits, 32)) or 1
    other = f"gather, index {index}" if e.gathers else rm if in_memory else number_of_rm
    text = f"{e}, opcode {opcode.hex()}, reg {reg}, rm {other}, vvvv {third}, W{w}"
    if evex:
        text += f", mask {mask}" + ", zeroing" * bool(zero) + f", b, L'L {length}" * special
    code += bytes(rnd.getrandbits(rnd.choice([2, 3, 5, 8])) for _ in range(4))
    case = Case(e.form(), code, text, regs, flags(), vectors=vectors)
    if e.first in ESTIMATES:
        case.estimate = reg
    return case, inside


def vector_cases(oracle, name, cpuid, form, count, seed, vectors):
    """`cases_of`, for code of the size that the form is for."""
    global now
    now = SETTINGS[size_of(form)]
    try:
        return cases_of(oracle, name, cpuid, form, count, seed, vectors)
    finally:
        now = SETTINGS[64]


def cases_of(oracle, name, cpuid, form, count, seed, vectors):
    """`count` cases, with `vectors` numbers of vectors, for each encoding of this form that the processor has. The model
    says which candidates are instructions that stay in registers and the window; no others can run. The cases, and for
    each encoding with fewer than `count` how many it has and why candidates were left out."""
    r = run([oracle, "encodings", name, cpuid] + ["short"] * (now.bits < 64), [])
    if r.returncode:
        raise HarnessError(f"the model does not list its encodings: status {r.returncode}\n{r.stderr[-500:]}")
    every = [Encoding(line) for line in r.stdout.splitlines()]
    if unknown := {e.form() for e in every} - set(VECTOR_FORMS):
        raise HarnessError(f"no form has the encodings of {', '.join(sorted(unknown))}")
    left = [e for e in every
            if e.form() == form and (e.kind not in ("mask", "evex") or vectors == AVX512)]
    missing = []
    rnd.seed(f"{seed}/vectors/{form}")
    got, why = {e: [] for e in left}, {e: {} for e in left}  # the reasons, the last one last
    for turn in range(40):
        tried = [(e, *candidate(e, vectors, name == "amd")) for e in left for _ in range(2 * (count - len(got[e])) + 4)]
        if not tried:
            break
        lengths = run([oracle, "length", name, cpuid], [], "".join(c.size() + c.code.hex() + "\n" for _, c, _ in tried)).stdout.split()
        if len(lengths) != len(tried):
            raise HarnessError(f"the model gave {len(lengths)} lengths for {len(tried)} candidates")
        for (_, c, _), length in zip(tried, lengths, strict=True):
            c.code = c.code[:int(length)]
        for e, c, _ in tried:
            if not c.code:
                why[e]["the model does not decode it"] = True
        tried = [x for x in tried if x[1].code]
        for (e, c, inside), m in zip(tried, on_model(oracle, name, cpuid, [c for _, c, _ in tried]), strict=True):
            if isinstance(m, str):
                if (m == OUTSIDE and not inside or m == OTHER_STATE
                        or m == MORE_OPEN and e.kind == "vex" and e.first in LENGTH_OPEN):
                    why[e][m] = True
                elif len(got[e]) < count:
                    got[e].append(c)  # the model is wrong, which the comparison then shows
            elif c.regs[4] and m[0] != "none":
                why[e]["it faults with a stack pointer of its own"] = True
            elif m[3][0][0] != e.rule:
                why[e]["another rule decodes it"] = True
            elif len(got[e]) < count:
                got[e].append(c)
        # Where even 12 turns gave no case there are none, as a rule.
        left = [e for e in left if len(got[e]) < count and (got[e] or turn < 12)]
    missing += [(e, len(cases), ", or ".join(why[e])) for e, cases in got.items() if len(cases) < count]
    return [c for cases in got.values() for c in cases], missing


def build(cc, folder):
    out = os.path.join(folder, "cpu.exe")
    # Without that option a compiler may ask for a shadow stack, on which the cases with CALL and RET would fault.
    command = shlex.split(cc) + ["-O1", "-fcf-protection=none", "-o", out, os.path.join(HERE, "cpu.c")]
    try:
        r = subprocess.run(command, capture_output=True, text=True)
    except OSError as e:
        raise HarnessError(f"the C compiler does not run: {e}")
    if r.returncode:
        raise HarnessError("cpu.c did not build:\n" + r.stderr[-3000:])
    return out


def run(command, cases, text=None):
    """`text` is the input, if that is not the cases."""
    try:
        return subprocess.run(command, input=text or "".join(c.line() + "\n" for c in cases), capture_output=True, text=True)
    except OSError as e:
        raise HarnessError(f"{command[0]} does not run: {e}")


def about(program):
    """The name of the processor, and what CPUID reports."""
    name, cpuid = run([program], []), run([program, "cpuid"], [])
    if name.returncode or cpuid.returncode or not cpuid.stdout.strip():
        raise HarnessError(f"cpu.c does not name the processor: status {name.returncode} and {cpuid.returncode}")
    return name.stdout.strip(), cpuid.stdout.strip()


def ask(program, what):
    """What cpu.c says about this system: which sizes of code it runs, or how many vector registers a case can have."""
    r = run([program, what], [])
    if r.returncode or not re.fullmatch({"modes": "64( 32)?( 16)?", "vectors": "0|16|32"}[what], r.stdout.strip()):
        raise HarnessError(f"cpu.c does not say its {what}: status {r.returncode}\n{r.stderr[-500:]}")
    return r.stdout.strip()


def on_processor(program, cases):
    """For each case the exception, then the flags, the registers, the memory, RIP, and with vectors MXCSR and them."""
    r = run([program], cases)
    lines = r.stdout.splitlines()
    if r.returncode or len(lines) != len(cases) + 1:
        at = len(lines) - 1
        case = f"{cases[at].code.hex()}  {cases[at].text}" if 0 <= at < len(cases) else "none"
        raise HarnessError(f"the processor stopped after {max(at, 0)} of {len(cases)} cases, status {r.returncode}; "
                           f"the next was {case}\n{r.stderr[-500:]}")
    return [state_after(case, line) for case, line in zip(cases, lines[1:], strict=True)]


def state_after(case, line):
    """What a line of cpu.c says. It has to be the whole state of the case, or what is missing would count as the same."""
    raised, *numbers = line.split()
    if len(numbers) != 1 + len(names(len(case.vectors))):
        raise HarnessError(f"the processor gave {len(numbers)} numbers for {case.code.hex()}  {case.text}: {line[:200]}")
    return raised, [int(n, 16) for n in numbers]


def held_to(oracle, processor, chip):
    """What to hold the model to: the names of the vendor and, if the model describes it, of the family."""
    m = re.match(r"(GenuineIntel|AuthenticAMD), .*, signature ([0-9a-f]+)", processor)
    if not m:
        raise HarnessError(f"the model has only Intel's and AMD's processors, and this is: {processor}")
    r = run([oracle, "family", m[2]], [])
    if r.returncode or not r.stdout.strip():
        raise HarnessError(f"the model does not name the family of {m[2]}: status {r.returncode}\n{r.stderr[-500:]}")
    family = r.stdout.strip()
    return [{"GenuineIntel": "intel", "AuthenticAMD": "amd"}[m[1]]] + [c for c in [chip or family] if c != "none"]


def rules_of(oracle):
    """The rules of the model in the order of their numbers: how many opcodes each has, and its text."""
    r = run([oracle, "rules"], [])
    rules = [line.split(" ", 1) for line in r.stdout.splitlines()]
    if r.returncode or not rules:
        raise HarnessError(f"the model does not list its rules: status {r.returncode}\n{r.stderr[-500:]}")
    return [(int(count), text) for count, text in rules]


def on_model(oracle, name, cpuid, cases):
    """For each case the exception, the bits that are 1 in every outcome, those that are in some, the rule with the
    opcode that it has of it, and for a dot product the bits of an element and each outcome. Or why there is no answer."""
    if not cases:
        return []
    count = min(len(cases), os.cpu_count() or 1)  # one model for each core, which each get some of the slow cases
    parts = [cases[n::count] for n in range(count)]
    with ThreadPoolExecutor(len(parts)) as pool:
        done = list(pool.map(lambda part: run([oracle, name, cpuid], part), parts))
    lines = [""] * len(cases)
    for n, (part, r) in enumerate(zip(parts, done, strict=True)):
        got = r.stdout.splitlines()
        if r.returncode or len(got) != len(part):
            raise HarnessError(f"the model gave {len(got)} answers to {len(part)} cases, status {r.returncode}\n"
                               + r.stderr[-1500:])
        lines[n::count] = got
    return [parsed(case, line) for case, line in zip(cases, lines, strict=True)]


def parsed(case, line):
    """The answer in a line of the model. If the processor may choose, that is one with all the others at its end."""
    if line.startswith("! "):
        return line[2:]
    answers = []
    for line in line.split(" | "):
        rules, exception, *x = line.split()
        size = 1 + len(names(len(case.vectors)))
        each = int(x.pop(2 * size)) if len(x) > 2 * size else None
        states = [[int(n, 16) for n in x[at:at + size]] for at in range(0, len(x), size)]
        if len(x) < 2 * size or len(x) % size:
            raise HarnessError(f"the model gave {len(x)} numbers: {line[:200]}")
        answers.append((exception, *states[:2], [tuple(map(int, rule.split("."))) for rule in rules.split(",")],
                        (each, states[2:]) if each else None, []))
    answers[0][5].extend(answers[1:])
    return answers[0]


def differences(real, answer):
    """What differs, the flags that the model leaves open, and whether it leaves anything else open. That is only so
    after a flag that is open decided what a later instruction did, or if the processor may choose."""
    if isinstance(answer, str):
        return [f"no answer: {answer}"], 0, False
    if answer[5]:
        ways = [answer, *answer[5]]
        each = [differences(real, (*one[:5], [])) for one in ways]
        none = f"nor is it another of the model's {len(each)} outcomes"
        wrong = [] if any(not w for w, _, _ in each) else [*each[0][0], none]
        every = [functools.reduce(operator.and_, bits) for bits in zip(*(one[1] for one in ways))]
        some = [functools.reduce(operator.or_, bits) for bits in zip(*(one[2] for one in ways))]
        return wrong, every[0] ^ some[0], every[1:] != some[1:] or any(one[0] != answer[0] for one in ways)
    (raised, real), (expected, every, some, _, outcomes, _) = real, answer
    known = names(len(real) - 1 - len(NAMES))
    wrong = [f"exception: processor {raised}, model {expected}"] * (raised != expected)
    wrong += [f"{known[i]}: processor {real[1 + i]:#x}, model {every[1 + i]:#x}" + (" (or more)" if every[1 + i] != some[1 + i] else "")
              for i in range(len(real) - 1) if every[1 + i] & ~real[1 + i] or real[1 + i] & ~some[1 + i]]
    if outcomes and not wrong:
        size, states = outcomes
        for i, name in enumerate(known, 1):
            for at in range(0, 256 if "ymm" in name else 512, size):
                element = real[i] >> at & (1 << size) - 1
                if "mm" in name and every[i] != some[i] and all(element != s[i] >> at & (1 << size) - 1 for s in states):
                    wrong.append(f"{name}: processor {real[i]:#x}, and its {size} bits from {at} are none of the model's outcomes")
        # After a fault the model gives only the fewest and the most flags.
        mxcsr = 1 + known.index("mxcsr")
        if raised == "none" and all(real[mxcsr] != s[mxcsr] for s in states):
            wrong.append(f"mxcsr: processor {real[mxcsr]:#x} is none of the model's outcomes")
    free = every[0] ^ some[0]
    wrong += [f"{name}: processor {int(bool(real[0] & bit))}, model {int(bool(every[0] & bit))}"
              for name, bit in FLAGS.items() if not free & bit and (real[0] ^ every[0]) & bit]
    return wrong, free, every[1:] != some[1:]


def show(state):
    raised = " ".join(n for n, bit in FLAGS.items() if state[0] & bit) or "none"
    known = names(max(0, len(state) - 1 - len(NAMES)))
    return f"flags {raised}\n    " + " ".join(f"{name}={x:#x}" for name, x in zip(known, state[1:]))


def report(name, forms, cases, real, answers, limit):
    """Prints what differs and the counts by form. The number of cases that differ."""
    bad, open_flags, shown = dict.fromkeys(forms, 0), {n: {} for n in forms}, 0
    faults, count = dict.fromkeys(forms, 0), dict.fromkeys(forms, 0)
    for c, r, m in zip(cases, real, answers, strict=True):
        wrong, free, more = differences(r, m)
        count[c.form] += 1
        faults[c.form] += r[0] != "none"
        for flag, bit in FLAGS.items():
            if free & bit:
                open_flags[c.form][flag] = open_flags[c.form].get(flag, 0) + 1
        if more:
            open_flags[c.form]["registers or memory"] = open_flags[c.form].get("registers or memory", 0) + 1
        if not wrong:
            continue
        bad[c.form] += 1
        if shown < limit:
            shown += 1
            print(f"DIFFERENCE from {name} in {c.form}: {c.code.hex()}  {c.text}\n  " + "\n  ".join(wrong))
            print("  before: " + show([c.flags] + c.regs))
            print("  processor after: " + show(r[1]))
            if not isinstance(m, str):
                print("  model after: " + show(m[1]))
    total = sum(bad.values())
    print(f"model of {name}: {len(cases) - total} of {len(cases)} cases agree")
    for n in forms:
        if not count[n]:  # no encoding that this processor has
            continue
        free = ", ".join(f"{k} {v}" for k, v in open_flags[n].items())
        print(f"  {n:11} {count[n] - bad[n]:6} agree" + (f", {bad[n]} differ" if bad[n] else "")
              + (f"; faults: {faults[n]}" if faults[n] else "") + (f"; open: {free}" if free else ""))
    return total


def report_missing(missing, count):
    """Prints the encodings with fewer cases than `count`, and how many have none although they should."""
    if not missing:
        return 0
    lost = [(e, why) for e, n, why in missing
            if not n and not any(reason in why and may(e) for reason, may in NO_CASES.items())]
    for e, why in lost:
        print(f"DIFFERENCE in {e.form()}: {e} has no case\n  no case: {why}")
    print(f"{len(missing)} encodings of vector instructions have fewer cases than the {count} for each, or half of that in 32- and 16-bit code:")
    for e, n, why in missing:
        print(f"  {str(e):40} {n:4} cases: {why}")
    return len(lost)


def report_rules(name, rules, cases, answers, unreached):
    """Prints the rules that decoded a case, by how many cases, and with `unreached` the others too. A case without an
    answer counts for none."""
    reached = {}
    for c, m in zip(cases, answers, strict=True):
        if not isinstance(m, str):
            for rule in {rule for rule, _ in m[3]}:  # a row may have the same rule more than once
                reached.setdefault(rule, []).append(({o for r, o in m[3] if r == rule}, c.form))
    total = sum(count for count, _ in rules)
    opcodes = {n: len(set().union(*(some for some, _ in got))) for n, got in reached.items()}
    print(f"rules of the model of {name}: {len(reached)} of {len(rules)} reached, "
          f"with {sum(opcodes.values())} of their {total} opcodes")
    for n, (count, text) in enumerate(rules):
        if n in reached:
            forms = list(dict.fromkeys(form for _, form in reached[n]))
            some = f", only {opcodes[n]} of {count} opcodes" if opcodes[n] < count else ""
            print(f"  {text:32} {len(reached[n]):6} cases{some}: " + " ".join(forms))
        elif unreached:
            print(f"  {text:32}      0 cases")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--count", type=int, default=500, help="cases for each form, and half of that for one of 32- or 16-bit code")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--form", nargs="+", help="only these forms")
    p.add_argument("--chip", help="hold the model to this family, whatever the processor reports")
    p.add_argument("--cc", default=os.environ.get("CC", "gcc" if os.name == "nt" else "cc"), help="C compiler for cpu.c")
    p.add_argument("--oracle", default=os.path.join(HERE, ".lake", "build", "bin", "x86-oracle" + ".exe" * (os.name == "nt")))
    p.add_argument("--show", type=int, default=1, help="how many differences to print in full")
    p.add_argument("--list", action="store_true", help="list the forms and stop")
    p.add_argument("--unreached", action="store_true", help="name the rules that no case reached, too")
    a = p.parse_args()
    if a.list:
        print("\n".join([*FORMS, *VECTOR_FORMS]))
        return 0
    chosen = a.form or [*FORMS, *VECTOR_FORMS]
    unknown = [n for n in chosen if n not in FORMS and n not in VECTOR_FORMS]
    if unknown or a.count < 1:
        raise HarnessError(f"no form {unknown[0]}; --list shows them" if unknown else "--count must be 1 or more")
    if not os.path.exists(a.oracle):
        raise HarnessError(f"there is no {a.oracle}: run `lake build` in {HERE}")
    cases, oracle, missing = [], os.path.abspath(a.oracle), []
    with tempfile.TemporaryDirectory() as folder:
        program = build(a.cc, folder)
        runs = [int(bits) for bits in ask(program, "modes").split()]
        for bits in (32, 16):
            if bits not in runs:
                print(NOT_RUN.format(bits))
                chosen = [n for n in chosen if size_of(n) != bits]
        for n in chosen:
            if n in FORMS:
                rnd.seed(f"{a.seed}/{n}")  # so the cases of a form do not depend on which others run
                cases += [FORMS[n]() for _ in range(a.count if size_of(n) == 64 else -(-a.count // 2))]
        processor, cpuid = about(program)
        held = held_to(oracle, processor, a.chip)
        each = max(8, a.count // 50)
        vectors = {"0": 0, "16": AVX, "32": AVX512}[ask(program, "vectors")]
        if not vectors:
            print("no vectors are compared, since the processor has no AVX or the system does not enable it")
        elif vectors == AVX:
            print(NO_AVX512)
        for n in chosen:
            if vectors and n in VECTOR_FORMS:
                more, few = vector_cases(oracle, held[0], cpuid, n, each if size_of(n) == 64 else -(-each // 2), a.seed, vectors)
                cases += more
                missing += few
        real = on_processor(program, cases)
    for c, (_, after) in zip(cases, real, strict=True):
        if c.estimate is not None:
            c.given = f" ={after[-len(c.vectors):][1 + c.estimate]:x}"
    print(f"processor: {processor}\n"
          f"seed {a.seed}, {a.count} cases for each form, half of that in 32- and 16-bit code, "
          f"or {each} for each encoding of a vector form")
    if len(held) == 1:
        print("the model does not describe this family, so only the manual is compared")
    tried = {c.form for c in cases} | {e.form() for e, _, _ in missing}
    if vectors and (empty := [n for n in chosen if n in VECTOR_FORMS and n not in tried]):
        print(f"this processor has no instruction of these forms: {' '.join(empty)}")
    answers = [on_model(oracle, h, cpuid, cases) for h in held]
    bad = [report(h, chosen, cases, real, m, a.show) for h, m in zip(held, answers)]
    bad.append(report_missing(missing, each))
    report_rules(held[0], rules_of(oracle), cases, answers[0], a.unreached)
    return 1 if any(bad) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except HarnessError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except Exception:  # Python would exit with 1, which says that a case differs
        traceback.print_exc()
        sys.exit(2)
