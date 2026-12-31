# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `prove` with packages that carry proofs.

A package of the stack keeps in specs/ and proofs/ the proofs of a crate that only Bazel builds. In a program that
uses the package they are about a crate that is not there: `prove` leaves those files out and says, wherever it says
`Proved`, that the contracts of that package were not checked. A layer with a stand-in compiler tests which files
those are; the last layer runs the real compiler, when $RATTLE_COMPILER names a package that has a `prove/` folder.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import io
import json
import os
import re
import shutil
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import cargo_rattle
from test_prove import REAL, ProveBase

ELSEWHERE = "from Rattle.scan.specs.Lib use Thing\n"
HERE = "from Rattle.json.specs.Lib use Thing\n"
FOREIGN = ("error: a proved function uses `dep::sys::gettid`, which is foreign and unsafe\n"
           " --> src/sys.rs:3:5\n    declare it in a `.rt` file, with a `requires`\n")
GOAL = """error: `%s` has goals that its tactic doesn't prove
  --> src/lib.rt:2:1
   |
2  | fn %s(x: u8) -> u8
   | ^
    given loop-x : Type
    goal returns, line 3 : ⟦x ≡ 1⟧
      -- all that is known holds, and the goal fails, at x = 2
    if a goal is false, fix the code, its contract or an invariant
    otherwise answer each goal in proofs/, like this:
      pub %s-returns known = grind
"""
SECOND = "    goal returns-two, line 4 : ⟦x ≡ 3⟧\n    if a goal is false"
SENTENCE = ("the contracts of the package `json` were NOT checked: for its code `Proved` says only that it has no "
            "undefined behavior (its specs/ and proofs/ are about `scan`, which this program does not have)")


class Deps(ProveBase):
    def two(self, files, own=None, kind="lib"):
        """A program `p` that uses the package `json` with FILES, and has OWN files of its own."""
        self.package(self.work / "json", {"json": ("lib", ["std"], files)}, name="json")
        pkg = self.package(self.work / "p", {"app": (kind, ["std", "json"], own or {})})
        data = json.loads((pkg / "Rattle.json").read_text())
        data["packages"] = {"json": {"version": "0.1.0", "path": "../json"}}
        write(pkg / "Rattle.json", json.dumps(data))
        return pkg

    def given(self, crate):
        """The AnTT files that the steps of CRATE were given."""
        return sorted({w.split("=")[0] for c, _ in self.exec.calls if c[c.index("--crate-name") + 1] == crate
                       for i, w in enumerate(c) if c[i - 1] in ("--antt", "--spec")})

    def test_files_about_a_crate_that_is_not_there_are_left_out_and_said(self):
        pkg = self.two({"specs/Machine.antt": ELSEWHERE, "proofs/Steps.antt": ELSEWHERE, "specs/Kept.antt": HERE})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.given("json"), ["Kept.antt"])
        proved = [line for line in err.splitlines() if "Proved " in line]
        self.assertEqual(len(proved), 1, err)
        self.assertIn("without the contracts of the package `json`", proved[0])
        self.assertIn("note: " + SENTENCE, err.splitlines()[err.splitlines().index(proved[0]) + 1])

    def test_the_json_line_has_them_in_a_field(self):
        status, out, err = self.prove(self.two({"specs/Machine.antt": ELSEWHERE}), "--message-format", "json")
        self.assertEqual(status, 0, err)
        self.assertEqual(json.loads(out.splitlines()[-1])["contracts_not_checked"], [
            {"package": "json", "crates": ["json"], "about": ["scan"], "files": ["json:specs/Machine.antt"]}])

    def test_status_says_it(self):
        pkg = self.two({"specs/Machine.antt": ELSEWHERE})
        self.assertEqual(self.prove(pkg)[0], 0)
        status, out, err = self.run_in(pkg, "status", "--compiler", str(self.compiler))
        self.assertIn(SENTENCE, out + err)
        status, out, err = self.run_in(pkg, "status", "--json", "--compiler", str(self.compiler))
        self.assertEqual(json.loads(out)["contracts_not_checked"][0]["package"], "json")

    def test_status_holds_the_files_to_what_they_were_before_a_mod_line_was_taken_out(self):
        files = {"specs/Lib.antt": "pub mod Machine\nmod Kept\n", "specs/Machine.antt": ELSEWHERE,
                 "specs/Kept.antt": HERE, "proofs/Lib.antt": "mod Steps\n", "proofs/Steps.antt": ELSEWHERE}
        pkg = self.two(files, kind="bin")
        self.assertEqual(self.prove(pkg)[0], 0)

        def app():
            code, out, err = self.run_in(pkg, "status", "--json", "--compiler", str(self.compiler))
            self.assertEqual(code, 0, err)
            (crate,) = [c for c in json.loads(out)["crates"] if c["name"] == "app"]
            return crate["state"], crate["why"]

        self.assertEqual(app()[0], "proved", app()[1])
        (source,) = (self.work / "json").rglob("src")
        changed = [("specs/Lib.antt", "mod Machine\nmod Kept\n"), ("specs/Lib.antt", "mod Kept\n"),
                   ("proofs/Lib.antt", ""), ("specs/Machine.antt", ELSEWHERE + "\n"), ("specs/Kept.antt", "")]
        for rel, text in changed:
            file = source.parent / rel
            before = file.read_bytes()
            file.write_bytes(text.encode())
            self.assertEqual(app()[0], "unproved", rel)
            self.assertIn("`%s` of the crate `json` changed after the proof" % rel, app()[1])
            file.write_bytes(before)
        self.assertEqual(app()[0], "proved", app()[1])

    def test_the_mod_line_of_a_left_out_file_goes_and_no_other(self):
        pkg = self.two({"specs/Lib.antt": "pub mod Machine\nmod Kept\npub mod Nowhere\n",
                        "specs/Machine.antt": ELSEWHERE, "specs/Kept.antt": HERE})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual((pkg / "target/prove/in/json/specs/Lib.antt").read_text(encoding="utf-8"),
                         "\nmod Kept\npub mod Nowhere\n")

    def test_a_mod_line_that_ends_in_crlf_goes_too(self):
        pkg = self.two({"specs/Lib.antt": "", "specs/Machine.antt": ELSEWHERE, "specs/Kept.antt": HERE})
        (source,) = (self.work / "json").rglob("specs/Lib.antt")
        source.write_bytes(b"pub mod Machine\r\nmod Kept\r\n")
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual((pkg / "target/prove/in/json/specs/Lib.antt").read_bytes(), b"\r\nmod Kept\r\n")

    def test_what_the_parent_uses_of_a_left_out_file_goes_with_its_mod_line(self):
        lib = ("pub mod Machine\npub mod Kept\npub from Machine use *\nfrom Machine use a, b\n"
               "pub from Machine {\U0001d4c1} use g\npub from Machine use\n  e\n  , f\npub from Kept use *\n")
        pkg = self.two({"specs/Lib.antt": lib, "specs/Machine.antt": ELSEWHERE, "specs/Kept.antt": HERE})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        left = (pkg / "target/prove/in/json/specs/Lib.antt").read_text(encoding="utf-8")
        self.assertEqual([line for line in left.splitlines() if line], ["pub mod Kept", "pub from Kept use *"])

    def test_watch_says_it_beside_proved(self):
        pkg = self.two({"specs/Machine.antt": ELSEWHERE}, kind="bin")
        self.assertEqual(self.prove(pkg)[0], 0)
        args = argparse.Namespace(compiler=str(self.compiler), manifest_path=str(pkg / "Rattle.json"),
                                  target_dir=None, color="never", errors=3, poll=50)
        watch = cargo_rattle.Watch(args, io.StringIO())
        project = cargo_rattle.load_project(args)
        watch._scan(watch.scan_id, project)
        line = watch._proof_line()
        self.assertIn("PROVED", line)
        self.assertIn("; but " + SENTENCE, line)

    def test_in_your_own_package_such_a_file_is_given_to_the_compiler(self):
        status, out, err = self.prove(self.two({}, own={"specs/Machine.antt": ELSEWHERE}))
        self.assertEqual(status, 0, err)  # the stand-in says yes to all; the compiler refuses it (see `Real`)
        self.assertEqual(self.given("app"), ["Machine.antt"])
        self.assertNotIn("NOT checked", err)

    def test_a_file_that_names_only_crates_that_are_there_stays_whatever_is_wrong_with_it(self):
        pkg = self.two({"specs/Typo.antt": "from Rattle.json.specs.Nowhere use Thing\n",
                        "specs/Broken.antt": "this is not AnTT (\n",
                        "specs/Core.antt": "from Rattle.core.specs.Lemmas use x\n",
                        "specs/Said.antt": "-- was Rattle.scan.specs.Lib\n{- {- Rattle.scan.x -} Rattle.scan.y -}\n"
                                           'name = "Rattle.scan.z"\n'})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.given("json"), ["Broken.antt", "Core.antt", "Said.antt", "Typo.antt"])
        self.assertNotIn("NOT checked", err)

    def test_a_name_after_a_comment_or_a_text_is_seen(self):
        for text in ('{- x -} from Rattle.scan.specs use a\n', 'x = "{-"\nfrom Rattle.scan.specs use a\n',
                     '-- {-\nfrom Rattle.scan.specs use a\n', 'f = Rattle.scan.crate.src.g\n'):
            self.assertEqual(cargo_rattle._named_crates(text), {"scan"}, text)

    def test_a_failure_in_a_package_names_it_and_the_foreign_functions(self):
        self.exec.fail_on = "theorem"
        real = cargo_rattle.Prove.end_step

        def say(job, argv, cwd, what, outputs, ended, **more):
            if ended[0] and job.current_crate == "json":
                ended = (ended[0], "", FOREIGN.replace("dep::", "json::"))
            return real(job, argv, cwd, what, outputs, ended, **more)

        with mock.patch.object(cargo_rattle.Prove, "end_step", say):
            status, out, err = self.prove(self.two({}))
        self.assertEqual(status, 101, err)
        self.assertIn("the package `json`, which your program uses, can't be proved", err)
        self.assertIn("`json::sys::gettid`", err)
        self.assertIn("your program still builds and tests", err)
        self.assertNotIn("change the code, its contract or proofs/", err)
        self.assertNotIn("declare it in", err)
        self.assertNotRegex(err, r"(?m)^\s*Proved ")

    def refused(self, errors, *extra):
        """`prove` where the package `json` is refused with ERRORS."""
        self.exec.fail_on = "theorem"
        real = cargo_rattle.Prove.end_step

        def say(job, argv, cwd, what, outputs, ended, **more):
            if ended[0] and job.current_crate == "json":
                count = errors.count("error: ")
                ended = (1, "", "%s\nfound %d error%s\n" % (errors, count, "s" if count > 1 else ""))
            return real(job, argv, cwd, what, outputs, ended, **more)

        with mock.patch.object(cargo_rattle.Prove, "end_step", say):
            status, out, err = self.prove(self.two({}), *extra)
        self.assertEqual(status, 101, err)
        return out, err

    def test_the_one_open_goal_of_a_package_is_printed_without_the_advice(self):
        _, err = self.refused(GOAL % (("f",) * 3))
        self.assertIn("given loop-x : Type\n    goal returns, line 3 : ⟦x ≡ 1⟧\n      -- all that is known", err)
        self.assertNotIn("if a goal is false", err)
        self.assertNotIn("answer each goal", err)
        self.assertIn("the package `json`, which your program uses, can't be proved: see the errors above.", err)

    def test_more_goals_of_the_one_error_are_counted_and_not_printed(self):
        _, err = self.refused((GOAL % (("f",) * 3)).replace("    if a goal is false", SECOND))
        self.assertIn("goal returns, line 3", err)
        self.assertNotIn("goal returns-two", err)
        self.assertIn("see the goal above; `cargo rattle prove --verbose` shows the other 1.", err)

    def test_several_errors_of_a_package_stay_short_and_say_how_to_see_the_goals(self):
        _, err = self.refused("%s\n%s" % (GOAL % (("f",) * 3), GOAL % (("g",) * 3)))
        self.assertIn("error: `g` has goals", err)
        self.assertNotIn("goal returns, line 3", err)
        self.assertNotIn("see the errors above", err)
        self.assertIn("can't be proved: its open goals are not printed here: `cargo rattle prove --verbose` shows "
                      "them, as does `cargo rattle prove` in %s." % os.path.join("..", "json"), err)
        self.assertNotIn("shows all that the compiler said", err)

    def test_a_package_on_another_drive_of_windows_is_named_by_its_whole_path(self):
        real, there = os.path.relpath, (self.work / "json").resolve()

        def relpath(path, start=os.curdir):
            if Path(path) == there:  # as `ntpath.relpath` says of D:\\json from C:\\p
                raise ValueError("path is on mount 'D:', start on mount 'C:'")
            return real(path, start)

        with mock.patch.object(os.path, "relpath", relpath):
            _, err = self.refused("%s\n%s" % (GOAL % (("f",) * 3), GOAL % (("g",) * 3)))
        self.assertIn("them, as does `cargo rattle prove` in %s." % there, err)

    def test_the_json_of_a_refused_package_says_what_it_said(self):
        out, _ = self.refused(GOAL % (("f",) * 3), "--message-format", "json")
        last = json.loads(out.splitlines()[-1])
        self.assertIn("see the errors above", json.dumps(last))
        self.assertNotIn("--verbose` shows it", json.dumps(last))

    def test_a_program_refused_as_a_whole_for_what_a_package_uses_names_it(self):
        self.exec.fail_on = "verdict"
        real = cargo_rattle.Prove.end_step

        def say(job, argv, cwd, what, outputs, ended, **more):
            if ended[0]:
                ended = (ended[0], "", "error: the program needs `std::x`, which is foreign\n    `json` uses it\n")
            return real(job, argv, cwd, what, outputs, ended, **more)

        with mock.patch.object(cargo_rattle.Prove, "end_step", say):
            status, out, err = self.prove(self.two({}, kind="bin"))
        self.assertEqual(status, 101, err)
        self.assertIn("the package `json`, which your program uses, can't be proved", err)
        self.assertNotIn("change the code, its contract or proofs/", err)


class Controls(Deps):
    """A fault planted in `prove`, and the test above that then fails."""

    def test_control_files_of_your_own_package_left_out(self):
        def all_of_them(project, name, folder, library=()):
            return {p.relative_to(folder).as_posix(): ["scan"] for p in Path(folder).glob("specs/*.antt")}

        with mock.patch.object(cargo_rattle, "_foreign_proofs", all_of_them):
            with self.assertRaises(AssertionError):
                Deps.test_in_your_own_package_such_a_file_is_given_to_the_compiler(self)

    def test_control_comments_read_as_code(self):
        with mock.patch.object(cargo_rattle, "_named_crates",
                               lambda text: set(re.findall(r"Rattle\.([a-z]+)\.", text))):
            with self.assertRaises(AssertionError):
                Deps.test_a_file_that_names_only_crates_that_are_there_stays_whatever_is_wrong_with_it(self)

    def test_control_the_goal_of_a_package_left_out(self):
        with mock.patch.object(cargo_rattle.Prove, "print_short", cargo_rattle.Prove.print_errors_only):
            with self.assertRaises(AssertionError):
                Deps.test_the_one_open_goal_of_a_package_is_printed_without_the_advice(self)

    def test_control_the_goals_left_out_without_a_word(self):
        def silent(job, text):
            job.print_errors_only(text)

        with mock.patch.object(cargo_rattle.Prove, "print_short", silent):
            with self.assertRaises(AssertionError):
                Deps.test_several_errors_of_a_package_stay_short_and_say_how_to_see_the_goals(self)

    def test_control_the_sentence_left_unsaid(self):
        with mock.patch.object(cargo_rattle, "_not_checked", lambda left: []):
            with self.assertRaises(AssertionError):
                Deps.test_files_about_a_crate_that_is_not_there_are_left_out_and_said(self)


for name in [n for n in dir(Deps) if n.startswith("test_") and not n.startswith("test_control")]:
    setattr(Controls, name, None)  # inherited for their code: run once, in `Deps`


# --- the real compiler ------------------------------------------------------------------------

SPEC = """from Prim.Native.Nat use ℕ
from native.Bool use ltb
from std.Bool use cond

abbrev pub larger : ℕ → ℕ → ℕ
larger x y = cond (ltb x y) y x
"""
LEMMA = """from Prim.Native.Nat use ℕ
from std.Path use ◌≡◌, refl

pub same : (n : ℕ) → n ≡ n
same n = refl
"""
FALSE = """from Prim.Native.Nat use ℕ, suc
from std.Path use ◌≡◌, refl

pub wrong : (n : ℕ) → n ≡ suc n
wrong n = refl
"""
TACTIC = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"
PACKAGE = os.environ.get("RATTLE_COMPILER")  # before a test clears the environment
STACK = Path(__file__).resolve().parents[2]


def inner(crate):
    """The files of the inner crate CRATE: a contract in the code, a spec that it names, and a hand proof."""
    return {"src/lib.rt": "#[total]\npub fn %s(x: u8, y: u8) -> u8\n    ensures { result ≡ specs.larger x y }\n"
                          "{\n    if x < y { y } else { x }\n}\n" % crate.split("_")[1],
            "specs/Lib.antt": SPEC,
            "proofs/Lib.antt": TACTIC + "pub mod Lemmas\n",
            "proofs/Lemmas.antt": LEMMA}


@REAL
class Real(ProveBase):
    windows = os.name == "nt"  # the real compiler: the package is this system's

    def setUp(self):
        super(ProveBase, self).setUp()  # the stand-in compiler and its kit stay out
        self.compiler = PACKAGE

    def pair(self, edit=None, facade=("pub use pair_left::left;\npub use pair_right::right;\n",)):
        """A program that uses the package `pair` of two inner crates with proofs, and EDIT({crate: files})."""
        crates = {"pair_left": inner("pair_left"), "pair_right": inner("pair_right")}
        if edit:
            edit(crates)
        entries = {"pair": ("lib", ["std", "pair_left", "pair_right"], {"src/lib.rt": facade[0]})}
        entries.update({name: ("lib", ["std"], files) for name, files in crates.items()})
        self.package(self.work / "pair", entries, name="pair")
        return self.program("pair", "use pair::left;\nfn main() {\n    left(1, 2);\n}\n")

    def program(self, dep, text):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std", dep], {"src/main.rt": text})})
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["packages"] = {dep: {"version": "0.1.0", "path": "../" + dep}}
        write(pkg / "Rattle.json", json.dumps(data))
        return pkg

    def refused(self, pkg, *words):
        status, out, err = self.prove(pkg)
        self.assertNotEqual(status, 0, err)
        self.assertNotRegex(err, r"(?m)^\s*Proved ")
        for word in words:
            self.assertIn(word, out + err)

    def test_two_inner_crates_with_proofs_are_proved(self):
        status, out, err = self.prove(self.pair())
        self.assertEqual(status, 0, out + err)
        self.assertIn("`pair_left`", err)
        self.assertIn("`pair_right`", err)
        self.assertNotIn("NOT checked", err)

    def test_a_false_proof_in_an_inner_crate_is_refused(self):
        self.refused(self.pair(lambda c: c["pair_right"].update({"proofs/Lemmas.antt": FALSE})), "Lemmas.antt")

    def test_a_missing_inner_proof_is_named(self):
        self.refused(self.pair(lambda c: c["pair_right"].pop("proofs/Lemmas.antt")), "Lemmas", "pair_right")

    def test_a_false_contract_of_an_inner_crate_is_refused(self):
        def wrong(crates):
            files = crates["pair_right"]
            files["src/lib.rt"] = files["src/lib.rt"].replace("{ y } else { x }", "{ x } else { y }")
        self.refused(self.pair(wrong), "right")

    def stale(self, code, specs=None):
        """The package `json`, whose specs/ and proofs/ are about the crate `scan`."""
        files = {"src/lib.rt": code, "proofs/Steps.antt": "from Rattle.scan.specs.Lib use larger\n",
                 "proofs/Lib.antt": TACTIC + "pub mod Steps\n"}
        files.update(specs or {"specs/Lib.antt": "pub mod Machine\n",
                               "specs/Machine.antt": "from Rattle.scan.crate.src use Thing\n"})
        self.package(self.work / "json", {"json": ("lib", ["std"], files)}, name="json")
        return self.program("json", "use json::one;\nfn main() {\n    one();\n}\n")

    def test_a_program_with_a_stale_package_is_proved_and_says_what_was_not(self):
        status, out, err = self.prove(self.stale("pub fn one() -> u8 {\n    1\n}\n"))
        self.assertEqual(status, 0, out + err)
        self.assertIn("without the contracts of the package `json`", err)
        self.assertIn(SENTENCE, err)

    def test_a_contract_that_needs_a_left_out_spec_is_refused(self):
        code = "#[total]\npub fn one() -> u8\n    ensures { result ≡ specs.larger 1 0 }\n{\n    1\n}\n"
        pkg = self.stale(code, {"specs/Lib.antt": "-- was Rattle.scan\nfrom Rattle.scan.crate.src use Thing\n" + SPEC})
        self.refused(pkg, "larger", "`json`")

    def test_a_broken_file_that_stays_beside_left_out_ones_is_refused(self):
        code = "pub fn one() -> u8 {\n    1\n}\n"
        pkg = self.stale(code, {"specs/Lib.antt": "pub mod Machine\npub mod Broken\n",
                                "specs/Machine.antt": "from Rattle.scan.crate.src use Thing\n",
                                "specs/Broken.antt": "this is not AnTT (\n"})
        self.refused(pkg, "Broken.antt")

    @unittest.skipUnless((STACK / "ui-state" / "Rattle.json").is_file(), "needs the stack beside cargo-rattle")
    def test_a_program_with_the_stack_s_ui_state_is_refused_without_advice_on_files_of_others(self):
        pkg = self.program("ui_state", "#[unconfined]\nfn main() {}\n")
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["packages"] = {"ui_state": {"version": "0.1.0", "path": str(STACK / "ui-state")}}
        other = json.loads((STACK / "ui-state" / "Rattle.json").read_text(encoding="utf-8"))
        for name, entry in other.get("packages", {}).items():
            data["packages"][name] = dict(entry, path=str((STACK / "ui-state" / entry["path"]).resolve()))
        write(pkg / "Rattle.json", json.dumps(data))
        status, out, err = self.prove(pkg)
        self.assertNotEqual(status, 0, err)
        self.assertNotRegex(err, r"(?m)^\s*Proved ")
        self.assertIn("the package `ui_state`, which your program uses, can't be proved", err)
        self.assertIn("your program still builds and tests", err)
        for advice in ("proofs/Lib.antt", "answer each goal", "by_hand` in proofs/", "add a bound like"):
            self.assertNotIn(advice, out + "".join(l for l in err.splitlines(True) if not l.startswith("error")))

    def test_your_own_files_about_a_crate_that_is_not_there_are_refused(self):
        self.stale("pub fn one() -> u8 {\n    1\n}\n")
        self.refused(self.work / "json", "Rattle.scan", "name `scan`, which Rattle.json does not list")


PROGRAMS = Path(__file__).resolve().parent / "fixtures" / "with-contracts"
# For each program with a contract of its own: the package of the stack that it uses, the crate that the package's
# specs/ and proofs/ are about, a piece of the program's body, and the same piece made wrong.
CASES = (("http", "head", "if found { 200 } else { 404 }", "if found { 200 } else { 500 }"),
         ("crypto", "sha256", "digest[0] % 16", "digest[0] % 32"),
         ("json", "scan", "{ length } else { limit }", "{ limit } else { length }"))


@unittest.skipUnless((STACK / "http" / "Rattle.json").is_file(), "needs the stack beside cargo-rattle")
class Programs(unittest.TestCase):
    def test_the_programs_are_there_and_complete(self):
        for name, about, right, wrong in CASES:
            with self.subTest(name):
                folder = PROGRAMS / name
                manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
                self.assertIn(name, manifest["crates"]["uses_" + name]["deps"])
                for entry in manifest["packages"].values():
                    self.assertTrue((folder / entry["path"] / "Rattle.json").resolve().is_file(), entry)
                main = (folder / "src" / "main.rt").read_text(encoding="utf-8")
                # A plain `.rt` file may not call into a `.rs` package, and a `.rs` file has no contract.
                self.assertIn("\n#![dialect(Rust)]\n", main)
                self.assertIn("\n    ensures {", main)
                self.assertRegex(main, r"(?m)^use %s::|\b%s::\w+\(" % (name, name))
                self.assertEqual(main.count(right), 1)
                self.assertNotIn(wrong, main)
                self.assertEqual((folder / "proofs" / "Lib.antt").read_text(encoding="utf-8"),
                                 cargo_rattle.DEFAULT_TACTIC + "\n")
                # What `prove` leaves out: files of the package about a crate that it does not list.
                package = STACK / name
                self.assertNotIn(about, json.loads((package / "Rattle.json").read_text(encoding="utf-8"))["crates"])
                self.assertTrue(any(re.search(r"\bRattle\.%s\." % about, path.read_text(encoding="utf-8"))
                                    for below in ("specs", "proofs") for path in (package / below).rglob("*.antt")))


@REAL
@unittest.skipUnless((STACK / "http" / "Rattle.json").is_file(), "needs the stack beside cargo-rattle")
class RealPrograms(ProveBase):
    windows = os.name == "nt"  # the real compiler: the package is this system's

    def setUp(self):
        super(ProveBase, self).setUp()  # the stand-in compiler and its kit stay out
        self.compiler = PACKAGE

    def program(self, name, edit=None):
        folder = self.work / name
        shutil.copytree(PROGRAMS / name, folder, ignore=shutil.ignore_patterns("target"))
        manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        for dep, entry in manifest["packages"].items():
            entry["path"] = str(STACK / dep)
        write(folder / "Rattle.json", json.dumps(manifest))
        if edit:
            main = folder / "src" / "main.rt"
            write(main, main.read_text(encoding="utf-8").replace(*edit))
        return folder

    def test_a_program_with_http_crypto_or_json_is_proved_and_says_what_was_not(self):
        for name, about, _, _ in CASES:
            with self.subTest(name):
                status, out, err = self.prove(self.program(name))
                self.assertEqual(status, 0, out + err)
                self.assertRegex(err, r"(?m)^ *Proved [^\n]*`uses_%s` [^\n]* without the contracts of the package `%s`$"
                                 % (name, name))
                self.assertIn("note: the contracts of the package `%s` were NOT checked: for its code `Proved` says "
                              "only that it has no undefined behavior (its specs/ and proofs/ are about `%s`, which "
                              "this program does not have)\n" % (name, about), err)

    def test_a_wrong_body_of_each_is_refused(self):
        for name, _, right, wrong in CASES:
            with self.subTest(name):
                status, out, err = self.prove(self.program(name, (right, wrong)))
                self.assertNotEqual(status, 0, out + err)
                self.assertNotRegex(err, r"(?m)^ *Proved ")
                self.assertIn("did not show that an `ensures` holds", out + err)


if __name__ == "__main__":
    unittest.main()
