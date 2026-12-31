# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Check the measurement against small graphs and real Git merges."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proof_reuse as reuse  # noqa: E402


BUILD = {
    "rattle/MODULE.bazel": "",
    "rattle/BUILD.bazel": "",
    "rattle/a/BUILD.bazel": 'rattle_library(name="a")',
    "rattle/b/BUILD.bazel": 'rattle_library(name="b", deps=["//a"])',
    "rattle/c/BUILD.bazel": 'sh_test(name="c", data=["//b:b"])',
    "rattle/lone/BUILD.bazel": 'load("//a:rules.bzl", "sh_test")\nsh_test(name="lone")',
    "rattle/compiler/BUILD.bazel": 'test_suite(name="proved", tests=["//c:c", "//d:d"])',
    "rattle/d/BUILD.bazel": 'theorem_test(name="d", tags=["manual"])',
    "stack/http/MODULE.bazel": "",
    "stack/http/BUILD.bazel": 'rattle_library(name="head", deps=["@rattle//b"])',
    "stack/test.sh": 'CRATES=(\n  "a:a:"\n  "b:b:a"\n  "c:c:b"\n  "d:d:"\n)\n',
    "antt/Cargo.toml": '[workspace]\nmembers = ["crates/*"]',
    "antt/crates/a/Cargo.toml": '[package]\nname = "a"',
    "antt/crates/b/Cargo.toml": '[package]\nname = "b"\n[dev-dependencies]\na = { path = "../a" }',
    "antt/crates/c/Cargo.toml": '[package]\nname = "c"\n[dependencies]\nb = { path = "../b" }',
    "antt/crates/d/Cargo.toml": '[package]\nname = "d"',
    ".github/workflows/ci.yml": "run: ./target/release/antt check lib\n  ./target/release/antt check lib > warm",
}


def compare(*paths):
    return reuse.compare(set(BUILD), BUILD, paths)


class Graph(unittest.TestCase):
    def test_transitive_package_reaches_suite_and_other_workspace(self):
        g = compare("rattle/a/data")["groups"]
        self.assertEqual(g["bazel_proofs"], {"units": 3, "reused": 1, "coarse": 0})
        self.assertEqual(g["bazel_tests"]["reused"], 1)

    def test_whole_tree_reader_in_an_unrelated_package(self):
        label = reuse.remote.NEEDS_TREE[0]
        build = "rattle/" + label[2:].split(":")[0] + "/BUILD.bazel"
        texts = {**BUILD, build: 'printing_test(name="roundtrip", in_source=True)'}
        result = reuse.compare(set(texts), texts, ["rattle/lone/new.rt"])
        self.assertEqual(result["groups"]["bazel_tests"]["reused"], 0)

    def test_leaf_and_unrelated_rule_load(self):
        g = compare("rattle/lone/input")["groups"]
        self.assertEqual(g["bazel_tests"]["reused"], 0)
        self.assertEqual(g["bazel_proofs"]["reused"], 3)

    def test_link_to_a_directory_reaches_its_consumers(self):
        links = {"rattle/lone/data": "assets/folder", "assets/folder": "elsewhere"}
        groups = reuse.compare(set(BUILD), BUILD, ["elsewhere/input"], links)["groups"]
        self.assertEqual(groups["bazel_tests"]["reused"], 0)

    def test_reverse_crate_edges(self):
        for path, kind in (("antt/crates/a/src/lib.rs", "antt_crates"), ("stack/a/src/lib.rs", "stack_crates")):
            self.assertEqual(compare(path)["groups"][kind], {"units": 4, "reused": 1, "coarse": 0})

    def test_inputs_outside_the_crate_trees(self):
        texts = {**BUILD, "stack/test.sh": BUILD["stack/test.sh"].replace("a:a:", "http:a:"),
                 "antt/crates/a/Cargo.toml": '[package]\nname = "antt-cli"'}
        for path, group in [("docs/templates/project-yaml/TODO.yaml", "antt_crates"),
                            ("rattle/examples/http/grammar/src/Cases.antt", "stack_crates"),
                            ("rattle/examples/http/grammar/src/Grammar.antt", "stack_crates")]:
            with self.subTest(path=path):
                g = reuse.compare(set(texts), texts, [path])["groups"][group]
                self.assertEqual(g, {"units": 4, "reused": 1, "coarse": 1})

    def test_global_inputs(self):
        for path in ("antt/crates/a/src/lib.rs", "antt/lib/src/Std.antt", "rattle/compiler/source.rt",
                     "rattle/library/core/lib.rt", "rattle/tests/defs.bzl", "x86-model/Model.lean",
                     "rattle/gone/BUILD.bazel", "tools/ci/compiler.json"):
            with self.subTest(path=path):
                result = compare(path)["groups"]
                self.assertEqual(result["bazel_tests"]["reused"] + result["bazel_proofs"]["reused"], 0)

    def test_configuration_and_warm_run(self):
        result = compare(".github/workflows/ci.yml")
        self.assertEqual(result["reused"], 0)
        self.assertEqual(result["groups"]["antt_checks"]["units"], 1)

    def test_bazel_variants_and_globs(self):
        text = """
program_test(name="p", optimize_too=True)
program_test(name="q", o3=True, input="in")
program_test(name="r", loopback=True)
program_test(name="s", tags=["manual"])
antt_library(name="lib")
[errors_test(name=src) for src in glob(["**/*.rt"], exclude=["ignore.rt"])]
[program_test(name=n, interpret=n != "skip") for n in ["first", "skip"]]
"""
        self.assertEqual(reuse.package(text, ("a.rt", "b/c.rt", "ignore.rt", "a.rs"), False)[1],
                         5 + 1 + 1 + 0 + 1 + 2 + 5)

    def test_dotted_calls_keep_dependency_labels(self):
        text = 'native.sh_test(name="a", data=["//b:b"])\nsh_test(name="c")'
        for stack in (False, True):
            labels, _, _, direct = reuse.package(text, (), stack)
            self.assertEqual(labels, {"//b:b"})
            if not stack:
                self.assertIn("c", direct)

    def test_unknown_loop_cannot_silently_count_zero(self):
        with self.assertRaises(ValueError):
            reuse.package("[sh_test(name=x) for x in generated()]", (), False)

    def test_summary_weights_each_merge_equally(self):
        result = reuse.summary([{"units": n, "reused": r, "coarse": 0} for n, r in [(4, 1), (1, 1), (2, 1)]])
        self.assertEqual((result["min"], result["median"], result["max"]), (0.25, 0.5, 1))
        self.assertAlmostEqual(result["mean"], 7 / 12)
        self.assertEqual(result["reused"], 3)


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        for path, text in BUILD.items():
            self.write(path, text)
        self.commit("base")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        "-c", "commit.gpgsign=false", *args], cwd=self.root).decode().strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)

    def merge(self, branch, path, text):
        self.git("checkout", "-qb", branch)
        self.write(path, text)
        self.commit(branch)
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", branch, branch)
        return self.git("rev-parse", "HEAD")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", reuse.__file__, *args], cwd=self.root, capture_output=True,
                              encoding="utf-8")

    def test_each_merge_uses_its_own_tree_and_first_parent(self):
        first = self.merge("one", "docs/café space/notes.md", "notes")
        self.write("rattle/compiler/changed.rt", "between merges")
        self.commit("direct change")
        parent = self.git("rev-parse", "HEAD")
        last = self.merge("two", "rattle/new/BUILD.bazel", 'sh_test(name="new")')
        self.write("rattle/c/BUILD.bazel", "invalid checkout!")
        result = self.cli("--merges", "2", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(self.cli("--merges", "2").stdout, reuse.markdown(report) + "\n")
        new, old = report["merges"]
        self.assertEqual((new["merge"], new["parent"], old["merge"]), (last, parent, first))
        self.assertEqual(new["units"], old["units"] + 1)
        self.assertEqual(old["units"], old["reused"])
        self.assertEqual(old["category"], "docs/tools")  # a quoted name would be "other"
        self.assertEqual(new["reused"], old["units"])
        md = self.cli("--ref", first, "--merges", "1")
        self.assertEqual(md.returncode, 0, md.stderr)
        self.assertIn("| Merge | Parent |", md.stdout)
        self.assertIn(first[:12], md.stdout)
        self.assertNotIn(last[:12], md.stdout)

    def test_committed_crlf_stack_script(self):
        self.git("config", "core.autocrlf", "false")
        path = "stack/test.sh"
        script = BUILD[path].replace("\n", "\r\n")
        self.merge("crlf", path, script)
        self.assertEqual(reuse.git(self.root, "show", "HEAD:" + path), script.encode())
        result = self.cli("--merges", "1", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        stack = json.loads(result.stdout)["merges"][0]["groups"]["stack_crates"]
        self.assertEqual(stack, {"units": 4, "reused": 0, "coarse": 0})

    def test_short_or_invalid_window_is_an_error(self):
        self.assertIn("need 50 merges", self.cli().stderr)
        self.assertNotEqual(self.cli("--merges", "0").returncode, 0)
