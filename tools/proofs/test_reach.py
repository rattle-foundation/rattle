# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of reach.py with made-up trees: python3 -m unittest discover -s tools/proofs"""
import unittest
import reach

TREE = ["rattle/MODULE.bazel", "rattle/BUILD.bazel", "rattle/library/std/BUILD.bazel", "rattle/library/std/src/lib.rt",
        "rattle/compiler/BUILD.bazel", "rattle/compiler/lemmas/BUILD.bazel", "rattle/compiler/lemmas/x.antt",
        "rattle/tests/programs/bare/BUILD.bazel", "rattle/tests/programs/bare/src/main.rt",
        "stack/http/MODULE.bazel", "stack/http/BUILD.bazel", "stack/http/src/head.rt", "stack/http/proofs/Lib.antt",
        "stack/crypto/MODULE.bazel", "stack/crypto/BUILD.bazel", "stack/crypto/tls/BUILD.bazel", "stack/crypto/tls/src/lib.rt",
        "stack/crypto/tls/proofs/Lib.antt", "stack/server/src/lib.rs", "x86-model/Foo.lean", "antt/Cargo.toml"]
BUILD_DIRS = {p.rsplit("/", 1)[0] for p in TREE if p.endswith("BUILD.bazel")}


def plan(*changed, full=None):
    return reach.make_plan(list(changed), TREE, lambda d: d in BUILD_DIRS, full)


class Workspaces(unittest.TestCase):
    def test_found_rattle_first(self):
        self.assertEqual(reach.workspaces(TREE), ["rattle", "stack/crypto", "stack/http"])

    def test_a_module_deep_inside_rattle_is_not_a_workspace(self):
        self.assertEqual(reach.workspaces(["rattle/MODULE.bazel", "rattle/tests/packages/x/MODULE.bazel"]), ["rattle"])


class Selection(unittest.TestCase):
    def test_a_stack_proof_file_selects_its_package_only(self):
        p = plan("stack/http/proofs/Lib.antt")
        self.assertEqual(p.packages["stack/http"], {""})
        self.assertEqual(p.packages["stack/crypto"], set())
        self.assertEqual(p.packages["rattle"], set())
        self.assertFalse(p.full)

    def test_nested_package_is_the_nearest_build_file(self):
        p = plan("stack/crypto/tls/src/lib.rt")
        self.assertEqual(p.packages["stack/crypto"], {"tls"})

    def test_a_rattle_file_reaches_stack_through_at_rattle(self):
        p = plan("rattle/library/std/src/lib.rt")
        self.assertEqual(p.rattle_packages, {"library/std"})
        q, _ = reach.selection_queries(p, "stack/http")
        self.assertIn("@rattle//library/std:*", q)
        self.assertIn("kind('rule', rdeps(//..., set(", q)
        q, _ = reach.selection_queries(p, "rattle")
        self.assertTrue(q.startswith("tests(rdeps(//..., set(//library/std:*"))

    def test_nothing_reached_is_none_not_everything(self):
        p = plan("stack/server/src/lib.rs")
        self.assertFalse(p.selects_anything())
        q, everything = reach.selection_queries(p, "stack/http")
        self.assertIsNone(q)
        self.assertTrue(everything)
        self.assertEqual(p.left_out[0][0], "stack/server/src/lib.rs")

    def test_global_files_select_everything(self):
        for path in ("rattle/MODULE.bazel", "rattle/bazel/rules.bzl", "antt/crates/antt/src/main.rs", "x86-model/Foo.lean", "stack/http/foo.bzl"):
            p = plan(path)
            self.assertEqual(set(p.full), {"rattle", "stack/crypto", "stack/http"}, path)

    def test_a_workspace_file_widens_only_that_workspace(self):
        p = plan("stack/http/MODULE.bazel")
        self.assertEqual(set(p.full), {"stack/http"})

    def test_docs_and_tools_are_left_out_with_a_reason(self):
        p = plan("README.md", "docs/ci.md", "tools/ci/plan.py", "antt/docs/x.md", "stack/README.md", ".github/workflows/ci.yml")
        self.assertFalse(p.selects_anything())
        self.assertEqual(len(p.left_out), 6)
        self.assertTrue(all(why for _, why in p.left_out))

    def test_an_unknown_place_inside_a_workspace_without_a_package_is_left_out_loudly(self):
        p = reach.make_plan(["stack/http/loose.txt"], TREE, lambda d: False)
        self.assertEqual(p.left_out, [("stack/http/loose.txt", "in no Bazel package of stack/http")])

    def test_everything_requested(self):
        p = plan(full="all asked")
        q, everything = reach.selection_queries(p, "stack/crypto")
        self.assertEqual(q, everything)

    def test_no_workspace_in_the_tree_selects_nothing_and_says_so(self):
        p = reach.make_plan(["a/b.rt"], ["a/b.rt"], lambda d: False)
        self.assertFalse(p.selects_anything())
        self.assertIn("no workspace", p.left_out[0][1])

    def test_verdicts_is_built_when_the_compiler_changes_or_everything_is_selected(self):
        self.assertEqual(reach.built_not_tested(plan("rattle/compiler/lemmas/x.antt"), "rattle"), ["//compiler:verdicts"])
        self.assertEqual(reach.built_not_tested(plan("rattle/MODULE.bazel"), "rattle"), ["//compiler:verdicts"])
        self.assertEqual(reach.built_not_tested(plan("rattle/library/std/src/lib.rt"), "rattle"), [])
        self.assertEqual(reach.built_not_tested(plan("rattle/compiler/lemmas/x.antt"), "stack/http"), [])


if __name__ == "__main__":
    unittest.main()
