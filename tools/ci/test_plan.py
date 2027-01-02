# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""plan.py: a change selects what it can break, and when unsure, everything."""
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan as P  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GRAPH = {
    "core": ("antt/crates/core", set()),
    "elab": ("antt/crates/elab", {"core"}),
    "cli": ("antt/crates/cli", {"elab"}),
    "lone": ("antt/crates/lone", set()),
    "judge": ("antt/kernels/judge", set()),
    "proved": ("antt/kernels/proved", {"judge"}),
    "proved-kernel": ("antt/kernels/proved/kernel", {"proved"}),
}
TIMINGS = {"antt": {"core": 100.0, "elab": 600.0, "cli": 50.0, "lone": 20.0}}


def plan(files, event="pull_request", graph=GRAPH, timings=TIMINGS, root=ROOT, draft=False, pinned=False):
    """`pinned=False`: whatever tools/ci/compiler.json says today, a plan is tested as if no compiler were pinned."""
    return P.build(files, event, graph, root=root, timings=timings, draft=draft, pinned=pinned)


class Selection(unittest.TestCase):
    def test_a_crate_change_reaches_the_crates_built_on_it_and_no_others(self):
        self.assertEqual(plan(["antt/crates/core/src/lib.rs"])["antt"]["crates"], ["cli", "core", "elab"])
        self.assertEqual(plan(["antt/crates/cli/src/main.rs"])["antt"]["crates"], ["cli"])
        self.assertEqual(plan(["antt/crates/lone/src/lib.rs"])["antt"]["crates"], ["lone"])

    def test_the_deepest_crate_folder_wins(self):
        self.assertEqual(plan(["antt/kernels/proved/kernel/src/lib.rs"])["antt"]["crates"], ["proved-kernel"])
        self.assertEqual(plan(["antt/kernels/proved/src/lib.rs"])["antt"]["crates"], ["proved", "proved-kernel"])

    def test_the_build_inputs_of_antt_select_every_crate(self):
        for f in ("antt/Cargo.lock", "antt/Cargo.toml", "antt/rust-toolchain.toml", "antt/tools/cfg/a.toml", "antt/devloop.sh"):
            p = plan([f])
            self.assertTrue(p["antt"]["all"], f)
            self.assertEqual(p["antt"]["crates"], sorted(GRAPH), f)

    def test_antt_data_selects_every_crate_and_the_library_check(self):
        for f in ("antt/lib/std/Nat.antt", "antt/fixtures/accept/a.antt", "antt/mathlib/x.antt"):
            p = plan([f])
            self.assertTrue(p["antt"]["all"] and p["antt"]["lib"], f)

    def test_the_reference_mounts_and_their_source_select_the_library_check_only(self):
        for f in ("rattle/reference/mounts/generate.sh", "rattle/reference/mounts/syntax_types/src/Lib.antt",
                  "rattle/compiler/limits/src/lib.rt", "rattle/compiler/backend/x86/assembler/src/instruction.rt"):
            p = plan([f])
            self.assertTrue(p["antt"]["lib"], f)
            self.assertFalse(p["antt"]["all"], f)
            self.assertEqual(p["antt"]["crates"], [], f)
        self.assertFalse(plan(["rattle/compiler/limits/BUILD.bazel"])["antt"]["lib"])

    def test_the_proofs_that_the_proved_kernel_rechecks_select_the_library_check(self):
        for f in ("rattle/logic/semantics/integers/src/Lib.antt", "rattle/reference/antt-project.json",
                  "rattle/compiler/backend/x86/assembler/specs/Assembler.antt"):
            p = plan([f])
            self.assertTrue(p["antt"]["lib"], f)
            self.assertFalse(p["antt"]["run"], f)
            self.assertIn("antt-proofs", p["required"], f)
        for f in ("rattle/logic/README.md", "rattle/compiler/limits/BUILD.bazel"):
            self.assertFalse(plan([f])["antt"]["lib"], f)

    def test_what_the_recheck_script_reads_besides_the_proofs_selects_the_library_check(self):
        for f in ("rattle/bootstrap/proof/src/Arithmetic.antt", "rattle/bootstrap/mounts/generate.sh",
                  "rattle/bootstrap/steps.sh", "x86-model/x86/antt/X86/Init.antt", "x86-model/x86/a.lean",
                  ".github/scripts/recheck_proved.sh"):
            self.assertIn("antt-proofs", plan([f])["required"], f)

    @mock.patch.object(P.unread.Tree, "reached_by", lambda tree, pattern: set())  # by the path alone, not through a link
    def test_the_specs_that_the_mount_generator_takes_from_other_crates_select_the_library_check(self):
        self.assertIn("antt-proofs", plan(["rattle/compiler/base/specs/Text.antt"])["required"])
        sources = (Path(__file__).resolve().parents[2] / "rattle/bootstrap/mounts/sources").read_text("utf-8")
        folders = [words[2] for words in map(str.split, sources.splitlines()) if words[1:2] == ["folder"]]
        self.assertIn("compiler/base", folders)
        for folder in folders:
            for sub in ("specs", "lemmas"):
                self.assertTrue(plan([f"rattle/{folder}/{sub}/X.antt"])["antt"]["lib"], (folder, sub))
        self.assertFalse(plan(["rattle/compiler/base/specs/README.md"])["antt"]["lib"])

    def test_what_a_link_leads_the_recheck_to_selects_the_library_check(self):
        with tempfile.TemporaryDirectory() as folder:
            git = lambda *words, **kw: subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True, **kw).stdout
            git("init", "-q")
            # a link to a folder, a link in that folder to a file, and a link to a link
            for path, target in (("rattle/logic/assertions/src/iris", "../../../third_party/iris"),
                                 ("rattle/third_party/iris/Deep.antt", "../deep/Deep.antt"),
                                 ("rattle/reference/mounts/body/src/Checking.antt", "../../../../compiler/hop/Checking.antt"),
                                 ("rattle/compiler/hop", "body/specs"),
                                 ("rattle/compiler/limits/src/aside", "../../../aside")):
                sha = git("hash-object", "-w", "--stdin", input=target.encode()).decode().strip()
                git("update-index", "--add", "--cacheinfo", "120000,%s,%s" % (sha, path))
            for path in ("rattle/third_party/iris/Assertion.antt", "rattle/third_party/deep/Deep.antt",
                         "rattle/compiler/body/specs/Checking.antt"):
                self.assertIn("antt-proofs", plan([path], root=Path(folder))["required"], path)
            for path in ("rattle/third_party/iris/README.md", "rattle/third_party/other/Other.antt", "rattle/aside/A.antt"):
                self.assertFalse(plan([path], root=Path(folder))["antt"]["lib"], path)

    def test_when_git_cannot_tell_the_links_every_antt_file_of_rattle_selects_the_library_check(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIn("antt-proofs", plan(["rattle/third_party/a/A.antt"], root=Path(folder))["required"])
            for path in ("rattle/compiler/limits/BUILD.bazel", "rattle/benchmarks/everyday/a.antt"):
                self.assertFalse(plan([path], root=Path(folder))["antt"]["lib"], path)

    def test_the_postgres_crate_selects_the_library_check_and_no_antt_test(self):
        for f in ("stack/postgres/src/message.rs", "stack/postgres/src/pool.rs", "stack/postgres/src/framing/src/Frame.antt",
                  "stack/postgres/src/framing/antt-project.json"):
            for event in ("pull_request", "merge_group"):
                p = plan([f], event=event)
                self.assertTrue(p["antt"]["lib"], f)
                self.assertFalse(p["antt"]["run"], f)
                self.assertEqual(p["antt"]["crates"], [], f)
                self.assertIn("antt-proofs", p["required"], f)
                for job in ("stage1-rust", "antt-fast", "antt-shards", "landing", "macos"):
                    self.assertNotIn(job, p["required"], (f, event))
        for f in ("stack/postgres/README.md", "stack/log/src/lib.rs"):
            self.assertFalse(plan([f])["antt"]["lib"], f)

    def test_the_postgres_rule_and_the_quiet_stack_rule_meet_without_taking_from_each_other(self):
        # stack/cargo-rattle is outside every crate and control: no stack job, and no library check either
        p = plan(["stack/cargo-rattle/cargo-rattle"])
        self.assertFalse(p["antt"]["lib"])
        self.assertFalse(p["stack"]["run"])
        # the prose of stack/postgres leaves out the library check, but not its crate's own tests (it is a crate of test.sh)
        p = plan(["stack/postgres/README.md"])
        self.assertFalse(p["antt"]["lib"])
        self.assertTrue(p["stack"]["run"])
        # its source selects both, also beside a change that is quiet
        for files in (["stack/postgres/src/message.rs"], ["stack/cargo-rattle/cargo-rattle", "stack/postgres/src/message.rs"]):
            p = plan(files)
            self.assertTrue(p["antt"]["lib"], files)
            self.assertTrue(p["stack"]["run"], files)
            self.assertIn("antt-proofs", p["required"], files)

    def test_a_change_to_the_checker_or_its_library_requires_the_job_that_checks_the_framing_proof(self):
        for f in ("antt/crates/core/src/lib.rs", "antt/kernels/judge/src/lib.rs", "antt/lib/std/Nat.antt", "antt/Cargo.lock"):
            for event in ("pull_request", "merge_group"):
                self.assertIn("antt-proofs", plan([f], event=event)["required"], (f, event))

    def test_the_everyday_spec_checks_select_the_library_check_and_no_antt_test(self):
        for f in ("rattle/benchmarks/everyday/spec-checks/src/CountWords.antt",
                  "rattle/benchmarks/everyday/spec-checks/src/CountWords/First.antt",
                  "rattle/benchmarks/everyday/spec-checks/src/Lib.antt",
                  "rattle/benchmarks/everyday/spec-checks/antt-project.json"):
            for event in ("pull_request", "merge_group"):
                p = plan([f], event=event)
                self.assertTrue(p["antt"]["lib"], (f, event))
                self.assertFalse(p["antt"]["run"], (f, event))
                self.assertEqual(p["antt"]["crates"], [], (f, event))
                self.assertIn("antt-proofs", p["required"], (f, event))
                for job in ("stage1-rust", "antt-fast", "antt-shards", "landing", "macos"):
                    self.assertNotIn(job, p["required"], (f, event))
        for f in ("rattle/benchmarks/everyday/spec-checks/README.md",
                  "rattle/benchmarks/everyday/README.md",
                  "rattle/benchmarks/everyday/functions/count_words/specs.antt",
                  "rattle/benchmarks/everyday/run.py"):
            self.assertFalse(plan([f])["antt"]["lib"], f)
            self.assertNotIn("antt-proofs", plan([f])["required"], f)

    def test_the_everyday_spec_checks_rule_and_the_unread_rule_meet_without_taking_from_each_other(self):
        from test_unread import make_repo
        root_build = 'genrule(name = "b", srcs = ["build/rattle"], outs = ["r"], cmd = "cp $< $@")\n'
        tmp, root = make_repo({"rattle/BUILD.bazel": root_build, "rattle/benchmarks/everyday/spec-checks/src/CountWords.antt": "1"})
        with tmp:
            p = P.build(["rattle/benchmarks/everyday/spec-checks/src/CountWords.antt"], "pull_request", GRAPH,
                        root=root, timings=TIMINGS, pinned=True, base="HEAD^1")
            self.assertTrue(p["antt"]["lib"])
            self.assertIn("antt-proofs", p["required"])
            self.assertFalse(p["bazel"]["run"])
            self.assertFalse([j for j in p["required"] if j.startswith("rattle-")])
            q = P.build(["rattle/benchmarks/everyday/spec-checks/README.md"], "pull_request", GRAPH,
                        root=root, timings=TIMINGS, pinned=True, base="HEAD^1")
            self.assertFalse(q["antt"]["lib"])
            self.assertNotIn("antt-proofs", q["required"])
            self.assertFalse(q["bazel"]["run"])

    def test_a_file_in_antt_that_no_crate_holds_selects_every_crate(self):
        self.assertTrue(plan(["antt/something-new/x.rs"])["antt"]["all"])

    def test_antt_prose_selects_no_test(self):
        p = plan(["antt/docs/a.md", "antt/README.md"])
        self.assertFalse(p["antt"]["run"])
        self.assertEqual(p["antt"]["crates"], [])

    def test_a_path_no_rule_knows_selects_everything(self):
        p = plan(["something/new.bin"])
        self.assertTrue(p["full"] and p["antt"]["all"] and p["stack"]["all"] and p["bazel"]["all"])
        self.assertEqual(p["lean"], sorted(P.MODELS))
        self.assertIn("no rule for something/new.bin", p["reasons"])

    def test_an_unreadable_graph_selects_everything(self):
        p = P.build(["antt/crates/core/src/lib.rs"], "pull_request", None, root=ROOT, timings={})
        self.assertTrue(p["full"])
        self.assertTrue(p["antt"]["all"])

    def test_the_release_scripts_run_the_scripts_job(self):
        for path in ("rattle/bootstrap/release/winget.py", "rattle/bootstrap/release/test_winget.py", "rattle/bootstrap/release.sh"):
            with self.subTest(path=path):
                self.assertTrue(plan([path])["scripts"])

    def test_docs_only_changes_select_no_heavy_job(self):
        p = plan(["README.md", "docs/a.md", "LICENSE", "rfcs/0001.md"])
        self.assertEqual(p["required"], P.ALWAYS)
        self.assertFalse(p["full"])

    def test_a_change_to_ci_requires_its_controls(self):
        for f in (".github/workflows/ci.yml", "tools/ci/plan.py", "tools/check.py", "tools/ci/compiler.json"):  # the last holds no planted bug
            self.assertIn("ci-controls", plan([f])["required"], f)

    def test_a_change_to_a_file_with_planted_bugs_or_to_their_tests_requires_the_controls(self):
        for f in ("stack/cargo-rattle/cargo-rattle", "stack/cargo-rattle/tests/test_check_watch.py", "tools/contracts/library.py"):
            self.assertIn("ci-controls", plan([f])["required"], f)
        for f in ("stack/cargo-rattle/README.md", "stack/log/src/lib.rs", "rattle/benchmarks/everyday/test_run.py"):  # tools/proofs has a test_run.py too
            self.assertNotIn("ci-controls", plan([f])["required"], f)

    def test_the_quick_tier_is_what_fits_the_budget_and_the_rest_waits_for_stage_two(self):
        p = plan(["antt/Cargo.lock"])["antt"]
        # 20 + 50 + 100 s and 5 s for each of the three never timed; elab (600 s) does not fit
        self.assertEqual(p["fast"], ["cli", "core", "judge", "lone", "proved", "proved-kernel"])
        self.assertEqual(p["slow"], ["elab"])

    def test_crates_that_were_never_timed_are_not_free(self):
        graph = {f"c{i}": (f"antt/crates/c{i}", set()) for i in range(100)}
        p = plan(["antt/Cargo.lock"], graph=graph, timings={"antt": {"c0": 1.0}})["antt"]
        self.assertTrue(p["slow"], "a hundred unmeasured crates all fit the quick tier")
        self.assertLess(len(p["fast"]), 100)

    def test_with_no_timings_at_all_nothing_is_quick(self):
        # the first real run put the whole antt suite into the first stage
        graph = {"a": ("antt/crates/a", set()), "b": ("antt/crates/b", {"a"})}
        p = plan(["antt/Cargo.lock"], graph=graph, timings={})["antt"]
        self.assertEqual((p["fast"], p["slow"]), ([], ["a", "b"]))

    def test_every_affected_crate_is_in_exactly_one_tier(self):
        for f in ("antt/Cargo.lock", "antt/crates/core/a.rs", "antt/kernels/judge/a.rs"):
            p = plan([f])["antt"]
            self.assertEqual(sorted(p["fast"] + p["slow"]), p["crates"], f)
            self.assertFalse(set(p["fast"]) & set(p["slow"]), f)


class Stack(unittest.TestCase):
    def test_a_pull_request_runs_the_controls_of_the_crates_it_reaches(self):
        p = plan(["stack/log/src/lib.rs"])["stack"]
        self.assertTrue(p["run"] and p["controls"])
        self.assertFalse(p["all"])
        self.assertIn("log", p["tests"])
        self.assertIn("log", p["crates"])
        self.assertLess(len(p["crates"]), 30)

    def test_the_merge_queue_runs_every_control_when_stack_changed(self):
        p = plan(["stack/log/src/lib.rs"], event="merge_group")["stack"]
        self.assertTrue(p["all"] and p["controls"])
        self.assertEqual(p["crates"], [])

    def test_the_merge_queue_runs_none_when_stack_did_not_change(self):
        self.assertFalse(plan(["README.md"], event="merge_group")["stack"]["run"])

    def test_a_shared_file_runs_everything(self):
        self.assertTrue(plan(["stack/test.sh"])["stack"]["all"])

    def test_a_change_that_only_adds_a_control_runs_the_controls_of_its_crate(self):
        import tempfile
        text = (ROOT / "stack/controls.py").read_text(encoding="utf-8")
        row = repr(("http", "http/src/lib.rs", "a", "b", "t")) + ",\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "stack").mkdir()
            (root / "stack/test.sh").write_text((ROOT / "stack/test.sh").read_text(encoding="utf-8"), encoding="utf-8")
            (root / "stack/controls.py").write_text(text.replace("CONTROLS = [\n", "CONTROLS = [\n    " + row, 1), encoding="utf-8")
            p = P.build(["stack/controls.py"], "pull_request", GRAPH, root=root, timings=TIMINGS, pinned=False, controls_before=text)["stack"]
            self.assertTrue(p["run"] and p["controls"] and not p["all"])
            self.assertEqual(p["crates"], ["http"])
            self.assertEqual(p["parts"], [1])
            # without the base's text, or in the merge queue, the file is a shared one
            self.assertTrue(P.build(["stack/controls.py"], "pull_request", GRAPH, root=root, timings=TIMINGS, pinned=False)["stack"]["all"])
            q = P.build(["stack/controls.py"], "merge_group", GRAPH, root=root, timings=TIMINGS, pinned=False, controls_before=text)["stack"]
            self.assertTrue(q["all"] and q["controls"])
            # a change to the code of the file runs everything
            (root / "stack/controls.py").write_text(text + "\nX = 1\n", encoding="utf-8")
            self.assertTrue(P.build(["stack/controls.py"], "pull_request", GRAPH, root=root, timings=TIMINGS, pinned=False,
                                    controls_before=text)["stack"]["all"])

    def test_a_change_that_only_touches_cargo_rattle_runs_no_stack_job(self):
        # Its tests run in the first stage (stage1-scripts); no crate is built from it and stack/controls.py plants no bug in it.
        for event in ("pull_request", "merge_group"):
            p = plan(["stack/cargo-rattle/cargo-rattle", "stack/cargo-rattle/tests/test_status.py"], event=event)
            self.assertFalse(p["stack"]["run"] or p["stack"]["controls"], event)
            self.assertFalse({"stack-tests", "stack-controls"} & set(p["required"]), event)
            self.assertEqual(p["areas"]["stack/cargo-rattle/cargo-rattle"].split(",")[0], "stack")

    def test_a_crate_beside_cargo_rattle_still_runs_its_controls(self):
        p = plan(["stack/cargo-rattle/cargo-rattle", "stack/log/src/lib.rs"])["stack"]
        self.assertTrue(p["run"] and p["controls"])
        self.assertIn("log", p["crates"])

    def test_a_file_that_a_crate_includes_runs_everything_even_in_a_quiet_folder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "stack").mkdir()
            for name in ("test.sh", "controls.py"):
                (root / "stack" / name).write_text((ROOT / "stack" / name).read_text(encoding="utf-8"), encoding="utf-8")
            (root / "stack/lsp/src").mkdir(parents=True)
            (root / "stack/lsp/src/tests.rs").write_text('let page = include_str!("../../cargo-rattle/PROVE-JSON.md");\n', encoding="utf-8")
            p = plan(["stack/cargo-rattle/PROVE-JSON.md"], root=root)["stack"]
            self.assertTrue(p["run"] and p["controls"] and p["all"])
            self.assertFalse(plan(["stack/cargo-rattle/cargo-rattle"], root=root)["stack"]["run"])


class Other(unittest.TestCase):
    def test_a_bazel_package_is_the_nearest_folder_with_a_build_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rattle/library/json").mkdir(parents=True)
            (root / "rattle/library/json/BUILD.bazel").write_text("")
            (root / "rattle/library/json/src").mkdir()
            p = plan(["rattle/library/json/src/a.rt"], root=root)["bazel"]
            self.assertEqual(p["packages"], ["rattle/library/json"])
            self.assertFalse(p["all"])

    def test_a_file_with_no_package_above_it_selects_every_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(plan(["rattle/library/a.rt"], root=Path(tmp))["bazel"]["all"])

    def test_the_inputs_of_bazel_select_every_package(self):
        for f in ("rattle/MODULE.bazel", "rattle/.bazelrc", "rattle/bazel/x.bzl", "rattle/third_party/a/b", "rattle/foo/rules.bzl"):
            self.assertTrue(plan([f])["bazel"]["all"], f)

    def test_a_lean_model_and_the_host_runner(self):
        p = plan(["x86-model/x86/Semantics.lean", "x86-model/x86-run/timers.c"])
        self.assertEqual(p["lean"], ["x86-model"])
        self.assertTrue(p["x86run"])
        self.assertIn("x86-run", p["required"])

    def test_a_change_to_the_x86_lean_also_builds_the_windows_models_that_import_it(self):
        self.assertEqual(plan(["x86-model/x86/lean/X86.lean"])["lean"], ["win-model", "x86-model"])
        self.assertEqual(plan(["x86-model/x86-user/lean/X86User.lean"])["lean"], ["x86-model"])

    def test_the_merge_queue_adds_the_landing_gate_and_drops_the_pull_request_tests(self):
        p = plan(["antt/crates/core/src/lib.rs"], event="merge_group")
        self.assertIn("landing", p["required"])
        self.assertIn("macos", p["required"])
        self.assertNotIn("antt-fast", p["required"])
        self.assertNotIn("antt-shards", p["required"])
        pr = plan(["antt/crates/core/src/lib.rs"])
        self.assertNotIn("landing", pr["required"])
        self.assertIn("antt-fast", pr["required"])

    def test_a_draft_does_not_require_the_heavy_stage(self):
        p = plan(["antt/Cargo.lock", "stack/log/a.rs"], draft=True)
        self.assertFalse(set(p["required"]) & P.HEAVY)
        self.assertIn("stage1-repo", p["required"])
        self.assertTrue(set(plan(["antt/Cargo.lock", "stack/log/a.rs"])["required"]) & P.HEAVY)


class Workflow(unittest.TestCase):
    """The names that the plan requires are the jobs of ci.yml, and ci-ok waits for every job."""

    @classmethod
    def setUpClass(cls):
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        cls.jobs = re.findall(r"^  ([a-z0-9-]+):\n", text[text.index("\njobs:\n"):], re.M)
        cls.text = text

    def test_every_required_job_is_a_job_of_the_workflow(self):
        bazel = {"run": True, "enabled": True, "compiler": True}
        every = P.required_jobs({"antt": {"run": True, "fast": ["a"], "slow": ["b"], "lib": True, "mathlib": True}, "bazel": bazel, "lean": ["x86-model"],
                                 "stack": {"run": True, "controls": True, "rattle": True}, "x86run": True, "ci": True}, "pull_request")
        every += P.required_jobs({"antt": {"run": True, "fast": [], "slow": [], "lib": True, "mathlib": True}, "bazel": bazel, "lean": [],
                                  "stack": {"run": True, "controls": True, "rattle": True}, "x86run": True, "ci": True}, "merge_group")
        for job in set(every) | set(P.ALWAYS):
            self.assertIn(job, self.jobs)

    def test_ci_ok_waits_for_every_other_job(self):
        block = self.text[self.text.index("\n  ci-ok:\n"):]
        needs = re.search(r"needs: \[(.*?)\]", block).group(1).replace(" ", "").split(",")
        self.assertEqual(sorted(needs), sorted(j for j in self.jobs if j != "ci-ok"))

    def test_ci_ok_runs_even_when_a_job_failed_or_was_cancelled(self):
        block = self.text[self.text.index("\n  ci-ok:\n"):]
        self.assertIn("\n    if: ${{ always() }}\n", block)

    def test_the_planner_and_the_gate_come_from_the_base_of_the_change(self):
        plan_job = self.text[self.text.index("\n  plan:\n"):self.text.index("\n  stage1-repo:\n")]
        self.assertIn("github.event.pull_request.base.ref", plan_job)
        self.assertIn('python3 -B "$DIR/tools/ci/plan.py"', plan_job)
        block = self.text[self.text.index("\n  ci-ok:\n"):]
        # base.sha is the tip of the base branch when the pull request was opened: tools from there are stale
        self.assertNotIn("pull_request.base.sha", self.text.replace("MG_BASE", ""))

    def test_the_tools_are_resolved_once_in_the_plan_job_and_every_later_job_and_the_gate_use_that_commit(self):
        plan_job = self.text[self.text.index("\n  plan:\n"):self.text.index("\n  stage1-repo:\n")]
        self.assertIn("tools_sha: ${{ steps.tip.outputs.tools_sha }}", plan_job)
        # one variable, and a stop when it is empty: an empty ref would check out the change's own tools
        self.assertIn('sha=$(git -C trusted rev-parse HEAD)', plan_job)
        self.assertIn('[ -n "$sha" ] || { echo "the commit of the tools is unknown"; exit 1; }', plan_job)
        self.assertIn('echo "tools_sha=$sha" >> "$GITHUB_OUTPUT"', plan_job)    # not an empty value written by hand
        gate_ref = self.text[self.text.index("\n  ci-ok:\n"):]
        self.assertIn("ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref || github.event.merge_group.base_sha || github.sha }}", gate_ref)
        rest = self.text[self.text.index("\n  stage1-repo:\n"):]
        # only the gate falls back to the base branch (a gate from the change itself would judge the change), and only after tools_sha
        gate = rest[rest.index("\n  ci-ok:\n"):]
        self.assertEqual(rest.replace(gate, "").count("pull_request.base.ref"), 0)
        self.assertEqual(gate.count("ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref"), 1)
        self.assertEqual(rest.count("ref: ${{ needs.plan.outputs.tools_sha }}"), 9)    # select, stamp, remote, compiler, libraries, tests, both proofs, stack-rattle
        self.assertEqual(rest.count("ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref"), 1)    # ci-ok
        self.assertEqual(self.text.count("path: trusted"), 11)

    def test_the_select_job_hands_its_count_of_left_out_targets_to_the_gate(self):
        """Without this line the gate reads nothing and used to call it 0."""
        job = self.text[self.text.index("\n  rattle-select:\n"):self.text.index("\n  rattle-compiler:\n")]
        self.assertIn("not_run: ${{ steps.select.outputs.not_run }}", job)
        src = (ROOT / "tools/ci/bazel_select.py").read_text(encoding="utf-8")
        self.assertIn('fh.write("not_run=" + str(len(sh["not_run"])) + "\\n")', src)

    def test_the_gate_knows_exactly_the_keys_the_planner_writes_and_the_workflow_reads(self):
        import gate
        p = P.build(["rattle/tests/a.rt"], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
        for key, sub in gate.PLAN_KEYS.items():
            self.assertIn(key, p)
            if sub:
                self.assertEqual(sorted(sub), sorted(p[key]), key)
        read = set(re.findall(r"fromJSON\(needs\.plan\.outputs\.plan\)\.([a-z0-9]+)(?:\.([a-z]+))?", self.text))
        for key, k in read:
            self.assertIn(key, gate.PLAN_KEYS, key)
            if k:
                self.assertIn(k, gate.PLAN_KEYS[key] or (), f"{key}.{k}")

    def test_a_base_without_the_tools_falls_back_to_the_changes_own_copy_and_says_so(self):
        import os
        import shutil
        import subprocess
        import tempfile
        if sys.platform == "win32" or not shutil.which("bash"):
            self.skipTest("the step is bash on a Linux runner")
        for job, what in (("plan", "plan.py"), ("ci-ok", "gate.py")):
            block = self.text[self.text.index(f"\n  {job}:\n"):]
            block = block[block.index("      - id: pick"):]
            script = re.search(r"run: \|\n((?:          .*\n)+)", block).group(1)
            script = "\n".join(line[10:] for line in script.splitlines())
            for has_tools in (True, False):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp = Path(tmp)
                    if has_tools:
                        (tmp / "trusted/tools/ci").mkdir(parents=True)
                        (tmp / "trusted/tools/ci" / what).write_text("")
                    out, summary = tmp / "out", tmp / "summary"
                    env = dict(os.environ, WHAT=what, GITHUB_OUTPUT=out.as_posix(), GITHUB_STEP_SUMMARY=summary.as_posix())
                    subprocess.run(["bash", "-c", script], cwd=tmp, env=env, check=True)
                    self.assertEqual(out.read_text().strip(), "dir=trusted" if has_tools else "dir=subject", (job, has_tools))
                    self.assertEqual(summary.exists() and "brings tools/ci" in summary.read_text(), not has_tools, (job, has_tools))

    def test_stage_two_does_not_start_after_a_failure_in_stage_one(self):
        for job in ("antt-shards", "antt-proofs", "stack-controls", "x86-run"):
            block = self.text[self.text.index(f"\n  {job}:\n"):]
            block = block[:block.index("runs-on")]
            self.assertIn("!failure()", block, job)
            self.assertIn("stage1-repo", block, job)

    def test_the_compiler_build_does_not_wait_for_the_script_tests_and_a_red_one_still_blocks_the_merge(self):
        def block(job):
            found = self.text[self.text.index(f"\n  {job}:\n"):]
            return found[:found.index("runs-on")]

        def needs(job):
            return re.search(r"^    needs: \[?([^]\n]*)", block(job), re.M).group(1).split(", ")

        before = needs("rattle-compiler")
        self.assertNotIn("stage1-scripts", before)
        for job in before:  # nor through another job
            if job != "plan":
                self.assertEqual(needs(job), ["plan"], job)
        self.assertIn("!failure()", block("rattle-compiler"))
        self.assertIn("stage1-scripts", needs("rattle-select"))  # the tests and proofs still wait for it
        # ci-ok runs always and fails on a required job that did not pass (other tests hold both)
        self.assertLessEqual({"stage1-scripts", "rattle-compiler"}, set(needs("ci-ok")))
        self.assertIn("stage1-scripts", P.ALWAYS)

    def test_the_antt_job_checks_the_framing_proof_with_the_checker_it_built(self):
        job = self.text[self.text.index("\n  antt-proofs:\n"):self.text.index("\n  stack-controls:\n")]
        build = job.index("run: cargo build --locked --release -p antt -p antt-core\n")
        self.assertIn("\n        run: ./target/release/antt check --no-cache ../stack/postgres/src/framing/src\n", job[build:])
        self.assertNotIn("continue-on-error", job)

    def test_a_green_ci_ok_needs_the_framing_proof_checked_never_a_silent_skip(self):
        import gate
        for path in ("stack/postgres/src/message.rs", "stack/postgres/src/framing/src/Cases.antt"):
            p = plan([path])
            n = {j: {"result": "success", "outputs": {}} for j in p["required"]}
            n["plan"]["outputs"] = {"plan": json.dumps(p)}
            self.assertEqual(gate.judge(n), [], path)
            for result in ("skipped", "failure", "cancelled"):
                n["antt-proofs"] = {"result": result}
                self.assertTrue(any("antt-proofs" in t for t in gate.judge(n)), (path, result))

    def test_the_antt_job_checks_the_everyday_spec_checks_with_the_checker_it_built(self):
        job = self.text[self.text.index("\n  antt-proofs:\n"):self.text.index("\n  stack-controls:\n")]
        build = job.index("run: cargo build --locked --release -p antt -p antt-core\n")
        after = job[build:]
        self.assertIn("./target/release/antt check --no-cache ../rattle/benchmarks/everyday/spec-checks/src\n", after)
        self.assertIn('./target/release/antt report --no-cache ../rattle/benchmarks/everyday/spec-checks/src > "$RUNNER_TEMP/spec-checks.json"\n', after)
        self.assertIn('("accepted", [], [])', after)
        self.assertNotIn("continue-on-error", job)

    def test_a_green_ci_ok_needs_the_everyday_spec_checks_checked_never_a_silent_skip(self):
        import gate
        from test_unread import make_repo
        root_build = 'genrule(name = "b", srcs = ["build/rattle"], outs = ["r"], cmd = "cp $< $@")\n'
        tmp, root = make_repo({"rattle/BUILD.bazel": root_build,
                               "rattle/benchmarks/everyday/spec-checks/src/CountWords.antt": "1",
                               "rattle/benchmarks/everyday/spec-checks/antt-project.json": "{}"})
        with tmp:
            for path in ("rattle/benchmarks/everyday/spec-checks/src/CountWords.antt",
                         "rattle/benchmarks/everyday/spec-checks/antt-project.json"):
                p = P.build([path], "pull_request", GRAPH, root=root, timings=TIMINGS, pinned=False, base="HEAD^1")
                n = {j: {"result": "success", "outputs": {}} for j in p["required"]}
                n["plan"]["outputs"] = {"plan": json.dumps(p)}
                self.assertEqual(gate.judge(n), [], path)
                for result in ("skipped", "failure", "cancelled"):
                    n["antt-proofs"] = {"result": result}
                    self.assertTrue(any("antt-proofs" in t for t in gate.judge(n)), (path, result))

    def test_the_landing_gate_runs_only_in_the_merge_queue(self):
        block = self.text[self.text.index("\n  landing:\n"):]
        self.assertIn("github.event_name == 'merge_group'", block[:block.index("runs-on")])

    def job(self, name):
        start = self.text.index(f"\n  {name}:\n")
        end = self.text.find("\n\n  ", start + 1)
        return self.text[start:end if end > 0 else len(self.text)]

    def test_the_buildbuddy_job_runs_only_for_our_own_pull_requests_and_when_the_switch_is_on(self):
        job = self.job("rattle-remote")
        for term in ("github.event_name == 'pull_request'", "github.event.pull_request.head.repo.full_name == github.repository",
                     "contains(format(',on,{0},', github.event.pull_request.number), format(',{0},', vars.BUILDBUDDY))", "!fromJSON(needs.plan.outputs.plan).draft", "needs.rattle-select.result == 'success'"):
            self.assertIn(term, job)
        self.assertNotIn("||", job.split("runs-on:")[0])
        self.assertIn("continue-on-error: true", job)

    def test_the_switch_of_the_buildbuddy_job_is_on_for_all_or_one_number_and_nothing_else(self):
        """The `if:` term is contains(format(',on,{0},', NUMBER), format(',{0},', VARIABLE)): its meaning, written out."""
        job = self.job("rattle-remote")
        self.assertIn("contains(format(',on,{0},', github.event.pull_request.number), format(',{0},', vars.BUILDBUDDY))", job)

        def switched(variable, number):
            return f",{variable}," in f",on,{number},"
        for variable, number, want in (("on", 7, True), ("7", 7, True), ("7", 17, False), ("17", 7, False), ("", 7, False), ("off", 7, False),
                                       ("o", 7, False), ("n", 7, False), (",", 7, False), ("on,", 7, False)):
            self.assertEqual(switched(variable, number), want, (variable, number))

    def test_every_github_job_that_it_stands_in_for_runs_unless_the_run_succeeded_and_said_pass(self):
        """Not "when it failed": an absent output, a cancelled run and a skipped one all leave these jobs running."""
        want = "(needs.rattle-remote.result != 'success' || needs.rattle-remote.outputs.outcome != 'pass' || vars.BUILDBUDDY_COMPARE == 'on')"
        import gate
        for name in gate.COVERED:
            job = self.job(name)
            self.assertIn(want, job.split("runs-on:")[0], name)
            self.assertIn("rattle-remote", job.split("if:")[0], name)

    def test_only_the_shards_that_can_wait_wait_for_the_libraries(self):
        head = lambda name: self.job(name).split("steps:")[0]
        for name in ("rattle-tests", "rattle-proofs-rest"):
            self.assertIn("rattle-remote, rattle-libraries]", head(name), name)
        self.assertNotIn("rattle-libraries", head("rattle-proofs"))
        self.assertIn("needs.rattle-select.outputs.share == 'true'", head("rattle-libraries"))
        self.assertIn("needs.rattle-select.outputs.share == 'true'", head("rattle-proofs-rest"))
        self.assertIn("fromJSON(needs.rattle-select.outputs.proofs_after)", head("rattle-proofs-rest"))
        for output in ("proofs_after", "share"):
            self.assertIn(f"{output}: ${{{{ steps.select.outputs.{output} }}}}", self.job("rattle-select"))

    def test_only_a_workflow_that_runs_the_waiting_shards_asks_for_them(self):
        for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            self.assertEqual('RATTLE_SHARE_LIBRARIES: "1"' in text, "outputs.proofs_after)" in text, path.name)
        self.assertIn('RATTLE_SHARE_LIBRARIES: "1"', self.job("rattle-select"))

    def test_the_libraries_come_only_from_this_run_under_one_exact_name(self):
        name = "name: rattle-libraries-${{ github.run_id }}\n"
        self.assertIn(name, self.job("rattle-libraries"))
        for job in ("rattle-tests", "rattle-proofs-rest"):
            text = self.job(job)
            step = text[text.index("- name: The libraries that rattle-libraries proved"):text.index("- name: This shard's")]
            self.assertIn(name, step, job)
            self.assertIn("actions/download-artifact@", step, job)
            for other in ("run-id:", "github-token:", "repository:", "pattern:", "artifact-ids:", "merge-multiple:", "actions/cache"):
                self.assertNotIn(other, step, f"{job}: {other}")
        for job in ("rattle-libraries", "rattle-tests", "rattle-proofs", "rattle-proofs-rest"):
            self.assertNotIn("actions/cache", self.job(job), job)

    def test_the_gate_waits_for_the_buildbuddy_job_and_the_job_gives_the_gate_what_it_reads(self):
        gate_job = self.text[self.text.index("\n  ci-ok:\n"):]
        self.assertIn("rattle-remote", gate_job.split("runs-on:")[0])
        job = self.job("rattle-remote")
        self.assertIn("outcome: ${{ steps.remote.outputs.outcome }}", job)
        self.assertIn("checked: ${{ steps.remote.outputs.checked }}", job)
        src = (ROOT / "tools/ci/remote.py").read_text(encoding="utf-8")
        self.assertIn("write_outputs(a.github_output, outcome=", src)

    def test_the_key_is_given_to_the_one_step_that_runs_remote_py_and_to_no_command_line(self):
        job = self.job("rattle-remote")
        self.assertEqual(job.count("secrets."), 1)
        step = job[job.index("      - id: remote"):]
        self.assertIn("BUILDBUDDY_API_KEY: ${{ secrets.BUILDBUDDY_API_KEY }}", step)
        run = step[step.index("run: |"):]
        # The one form that may name it: `docker run --env NAME` hands the value on and puts only the name in the command line.
        self.assertNotIn("BUILDBUDDY_API_KEY", run.replace("--env BUILDBUDDY_API_KEY ", ""))
        self.assertNotIn("secrets.", run)


class Rattle(unittest.TestCase):
    """Rattle's own tests and proofs and the Lean models: required only when something can run them, and said when not."""

    def test_with_no_compiler_pinned_nothing_of_rattle_is_required_and_the_plan_says_so(self):
        p = plan(["rattle/library/core/src/a.rt"])
        self.assertFalse(p["bazel"]["enabled"])
        for job in ("rattle-select", "rattle-tests", "rattle-proofs", "rattle-compiler"):
            self.assertNotIn(job, p["required"])
        self.assertTrue(any("no compiler is pinned" in t for t in p["not_run"]))
        self.assertIn("NOT RUN", P.render_summary(p))

    def test_with_a_compiler_pinned_the_three_jobs_are_required(self):
        p = P.build(["rattle/tests/language/a.rt"], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
        for job in ("rattle-select", "rattle-tests", "rattle-proofs"):
            self.assertIn(job, p["required"])
        self.assertNotIn("rattle-compiler", p["required"])
        self.assertEqual(p["not_run"], [])

    def test_a_change_to_the_compiler_the_library_bazel_or_the_bootstrap_needs_a_compiler_built_from_the_change(self):
        for path, built in (("rattle/compiler/elaborate/a.rt", True), ("rattle/bootstrap/steps.sh", True), ("rattle/bootstrap.sh", True),
                            ("rattle/reference/a.antt", True), ("rattle/library/core/a.rt", True), ("rattle/library/std/src/a.rt", True),
                            ("rattle/bazel/rules.bzl", True), ("rattle/tests/x/a.rt", False),
                            # antt/ is linked into the compiler, and its libraries and rattle's logic are hashed into it
                            ("antt/crates/antt-elab/src/lib.rs", True), ("antt/Cargo.lock", True), ("antt/lib/std/a.antt", True),
                            ("antt/port/seplogic/a.antt", True), ("rattle/logic/semantics/a.antt", True), ("x86-model/X86/a.lean", True),
                            ("antt/kernels/judge/src/lib.rs", True), ("antt/tools/cfg/recheck.toml", True),
                            # what no Cargo target of the linked crates compiles
                            ("antt/docs/a.md", False), ("antt/fixtures/accept/a.antt", False), ("antt/crates/antt-elab/tests/t.rs", False),
                            ("antt/mathlib/A.antt", False), ("antt/tools/words/words.py", False), ("antt/bench/a.rs", False)):
            p = P.build([path], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
            self.assertEqual("rattle-compiler" in p["required"], built, path)

    def test_a_green_ci_ok_needs_the_compiler_built_from_a_change_to_the_core_never_a_silent_skip(self):
        """The rule of issue 23: nothing under these folders is green while its compiler was not built."""
        import gate
        for path in ("rattle/compiler/cli/a.rt", "rattle/library/std/src/a.rt", "rattle/bazel/rules.bzl", "rattle/bootstrap/steps.sh"):
            p = P.build([path], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
            self.assertIn("rattle-compiler", p["required"], path)
            results = {j: "success" for j in p["required"]}
            n = {j: {"result": "success", "outputs": {}} for j in p["required"]}
            n["plan"]["outputs"] = {"plan": json.dumps(p)}
            n["rattle-select"]["outputs"] = {"not_run": "0"}
            self.assertEqual(gate.judge(n), [], path)
            n["rattle-compiler"]["result"] = "skipped"
            self.assertTrue(any("rattle-compiler" in t for t in gate.judge(n)), path)

    def test_a_skipped_tests_or_proofs_job_is_red_also_when_the_other_kind_is_all_there_is(self):
        """A change that selects only proofs, or only tests: both jobs are required and both must have passed."""
        import gate
        p = P.build(["rattle/tests/a.rt"], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
        for skipped in ("rattle-tests", "rattle-proofs"):
            n = {j: {"result": "success", "outputs": {}} for j in p["required"]}
            n["plan"]["outputs"] = {"plan": json.dumps(p)}
            n["rattle-select"]["outputs"] = {"not_run": "0"}
            self.assertEqual(gate.judge(n), [])
            n[skipped]["result"] = "skipped"
            self.assertTrue(any(skipped in t for t in gate.judge(n)), skipped)

    def test_a_new_folder_with_no_build_file_under_rattle_selects_no_bazel_target(self):
        from test_unread import make_repo
        root_build = 'genrule(name = "b", srcs = ["build/rattle"], outs = ["r"], cmd = "cp $< $@")\n'
        tmp, root = make_repo({"rattle/BUILD.bazel": root_build, "rattle/library/std/BUILD.bazel": "", "rattle/library/std/a.rt": "1"})
        with tmp:
            def bazel(files, base="HEAD^1"):
                return P.build(files, "pull_request", GRAPH, root=root, timings=TIMINGS, pinned=True, base=base)
            p = bazel(["rattle/benchmarks/rust/bench.py", "rattle/benchmarks/rust/Dockerfile"])
            self.assertFalse(p["bazel"]["run"] or p["bazel"]["all"] or p["bazel"]["packages"], p["bazel"])
            self.assertFalse([j for j in p["required"] if j.startswith("rattle-")])
            self.assertIn("no target reads it", p["areas"]["rattle/benchmarks/rust/bench.py"])
            # a file of a package, and the files every rule reads, still select
            self.assertEqual(bazel(["rattle/library/std/a.rt"])["bazel"]["packages"], ["rattle/library/std"])
            self.assertTrue(bazel(["rattle/bootstrap/steps.sh"])["bazel"]["all"])
            self.assertTrue(bazel(["rattle/bootstrap/release/pack.py"])["bazel"]["all"])
            # Bazel's own files are never skipped, deleted or not
            for f in ("rattle/gone/BUILD.bazel", "rattle/gone/rules.bzl", "rattle/gone/MODULE.bazel"):
                self.assertTrue(bazel([f])["bazel"]["run"], f)
            # a change that also edits a file Bazel loads may change what is read: nothing is skipped
            for other in ("rattle/library/std/BUILD.bazel", "rattle/x/rules.bzl", "rattle/.bazelignore", "rattle/new/BUILD"):
                p = bazel(["rattle/benchmarks/rust/bench.py", other])
                self.assertTrue(p["bazel"]["run"], other)
                self.assertNotIn("no target reads it", p["areas"]["rattle/benchmarks/rust/bench.py"], other)
            # the prose of the bootstrap folder is read by none
            self.assertFalse(bazel(["rattle/bootstrap/release/README-linux.md"])["bazel"]["run"])
            # without a base nothing is known, so nothing is skipped
            self.assertTrue(bazel(["rattle/benchmarks/rust/bench.py"], base=None)["bazel"]["run"])
            # a root BUILD file that reads the folder brings the selection back
            (root / "rattle/BUILD.bazel").write_text('filegroup(name = "f", srcs = glob(["benchmarks/**"]))\n', encoding="utf-8")
            self.assertTrue(bazel(["rattle/benchmarks/rust/bench.py"])["bazel"]["run"])
            # no root BUILD file at all: in doubt, selected
            (root / "rattle/BUILD.bazel").unlink()
            self.assertTrue(bazel(["rattle/benchmarks/rust/bench.py"])["bazel"]["run"])

    def test_the_target_of_a_link_and_a_file_of_a_deleted_package_are_selected(self):
        from test_unread import make_repo
        root_build = 'genrule(name = "b", srcs = ["build/rattle"], outs = ["r"], cmd = "cp $< $@")\n'
        base = {"rattle/BUILD.bazel": root_build, "rattle/library/alloc/BUILD.bazel": "", "rattle/x/BUILD.bazel": "", "rattle/x/src/a.rt": "1",
                "rattle/library/third_party/rust/alloc/src/vec/buffer.rt": "1", "rattle/library/third_party/rust/alloc/src/vec/raw.rt": "1"}
        head = {k: v for k, v in base.items() if not k.startswith("rattle/x/")}
        link = {"rattle/library/alloc/src/vec/buffer.rt": "../../../third_party/rust/alloc/src/vec/buffer.rt"}
        tmp, root = make_repo(base, head, links=link, base_links=link)
        with tmp:
            def bazel(f):
                return P.build([f], "pull_request", GRAPH, root=root, timings=TIMINGS, pinned=True, base="HEAD^1")["bazel"]
            self.assertTrue(bazel("rattle/library/third_party/rust/alloc/src/vec/buffer.rt")["run"])
            self.assertFalse(bazel("rattle/library/third_party/rust/alloc/src/vec/raw.rt")["run"])
            self.assertTrue(bazel("rattle/x/BUILD.bazel")["run"])
            self.assertTrue(bazel("rattle/x/src/a.rt")["run"])

    def test_a_change_that_reaches_no_bazel_package_requires_none_of_them(self):
        p = P.build(["docs/a.md"], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
        self.assertFalse([j for j in p["required"] if j.startswith("rattle-")])

    def test_the_merge_queue_does_not_run_them_and_says_so(self):
        p = P.build(["rattle/library/core/a.rt"], "merge_group", GRAPH, root=ROOT, timings=TIMINGS, pinned=True)
        self.assertFalse([j for j in p["required"] if j.startswith("rattle-")])
        self.assertTrue(any("merge queue" in t for t in p["not_run"]))

    def test_a_draft_does_not_require_them(self):
        p = P.build(["rattle/compiler/a.rt", "x86-model/x86/a.lean"], "pull_request", GRAPH, root=ROOT, timings=TIMINGS, pinned=True, draft=True)
        self.assertFalse([j for j in p["required"] if j.startswith("rattle-") or j == "lean"])

    def test_every_proof_input_of_a_stack_workspace_selects_the_bazel_jobs_and_reach_py_finds_its_proofs(self):
        """A made-up tree, so that the answer does not depend on the checkout; the real one is read by reach.py the same way."""
        sys.path.insert(0, str(ROOT / "tools/proofs"))
        import reach
        inputs = ["stack/crypto/MODULE.bazel", "stack/crypto/BUILD.bazel", "stack/crypto/aead/BUILD.bazel", "stack/crypto/aead/src/aead.rt",
                  "stack/crypto/aead/proofs/Ct.antt", "stack/crypto/aead/specs/Spec.antt", "stack/http/MODULE.bazel", "stack/http/.bazelrc",
                  "stack/http/cost/BUILD.bazel", "stack/http/cost/src/cost.rt", "stack/http/proofs/Lib.antt", "stack/http/BUILD.bazel",
                  "stack/x509/MODULE.bazel", "stack/x509/der/BUILD.bazel", "stack/x509/der/src/der.rt", "stack/x509/der/proofs/Lib.antt"]
        others = ["stack/crypto/src/lib.rs", "stack/crypto/README.md", "stack/http/cost.py", "stack/x509/src/der.rs",
                  "stack/cloud/Containerfile", "stack/log/src/lib.rs"]
        builds = {f.rsplit("/", 1)[0] for f in inputs if f.endswith("BUILD.bazel")}
        for path in inputs:
            reached = reach.make_plan([path], inputs, lambda d: d in builds)
            self.assertTrue(reached.full or any(reached.packages[w] for w in reached.workspaces), path)
            p = plan([path], pinned=True)
            self.assertTrue({"rattle-select", "rattle-proofs"} <= set(p["required"]), path)
            self.assertFalse(p["bazel"]["compiler"], path)
        for path in others:
            self.assertFalse(plan([path], pinned=True)["bazel"]["run"], path)

    def test_a_change_that_reaches_every_proof_but_selects_no_job_says_so(self):
        for path in ("antt/crates/core/src/lib.rs", "x86-model/x86/Main.lean"):
            self.assertTrue(any("left to the nightly run" in t for t in plan([path])["not_run"]), path)
        self.assertEqual([t for t in plan(["antt/README.md"])["not_run"] if "nightly" in t], [])
        self.assertEqual([t for t in plan(["rattle/library/core/a.rt"])["not_run"] if "nightly" in t], [])

    def test_the_antt_files_of_the_windows_models_select_the_job_that_checks_them(self):
        for f in ("win-model/win-user/antt/WinUser/Api.antt", "win-model/win-call/antt/antt-project.json"):
            self.assertIn("antt-proofs", plan([f])["required"], f)
        for f in ("win-model/win-user/lean/WinUser.lean", "win-model/win-user/antt/README.md"):
            self.assertNotIn("antt-proofs", plan([f])["required"], f)

    def test_a_change_to_mathlib_or_to_what_it_reads_requires_its_proofs_to_be_checked(self):
        for path in ("antt/mathlib/coded/Choice.antt", "antt/lib/src/Nat.antt", "antt/third_party/lean4/lib/src/Nat.antt",
                     "stack/crypto/x25519/specs/Lib.antt"):
            self.assertIn("antt-mathlib", plan([path])["required"], path)
            self.assertNotIn("antt-mathlib", plan([path], draft=True)["required"], path)
        for path in ("antt/mathlib/README.md", "stack/log/src/lib.rs"):
            self.assertNotIn("antt-mathlib", plan([path])["required"], path)
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        job = re.search(r"^  antt-mathlib:\n(?:(?:    .*)?\n)+", text, re.M)[0]
        self.assertIn('run: bash antt/mathlib/tools/run.sh library - "$RUNNER_TEMP/mathlib"\n', job)

    def test_a_change_to_a_stack_crate_requires_it_to_be_built_with_rattle(self):
        self.assertIn("stack-rattle", plan(["stack/log/src/lib.rs"], pinned=True)["required"])
        for p in (plan(["stack/log/src/lib.rs"]), plan(["stack/log/src/lib.rs"], pinned=True, draft=True),
                  plan(["stack/log/src/lib.rs"], event="merge_group", pinned=True), plan(["stack/cargo-rattle/tests/test_fmt.py"], pinned=True)):
            self.assertNotIn("stack-rattle", p["required"])
        self.assertTrue(any("with Rattle" in t for t in plan(["stack/log/src/lib.rs"])["not_run"]))

    def test_a_change_to_what_stack_is_built_with_runs_every_crate_under_rattle(self):
        for path in ("stack/cargo-rattle/cargo-rattle", "rattle/tools/format/src/lib.rt", "rattle/bootstrap/steps.sh"):
            p = plan([path], pinned=True)
            self.assertIn("stack-rattle", p["required"], path)
            self.assertEqual(p["stack"]["rattle_tests"], [], path)
            p = plan([path, "stack/log/src/lib.rs"], pinned=True)
            self.assertEqual(p["stack"]["rattle_tests"], [], path)
        p = plan(["stack/log/src/lib.rs"], pinned=True)
        self.assertEqual(p["stack"]["rattle_tests"], p["stack"]["tests"])
        self.assertNotEqual(p["stack"]["tests"], [])

    def test_a_compiler_that_main_lacks_is_built_for_a_change_to_stack_alone(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        for job in ("rattle-stamp", "rattle-compiler"):
            line = re.search(rf"^  {job}:\n(?:    .*\n)*?    if: (.*)$", text, re.M)[1]
            self.assertIn("fromJSON(needs.plan.outputs.plan).stack.rattle", line, job)

    def test_a_model_change_requires_the_lean_job(self):
        self.assertIn("lean", plan(["ptx-model/PTXModel/Main.lean"])["required"])
        self.assertNotIn("lean", plan(["antt/crates/core/src/lib.rs"])["required"])

    def test_every_job_the_plan_can_require_is_a_heavy_one_or_always_there(self):
        for job in ("rattle-select", "rattle-tests", "rattle-proofs", "rattle-compiler", "lean"):
            self.assertIn(job, P.HEAVY)


class ControlsParts(unittest.TestCase):
    def test_few_rows_are_one_job_and_many_are_several_and_none_is_empty(self):
        run = {"ci": True}
        self.assertEqual(P.controls_parts(run, 1), [1])
        self.assertEqual(P.controls_parts(run, P.ROWS_PER_PART), [1])
        self.assertEqual(P.controls_parts(run, P.ROWS_PER_PART + 1), [1, 2])
        self.assertEqual(P.controls_parts(run, 3 * P.ROWS_PER_PART), [1, 2, 3])
        parts = P.controls_parts(run)
        self.assertGreater(len(parts), 1)
        self.assertLessEqual(len(parts), len(P.controls.CONTROLS))
        self.assertEqual(P.controls_parts({"ci": False}), [1])

    def test_the_plan_writes_the_parts_for_the_workflow(self):
        out = io.StringIO()
        made = plan(["tools/ci/plan.py"])
        P.github_output(made, out)
        line = next(l for l in out.getvalue().splitlines() if l.startswith("controls_parts="))
        self.assertEqual(json.loads(line.partition("=")[2]), P.controls_parts(made))


class NoGraph(unittest.TestCase):
    def test_a_graph_that_cannot_be_read_makes_no_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, gh = Path(tmp) / "plan.json", Path(tmp) / "outputs"
            with mock.patch.object(P, "load_graph", lambda antt: None), mock.patch.object(sys, "stdin", io.StringIO("antt/a.rs\n")), \
                    contextlib.redirect_stderr(io.StringIO()) as said:
                code = P.main(["--stdin", "--out", str(out), "--github-output", str(gh)])
            self.assertEqual((code, out.exists(), gh.exists()), (1, False, False))
            self.assertIn("could not be read", said.getvalue())


if __name__ == "__main__":
    unittest.main()
