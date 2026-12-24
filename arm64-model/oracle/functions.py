#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare nested integer calls with A64.step on an ARM64 Mac or Linux host."""
import argparse
import itertools
import platform
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORACLE = HERE.parent / ".lake/build/bin/a64-functions"
# Keep the assembler independent of the model's encoder. Local forward
# labels also let the assembler determine the branch displacements.
ASM = {
    "a": "add x0, x0, x1",
    "s": "sub x0, x0, x1",
    "x": "eor x0, x0, x1",
    "f": "eor x0, x0, x0, lsl #13",
    "t": "add x0, x0, x0, lsl #2",
    "m": "sub x0, x0, x1, lsl #7",
    "c": """stp x29, x30, [sp, #-16]!
    mov x29, sp
    bl 1f
    add x0, x0, x1
    ldp x29, x30, [sp], #16
    ret
1:""",
}
EDGES = [0, 1, 2**63 - 1, 2**63, 2**64 - 1, 0xaaaaaaaaaaaaaaaa]


def programs(rng, count):
    # Identity, each instruction, consecutive calls, a deep stack, and
    # arithmetic on both sides of a call boundary. Never emit user input.
    fixed = ["", *ASM, "cc", "c" * 32, "acscxfcmt"]
    seen = set(fixed)
    while len(fixed) < count:
        ops = "".join(rng.choices("asxftmcc", k=rng.randint(2, 32)))
        if ops not in seen:
            fixed.append(ops)
            seen.add(ops)
    return fixed[:count]


def build(directory, ops):
    prefix = "_" if sys.platform == "darwin" else ""
    assembly = [".text", ".p2align 2"]
    declarations, rows = [], []
    for i, seq in enumerate(ops):
        name = f"example_{i}"
        label = prefix + name
        declarations += [f"extern uint64_t {name}(uint64_t, uint64_t);",
                         f"extern const unsigned char {name}_end[];"]
        rows.append(f'    {{"{seq or "-"}", {name}, {name}_end}},')
        assembly += [f".globl {label}", f"{label}:"]
        assembly += ["    " + ASM[op] for op in seq]
        assembly += ["    ret", f".globl {label}_end", f"{label}_end:"]
    if sys.platform != "darwin":
        assembly.append('.section .note.GNU-stack,"",%progbits')
    header = declarations + ["static const struct program programs[] = {"] + rows + ["};"]
    (directory / "programs.h").write_text("\n".join(header) + "\n", encoding="ascii")
    source = directory / "programs.S"
    source.write_text("\n".join(assembly) + "\n", encoding="ascii")
    binary = directory / "functions"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-I", directory,
                    HERE / "functions.c", HERE / "observe.S", source, "-o", binary], check=True)
    return binary


def inputs(rng, nprograms, count):
    for i in range(nprograms):
        yield f"{i} {count}\n"
        pairs = itertools.chain(itertools.product(EDGES, repeat=2),
                                ((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(count)))
        for j, (x, y) in enumerate(itertools.islice(pairs, count)):
            yield f"{x} {y} {j % 16}\n"


def check_cases(data, output, ops, count):
    # Lean checks the results against the inputs reported by the native runner.
    # Also check those inputs against the request. Two functions can have the
    # same step count, so a repeated trace could otherwise hide a missing one.
    requested = iter(data.splitlines())
    observed = iter(output.splitlines())
    for i, seq in enumerate(ops):
        if next(requested, None) != f"{i} {count}":
            raise RuntimeError(f"invalid request for function {i}")
        header = next(observed, "").split(" ", 2)
        if header[:2] != [seq or "-", str(count)]:
            raise RuntimeError(f"unexpected or missing trace for function {i}")
        for j in range(count):
            row = next(observed, "")
            request = next(requested, None)
            if request is None or not row.startswith(request + " "):
                raise RuntimeError(f"wrong inputs or missing observation for function {i}, case {j}")
    if next(observed, None) is not None or next(requested, None) is not None:
        raise RuntimeError("unexpected trailing cases")


def compare(binary, oracle, rng, ops, count):
    # Keep the processes separate. No model-produced bytes are executed.
    data = "".join(inputs(rng, len(ops), count))
    native = subprocess.run([binary], input=data, capture_output=True, text=True, timeout=120)
    if native.returncode:
        raise RuntimeError(f"native runner exited {native.returncode}: {native.stderr}")
    check_cases(data, native.stdout, ops, count)
    model = subprocess.run([oracle], input=native.stdout, capture_output=True, text=True, timeout=240)
    if model.returncode:
        print(model.stderr.strip(), file=sys.stderr)
        return 1 if "DIFFERENCE " in model.stderr else 2
    steps = sum(1 + len(seq) + 5 * seq.count("c") for seq in ops) * count
    expected = f"{len(ops)} functions, {len(ops)*count} cases, {steps} model steps: all agree"
    if model.stdout.strip() != expected:
        raise RuntimeError(f"expected {expected}, got {model.stdout!r}")
    print(expected)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--functions", type=int, default=64)
    parser.add_argument("--count", type=int, default=128, help="inputs per function")
    parser.add_argument("--oracle", type=Path, default=ORACLE)
    args = parser.parse_args()
    if platform.machine().lower() not in ("arm64", "aarch64") or sys.platform not in ("darwin", "linux"):
        parser.error("run on an ARM64 Mac or Linux machine")
    if not 1 <= args.functions <= 512 or not 1 <= args.count <= 4096 or args.count * args.functions > 131072:
        parser.error("use 1..512 functions, 1..4096 inputs and at most 131072 cases per run")
    rng = random.Random(args.seed)
    ops = programs(rng, args.functions)
    print(f"{sys.platform} {platform.machine()}, seed {args.seed}, "
          f"max depth {max(p.count('c') for p in ops)}", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        return compare(build(Path(tmp), ops), args.oracle, rng, ops, args.count)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        print(f"functions: {e}", file=sys.stderr)
        sys.exit(2)
