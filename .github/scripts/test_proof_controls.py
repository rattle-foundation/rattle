"""stack/proof_controls.py: what it changes and what it leaves alone. No compiler is needed here.

What a proof says of a change is not tested here: that takes the package of a release.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOP = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("proof_controls", TOP / "stack" / "proof_controls.py")
controls = importlib.util.module_from_spec(spec)
sys.modules["proof_controls"] = controls
spec.loader.exec_module(controls)


def changes(text, kind=None):
    """What each change makes of the text, as (kind, old, new). A whole body is only there if it is asked for."""
    return [(c.kind, text[c.start:c.end], c.new) for c in controls.Planter(text).all()
            if kind == c.kind or kind is None and c.kind != "panic"]


class Reading(unittest.TestCase):
    def test_a_contract_is_never_changed(self):
        text = """
            ghost { from Rattle.x.specs use f -- a comment's } and an it's
            };
            /// Doc: a < b.
            fn least(a: u8, b: Vec<u8>) -> u8
                requires io { a < 9 }
                ensures small { result ≤ a - 1 }
                ensures { (i : ℕ) → i < a → it's i ≡ 0 }
            {
                prove! { a < 9 };
                0
            }"""
        self.assertEqual(changes(text), [])

    def test_a_ghost_member_with_a_default_is_read(self):
        text = "trait T { ghost fits: { Self → Type 0 } = { λ _. a < b }; fn f(&self) -> bool { self.x < 1 } }"
        self.assertEqual([c[0] for c in changes(text)], ["index", "compare"])

    def test_tests_are_left_alone(self):
        text = "#[cfg(test)] mod tests { fn f() { x = 1; } } #[test] fn g() { x = 1; } fn h() { x = 1; }"
        self.assertEqual(changes(text), [("write", "x = 1;", "")])

    def test_each_function_has_its_type_and_its_promise(self):
        text = """impl<'a, T> Slice<'a, T> { fn a() ensures { ⊤ } { } fn b() { } }
            impl Clone for Key { fn clone(&self) -> Key { *self } } fn c() { }"""
        found = [(f.name, f.promise) for f in controls.functions(controls.read(text))]
        self.assertEqual(found, [("Slice<'a, T>::a", "own"), ("Slice<'a, T>::b", "none"),
                                 ("Clone for Key::clone", "trait"), ("c", "none")])

    def test_what_it_cannot_read_is_an_error(self):
        with self.assertRaises(controls.Unreadable):
            controls.read("fn f() { (] }")


class Planting(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(changes("fn f() { a.len() < b && c == d }", "compare"), [("compare", "<", ">"), ("compare", "==", "!=")])

    def test_types_are_no_comparison(self):
        self.assertEqual(changes("fn f() { let a: Vec<Vec<u8>> = g::<u8>(); }"), [])

    def test_index(self):
        self.assertEqual(changes("fn f() { a[i & 7] }"), [("index", "i & 7", "(i & 7) + 1")])
        self.assertEqual(changes("fn f() { a[0] }"), [("index", "0", "1")])
        self.assertEqual(changes("fn f() { for i in 0..n { } }"), [("index", "0", "1"), ("index", "n", "n - 1")])
        self.assertEqual(changes("fn f() { [0; 4] }"), [])

    def test_branch(self):
        self.assertEqual(changes("fn f() { if a { b } }"), [("branch", "a", "false && (a)")])
        self.assertEqual(changes("fn f() { if a { b } else { c } }"),
                         [("branch", "a", "false && (a)"), ("branch", "a", "true || (a)")])
        self.assertEqual(changes("fn f() { if let Some(a) = b { c } else { d } }"),
                         [("branch", "if let Some(a) = b { c } else { d }", "{ d }")])

    def test_an_arm_goes_only_if_another_takes_the_rest(self):
        self.assertEqual(changes("fn f() { match a { 1 => 2, _ => 3 } }"), [("branch", "1 => 2,", "")])
        self.assertEqual(changes("fn f() { match a { A => 2, B => 3 } }"), [])

    def test_swap(self):
        self.assertEqual(changes("fn f() { x + a.b - c * 2 }"), [("swap", "x + a.b - c * 2", "(c * 2) - (x + a.b)")])
        self.assertEqual(changes("fn f() { g(a, b + 1) }"), [("swap", "a, b + 1", "b + 1, a")])
        self.assertEqual(changes("fn f() { z[..n - m] }", "swap"), [("swap", "n - m", "m - n")])

    def test_write(self):
        self.assertEqual(changes("fn f() { let mut a = 1; a += b; v.push(a); assert!(a); g()?; a }"),
                         [("write", "a += b;", ""), ("write", "v.push(a);", ""), ("write", "g()?;", "")])

    def test_a_write_after_a_block_is_a_statement_of_its_own(self):
        self.assertEqual(changes("fn f() { loop { a = 1; } b = 2; }"), [("write", "a = 1;", ""), ("write", "b = 2;", "")])

    def test_one_change_at_a_time(self):
        text = "fn f() { a = 1; b = 2; }"
        self.assertEqual([controls.with_change(text, c) for c in controls.Planter(text).all() if c.kind != "panic"],
                         ["fn f() {  b = 2; }", "fn f() { a = 1;  }"])


    def test_panic_takes_the_whole_body_but_not_of_a_const_fn(self):
        text = "#[total] fn f() -> u8 ensures { ⊤ } { let a = 1; a } pub const fn g() -> u8 { 1 } const N: u8 = 1; fn h() { }"
        self.assertEqual(changes(text, "panic"), [("panic", "{ let a = 1; a }", "{ panic!() }"), ("panic", "{ }", "{ panic!() }")])


class Judging(unittest.TestCase):
    REFUSED = """error: `f` has goals that its tactic doesn't prove
  --> /w/src/lib.rt:4:1
   |
4  | pub fn f() -> u8
      args : { }
    goal panic-allowed, line 6 : ⊤ → ⊥
    goal other, line 7 : ⊥

found 1 error
"""

    def test_a_body_that_panics_is_judged_by_the_line_of_its_function(self):
        found = controls.judge_panics(self.REFUSED, [("/w/src/lib.rt", 4), ("/w/src/lib.rt", 9)])
        self.assertEqual(found, {("/w/src/lib.rt", 4): "panic-allowed, line 6 : ⊤ → ⊥", ("/w/src/lib.rt", 9): None})

    def test_a_proof_that_ends_early_judges_nothing(self):
        for text in ("error: missing field(s) of `f-given`: loop-i\n", self.REFUSED.replace("found 1 error", "found 2 errors")):
            with self.assertRaises(controls.Unreadable):
                controls.judge_panics(text, [("/w/src/lib.rt", 4)])

    def test_a_refusal_by_name_is_told_apart(self):
        by_name = "error: record `known` has no field `if-a-gt0`\n  --> proofs/Lib.antt:3:1\n"
        goal = "error: `omega`: the goal does not follow from what it read\n  --> proofs/Lib.antt:9:1\n"
        self.assertTrue(all(controls.BY_NAME.search(e) for e in controls.errors(by_name)))
        self.assertFalse(all(controls.BY_NAME.search(e) for e in controls.errors(by_name + goal)))
        self.assertEqual(len(controls.errors(by_name + goal)), 2)

    def test_the_table_counts_each_verdict(self):
        row = {"file": "a.rt", "line": 1, "function": "f", "promise": "own", "old": "<", "new": ">", "seconds": 1.0, "why": ""}
        rows = [dict(row, kind="compare", verdict=v) for v in controls.VERDICTS]
        self.assertIn("| all | 4 | 1 | 0 | 1 | 1 | 1 | 1.0 s |", controls.table(rows))


@unittest.skipIf(os.name == "nt", "the script runs a release for Linux")
class FromTheCommandLine(unittest.TestCase):
    """From the words on the command line to the answer. `compiler` stands in for the compiler of a package."""

    SOURCE = """pub fn f(is_clean: bool) -> u32
    ensures { Exits result is_clean }
{
    if is_clean {
        return 0;
    }
    2
}
"""
    PROOF = "mod proofs where\n\npub f-returns : f-returns-goal\nf-returns known = inl refl\n"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.report, self.asked, self.meanwhile = self.top / "report.jsonl", [], {}
        sha = controls.hashlib.sha256(b"rattle").hexdigest()
        self.write({
            "package/rattle": "rattle", "package/prove/KIT.json": json.dumps({"compiler_sha256": sha, "library": []}),
            "package/prove/recipe.json": json.dumps([{"mnemonic": "RattleInterface", "label": "//library/%s:%s" % (c, c), "args": []}
                                                     for c in ("core", "std")]),
            "MODULE.bazel": "", "low/BUILD.bazel": 'rattle_library(name = "low", deps = ["//library/std"])', "low/src/lib.rt": "",
            "low/specs/Lib.antt": "", "crate/BUILD.bazel": 'rattle_library(name = "x", deps = ["//library/std", "//low"])',
            "crate/src/lib.rt": self.SOURCE, "crate/specs/Lib.antt": "forbids", "crate/proofs/Lib.antt": self.PROOF})

    def write(self, files):
        for name, text in files.items():
            path = self.top / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")

    def compiler(self, argv, limit=None):
        """A step of the compiler. The hand proof of `f` doesn't fit a changed body."""
        step, args = argv[0], [str(a) for a in argv]
        out = Path(args[args.index("--output") + 1])
        self.asked.append((step, out.parent.name))
        self.write(self.meanwhile.get(self.asked[-1], {}))
        if step == "theorem":
            Path(str(out) + ".cache").mkdir(exist_ok=True)
            if "false &&" in Path(args[-1]).read_text(encoding="utf-8"):
                return controls.Step(1, "error: it doesn't fit\n  --> %s:4:20\n" % args[args.index("--antt") + 1].partition("=")[2], 1.0)
        return controls.Step(0, "", 1.0)

    def run_it(self, *words):
        """Runs the script on the crate's one change of the kind `branch`, and returns what it prints, or ends with."""
        self.asked, out = [], io.StringIO()
        words = ["proof_controls.py", "--package", str(self.top / "package"), "--work", str(self.top), str(self.top / "crate"),
                 "--kind", "branch"] + list(words)
        with mock.patch.object(controls, "TOP", self.top), mock.patch.object(sys, "argv", words), contextlib.redirect_stdout(out), \
                mock.patch.object(controls.Prover, "run", lambda prover, *a: self.compiler(*a)):
            try:
                self.assertEqual(controls.main(), 0)
            except SystemExit as e:
                return str(e)
        return out.getvalue()

    def test_an_old_answer_is_used_only_if_nothing_under_it_has_changed(self):
        words = ("--report", str(self.report))
        self.assertIn("\nnoticed ", self.run_it(*words))
        self.assertIn(("bodies", "out"), self.asked)
        self.assertIn("\nnoticed ", self.run_it(*words))
        self.assertNotIn(("bodies", "out"), self.asked, "the answer is there already")
        before = self.report.read_bytes()
        for name in ("crate/specs/Lib.antt", "crate/proofs/Lib.antt", "crate/src/lib.rt", "crate/BUILD.bazel", "low/specs/Lib.antt",
                     "package/prove/KIT.json", "package/prove/recipe.json"):
            with self.subTest(name):
                text = (self.top / name).read_text(encoding="utf-8")
                self.write({name: text + "\n"})
                self.assertIn("another state", self.run_it(*words))
                self.write({name: text})
        self.write({"crate/lemmas/New.antt": ""})
        self.assertIn("another state", self.run_it(*words))
        (self.top / "crate/lemmas/New.antt").unlink()
        self.report.write_bytes(b"{}\n" + before)
        self.assertIn("another state", self.run_it(*words), "a row of an older version of the script")

    def test_a_crate_that_changes_during_the_run_gets_no_answer(self):
        for when, kind, before in ((("theorem", "out"), "branch", None), (("theorem", "out"), "panic", None),
                                   (("theorem", "honest"), "branch", "an answer")):
            with self.subTest(when=when, kind=kind):
                self.meanwhile = {}
                self.write({"crate/specs/Lib.antt": "forbids"})
                self.report.unlink(missing_ok=True)
                if before:
                    self.run_it("--report", str(self.report))
                    before = self.report.read_bytes()
                self.meanwhile = {when: {"crate/specs/Lib.antt": "allows"}}
                self.assertIn("changed while its proofs ran", self.run_it("--report", str(self.report), "--kind", kind))
                self.assertEqual(self.report.read_bytes() if self.report.exists() else None, before)


class EveryProvedCrate(unittest.TestCase):
    def test_the_proved_crates_of_the_stack_can_be_read(self):
        for folder in ("crypto", "http"):
            for build in sorted((TOP / "stack" / folder).rglob("BUILD.bazel")):
                crate = controls.Crate(build.parent)
                with self.subTest(crate.name):
                    self.assertTrue(controls.planted(crate, ["*"], [], controls.KINDS, ("own", "trait", "none")))


if __name__ == "__main__":
    unittest.main()
