# SPDX-License-Identifier: Apache-2.0
"""Run with the two external images documented in FILE-SUM.md, addition first."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

from file_report import describe


def check(root, image, pair, claim, code, contains):
    source = root / "input"
    output = root / "output"
    source.write_bytes(pair)
    output.write_bytes(claim)
    actual = subprocess.run(
        [sys.executable, "-B", Path(__file__).with_name("file_report.py"), image, source, output],
        capture_output=True, text=True, timeout=220,
    )
    lines = (actual.stdout + actual.stderr).splitlines()
    results = [line for line in lines if line.startswith("arm64-macos | MODEL ONLY | ")]
    print(*results, sep="\n", flush=True)
    if code != 2 or (len(pair) == 2 and len(claim) <= 4):
        identity = (f"image SHA-256 {hashlib.sha256(image.read_bytes()).hexdigest()} "
                    f"input {pair.hex()} expected stdout {claim.hex() or '(empty)'} | ")
        contains = identity + contains
    if (actual.returncode != code or len(results) != 1 or contains not in results[0]
            or ("If exit completes normally" in actual.stdout) != (code != 2)):
        raise SystemExit(f"unexpected result for {image.name}, {pair.hex()}, {claim.hex()}: {lines}")


def protocol():
    for bad in [b"", b"agrees 510", b"wrongSum 510\n", b"agrees 0\n", b"wrongClaim 510\n",
                b"agrees 510\nunknown\n", b"wrongSum 511\n", b"wrongSum 00\n"]:
        try:
            describe(bad, b"\xff\xff", b"510\n")
        except ValueError:
            continue
        raise SystemExit(f"accepted invalid response {bad!r}")


def main(add, xor):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        good, other = root / "sum", root / "xor"
        for src, dest, digest in [
            (add, good, "a2418800b6c75c3bc1728bbab0edb35382a0efb817b25e79ba39bd6d7e861081"),
            (xor, other, "dc55255e0117fa4f7a8dbc01081f0e37fa5d39bbdda3dacb757319a6ce2d132c"),
        ]:
            with open(src, "rb") as stream:
                data = stream.read(215313)
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"wrong {dest.name} image")
            dest.write_bytes(data)
        high = bytes([255, 255])
        check(root, good, high[:1], b"510\n", 2, "two-byte input")
        check(root, good, high + b"x", b"510\n", 2, "exceeds 2 bytes")
        check(root, good, high, b"0510\n", 2, "expectation exceeds 4 bytes")
        broken = root / "truncated"
        broken.write_bytes(good.read_bytes()[:128])
        check(root, broken, high, b"510\n", 2,
              "INCONCLUSIVE | no validated output in the supported model")
        check(root, good, high, b"510\n", 0, "MATCH | modeled stdout 3531300a")
        check(root, good, high, b"510", 1, "WRONG EXPECTATION | modeled stdout 3531300a")
        check(root, good, high, b"511\n", 1, "WRONG EXPECTATION | modeled stdout 3531300a")
        check(root, good, high, b"", 1, "WRONG EXPECTATION | modeled stdout 3531300a")
        check(root, other, high, b"510\n", 1, "WRONG SUM | modeled stdout 300a")
        # Both operations give 3 here. A single success cannot identify the program.
        check(root, other, bytes([1, 2]), b"3\n", 0, "MATCH | modeled stdout 330a")
        print("PASS two matches, four mismatches, four inconclusive cases and eight protocol controls")


if __name__ == "__main__":
    protocol()
    main(*sys.argv[1:])
