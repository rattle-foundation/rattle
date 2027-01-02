# SPDX-License-Identifier: Apache-2.0
"""Run with the two external images documented in FILE-SUM.md, addition first."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from file_report import describe


def check(root, image, pair, claim, code, contains, require_add=False, *, lookup=False):
    source = root / "input"
    output = root / "output"
    source.write_bytes(pair)
    output.write_bytes(claim)
    options = ["--require-digit-pair"] if lookup else ["--require-add"] if require_add else []
    actual = subprocess.run(
        [sys.executable, "-B", Path(__file__).with_name("file_report.py"), *options, image, source, output],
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
            or ("ADD required" in results[0]) != require_add
            or ("ADD and digit pair required" in results[0]) != lookup
            or ("If exit completes normally" in actual.stdout) != (code != 2)):
        raise SystemExit(f"unexpected result for {image.name}, {pair.hex()}, {claim.hex()}: {lines}")


def check_lookup(root, good):
    # 100 has two identical last digits. Reading the first zero twice
    # passes the addition check, but it is not the second transfer.
    equal = bytes([50, 50])
    yes = "MATCH | modeled stdout 3130300a | ADD and two digit transfers validated"
    no = "INCONCLUSIVE | no validated three-digit table path"
    check(root, good, equal, b"100\n", 0, yes, lookup=True)
    check(root, good, bytes([49, 50]), b"99\n", 2, no, lookup=True)
    check(root, good, bytes([217, 169]), b"386\n", 0,
          "MATCH | modeled stdout 3338360a | ADD and two digit transfers validated",
          lookup=True)
    check(root, good, bytes([217, 169]), b"368\n", 1,
          "WRONG EXPECTATION | modeled stdout 3338360a | ADD and two digit transfers validated",
          lookup=True)
    changed = root / "repeated-zero"
    image = bytearray(good.read_bytes())
    if image[0x16174:0x16178] != bytes.fromhex("210080d2"):
        raise SystemExit("expected MOVZ X1, #1")
    image[0x16174] = 1  # MOVZ X1, #0
    changed.write_bytes(image)
    check(root, changed, equal, b"100\n", 0, "MATCH | modeled stdout 3130300a | ADD path validated", True)
    check(root, changed, equal, b"100\n", 2, no, lookup=True)


def protocol():
    for bad in [b"", b"agrees 510", b"wrongSum 510\n", b"agrees 0\n", b"wrongClaim 510\n",
                b"agrees 510\nunknown\n", b"wrongSum 511\n", b"wrongSum 00\n"]:
        try:
            describe(bad, b"\xff\xff", b"510\n")
        except ValueError:
            continue
        raise SystemExit(f"accepted invalid response {bad!r}")


class Protocol(unittest.TestCase):
    def test_rejects_malformed_or_contradictory_output(self):
        protocol()

    def test_modes_cannot_be_substituted(self):
        for mode, reply in [(True, b"agrees 3\n"), (False, b"add 3\n"),
                            (True, b"add 4\n"), (True, b"add 03\n")]:
            with self.assertRaises(ValueError):
                describe(reply, b"\x01\x02", b"3\n", mode)

    def test_digit_pair_needs_its_own_three_digit_reply(self):
        pair = bytes([50, 50])
        for reply in [b"agrees 100\n", b"add 100\n", b"noPath\n", b"lookup 101\n",
                      b"lookup 0100\n", b"lookup 100", b"lookup 100\nnoLookup\n"]:
            with self.assertRaises(ValueError):
                describe(reply, pair, b"100\n", lookup=True)
        for mode in [False, True]:
            with self.assertRaises(ValueError):
                describe(b"lookup 100\n", pair, b"100\n", mode)
        with self.assertRaises(ValueError):
            describe(b"lookup 99\n", bytes([49, 50]), b"99\n", lookup=True)
        for reply, claim, code in [(b"lookup 100\n", b"100\n", 0),
                                   (b"lookup 100\n", b"101\n", 1),
                                   (b"noLookup\n", b"100\n", 2)]:
            self.assertEqual(describe(reply, pair, claim, lookup=True)[0], code)

    def test_status_requires_a_validated_path(self):
        for reply, claim, status in [(b"noPath\n", b"3\n", 2), (b"add 3\n", b"3", 1),
                                    (b"add 3\n", b"3\n", 0)]:
            self.assertEqual(describe(reply, bytes([1, 2]), claim, True)[0], status)

    def test_predicting_the_wrong_sum_cannot_turn_it_into_a_match(self):
        self.assertEqual(describe(b"wrongSum 0\n", bytes([255, 255]), b"0\n"),
                         (1, "WRONG SUM | modeled stdout 300a"))


def check_addresses(root, good):
    # Keep both LDRBs. Replace ADD X0,X9,X17 with MOV X0,X9 so that
    # the second load reads the first byte again.
    image = bytearray(good.read_bytes())
    if image[0xc1c4:0xc1c8] != bytes.fromhex("2001118b"):
        raise SystemExit("expected ADD X0,X9,X17")
    image[0xc1c4:0xc1c8] = bytes.fromhex("e00309aa")
    repeated = root / "repeated-address"
    repeated.write_bytes(image)
    equal = bytes([1, 1])
    check(root, good, equal, b"2\n", 0, "MATCH | modeled stdout 320a | ADD path validated", True)
    check(root, repeated, equal, b"2\n", 0, "MATCH | modeled stdout 320a")
    check(root, repeated, equal, b"2\n", 2, "INCONCLUSIVE | no validated addition path", True)
    check(root, repeated, bytes([1, 2]), b"3\n", 1, "WRONG SUM | modeled stdout 320a")
    check(root, repeated, bytes([1, 2]), b"3\n", 2, "INCONCLUSIVE | no validated addition path", True)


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
        check_addresses(root, good)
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
        check(root, good, high, b"510\n", 0, "MATCH | modeled stdout 3531300a | ADD path validated", True)
        check(root, good, bytes([1, 2]), b"3\n", 0, "MATCH | modeled stdout 330a | ADD path validated", True)
        check(root, other, bytes([1, 2]), b"3\n", 2, "INCONCLUSIVE | no validated addition path", True)
        # Swap the sources of the two masks. The sum stays the same.
        swapped = root / "swapped"
        image = bytearray(good.read_bytes())
        image[0xcf90], image[0xcf94] = 0x31, 0x08
        swapped.write_bytes(image)
        check(root, swapped, bytes([1, 2]), b"3\n", 0, "MATCH | modeled stdout 330a")
        check(root, swapped, bytes([1, 2]), b"3\n", 2, "INCONCLUSIVE | no validated addition path", True)
        # Both bytes still arrive at ADD for 01 02, even if a load or the
        # saved first byte is replaced with a constant. Never execute
        # these modified images on the host.
        for offset, word in [
            (0xc184, 0xd2800029),  # first LDRB -> MOVZ X9, #1
            (0xc1cc, 0xd2800049),  # second LDRB -> MOVZ X9, #2
            (0xc1c0, 0xd2800038),  # MOV X11,X17 -> MOVZ X24, #1
        ]:
            changed = root / f"constant-{offset:x}"
            image = bytearray(good.read_bytes())
            image[offset:offset+4] = word.to_bytes(4, "little")
            changed.write_bytes(image)
            check(root, changed, bytes([1, 2]), b"3\n", 0, "MATCH | modeled stdout 330a")
            check(root, changed, bytes([1, 2]), b"3\n", 2, "INCONCLUSIVE | no validated addition path", True)
        check_lookup(root, good)
        print("PASS 32 file checks and eight protocol controls")


if __name__ == "__main__":
    protocol()
    main(*sys.argv[1:])
