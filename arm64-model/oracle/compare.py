#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# Derived from compare.py by roscopeco (rattle/compiler/backend/arm64/model/tests/,
# branch arm64-verified of https://github.com/roscopeco/rattle, Apache 2.0): the
# edge values, the way a case is laid out for cpu.c, and the idea of running every
# case on a processor and then on a model. That version asks an AnTT model; this one
# asks the Lean model of this folder's parent through `a64-oracle` (Main.lean).
"""Runs A64 instructions on this processor (cpu.c) and on the Lean model, and compares.

    compare.py [--count N] [--seed S] [--form NAME ...] [--cc CC] [--emulator CMD]
               [--oracle PATH] [--show K] [--list]

For each form (one mnemonic with one operand shape, say `adds_ext`) it makes N random
cases from the seed, runs them all through cpu.c in one process, steps the model on the
same starting state, and compares pc, NZCV, the registers x0 to x29 and the 256 bytes of
data. It prints a count per form and, for the first difference, the instruction word, its
text, the state before and both states after. Exit status: 0 when every case agrees,
1 when one differs or the model does not decode a word, 2 when the harness itself fails
(a build, a program that is not there, output that cannot be read, or the processor stopped
on a case).

`--emulator` runs cpu.c under an emulator such as qemu-aarch64-static. That is a way to
get the harness working on a machine of another architecture and is no evidence about
hardware: the report says so.
"""
import argparse, os, platform, random, shlex, subprocess, sys, tempfile, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
USABLE = [i for i in range(30) if i != 18]  # x18 is the platform register and cpu.c zeroes it; x30 is its link
ANY = USABLE + [31]                         # where register 31 is XZR
EDGE = [0, 1, 2, 3, 63, 64, 127, 128, 255, 2**31 - 1, 2**31, 2**32 - 1, 2**32,
        2**63 - 1, 2**63, 2**63 + 1, 2**64 - 1, 2**64 - 2]
M64 = 2**64 - 1
PAD = "0" * 32  # a vector register, which cpu.c wants and no case here uses
rnd = random.Random()


def value():
    return rnd.choice([rnd.choice(EDGE), rnd.getrandbits(64), rnd.getrandbits(rnd.randrange(1, 65))])


def amount(width):
    """A shift amount: the ends, the half, the width itself minus one, or any."""
    return rnd.choice([0, 1, width // 2, width - 1, rnd.randrange(width)])


class Case:
    def __init__(self, form, word, text, x, nzcv):
        self.form, self.word, self.text, self.x, self.nzcv = form, word, text, x, nzcv


def blank():
    """x0..x29 as cpu.c reads them: hex values, `D+n` for n bytes into the data, `C+n` for slot n of the code."""
    x = [f"{value():x}" for _ in range(30)]
    if rnd.random() < .2:  # two registers with one value, so that aliasing shows
        x[rnd.choice(USABLE)] = x[rnd.choice(USABLE)]
    return x


def xr(r, sp=False):
    return "sp" if r == 31 and sp else "xzr" if r == 31 else f"x{r}"


FORMS = {}


def form(name):
    def add(fn):
        FORMS[name] = fn
        return fn
    return add


def sum_imm(mnemonic, base, flags):
    def make():
        x = blank()
        rd = rnd.choice(ANY if flags else USABLE)  # 31 as Rd of ADD or SUB is SP, which cpu.c cannot observe
        rn = rnd.choice(ANY)                        # 31 as Rn is SP, which compare.py reads from the processor first
        imm = rnd.choice([0, 1, 4095, 2048, 255, rnd.getrandbits(12)])
        if rn != 31 and rnd.random() < .5:  # make the carry and the overflow likely: Rn near a boundary
            x[rn] = f"{rnd.choice([M64, 2**63 - 1, 2**63, imm, (-imm) & M64, (-imm - 1) & M64, (2**63 - imm) & M64]):x}"
        return Case(mnemonic + "_imm", base | imm << 10 | rn << 5 | rd,
                    f"{mnemonic} {xr(rd)}, {xr(rn, True)}, #{imm}", x, rnd.randrange(16))
    return make


def sum_reg(mnemonic, base, flags):
    def make():
        x = blank()
        rd, rn, rm = rnd.choice(ANY), rnd.choice(ANY), rnd.choice(ANY)
        amt = amount(64)
        word = base | rm << 16 | amt << 10 | rn << 5 | rd
        pair_boundary(x, rn, rm, amt)
        return Case(mnemonic + "_reg", word, f"{mnemonic} {xr(rd)}, {xr(rn)}, {xr(rm)}, lsl #{amt}", x, rnd.randrange(16))
    return make


def pair_boundary(x, rn, rm, amt):
    """Half the time, Rn and Rm (shifted) are a pair that carries or overflows exactly at the edge."""
    if rnd.random() < .5 and 31 not in (rn, rm) and rn != rm:
        b = rnd.choice([1, M64, 2**63, 2**63 - 1, rnd.getrandbits(64)])
        x[rm] = f"{b >> amt:x}"
        a = rnd.choice([(-b) & M64, (-b - 1) & M64, (b - 1) & M64, (2**64 - b + 2**63) & M64, b])
        x[rn] = f"{a:x}"


def logic_reg(mnemonic, base):
    def make():
        x = blank()
        rd, rn, rm = rnd.choice(ANY), rnd.choice(ANY), rnd.choice(ANY)
        amt = amount(64)
        return Case(mnemonic + "_reg", base | rm << 16 | amt << 10 | rn << 5 | rd,
                    f"{mnemonic} {xr(rd)}, {xr(rn)}, {xr(rm)}, lsl #{amt}", x, rnd.randrange(16))
    return make


def logic_imm(mnemonic, base, flags):
    def make():
        x = blank()
        while True:  # a bitmask immediate: the others are reserved and the processor stops on them
            n, immr, imms = rnd.randrange(2), rnd.randrange(64), rnd.randrange(64)
            comb = n << 6 | (~imms & 63)
            if comb < 2:
                continue
            levels = (1 << comb.bit_length() - 1) - 1
            if imms & levels != levels:
                break
        rd = rnd.choice(ANY if flags else USABLE)  # 31 as Rd of AND, ORR, EOR is SP
        rn = rnd.choice(ANY)
        return Case(mnemonic + "_imm", base | n << 22 | immr << 16 | imms << 10 | rn << 5 | rd,
                    f"{mnemonic} {xr(rd)}, {xr(rn)}, #bitmask(N={n}, immr={immr}, imms={imms})", x, rnd.randrange(16))
    return make


EXT = ["uxtb", "uxth", "uxtw", "uxtx", "sxtb", "sxth", "sxtw", "sxtx"]


def sum_ext(mnemonic, base, flags):
    def make():
        x = blank()
        rd = rnd.choice(ANY if flags else USABLE)
        rn, rm = rnd.choice(ANY), rnd.choice(ANY)
        opt, amt = rnd.randrange(8), rnd.randrange(5)
        return Case(mnemonic + "_ext", base | rm << 16 | opt << 13 | amt << 10 | rn << 5 | rd,
                    f"{mnemonic} {xr(rd)}, {xr(rn, True)}, {xr(rm)}, {EXT[opt]} #{amt}", x, rnd.randrange(16))
    return make


# name, shifted-register opcode byte, immediate opcode byte, whether it sets NZCV
for name, reg_op, imm_op, flags in [("add", 0x8B, 0x91, 0), ("adds", 0xAB, 0xB1, 1), ("sub", 0xCB, 0xD1, 0), ("subs", 0xEB, 0xF1, 1)]:
    FORMS[name + "_imm"] = sum_imm(name, imm_op << 24, flags)
    FORMS[name + "_reg"] = sum_reg(name, reg_op << 24, flags)
    FORMS[name + "_ext"] = sum_ext(name, reg_op << 24 | 0x200000, flags)
for name, op in [("and", 0x8A), ("orr", 0xAA), ("eor", 0xCA), ("ands", 0xEA)]:
    FORMS[name + "_reg"] = logic_reg(name, op << 24)
    FORMS[name + "_imm"] = logic_imm(name, {"and": 0x92000000, "orr": 0xB2000000, "eor": 0xD2000000, "ands": 0xF2000000}[name], name == "ands")


def imm16():
    return rnd.choice([0, 1, 0x7FFF, 0x8000, 0xFFFF, rnd.getrandbits(16)])


@form("movz")
def movz():
    rd, hw, i = rnd.choice(ANY), rnd.randrange(4), imm16()
    return Case("movz", 0xD2800000 | hw << 21 | i << 5 | rd, f"movz {xr(rd)}, #{i:#x}, lsl #{16 * hw}", blank(), rnd.randrange(16))


@form("movk")
def movk():
    rd, hw, i = rnd.choice(ANY), rnd.randrange(4), imm16()
    return Case("movk", 0xF2800000 | hw << 21 | i << 5 | rd, f"movk {xr(rd)}, #{i:#x}, lsl #{16 * hw}", blank(), rnd.randrange(16))


def load_store(mnemonic, base):
    def make():
        x = blank()
        rt, rn = rnd.choice(ANY), rnd.choice(USABLE)  # 31 as the base is SP, whose memory the model does not have
        at = rnd.choice([0, 8, 16, 248, rnd.randrange(249), rnd.randrange(31) * 8])  # also unaligned
        off = rnd.choice([0, 1, 4095, 2048, rnd.randrange(4096)]) * 8  # the base may lie before the data, as in pair()
        x[rn] = f"D+{at - off}"
        return Case(mnemonic, base | off // 8 << 10 | rn << 5 | rt, f"{mnemonic} {xr(rt)}, [{xr(rn)}, #{off}]", x, rnd.randrange(16))
    return make


FORMS["ldr"] = load_store("ldr", 0xF9400000)
FORMS["str"] = load_store("str", 0xF9000000)


def pair(mnemonic, load, idx):
    suffix = {1: "post", 2: "off", 3: "pre"}[idx]

    def make():
        x = blank()
        rn = rnd.choice(USABLE)
        while True:  # not the unpredictable cases: writeback onto a transfer register, and LDP into one register twice
            rt, rt2 = rnd.choice(ANY), rnd.choice(ANY)
            if not (idx != 2 and rn in (rt, rt2)) and not (load and rt == rt2):
                break
        imm7 = rnd.choice([0, 1, -1, 63, -64, rnd.randrange(-64, 64)])
        at = rnd.choice([0, 8, 240, rnd.randrange(241), rnd.randrange(31) * 8])  # also unaligned
        off = imm7 * 8
        base = at if idx == 1 else at - off
        x[rn] = f"D+{base}"
        text = {1: f"[{xr(rn)}], #{off}", 2: f"[{xr(rn)}, #{off}]", 3: f"[{xr(rn)}, #{off}]!"}[idx]
        return Case(f"{mnemonic}_{suffix}", 0xA8000000 | idx << 23 | load << 22 | (imm7 & 0x7F) << 15 | rt2 << 10 | rn << 5 | rt,
                    f"{mnemonic} {xr(rt)}, {xr(rt2)}, {text}", x, rnd.randrange(16))
    return make


for idx, how in ((1, "post"), (2, "off"), (3, "pre")):
    FORMS[f"ldp_{how}"] = pair("ldp", 1, idx)
    FORMS[f"stp_{how}"] = pair("stp", 0, idx)


def branch_offset():
    """A branch distance in instructions, never 0 (a loop) or 1 (which is the fall-through)."""
    while True:
        o = rnd.choice([-1, 2, -200, 200, rnd.randrange(-200, 201)])
        if o not in (0, 1):
            return o


@form("b")
def b():
    o = branch_offset()
    return Case("b", 0x14000000 | o % 2**26, f"b #{o * 4}", blank(), rnd.randrange(16))


@form("bl")
def bl():
    o = branch_offset()
    return Case("bl", 0x94000000 | o % 2**26, f"bl #{o * 4}", blank(), rnd.randrange(16))


@form("ret")
def ret():
    x = blank()
    rn = rnd.choice(USABLE)
    x[rn] = f"C+{rnd.choice([i for i in range(500) if i != 256])}"
    return Case("ret", 0xD65F0000 | rn << 5, f"ret {xr(rn)}", x, rnd.randrange(16))


CONDS = "eq ne cs cc mi pl vs vc hi ls ge lt gt le al nv".split()


@form("b_cond")
def b_cond():
    o, c = branch_offset(), rnd.randrange(16)
    return Case("b_cond", 0x54000000 | o % 2**19 << 5 | c, f"b.{CONDS[c]} #{o * 4}", blank(), rnd.randrange(16))


def compare_branch(mnemonic, base):
    def make():
        x = blank()
        rt, o = rnd.choice(ANY), branch_offset()
        if rt != 31 and rnd.random() < .5:
            x[rt] = rnd.choice(["0", "1", "100000000", "ffffffff00000000"])
        return Case(mnemonic, base | o % 2**19 << 5 | rt, f"{mnemonic} {xr(rt)}, #{o * 4}", x, rnd.randrange(16))
    return make


FORMS["cbz"] = compare_branch("cbz", 0xB4000000)
FORMS["cbnz"] = compare_branch("cbnz", 0xB5000000)


def test_branch(mnemonic, base):
    def make():
        x = blank()
        rt, o = rnd.choice(ANY), branch_offset()
        bit = rnd.choice([0, 1, 31, 32, 63, rnd.randrange(64)])
        if rt != 31:  # the tested bit is zero or one with equal odds
            v = int(x[rt], 16) & ~(1 << bit) | rnd.getrandbits(1) << bit
            x[rt] = f"{v:x}"
        r = f"w{rt}" if bit < 32 and rt != 31 else "wzr" if bit < 32 else xr(rt)
        return Case(mnemonic, base | bit >> 5 << 31 | (bit & 31) << 19 | o % 2**14 << 5 | rt,
                    f"{mnemonic} {r}, #{bit}, #{o * 4}", x, rnd.randrange(16))
    return make


FORMS["tbz"] = test_branch("tbz", 0x36000000)
FORMS["tbnz"] = test_branch("tbnz", 0x37000000)

PROBE_WORD = 0x910003E0  # add x0, sp, #0: SP is the processor's own, which the model gets as the case's SP


def hexline(case, x):
    return f"{case.word:x} {case.nzcv:x} " + " ".join(x + [PAD] * 32)


def build_cpu(cc, workdir):
    out = os.path.join(workdir, "cpu")
    cmd = shlex.split(cc) + ["-O1"]
    if platform.system() != "Darwin":
        cmd += ["-I", os.path.join(HERE, "linux")]  # cpu.c is Mac code; this folder has what makes it build as it is
    cmd += ["-o", out, os.path.join(HERE, "cpu.c")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise HarnessError("cpu.c did not build:\n" + " ".join(cmd) + "\n" + r.stderr[-3000:])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--count", type=int, default=200, help="cases per form")
    ap.add_argument("--seed", type=int, default=int(os.environ.get("SEED", "1")))
    ap.add_argument("--form", nargs="*", help="only these forms")
    ap.add_argument("--cc", default=os.environ.get("CC", "cc"), help="C compiler command for cpu.c")
    ap.add_argument("--emulator", default="", help="command that runs cpu, e.g. qemu-aarch64-static")
    ap.add_argument("--oracle", default=os.path.join(HERE, "..", ".lake", "build", "bin", "a64-oracle"))
    ap.add_argument("--show", type=int, default=1, help="how many differences to print in full")
    ap.add_argument("--list", action="store_true", help="list the forms and stop")
    a = ap.parse_args()
    if a.list:
        print("\n".join(FORMS))
        return 0
    names = a.form or list(FORMS)
    for n in names:
        if n not in FORMS:
            raise HarnessError(f"no form {n}; --list shows them")
    if not os.access(a.oracle, os.X_OK):
        raise HarnessError(f"there is no model executable at {a.oracle}: lake build a64-oracle")
    rnd.seed(a.seed)
    cases = []
    for n in names:
        rnd.seed(f"{a.seed}/{n}")  # a form's cases do not depend on which other forms run
        cases += [FORMS[n]() for _ in range(a.count)]
    probe = Case("probe", PROBE_WORD, "add x0, sp, #0", ["0"] * 30, 0)
    with tempfile.TemporaryDirectory() as t:
        cpu = build_cpu(a.cc, t)
        r = subprocess.run(shlex.split(a.emulator) + [cpu], input="\n".join(hexline(c, c.x) for c in [probe] + cases) + "\n",
                           text=True, capture_output=True)
        out = r.stdout.splitlines()
        if len(out) != len(cases) + 1:
            at = len(out)
            bad = ([probe] + cases)[at] if at < len(cases) + 1 else None
            print(f"the processor stopped after {at} of {len(cases) + 1} cases (status {r.returncode}); the next was",
                  f"{bad.word:08x} {bad.text}" if bad else "none", r.stderr[-500:], sep="\n")
            return 2
        sp = int(out[0].split()[35], 16)  # x0 after the probe
        rows = []
        for c, line in zip(cases, out[1:]):
            f = line.split()
            word, pc, data, after_pc, nzcv = (int(v, 16) for v in f[:5])
            assert word == c.word
            rows.append(dict(case=c, pc=pc, data=data, after_pc=after_pc, nzcv=nzcv, before=f[5:35], after=f[35:65], bytes=f[129]))
        model_in = "\n".join(f"{r['case'].word:x} {r['pc']:x} {r['data']:x} {sp:x} {r['case'].nzcv:x} " + " ".join(r["before"]) for r in rows) + "\n"
        m = subprocess.run([a.oracle], input=model_in, text=True, capture_output=True)
        if m.returncode or len(m.stdout.splitlines()) != len(rows):
            print("the model run failed:", m.returncode, m.stderr[-1500:], m.stdout[-500:])
            return 2
    tally = {n: [0, 0] for n in names}  # agree, differ
    shown = 0
    first = None
    for row, line in zip(rows, m.stdout.splitlines()):
        c = row["case"]
        head, _, view = line.partition(" | ")
        g = head.split()
        if len(g) == 2 and g[1] == "none":
            diffs = ["the model does not decode this word"]
            mine = None
        else:
            mine = dict(pc=int(g[1], 16), nzcv=int(g[2], 16), x=[int(v, 16) for v in g[3:33]], bytes=g[33])
            diffs = []
            if mine["pc"] != row["after_pc"]:
                diffs.append(f"pc: processor {row['after_pc']:#x}, model {mine['pc']:#x}")
            if mine["nzcv"] != row["nzcv"]:
                diffs.append(f"NZCV: processor {row['nzcv']:04b}, model {mine['nzcv']:04b}")
            for i in range(30):
                if mine["x"][i] != int(row["after"][i], 16):
                    diffs.append(f"x{i}: processor {int(row['after'][i], 16):#x}, model {mine['x'][i]:#x}")
            if mine["bytes"] != row["bytes"]:
                at = next(i for i in range(256) if mine["bytes"][2 * i:2 * i + 2] != row["bytes"][2 * i:2 * i + 2])
                diffs.append(f"data[{at}]: processor {row['bytes'][2 * at:2 * at + 2]}, model {mine['bytes'][2 * at:2 * at + 2]}")
        tally[c.form][1 if diffs else 0] += 1
        if diffs and shown < a.show:
            shown += 1
            first = first or c.form
            before = " ".join(f"x{i}={int(v, 16):#x}" for i, v in enumerate(row["before"]) if i != 18)
            print(f"DIFFERENCE in {c.form}: word {c.word:08x}  {c.text}\n  model decodes it as: {view or 'nothing'}"
                  f"\n  before: NZCV {c.nzcv:04b}, pc {row['pc']:#x}, sp {sp:#x}, data at {row['data']:#x}\n    {before}")
            print(f"  processor after: pc {row['after_pc']:#x}, NZCV {row['nzcv']:04b}\n    "
                  + " ".join(f"x{i}={int(v, 16):#x}" for i, v in enumerate(row["after"]) if i != 18))
            if mine:
                print(f"  model after: pc {mine['pc']:#x}, NZCV {mine['nzcv']:04b}\n    "
                      + " ".join(f"x{i}={v:#x}" for i, v in enumerate(mine["x"]) if i != 18))
            print("  differs in: " + "; ".join(diffs[:6]))
    total = sum(sum(v) for v in tally.values())
    bad = sum(v[1] for v in tally.values())
    print(f"seed {a.seed}, {'emulator ' + a.emulator if a.emulator else 'native'}: {total - bad} of {total} cases agree")
    print(f"  SP read as an operand in {sum(', sp' in c.text or ' sp,' in c.text for c in cases)} cases (the processor's own SP, {sp:#x}), XZR in "
          f"{sum('xzr' in c.text for c in cases)}")
    for n, (ok, no) in tally.items():
        print(f"  {n:10} {ok:5} agree" + (f", {no} differ" if no else ""))
    return 1 if bad else 0


class HarnessError(Exception):
    """The harness itself failed (not a case): exit status 2."""


if __name__ == "__main__":
    try:
        sys.exit(main())
    except HarnessError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except Exception:  # Python's own exit status for these is 1, which says that a case differs
        traceback.print_exc()
        sys.exit(2)
