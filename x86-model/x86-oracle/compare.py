#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs x86-64 instructions on this processor (cpu.c) and on the Lean model (Main.lean), and compares.

    compare.py [--count N] [--seed S] [--form NAME ...] [--chip CHIP] [--cc CC] [--oracle PATH] [--show K]
               [--list] [--unreached]

For each form (a mnemonic with an operand shape, say `add_rr`) it makes N random cases from the seed,
runs them on both, and compares the exception, the six status flags, the registers, 32 bytes of memory and RIP.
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
import argparse, os, random, re, shlex, subprocess, sys, tempfile, traceback
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
FLAGS = {"CF": 1, "PF": 4, "AF": 0x10, "ZF": 0x40, "SF": 0x80, "OF": 0x800}
STATUS = sum(FLAGS.values())
SIZES = (8, 16, 32, 64)
NAMES = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
NUMBERS = [n for n in range(16) if n != 4]  # RSP is only the stack pointer; 0 stands for a stack of cpu.c's own
# The same addresses as in cpu.c and Main.lean: the instruction, and the memory that a case has, 16 bytes at the
# end of a page and 16 at the start of the next. A state is the 16 registers, then this window as four numbers, and
# after the instruction also RIP.
CODE, WINDOW, WORDS = 0x20000000, 0x20010FF0, 4
NAMES += [f"[{WINDOW + 8 * n:#x}]" for n in range(WORDS)] + ["rip", "mxcsr"]
NAMES += [f"ymm{n}[{64 * k + 63}:{64 * k}]" for n in range(16) for k in range(4)]
# Where a jump may land: around the instruction, or in a page that only an offset of 32 bits or a full address reaches.
# cpu.c needs PAD bytes there and after the instruction.
AROUND, FAR_PAGE, HIGH_PAGE = (CODE - 0x10000, 0x20000), (0x90000000, 0x1000), (0x345678900000, 0x1000)
PAD = 18
rnd = random.Random()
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
    """An operand in the window, addressed in any way that 64-bit code has without RSP and without FS or GS.
    Making it changes the registers of its address, so the other operands come first."""

    def __init__(self, regs, size, plain=False, whole=False):
        """`plain`: only registers that need no REX prefix, which AH, CH, DH and BH exclude. `whole`: inside one
        cache line, since Linux may slow down or stop a program that locks across two."""
        self.size, length = size, size // 8
        self.at = rnd.choice([at for at in range(8 * WORDS - length + 1) if not whole or not at < 16 < at + length])
        usable = [n for n in NUMBERS if n < 8 or not plain]
        self.kind = rnd.choice(["base", "base", "both", "both", "both", "index", "rip", "constant"])
        self.start = row.start() if row else CODE  # of the instruction
        self.base = (row.base if row else rnd.choice(usable)) if self.kind in ("base", "both") else None
        self.index = (row.index if row else rnd.choice(usable)) if self.kind in ("index", "both") else None
        self.shift = rnd.randrange(4)
        self.narrow = rnd.random() < .15  # the prefix 0x67: a 32-bit address
        self.wide = self.base is None or rnd.random() < .4  # a displacement of four bytes, not of one or none
        self.disp = self.aim(regs)

    def aim(self, regs):
        """Makes the registers give the address. The displacement that this needs."""
        address, scale = WINDOW + self.at, 1 << self.shift
        if self.base is None and self.index is None:
            return address  # for RIP, `modrm` takes off where the instruction ends
        if row:  # its registers stay as they are
            disp = address - sum(regs[n] * by for n, by in ((self.base, 1), (self.index, scale)) if n is not None)
            self.wide |= not -128 <= disp < 128
            return disp
        bits = 32 if self.wide else 8
        disp = rnd.choice([0, number(bits), rnd.getrandbits(bits)])
        disp -= (disp >> bits - 1) << bits
        if self.kind == "both" and self.base != self.index:
            regs[self.base] = address - disp - regs[self.index] * scale
        else:  # one register counts `times`, so the displacement gives way until that divides the rest
            times = {"base": 1, "index": scale, "both": 1 + scale}[self.kind]
            step = 1 if disp < 0 else -1
            while (address - disp) % times:
                disp += step
            only = self.index if self.base is None else self.base
            regs[only] = (address - disp) // times
            if self.kind == "index":  # the scale shifts the highest bits out
                regs[only] += rnd.randrange(scale) << 64 - self.shift
        for n in {self.base, self.index} - {None}:
            regs[n] %= 1 << 64
            if self.narrow:  # the upper half does not count
                regs[n] = regs[n] % (1 << 32) | rnd.getrandbits(32) << 32
        return disp

    def rex(self):
        return (self.index or 0) >> 3 << 1 | (self.base or 0) >> 3

    def modrm(self, digit, length):
        """ModRM, SIB and the displacement. `length` is how long the rest of the instruction is."""
        reg = (digit & 7) << 3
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
        disp = little(self.disp, 32 if self.wide else 8) if self.wide or mod else b""
        return bytes([mod << 6 | reg | rm[0], *rm[1:]]) + disp

    def get(self, regs):
        return sum(w << 64 * n for n, w in enumerate(regs[16:])) >> 8 * self.at & (1 << self.size) - 1

    def put(self, regs, value):
        fill(regs, self.at, self.size, value)

    def __str__(self):
        parts = [NAMES[self.base]] if self.base is not None else []
        parts += [f"{NAMES[self.index]}*{1 << self.shift}"] if self.index is not None else []
        parts += [f"{self.disp:#x}"] if self.disp or not parts else []
        how = "rip-relative " * (self.kind == "rip") + "32-bit " * self.narrow
        size = {8: "byte", 16: "word", 32: "dword", 64: "qword", 128: "xmmword", 256: "ymmword"}[self.size]
        return f"{size} {how}[{' + '.join(parts)}]"


class Case:
    def __init__(self, form, code, text, regs, flags, land=0, starts=(0,), vectors=()):
        """`land` is where the instruction may jump to, or 0. `starts` is where in `code` each instruction starts.
        `vectors` is MXCSR and then four numbers for each vector register, or empty."""
        self.starts, self.vectors = starts, list(vectors)
        self.form, self.code, self.text, self.regs, self.flags, self.land = form, code, text, regs, flags, land

    def line(self):
        ends = [*self.starts[1:], len(self.code)]
        code = ".".join(self.code[a:b].hex() for a, b in zip(self.starts, ends, strict=True))
        return f"{code} {self.land:x} {self.flags:x} " + " ".join(f"{r:x}" for r in self.regs + self.vectors)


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
    regs[4] = 0
    return regs


def flags():
    return rnd.getrandbits(12) & STATUS


def pick(size, count):
    """`count` register operands that one instruction can have: AH, CH, DH and BH exclude a REX prefix."""
    usable = [n for n in NUMBERS if not row or n not in row.kept]
    if size == 8 and rnd.random() < .3:
        return [Reg(rnd.choice([n for n in usable if n < 4]), 8, rnd.random() < .6) for _ in range(count)]
    return [Reg(rnd.choice(usable), size) for _ in range(count)]


def encode(size, opcode, rm, reg, imm=b"", lock=False):
    """`opcode` with `rm`, a register or memory. `reg` is a register, or the digit that extends the opcode."""
    digit = reg if isinstance(reg, int) else reg.code()
    rex = (size == 64) << 3 | (digit >> 3) << 2 | rm.rex()
    # SPL, BPL, SIL and DIL are those only with a REX prefix, which is otherwise there at random.
    low = [r for r in (rm, reg) if isinstance(r, Reg) and r.size == 8 and not r.high and 4 <= r.number < 8]
    high = [r for r in (rm, reg) if isinstance(r, Reg) and r.high]
    want = rex or low or (not high and rnd.random() < .1)
    start = (b"\xF0" * lock + b"\x67" * (isinstance(rm, Mem) and rm.narrow) + b"\x66" * (size == 16)
             + (bytes([0x40 | rex]) if want else b"") + opcode)
    return start + rm.modrm(digit, len(start) + len(imm)) + imm


def little(value, size):
    return (value % (1 << size)).to_bytes(size // 8, "little")


FORMS, MAKERS = {}, {}


def form(name, make):
    MAKERS[name] = make

    def case(size=None):
        code, text, regs, *more = make(size or rnd.choice(SIZES))
        return Case(name, code, text, regs, flags(), *more)
    FORMS[name] = case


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
                code = b"\x66" * (size == 16) + b"\x48" * (size == 64) + bytes([accumulator + (size > 8)]) + imm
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


ALONE = list(FORMS)  # what goes on with the next instruction


def landing(length, bits):
    """An address to jump to with an offset of `bits` bits from the end of an instruction of `length` bytes, or with 64
    any. It is the next instruction, or far enough from this one for the code that cpu.c puts at both."""
    next_one = CODE + length
    if bits == 8:
        return next_one + rnd.choice([0, 127, -128, rnd.randint(PAD, 127), rnd.randint(-128, -length - PAD)])
    start, size = rnd.choice([AROUND, AROUND, FAR_PAGE] + [HIGH_PAGE] * (bits == 64))
    while True:
        at = rnd.choice([next_one, next_one + 127, next_one + 128, next_one - 128, next_one - 129,
                         start, start + size - PAD, start + rnd.randrange(size - PAD + 1)])
        if at == next_one or not CODE - PAD < at < next_one + PAD:
            return at


CONDITIONS = "o no b ae e ne be a s ns p np l ge le g".split()


def relative(prefix, opcode, bits):
    """A jump by an offset: its bytes and where it lands."""
    length = len(prefix + opcode) + bits // 8
    land = landing(length, bits)
    return prefix + opcode + little(land - CODE - length, bits), land


def conditional_jump(bits):
    def make(size):
        n = rnd.randrange(16)
        code, land = relative(b"", bytes([0x70 + n]) if bits == 8 else bytes([0x0F, 0x80 + n]), bits)
        return code, f"j{CONDITIONS[n]} {land:#x}", registers(), land
    return make


def counting_jump(mnemonic, opcode):
    """LOOP and JRCXZ, on RCX or with the prefix 0x67 on ECX. F2 and F3 mean nothing on Intel; AMD's LOOPE and LOOPNE
    obey them."""
    def make(size):
        regs = registers()
        narrow = rnd.random() < .5
        regs[1] = rnd.choice([0, 1, 2, number(64), rnd.getrandbits(32) << 32 | rnd.randrange(3)])
        rep = rnd.choice([b"", b"", b"\xF2", b"\xF3"])
        code, land = relative(b"\x67" * narrow + rep, bytes([opcode]), 8)
        name = {b"": "", b"\xF2": "repne ", b"\xF3": "rep "}[rep] + mnemonic
        return code, f"{name} {land:#x}, {'ecx' if narrow else 'rcx'}", regs, land
    return make


def with_stack(regs, below, above):
    """Points RSP into the window, with that many bytes of it below and above."""
    regs[4] = WINDOW + rnd.randint(below, 8 * WORDS - above)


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
        a = place(regs, 64)
        code = encode(rnd.choice([32, 64]), b"\xFF", a, digit)  # REX.W changes nothing
        land = landing(len(code), 64)
        a.put(regs, land)
        return code, f"{mnemonic} {a}", regs, land
    return make


def ret(with_count):
    def make(size):
        regs = registers()
        with_stack(regs, 0, 8)
        count = number(16) if with_count else 0
        code = b"\xC2" + little(count, 16) if with_count else b"\xC3"
        land = landing(len(code), 64)
        fill(regs, regs[4] - WINDOW, 64, land)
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
        self.base, self.index = rnd.sample([5, 6, 7], 2)  # these need no REX prefix, and no instruction implies them
        self.regs[self.base] = WINDOW + rnd.randint(-200, 200)
        self.regs[self.index] = rnd.randrange(32)
        self.kept = {self.base, self.index, *kept}

    def start(self):
        return CODE + len(self.code)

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
            code, text, _ = MAKERS[rnd.choice(forms)](rnd.choice(SIZES))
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
                                        [(b"\x48\xFF\xC9", "dec rcx"), (b"\x75", "jne")],
                                        [(b"\xFF\xC9", "dec ecx"), (b"\x75", "jne")]])
    for one in counts:
        r.add(*one)
    r.add(code + little(top - r.start() - len(code) - 1, 8), f"{text} {top:#x}")


def with_call(r):
    """A call of code further on, which returns. That code only uses registers, or it could change its return address."""
    with_stack(r.regs, 8, 0)
    r.some(rnd.randint(0, 2), PLAIN)
    call = r.jump(b"\xE8", "call", 32)
    r.some(rnd.randint(0, 2), PLAIN)
    end = r.jump(b"\xEB", "jmp", 8)
    r.land(call)
    r.some(rnd.randint(1, 2), [n for n in PLAIN if "m" not in n.split("_", 1)[1]])
    count = rnd.choice([0, number(16)])
    r.add(b"\xC2" + little(count, 16) if count else b"\xC3", f"ret {count:#x}" if count else "ret")
    r.land(end)


rows("row", lambda r: r.some(rnd.randint(2, 6), PLAIN))
rows("row_div", with_division)
rows("row_loop", with_loop, kept=[1])
rows("row_call", with_call)


class Encoding:
    """One way to write a vector instruction, as `x86-oracle encodings` prints it."""

    def __init__(self, line):
        rule, first, count, self.kind, self.prefix, self.w, long, digit, modrm, self.place = line.split()
        self.rule, self.first, self.count, self.long = int(rule), int(first, 16), int(count), int(long)
        self.digit = None if digit == "-" else int(digit)
        self.modrm = None if modrm == "-" else int(modrm, 16)
        self.escape = {0xF: b"\x0F", 0xF38: b"\x0F\x38", 0xF3A: b"\x0F\x3A"}.get(self.first >> 8)

    def form(self):
        return self.kind + "_" + (self.escape.hex() if self.escape else f"map{self.first >> 8}")

    def __str__(self):
        parts = [f"{self.first:X}", {"sse": "SSE", "vex": f"VEX.{256 if self.long else 128}"}[self.kind], self.prefix.upper()]
        parts += [f"W{self.w}"] * (self.w != "-") + [f"/{self.digit}"] * (self.digit is not None)
        return " ".join(parts + [{"r": "register", "m": "memory", "-": ""}[self.place]]).strip()


# These are not tried. For RCP and RSQRT with their scalar forms the model gives one exact result. The other two are
# MASKMOVQ and MASKMOVDQU.
BOUNDED, MANY_WAYS = "the manual only bounds the error", "the model can do it in too many ways"
LEFT_OUT = {0xF52: BOUNDED, 0xF53: BOUNDED, 0xFF7: MANY_WAYS}
# What may have no cases, by the reason. Intel's manual lets a scalar instruction with VEX.L set do anything, and AMD's has
# VPERMQ and VPERMPD only with W set, so the model does not decode these.
SCALAR = (0xF10, 0xF11, 0xF2A, 0xF2C, 0xF2D, 0xF51, 0xF58, 0xF59, 0xF5A, 0xF5C, 0xF5D, 0xF5E, 0xF5F, 0xFC2)
NO_CASES = {
    "it uses the MMX registers": lambda e: e.kind == "sse",
    "the model does not decode it": lambda e: e.kind == "vex" and e.long and (
        e.first in SCALAR and e.prefix in ("F3", "F2") or e.first in (0xF2E, 0xF2F) or e.first in (0xF3A00, 0xF3A01) and e.w == "0"),
    "it asks for more than registers and memory": lambda e: e.first in (0x7F6, 0x7F8)}  # other registers of the system
# PCMPESTRM and PCMPESTRI with VEX: AMD's processors may take the lengths from 32 bits although W is set.
LENGTH_OPEN = (0xF3A60, 0xF3A61)
# As in Main.lean.
OUTSIDE, MORE_OPEN = "it reaches memory outside the window", "one instruction leaves more open than flags"
VECTOR_FORMS = ["sse_0f", "sse_0f38", "sse_0f3a", "vex_0f", "vex_0f38", "vex_0f3a", "vex_map5", "vex_map6", "vex_map7"]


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


def vector():
    """256 bits as four numbers, in lanes of one size."""
    size = rnd.choice([8, 16, 32, 32, 64, 64])
    make = number if size == 8 or rnd.random() < .4 else float_number
    all_lanes = sum(make(size) << at for at in range(0, 256, size))
    return [all_lanes >> 64 * n & (1 << 64) - 1 for n in range(4)]


def control():
    """MXCSR: as a program starts with it, or with any rounding, flags that are set, and some exceptions unmasked. Its bit
    17 stays 0, since only AMD has it."""
    if rnd.random() < .4:
        return 0x1F80
    masks = sum(1 << 7 + n for n in range(6) if rnd.random() < .9)
    return masks | rnd.randrange(4) << 13 | (rnd.random() < .2) << 6 | (rnd.random() < .2) << 15 | rnd.getrandbits(6)


def gathered(e, regs, vectors, w, mask):
    """ModRM without the register field and SIB for a gather, the bits for the prefix, and whether each lane has an address
    in the window. It has unless the index register is also `mask`, which picks lanes by their highest bits."""
    base, index, shift = rnd.choice([n for n in NUMBERS if n & 7 != 5]), rnd.randrange(16), rnd.randrange(4)
    size, wide = 64 if e.first & 1 else 32, 64 if w else 32  # of an index and of a lane
    at = rnd.randint(0, 8 * WORDS - wide // 8)
    regs[base] = WINDOW + at
    lanes = [rnd.randint(-(at >> shift), 8 * WORDS - wide // 8 - at >> shift) % (1 << size) for _ in range(256 // size)]
    picked = [rnd.getrandbits(1) << wide - 1 | rnd.getrandbits(wide - 1) for _ in range(256 // wide)]
    for n, values, lane in (index, lanes, size), (mask, picked, wide):
        x = sum(v << lane * i for i, v in enumerate(values))
        vectors[1 + 4 * n:5 + 4 * n] = [x >> 64 * i & (1 << 64) - 1 for i in range(4)]
    return bytes([4, shift << 6 | (index & 7) << 3 | base & 7]), index >> 3 << 1 | base >> 3, index != mask


def candidate(e):
    """A case for the encoding `e`, perhaps one that is no instruction or reaches other memory, and whether it is known to
    stay in the window, as an operand of up to 32 bytes at its start does. The code ends with four bytes that may be too many,
    since only the model knows here whether the instruction has a constant, or two as EXTRQ does."""
    regs, vectors = registers(), [control()] + [x for _ in range(16) for x in vector()]
    opcode = bytes([(e.first + rnd.randrange(e.count)) & 0xFF])
    gather = e.kind == "vex" and 0xF3890 <= e.first <= 0xF3893
    in_memory = not gather and e.modrm is None and (e.place == "m" or e.place == "-" and rnd.random() < .5)
    third = rnd.choice([0, rnd.randrange(16)])  # VEX.vvvv; an instruction with two operands needs 0
    w = rnd.getrandbits(1) if e.w == "-" else int(e.w)
    if gather:
        address, extended, inside = gathered(e, regs, vectors, w, third)
    elif in_memory:
        rm = Mem(regs, rnd.choice([8, 32, 64, 128, 256, 256, 256]))
        while rm.kind == "rip":  # that counts from the end of the instruction, which is not known yet
            rm = Mem(regs, rm.size)
        inside = rm.at == 0
        if rnd.random() < .7:
            regs[16:] = vector()
    else:
        inside = True
        rm = Reg(rnd.randrange(16) if e.modrm is None else e.modrm & 7, 64)
    reg = rnd.randrange(16) if e.digit is None else e.digit
    if e.modrm is not None:
        reg = e.modrm >> 3 & 7
    if not gather:
        extended = rm.rex()
    if e.kind == "sse":
        rex = w << 3 | reg >> 3 << 2 | extended
        start = {"66": b"\x66", "F3": b"\xF3", "F2": b"\xF2"}.get(e.prefix, b"")
        start += (bytes([0x40 | rex]) if rex or rnd.random() < .1 else b"") + e.escape
    else:
        low = (third ^ 15) << 3 | e.long << 2 | ["np", "66", "F3", "F2"].index(e.prefix)
        high = (reg >> 3 ^ 1) << 7
        if e.escape == b"\x0F" and not w and not extended and rnd.random() < .5:
            start = bytes([0xC5, high | low])
        else:
            number_of_map = {b"\x0F": 1, b"\x0F\x38": 2, b"\x0F\x3A": 3}.get(e.escape, e.first >> 8)
            start = bytes([0xC4, high | (extended ^ 3) << 5 | number_of_map, w << 7 | low])
    start = b"\x67" * (in_memory and rm.narrow) + start + opcode
    if gather:
        code = start + bytes([address[0] | (reg & 7) << 3, address[1]])
    elif in_memory:
        code = start + rm.modrm(reg, 0)
    else:
        code = start + (rm.modrm(reg, 0) if e.modrm is None else bytes([e.modrm]))
    # A register 4 may be RSP, which cpu.c only leaves alone if it is not 0.
    if 4 in (reg, third) or not in_memory and not gather and rm.number == 4:
        regs[4] = number(64) or 1
    other = "gather" if gather else rm if in_memory else rm.number
    text = f"{e}, opcode {opcode.hex()}, reg {reg}, rm {other}, vvvv {third}, W{w}"
    code += bytes(rnd.getrandbits(rnd.choice([2, 3, 5, 8])) for _ in range(4))
    return Case(e.form(), code, text, regs, flags(), vectors=vectors), inside


def vector_cases(oracle, name, cpuid, forms, count, seed):
    """`count` cases for each encoding of these forms that the processor has. The model says which candidates are
    instructions that stay in registers and the window; no others can run. The cases, and for each encoding with fewer
    than `count` how many it has and why candidates were left out."""
    r = run([oracle, "encodings", name, cpuid], [])
    if r.returncode:
        raise HarnessError(f"the model does not list its encodings: status {r.returncode}\n{r.stderr[-500:]}")
    left = [e for e in map(Encoding, r.stdout.splitlines()) if e.form() in forms]
    missing = [(e, 0, LEFT_OUT[e.first]) for e in left if e.first in LEFT_OUT]
    left = [e for e in left if e.first not in LEFT_OUT]
    rnd.seed(f"{seed}/vectors/" + "/".join(forms))
    got, why = {e: [] for e in left}, {e: {} for e in left}  # the reasons, the last one last
    for _ in range(12):
        tried = [(e, *candidate(e)) for e in left for _ in range(2 * (count - len(got[e])) + 4)]
        if not tried:
            break
        lengths = run([oracle, "length", name, cpuid], [], "".join(c.code.hex() + "\n" for _, c, _ in tried)).stdout.split()
        if len(lengths) != len(tried):
            raise HarnessError(f"the model gave {len(lengths)} lengths for {len(tried)} candidates")
        for (_, c, _), length in zip(tried, lengths, strict=True):
            c.code = c.code[:int(length)]
        for e, c, _ in tried:
            if not c.code:
                why[e]["the model does not decode it"] = True
        tried = [x for x in tried if x[1].code]
        for (e, c, inside), m in zip(tried, on_model(oracle, name, cpuid, [c for _, c, _ in tried]), strict=True):
            if (m == OUTSIDE and inside or m == MORE_OPEN and e.first not in LENGTH_OPEN) and len(got[e]) < count:
                got[e].append(c)  # the model is wrong, which the comparison then shows
            elif isinstance(m, str):
                why[e][m] = True
            elif c.regs[4] and m[0] != "none":
                why[e]["it faults with a stack pointer of its own"] = True
            elif m[3][0][0] != e.rule:
                why[e]["another rule decodes it"] = True
            elif len(got[e]) < count:
                got[e].append(c)
        left = [e for e in left if len(got[e]) < count]
    missing += [(e, len(got[e]), ", or ".join(why[e])) for e in left]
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


def on_processor(program, cases):
    """For each case the exception, then the flags, the registers, the memory, RIP, and with vectors MXCSR and them."""
    r = run([program], cases)
    lines = r.stdout.splitlines()
    if r.returncode or len(lines) != len(cases) + 1:
        at = len(lines) - 1
        case = f"{cases[at].code.hex()}  {cases[at].text}" if 0 <= at < len(cases) else "none"
        raise HarnessError(f"the processor stopped after {max(at, 0)} of {len(cases)} cases, status {r.returncode}; "
                           f"the next was {case}\n{r.stderr[-500:]}")
    return [(line.split()[0], [int(x, 16) for x in line.split()[1:]]) for line in lines[1:]]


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
    answers = []
    for line in lines:
        if line.startswith("! "):
            answers.append(line[2:])
            continue
        rules, exception, *x = line.split()
        size = 1 + len(NAMES)  # numbers of a state with vectors
        each = (int(x.pop(2 * size)), size) if len(x) > 2 * size else None
        size = size if each else len(x) // 2
        states = [[int(n, 16) for n in x[at:at + size]] for at in range(0, len(x), size)]
        if size not in (1 + 16 + WORDS + 1, 1 + len(NAMES)) or len(x) % size:
            raise HarnessError(f"the model gave {len(x)} numbers: {line[:200]}")
        answers.append((exception, *states[:2], [tuple(map(int, rule.split("."))) for rule in rules.split(",")],
                        (each[0], states[2:]) if each else None))
    return answers


def differences(real, answer):
    """What differs, the flags that the model leaves open, and whether it leaves anything else open. That is only so
    after a flag that is open decided what a later instruction did."""
    if isinstance(answer, str):
        return [f"no answer: {answer}"], 0, False
    (raised, real), (expected, every, some, _, outcomes) = real, answer
    wrong = [f"exception: processor {raised}, model {expected}"] * (raised != expected)
    wrong += [f"{NAMES[i]}: processor {real[1 + i]:#x}, model {every[1 + i]:#x}" + (" (or more)" if every[1 + i] != some[1 + i] else "")
              for i in range(len(real) - 1) if every[1 + i] & ~real[1 + i] or real[1 + i] & ~some[1 + i]]
    if outcomes and not wrong:
        size, states = outcomes
        for i, name in enumerate(NAMES, 1):
            for at in range(0, 64, size):
                element = real[i] >> at & (1 << size) - 1
                if every[i] != some[i] and all(element != s[i] >> at & (1 << size) - 1 for s in states):
                    wrong.append(f"{name}: processor {real[i]:#x}, and its {size} bits from {at} are none of the model's outcomes")
    free = every[0] ^ some[0]
    wrong += [f"{name}: processor {int(bool(real[0] & bit))}, model {int(bool(every[0] & bit))}"
              for name, bit in FLAGS.items() if not free & bit and (real[0] ^ every[0]) & bit]
    return wrong, free, every[1:] != some[1:]


def show(state):
    names = " ".join(n for n, bit in FLAGS.items() if state[0] & bit) or "none"
    return f"flags {names}\n    " + " ".join(f"{name}={x:#x}" for name, x in zip(NAMES, state[1:]))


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
    lost = [(e, why) for e, n, why in missing if not n and e.first not in LEFT_OUT
            and not any(reason in why and may(e) for reason, may in NO_CASES.items())]
    for e, why in lost:
        print(f"DIFFERENCE in {e.form()}: {e} has no case\n  no case: {why}")
    print(f"{len(missing)} encodings of vector instructions have fewer than {count} cases:")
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
    p.add_argument("--count", type=int, default=500, help="cases for each form")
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
    names = a.form or [*FORMS, *VECTOR_FORMS]
    unknown = [n for n in names if n not in FORMS and n not in VECTOR_FORMS]
    if unknown or a.count < 1:
        raise HarnessError(f"no form {unknown[0]}; --list shows them" if unknown else "--count must be 1 or more")
    if not os.path.exists(a.oracle):
        raise HarnessError(f"there is no {a.oracle}: run `lake build` in {HERE}")
    cases, oracle, missing = [], os.path.abspath(a.oracle), []
    for n in names:
        if n in FORMS:
            rnd.seed(f"{a.seed}/{n}")  # so the cases of a form do not depend on which others run
            cases += [FORMS[n]() for _ in range(a.count)]
    with tempfile.TemporaryDirectory() as folder:
        program = build(a.cc, folder)
        processor, cpuid = about(program)
        held = held_to(oracle, processor, a.chip)
        each = max(8, a.count // 50)
        basic = next(int(leaf.split(".")[4], 16) for leaf in cpuid.split(",") if leaf.startswith("1.0."))
        avx = basic >> 27 & basic >> 28 & 1
        if not avx:
            print("no vectors are compared, since the processor has no AVX or the system does not enable it")
        for n in names:
            if avx and n in VECTOR_FORMS:
                more, few = vector_cases(oracle, held[0], cpuid, [n], each, a.seed)
                cases += more
                missing += few
        real = on_processor(program, cases)
    print(f"processor: {processor}\n"
          f"seed {a.seed}, {a.count} cases for each form, or {each} for each encoding of a vector form")
    if len(held) == 1:
        print("the model does not describe this family, so only the manual is compared")
    answers = [on_model(oracle, h, cpuid, cases) for h in held]
    bad = [report(h, names, cases, real, m, a.show) for h, m in zip(held, answers)]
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
