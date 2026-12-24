# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Ten small proofs: each package proves, each page tells the truth, each solution proves.

For every package NN-NAME in this folder, the page README.md holds one change to make (the comment
`replace`), the lines that `cargo rattle prove` then prints (the `console` block), and an exercise whose
answer is the package in solutions/NN-NAME. The first group of tests reads these files and needs no compiler:
a program has at most 60 lines, a page at most 250 words, a proof at most 25 lines. The second group runs
the real compiler, when $RATTLE_COMPILER names an unpacked package that has a `prove/` folder, on Linux:

  * the package proves, and the proved program prints what the file `output` says,
  * with the change made, `prove` is refused and prints each line that the page shows,
  * the solution proves, and where the page names a second change (`solution-red`), that is refused.

Run: python3 -B -m unittest discover -s rattle/examples/learn -v
     RATTLE_COMPILER=/path/to/rattle-x86_64-linux python3 -B -m unittest discover -s rattle/examples/learn -v
     LEARN_ONLY=03,08 limits the second group to the packages that start with those numbers.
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
PACKAGES = sorted(p.name for p in HERE.iterdir() if p.is_dir() and re.fullmatch(r"\d\d-[a-z]+", p.name))
MAX_PROGRAM_LINES = 60
MAX_PAGE_WORDS = 250
MAX_PROOF_LINES = 25
TIMEOUT = 900


def read(path):
    return Path(path).read_text(encoding="utf-8")


def page_words(text):
    """The words of a page, with its comments left out."""
    return len(re.sub(r"<!--.*?-->", "", text, flags=re.S).split())


def change(text):
    """A comment `PATH :: OLD => NEW` as (PATH, OLD, NEW)."""
    path, _, rest = text.strip().partition(" :: ")
    old, sep, new = rest.partition(" => ")
    if not (path and sep and old):
        raise ValueError(f"not a change: {text!r}")
    return path.strip(), old, new


def parse_page(text):
    """What a page says to check: the change, the lines it shows, the solution and its second change."""
    found = {}
    for kind, body in re.findall(r"<!-- (replace|solution|solution-red): (.*?) -->", text):
        if kind in found:
            raise ValueError(f"two comments `{kind}`")
        found[kind] = body.strip()
    if "replace" not in found or "solution" not in found:
        raise ValueError("a page needs the comments `replace` and `solution`")
    at = text.index("<!-- replace:")
    block = re.search(r"```console\n(.*?)\n```", text[at:], re.S)
    if not block:
        raise ValueError("no console block after the change")
    shown = [line for line in block.group(1).splitlines() if not line.startswith("$ ")]
    return {
        "replace": change(found["replace"]),
        "shown": shown,
        "solution": found["solution"],
        "solution-red": change(found["solution-red"]) if "solution-red" in found else None,
    }


def norm(line):
    return re.sub(r"\s+", " ", line.strip())


def missing(shown, printed):
    """The shown lines that `printed` does not have. A line that ends in `…` only has to match up to it."""
    got = [norm(line) for line in printed.splitlines()]
    out = []
    for line in shown:
        want = norm(line)
        if "…" in want:
            head = want.split("…", 1)[0]
            if not any(g.startswith(head) for g in got):
                out.append(line)
        elif want not in got:
            out.append(line)
    return out


def goals(text):
    """The open goals that a text names, as `goal NAME, line N`, with what follows the colon left out."""
    return sorted({m.group(1) for m in re.finditer(r"^\s*(goal [^:\n]*?) :", text, re.M)})


def counted_proof_lines(folder):
    total = 0
    for path in sorted((folder / "proofs").glob("*.antt")):
        total += sum(1 for l in read(path).splitlines() if l.strip() and not l.lstrip().startswith("--"))
    return total


def crate_name(folder):
    import json
    return json.loads(read(folder / "Rattle.json"))["name"]


def apply(folder, edit):
    path, old, new = edit
    target = folder / path
    text = read(target)
    if text.count(old) != 1:
        raise AssertionError(f"{path}: {old!r} is there {text.count(old)} times, not once")
    target.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


class Pages(unittest.TestCase):
    """The files, with no compiler."""

    def test_there_are_ten_packages_and_ten_solutions(self):
        self.assertEqual([p[:2] for p in PACKAGES], [f"{n:02d}" for n in range(1, 11)])
        self.assertEqual(sorted(p.name for p in (HERE / "solutions").iterdir()), PACKAGES)

    def test_each_package_has_its_files(self):
        for name in PACKAGES:
            for base in (HERE / name, HERE / "solutions" / name):
                for part in ("Rattle.json", "src/main.rt", "proofs/Lib.antt"):
                    self.assertTrue((base / part).is_file(), f"{base.name}/{part}")
                self.assertEqual(crate_name(base), crate_name(HERE / name))
            for part in ("README.md", "output"):
                self.assertTrue((HERE / name / part).is_file(), f"{name}/{part}")

    def test_a_program_has_at_most_60_lines(self):
        for name in PACKAGES:
            n = len(read(HERE / name / "src/main.rt").splitlines())
            self.assertLessEqual(n, MAX_PROGRAM_LINES, f"{name}/src/main.rt has {n} lines")

    def test_a_page_has_at_most_250_words(self):
        for name in PACKAGES:
            n = page_words(read(HERE / name / "README.md"))
            self.assertLessEqual(n, MAX_PAGE_WORDS, f"{name}/README.md has {n} words")

    def test_a_proof_has_at_most_25_lines(self):
        for name in PACKAGES:
            n = counted_proof_lines(HERE / name)
            self.assertLessEqual(n, MAX_PROOF_LINES, f"{name}/proofs has {n} lines")

    def test_a_page_has_its_change_its_lines_and_its_solution(self):
        for name in PACKAGES:
            page = parse_page(read(HERE / name / "README.md"))
            path, old, new = page["replace"]
            self.assertNotEqual(old, new, name)
            text = read(HERE / name / path)
            self.assertEqual(text.count(old), 1, f"{name}: {old!r} must be in {path} once")
            self.assertGreaterEqual(len(page["shown"]), 2, name)
            self.assertEqual(page["solution"], f"solutions/{name}", name)
            if page["solution-red"]:
                path, old, _ = page["solution-red"]
                self.assertEqual(read(HERE / page["solution"] / path).count(old), 1, name)

    def test_the_solution_is_not_the_package(self):
        for name in PACKAGES:
            files = [p.relative_to(HERE / name).as_posix() for p in (HERE / name).rglob("*") if p.is_file()]
            same = all(
                (HERE / "solutions" / name / f).is_file() and read(HERE / "solutions" / name / f) == read(HERE / name / f)
                for f in files if f not in ("README.md", "output") and not f.startswith("target/")
            )
            self.assertFalse(same, f"solutions/{name} is a copy of {name}")

    def test_the_files_have_lf_line_ends_and_no_way_round(self):
        for path in HERE.rglob("*"):
            if path.is_file() and (path.suffix in (".rt", ".antt", ".md", ".json", ".py") or path.name == "output"):
                data = path.read_bytes()
                self.assertNotIn(b"\r", data, str(path))
                if path.suffix in (".rt", ".antt", ".json"):
                    for word in (b"axiom", b"unproved", b"postulate", b"proved = False"):
                        self.assertNotIn(word, data, f"{path} says {word!r}")

    def test_the_index_lists_each_package_and_the_links_lead_somewhere(self):
        index = read(HERE / "README.md")
        for name in PACKAGES:
            self.assertIn(f"({name}/README.md)", index)
        for path in [HERE / "README.md"] + [HERE / n / "README.md" for n in PACKAGES]:
            for target in re.findall(r"\]\(([^)#\s]+)\)", read(path)):
                if "://" not in target:
                    self.assertTrue((path.parent / target).exists(), f"{path.name} links to {target}")

    def test_a_line_that_the_page_shows_but_the_compiler_did_not_print_is_found(self):
        printed = "error: `f` has goals\n    goal returns, line 4 : x ≡ y where a = b\nfound 1 error\n"
        self.assertEqual(missing(["error: `f` has goals", "  goal returns, line 4 : x…", "found 1 error"], printed), [])
        self.assertEqual(missing(["goal returns, line 5 : x…"], printed), ["goal returns, line 5 : x…"])
        self.assertEqual(missing(["found 2 errors"], printed), ["found 2 errors"])

    def test_the_goals_of_a_text_are_listed_by_name(self):
        text = "x\n    goal a-b, line 3 : p\n      -- goal not : this\n    goal returns, line 4 : q\n"
        self.assertEqual(goals(text), ["goal a-b, line 3", "goal returns, line 4"])

    def test_a_page_without_its_comments_is_refused(self):
        with self.assertRaises(ValueError):
            parse_page("# 1. Nothing\n")
        with self.assertRaises(ValueError):
            change("src/main.rt :: no arrow here")


def compiler():
    folder = os.environ.get("RATTLE_COMPILER")
    if not folder or not sys.platform.startswith("linux") or not (Path(folder) / "prove").is_dir():
        return None
    return Path(folder)


@unittest.skipUnless(os.environ.get("RATTLE_COMPILER"), "set RATTLE_COMPILER to an unpacked Linux package that has a prove/ folder")
class Compiler(unittest.TestCase):
    """The same files, with the real compiler."""

    times = {}

    @classmethod
    def setUpClass(cls):
        folder = compiler()
        if not folder:
            raise AssertionError(f"RATTLE_COMPILER={os.environ['RATTLE_COMPILER']!r} is not an unpacked Linux package "
                                 "with a prove/ folder (or this is not Linux)")
        own = folder / "cargo-rattle"
        cls.cargo_rattle = own if own.is_file() else REPO / "stack/cargo-rattle/cargo-rattle"
        cls.tmp = Path(tempfile.mkdtemp(prefix="learn-"))
        cls.only = [x for x in os.environ.get("LEARN_ONLY", "").split(",") if x]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        for name, seconds in sorted(cls.times.items()):
            print(f"learn: {name} proved in {seconds:.1f} s")

    def packages(self):
        return [n for n in PACKAGES if not self.only or n[:2] in self.only or n[:2].lstrip("0") in self.only]

    def copy(self, source, label):
        work = self.tmp / label
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(source, work, ignore=shutil.ignore_patterns("target", "README.md", "output"))
        return work

    def prove(self, work):
        env = dict(os.environ, RATTLE_COMPILER=str(compiler()))
        started = time.monotonic()
        run = subprocess.run([sys.executable, str(self.cargo_rattle), "prove"], cwd=work, env=env,
                             capture_output=True, text=True, timeout=TIMEOUT)
        return run.returncode, run.stdout + run.stderr, time.monotonic() - started

    def test_each_package_proves_and_runs(self):
        for name in self.packages():
            with self.subTest(name):
                work = self.copy(HERE / name, name)
                code, printed, seconds = self.prove(work)
                self.assertEqual(code, 0, printed)
                self.assertIn("Proved `", printed)
                Compiler.times[name] = seconds
                run = subprocess.run([str(work / "target/prove/bin" / crate_name(work))], capture_output=True, text=True, timeout=60)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout, read(HERE / name / "output"))

    def test_the_change_on_each_page_is_refused_with_the_text_on_the_page(self):
        for name in self.packages():
            with self.subTest(name):
                page = parse_page(read(HERE / name / "README.md"))
                work = self.copy(HERE / name, name + "-red")
                apply(work, page["replace"])
                code, printed, _ = self.prove(work)
                self.assertNotEqual(code, 0, f"{name}: the change was accepted")
                self.assertEqual(missing(page["shown"], printed), [], printed)
                self.assertEqual(goals(printed), goals("\n".join(page["shown"])), "the open goals are not those of the page\n" + printed)

    def test_each_solution_proves(self):
        for name in self.packages():
            with self.subTest(name):
                code, printed, _ = self.prove(self.copy(HERE / "solutions" / name, name + "-solution"))
                self.assertEqual(code, 0, printed)
                self.assertIn("Proved `", printed)

    def test_a_second_change_to_a_solution_is_refused(self):
        for name in self.packages():
            page = parse_page(read(HERE / name / "README.md"))
            if page["solution-red"]:
                with self.subTest(name):
                    work = self.copy(HERE / "solutions" / name, name + "-solution-red")
                    apply(work, page["solution-red"])
                    code, printed, _ = self.prove(work)
                    self.assertNotEqual(code, 0, f"{name}: the change was accepted")
                    self.assertIn("goals that its tactic doesn't prove", printed)
                    self.assertEqual(goals(printed), goals("\n".join(page["shown"])), "the open goals are not those of the page\n" + printed)


if __name__ == "__main__":
    unittest.main()
