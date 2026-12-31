# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""Thirteen small programs: each tests, proves and prints what its page says, and each planted mistake is refused.

Run: python3 -B -m unittest discover -s rattle/examples/programs -v
     RATTLE_COMPILER=/path/to/rattle-x86_64-linux python3 -B -m unittest discover -s rattle/examples/programs -v
Without RATTLE_COMPILER only the files are checked. PROGRAMS_ONLY=wrap,ledger limits the second group.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
NAMES = ["bookings", "ledger", "wrap", "cart", "ring", "limiter", "cache", "calculator", "todo", "stats", "wordcount", "tictactoe", "highscores"]
TIMEOUT = 1800

# (program, name, file, changes, whether the example tests still pass, the function that `prove` then names)
MISTAKES = [
    ("bookings", "only-the-ends", "src/main.rt",
     [("request.start < other.stop && other.start < request.stop",
       "(other.start <= request.start && request.start < other.stop)\n"
       "            || (other.start < request.stop && request.stop <= other.stop)")], True, "book"),
    ("bookings", "touching-is-a-clash", "src/main.rt",
     [("other.start < request.stop {", "other.start <= request.stop {")], False, "book"),
    ("ledger", "read-before-write", "src/main.rt",
     [("    if balances[from] < amount {", "    let source = balances[from];\n    let target = balances[to];\n"
       "    if source < amount {"),
      ("    balances[from] -= amount;\n    balances[to] += amount;\n",
       "    balances[from] = source - amount;\n    balances[to] = target + amount;\n")], True, "transfer"),
    ("ledger", "no-funds-check", "src/main.rt",
     [("if balances[from] < amount {", "if balances[from] < 1 {")], False, "transfer"),
    ("wrap", "last-piece-forgotten", "src/lib.rt",
     [("    if !piece.is_empty() {\n        pieces.push(piece);\n    }\n", "")], False, "wrap"),
    ("wrap", "one-byte-too-wide", "src/lib.rt",
     [("piece.len() == width {", "piece.len() > width {")], False, "wrap"),
    ("cart", "exactly-50-pays", "src/main.rt", [("if total >= 5_000 {", "if total > 5_000 {")], True, "bill"),
    ("ring", "writes-at-len", "src/main.rt", [("(self.head + self.len) % 8", "self.len % 8")], True, "impl-Ring-push"),
    ("limiter", "calendar-minutes", "src/main.rt",
     [("if time - earlier < WINDOW {", "if time / WINDOW == earlier / WINDOW {")], True, "allow"),
    ("limiter", "one-too-many", "src/main.rt", [("if recent == LIMIT {", "if recent > LIMIT {")], False, "allow"),
    ("cache", "room-asked-too-early", "src/main.rt",
     [("if kept.len() < SIZE {", "if cache.len() < SIZE {")], True, "renewed"),
    ("cache", "a-read-is-no-use", "src/main.rt", [("            put(cache, key, value);\n", "")], False, "get"),
    ("calculator", "wraps-round", "src/main.rt",
     [('Op::Add(x) => total.checked_add(x),', 'Op::Add(x) => Some(total.wrapping_add(x)),')], True, "step"),
    ("calculator", "a-step-without-an-answer-is-skipped", "src/main.rt",
     [('            None => return None,\n', '            None => {}\n')], False, "run"),
    ("todo", "number-of-the-first-task", "src/main.rt",
     [('let (number, _) = tasks[place];', 'let (number, _) = tasks[0];')], True, "finish"),
    ("todo", "one-place-too-far", "src/main.rt",
     [('if place >= tasks.len() {', 'if place > tasks.len() {')], False, "finish"),
    ("stats", "zero-read-as-a-gap", "src/main.rt",
     [('if reading < low {', 'if reading < low && reading != 0 {')], True, "summary"),
    ("stats", "low-starts-at-zero", "src/main.rt",
     [('let mut low = readings[0];', 'let mut low = 0;')], False, "summary"),
    ("wordcount", "a-tab-is-no-space", "src/main.rt",
     [(" || byte == b'\\t'", '')], True, "is_space"),
    ("wordcount", "the-first-word-forgotten", "src/main.rt",
     [('let mut after_space = true;', 'let mut after_space = false;')], False, "words"),
    ("tictactoe", "only-X-is-protected", "src/main.rt",
     [('board[square] != EMPTY {', "board[square] == b'X' {")], True, "play"),
    ("tictactoe", "a-move-says-false", "src/main.rt",
     [('    board[square] = mark;\n    true\n', '    board[square] = mark;\n    false\n')], False, "play"),
    ("highscores", "a-score-twice-is-refused", "src/main.rt",
     [('    let mut place = 0;\n', '    if best.contains(&score) {\n        return;\n    }\n    let mut place = 0;\n')], True, "enter"),
    ("highscores", "worst-first", "src/main.rt",
     [('best[place] >= score', 'best[place] <= score')], False, "enter"),
]

# Wrong bodies that a person could plausibly write: a missing case, a swapped branch, an early return, a state that is
# not put back. `prove` has to refuse each one. One that proves means that a contract has become weaker.
# (program, name, file, changes, the function that `prove` then names)
LIMIT_REACHED = "            if recent == LIMIT {\n"
LEDGER_EXISTS = "    if from >= balances.len() || to >= balances.len() {\n"
LEDGER_FUNDS = "    if balances[from] < amount {\n"
LEDGER_DEBIT = "    balances[from] -= amount;\n"
RING_FULL = "        if self.len == 8 {\n            return false;\n"
RING_EMPTY = "        if self.len == 0 {\n            return None;\n"
BOOKINGS_EMPTY = "    if request.start >= request.stop {\n        return false;\n"
WRONG = [
    ("ledger", "to-itself-answers-before-any-check", "src/main.rt",
     [(LEDGER_EXISTS, "    if from == to {\n        return true;\n    }\n" + LEDGER_EXISTS)], "transfer"),
    ("ledger", "to-itself-answers-before-the-funds-check", "src/main.rt",
     [(LEDGER_FUNDS, "    if from == to {\n        return true;\n    }\n" + LEDGER_FUNDS)], "transfer"),
    ("ledger", "to-itself-is-refused", "src/main.rt",
     [(LEDGER_FUNDS, "    if from == to {\n        return false;\n    }\n" + LEDGER_FUNDS)], "transfer"),
    ("ledger", "nothing-is-always-done", "src/main.rt",
     [(LEDGER_EXISTS, "    if amount == 0 {\n        return true;\n    }\n" + LEDGER_EXISTS)], "transfer"),
    ("ledger", "the-whole-balance-is-refused", "src/main.rt",
     [(LEDGER_FUNDS, "    if balances[from] <= amount {\n")], "transfer"),
    ("ledger", "payee-not-credited", "src/main.rt", [("    balances[to] += amount;\n", "")], "transfer"),
    ("ledger", "debit-not-put-back", "src/main.rt",
     [(LEDGER_EXISTS, "    if from >= balances.len() {\n"),
      (LEDGER_DEBIT, LEDGER_DEBIT + "    if to >= balances.len() {\n        return false;\n    }\n")], "transfer"),
    ("ring", "empty-pop-changes-the-length", "src/main.rt",
     [(RING_EMPTY, "        if self.len == 0 {\n            self.len = 3;\n            return None;\n")], "impl-Ring-pop"),
    ("ring", "empty-pop-moves-the-head", "src/main.rt",
     [(RING_EMPTY, "        if self.len == 0 {\n            self.head = (self.head + 1) % 8;\n            return None;\n")],
     "impl-Ring-pop"),
    ("ring", "empty-pop-gives-zero", "src/main.rt",
     [(RING_EMPTY, "        if self.len == 0 {\n            return Some(0);\n")], "impl-Ring-pop"),
    ("ring", "pop-takes-the-newest", "src/main.rt",
     [("        let x = self.buf[self.head];\n        self.head = (self.head + 1) % 8;\n",
       "        let x = self.buf[(self.head + self.len - 1) % 8];\n")], "impl-Ring-pop"),
    ("ring", "pop-keeps-the-length", "src/main.rt", [("        self.len -= 1;\n", "")], "impl-Ring-pop"),
    ("ring", "full-push-drops-the-oldest", "src/main.rt",
     [(RING_FULL, "        if self.len == 8 {\n            self.head = (self.head + 1) % 8;\n            return false;\n")],
     "impl-Ring-push"),
    ("ring", "full-push-writes", "src/main.rt",
     [(RING_FULL, "        if self.len == 8 {\n            self.buf[self.head] = x;\n            return false;\n")],
     "impl-Ring-push"),
    ("ring", "full-push-says-true", "src/main.rt",
     [(RING_FULL, "        if self.len == 8 {\n            return true;\n")], "impl-Ring-push"),
    ("ring", "full-at-seven", "src/main.rt", [("if self.len == 8 {", "if self.len >= 7 {")], "impl-Ring-push"),
    ("ring", "new-is-not-empty", "src/main.rt", [("head: 0, len: 0 }", "head: 0, len: 1 }")], "impl-Ring-new"),
    ("bookings", "empty-request-not-checked", "src/main.rt", [(BOOKINGS_EMPTY + "    }\n", "")], "book"),
    ("bookings", "only-a-reversed-request-is-refused", "src/main.rt",
     [("request.start >= request.stop {", "request.start > request.stop {")], "book"),
    ("bookings", "empty-request-says-true", "src/main.rt",
     [(BOOKINGS_EMPTY, "    if request.start >= request.stop {\n        return true;\n")], "book"),
    ("bookings", "clash-says-true", "src/main.rt",
     [("            return false;\n        }\n        i += 1;", "            return true;\n        }\n        i += 1;")],
     "book"),
    ("bookings", "first-booking-skipped", "src/main.rt", [("let mut i = 0;", "let mut i = 1;")], "book"),
    ("bookings", "taken-after-the-first-booking", "src/main.rt",
     [("        i += 1;\n", "        list.push(request);\n        return true;\n")], "book"),
    ("bookings", "clash-leaves-the-request-in", "src/main.rt",
     [("    let mut i = 0;\n    while i < list.len() {", "    list.push(request);\n    let mut i = 0;\n"
       "    while i < list.len() - 1 {"),
      ("    list.push(request);\n    true\n", "    true\n")], "book"),
    ("cart", "shipping-is-498", "src/main.rt", [("total + 499", "total + 498")], "bill"),
    ("cart", "branches-swapped", "src/main.rt",
     [("        total\n    } else {\n        total + 499\n", "        total + 499\n    } else {\n        total\n")], "bill"),
    ("cart", "empty-cart-is-free", "src/main.rt",
     [("    let mut total: u64 = 0;\n", "    if prices.is_empty() {\n        return 0;\n    }\n    let mut total: u64 = 0;\n")],
     "bill"),
    ("cart", "only-the-last-price", "src/main.rt", [("total += price as u64;", "total = price as u64;")], "bill"),
    ("cart", "stops-at-50-euros", "src/main.rt",
     [("        total += price as u64;\n",
       "        total += price as u64;\n        if total >= 5_000 {\n            return total;\n        }\n")], "bill"),
    ("wrap", "empty-line-has-a-piece", "src/lib.rt",
     [("    if !piece.is_empty() {\n        pieces.push(piece);\n    }\n", "    pieces.push(piece);\n")], "wrap"),
    ("wrap", "byte-lost-at-each-cut", "src/lib.rt",
     [("            piece = Vec::new();\n        }\n        piece.push(byte);\n",
       "            piece = Vec::new();\n        } else {\n            piece.push(byte);\n        }\n")], "wrap"),
    ("wrap", "short-line-dropped", "src/lib.rt",
     [("    let mut pieces = Vec::new();\n",
       "    if line.len() < width {\n        return Vec::new();\n    }\n    let mut pieces = Vec::new();\n")], "wrap"),
    ("wrap", "cut-one-byte-early", "src/lib.rt", [("piece.len() == width {", "piece.len() + 1 == width {")], "wrap"),
    ("wrap", "carriage-returns-dropped", "src/lib.rt",
     [("        if piece.len() == width {\n", "        if byte == b'\\r' {\n            continue;\n        }\n"
       "        if piece.len() == width {\n")], "wrap"),
    ("limiter", "a-second-too-long", "src/main.rt", [("time - earlier < WINDOW", "time - earlier <= WINDOW")], "allow"),
    ("limiter", "clock-may-go-back", "src/main.rt",
     [("        if earlier > time {\n            return false;\n        }\n", "")], "allow"),
    ("limiter", "a-refusal-is-noted", "src/main.rt",
     [(LIMIT_REACHED, LIMIT_REACHED + "                log.push(time);\n")], "allow"),
    ("limiter", "passes-without-a-note", "src/main.rt", [("    log.push(time);\n    true\n", "    true\n")], "allow"),
    ("cache", "other-keys-dropped", "src/main.rt", [("if k != key {", "if k > key {")], "others"),
    ("cache", "value-not-stored", "src/main.rt", [("    next.push((key, value));\n", "")], "renewed"),
    ("cache", "one-entry-less", "src/main.rt", [("kept.len() < SIZE {", "kept.len() < SIZE - 1 {")], "renewed"),
    ("cache", "a-miss-moves-the-oldest", "src/main.rt",
     [("        None => None,\n",
       "        None => {\n            if !cache.is_empty() {\n                let (first, value) = cache[0];\n"
       "                put(cache, first, value);\n            }\n            None\n        }\n")], "get"),
    ("cache", "wrong-key-found", "src/main.rt", [("if k == key {", "if k >= key {")], "find"),
    ("calculator", "stops-at-zero-instead", "src/main.rt",
     [('Op::Sub(x) => total.checked_sub(x),', 'Op::Sub(x) => Some(total.saturating_sub(x)),')], "step"),
    ("calculator", "divided-by-zero-is-zero", "src/main.rt",
     [('Op::Div(x) => total.checked_div(x),', 'Op::Div(x) => Some(total.checked_div(x).unwrap_or(0)),')], "step"),
    ("calculator", "the-first-step-alone", "src/main.rt",
     [('Some(next) => total = next,', 'Some(next) => return Some(next),')], "run"),
    ("todo", "yes-past-the-end", "src/main.rt",
     [('        return false;\n', '        return true;\n')], "finish"),
    ("todo", "ticked-is-not-done", "src/main.rt",
     [('tasks[place] = (number, true);', 'tasks[place] = (number, false);')], "finish"),
    ("todo", "added-as-done", "src/main.rt",
     [('tasks.push((number, false));', 'tasks.push((number, true));')], "add"),
    ("todo", "counts-the-done", "src/main.rt",
     [('if !done {', 'if done {')], "waiting"),
    ("stats", "high-starts-at-a-guess", "src/main.rt",
     [('let mut high = readings[0];', 'let mut high = 100;')], "summary"),
    ("stats", "nothing-gives-zeros", "src/main.rt",
     [('        return None;\n', '        return Some(Summary { low: 0, high: 0, sum: 0 });\n')], "summary"),
    ("stats", "sum-counts-the-lowest", "src/main.rt",
     [('sum += reading as u64;', 'sum += low as u64;')], "summary"),
    ("wordcount", "a-carriage-return-is-no-space", "src/main.rt",
     [(" || byte == b'\\r'", '')], "is_space"),
    ("wordcount", "every-byte-after-a-space-or-not", "src/main.rt",
     [('if after_space && !space {', 'if !space {')], "words"),
    ("wordcount", "a-space-is-never-forgotten", "src/main.rt",
     [('after_space = space;', 'after_space = after_space || space;')], "words"),
    ("tictactoe", "a-taken-square-is-overwritten", "src/main.rt",
     [('if square >= 9 || board[square] != EMPTY {', 'if square >= 9 {')], "play"),
    ("tictactoe", "the-mark-is-always-X", "src/main.rt",
     [('board[square] = mark;', "board[square] = b'X';")], "play"),
    ("tictactoe", "the-board-is-turned-round", "src/main.rt",
     [('board[square] = mark;', 'board[8 - square] = mark;')], "play"),
    ("tictactoe", "taken-squares-counted", "src/main.rt",
     [('if square == EMPTY {', 'if square != EMPTY {')], "left"),
    ("highscores", "four-are-kept", "src/main.rt",
     [('best.truncate(3);', 'best.truncate(4);')], "enter"),
    ("highscores", "added-at-the-end", "src/main.rt",
     [('best.insert(place, score);', 'best.push(score);')], "enter"),
    ("highscores", "a-zero-is-not-entered", "src/main.rt",
     [('    let mut place = 0;\n', '    if score == 0 {\n        return;\n    }\n    let mut place = 0;\n')], "enter"),
]


def read(path):
    return Path(path).read_text(encoding="utf-8")


def changed(text, changes):
    for old, new in changes:
        if text.count(old) != 1:
            raise AssertionError(f"{old!r} is there {text.count(old)} times, not once")
        text = text.replace(old, new)
    return text


def quoted(page):
    """The lines of output in the console blocks of `cargo rattle prove` of a page."""
    out = []
    for block in re.findall(r"^```console\n(.*?)^```", page, re.M | re.S):
        if block.startswith("$ cargo rattle prove\n"):
            out += [line for line in block.splitlines()[1:] if line.strip() not in ("", "...")]
    return out


def not_said(shown, printed):
    """The SHOWN lines that are not among the PRINTED ones. A `…` or `...` at the end of one stands for the rest."""
    said = [" ".join(line.split()) for line in printed]
    out = []
    for line in shown:
        want = " ".join(line.split())
        head = re.split(r"…|\.\.\.$", want)[0].rstrip()
        if not (want in said or head != want and any(other.startswith(head) for other in said)):
            out.append(line)
    return out


class Files(unittest.TestCase):
    """The files, with no compiler."""

    def test_each_program_has_its_files(self):
        for name in NAMES:
            for part in ("Rattle.json", "README.md", "specs/Lib.antt", "proofs/Lib.antt"):
                self.assertTrue((HERE / name / part).is_file(), f"{name}/{part}")
            self.assertIn(f"({name}/README.md)", read(HERE / "README.md"))

    def test_each_program_builds_for_windows_too(self):
        for name in NAMES:
            for path in (HERE / name / "src").glob("*.rt"):
                self.assertIn('#![targets("x86_64-linux", "x86_64-windows")]\n', read(path), str(path))

    def test_each_mistake_changes_its_file(self):
        for name, label, path, changes, _, _ in MISTAKES:
            text = read(HERE / name / path)
            self.assertNotEqual(changed(text, changes), text, f"{name}: {label}")

    def test_each_wrong_body_changes_its_file(self):
        for name, label, path, changes, _ in WRONG:
            text = read(HERE / name / path)
            self.assertNotEqual(changed(text, changes), text, f"{name}: {label}")
        for name in NAMES:
            self.assertGreaterEqual(sum(w[0] == name for w in WRONG), 3, name)

    def test_the_files_have_lf_line_ends_and_no_way_round(self):
        for path in HERE.rglob("*"):
            if path.is_file() and path.suffix in (".rt", ".antt", ".json") and "target" not in path.parts:
                data = path.read_bytes()
                self.assertNotIn(b"\r", data, str(path))
                for word in (b"axiom", b"unproved", b"postulate"):
                    self.assertNotIn(word, data, f"{path} says {word!r}")

    def test_a_quoted_line_that_prove_does_not_say_is_found(self):
        page = "```console\n$ cargo rattle prove\n    goal x, line 27 : y\n...\n  goal z : w…\n```\n"
        self.assertEqual(quoted(page), ["    goal x, line 27 : y", "  goal z : w…"])
        printed = ["    goal x, line 27 : y", "    goal z : w, and more"]
        self.assertEqual(not_said(quoted(page), printed), [])
        self.assertEqual(not_said(["goal x, line 2"], printed), ["goal x, line 2"])
        self.assertEqual(not_said(["goal q : w…"], printed), ["goal q : w…"])


@unittest.skipUnless(os.environ.get("RATTLE_COMPILER"), "set RATTLE_COMPILER to an unpacked Linux package that has a prove/ folder")
class Compiler(unittest.TestCase):
    """The same files, with the real compiler."""

    @classmethod
    def setUpClass(cls):
        cls.compiler = Path(os.environ["RATTLE_COMPILER"])
        if not sys.platform.startswith("linux") or not (cls.compiler / "prove").is_dir():
            raise AssertionError(f"{cls.compiler} is not an unpacked Linux package with a prove/ folder")
        own = cls.compiler / "cargo-rattle"
        cls.cargo_rattle = own if own.is_file() else REPO / "stack/cargo-rattle/cargo-rattle"
        only = os.environ.get("PROGRAMS_ONLY", "")
        cls.names = [n for n in NAMES if not only or n in only.split(",")]
        cls.tmp = Path(tempfile.mkdtemp(prefix="programs-"))
        # The same places as in the repository, since `wrap` names `stack/args` by a relative path.
        cls.programs = cls.tmp / "rattle/examples/programs"
        skip = shutil.ignore_patterns("target", "__pycache__")
        shutil.copytree(HERE, cls.programs, ignore=skip)
        shutil.copytree(REPO / "stack/args", cls.tmp / "stack/args", ignore=skip)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def cargo(self, folder, *args):
        start = time.monotonic()
        line = [sys.executable, str(self.cargo_rattle), args[0], "--compiler", str(self.compiler), *args[1:]]
        done = subprocess.run(line, cwd=folder, capture_output=True, text=True, timeout=TIMEOUT)
        print(f"programs: {folder.name} {args[0]}: status {done.returncode}, {time.monotonic() - start:.1f} s")
        return done

    def test_each_program_tests_proves_and_prints(self):
        for name in self.names:
            with self.subTest(name):
                folder = self.programs / name
                for command in ("test", "prove"):
                    done = self.cargo(folder, command)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("Proved", done.stdout + done.stderr)
                print(done.stderr)
                extra = ("--", "--width", "14", "input") if name == "wrap" else ()
                done = self.cargo(folder, "run", *extra)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout, read(HERE / name / "output"))

    def test_each_wrong_body_is_refused(self):
        start = time.monotonic()
        for name, label, path, changes, function in WRONG:
            if name not in self.names:
                continue
            with self.subTest(f"{name}: {label}"):
                folder = self.programs / name
                target = folder / path
                good = read(target)
                target.write_text(changed(good, changes), encoding="utf-8", newline="\n")
                try:
                    proof = self.cargo(folder, "prove")
                    said = proof.stdout + proof.stderr
                    print(f"programs: {name}: {label}: " + " ".join(sorted(set(re.findall(r"^ +goal ([^ ,]+)", said, re.M)))))
                    self.assertEqual(proof.returncode, 101, said)
                    self.assertIn(f"`{function}` has goals", said)
                finally:
                    target.write_text(good, encoding="utf-8", newline="\n")
        print(f"programs: the wrong bodies took {time.monotonic() - start:.0f} s")

    def test_each_page_shows_what_prove_says(self):
        """The output of `prove` that a page quotes is what `prove` says of the mistake that the page describes."""
        for name in self.names:
            shown = quoted(read(HERE / name / "README.md"))
            if not shown:
                continue
            with self.subTest(name):
                folder = self.programs / name
                cases = [(path, changes, False) for program, _, path, changes, _, _ in MISTAKES if program == name]
                # `wrap`'s page takes away the `push` alone, and `cart`'s step 2 has no invariant file yet.
                if name == "wrap":
                    cases.append(("src/lib.rt", [("        pieces.push(piece);\n    }\n    pieces", "    }\n    pieces")], False))
                if name == "cart":
                    cases.append((cases[0][0], cases[0][1], True))
                said = []
                for path, changes, no_invariants in cases:
                    target, invariants = folder / path, folder / "proofs/Invariants.antt"
                    good, kept = read(target), invariants.read_bytes() if no_invariants else None
                    target.write_text(changed(good, changes), encoding="utf-8", newline="\n")
                    if no_invariants:
                        invariants.unlink()
                    try:
                        done = self.cargo(folder, "prove")
                        said += (done.stdout + done.stderr).splitlines()
                    finally:
                        target.write_text(good, encoding="utf-8", newline="\n")
                        if no_invariants:
                            invariants.write_bytes(kept)
                self.assertEqual(not_said(shown, said), [], name)

    def test_each_mistake_is_refused(self):
        for name, label, path, changes, tests_pass, function in MISTAKES:
            if name not in self.names:
                continue
            with self.subTest(f"{name}: {label}"):
                folder = self.programs / name
                target = folder / path
                good = read(target)
                target.write_text(changed(good, changes), encoding="utf-8", newline="\n")
                try:
                    tests = self.cargo(folder, "test")
                    said = tests.stdout + tests.stderr
                    self.assertIn("running", said, "the tests did not run:\n" + said)
                    self.assertEqual(tests.returncode == 0, tests_pass, said)
                    proof = self.cargo(folder, "prove")
                    said = proof.stdout + proof.stderr
                    print(f"programs: {name}: {label}:\n{said[-3000:]}")
                    self.assertEqual(proof.returncode, 101, said)
                    self.assertIn(f"`{function}` has goals", said)
                finally:
                    target.write_text(good, encoding="utf-8", newline="\n")
