# SPDX-License-Identifier: Apache-2.0
"""Check a single image, two-byte file and stdout expectation in the Darwin model."""
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
SCOPE = "arm64-macos | MODEL ONLY"
ASSUMPTIONS = (
    "Assumes A64 semantics, preferred mapping, initial state, bindings, scripted host calls "
    "and the exit contract. No claim about source, other inputs, native execution or delivery."
)


def snapshot(path, limit, label):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"{label} must be a regular file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{label} exceeds {limit} bytes")
    return data


def describe(reply, pair, claim, require_add=False, *, lookup=False):
    if lookup:
        if reply == b"noLookup\n":
            return 2, "INCONCLUSIVE | no validated three-digit table path"
        total = sum(pair)
        number = str(total).encode("ascii")
        if not 100 <= total <= 510 or reply != b"lookup " + number + b"\n":
            raise ValueError("unexpected digit pair reply")
        line = number + b"\n"
        match = line == claim
        text = "MATCH" if match else "WRONG EXPECTATION"
        return (0 if match else 1), (
            f"{text} | modeled stdout {line.hex()} | ADD and two digit transfers validated"
        )
    if require_add:
        if reply == b"noPath\n":
            return 2, "INCONCLUSIVE | no validated addition path"
        number = str(sum(pair)).encode("ascii")
        if reply != b"add " + number + b"\n":
            raise ValueError("unexpected addition path reply")
        line = number + b"\n"
        match = line == claim
        text = "MATCH" if match else "WRONG EXPECTATION"
        return (0 if match else 1), f"{text} | modeled stdout {line.hex()} | ADD path validated"

    if reply == b"unknown\n":
        return 2, "INCONCLUSIVE | no validated output in the supported model"
    match = re.fullmatch(rb"(agrees|wrongSum|wrongClaim) (0|[1-9][0-9]{0,2})\n", reply)
    if not match or int(match[2]) > 510:
        raise ValueError("unexpected checker output")
    line = match[2] + b"\n"
    if int(match[2]) != sum(pair):
        tag, text = b"wrongSum", "WRONG SUM"
    elif line != claim:
        tag, text = b"wrongClaim", "WRONG EXPECTATION"
    else:
        tag, text = b"agrees", "MATCH"
    if tag != match[1]:
        raise ValueError("inconsistent checker output")
    return (0 if tag == b"agrees" else 1), f"{text} | modeled stdout {line.hex()}"


def main(args):
    require_add = args[:1] == ["--require-add"]
    lookup = args[:1] == ["--require-digit-pair"]
    if require_add or lookup:
        args = args[1:]
    if len(args) != 3 or args[0].startswith("--"):
        print("usage: python3 darwin/probes/file_report.py [--require-add | --require-digit-pair] IMAGE INPUT EXPECTED", file=sys.stderr)
        return 2
    mode = "lookup" if lookup else "add" if require_add else "output"
    subject = SCOPE + {"lookup": " | ADD and digit pair required", "add": " | ADD required", "output": ""}[mode]
    try:
        image = snapshot(args[0], 1024 * 1024, "image")
        pair = snapshot(args[1], 2, "input")
        claim = snapshot(args[2], 4, "expectation")
        if len(pair) != 2:
            raise ValueError("expected a two-byte input")
        subject += (f" | image SHA-256 {hashlib.sha256(image).hexdigest()} "
                    f"input {pair.hex()} expected stdout {claim.hex() or '(empty)'}")
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp) / name for name in ("image", "pair.bin", "expected")]
            for path, data in zip(files, (image, pair, claim)):
                path.write_bytes(data)
            # Refresh the imported proofs and axiom audit before using lake env.
            subprocess.run(["lake", "build", "Darwin.Axioms"], cwd=ROOT,
                           stdout=sys.stderr, check=True)
            result = subprocess.run(
                ["lake", "env", "lean", "-DwarningAsError=true", "--run",
                 "darwin/probes/file_report.lean", mode, *files],
                cwd=ROOT, stdout=subprocess.PIPE, check=True,
            )
            code, text = describe(result.stdout, pair, claim, require_add, lookup=lookup)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"{subject} | INCONCLUSIVE | {exc}", file=sys.stderr)
        return 2
    print(f"{subject} | {text}")
    if code != 2:
        print("All positive splits of the modeled line reach an exit request. "
              "If exit completes normally, status is zero.")
        print(ASSUMPTIONS)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
