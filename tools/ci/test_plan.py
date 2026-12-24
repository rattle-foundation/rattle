# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""plan.py: a change selects what it can break, and when unsure, everything."""
import json
import re
import sys
import tempfile
import unittest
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

    def test_a_change_to_the_checker_or_its_library_requires_the_job_that_checks_the_framing_proof(self):
        for f in ("antt/crates/core/src/lib.rs", "antt/kernels/judge/src/lib.rs", "antt/lib/std/Nat.antt", "antt/Cargo.lock"):
            for event in ("pull_request", "merge_group"):
                self.assertIn("antt-proofs", plan([f], event=event)["required"], (f, event))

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

    def test_the_winget_script_runs_the_scripts_job(self):
        for path in ("rattle/bootstrap/release/winget.py", "rattle/bootstrap/release/test_winget.py"):
            with self.subTest(path=path):
                self.assertTrue(plan([path])["scripts"])

    def test_docs_only_changes_select_no_heavy_job(self):
        p = plan(["README.md", "docs/a.md", "LICENSE", "rfcs/0001.md"])
        self.assertEqual(p["required"], P.ALWAYS)
        self.assertFalse(p["full"])

    def test_a_change_to_ci_requires_its_controls(self):
        for f in (".github/workflows/ci.yml", "tools/ci/plan.py", "tools/check.py"):
            self.assertIn("ci-controls", plan([f])["required"], f)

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
        every = P.required_jobs({"antt": {"run": True, "fast": ["a"], "slow": ["b"], "lib": True}, "bazel": bazel, "lean": ["x86-model"],
                                 "stack": {"run": True, "controls": True}, "x86run": True, "ci": True}, "pull_request")
        every += P.required_jobs({"antt": {"run": True, "fast": [], "slow": [], "lib": True}, "bazel": bazel, "lean": [],
                                  "stack": {"run": True, "controls": True}, "x86run": True, "ci": True}, "merge_group")
        for job in set(every) | set(P.ALWAYS):
            self.assertIn(job, self.jobs)

    def test_ci_ok_waits_for_every_other_job(self):
        block = self.text[self.text.index("\n  ci-ok:\n"):]
        needs = re.search(r"needs: \[(.*?)\]", block).group(1).replace(" ", "").split(",")
        self.assertEqual(sorted(needs), sorted(j for j in self.jobs if j != "ci-ok"))

    def test_ci_ok_runs_even_when_a_job_failed_or_was_cancelled(self):
        block = self.text[self.text.index("\n  ci-ok:\n"):]
        self.assertRegex(block, r"if: \$\{\{ always\(\) \}\}")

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
        self.assertEqual(rest.count("pull_request.base.ref"), 1)
        self.assertEqual(rest.count("ref: ${{ needs.plan.outputs.tools_sha }}"), 5)    # select, stamp, compiler, tests, proofs
        self.assertEqual(rest.count("ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref"), 1)    # ci-ok
        self.assertEqual(self.text.count("path: trusted"), 7)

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

    def test_the_landing_gate_runs_only_in_the_merge_queue(self):
        block = self.text[self.text.index("\n  landing:\n"):]
        self.assertIn("github.event_name == 'merge_group'", block[:block.index("runs-on")])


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

    def test_every_file_of_a_stack_workspace_that_reach_py_says_reaches_a_proof_is_named_as_left_out(self):
        """A made-up tree, so that the answer does not depend on the checkout; the real one is read by reach.py the same way."""
        sys.path.insert(0, str(ROOT / "tools/proofs"))
        import reach
        files = ["stack/crypto/MODULE.bazel", "stack/crypto/BUILD.bazel", "stack/crypto/aead/BUILD.bazel", "stack/crypto/aead/src/aead.rt",
                 "stack/crypto/aead/proofs/Ct.antt", "stack/crypto/aead/specs/Spec.antt", "stack/crypto/src/lib.rs", "stack/crypto/README.md",
                 "stack/http/MODULE.bazel", "stack/http/framing/BUILD.bazel", "stack/http/framing/proofs/Framing.antt",
                 "stack/http/proofs/Lib.antt", "stack/http/BUILD.bazel", "stack/cloud/Containerfile"]
        builds = {f.rsplit("/", 1)[0] for f in files if f.endswith("BUILD.bazel")}
        for path in files:
            reached = reach.make_plan([path], files, lambda d: d in builds)
            is_reached = bool(reached.full or any(reached.packages[w] for w in reached.workspaces if w != "rattle"))
            self.assertEqual(path in plan([path])["bazel"]["left_out"], is_reached and path.startswith(("stack/http/", "stack/crypto/")), path)
        self.assertIn("stack/crypto/aead/src/aead.rt", plan(["stack/crypto/aead/src/aead.rt"])["bazel"]["left_out"])

    def test_a_change_that_reaches_every_proof_but_selects_no_job_says_so(self):
        for path in ("antt/crates/core/src/lib.rs", "x86-model/x86/Main.lean", "stack/http/proofs/Lib.antt",
                     "stack/crypto/aead/src/aead.rt", "stack/crypto/aead/proofs/Ct.antt", "stack/http/framing/proofs/Framing.antt"):
            self.assertTrue(any("left to the nightly run" in t for t in plan([path])["not_run"]), path)
        self.assertEqual([t for t in plan(["antt/README.md"])["not_run"] if "nightly" in t], [])
        self.assertEqual([t for t in plan(["rattle/library/core/a.rt"])["not_run"] if "nightly" in t], [])

    def test_a_model_change_requires_the_lean_job(self):
        self.assertIn("lean", plan(["ptx-model/PTXModel/Main.lean"])["required"])
        self.assertNotIn("lean", plan(["antt/crates/core/src/lib.rs"])["required"])

    def test_every_job_the_plan_can_require_is_a_heavy_one_or_always_there(self):
        for job in ("rattle-select", "rattle-tests", "rattle-proofs", "rattle-compiler", "lean"):
            self.assertIn(job, P.HEAVY)


if __name__ == "__main__":
    unittest.main()
