# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The `summary:` and `help:` lines that `check`, `build`, `run` and `prove` print above the compiler's refusal.
The texts of the compiler below are its own, of 0.1.0, shortened.

Run: python3 -m unittest discover -s tests -v
"""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import SCRIPT, _cwd, cargo_rattle, run_cargo_rattle
from test_prove import ProveBase

PAGE = SCRIPT.parents[2] / "rattle/docs/FIRST-PROOF.md"


def goals(function, how, body):
    return ("error: `%s` %s\n --> src/lib.rt:2:1\n  |\n2 | pub fn %s()\n  | ^\n" % (function, how, function)
            + "".join("    %s\n" % line for line in body) + "\nfound 1 error\n")


def message(said, source, column=1):
    return "error: %s\n --> src/lib.rt:3:%d\n  |\n3 | %s\n  | ^\n\nfound 1 error\n" % (said, column, source)


TACTIC, ANSWERS = "has goals that its tactic doesn't prove", "has goals that proofs/ doesn't answer"
ADD = goals("add", TACTIC, ["goal overflow_add-result, line 3 : (args.a + args.b) < (2 ^ 32)"])


def summary(text):
    lines = cargo_rattle.refusal_summary(text)
    assert len(lines) in (0, 2), lines
    return "\n".join(lines).split(" See ")[0]


class Texts(unittest.TestCase):
    def test_the_goal_and_its_line(self):
        self.assertEqual(summary(ADD), "summary: src/lib.rt:3: `add`: the proof did not show that a `+` stays in "
                                       "range.\nhelp: a `requires` may need to bound the values.")

    def test_each_kind_of_goal(self):
        for goal, words in (("overflow_sub-result", "a `-` stays"), ("overflow_mul-x", "a `*` stays"),
                            ("in_bounds-xs", "an index is in bounds"), ("nonzero_div-result", "a divisor"),
                            ("cast-result", "the type of an `as`"), ("loop-i-init", "`i` holds at the start"),
                            ("loop-i-preserved", "`i` still holds"), ("loop-i-smaller", "gets smaller"),
                            ("inc-2-requires", "the `requires` of `inc` holds"), ("returns", "an `ensures` holds"),
                            ("returns-clause-low", "an `ensures` holds"), ("unwrap-allowed", "an `unwrap`"),
                            ("assert!abort-else-x-lt10-allowed", "an `assert!`"),
                            ("unreachable!abort-allowed", "`unreachable!` is never"),
                            ("sum-allowed", "the call `sum` returns")):
            with self.subTest(goal):
                self.assertIn(words, summary(goals("f", TACTIC, ["goal %s, line 4 : x" % goal])))

    def test_a_function_with_the_name_of_a_built_in_goal(self):
        # the goal of a call is the callee's name, which may be `cast` or `in_bounds`
        for goal, words in (("cast-requires", "the `requires` of `cast` holds"),
                            ("in_bounds-2-requires", "the `requires` of `in_bounds` holds"),
                            ("cast-requires-clause-small", "the `requires` of `cast` holds"),
                            ("take-3-requires-clause-small", "the `requires` of `take` holds"),
                            ("assert_small-allowed", "the call `assert_small` returns"),
                            ("debug_assert!abort-else-x-gt3-allowed", "a `debug_assert!` never fails")):
            with self.subTest(goal):
                self.assertIn(words, summary(goals("f", TACTIC, ["goal %s, line 4 : x" % goal])))

    def test_a_call_inside_a_macro_is_named_without_the_macro(self):
        for goal in ("println!double-requires", "assert_eq!double-requires", "println!double-2-requires"):
            with self.subTest(goal):
                self.assertIn("the `requires` of `double` holds", summary(goals("main", TACTIC,
                                                                                ["goal %s, line 4 : x" % goal])))

    def test_a_loop_with_no_invariant_and_no_measure(self):
        text = goals("down", ANSWERS, ["given loop-n : down-loop-n → Type κ",
                                       "given loop-n-measure : down-loop-n-measure → ℕ",
                                       "goal loop-n-init, line 3 : x", "goal overflow_sub-n, line 4 : y"])
        self.assertIn("summary: src/lib.rt:3: `down` has a loop, `n`, for which proofs/ gives no invariant and no "
                      "measure.", summary(text))

    def test_only_an_invariant_or_only_a_measure_is_lacking(self):
        for given, words in (("loop-i", "gives no invariant."), ("loop-i-measure", "gives no measure.")):
            text = goals("f", ANSWERS, ["given %s : x → Type κ" % given, "goal loop-i-init, line 3 : x"])
            self.assertIn(words, summary(text))

    def test_a_weak_invariant_is_not_called_a_missing_one(self):
        # the compiler names the `given` of an invariant that proofs/ has, too
        text = goals("f", TACTIC, ["given loop-i : f-loop-i → Type κ", "goal loop-i-preserved, line 6 : x"])
        self.assertIn("still holds after a turn", summary(text))
        self.assertNotIn("gives no", summary(text))

    def test_no_default_tactic(self):
        text = goals("inc", ANSWERS, ["goal overflow_add-result, line 5 : x",
                                      "to have the default tactic try every goal, put this line in proofs/Lib.antt:"])
        self.assertIn("no default tactic tried them", summary(text))

    def test_a_call_that_may_not_end(self):
        text = goals("run", TACTIC, ["goal helper-ends, line 7 : x",
                                     "the contract of `helper` lets it run forever or panic"])
        self.assertIn("`run` calls `helper`, whose contract lets it run forever or panic", summary(text))

    def test_messages_of_one_line(self):
        for said, source, words in (
                ("expected type `Type ?ℓ0`, but this has type `Bool` — here", "    ensures { result }",
                 "this is a `bool`"),
                ("expected type `ℕ`, but this has type `RattleOwnership.References.MutValue ℕ`", "{ x < 1 }",
                 "`x.old`"),
                ("expected type `ℕ`, but this has type `RattleOwnership.References.RefValue ℕ`", "{ x < 1 }",
                 "`x.now`"),
                ("`requires` is a keyword in a `.rt` file, so it can't be a name", "#[requires(x < 1)]",
                 "not an attribute"),
                ("expected `,` or `>`", "    where x < 10", "`where`"),
                ("expected `{`", "        invariant { i ≤ n }", "Invariants.antt"),
                ("expected an expression, found `)` (note: the element", "    requires { 0 < xs.len() }",
                 "`length xs.now`"),
                ("expected the end of the term, found `.` (note: a", "    ensures { forall i. x }", "`(i : ℕ)")):
            with self.subTest(said):
                self.assertIn(words, summary(message(said, source)))

    def test_nothing_where_it_is_not_known(self):
        for text in ("", "found 1 error\n", message("expected `u64`, found `u32`", "    a + b"),
                     message("expected `,` or `>`", "fn f<T U>()"),
                     message("expected `,` or `>`", "    where T: Copy Drop"),
                     message("expected `{`", "    if x y"),
                     message("expected an expression, found `)`", "    f(a, )"),
                     message("`requires` is a keyword in a `.rt` file, so it can't be a name", "    let requires = 1;"),
                     goals("f", TACTIC, ["goal something-else, line 4 : x"]),
                     goals("f", ANSWERS, ["goal returns, line 4 : x"]).replace("returns", "other")):
            with self.subTest(text):
                self.assertEqual(cargo_rattle.refusal_summary(text), [])

    def test_a_warning_gets_none(self):
        self.assertEqual(cargo_rattle.refusal_summary(ADD.replace("error:", "warning:")), [])

    def test_only_the_first_error_is_summed_up(self):
        unknown = message("expected `u64`, found `u32`", "    a + b").replace("\nfound 1 error\n", "")
        self.assertEqual(cargo_rattle.refusal_summary(unknown + "\n" + ADD), [])
        self.assertIn("`add`", summary(ADD.replace("found 1 error", "") + "\n" + unknown))

    def test_the_page_that_is_named_has_the_section(self):
        link = cargo_rattle.refusal_summary(ADD)[1].rsplit(" See ", 1)[1]
        self.assertTrue(link.endswith("/rattle/docs/FIRST-PROOF.md#the-summary-line"), link)
        self.assertIn("\n### The `summary:` line\n", PAGE.read_text(encoding="utf-8"))


LIB = ("from X use y\n\npub helper : \u2115\nhelper = 1\n\n"
       "pub app-returns {\U0001d4c1} : app-returns-goal {\U0001d4c1}\napp-returns known = broken\n")
OPEN = goals("app", TACTIC, ["  args : { a : \u2115; }", "goal returns, line 2 : args.a \u2261 0",
                            "  -- all that is known holds, and the goal fails, at a = 1"])


class End(unittest.TestCase):
    def test_the_open_goals_are_said_again(self):
        lines = cargo_rattle.recap_lines([ADD])
        self.assertIn("1 goal not proved", lines[0])
        self.assertIn("src/lib.rt:3  add-overflow_add-result : (args.a + args.b) < (2 ^ 32)", lines[1])

    def test_where_a_goal_fails(self):
        self.assertIn("      fails at a = 1", cargo_rattle.recap_lines([OPEN]))

    def test_a_long_list_is_cut(self):
        many = goals("f", TACTIC, ["goal returns-clause-%d, line 2 : x" % n for n in range(9)])
        lines = cargo_rattle.recap_lines([many])
        self.assertEqual(lines[-1], "  and 3 more")
        self.assertEqual(len(lines), 8)

    def test_another_error_is_not_lost_above_the_goals(self):
        other = message("`omega`: the goal does not follow", "x").replace("\nfound 1 error\n", "")
        lines = cargo_rattle.recap_lines([other + "\n" + ADD])
        self.assertEqual(lines[-1], "also: src/lib.rt:3: `omega`: the goal does not follow")

    def test_a_loop_without_an_invariant_comes_first(self):
        text = goals("f", ANSWERS, ["given loop-i : f-loop-i \u2192 Type \u03ba", "goal loop-i-init, line 4 : x"])
        lines = cargo_rattle.recap_lines([text])
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("next: src/lib.rt:4: `f` has a loop, `i`"), lines[0])

    def test_no_goal_no_list(self):
        self.assertEqual(cargo_rattle.recap_lines([message("`x` is not in scope", "x")]), [])

    def test_a_name_that_answers_no_goal(self):
        open_ = [("app", {"name": "returns"}, "src/lib.rt")]
        said = cargo_rattle.misnamed_answers(open_, LIB.replace("pub app-returns ", "pub app-return "))
        self.assertEqual(len(said), 1)
        self.assertIn("`app-return` has the type `app-returns-goal`", said[0])
        self.assertEqual(cargo_rattle.misnamed_answers(open_, LIB), [])

    def test_the_broken_answer_alone_is_left_out(self):
        text, name, goal = cargo_rattle.without_answer(LIB, 7)
        self.assertEqual((name, goal), ("app-returns", "app-returns"))
        self.assertIn("helper = 1", text)
        self.assertNotIn("broken", text)
        self.assertNotIn("app-returns", text)
        self.assertEqual(len(text.split("\n")), len(LIB.split("\n")))

    def test_a_helper_lemma_is_not_left_out(self):
        self.assertIsNone(cargo_rattle.without_answer(LIB, 4))

    def test_the_imports_that_a_file_lacks(self):
        said = [message("`ltb` is not in scope", "x"), message("`Bool` is not in scope", "x"),
                message("`mine` is not in scope", "x")]
        text = "\n".join(said).replace("src/lib.rt", "specs/Lib.antt")
        lines = cargo_rattle.import_hints([text])
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].endswith("specs/Lib.antt, above its definitions: "
                                          "from RattleGenerated.Prelude use Bool, ltb"), lines[0])
        self.assertEqual(cargo_rattle.import_hints([message("`ltb` is not in scope", "x")]), [])

    def test_a_missing_measure(self):
        line, = cargo_rattle.import_hints([message("missing field(s) of `f-given`: loop-i-measure", "x")])
        self.assertIn("`loop-i-measure = ", line)
        self.assertIn("gets smaller", line)


def rattle_error(said, file="src/main.rt", more=()):
    return ("error: %s\n --> %s:6:3\n  |\n6 | x\n  | ^\n" % (said, file) + "".join("    %s\n" % m for m in more)
            + "\nfound 1 error\n")


class Habits(unittest.TestCase):
    """A `help:` for each mistake of a first day that only the compiler's words name."""

    def said(self, *args, **kw):
        return "\n".join(cargo_rattle.habit_hints([rattle_error(*args, **kw)]))

    def test_a_rust_operator(self):
        self.assertIn("Rust's `&&` is `\u00d7`", self.said("`&&` is not in scope; an equation is a path type"))

    def test_an_index_and_a_missing_space(self):
        self.assertIn("get_elem?", self.said("record `R` has no field `now[i]`"))
        self.assertIn("space", self.said("record `R` has no field `a\u2261b` (an operator that touches a label is "
                                         "read as a part of it)"))

    def test_a_long_message_about_a_wrong_name(self):
        meant = "has no field `swaps` (did you mean `swap`?)"
        self.assertIn("did you mean `swap`", self.said("record `%s`" % ("x" * 300), more=[meant]))
        self.assertEqual(self.said("record `R` " + meant), "")

    def test_an_import_for_a_clause(self):
        where = "import it by `from native.List use get_elem?`, which source puts in `ghost { .. };`"
        self.assertEqual(self.said("`get_elem?` is not in scope", more=[where]),
                         "help: add `ghost { from native.List use get_elem? };` near the top of src/main.rt")
        self.assertEqual(self.said("`x` is not in scope", file="proofs/Lib.antt", more=[where]), "")

    def test_what_lacks_pub(self):
        self.assertIn("write `pub` before `sorted-push : ..`",
                      self.said("`default_tactic` is `pub` and its member `sorted-push` is not: whoever"))
        private = ("`specs.f`: module `Rattle.a.specs` has no `f` that can be named from here: it is private to x")
        self.assertIn("`f` is in specs/ but private", self.said(private))

    def test_a_pattern_and_refl(self):
        self.assertIn("`(suc i)`", self.said("a numeral cannot stand in a pattern: for a number write"))
        self.assertIn("use refl", self.said("bring in the `refl` of paths with a `use` line, from the module"))

    def test_each_is_said_once(self):
        two = rattle_error("`==` is not in scope")
        self.assertEqual(len(cargo_rattle.habit_hints([two, two])), 1)

    def test_no_advice_to_give_up_a_proof_in_a_loop(self):
        for text in ("    given loop-i : f\n", "    goal in_bounds-xs, line 5 : loop-i.i < (length xs)\n"):
            self.assertTrue(cargo_rattle._IN_A_LOOP.search(text), text)
        self.assertFalse(cargo_rattle._IN_A_LOOP.search("    goal in_bounds-xs, line 5 : 2 < (length xs)\n"))

    def test_a_struct_invariant(self):
        self.assertIn("invariant of a struct", summary(goals("f", TACTIC, ["goal invariant_of-self, line 4 : x"])))


PASTE = ["goal returns, line 3 : args.a \u2261 0", "answer each goal in proofs/, like this:",
         "  from Rattle.app.crate.needs use f-returns-goal", "  pub f-returns {\U0001d4c1} : f-returns-goal",
         "  f-returns known = grind_qf"]


class Skeleton(unittest.TestCase):
    def goals(self, *more):
        text = goals("f", TACTIC, ["  args : { a : \u2115; }"] + PASTE[:1] + list(more) + PASTE[1:])
        return cargo_rattle._open_of(cargo_rattle._error_blocks([text]))

    def test_it_holds_name_type_facts_and_the_goal(self):
        said = "\n".join(cargo_rattle.answer_skeleton(self.goals(), ""))
        for line in ("  mod proofs \u2983this_target : ThisTarget\u2984 where",
                     "  from Rattle.app.crate.needs use f-returns-goal",
                     "  -- known.args : { a : \u2115; }", "  -- to show: args.a \u2261 0",
                     "  pub f-returns {\U0001d4c1} : f-returns-goal {\U0001d4c1}", "  f-returns known = grind_qf"):
            self.assertIn(line, said.split("\n"))

    def test_no_answer_to_paste_where_no_tactic_tried(self):
        for how, count in ((TACTIC, 1), (ANSWERS, 0)):
            self.assertEqual(len(cargo_rattle._tried_goals([goals("f", how, PASTE)])), count, how)

    def test_a_file_that_has_the_header_gets_none(self):
        lib = "mod proofs \u2983this_target : ThisTarget\u2984 where\n"
        self.assertNotIn("mod proofs", "\n".join(cargo_rattle.answer_skeleton(self.goals(), lib)))

    def test_none_for_a_goal_that_fails_or_has_its_answer(self):
        failing = self.goals("  -- all that is known holds, and the goal fails, at a = 1")
        self.assertEqual(cargo_rattle.answer_skeleton(failing, ""), [])
        self.assertEqual(cargo_rattle.answer_skeleton(self.goals(), "pub f-returns : x\n"), [])


class Behind(ProveBase):
    """The goal of a proof by hand that has an error, which the compiler leaves unsaid."""

    def refused(self, second, *extra):
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {"proofs/Lib.antt": LIB})})
        self.probes = []

        def proof(cmd, cwd, env, what):
            if cmd[1] != "theorem":
                return self.exec(cmd, cwd, env, what)
            word = next(w for w in cmd if w.startswith("Lib.antt="))
            path = Path(cwd) / word.split("=", 1)[1]
            if "_goal" not in path.parts:
                said = message("`broken` is not in scope", "app-returns known = broken")
                said = said.replace("src/lib.rt:3", Path(word.split("=", 1)[1]).as_posix() + ":7")
                return 1, "", said
            self.probes.append((path.read_text(encoding="utf-8"), cmd))
            return second

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            done = self.prove(folder, "--no-unfold", *extra)
        self.assertEqual((folder / "crates/app/proofs/Lib.antt").read_text(encoding="utf-8"), LIB)
        self.assertEqual(list(folder.glob("target/**/_goal")), [])
        return done

    def test_prove_writes_no_answer_into_the_project(self):
        paste = goals("app", TACTIC, ["goal returns, line 2 : x", "answer each goal in proofs/, like this:",
                                      "  from Rattle.app.crate.needs use app-returns-goal",
                                      "  pub app-returns : app-returns-goal", "  app-returns known = grind_qf"])
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {})})

        def proof(cmd, cwd, env, what):
            return (1, "", paste) if cmd[1] == "theorem" else self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            code, out, err = self.prove(folder, "--no-unfold")
        self.assertEqual(code, 101, err)
        self.assertIn("  app-returns known = grind_qf\nerror: the proof of", err)
        self.assertFalse((folder / "crates/app/proofs").exists())

    def test_the_goal_is_said(self):
        code, out, err = self.refused((1, "", OPEN))
        self.assertEqual(code, 101, err)
        self.assertIn("goal app-returns : args.a \u2261 0", err)
        self.assertIn("args : { a : \u2115; }", err)
        self.assertIn("the compiler found that it fails at a = 1", err)
        self.assertLess(err.index("`broken` is not in scope"), err.index("goal app-returns :"))
        self.assertLess(err.index("goal app-returns :"), err.index("error: the proof of"))
        (text, command), = self.probes
        self.assertNotIn("app-returns", text)
        self.assertNotIn("Proved", out + err)

    def test_a_goal_that_the_tactic_may_close(self):
        _, out, err = self.refused((0, "", ""))
        self.assertIn("the default tactic closes `app-returns`: you can delete that answer", err)
        self.assertNotIn("Proved", out + err)

    def test_a_second_run_that_says_something_else_adds_nothing(self):
        _, _, err = self.refused((1, "", message("`helper` is not in scope", "x")))
        self.assertNotIn("has to show", err)
        self.assertIn("could not be found: delete it", err)
        self.assertNotIn("`helper`", err)

    def test_json_runs_nothing_more(self):
        code, out, err = self.refused((1, "", OPEN), "--message-format", "json")
        self.assertEqual(code, 101, err)
        self.assertEqual(self.probes, [])


class Check(Base):
    def refused(self, command, *extra):
        folder = self.work / "p"
        write(folder / "Rattle.json", '{"name": "p", "version": "0.1.0", "crates": '
                                      '{"p": {"path": ".", "deps": ["std"]}}}')
        write(folder / "src" / "lib.rt", "pub fn f() {}\n")
        said = message("expected `,` or `>`", "    where x < 10")

        def compiler(cmd, cwd):
            if cmd[1] in ("interface", "bodies", "object"):
                return 1, "", said
            return self.fake(cmd, cwd)

        with mock.patch.object(cargo_rattle, "run_compiler", compiler):
            return said, self.run_in(folder, command, "--compiler", str(self.compiler), *extra)

    def test_check_and_build_say_it_above_the_compilers_text(self):
        for command in ("check", "build"):
            with self.subTest(command):
                said, (code, out, err) = self.refused(command)
                self.assertEqual(code, 101, err)
                self.assertLess(err.index("summary: src/lib.rt:3:"), err.index("error: expected"))
                self.assertIn(said.strip(), err)  # nothing of the compiler's is left out or changed

    def test_json_has_none(self):
        _, (code, out, err) = self.refused("check", "--message-format", "json")
        self.assertIn('"reason":"error"', out)
        self.assertNotIn("summary", out + err)


class Prove(ProveBase):
    def refused(self, *extra):
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {})})

        def proof(cmd, cwd, env, what):
            if cmd[1] == "theorem":
                return 1, "", ADD
            return self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            return self.prove(folder, "--no-unfold", *extra)

    def test_prove_says_it_above_the_compilers_text(self):
        code, out, err = self.refused()
        self.assertEqual(code, 101, err)
        self.assertLess(err.index("summary: src/lib.rt:3: `add`"), err.index("error: `add` has goals"))
        for line in ADD.strip().splitlines():
            self.assertIn(line, out + err)

    def test_json_has_none(self):
        code, out, err = self.refused("--message-format", "json")
        self.assertEqual(code, 101, err)
        self.assertIn('"verdict":"refused"', out)
        self.assertNotIn("summary:", out + err)


class GhostAndElements(unittest.TestCase):
    def test_a_semicolon_inside_ghost(self):
        said = ("error: expected one import in antt's syntax, like `from M use a, b as c`\n"
                " --> src/lib.rt:3:8\n  |\n3 | ghost { from native.List use get_elem?; };\n  |        ^^^\n")
        self.assertEqual(cargo_rattle.habit_hints([said]),
                         ["help: src/lib.rt:3: inside `ghost { .. }` write the import without a `;`: "
                          "`ghost { from .. use .. };`"])
        self.assertEqual(cargo_rattle.habit_hints([said.replace("get_elem?;", "get_elem?")]), [])

    def test_get_or_in_specs_with_no_elements(self):
        goals, spec = [("push", {}, "src/lib.rt")], "head (suc n) = get_or xs 0 0"
        hint = cargo_rattle.elements_hint(goals, spec, "pub from X use auto as default_tactic")
        self.assertEqual(len(hint), 1)
        self.assertIn("(auto, elements)", hint[0])
        self.assertEqual(cargo_rattle.elements_hint(goals, spec, "(auto, elements)"), [])
        # A file that has the laws of iterators keeps them.
        hint = cargo_rattle.elements_hint(goals, spec, "pub from X use with_iterators as default_tactic")
        self.assertIn("(with_iterators, elements)", hint[0])
        self.assertEqual(cargo_rattle.elements_hint(goals, "count x = 0", ""), [])
        self.assertEqual(cargo_rattle.elements_hint([], spec, ""), [])


class ListingLaws(unittest.TestCase):
    """The answers for an open goal on what a step of an iterator found, from the compiler's words."""

    def said(self, returns):
        return ("    -- the contract of `f-closure-1-FnMut-call_mut`, from its body:\n      this-call : ThisCall\n"
                "    returns, line 9 : %s\n    -- the goals of `f`:\n" % returns)

    def lines(self, step, claim, returns="eqb args.parameter-1.now 0", facts=("iter",), proofs="", listed=""):
        facts = [{"name": n, "text": listed if n == "iter" else ""} for n in facts + (step,)]
        goal = {"name": "returns", "facts": facts,
                "text": "\u27e6%s\u27e7 where v = args.v, result = %s.result" % (claim, step)}
        return "\n".join(cargo_rattle.listing_hint([("f", goal, "")], self.said(returns), "app", proofs))

    def test_any(self):
        said = self.lines("any", "result \u2261 any (\u03bb x. eqb x 0) v.now")
        self.assertIn("f-returns known = any_passes known.any.ensures.value (items known.iter.ensures.value) grind", said)
        self.assertIn("pub f-returns {\U0001d4c1} : f-returns-goal {\U0001d4c1}", said)
        self.assertIn("from Rattle.app.crate.needs use f-returns-goal", said)
        self.assertIn("use any_passes, items", said)
        self.assertIn("mod proofs \u2983this_target : ThisTarget\u2984 where", said)

    def test_all(self):
        said = self.lines("all", "result \u2261 all (\u03bb y. eqb y 0) v.now")
        self.assertIn("= all_pass known.all.ensures.value", said)

    def test_position_with_a_captured_value(self):
        said = self.lines("position", "result \u2261 place_from 0 v.now (\u03bb x. eqb x k)",
                          "eqb args.parameter-1.now args.self.old.k.now")
        self.assertIn("= places known.position.ensures.value", said)

    def test_find(self):
        claim = "option_map (\u03bb it. it.now) result \u2261 find (\u03bb x. ltb 9 x) v.now"
        said = self.lines("find", claim, "ltb 9 args.parameter-1.now.now")
        self.assertIn("= finds (\u03bb x. ltb 9 x) known.find.ensures.value", said)
        self.assertIn("from native.Bool use ltb", said)

    def test_count(self):
        claim = "result \u2261 foldl (\u03bb total x. total + cond (eqb x 0) 1 0) 0 v.now"
        said = self.lines("count", claim, facts=("iter", "filter"))
        self.assertIn("(counts_kept (\u03bb x. eqb x 0) known.count.ensures.value known.filter.ensures.value", said)
        self.assertIn("grind).0", said)

    def test_the_items_of_a_vec(self):
        said = self.lines("any", "result \u2261 any (\u03bb x. eqb x 0) v.now", facts=("deref", "iter"))
        self.assertIn("grind only (any_passes {test = \u03bb x. eqb x 0} ", said)
        self.assertIn("known.deref.ensures.value)", said)

    def test_a_claim_on_a_list_that_is_written_out(self):
        listed = "\u27e6result \u2261 self.now\u27e7 where self = { now = 1 \u2237 (2 \u2237 []); }, result = iter.result"
        said = self.lines("any", "result \u2261 true", "eqb args.parameter-1.now 2", listed=listed)
        self.assertIn("any_passes {test = \u03bb x. eqb x 2}", said)
        self.assertEqual(self.lines("any", "result \u2261 true", "eqb args.parameter-1.now 3", listed=listed), "")
        self.assertEqual(self.lines("any", "result \u2261 true", "eqb args.parameter-1.now 2"), "")

    def test_no_line_where_the_claim_is_about_another_test(self):
        self.assertEqual(self.lines("any", "result \u2261 any (\u03bb x. eqb x 1) v.now"), "")
        self.assertEqual(self.lines("count", "result \u2261 0", facts=("iter", "filter")), "")

    def test_the_lines_at_the_top_are_said_once(self):
        claim = "result \u2261 any (\u03bb x. eqb x 0) v.now"
        header = "mod proofs \u2983this_target : ThisTarget\u2984 where\n"
        self.assertNotIn("mod proofs", self.lines("any", claim, proofs=header))
        self.assertEqual(self.lines("any", claim, proofs="mod proofs {\U0001d4c1} where\n"), "")
        self.assertEqual(self.lines("any", claim, proofs=header + "f-returns known = grind"), "")


class NewcomerHints(unittest.TestCase):
    def test_a_negative_number_in_a_clause(self):
        said = "error: `-50` is not in scope\n --> src/lib.rt:5:16\n  |\n5 | requires { -50 \u2264\u2124 n }\n  | ^^^\n"
        self.assertIn("(pos 0 -\u2124 pos 50)", cargo_rattle.habit_hints([said])[0])
        self.assertIn("(pos 0 -\u2124 pos 50)", cargo_rattle.habit_hints([said.replace("-50` is", "negsuc` is")])[0])
        self.assertEqual(cargo_rattle.habit_hints([said.replace("`-50`", "`fifty`")]), [])

    def test_get_or_in_an_import_block_only(self):
        goals = [("f", {}, "src/lib.rt")]
        block = "from native.List use\n    elements, get_or,\n    set\nfrom X use get_or\n"
        self.assertEqual(cargo_rattle.elements_hint(goals, block + "one = 1\n", ""), [])
        self.assertEqual(len(cargo_rattle.elements_hint(goals, block + "one = get_or [] 0 1\n", "")), 1)

    def test_a_loop_with_no_invariant(self):
        said = ("error: `f` has goals that its tactic doesn't prove\n --> src/lib.rt:2:1\n  |\n2 | fn f() {}\n  | ^\n"
                "    given loop-i : f-loop-i \u2192 Type\n    given loop-i-measure : f-loop-i \u2192 \u2115\n"
                "      -- each loop's invariant is \u22a4 until Invariants.antt gives these\n")
        hint = cargo_rattle.no_invariant_hint([said], True)
        self.assertEqual(len(hint), 1)
        self.assertIn("(`i`)", hint[0])
        self.assertIn("--fill", hint[0])
        self.assertNotIn("--fill", cargo_rattle.no_invariant_hint([said], False)[0])
        self.assertEqual(cargo_rattle.no_invariant_hint([said.replace("\u22a4 until", "given, not")], True), [])

    def test_the_length_of_a_piece(self):
        goals = [("f", {"name": "in_bounds-w-2"}, "src/lib.rt")]
        source = "for w in xs.windows(2) {"
        self.assertIn("loop-w = \u03bb now. now.w-iterator.size \u2261 2;", cargo_rattle.pieces_hint(goals, source, "")[0])
        chunks = cargo_rattle.pieces_hint(goals, "for w in xs.chunks_exact(3) {", "")[0]
        self.assertIn("length now.w-iterator.chunks.rest % 3 \u2261 0", chunks)
        self.assertEqual(cargo_rattle.pieces_hint(goals, source, "now.w-iterator.size"), [])
        self.assertEqual(cargo_rattle.pieces_hint([("f", {"name": "returns"}, "")], source, ""), [])

    def test_a_piece_of_chunks_may_be_short(self):
        goals = [("f", {"name": "in_bounds-w"}, "src/lib.rt")]

        def said(signature, body="", read="w[2]"):
            source = "fn f(%s {\n%s\n    for w in xs.chunks(3) { let a = %s; }\n}\n" % (signature, body, read)
            return cargo_rattle.pieces_hint(goals, source, "")[0]

        whole = "(now.w-iterator.size \u2261 3) \u00d7 (length now.w-iterator.rest % 3 \u2261 0)"
        self.assertIn(whole, said("xs: &[u8]) requires { length xs.now % 3 \u2261 0 }"))
        self.assertIn(whole, said(")", "let xs = [0u8; 9];"))
        self.assertIn("\u25cc\u2261\u25cc", said(")", "let xs = [0u8; 9];"))
        for short in (said("xs: &[u8])"), said(")", "let xs = [0u8; 8];"),
                      said("xs: &[u8]) requires { length xs.now % 2 \u2261 0 }")):
            self.assertIn("chunks_exact(3)", short)
            self.assertNotIn("A proposal", short)
        first = said("xs: &[u8])", read="w[0]")
        self.assertIn("loop-w = \u03bb now. now.w-iterator.size \u2261 3;", first)

    def _iterator(self, signature, body, goal="returns", total=False):
        source = "fn f(%s {\n%s\n}\n" % (signature, body)
        # As the compiler asks: a measure of the `while` and an end of the `for`, in a `#[total]` function alone.
        return cargo_rattle.iterator_hints([("f", {"name": goal}, "src/lib.rt")], source, "",
                                           [("f", ["rest"])] if total else [], ["f"] if total else [])

    def test_two_lists_walked_with_zip(self):
        signature = ("a: &[u8], b: &[u8]) -> Vec<u8> requires { length a.now \u2261 length b.now } "
                     "ensures { length result \u2261 length a.now }")
        body = "let mut out = Vec::new(); for (&x, &y) in a.iter().zip(b) { out.push(x + y); } out"
        self.assertIn("(length now.x-iterator.left \u2261 length now.x-iterator.right);",
                      self._iterator(signature, body)[0])
        self.assertEqual(self._iterator(signature.replace("requires { length a.now \u2261 length b.now } ", ""), body), [])
        self.assertEqual(self._iterator(signature, body.replace("out.push(x + y);", "out.push(x); out.push(y);")), [])
        self.assertEqual(self._iterator(signature, body.replace("out.push(x + y);", "if x == 0 { break; } out.push(y);")),
                         [])

    def test_a_search_from_the_end(self):
        signature = "xs: &[u8]) -> bool"
        body = "for i in (0..xs.len()).rev() { if xs[i] == 0 { return true; } } false"
        self.assertIn("(now.i-iterator.end \u2264 length now.xs.now);",
                      self._iterator(signature, body, "in_bounds-xs")[0])
        self.assertEqual(self._iterator(signature, body), [])
        self.assertEqual(self._iterator("xs: &mut [u8]) -> bool", body, "in_bounds-xs"), [])
        source = ("fn f(xs: &[u8]) -> Vec<u8> ensures { length result \u2261 length xs.now } {\n"
                  "    let mut out = Vec::new(); for &x in xs.iter().rev() { out.push(x); } out\n}\n")
        shape = cargo_rattle._shape_clause(source.split("{\n")[0], "&x in xs.iter().rev()", " out.push(x); ",
                                           "let mut out = Vec::new(); ")
        self.assertEqual(shape[1], "length now.out + length now.x-iterator \u2261 length now.xs.now")

    def test_one_text_to_paste_for_each_loop(self):
        """Two functions propose records for loops: one for the forms of an iterator, one for a `for` over a slice or
        its places. No loop may get a text from each."""
        for header, read, texts in (("x in items.iter()", "*x", 1), ("&x in items", "x", 1),
                                    ("i in 0..items.len()", "items[i]", 1),
                                    ("i in (0..items.len()).rev()", "items[i]", 1),
                                    ("x in items.iter().rev()", "*x", 0),
                                    ("(i, x) in items.iter().enumerate()", "*x", 0),
                                    ("i in (0..items.len()).step_by(2)", "items[i]", 0),
                                    ("(x, y) in items.iter().zip(other.iter())", "*x", 0)):
            name = re.match(r"\W*(\w+)", header).group(1)
            source = ("fn f(items: &[u8], other: &[u8]) -> usize {\n    let mut n: usize = 0;\n"
                      "    for %s {\n        if %s == 0 { n += 1; }\n    }\n    n\n}\n" % (header, read))
            goals = [("f", {"name": goal, "text": ""}, "src/lib.rt")
                     for goal in ("overflow_add-n", "in_bounds-items", "loop-%s-init" % name)]
            said = (cargo_rattle.iterator_hints(goals, source, "")
                    + cargo_rattle.loop_kind_hints(goals, source, "", [("f", [name])], [], "app", ""))
            with self.subTest(header):
                blocks = "\n".join(said).split("help: ")[1:]
                self.assertEqual(sum("\u03bb now" in x for x in blocks), texts, said)

    def test_pieces_taken_off_with_split_at(self):
        signature = "bytes: &[u8]) -> usize"
        body = ("let mut rest = bytes; let mut count = 0; "
                "while rest.len() >= 4 { let (_b, after) = rest.split_at(4); rest = after; count += 1; } count")
        said = self._iterator(signature, body, "loop-rest-init", total=True)[0]
        self.assertIn("loop-rest = \u03bb now. now.count + length now.rest.now \u2264 length now.bytes.now;", said)
        self.assertIn("loop-rest-measure = \u03bb now. length now.rest;", said)
        plain = self._iterator(signature, body, "loop-rest-init")[0]
        self.assertIn("loop-rest = \u03bb now. now.count + length now.rest.now \u2264 length now.bytes.now;", plain)
        self.assertNotIn("measure", plain)
        self.assertEqual(self._iterator(signature, body.replace("split_at(4)", "split_at(8)")), [])
        self.assertEqual(self._iterator(signature, body.replace("count += 1;", "count += 1; count += 1;")), [])
        self.assertEqual(self._iterator(signature, body.replace("rest = after;", "if a { rest = after; }")), [])

    def test_what_the_default_tactic_does_not_follow(self):
        body = "let mut at = None; for (i, &x) in xs.iter().enumerate() { if x == 0 { at = Some(i); } } at"
        self.assertIn("for i in 0..xs.len()", self._iterator("xs: &[u8]) -> Option<usize>", body)[0])
        self.assertEqual(self._iterator("xs: &[u8])", body.replace("Some(i)", "Some(x)")), [])
        body = "for i in (0..xs.len()).step_by(2) { let a = xs[i]; }"
        said = self._iterator("xs: &[u8])", body, "in_bounds-xs", total=True)[0]
        self.assertIn("loop-i-measure = \u03bb now. length now.xs - now.i;", said)
        plain = self._iterator("xs: &[u8])", body, "in_bounds-xs")[0]
        self.assertTrue(plain.endswith("i = i.saturating_add(2); }`"), plain)
        self.assertEqual(self._iterator("xs: &[u8])", body), [])

    def test_where_the_compiler_asks_for_an_end(self):
        head = "error: `f` has goals that its tactic doesn't prove\n --> src/lib.rt:2:1\n  |\n2 | fn f() {}\n  | ^\n"
        fact = "      loop-i : { i-iterator : X; is-finite : (at_most loop-i.i-iterator) < endless; }\n"
        self.assertEqual(cargo_rattle.finite_loops([head + fact]), ["f"])
        self.assertEqual(cargo_rattle.finite_loops([head + "      loop-i : { i-iterator : X; }\n"]), [])

    def test_perm_the_other_way_round(self):
        goals = [("f", {"text": "Perm v.new v.old"}, "src/lib.rt")]
        self.assertIn("`Perm v.old v.new`", cargo_rattle.perm_hint(goals, "v.sort();")[0])
        self.assertEqual(cargo_rattle.perm_hint(goals, "v.swap(0, 1);"), [])
        self.assertEqual(cargo_rattle.perm_hint([("f", {"text": "Perm v.old v.new"}, "")], "v.sort();"), [])

    def test_a_type_of_the_program_that_the_invariant_names(self):
        said = "error: `User` is not in scope\n --> proofs/Invariants.antt:14:49\n  |\n14 | x\n   | ^\n"
        self.assertEqual(cargo_rattle.type_import_hints([said], "pub struct User {}", "app"),
                         ["help: a type of your program is imported by name. Add near the top of "
                          "proofs/Invariants.antt: from Rattle.app.types use User"])
        self.assertEqual(cargo_rattle.type_import_hints([said], "struct Item;", "app"), [])


# Public issue #1076: the loop of `count_until` got one more condition, and the proof by hand did not follow.
BY_HAND = """from RattleGenerated.Prelude use inl, inr

pub ruleset default_tactic = (auto)

pub count_until-returns-clause-stopped {\U0001d4c1} : count_until-returns-clause-stopped-goal {\U0001d4c1}
count_until-returns-clause-stopped known =
  elim known.not-then-i-len.branch [
    inl way \u21a6 inl (omega (known.loop-i.invariant, way.if-i-len.is, known.len.ensures.value))
  | inr way \u21a6 inr (grind (way.element-xs.is, way.if-xs-stop.is)) ]
"""
BROKEN = ("error: `.element-xs` projects from a record, but this has type `Either`\n --> proofs/Lib.antt:9:27\n"
          "  |\n9 |   | inr way\n  |             ^\n\nfound 1 error\n")
NOT_STOPPED = "\u27e6(result \u2261 length xs.now) \u228e (item_at xs.now result \u2261 Some stop)\u27e7"
STILL_OPEN = goals("count_until", TACTIC, [
    "  len : { result : \u2115; }",
    "  not-then-i-len : { branch :",
    "  | inl way",
    "    if-i-len : { is : len.result \u2264 loop-i.i; }",
    "  | inr way",
    "    if-xs-ne0 : { is : element-xs.value \u2261 0; }",
    "  }",
    "goal returns-clause-stopped, line 13 : " + NOT_STOPPED,
    "  -- all that is known holds, and the goal fails, at xs.now = [0], stop = 1"])


class HiddenGoal(unittest.TestCase):
    """What `prove` says after the error of a broken proof by hand, with the compiler stood in for."""

    def said(self, status, probe, raises=None):
        with tempfile.TemporaryDirectory() as top:
            top = Path(top)
            lib = write(top / "proofs/Lib.antt", BY_HAND) or top / "proofs/Lib.antt"
            tool = mock.Mock()
            tool.items = {"stale": {"crate": mock.Mock(folder=top), "pc": mock.Mock(folder=top / "target")}}
            tool.current_crate, tool.older_compiler = "stale", False
            tool.project.folder, tool.compiler.exe = top, "rattle"
            tool.groups.return_value = ([], [], [lib])
            tool.antt_words.return_value = ("--antt", "old-word")
            tool.shown.side_effect = tool.path.side_effect = str
            argv = ["theorem", "--antt", "old-word", "--output", "x", "--then-typing"]
            ran = mock.Mock(return_value=(status, probe, ""), side_effect=raises)
            with mock.patch.object(cargo_rattle, "_prove_exec", ran):
                lines = cargo_rattle.Prove.hidden_goals(tool, argv, top, "step", ["", BROKEN])
            if not raises:  # a library is refused without the flag, before it looks at a goal
                self.assertIn("--then-typing", ran.call_args[0][0])
            return "\n".join(lines)

    def test_the_goal_that_is_now_false(self):
        said = self.said(1, STILL_OPEN)
        self.assertIn("goal count_until-returns-clause-stopped : " + NOT_STOPPED, said)
        self.assertIn("fails at xs.now = [0], stop = 1", said)
        self.assertIn("no answer can prove it", said)
        self.assertIn("\n    | inl way\n", said)
        self.assertIn("\n    }", said)

    def test_a_goal_that_may_still_hold(self):
        said = self.said(1, STILL_OPEN.split("      -- all that")[0] + "\nfound 1 error\n")
        self.assertIn("mend `count_until-returns-clause-stopped` with these facts", said)
        self.assertNotIn("fails at", said)

    def test_the_answer_can_go(self):
        self.assertIn("you can delete that answer", self.said(0, ""))

    def test_a_step_that_was_refused_says_nothing_of_the_goal(self):
        refused = "error: a library's theorem isn't proved until its statics are typed\n"
        for said in (self.said(1, refused), self.said(1, refused + STILL_OPEN.replace("returns-clause", "other")),
                     self.said(1, "", raises=OSError("no compiler"))):
            self.assertIn("could not be found: delete it", said)
            self.assertNotIn("closes", said)


def refused_line(said, line, file="src/lib.rt"):
    return "error: %s\n --> %s:3:9\n  |\n3 |     %s\n  |     ^\n\nfound 1 error\n" % (said, file, line)


class RustInAClause(unittest.TestCase):
    """The line to try in place of a clause that a Rust programmer wrote first."""

    def tried(self, line, *said, **where):
        lines = cargo_rattle.clause_hints([refused_line(message, line, **where) for message in said])
        found = [re.match(r"help: src/lib\.rt:3: try `(.*)` in place of that line$", x) for x in lines]
        self.assertTrue(all(found), lines)
        return [m.group(1) for m in found]

    def test_signs(self):
        self.assertEqual(self.tried("ensures { lo <= result && result != hi }", "`<=` is not in scope"),
                         ["ensures { lo \u2264 result \u00d7 result \u2262 hi }"])
        self.assertEqual(self.tried("ensures { (a && b) == true }", "`==` is not in scope"),
                         ["ensures { (a && b) \u2261 true }"])
        self.assertEqual(self.tried("ensures { result == 28 || result == 29 }",
                                    "non-associative operators of one level side by side; parenthesize"),
                         ["ensures { result \u2261 28 \u228e result \u2261 29 }"])

    def test_signed_numbers(self):
        said = "expected type `\u2115`, but this has type `\u2124`"
        self.assertEqual(self.tried("ensures { lo \u2264 result && result < hi }", said),
                         ["ensures { lo \u2264\u2124 result \u00d7 result <\u2124 hi }"])
        self.assertEqual(self.tried("ensures { length xs.now \u2264 result }", said), [])

    def test_a_match(self):
        self.assertEqual(self.tried("ensures { match result { Ok(d) => d < 10, Err(e) => e == c } }",
                                    "expected a brace group to be an implicit argument by name"),
                         ["ensures { elim result [ Ok d \u21a6 d < 10 | Err e \u21a6 e \u2261 c ] }"])
        self.assertEqual(self.tried("ensures { match result { Some(Point { x }) => true, _ => false } }",
                                    "expected a brace group to be an implicit argument by name"), [])

    def test_a_field_behind_a_mutable_reference(self):
        said = "record `RattleOwnership.References.MutValue` has no field `value`"
        for word, when in (("requires", "old"), ("ensures", "new")):
            self.assertEqual(self.tried("%s { self.value \u2264 self.max && self.old.value == 0 }" % word, said),
                             ["%s { self.%s.value \u2264 self.%s.max && self.old.value == 0 }" % (word, when, when)])

    def test_a_variant(self):
        self.assertEqual(self.tried("ensures { s \u2261 State::Done \u2192 r \u2264 u8::MAX }",
                                    "`State::Done` is not in scope"),
                         ["ensures { s \u2261 types.Done \u2192 r \u2264 u8::MAX }"])

    def test_a_method_call_gets_a_sentence(self):
        said = "expected an expression, found `)`"
        lines = cargo_rattle.clause_hints([refused_line(said, "ensures { s \u2261 s.chars().rev() }")])
        self.assertIn("cannot call a Rust method", "".join(lines))

    def test_silent_on_what_only_looks_alike(self):
        for line, said, where in (
                ("if a <= b && c == d {", "`<=` is not in scope", {}),
                ("ensures_all(a <= b)", "`<=` is not in scope", {}),
                ("ensures { a <= b }", "`<=` is not in scope", {"file": "specs/Lib.antt"}),
                ("ensures { (a && b) \u2261 true }", "`x` is not in scope", {}),
                ("ensures { result == 1 }", "`x` is not in scope", {}),
                ("ensures { s \u2261 State::Done }", "`x` is not in scope", {})):
            with self.subTest(line):
                self.assertEqual(cargo_rattle.clause_hints([refused_line(said, line, **where)]), [])

    def of(self, source, at, said):
        lines = source.split("\n")
        text = "error: %s\n --> src/lib.rt:%d:9\n  |\n%d | %s\n  |     ^\n\nfound 1 error\n" % (said, at, at, lines[at - 1])
        return cargo_rattle.clause_hints([text], lambda path: lines)

    def test_a_pair_in_a_match(self):
        self.assertEqual(self.tried("ensures { match result { Some((i, j)) => i < j, None => true } }",
                                    "expected a brace group to be an implicit argument by name"),
                         ["ensures { elim result [ Some (i, j) ↦ i < j | None ↦ ⊤ ] }"])

    def test_len_as_length(self):
        said = "expected an expression, found `)` (note: the element of `Unit` is `tt`)"
        source = "fn f(s: &[u8], v: Vec<u8>) -> Vec<u8>\n    ensures { result.len() <= s.len() && v.len() == 0 }\n{\n}\n"
        self.assertEqual(self.of(source, 2, said),
                         ["help: src/lib.rt:2: try `ensures { length result ≤ length s.now × length v ≡ 0 }` in place of that line"])
        source = "fn f(s: &mut Vec<u8>)\n    requires { s.len() < 9 }\n{\n}\n"
        self.assertIn("length s.old < 9", self.of(source, 2, said)[0])

    def test_an_index_that_is_compared(self):
        source = "fn f(s: &[u32]) -> usize\n    ensures { s[result] == 0 }\n{\n}\n"
        said = self.of(source, 2, "`==` is not in scope")
        self.assertIn("try `ensures { get_elem? s.now result ≡ Some 0 }`", said[1])
        self.assertIn("ghost { from native.List use get_elem? };", said[0])
        self.assertEqual(len(self.of("ghost { from native.List use get_elem? };\n" + source, 3, "`==` is not in scope")), 1)

    def test_no_line_that_still_indexes(self):
        source = "fn f(s: &[u32]) -> usize\n    ensures { s[result] <= 9 }\n{\n}\n"
        self.assertEqual(self.of(source, 2, "`<=` is not in scope"), [])

    def test_a_field_behind_a_shared_reference(self):
        said = "record `RattleOwnership.References.RefValue` has no field `lo` — the fields that can be named here are `now`"
        self.assertEqual(self.tried("requires { self.lo ≤ self.hi }", said), ["requires { self.now.lo ≤ self.now.hi }"])

    def test_both_and_and_or(self):
        # `\u00d7` binds tighter than `\u228e`, as `&&` than `||`, so no parentheses are needed
        self.assertEqual(self.tried("ensures { a <= b && b <= c || c == 0 }", "`<=` is not in scope"),
                         ["ensures { a \u2264 b \u00d7 b \u2264 c \u228e c \u2261 0 }"])

    def over(self, source, at, *said):
        """What is said when the compiler refuses line AT of SOURCE."""
        lines = source.split("\n")
        texts = [("error: %s\n --> src/lib.rt:%d:9\n  |\n%d | %s\n  |     ^\n\nfound 1 error\n" % (m, at, at, lines[at - 1]))
                 for m in said]
        return cargo_rattle.clause_hints(texts, lambda path: lines if path == "src/lib.rt" else None)

    LONG = """pub fn f(a: u8, b: u8, c: u8) -> u8
    ensures within {
        a <= result &&
        result <= b  // a <= b
        || c == 0
    }
{
    a
}
"""

    def test_a_clause_over_several_lines(self):
        self.assertEqual(self.over(self.LONG, 3, "`<=` is not in scope"),
                         ["help: src/lib.rt:3: try `a \u2264 result \u00d7` in place of that line",
                          "help: src/lib.rt:4: try `result \u2264 b  -- a \u2264 b` in place of that line",
                          "help: src/lib.rt:5: try `\u228e c \u2261 0` in place of that line"])

    def test_a_comment_after_the_clause_stays(self):
        self.assertEqual(self.tried("ensures { a <= b }  // between", "`<=` is not in scope"),
                         ["ensures { a \u2264 b }  // between"])

    def test_no_clause_around_the_line(self):
        # the line after the clause has closed, and the code of a body, are not of the clause
        source = "fn f(a: u8, b: u8)\n    requires { a <= b }\n{\n    if a <= b {\n    }\n}\n"
        self.assertEqual(self.over(source, 4, "`<=` is not in scope"), [])

    def test_a_match_over_several_lines_stays(self):
        source = "fn f(r: u8)\n    ensures { match r {\n        Ok(d) => true,\n        _ => false,\n    } }\n{\n}\n"
        self.assertEqual(self.over(source, 3, "expected a brace group to be an implicit argument by name"), [])

    def test_a_term_applied_is_no_method_call(self):
        self.assertEqual(self.tried("ensures { s.now (i + 1) \u2261 0 }", "expected an expression, found `)`"), [])


class EuclidAndEntry(unittest.TestCase):
    GCD = """pub fn gcd(x: u64, y: u64) -> u64
    requires { x > 0 }
    ensures positive { result > 0 }
{
    let mut a = x;
    let mut b = y;
    while b != 0 {
        let t = b;
        b = a % b;
        a = t;
    }
    a
}
"""

    def test_the_guess(self):
        source = self.GCD.replace("let mut a = x;\n    let mut b = y;\n    while b != 0", "while y != 0")
        source = source.replace("let t = b;\n        b = a % b;\n        a = t;", "let t = y;\n        y = x % y;\n        x = t;")
        for loop in (source, source.replace("let t = y;\n        y = x % y;\n        x = t;", "(x, y) = (y, x % y);")):
            said = cargo_rattle._euclid_clause("fn gcd(x: u64, y: u64) requires { x > 0 }", "y != 0",
                                               loop.split("while y != 0 {")[1].split("\n    }")[0], "")
            self.assertEqual(said, "0 < now.x + now.y")

    def test_the_hint_names_the_guess(self):
        source = self.GCD.replace("x: u64, y: u64", "mut x: u64, mut y: u64").replace(
            "    let mut a = x;\n    let mut b = y;\n", "").replace("b != 0", "y != 0").replace(
            "let t = b;", "let t = y;").replace("b = a % b;", "y = x % y;").replace("a = t;", "x = t;")
        said = cargo_rattle.loop_kind_hints([("gcd", {"name": "returns-clause-positive", "text": "0 < loop-y.x"},
                                              "src/lib.rt")], source, "", [("gcd", ["loop-y"])])
        self.assertIn("loop-y = \u03bb now. 0 < now.x + now.y;", "\n".join(said))

    def test_silent_where_it_need_not_hold(self):
        signature = "fn gcd(x: u64, y: u64) requires { x > 0 }"
        body = "let t = y; y = x % y; x = t;"
        for case in ((signature, "y != 1", body, ""),
                     (signature, "y != 0", "let t = y; y = x % y; x = y;", ""),
                     (signature, "y != 0", "let t = y; y = x / y; x = t;", ""),
                     (signature.replace("x > 0", "x > y"), "y != 0", body, ""),
                     (signature.replace("u64", "i64"), "y != 0", body, ""),
                     (signature, "y != 0", body, "x = 0;")):
            with self.subTest(case):
                self.assertIsNone(cargo_rattle._euclid_clause(*case))

    MAP = """fn tally(words: &[u32]) -> HashMap<u32, u32> {
    let mut counts = HashMap::new();
    for &w in words {
        *counts.entry(w).or_insert(0) += 1;
    }
    counts
}
"""
    OPEN = [("tally", {"name": "returns", "text": "lookup result.now (eqb k) \u2261 n"}, "src/lib.rt")]

    def test_the_rule_set_for_an_entry(self):
        said = cargo_rattle.entry_hint(self.OPEN, self.MAP, "")
        self.assertIn("A guess, to check with `prove`", said[0])
        self.assertEqual(cargo_rattle.entry_hint(self.OPEN, self.MAP, "use with_maps as default_tactic"), [])
        self.assertEqual(cargo_rattle.entry_hint(self.OPEN, self.MAP.replace("entry", "insert"), ""), [])
        self.assertEqual(cargo_rattle.entry_hint([("tally", {"name": "returns", "text": "n \u2264 1"}, "src/lib.rt")],
                                                 self.MAP, ""), [])


class WrittenOut(unittest.TestCase):
    """A function that is one `all`, `any` or `retain`: the loop that says the same. `prove` accepted the proposal for
    each loop when it was pasted."""

    ALL = "pub fn all_small(items: &[u32], limit: u32) -> bool\n{\n    items.iter().all(|&item| item < limit)\n}\n"
    KEEP = ("pub fn without(items: &[u32], unwanted: u32) -> Vec<u32>\n{\n    let mut out = items.to_vec();\n"
            "    out.retain(|&item| item != unwanted);\n    out\n}\n")

    def said(self, function, source):
        return cargo_rattle.written_out_hints([(function, {"name": "returns", "text": "x"}, "src/lib.rt")], source)

    def test_all_and_any(self):
        said = self.said("all_small", self.ALL)
        self.assertIn("`all` gives in `all_small`", said[0])
        self.assertEqual(said[1:], ["    for &item in items {", "        if item >= limit {", "            return false;",
                                    "        }", "    }", "    true"])
        said = self.said("all_small", self.ALL.replace(".all(", ".any("))
        self.assertEqual(said[1:], ["    for &item in items {", "        if item < limit {", "            return true;",
                                    "        }", "    }", "    false"])

    def test_the_loop_is_offered_for_integers_only(self):
        # With a NaN in the list, `all(|&x| x < limit)` is false and the loop `if x >= limit { return false; }` true:
        # both comparisons are false. A type parameter `T: PartialOrd` may be an `f64`, or a type of its own order.
        sources = (("all_small", self.ALL), ("all_small", self.ALL.replace(".all(", ".any(")), ("without", self.KEEP))
        for element, generics in (("f32", ""), ("f64", ""), ("T", "<T: PartialOrd + Copy>"), ("Score", ""), ("char", "")):
            for function, source in sources:
                changed = source.replace("u32", element).replace(function + "(", function + generics + "(")
                with self.subTest(element=element, function=function):
                    self.assertEqual(self.said(function, changed), [])
        self.assertTrue(self.said("all_small", self.ALL.replace("u32", "i64")))

    def test_retain(self):
        said = self.said("without", self.KEEP)
        self.assertIn("`retain` gives in `without`", said[0])
        self.assertEqual(said[1:], ["    let mut out = Vec::new();", "    for &item in items {",
                                    "        if item != unwanted {", "            out.push(item);", "        }", "    }",
                                    "    out"])

    def test_silent_where_the_loop_would_not_be_the_same(self):
        for function, source in (("all_small", self.ALL), ("without", self.KEEP)):
            for old, new in (("items: &[u32]", "items: Vec<u32>"), ("|&item| item", "|&item| other"),
                             ("\n}\n", "\n    ;\n}\n"), ("{\n    ", "{\n    let k = 1;\n    ")):
                with self.subTest(function=function, new=new):
                    changed = source.replace(old, new, 1)
                    self.assertNotEqual(changed, source)
                    self.assertEqual(self.said(function, changed), [])


class WrittenOutInProve(ProveBase):
    def test_prove_says_it_for_a_closure(self):
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {"src/lib.rt": WrittenOut.ALL})})
        said = goals("all_small", TACTIC, ["  all : { result : Bool; }", "goal returns, line 2 : \u27e6result \u2261 true\u27e7"])

        def proof(cmd, cwd, env, what):
            return (1, "", said) if cmd[1] == "theorem" else self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            done = self.prove(folder, "--no-unfold")
        self.assertIn("the library says little of what `all` gives", str(done))


class EqualityHint(ProveBase):
    """A goal that an `==` on a list or a string leaves: the lines for proofs/Lib.antt."""

    FACT = ("eq : { result : Bool; ensures : { value : \u27e6result \u2261 eq self.now other.now\u27e7 where "
            "self = { now = args.a.now; }, result = eq.result; }; }")
    GOAL = "goal returns, line 2 : \u27e6result \u2261 true \u2192 a.now \u2261 b.now\u27e7 where result = eq.result"
    SOURCE = "fn same(a: &String, b: &String) -> bool { a == b }"

    def said(self, source, proofs, goal=None, fact=None):
        found = [("same", {"text": goal or self.GOAL, "facts": [{"text": fact or self.FACT}]}, "src/lib.rt")]
        return cargo_rattle.equality_hint(found, source, proofs)

    def test_the_lines_for_the_default_tactic_that_is_there(self):
        line, = self.said(self.SOURCE, cargo_rattle.DEFAULT_TACTIC)
        self.assertIn("A guess, to check with `prove`", line)
        self.assertIn("`from Rattle.alloc.specs.Lemmas.Collecting use with_iterators`", line)
        self.assertIn("`pub ruleset default_tactic = (with_iterators, with_lists)`", line)
        line, = self.said(self.SOURCE, cargo_rattle._CORE_TACTIC)
        self.assertIn("`pub from Rattle.core.specs.Lemmas.Auto use with_lists as default_tactic`", line)
        # Rules of the file's own are kept.
        line, = self.said(self.SOURCE, "pub ruleset default_tactic = (auto, mine)")
        self.assertIn("`pub ruleset default_tactic = (yours, with_lists)`", line)
        self.assertEqual(len(self.said("fn f(a: &Vec<u32>) {}", "")), 1)
        self.assertEqual(len(self.said("fn f(a: &[u32]) {}", "")), 1)

    def test_silent_where_it_would_not_help(self):
        self.assertEqual(self.said(self.SOURCE, "pub ruleset default_tactic = (auto, with_lists)"), [])
        self.assertEqual(self.said("fn f(a: &u32, b: &u32) -> bool { a == b }", ""), [])
        self.assertEqual(self.said(self.SOURCE, "", goal="goal overflow, line 2 : (a + 1) < (2 ^ 32)"), [])
        self.assertEqual(self.said(self.SOURCE, "", fact="len : { result : Nat; }"), [])

    def test_prove_says_it(self):
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {"src/lib.rt": self.SOURCE + "\n"})})
        said = goals("same", TACTIC, ["  " + self.FACT, self.GOAL])

        def proof(cmd, cwd, env, what):
            return (1, "", said) if cmd[1] == "theorem" else self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            done = self.prove(folder, "--no-unfold")
        self.assertIn("A guess, to check with `prove`", str(done))


class PlainDerive(ProveBase):
    """`==` in `.rt` code on a type that derives `PartialEq` in a `.rs` file."""

    SAID = ("error: `P` doesn't implement `PartialEq`\n --> src/main.rt:2:21\n  |\n2 | x\n  | ^\n"
            "\nfound 1 error\n")
    DECLARED = "#[derive(Clone, PartialEq)]\n/// A point.\npub struct P { pub x: u32 }\n"

    def said(self, text, declared):
        return cargo_rattle.plain_derive_hint([text], lambda: [("shapes", "src/lib.rs", declared)])

    def test_the_way_out_is_named(self):
        line, = self.said(self.SAID, self.DECLARED)
        self.assertIn("src/lib.rs of `shapes`", line)
        self.assertIn("rename that file to `.rt`, or src/main.rt to `.rs`", line)

    def test_prove_names_the_way_out(self):
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {"src/shapes.rs": self.DECLARED})})

        def proof(cmd, cwd, env, what):
            return (1, "", self.SAID) if cmd[1] == "theorem" else self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            done = self.prove(folder, "--no-unfold")
        self.assertIn("rename that file to `.rt`", str(done))

    def test_silent_elsewhere(self):
        self.assertEqual(self.said(self.SAID, self.DECLARED.replace("PartialEq", "Debug")), [])
        self.assertEqual(self.said(self.SAID, self.DECLARED.replace("struct P ", "struct Point ")), [])
        self.assertEqual(self.said(self.SAID.replace("main.rt", "main.rs"), self.DECLARED), [])


class PlainDeriveInACheck(Base):
    def test_check_and_build_name_the_way_out(self):
        def compiler(cmd, cwd):
            return 1, "", PlainDerive.SAID

        folder = self.project()
        write(folder / "src" / "shapes.rs", PlainDerive.DECLARED)
        for command in ("check", "build"):
            with self.subTest(command), mock.patch.object(cargo_rattle, "run_compiler", compiler):
                err = self.run_in(folder, command, "--compiler", str(self.compiler))[2]
                self.assertIn("rename that file to `.rt`", err)


class PlainShapes(unittest.TestCase):
    SEARCH = """pub fn find(s: &[u32], x: u32) -> Option<usize>
    ensures found { true }
{
    let mut lo = 0;
    let mut hi = s.len();
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        if s[mid] < x {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    None
}
"""
    BEST = """pub fn smallest(s: &[u32]) -> usize
    requires { length s.now > 0 }
{
    let mut best = 0;
    for i in 1..s.len() {
        if s[i] < s[best] {
            best = i;
        }
    }
    best
}
"""
    FILTER = """pub fn small(s: &[u32], limit: u32) -> Vec<u32>
    ensures { length result ≤ length s.now }
{
    let mut out = Vec::new();
    for &x in s {
        if x < limit {
            out.push(x);
        }
    }
    out
}
"""
    BACK = """pub fn reversed(s: &[u8]) -> Vec<u8>
    ensures { length result ≡ length s.now }
{
    let mut out = Vec::new();
    for i in (0..s.len()).rev() {
        out.push(s[i]);
    }
    out
}
"""
    ROOT = """pub fn isqrt(n: u32) -> u32
    ensures { result * result ≤ n }
{
    let mut r = 0;
    while (r + 1) <= n / (r + 1) {
        r += 1;
    }
    r
}
"""

    def guessed(self, source):
        return [guess[1] for loops in cargo_rattle.shape_guesses(source).values() for guess in loops]

    def test_an_upper_end_that_only_comes_down(self):
        self.assertEqual(self.guessed(self.SEARCH), ["now.hi ≤ length now.s.now"])

    def test_the_place_of_the_best(self):
        self.assertEqual(self.guessed(self.BEST), ["now.best < length now.s.now"])

    def test_at_most_one_push(self):
        self.assertEqual(self.guessed(self.FILTER), ["length now.out + length now.x-iterator ≤ length now.s.now"])

    def test_one_push_at_every_turn(self):
        source = self.FILTER.replace("        if x < limit {\n            out.push(x);\n        }\n", "        out.push(x);\n")
        self.assertEqual(self.guessed(source), ["length now.out + length now.x-iterator ≡ length now.s.now"])

    def test_pushes_from_the_end(self):
        self.assertIn("length now.out + now.i-iterator.end ≡ length now.s.now", self.guessed(self.BACK)[0])

    def test_a_square_root(self):
        self.assertEqual(self.guessed(self.ROOT), ["now.r * now.r ≤ now.n"])
        said = cargo_rattle.loop_kind_hints([("isqrt", {"name": "returns", "text": "x"}, "src/lib.rt")], self.ROOT, "")
        self.assertIn("loop-r = λ now. now.r * now.r ≤ now.n; with `from Prim.Native.Nat use ◌≤◌, ◌*◌` above the record",
                      "\n".join(said))

    def test_a_square_root_written_as_a_product(self):
        source = self.ROOT.replace("(r + 1) <= n / (r + 1)", "(r + 1) * (r + 1) <= n as u64")
        self.assertEqual(self.guessed(source), ["now.r * now.r \u2264 now.n"])

    def test_none_for_what_only_looks_alike(self):
        for source, old, new in (
                (self.SEARCH, "hi = mid;", "hi = mid + 1;"),
                (self.SEARCH, "hi = mid;", "hi += 1;"),
                (self.SEARCH, "let mut hi = s.len();", "let mut hi = n;"),
                (self.BEST, "best = i;", "best = i + 1;"),
                (self.BEST, "requires { length s.now > 0 }", ""),
                (self.FILTER, "out.push(x);", "out.push(x);\n            out.push(x);"),
                (self.FILTER, "out.push(x);", "out.insert(0, x);"),
                (self.FILTER, "length result ≤ length s.now", "true"),
                (self.BACK, "out.push(s[i]);", "if i > 0 {\n            out.push(s[i]);\n        }"),
                (self.ROOT, "r += 1;", "r += 2;"),
                (self.ROOT, "result * result ≤ n", "result ≤ n")):
            with self.subTest(new=new):
                changed = source.replace(old, new)
                self.assertNotEqual(changed, source)
                self.assertEqual(self.guessed(changed), [])


class Measures(unittest.TestCase):
    def of(self, header, body, signature="fn f(s: &[u8], n: u32)"):
        return cargo_rattle._measure_clause(signature, header, body)

    def test_the_numbers_that_fall(self):
        for header, body, measure in (
                ("lo < hi", "if x { lo = mid + 1; } else { hi = mid; }", "now.hi - now.lo"),
                ("i < n", "i += 1;", "now.n - now.i"),
                ("i < s.len()", "i += 1;", "length now.s - now.i"),
                ("y != 0", "let t = y; y = x % y; x = t;", "now.y"),
                ("n > 0", "n /= 10;", "now.n"),
                ("(r + 1) <= n / (r + 1)", "r += 1;", "now.n - now.r"),
                ("i < a && j < b", "i += 1;\nj += 1;", "(now.a - now.i) + (now.b - now.j)")):
            with self.subTest(header):
                self.assertEqual(self.of(header, body), measure)

    def test_none_where_nothing_need_fall(self):
        for header, body in (("lo < hi", "lo = seen; flag = true;"),
                             ("i < s.len()", "s.pop();"),
                             ("i < v.len()", "i += 1;"),
                             ("y != 0", "y += 1;"),
                             ("y != 0", "y = y + 2;"),
                             ("!done", "done = step();"),
                             ("i < n || j < n", "i += 1;")):
            with self.subTest(header + body):
                self.assertIsNone(self.of(header, body))

    SEARCH = PlainShapes.SEARCH

    def test_said_where_the_compiler_asks(self):
        goals = [("find", {"name": "returns", "text": "x"}, "src/lib.rt")]
        said = cargo_rattle.loop_kind_hints(goals, self.SEARCH, "", [("find", ["lo"])], [("find", ["lo"])])
        self.assertIn("loop-lo-measure = \u03bb now. now.hi - now.lo; with `from Prim.Native.Nat use \u25cc-\u25cc` above",
                      "\n".join(said))
        said = cargo_rattle.loop_kind_hints(goals, self.SEARCH, "", [("find", ["lo"])])
        self.assertNotIn("measure", "\n".join(said))

    def test_read_from_the_output(self):
        output = ("error: `f` has goals that proofs/ doesn't answer\n --> src/lib.rt:1:1\n  |\n1 | fn f()\n  | ^\n"
                  "    given loop-lo : f-loop-lo \u2192 Type \u03ba\n    given loop-lo-measure : f-loop-lo \u2192 \u2115\n"
                  "    goal returns, line 3 : x\n\nfound 1 error\n")
        self.assertEqual(cargo_rattle.measured_loops([output]), [("f", ["lo"])])
        self.assertEqual(cargo_rattle.loop_names([output]), [("f", ["lo"])])


class TwoBefore(unittest.TestCase):
    FIB = """pub fn fib(n: u32) -> u64
    requires { n \u2264 90 }
{
    let mut a: u64 = 0;
    let mut b: u64 = 1;
    for _ in 0..n {
        let next = a + b;
        a = b;
        b = next;
    }
    a
}
"""
    OPEN = [("fib", {"name": "overflow_add-next", "text": "x < 2 ^ 64"}, "src/lib.rt")]

    def said(self, source, goals=None):
        return "\n".join(cargo_rattle.loop_kind_hints(goals or self.OPEN, source, "", [("fib", ["a"])]))

    def test_a_function_of_the_number_of_turns(self):
        for source in (self.FIB, self.FIB.replace("let next = a + b;\n        a = b;\n        b = next;", "(a, b) = (b, a + b);")):
            said = self.said(source)
            self.assertIn("into specs/Lib.antt", said)
            self.assertIn("    abbrev pub fib : \u2115 \u2192 \u2115",  # a line of its own, as it is printed
                          [cargo_rattle.visible(x) for x in cargo_rattle.loop_kind_hints(self.OPEN, source, "", [("fib", ["a"])])])
            self.assertIn("fib (suc (suc n)) = fib n + fib (suc n)", said)
            self.assertIn("`a.saturating_add(b)`", said)
            self.assertIn("does not say that the sum is exact", said)

    def test_silent_on_what_only_looks_alike(self):
        self.assertNotIn("specs/Lib.antt", self.said(self.FIB.replace("a = b;", "a = next;")))
        self.assertNotIn("specs/Lib.antt", self.said(self.FIB.replace("a + b", "a * b")))
        self.assertNotIn("specs/Lib.antt", self.said(self.FIB, [("fib", {"name": "returns", "text": "x"}, "src/lib.rt")]))


@unittest.skipIf(cargo_rattle.IS_MAC, "`prove` does not run on a Mac: nothing models macOS")
@unittest.skipUnless(os.environ.get("RATTLE_COMPILER"), "set RATTLE_COMPILER to a compiler package")
class HiddenGoalReal(unittest.TestCase):
    """The crate of public issue #1076, proved by the real compiler, then changed so that its proof by hand no
    longer fits and its contract is false."""

    SOURCE = """#![targets("x86_64-linux")]

ghost { from native.List use get_elem? as item_at };

#[partial]
pub fn count_until(xs: &[u8], stop: u8) -> usize
    ensures stopped { (result \u2261 length xs.now) \u228e (item_at xs.now result \u2261 Some stop) }
{
    let mut i = 0;
    while i < xs.len() && xs[i] != stop {
        i += 1;
    }
    i
}
"""
    INVARIANTS = """from RattleGenerated.Prelude use ThisTarget
mod invariants \u2983this_target : ThisTarget\u2984 where

from Rattle.stale.crate.given use count_until-given
from RattleGenerated.Prelude use length, \u25cc\u2264\u25cc

abbrev pub count_until {\U0001d4c1} : count_until-given {\U0001d4c1, _}
count_until = record {
  loop-i = \u03bb now. now.i \u2264 length now.xs.now;
}
"""
    PROOFS = """from RattleGenerated.Prelude use ThisTarget
mod proofs \u2983this_target : ThisTarget\u2984 where

from Rattle.core.specs.Lemmas.Auto use auto
from Rattle.stale.crate.needs use count_until-returns-clause-stopped-goal
""" + BY_HAND

    def test_the_goal_behind_a_proof_that_no_longer_fits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "stale"
            got, out, err = run_cargo_rattle("new", "--lib", str(folder))
            self.assertEqual(got, 0, out + err)
            write(folder / "src/lib.rt", self.SOURCE)
            write(folder / "proofs/Invariants.antt", self.INVARIANTS)
            write(folder / "proofs/Lib.antt", self.PROOFS)
            with _cwd(folder):
                got, out, err = run_cargo_rattle("prove")
                self.assertEqual(got, 0, out + err)
                write(folder / "src/lib.rt",
                      self.SOURCE.replace("xs[i] != stop {", "xs[i] != stop && xs[i] != 0 {"))
                got, out, err = run_cargo_rattle("prove")
            said = out + err
            self.assertNotEqual(got, 0, said)
            self.assertIn("`count_until-returns-clause-stopped` (proofs/Lib.antt:", said)
            self.assertIn("goal count_until-returns-clause-stopped : " + NOT_STOPPED, said)
            self.assertIn("if-xs-ne0", said)
            self.assertIn("fails at xs.now = [0], stop = 1", said)
            self.assertIn("no answer can prove it", said)


class LoopKinds(unittest.TestCase):
    PREFIX = """pub fn starts_with(s: &[u8], prefix: &[u8]) -> bool
    ensures yes { result \u2261 true \u2192 take (length prefix.now) s.now \u2261 prefix.now }
{
    let mut i = 0;
    while i < prefix.len() {
        if s[i] != prefix[i] {
            return false;
        }
        i += 1;
    }
    true
}
"""
    OPEN = [("starts_with", {"name": "returns", "text": "Perm v.old v.new"}, "src/lib.rt")]

    def said(self, source, proofs=""):
        return cargo_rattle.loop_kind_hints(self.OPEN, source, proofs)

    def test_two_lists_compared_from_the_start(self):
        self.assertIn("loop-i = \u03bb now. take now.i now.s.now \u2261 take now.i now.prefix.now;", self.said(self.PREFIX)[0])
        self.assertEqual(self.said(self.PREFIX, "loop-i = .."), [])

    def test_no_clause_where_it_would_not_hold(self):
        for old, new in (("let mut i = 0;", "let mut i = 1;"),
                         ("s[i] != prefix[i]", "s[i] != prefix[i + 1]"),
                         ("s[i] != prefix[i]", "s[i] == prefix[i]"),
                         ("i += 1;", "i += 2;"),
                         ("            return false;\n", "            seen = true;\n"),
                         ("        i += 1;\n", "        if s[i] == 0 {\n            i += 1;\n        }\n"),
                         ("        i += 1;\n", "        i += 1;\n        if s[0] == 0 {\n            i += 1;\n        }\n"),
                         ("        if s[i] != prefix[i] {", "        i += 1;\n        if s[i] != prefix[i] {"),
                         ("        if s[i] != prefix[i] {", "        if i == 0 {\n        } else if s[i] != prefix[i] {"),
                         ("    while", "    i = 1;\n    while"),
                         ("prefix: &[u8]", "prefix: Vec<u8>")):
            with self.subTest(new=new):
                source = self.PREFIX.replace(old, new)
                if new.startswith("        i += 1;\n        if s[i] !="):
                    source = source.replace("        }\n        i += 1;\n", "        }\n")
                self.assertNotEqual(source, self.PREFIX)
                self.assertFalse(any("take now." in line for line in self.said(source)))

    def test_what_is_stored_and_pushed(self):
        source = "fn starts_with(v: &mut Vec<u32>) {\n    for x in 0..3 {\n        out.push(x);\n    }\n}\n"
        self.assertIn("`loop-x` pushes to `out`", self.said(source)[0])
        self.assertIn("stores into `m`", self.said(source.replace("out.push(x)", "m.insert(x, 1)"))[0])
        self.assertIn("Perm now.v-initial.old now.v.old", self.said(source.replace("out.push(x)", "v.swap(0, x)"))[0])
        self.assertEqual(self.said(source.replace("out.push(x)", "n += x")), [])

    def test_no_perm_where_elements_change(self):
        source = "fn starts_with(v: &mut Vec<u32>) {\n    for x in 0..3 {\n        v.swap(0, x);\n        CHANGE\n    }\n}\n"
        self.assertIn("Perm", self.said(source.replace("CHANGE", "if v[x] > v[0] {}"))[0])
        for change in ("v[x] = 0;", "v[x] += 1;", "v[v[0]] = 0;", "v.push(x);", "v.truncate(1);", "fill(&mut v[x]);",
                       "fill(v);", "v[x].add(1);"):
            with self.subTest(change=change):
                self.assertFalse(any("Perm" in line for line in self.said(source.replace("CHANGE", change))))

    def test_a_rule_set_for_the_shape(self):
        goals = [("f", {"name": "returns", "text": "a ++ b \u2261 c"}, "src/lib.rt")]
        self.assertIn("use windows as default_tactic",
                      cargo_rattle.rule_set_hints(goals, "for w in xs.windows(2) {", "")[0])
        self.assertIn("use pushes as default_tactic", cargo_rattle.rule_set_hints(goals, "self.items.pop()", "")[0])
        self.assertEqual(cargo_rattle.rule_set_hints(goals, "self.items.pop()", "from X.Lemmas.Loops use pushes"), [])
        self.assertEqual(cargo_rattle.rule_set_hints(goals, "a + b", ""), [])


class WrittenInvariants(unittest.TestCase):
    """The whole texts to paste for loops that build a list, add up, count or keep a maximum. `prove` accepted each when
    it was pasted; here only what is printed is checked."""

    FILL = "pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic\n"
    EVENS = """pub fn evens(items: &[u32]) -> Vec<u32>
    ensures { result \u2261 specs.evens items.now }
{
    let mut out = Vec::new();
    for &item in items {
        if item % 2 == 0 {
            out.push(item);
        }
    }
    out
}
"""
    FIRST = """pub fn with_first(first: u32, rest: &[u32]) -> Vec<u32>
    ensures { result \u2261 first \u2237 rest.now }
{
    let mut out = vec![first];
    for &item in rest {
        out.push(item);
    }
    out
}
"""
    SUM = """ghost { from Rattle.alloc.specs.Lemmas.Totals use sum };

pub fn total(items: &[u32]) -> Option<u64>
    ensures right { (t : \u2115) \u2192 result \u2261 Some t \u2192 t \u2261 sum items.now }
{
    let mut total: u64 = 0;
    for &x in items {
        total = total.checked_add(x as u64)?;
    }
    Some(total)
}
"""
    COUNT = """pub fn count(items: &[u32], wanted: u32) -> usize
    ensures { result \u2264 length items.now }
{
    let mut n = 0;
    for i in 0..items.len() {
        if items[i] == wanted {
            n += 1;
        }
    }
    n
}
"""
    MOST = """pub fn most(items: &[u32]) -> u32
    ensures bound { (i x : \u2115) \u2192 at items.now i \u2261 Some x \u2192 x \u2264 result }
{
    let mut best = 0;
    for i in 0..items.len() {
        if items[i] > best {
            best = items[i];
        }
    }
    best
}
"""
    LEAST = """pub fn least(items: &[u32]) -> Option<usize>
    ensures least { (i x j y : \u2115) \u2192 result \u2261 Some i \u2192 at items.now i \u2261 Some x \u2192 at items.now j \u2261 Some y \u2192 x \u2264 y }
{
    if items.is_empty() {
        return None;
    }
    let mut best = 0;
    for i in 1..items.len() {
        if items[i] < items[best] {
            best = i;
        }
    }
    Some(best)
}
"""

    def said(self, function, loop, source, proofs=None):
        return "\n".join(cargo_rattle.loop_kind_hints(
            [(function, {"name": "returns", "text": "x"}, "src/lib.rt")], source,
            self.FILL if proofs is None else proofs, [(function, [loop])], [(function, [loop])], crate="app"))

    def test_a_list_built_from_a_slice(self):
        said = self.said("evens", "item", self.EVENS)
        self.assertIn("loop-item = \u03bb now. now.out ++ evens now.item-iterator \u2261 evens now.items.now;", said)
        self.assertIn("from Rattle.app.specs use evens", said)
        self.assertIn("mod invariants", said)
        self.assertIn("pub ruleset default_tactic = (with_iterators, append-nil, append_assoc)", said)
        said = self.said("with_first", "item", self.FIRST)
        self.assertIn("now.out ++ now.item-iterator \u2261 now.first \u2237 now.rest.now;", said)

    def test_a_total(self):
        said = self.said("total", "x", self.SUM)
        self.assertIn("now.total + sum now.x-iterator \u2261 sum now.items.now;", said)
        self.assertIn("from Rattle.alloc.specs.Lemmas.Totals use sum", said)
        self.assertNotIn("default_tactic", said)
        source = self.SUM.replace("for &x in items", "for i in 0..items.len()").replace("x as u64", "items[i] as u64")
        said = self.said("total", "i", source)
        self.assertIn("(now.total \u2261 sum (take now.i now.items.now)) \u00d7 (now.i \u2264 length now.items.now);", said)
        self.assertIn("pub ruleset default_tactic = (with_iterators, with_sums)", said)

    def test_a_count_and_the_best(self):
        self.assertIn("(now.n \u2264 now.i) \u00d7 (now.i \u2264 length now.items.now);", self.said("count", "i", self.COUNT))
        self.assertIn("get_elem? now.items.now j \u2261 Some y \u2192 y \u2264 now.best;", self.said("most", "i", self.MOST))
        said = self.said("least", "i", self.LEAST)
        self.assertIn("(now.best < now.i)", said)
        self.assertIn("x \u2264 y)", said)

    ROOT = """pub fn isqrt(n: u32) -> u32
    ensures low { result * result \u2264 n }
{
    let mut root: u64 = 0;
    while (root + 1) * (root + 1) <= n as u64 {
        root += 1;
    }
    root as u32
}
"""

    def test_a_square_root_with_its_measure(self):
        said = self.said("isqrt", "root", self.ROOT)
        self.assertIn("loop-root = \u03bb now. now.root * now.root \u2264 now.n;\n", said)
        self.assertIn("loop-root-measure = \u03bb now. now.n - now.root;", said)

    def test_own_proofs_are_not_written_over(self):
        said = self.said("evens", "item", self.EVENS, "pub from Rattle.app.specs use mine as default_tactic\n")
        self.assertNotIn("write proofs/Lib.antt as", said)
        self.assertIn("put `append-nil` and `append_assoc` beside the rules of your default tactic", said)
        self.assertNotIn("Invariants.antt write", self.said("evens", "item", self.EVENS, "loop-item = .."))

    def test_none_for_what_only_looks_alike(self):
        for function, loop, source, old, new in (
                ("evens", "item", self.EVENS, "out.push(item);", "out.push(item);\n            out.push(item);"),
                ("evens", "item", self.EVENS, "in items {", "in items.iter().rev() {"),
                ("evens", "item", self.EVENS, "specs.evens items.now", "specs.evens other.now"),
                ("evens", "item", self.EVENS, "    out\n}", "    out.reverse();\n    out\n}"),
                ("evens", "item", self.EVENS, "Vec::new()", "start()"),
                ("evens", "item", self.EVENS, "item % 2 == 0", "!out.contains(&item)"),
                ("total", "x", self.SUM, "from Rattle.alloc.specs.Lemmas.Totals use sum", "from Rattle.app.specs use sum"),
                ("total", "x", self.SUM, "x as u64)?", "x.min(5) as u64)?"),
                ("total", "x", self.SUM, "= 0;", "= 1;"),
                ("count", "i", self.COUNT, "n += 1;", "n += 2;"),
                ("count", "i", self.COUNT, "let mut n = 0;", "let mut n = 1;"),
                ("most", "i", self.MOST, "0..items.len()", "1..items.len()"),
                ("least", "i", self.LEAST, "items[i] < items[best]", "items[i] <= items[0]"),
                ("least", "i", self.LEAST, "x \u2264 y }", "y \u2264 x }")):
            with self.subTest(new=new):
                changed = source.replace(old, new, 1)
                self.assertNotEqual(changed, source)
                self.assertNotIn("Invariants.antt write", self.said(function, loop, changed))


class WrittenForSlices(unittest.TestCase):
    """The same for searches, comparisons and copies of slices. `prove` accepted each text when it was pasted."""

    said = WrittenInvariants.said
    FILL = WrittenInvariants.FILL
    FIND = """pub fn position_of(bytes: &[u8], wanted: u8) -> Option<usize>
    ensures first { (i j : \u2115) \u2192 result \u2261 Some i \u2192 j < i \u2192 at bytes.now j \u2262 Some wanted }
{
    for i in 0..bytes.len() {
        if bytes[i] == wanted {
            return Some(i);
        }
    }
    None
}
"""
    LAST = """pub fn last_position(bytes: &[u8], wanted: u8) -> Option<usize>
    ensures miss { result \u2261 None \u2192 (j : \u2115) \u2192 at bytes.now j \u2262 Some wanted }
{
    let mut i = bytes.len();
    while i > 0 {
        i -= 1;
        if bytes[i] == wanted {
            return Some(i);
        }
    }
    None
}
"""
    SAME = """pub fn same_bytes(left: &[u8], right: &[u8]) -> bool
    ensures yes { result \u2261 true \u2192 left.now \u2261 right.now }
{
    if left.len() != right.len() {
        return false;
    }
    for i in 0..left.len() {
        if left[i] != right[i] {
            return false;
        }
    }
    true
}
"""
    DOUBLE = """pub fn double_all(items: &mut [u32])
    ensures each { (i x : \u2115) \u2192 at items.old i \u2261 Some x \u2192 at items.new i \u2261 Some (2 * x) }
{
    for i in 0..items.len() {
        items[i] = 2 * items[i];
    }
}
"""
    NUMBERS = """pub fn numbers_below(n: u32) -> Vec<u32>
    ensures each { (i : \u2115) \u2192 i < n \u2192 at result i \u2261 Some i }
{
    let mut out = Vec::new();
    for i in 0..n {
        out.push(i);
    }
    out
}
"""
    REPEAT = """pub fn repeat_value(value: u32, times: usize) -> Vec<u32>
    ensures { result \u2261 replicate times value }
{
    let mut out = Vec::new();
    for _ in 0..times {
        out.push(value);
    }
    out
}
"""
    BACK = """pub fn backwards(items: &[u32]) -> Vec<u32>
    ensures { result \u2261 reverse items.now }
{
    let mut out = Vec::new();
    for &item in items.iter().rev() {
        out.push(item);
    }
    out
}
"""

    def test_searches(self):
        said = self.said("position_of", "i", self.FIND)
        self.assertIn("j < now.i \u2192 get_elem? now.bytes.now j \u2262 Some now.wanted);", said)
        self.assertNotIn("measure", said)
        said = self.said("last_position", "i", self.LAST)
        self.assertIn("now.i \u2264 j \u2192 get_elem? now.bytes.now j \u2262 Some now.wanted);", said)
        self.assertIn("loop-i-measure = \u03bb now. now.i;", said)

    def test_two_slices_compared(self):
        said = self.said("same_bytes", "i", self.SAME)
        self.assertIn("take now.i now.left.now \u2261 take now.i now.right.now", said)
        self.assertIn("(with_iterators, take_next, take_of_length-le)", said)

    def test_items_written_and_numbers_pushed(self):
        said = self.said("double_all", "i", self.DOUBLE)
        self.assertIn("get_elem? now.items.old j \u2261 Some (2 * x))", said)
        self.assertIn("(with_iterators, at_set_same, at_set_other)", said)
        said = self.said("numbers_below", "i", self.NUMBERS)
        self.assertIn("j < now.i \u2192 get_elem? now.out j \u2261 Some j)", said)

    def test_one_value_again_and_a_slice_from_its_end(self):
        said = self.said("repeat_value", "out", self.REPEAT)
        self.assertIn("now.out \u2261 replicate now.for-counter now.value", said)
        self.assertIn("pub replicate_snoc", said)
        own = self.said("repeat_value", "out", self.REPEAT, "pub from Rattle.app.specs use mine as default_tactic\n")
        self.assertIn("pub replicate_snoc", own)
        self.assertIn("now.out ++ reverse now.item-iterator \u2261 reverse now.items.now;",
                      self.said("backwards", "item", self.BACK))

    def test_none_for_what_only_looks_alike(self):
        for function, loop, source, old, new in (
                ("position_of", "i", self.FIND, "== wanted", "<= wanted"),
                ("position_of", "i", self.FIND, "0..bytes.len()", "1..bytes.len()"),
                ("position_of", "i", self.FIND, "j < i \u2192 at", "i < j \u2192 at bytes.other"),
                ("last_position", "i", self.LAST, "i -= 1;", "i -= 2;"),
                ("last_position", "i", self.LAST, "= bytes.len();", "= 1;"),
                ("same_bytes", "i", self.SAME, "left.len() != right.len()", "left.len() > right.len()"),
                ("same_bytes", "i", self.SAME, "return false;\n        }\n    }", "return true;\n        }\n    }"),
                ("double_all", "i", self.DOUBLE, "2 * items[i];", "items[i] * items[i];"),
                ("double_all", "i", self.DOUBLE, "Some (2 * x)", "Some (3 * x)"),
                ("numbers_below", "i", self.NUMBERS, "out.push(i);", "out.push(i + 1);"),
                ("numbers_below", "i", self.NUMBERS, "Vec::new()", "start()"),
                ("repeat_value", "out", self.REPEAT, "out.push(value);", "out.push(0);"),
                ("repeat_value", "out", self.REPEAT, "replicate times value", "replicate value times"),
                ("backwards", "item", self.BACK, "out.push(item);", "out.push(item + 1);"),
                ("backwards", "item", self.BACK, "reverse items.now", "items.now")):
            with self.subTest(new=new):
                changed = source.replace(old, new, 1)
                self.assertNotEqual(changed, source)
                self.assertNotIn("Invariants.antt write", self.said(function, loop, changed))


class WrittenShapes(unittest.TestCase):
    """A loop that writes through a borrow, a sum or product that a spec computes too, and Euclid's loop. `prove`
    accepted each text when it was pasted; here only what is printed is checked."""

    FILL = WrittenInvariants.FILL
    CLEAR = """pub fn clear(cells: &mut [u64], with: u64)
    ensures { cells.new \u2261 replicate (length cells.old) with }
{
    for c in cells.iter_mut() {
        *c = with;
    }
}
"""
    CAP = """pub fn cap(items: &mut [u32], most: u32)
    ensures { items.new \u2261 specs.capped most items.old }
{
    for item in items {
        if *item > most {
            *item = most;
        }
    }
}
"""
    FACT = """pub fn factorial(n: u32) -> u32
    requires { n \u2264 12 }
    ensures { result \u2261 specs.fact n }
{
    let mut product = 1;
    for k in 1..=n {
        product *= k;
    }
    product
}
"""
    FACT_SPEC = "abbrev pub fact : \u2115 \u2192 \u2115\nfact zero = 1\nfact (suc n) = suc n * fact n\n"
    ORDERS = """pub fn orders(seats: u64) -> u64
    requires { seats \u2264 20 }
    ensures { result \u2261 specs.orders seats }
{
    let mut ways: u64 = 1;
    for seat in 0..seats {
        ways *= seat + 1;
    }
    ways
}
"""
    ORDERS_SPEC = "orders zero = 1\norders (suc n) = orders n * (n + 1)\n"
    GCD = """pub fn gcd(a: u64, b: u64) -> u64
    ensures left { 0 < result \u2192 a % result \u2261 0 }
    ensures some { 0 < a \u2192 0 < result }
{
    let (mut x, mut y) = (a, b);
    while y != 0 {
        (x, y) = (y, x % y);
    }
    x
}
"""

    def said(self, function, loop, source, specs=""):
        return "\n".join(cargo_rattle.loop_kind_hints(
            [(function, {"name": "returns", "text": "x"}, "src/lib.rt")], source, self.FILL, [(function, [loop])], [(function, [loop])],
            crate="app", specs_text=specs))

    def test_items_written_through_a_borrow(self):
        said = self.said("clear", "c", self.CLEAR)
        self.assertIn("now.c-iterator.rest.new \u2261 replicate (length now.c-iterator.rest.old) now.args.with \u2192 "
                      "now.cells.old \u2261 replicate (length now.args.cells.old) now.args.with;", said)
        self.assertIn("pub ruleset default_tactic = (with_iterators, replicate_step)", said)
        said = self.said("cap", "item", self.CAP)
        self.assertIn("now.item-iterator.rest.new \u2261 capped now.args.most now.item-iterator.rest.old \u2192 "
                      "now.args.items.new \u2261 capped now.args.most now.args.items.old;", said)
        self.assertNotIn("default_tactic", said)

    def test_a_sum_or_product_that_a_spec_computes(self):
        said = self.said("factorial", "k", self.FACT, self.FACT_SPEC)
        self.assertIn("now.product \u2261 fact (cond now.k-iterator.is_exhausted now.args.n (now.k-iterator.start - 1))", said)
        self.assertIn("pub fact_most : fact 12 \u2261 479001600", said)
        self.assertIn("factorial-overflow_mul-product known = grind (fact_next known.in-Some.field-0)", said)
        said = self.said("orders", "seat", self.ORDERS, self.ORDERS_SPEC)
        self.assertIn("loop-seat = \u03bb now. now.ways \u2261 orders now.seat;", said)
        self.assertIn("orders-overflow_mul-ways known = grind (orders_next known.loop-seat.seat)", said)

    def test_euclid(self):
        said = self.said("gcd", "y", self.GCD)
        self.assertIn("loop-y-measure = \u03bb now. now.y;", said)
        self.assertIn("(0 < now.args.a \u2192 0 < now.x + now.y)", said)
        self.assertIn("pub divides_back", said)
        self.assertIn("gcd-loop-y-preserved known =", said)

    def test_none_for_what_only_looks_alike(self):
        for function, loop, source, specs, old, new in [
                ("clear", "c", self.CLEAR, "", "*c = with;", "*c = with;\n        break;"),
                ("clear", "c", self.CLEAR, "", "*c = with;", "*c = with;\n        with;"),
                ("clear", "c", self.CLEAR, "", "    for c in cells.iter_mut()", "    cells.swap(0, 1);\n    for c in cells.iter_mut()"),
                ("cap", "item", self.CAP, "", "*item = most;", "*item = most;\n            count += 1;"),
                ("cap", "item", self.CAP, "", "items: &mut [u32]", "items: &[u32]"),
                ("cap", "item", self.CAP, "", "specs.capped most items.old", "specs.capped most other.old"),
                ("factorial", "k", self.FACT, self.FACT_SPEC, "product *= k;", "product *= 2;"),
                ("factorial", "k", self.FACT, self.FACT_SPEC, "let mut product = 1;", "let mut product = 2;"),
                ("factorial", "k", self.FACT, self.FACT_SPEC, "n \u2264 12", "n \u2264 13"),
                ("factorial", "k", self.FACT, self.FACT_SPEC, "requires { n \u2264 12 }", ""),
                ("factorial", "k", self.FACT, self.FACT_SPEC, "    product\n}", "    product + 1\n}"),
                ("orders", "seat", self.ORDERS, self.ORDERS_SPEC, "ways *= seat + 1;", "ways *= seat;"),
                ("gcd", "y", self.GCD, "", "(y, x % y)", "(y, x % y + 1)"),
                ("gcd", "y", self.GCD, "", "    x\n}", "    x + 1\n}"),
                ("gcd", "y", self.GCD, "", "a % result \u2261 0", "a % result \u2261 1")]:
            with self.subTest(function=function, new=new):
                self.assertIn(old, source)
                said = self.said(function, loop, source.replace(old, new), specs)
                self.assertNotIn("A proposal, to check with `prove`: in proofs/Invariants.antt write", said)


class WrittenAnswers(unittest.TestCase):
    """Loops whose goals the default tactic does not all find: the invariant and the answers. `prove` accepted each
    when it was pasted, for four functions of each shape, and refused it for a changed body."""

    FILL = WrittenInvariants.FILL
    ANY = """pub fn any_negative(items: &[i32]) -> bool
    ensures hit { result \u2261 true \u2192 (i : \u2115) \u00d7 (x : \u2124) \u00d7 (at items.now i \u2261 Some x) \u00d7 (x <\u2124 pos 0) }
    ensures miss { result \u2261 false \u2192 (i : \u2115) (x : \u2124) \u2192 at items.now i \u2261 Some x \u2192 pos 0 \u2264\u2124 x }
{
    for &item in items {
        if item < 0 {
            return true;
        }
    }
    false
}
"""
    BOTH = """pub fn reads_both_ways(word: &str) -> bool
    ensures yes { result \u2261 true \u2192 word.now \u2261 reverse word.now }
    ensures no { result \u2261 false \u2192 word.now \u2262 reverse word.now }
{
    let bytes = word.as_bytes();
    let n = bytes.len();
    for i in 0..n / 2 {
        if bytes[i] != bytes[n - 1 - i] {
            return false;
        }
    }
    true
}
"""

    def said(self, function, loop, source, goal, proofs=None):
        return "\n".join(cargo_rattle.loop_kind_hints(
            [(function, {"name": goal, "text": "x"}, "src/lib.rt")], source,
            self.FILL if proofs is None else proofs, [(function, [loop])], [(function, [loop])], crate="app"))

    def found(self, source=None, proofs=None, goal="returns-then-item-lt-0-clause-hit"):
        return self.said("any_negative", "item", source or self.ANY, goal, proofs)

    def mirrored(self, source=None, proofs=None, goal="returns-then-bytes-bytes-clause-no"):
        return self.said("reads_both_ways", "i", source or self.BOTH, goal, proofs)

    def test_an_item_found(self):
        said = self.found()
        self.assertIn("(j x : \u2115)".replace("j x : \u2115", "i : \u2115") + " (x : \u2124) \u2192 i < length now.items.now - "
                      "length now.item-iterator \u2192 get_elem? now.items.now i \u2261 Some x \u2192 pos 0 \u2264\u2124 x)", said)
        self.assertIn("any_negative-returns-then-item-lt-0-clause-hit known =", said)
        self.assertIn("known.if-item-lt-0.is", said)
        self.assertIn("(length known.args.items.now - suc (length known.borrow-next.new), known.in-Some.field-0.now, "
                      "step.0, grind (known.if-item-lt-0.is))", said)

    ALL = """pub fn all_small(items: &[u32], limit: u32) -> bool
    ensures yes { result \u2261 true \u2192 (i x : \u2115) \u2192 at items.now i \u2261 Some x \u2192 x < limit }
    ensures no { result \u2261 false \u2192 (i : \u2115) \u00d7 (x : \u2115) \u00d7 (at items.now i \u2261 Some x) \u00d7 (limit \u2264 x) }
{
    for &item in items {
        if item >= limit {
            return false;
        }
    }
    true
}
"""

    def test_an_item_that_ends_the_loop_with_false(self):
        said = self.said("all_small", "item", self.ALL, "returns-then-item-limit-clause-no")
        self.assertIn("(i : \u2115) (x : \u2115) \u2192 i < length now.items.now - length now.item-iterator \u2192 "
                      "get_elem? now.items.now i \u2261 Some x \u2192 x < now.limit)", said)
        self.assertIn("all_small-returns-then-item-limit-clause-no known =", said)
        self.assertIn("step.0, grind (known.if-item-limit.is))", said)
        # The clause that the loop's `return` proves is the one for the value that it returns.
        wrong = self.ALL.replace("return false;", "return true;")
        self.assertNotIn("write", self.said("all_small", "item", wrong, "returns-then-item-limit-clause-no"))

    def test_a_comparison_from_both_ends(self):
        said = self.mirrored()
        self.assertIn("get_elem? now.word.now j \u2261 get_elem? now.word.now (length now.word.now - 1 - j);", said)
        self.assertIn("pub mirrored_halves : {A : Type 0}", said)
        self.assertIn("known.as_bytes-bytes.ensures", said)
        slice_ = self.BOTH.replace("word: &str", "word: &[u8]").replace("    let bytes = word.as_bytes();\n", "") \
            .replace("bytes", "word")
        said = self.mirrored(slice_, goal="returns-then-word-word-clause-no")
        self.assertIn("known.element-word-2.is", said)
        self.assertNotIn("as_bytes", said)

    def test_none_for_what_only_looks_alike(self):
        self.assertNotIn("write", self.found(proofs="pub from Rattle.app.specs use mine as default_tactic\n"))
        self.assertNotIn("write", self.found(goal="returns-clause-miss"))
        for old, new in (("return true;", "return false;"), ("item < 0", "item < other"), ("item < 0", "other < 0"), ("    false\n", "    true\n"),
                         ("x <\u2124 pos 0) }", "x <\u2124 pos 0) \u228e \u22a4 }"),
                         ("(i : \u2115) (x : \u2124) \u2192 at", "(x : \u2124) (i : \u2115) \u2192 at"),
                         ("{\n    for", "{\n    let k = 1;\n    for")):
            with self.subTest(new=new):
                changed = self.ANY.replace(old, new, 1)
                self.assertNotEqual(changed, self.ANY)
                self.assertNotIn("write", self.found(changed))
        for old, new in (("n - 1 - i", "n - i"), ("!= bytes", "== bytes"), ("0..n / 2", "0..n"),
                         ("    true\n}", "    false\n}"), ("    true\n}", "    false\n}"), ("return false;", "return true;"), ("result \u2261 false \u2192 word.now \u2262",
                                                             "result \u2261 false \u2192 word.now \u2261"),
                         ("word: &str", "word: String")):
            with self.subTest(new=new):
                changed = self.BOTH.replace(old, new, 1)
                self.assertNotEqual(changed, self.BOTH)
                self.assertNotIn("write", self.mirrored(changed))


class WrittenBounds(unittest.TestCase):
    """The record that lets a plain loop run. Here what is printed is checked; `Pasted` hands it to the compiler."""

    UP = """pub fn count_to(n: u32) -> u32
    ensures { result \u2261 n }
{
    let mut c = 0;
    while c < n {
        c += 1;
    }
    c
}
"""
    SPACES = """pub fn spaces(text: &[u8]) -> usize
    ensures { result \u2264 length text.now }
{
    let mut i = 0;
    while i < text.len() && text[i] == b' ' {
        i += 1;
    }
    i
}
"""
    DIGITS = """pub fn digits(n: u64) -> u32
    ensures most { result \u2264 20 }
{
    let mut rest = n;
    let mut seen = 1;
    while rest >= 10 && seen < 20 {
        rest /= 10;
        seen += 1;
    }
    seen
}
"""
    ZEROS = """pub fn zeros(n: usize) -> Vec<u8>
    ensures { length result \u2261 n }
{
    let mut v = Vec::new();
    while v.len() < n {
        v.push(0);
    }
    v
}
"""
    DOWN = """pub fn remainder(a: u64, b: u64) -> u64
    requires { 0 < b }
    ensures { result < b }
{
    let mut r = a;
    while r >= b {
        r -= b;
    }
    r
}
"""
    LAST = """pub fn last(items: &[i32]) -> Option<usize>
    ensures { (i : \u2115) \u2192 result \u2261 Some i \u2192 i < length items.now }
{
    let mut found = None;
    for i in 0..items.len() {
        if items[i] == 0 {
            found = Some(i);
        }
    }
    found
}
"""
    MATCHING = """pub fn matching(a: &[u32], b: &[u32]) -> Option<usize>
    ensures { (c : \u2115) \u2192 result \u2261 Some c \u2192 c \u2264 length a.now }
{
    if a.len() != b.len() {
        return None;
    }
    let mut same = 0;
    for i in 0..a.len() {
        if a[i] == b[i] {
            same += 1;
        }
    }
    Some(same)
}
"""

    def said(self, function, loop, source):
        return "\n".join(cargo_rattle.loop_kind_hints(
            [(function, {"name": "returns", "text": "x"}, "src/lib.rt")], source, WrittenInvariants.FILL,
            [(function, [loop])], [(function, [loop])], crate="app"))

    def test_a_while_that_counts(self):
        said = self.said("count_to", "c", self.UP)
        self.assertIn("loop-c = \u03bb now. now.c \u2264 now.n;", said)
        self.assertIn("loop-c-measure = \u03bb now. now.n - now.c;", said)
        said = self.said("spaces", "i", self.SPACES)
        self.assertIn("loop-i = \u03bb now. now.i \u2264 length now.text.now;", said)
        self.assertIn("loop-i-measure = \u03bb now. length now.text - now.i;", said)
        self.assertIn("(1 \u2264 now.seen) \u00d7 (now.seen \u2264 20)", self.said("digits", "rest", self.DIGITS))
        said = self.said("zeros", "v", self.ZEROS)
        self.assertIn("loop-v = \u03bb now. length now.v \u2264 now.n;", said)
        said = self.said("remainder", "r", self.DOWN)
        self.assertIn("loop-r-measure = \u03bb now. now.r;", said)
        self.assertIn("remainder-given {\U0001d4c1}\n", said)

    def test_the_last_place_and_a_count(self):
        self.assertIn("now.found \u2261 Some j \u2192 j < now.i", self.said("last", "i", self.LAST))
        self.assertIn("(now.same \u2264 now.i) \u00d7 (now.i \u2264 length now.a.now);",
                      self.said("matching", "i", self.MATCHING))

    def test_none_where_more_is_needed_or_the_shape_is_not_there(self):
        for function, loop, source, old, new in [
                ("count_to", "c", self.UP, "c += 1;", "c += 2;"),
                ("count_to", "c", self.UP, "c += 1;", "c += 1;\n        c = 0;"),
                ("count_to", "c", self.UP, "    let mut c = 0;\n", "    let mut c = 0;\n    c = n;\n"),
                ("count_to", "c", self.UP, "c += 1;", "if c > 1 {\n            c += 1;\n        }"),
                ("count_to", "c", self.UP, "c += 1;", "c += 1;\n        continue;"),
                ("count_to", "c", self.UP, "    let mut c = 0;\n", "    let mut c = n;\n"),
                ("count_to", "c", self.UP, "c += 1;", "c += 1;\n        total += 7;"),
                ("count_to", "c", self.UP, "c += 1;", "c += 1;\n        total = total * 7;"),
                ("count_to", "c", self.UP, "result \u2261 n", "result \u2261 specs.f n"),
                ("spaces", "i", self.SPACES, "text: &[u8]", "text: Vec<u8>"),
                ("spaces", "i", self.SPACES, "result \u2264 length text.now", "at text.now result \u2262 Some 32"),
                ("zeros", "v", self.ZEROS, "v.push(0);", "v.push(0);\n        v.push(0);"),
                ("zeros", "v", self.ZEROS, "length result \u2261 n", "result \u2261 n.now"),
                ("remainder", "r", self.DOWN, "requires { 0 < b }", ""),
                ("remainder", "r", self.DOWN, "result < b", "result \u2261 a % b"),
                ("last", "i", self.LAST, "let mut found = None;", "let mut found = Some(9);"),
                ("last", "i", self.LAST, "found = Some(i);", "found = Some(i + 1);"),
                ("last", "i", self.LAST, "found = Some(i);", "found = Some(other);"),
                ("matching", "i", self.MATCHING, "same += 1;", "same += 2;")]:
            with self.subTest(function=function, new=new):
                self.assertIn(old, source)
                self.assertNotIn("in proofs/Invariants.antt write", self.said(function, loop, source.replace(old, new)))

    def test_no_measure_where_the_compiler_asks_for_none(self):
        """In a function that is not `#[total]` the record has no field for a measure."""
        for function, loop, source in (("count_to", "c", self.UP), ("spaces", "i", self.SPACES),
                                       ("zeros", "v", self.ZEROS), ("digits", "rest", self.DIGITS),
                                       ("remainder", "r", self.DOWN)):
            with self.subTest(function):
                said = "\n".join(cargo_rattle.loop_kind_hints(
                    [(function, {"name": "returns", "text": "x"}, "src/lib.rt")], source, WrittenInvariants.FILL,
                    [(function, [loop])], [(function, [])], crate="app"))
                self.assertNotIn("-measure", said)
                if function == "remainder":  # a measure was all it had to say
                    self.assertNotIn("in proofs/Invariants.antt write", said)
                else:
                    self.assertIn("loop-%s = " % loop, said)

    def test_what_a_count_of_pushes_imports(self):
        source = """pub fn copy(src: &[u8]) -> Vec<u8>
    ensures { result \u2261 src.now }
{
    let mut dst = Vec::new();
    let mut at = 0;
    while at < src.len() {
        dst.push(src[at]);
        at += 1;
    }
    dst
}
"""
        said = self.said("copy", "at", source)
        for line in ("`from Prim.Native.Nat use ◌≤◌`", "`from native.List use length`",
                     "`from RattleGenerated.Prelude use ◌≡◌`"):
            self.assertIn(line, said)


@unittest.skipIf(cargo_rattle.IS_MAC, "`prove` does not run on a Mac: nothing models macOS")
@unittest.skipUnless(os.environ.get("RATTLE_COMPILER"), "set RATTLE_COMPILER to a compiler package")
class Pasted(unittest.TestCase):
    """What `prove` prints for a plain loop, pasted and proved by the real compiler: once into the function as
    `#[total]` and once into the plain function, whose record has no field for a measure."""

    def prove(self, folder):
        with _cwd(folder):
            return run_cargo_rattle("prove")

    def paste(self, folder, said):
        """Writes the proofs/Invariants.antt that SAID gives whole, and returns whether it gives one."""
        lines = said.split("\n")
        for at, line in enumerate(lines):
            if line.startswith("help: `loop-") and line.endswith("in proofs/Invariants.antt write"):
                text = []
                for x in lines[at + 1:]:
                    if x and not x.startswith("    "):
                        break
                    text.append(x[4:])
                (folder / "proofs").mkdir(exist_ok=True)
                (folder / "proofs" / "Invariants.antt").write_text("\n".join(text) + "\n", encoding="utf-8",
                                                                   newline="\n")
                return True
        return False

    def test_both_ways(self):
        for name in ("UP", "SPACES", "DIGITS", "ZEROS", "DOWN", "LAST", "MATCHING"):
            for total in (True, False):
                with self.subTest(name, total=total), tempfile.TemporaryDirectory() as tmp:
                    folder = Path(tmp) / "p"
                    got, out, err = run_cargo_rattle("new", "--lib", str(folder))
                    self.assertEqual(got, 0, out + err)
                    source = getattr(WrittenBounds, name)
                    (folder / "src" / "lib.rt").write_text(("#[total]\n" if total else "") + source,
                                                          encoding="utf-8")
                    got, out, err = self.prove(folder)
                    if self.paste(folder, out + err):
                        got, out, err = self.prove(folder)
                        self.assertEqual(got, 0, out + err)
                    else:  # nothing to paste is right only where the measure was all there was to say
                        self.assertEqual((name, total), ("DOWN", False), out + err)


class LoopShapes(unittest.TestCase):
    MERGE = """pub fn merge(a: &[u32], b: &[u32]) -> Vec<u32> {
    let mut out: Vec<(u8, u32)> = Vec::new();
    let mut i = 0;
    let mut j = 0;
    while i < a.len() && j < b.len() {
        if a[i] <= b[j] {
            out.push(a[i]);
            i += 1;
        } else {
            out.push(b[j]);
            j += 1;
        }
    }
    while i < a.len() {
        out.push(a[i]);
        i += 1;
    }
    out
}
"""
    ENDS = """pub fn palindrome(s: &[u8]) -> bool {
    let mut lo = 0;
    let mut hi = s.len() - 1;
    while lo < hi {
        if s[lo] != s[hi] {
            return false;
        }
        lo += 1;
        hi -= 1;
    }
    true
}
"""
    TICKS = """impl Counter {
    pub fn tick(&mut self)
        requires { self.old.count ≤ self.old.limit }
        ensures keeps { self.new.count ≤ self.new.limit }
    {
    }

    pub fn many(&mut self, times: u32)
        requires { self.old.count ≤ self.old.limit }
        ensures { self.new.count ≤ self.new.limit }
    {
        for _ in 0..times {
            self.tick();
        }
    }
}
"""

    def said(self, function, source, loops=()):
        goals = [(function, {"name": "returns", "text": "x"}, "src/lib.rt")]
        return "\n".join(cargo_rattle.loop_kind_hints(goals, source, "", loops))

    def check(self, function, source, clause, changes, loops=()):
        self.assertIn(clause, self.said(function, source, loops))
        for old, new in changes:
            with self.subTest(new=new):
                changed = source.replace(old, new, 1)
                self.assertNotEqual(changed, source)
                self.assertNotIn(clause, self.said(function, changed, loops))

    def test_a_length_that_counts_the_steps(self):
        self.check("merge", self.MERGE, "(length now.out ≡ now.i + now.j)", (
            ("            i += 1;\n", "            i += 2;\n"),
            ("            i += 1;\n", ""),
            ("            j += 1;\n", "            j += 1;\n            j += 1;\n"),
            ("let mut i = 0;", "let mut i = 1;"),
            ("    out\n}", "    out.pop();\n    out\n}"),
            ("Vec::new();\n", "Vec::new();\n    out.push(0);\n"),
            ("            out.push(b[j]);\n", "")))
        self.assertIn("(now.j ≤ length now.b.now)", self.said("merge", self.MERGE))
        late = self.MERGE.replace("    let mut j = 0;\n", "").replace("    while i < a.len() {",
                                                                  "    let mut j = 0;\n    while i < a.len() {")
        self.assertNotIn("length now.out", self.said("merge", late))
        either = self.MERGE.replace("j < b.len()", "j < b.len() || true")
        self.assertNotIn("now.j ≤ length", self.said("merge", either))
        shorter = self.MERGE.replace("    while i < a.len() {", "    a = &a[1..];\n    while i < a.len() {")
        self.assertNotIn("now.i ≤ length", self.said("merge", shorter))

    def test_two_ends(self):
        pairs = "get_elem? now.s.now i ≡ get_elem? now.s.now j"
        self.check("palindrome", self.ENDS, "(now.lo + now.hi + 1 ≡ length now.s.now)", (
            ("let mut lo = 0;", "let mut lo = 1;"),
            ("s.len() - 1;", "s.len();"),
            ("        lo += 1;\n", "        lo += 2;\n"),
            ("        hi -= 1;\n", "        if lo > 1 {\n            hi -= 1;\n        }\n"),
            ("        hi -= 1;\n", "        if lo > 1 {\n            break;\n        }\n        hi -= 1;\n"),
            ("    while", "    hi = 1;\n    while"),
            ("s: &[u8]", "s: Vec<u8>")))
        self.check("palindrome", self.ENDS, pairs, (
            ("s[lo] != s[hi]", "s[lo] == s[hi]"),
            ("            return false;\n", "            seen = true;\n"),
            ("        if s[lo] != s[hi] {", "        lo += 0;\n        if s[lo] != s[hi] {"),
            ("        if s[lo] != s[hi] {", "        if lo == 0 {\n        } else if s[lo] != s[hi] {")))

    def test_a_set_of_what_was_walked(self):
        source = """pub fn f(xs: &[u32]) -> bool {
    let mut seen = HashSet::new();
    for &x in xs {
        if !seen.insert(x) {
            return true;
        }
    }
    false
}
"""
        self.check("f", source, "has now.seen (eqb v) ≡ true", (
            ("if !seen.insert(x)", "if seen.insert(x)"),
            ("if !seen.insert(x)", "if !seen.insert(x + 1)"),
            ("            return true;\n", "            n += 1;\n"),
            ("        if !seen", "        if x == 0 {\n            continue;\n        }\n        if !seen"),
            ("    for &x", "    seen.insert(0);\n    for &x"),
            ("xs: &[u32]", "xs: &[String]"),
            ("HashSet::new()", "start()")))

    def test_a_search_after_a_sort(self):
        source = "fn f(mut v: Vec<u32>, k: u32) -> bool {\n    v.sort();\n    v.binary_search(&k).is_ok()\n}\n"
        goals = [("f", {"name": "returns", "text": "item_at v i ≢ Some k"}, "src/lib.rt")]
        self.assertIn("absent_after_sort", cargo_rattle.search_hints(goals, source, "")[0])
        self.assertEqual(cargo_rattle.search_hints(goals, source.replace("    v.sort();\n", ""), ""), [])
        self.assertEqual(cargo_rattle.search_hints(goals, source.replace("v.sort()", "v.sort_by_key(key)"), ""), [])
        self.assertEqual(cargo_rattle.search_hints(goals, source, "use absent_after_sort"), [])
        other = [("f", {"name": "returns", "text": "item_at v i ≡ Some k"}, "src/lib.rt")]
        self.assertEqual(cargo_rattle.search_hints(other, source, ""), [])

    def test_no_pairs_where_the_step_comes_first(self):
        steps = "        lo += 1;\n        hi -= 1;\n"
        after = self.ENDS.replace(steps, "").replace("        if s[lo] != s[hi] {", steps + "        if s[lo] != s[hi] {")
        self.assertNotEqual(after, self.ENDS)
        said = self.said("palindrome", after)
        self.assertIn("now.lo + now.hi + 1", said)
        self.assertNotIn("get_elem?", said)

    def test_what_the_calls_keep(self):
        clause = "loop-self = λ now. now.self.old.count ≤ now.self.old.limit;"
        self.check("impl-Counter-many", self.TICKS, clause, (
            ("ensures keeps { self.new.count ≤ self.new.limit }", "ensures keeps { self.new.count ≤ 9 }"),
            ("            self.tick();\n", "            self.tick();\n            self.count += 1;\n"),
            ("        for _", "        self.limit = 0;\n        for _"),
            ("    {\n    }\n", "    {\n    }\n\n    fn tick(&mut self) {}\n")),
            [("impl-Counter-many", ["self"])])

    def test_two_ends_swapped_inwards(self):
        source = """pub fn f(v: &mut Vec<u32>) {
    let n = v.len();
    for i in 0..n / 2 {
        v.swap(i, n - 1 - i);
    }
}
"""
        self.check("f", source, "Mirrored now.i now.v-initial.old now.v.old", (
            ("n - 1 - i", "n - 2 - i"),
            ("0..n / 2", "0..n"),
            ("0..n / 2", "1..n / 2"),
            ("v.swap(i, ", "v.swap(k, "),
            ("        v.swap", "        if i > 0 {\n            continue;\n        }\n        v.swap"),
            ("    for", "    v.push(0);\n    for"),
            ("    for", "    let n = 4;\n    for"),
            ("v: &mut Vec<u32>", "v: &mut [u32; 4]")))

    def test_a_sum_of_bounded_elements(self):
        source = """pub fn f(xs: &[u32]) -> u64
    requires { (i x : \u2115) \u2192 item_at xs.now i \u2261 Some x \u2192 x \u2264 100 }
{
    let mut sum: u64 = 0;
    for &x in xs {
        sum = sum.saturating_add(x as u64);
    }
    sum
}
"""
        clause = "(now.sum \u2264 100 * (length now.xs.now - length now.x-iterator))"
        self.check("f", source, clause, (
            ("x \u2264 100 }", "x \u2264 100 + i }"),
            ("x \u2264 100 }", "100 \u2264 x }"),
            ("sum: u64 = 0", "sum: u64 = 7"),
            ("add(x as u64)", "add(x as u64 * 2)"),
            ("add(x as u64)", "add(1)"),
            ("    for &x", "    sum += 1;\n    for &x"),
            ("for &x in xs", "for &x in ys")))
        self.assertIn(clause, self.said("f", source.replace("sum = sum.saturating_add(x as u64);", "sum += x as u64;")))

    def test_bits_counted_while_halving(self):
        source = """pub fn f(mut x: u32) -> u32 {
    let mut count = 0;
    while x != 0 {
        count += x & 1;
        x >>= 1;
    }
    count
}
"""
        clause = "(now.x + 1) * 2 ^ now.count \u2264 2 ^ 32"
        self.check("f", source, clause, (
            ("x & 1;", "1;"),
            ("        count += x & 1;\n        x >>= 1;\n", "        x >>= 1;\n        count += x & 1;\n"),
            ("x >>= 1", "x >>= 2"),
            ("count = 0", "count = 1"),
            ("    while", "    x |= 1;\n    while"),
            ("mut x: u32", "mut x: i32")))

    def test_no_order_is_asked_where_the_contract_has_none(self):
        source = "fn f(v: &mut Vec<u32>) {\n    for i in 0..3 {\n        v.swap(i, 2 - i);\n    }\n}\n"
        self.assertNotIn("Perm", self.said("f", source))

    def test_the_derive_of_a_value_that_is_lost(self):
        lines = ["pub enum Door {", "    Open,", "}", "pub fn f(door: Door) {", "}"]
        text = ["error[lost-value]: a value that can't be dropped is lost here\n  --> src/lib.rt:5:1\n"
                "note: the value is at src/lib.rt:4:10\n"]
        said = cargo_rattle.lost_value_hints(text, lambda path: lines)
        self.assertIn("`#[derive(Drop)]` above `enum Door`", said[0])
        self.assertEqual(cargo_rattle.lost_value_hints(text, lambda path: ["#[derive(Drop)]"] + lines[:0] + lines), [])
        self.assertEqual(cargo_rattle.lost_value_hints(text, lambda path: ["", "", "", "pub fn f(door: Other) {"]), [])


class FirstDay(unittest.TestCase):
    """What somebody from Rust writes in the first minutes, and what the compiler said of it."""

    def said(self, text, source):
        return cargo_rattle.first_day_hints([text], lambda path: source.split("\n"))

    def error(self, message, line, column=1):
        return "error: %s\n --> src/main.rt:%d:%d\n\nfound 1 error\n" % (message, line, column)

    def test_a_boxed_error_as_main_returns_it(self):
        source = 'fn main() -> Result<(), Box<dyn std::error::Error>> {\n    let n: u32 = "7".parse()?;\n}'
        dyn = self.error("`Result<(), Box<dyn Display + Debug + Error>>` doesn't implement `Termination`, since `dyn "
                         "Display + Debug + Error` doesn't implement `DynDrop`", 1, 14)
        asked = self.error("an associated type here isn't the type that is needed", 2, 18)
        for text, why in ((dyn + asked, "Rattle drops a boxed value"), (asked, "`?` turns an error")):
            said = self.said(text, source)
            self.assertEqual(len(said), 1, said)
            self.assertIn("help: src/main.rt:1: write `Box<dyn std::error::Error + Drop>` in place of "
                          "`Box<dyn std::error::Error>`: " + why, said[0])
        sends = source.replace("Error>>", "Error + Send + Sync>>")
        self.assertIn("`Box<dyn std::error::Error + Send + Sync + Drop>`", self.said(dyn, sends)[0])
        self.assertEqual(self.said(dyn + asked, source.replace("Error>>", "Error + Drop>>")), [])
        self.assertEqual(self.said(asked, source.replace("()?", "()")), [])

    def test_a_type_of_your_own_that_nothing_drops(self):
        lost = ("error[lost-value]: a value that can't be dropped is lost here\n  --> src/main.rt:6:1\n"
                "note: the value is at src/main.rt:5:9\n")
        source = "#[derive(Clone)]\nstruct C {}\n\nfn main() {\n    let mut c = C::new();\n}"
        self.assertEqual(self.said(lost, source), [
            "help: in src/main.rt, add `Drop` to the `#[derive(..)]` above `struct C`, if the value may be thrown away: Rattle does not drop a value by "
            "itself unless its type has `Drop`"])
        self.assertIn("write `#[derive(Drop)]` above `struct C`",
                      self.said(lost, source.replace("#[derive(Clone)]", "// one"))[0])
        self.assertEqual(self.said(lost, source.replace("Clone", "Clone, Drop")), [])
        self.assertEqual(self.said(lost, source.replace("C::new()", "other()")), [])
        several = source.replace("let mut c = C::new();", "let mut v = vec![\n        C { },\n    ];")
        self.assertIn("above `struct C`", self.said(lost, several)[0])
        self.assertEqual(self.said(lost, several.replace("vec![", "one();")), [])
        boxes = source.replace("let mut c = C::new();", "let v: Vec<Box<dyn Shape>> = vec![];")
        self.assertIn("write `dyn Shape + Drop`", self.said(lost, boxes)[0])
        ended = self.error("`Result<(), E>` doesn't implement `Termination`, since `E` doesn't implement `Drop`", 2)
        self.assertEqual(self.said(ended, "#[derive(Debug)]\nenum E {}"), [
            "help: in src/main.rt, add `Drop` to the `#[derive(..)]` above `enum E`, if the value may be thrown away"])

    def test_a_name_that_only_the_rust_dialect_has(self):
        gone = self.error("nothing named `mpsc` is in scope", 1, 16)
        said = self.said(gone, "use std::sync::mpsc;")
        self.assertEqual(len(said), 1, said)
        self.assertIn("`#![dialect(Rust)]` at the top of the crate's root file", said[0])
        self.assertEqual(self.said(gone, "use other::mpsc;"), [])
        self.assertEqual(self.said(gone.replace("mpsc", "mpmc"), "use std::sync::mpmc;"), [])

    def test_a_rust_crate_used_from_a_rattle_file(self):
        io = self.error("the function around this uses `http::response::impl-Response::text`, which may do any IO", 1)
        said = self.said(io + io, "    Response::text(200, b)")
        self.assertEqual(len(said), 1, said)
        self.assertIn("put the code that calls it into `src/main.rs`", said[0])
        self.assertEqual(self.said(io.replace("http::response", "std::io"), "    x();"), [])
        self.assertEqual(self.said(io.replace("main.rt", "main.rs"), "    x();"), [])
        gone = self.error("nothing named `PoisonError` is in scope", 1, 29)
        said = self.said(gone, "use std::sync::{Mutex, PoisonError};")
        self.assertIn("leave out `PoisonError`", said[0])
        self.assertEqual(self.said(gone.replace("main.rt", "main.rs"), "use std::sync::PoisonError;"), [])

    def test_an_unwrap_that_has_nothing_to_unwrap(self):
        line = "    thread::spawn(move || *m.lock().unwrap() += 1).join().unwrap();"
        for guard in ("MutexGuard", "RwLockReadGuard", "RwLockWriteGuard"):
            said = self.said(self.error("`%s<u32>` has no method `unwrap` in scope" % guard, 1), line)
            self.assertEqual(len(said), 1, said)
            self.assertIn("the lock gives the guard itself", said[0])
        for value in ("()", "u32"):
            said = self.said(self.error("`%s` has no method `unwrap` in scope" % value, 1), line)
            self.assertEqual(len(said), 1, said)
            self.assertIn("`join()` gives the thread's value itself", said[0])
        self.assertEqual(self.said(self.error("`u32` has no method `unwrap` in scope", 1), "    n.unwrap();"), [])


class FirstDayInACheck(Base):
    def test_check_says_it_below_the_compilers_words(self):

        def fake(command, cwd):
            return 1, "", ("error: `MutexGuard<u32>` has no method `unwrap` in scope\n --> src/main.rt:2:22\n\n"
                           "found 1 error\n")

        folder = self.project()
        write(folder / "src/main.rt", "fn main() {\n    let g = m.lock().unwrap();\n}\n")
        with mock.patch.object(cargo_rattle, "run_compiler", fake):
            err = self.run_in(folder, "check", "--compiler", str(self.compiler))[2]
        said = "help: src/main.rt:2: here the lock gives the guard itself"
        self.assertIn(said, err)
        self.assertGreater(err.index(said), err.index("found 1 error"))


class MethodPassedByName(unittest.TestCase):
    SAID = ("no proof can be generated yet for a call that needs a bound between lifetimes which the function's trait "
            "doesn't have; write the bound in the trait")

    def test_a_closure_is_named_where_a_method_is_passed(self):
        text = message(self.SAID, "    let s: &[&u8] = m.map_or(&[], Vec::as_slice);")
        self.assertEqual(summary(text), "summary: src/lib.rt:3: no proof yet for a function passed by its name where "
                                        "the types hold references.\nhelp: pass a closure that calls it, "
                                        "`|x| Vec::as_slice(x)`.")

    def test_none_where_no_function_is_passed_by_name(self):
        for source in ("    lasting(a, b)", "    Vec::as_slice(v)", "    t.hold::<u8>(x)"):
            with self.subTest(source):
                self.assertEqual(summary(message(self.SAID, source)), "")


class ClauseNames(unittest.TestCase):
    def test_a_clause_is_called_by_the_name_that_the_code_gives_it(self):
        self.assertEqual(cargo_rattle._bb_what("returns-clause-free", ""), "the `ensures free`")
        self.assertEqual(cargo_rattle._bb_what("returns", ""), "the `ensures`")


if __name__ == "__main__":
    unittest.main()
