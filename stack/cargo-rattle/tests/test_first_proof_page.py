# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""rattle/docs/FIRST-PROOF.md shows what `cargo rattle new` and `prove` print, and the program that `new` writes.

The test follows the page from top to bottom: it makes the packages that the page makes, writes each file that comes
after a `<!-- file: PATH -->`, makes each `<!-- replace: PATH :: OLD => NEW -->`, and runs `prove` where the page
does. Each line of the tool must be in the page's block, in order; a line `...` there stands for any lines. The
compiler is a stand-in. Where the page shows a refusal, the stand-in says the page's own text of the compiler, so
nothing here checks that text, nor what `run`, `strength` and `prove --fill` print.

The last test does the same with the first outputs that the README of `cargo rattle` shows, of `new`, `run` and `prove`.

Run: python3 -m unittest discover -s tests -v
"""

import os
import re
import unittest
from unittest import mock

from test_build import write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove_cache import CacheBase, CachingExec

PAGE = SCRIPT.parents[2] / "rattle/docs/FIRST-PROOF.md"
README = SCRIPT.parent / "README.md"
KIT = "    Checking the proof kit of "


def plain(line):
    """The line without what differs from one computer to another."""
    line = re.sub(r"(\d+ steps?, )[\d.]+s\)", r"\1Ns)", line.rstrip())
    line = re.sub(r"( in )[\d.]+s$|(?<=v0\.1\.0 \()/.*(?=\)$)", lambda m: " in Ns" if m.group(1) else "FOLDER", line)
    return KIT + "KIT" if line.startswith(KIT) else line


def differs(shown, printed):
    """None if the page SHOWs the lines that were PRINTED, else the first place where it does not."""
    at, skip = 0, False
    for line in shown:
        if line == "...":
            skip = True
            continue
        while skip and at < len(printed) and printed[at] != line:
            at += 1
        if at == len(printed) or printed[at] != line:
            return "the page shows\n  %s\nand there is\n  %s" % (line, (printed[at:] or ["nothing more"])[0])
        at, skip = at + 1, False
    return None if skip or at == len(printed) else "the page leaves out\n  " + "\n  ".join(printed[at:])


class Compiler(CachingExec):
    """If SAYS is not empty, the stand-in refuses the crate with that text: in the step of its tests if OF_TESTS."""
    says, of_tests = "", False

    def __call__(self, command, cwd, env, what):
        made = super().__call__(command, cwd, env, what)
        refuses = self.says and command[1] == "theorem" and ("--tests" in command) == self.of_tests
        return (1, "", self.says) if refuses else made


class FirstProofPage(CacheBase):
    def setUp(self):
        super().setUp()
        self.exec = Compiler()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def blocks(self, page=PAGE):
        """(line number, marker above it or None, lines) of each code block of the page."""
        lines, at, marker = page.read_text(encoding="utf-8").splitlines(), 0, None
        while at < len(lines):
            found = re.fullmatch(r"<!-- (.*) -->", lines[at])
            if found:
                marker = found.group(1)
            elif lines[at].startswith("```"):
                end = lines.index("```", at + 1)
                yield at + 1, marker, lines[at + 1:end]
                at, marker = end, None
            at += 1

    def prove_shown(self, folder, shown):
        """What is wrong with SHOWN, the page's output of `prove` in FOLDER, or None."""
        tactic, main = folder / "proofs/Lib.antt", folder / "src/main.rt"
        kept = tactic.read_text(encoding="utf-8"), main.read_text(encoding="utf-8")
        self.exec.says, self.exec.of_tests = "", "#[test]" in kept[1]
        if not any(line.lstrip().startswith("Proved ") for line in shown):
            last = max(i for i, line in enumerate(shown) if re.fullmatch(r"found \d+ errors?", line))
            first = 4 if shown[2].startswith("summary: ") else 2  # its two lines are the tool's, not the compiler's
            said = [line for line in shown[first:last + 1] if not line.startswith("    values at this goal: ")]
            self.exec.says = "\n".join(said) + "\n"
            if "proofs/ doesn't answer" in said[0]:  # here the page takes both away, and puts them back after it
                tactic.unlink()
                write(main, kept[1].replace("#[unconfined]\n", ""))
        status, _, err = self.prove(folder)
        self.assertEqual(status, 101 if self.exec.says else 0, err)
        write(tactic, kept[0])
        write(main, kept[1])
        return differs([plain(line) for line in shown], [plain(line) for line in err.splitlines()])

    def test_the_page_shows_what_the_tool_prints(self):
        folder, seen, wrong = self.work, [], []
        for number, marker, block in self.blocks():
            if marker and marker.startswith("file: "):
                write(folder / marker[6:], "\n".join(block) + "\n")
            elif marker and marker.startswith("replace: "):
                path, change = marker[9:].split(" :: ")
                old, new = change.split(" => ")
                text = (folder / path).read_text(encoding="utf-8")
                self.assertEqual(text.count(old), 1, marker)
                write(folder / path, text.replace(old, new))
            for i, line in enumerate(block):
                if not line.startswith("$ "):
                    continue
                rest, problem = block[i + 1:], None
                shown = rest[:next((k for k, after in enumerate(rest) if after.startswith("$ ")), len(rest))]
                if line.startswith("$ cargo rattle new "):
                    code, out, err = self.run_in(folder, *line.split()[3:])
                    problem = differs(shown, (out + err).splitlines())
                elif line.startswith("$ cd "):
                    folder = (folder / line[5:]).resolve()
                elif line == "$ cat src/main.rt":
                    problem = differs(shown, (folder / "src/main.rt").read_text(encoding="utf-8").splitlines())
                elif line == "$ cargo rattle prove":
                    problem = self.prove_shown(folder, shown)
                else:
                    continue
                seen.append(line[2:].split(" src/")[0])
                if problem:
                    wrong.append("line %d: %s" % (number + 1 + i, problem))
        self.assertEqual(wrong, [], "\n\n" + "\n\n".join(wrong))
        self.assertEqual([seen.count(words) for words in ("cargo rattle prove", "cat")], [7, 1])
        self.assertEqual([words for words in seen if " new " in words],
                         ["cargo rattle new hello", "cargo rattle new mid", "cargo rattle new spikes"])

    def test_the_readme_shows_what_new_run_and_prove_print(self):
        self.assertEqual(self.run_in(self.work, "new", "sift", "--lib")[0], 0)
        folder, seen, wrong = self.work, [], []
        starts = ("$ cargo rattle new hello", "$ cd sift", "$ cargo rattle prove")
        for number, _, block in self.blocks(README):
            if not block or block[0] not in starts or len(seen) == 4:
                continue
            for i, line in enumerate(block):
                if not line.startswith("$ "):
                    continue
                rest = block[i + 1:]
                shown = rest[:next((k for k, after in enumerate(rest) if after.startswith("$ ")), len(rest))]
                words, problem = line.split()[1:], None
                if words[0] == "cd":
                    folder = self.work / words[1]
                    continue
                if words[2] == "prove":
                    refused = not any(said.lstrip().startswith("Proved ") for said in shown)
                    self.exec.says = "error: `small` has goals that its tactic doesn't prove\n" if refused else ""
                    self.exec.of_tests = True
                    status, out, err = self.prove(folder)
                    self.assertEqual(status, 101 if refused else 0, err)
                elif words[2] == "run" and os.name == "nt":
                    seen.append(words[2])  # the stand-in compiler makes no program that Windows can start
                    continue
                elif words[2] == "run":
                    status, _, err = self.run_in(folder, "run", "--compiler", str(self.compiler))
                    self.assertEqual(status, 0, err)
                    says = re.search(r'println!\("(.*)", double\(21\)\)', (folder / "src/main.rt").read_text(encoding="utf-8"))
                    out = says.group(1).replace("{}", "42") + "\n"  # the stand-in compiler makes a program that says nothing
                else:
                    status, out, err = self.run_in(folder, *words[2:])
                problem = differs([plain(said) for said in shown], [plain(said) for said in (err + out).splitlines()])
                seen.append(words[2])
                if problem:
                    wrong.append("line %d: %s" % (number + 1 + i, problem))
        self.assertEqual(wrong, [], "\n\n" + "\n\n".join(wrong))
        self.assertEqual(seen, ["new", "run", "prove", "prove"])
