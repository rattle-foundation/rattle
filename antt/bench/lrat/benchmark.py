# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Generate and check the ten-clause chain, counterexamples to XOR commutativity, and word equations."""

import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIDTHS = (8, 16, 32, 64, 128, 256)
INPUTS = (2, 3, 4, 6, 8, 10)
Clause = list[int]
Step = tuple[Clause, list[int]]


def chain() -> tuple[list[Clause], list[Step]]:
    clauses = [[1], *[[-i, i + 1] for i in range(1, 9)], [-9]]
    return clauses, [([], list(range(1, 11)))]


def gate(x: int, y: int, z: int) -> list[Clause]:
    """z = x XOR y. Row 2*a+b fixes z when x=a and y=b."""
    return [[x, y, -z], [x, -y, z], [-x, y, z], [-x, -y, -z]]


def mismatch(width: int) -> tuple[list[Clause], list[Step]]:
    """Assert that (x XOR y) and (y XOR x) differ at some bit."""
    if width < 1:
        raise ValueError("expected a positive width")
    clauses, differences = [], []
    for bit in range(width):
        x, y, left, right, diff = range(5 * bit + 1, 5 * bit + 6)
        clauses.extend(gate(x, y, left))
        clauses.extend(gate(y, x, right))
        clauses.extend(gate(left, right, diff))
        differences.append(diff)
    clauses.append(differences)

    steps: list[Step] = []

    def learn(clause: Clause, hints: list[int]) -> int:
        steps.append((clause, hints))
        return len(clauses) + len(steps)

    units = []
    for bit, diff in enumerate(differences):
        x, y = diff - 4, diff - 3
        start = 12 * bit + 1
        pairs = []
        for a in (0, 1):
            cases = []
            for b in (0, 1):
                # Under diff and this assignment, force both outputs and conflict.
                hints = [start + 2 * a + b, start + 4 + 2 * b + a, start + 8 + 3 * (a ^ b)]
                cases.append(learn([-diff, -x if a else x, -y if b else y], hints))
            pairs.append(learn([-diff, -x if a else x], cases))
        units.append(learn([-diff], pairs))
    learn([], units + [len(clauses)])
    return clauses, steps


def source(clauses: list[Clause], steps: list[Step], padding: int = 0) -> str:
    """Split long lists into blocks. Padding adds unused entries at the front or back."""
    if not steps or steps[-1][0] or any(not c for c, _ in steps[:-1]):
        raise ValueError("expected exactly one final empty clause")
    extra = ", Proof, add" if len(steps) > 1 else ""
    lines = [
        f"from std.Lrat use Formula, Sat, Valuation, finish, sound{extra}",
        "from std.Binary use Bin, b0, b1, b2",
        "from std.Bool use false, true",
        "from std.List use [], ◌∷◌",
        "from std.Path use refl",
        "",
        "abbrev n0 : Bin",
        "n0 = b0",
    ]
    limit = len(clauses) + len(steps)
    for i in range(1, limit + abs(padding)):
        parent, digit = divmod(i - 1, 2)
        lines.extend([f"abbrev n{i} : Bin", f"n{i} = b{digit + 1} n{parent}"])

    def literals(c):
        return "[ " + ", ".join(f"(n{abs(x)}, {'true' if x > 0 else 'false'})" for x in c) + " ]"

    def ids(hints):
        return "[ " + ", ".join(f"n{i}" for i in hints) + " ]"

    def chunks(name, kind, prefixes, end):
        for i in reversed(range(0, len(prefixes), 16)):
            block = prefixes[i:i + 16]
            lines.extend([f"abbrev {name}{i} : {kind}", f"{name}{i} ="])
            lines.extend(f"    {prefix}" for prefix in block)
            lines.append(f"    {end}" + (")" * len(block) if kind == "Proof" else ""))
            end = f"{name}{i}"
        return end

    entries = [f"(n{i}, {literals(c)}) ∷" for i, c in enumerate(clauses, 1)]
    unused = [f"(n{i}, [ (n1, true), (n1, false) ]) ∷" for i in range(limit, limit + abs(padding))]
    entries = unused + entries if padding > 0 else entries + unused
    db = chunks("db", "Formula", entries, "[]")
    additions = [f"add n{i} {literals(c)} {ids(h)} ("
                 for i, (c, h) in enumerate(steps[:-1], len(clauses) + 1)]
    proof = chunks("p", "Proof", additions, f"finish {ids(steps[-1][1])}")
    lines.extend([f"refutation : (v : Valuation) → Sat v {db} → ⊥",
                  f"refutation = sound {db} ({proof}) refl"])
    return "\n".join(lines) + "\n"


def equation(inputs: int) -> str:
    """The XOR of distinct words equals their XOR in the other order, by the tactic."""
    if inputs < 1:
        raise ValueError("expected at least one input")
    words = [f"x{i}" for i in range(inputs)]

    def xor(names):
        term = names[0]
        for name in names[1:]:
            term = f"(bit_xor {term} {name})"
        return term

    return "\n".join([
        "from Prim.Native.Nat use bit_xor, ℕ",
        "from native.BitEq use atom, by_bits",
        "from std.Path use refl, ◌≡◌",
        "",
        f"equation : ({' '.join(words)} : ℕ) → {xor(words)} ≡ {xor(words[::-1])}",
        f"equation {' '.join(words)} = by_bits (reify atom) refl",
    ]) + "\n"


def measure(antt: Path, text: str, timeout: float, native: bool = False) -> tuple[float, int, int]:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        lib = HERE.parents[1] / "lib"
        project = {"name": "bench", "mounts": {"std": str(lib)}}
        if native:
            project["mounts"]["native"] = str(lib / "native")
            project["native-extensions"] = ["nat"]
        (root / "antt-project.json").write_text(json.dumps(project), encoding="utf-8")
        (root / "src").mkdir()
        module = root / "src" / "Lib.antt"
        module.write_text(text, encoding="utf-8")
        start = time.perf_counter()
        subprocess.run([antt, "check", "--no-cache", module], timeout=timeout, check=True,
                       stdout=subprocess.DEVNULL)
        seconds = time.perf_counter() - start

        # A separate report distinguishes the reduction from reading the imports.
        report = subprocess.check_output([antt, "report", "--no-cache", module], timeout=timeout)
        data = json.loads(report)
        decl = data["declarations"][-1]
        # The word equations rest on the 'nat' extension, so their trust is never clean.
        if (data["verdict"] != "accepted" or not (native or data["trust"]["clean"])
                or decl["name"] != ("equation" if native else "refutation")
                or not decl["kernel_checked"]):
            raise ValueError("expected a kernel check of the last theorem")
        return seconds, decl["steps"]["kernel"], decl["counters"]["kernel_micros"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--antt", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120, help="seconds per invocation")
    parser.add_argument("--control", action="store_true", help="also measure extra lookup work")
    args = parser.parse_args()
    cases = [("chain", chain(), 0)]
    cases.extend((str(w), mismatch(w), 0) for w in WIDTHS)
    if args.control:
        cases.extend([("64-back", mismatch(64), -768), ("64-front", mismatch(64), 768)])
    print("case,clauses,steps,hints,check_seconds,kernel_steps,kernel_us", flush=True)
    for name, (clauses, steps), padding in cases:
        text = source(clauses, steps, padding)
        seconds, cost, micros = measure(args.antt.resolve(), text, args.timeout)
        hints = sum(len(ids) for _, ids in steps)
        print(name, len(clauses) + abs(padding), len(steps), hints, f"{seconds:.6f}", cost,
              micros, sep=",", flush=True)
    print("inputs,rows,check_seconds,kernel_steps,kernel_us", flush=True)
    for inputs in INPUTS:
        seconds, cost, micros = measure(args.antt.resolve(), equation(inputs), args.timeout, True)
        print(inputs, 2 ** inputs, f"{seconds:.6f}", cost, micros, sep=",", flush=True)


if __name__ == "__main__":
    main()
