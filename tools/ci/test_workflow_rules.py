# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""workflow_rules.py: one planted fault for each rule, and the real workflows pass."""
import sys
import subprocess
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workflow_rules as W  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
GOOD = f"""name: t
on:
  pull_request:
permissions: {{}}
concurrency:
  group: t
  cancel-in-progress: true
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA} # v7.0.1
        with:
          persist-credentials: false
      - run: echo hi
"""


def problems(text, name="t.yml"):
    return W.problems(name, text)


class Rules(unittest.TestCase):
    def test_a_clean_workflow_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_an_action_pinned_to_a_tag_is_refused(self):
        bad = GOOD.replace(f"@{SHA} # v7.0.1", "@v4")
        self.assertTrue(any("not pinned" in p for p in problems(bad)))

    def test_an_action_pinned_to_a_short_commit_is_refused(self):
        self.assertTrue(any("not pinned" in p for p in problems(GOOD.replace(SHA, SHA[:7]))))

    def test_a_pin_with_no_version_comment_is_refused(self):
        self.assertTrue(any("no version comment" in p for p in problems(GOOD.replace(" # v7.0.1", ""))))

    def test_a_local_action_needs_no_pin(self):
        self.assertEqual(problems(GOOD.replace("      - run: echo hi", "      - uses: ./.github/actions/x")), [])

    def test_a_missing_top_level_permissions_is_refused(self):
        self.assertTrue(any("permissions: {}" in p for p in problems(GOOD.replace("permissions: {}\n", ""))))

    def test_read_all_at_the_top_is_refused(self):
        self.assertTrue(any("permissions: {}" in p for p in problems(GOOD.replace("permissions: {}", "permissions: read-all"))))

    def test_a_write_permission_outside_the_allowed_list_is_refused(self):
        bad = GOOD.replace("      contents: read", "      contents: write")
        self.assertTrue(any("write permission contents" in p for p in problems(bad)))
        ok = GOOD.replace("      contents: read", "      security-events: write").replace("pull_request:", "push:")
        self.assertEqual([p for p in problems(ok, "codeql.yml") if "write" in p], [])
        # a workflow that does not exist yet has no write permission to spare; it is added with the workflow
        self.assertTrue(any("write" in p for p in problems(ok, "provenance.yml")))

    def test_pull_request_target_is_refused(self):
        self.assertTrue(any("pull_request_target" in p for p in problems(GOOD.replace("pull_request:", "pull_request_target:"))))

    def test_workflow_run_is_refused(self):
        self.assertTrue(any("workflow_run" in p for p in problems(GOOD.replace("pull_request:", "workflow_run:\n    workflows: [x]"))))

    def test_a_trigger_named_in_a_flow_list_is_seen(self):
        self.assertTrue(any("pull_request_target" in p for p in problems(GOOD.replace("on:\n  pull_request:", "on: [pull_request_target]"))))

    def test_a_secret_in_a_pull_request_workflow_is_refused(self):
        bad = GOOD.replace("      - run: echo hi", "      - run: echo\n        env:\n          K: ${{ secrets.KEY }}")
        self.assertTrue(any("secret" in p for p in problems(bad)))
        self.assertEqual([p for p in problems(bad.replace("pull_request:", "push:")) if "secret" in p], [])

    def test_the_github_token_is_not_a_secret_for_this_rule(self):
        self.assertEqual(problems(GOOD.replace("      - run: echo hi", "      - run: echo ${{ secrets.GITHUB_TOKEN }}")), [])

    def test_a_self_hosted_runner_in_a_pull_request_workflow_is_refused(self):
        self.assertTrue(any("self-hosted" in p for p in problems(GOOD.replace("ubuntu-latest", "self-hosted"))))

    def test_a_job_without_a_time_limit_is_refused(self):
        self.assertTrue(any("no timeout-minutes" in p for p in problems(GOOD.replace("    timeout-minutes: 5\n", ""))))

    def test_a_workflow_without_a_concurrency_group_is_refused(self):
        self.assertTrue(any("concurrency" in p for p in problems(GOOD.replace("concurrency:\n  group: t\n  cancel-in-progress: true\n", ""))))

    def test_a_checkout_that_keeps_the_token_is_refused(self):
        bad = GOOD.replace("        with:\n          persist-credentials: false\n", "")
        self.assertTrue(any("persist-credentials" in p for p in problems(bad)))

    def test_text_a_pull_request_author_chose_must_not_sit_in_a_script(self):
        for expr in ("github.event.pull_request.title", "github.head_ref", "github.event.issue.body"):
            bad = GOOD.replace("echo hi", "echo ${{ " + expr + " }}")
            self.assertTrue(any("env:" in p for p in problems(bad)), expr)

    def test_the_same_text_through_env_is_fine(self):
        ok = GOOD.replace("      - run: echo hi", "      - env:\n          T: ${{ github.event.pull_request.title }}\n        run: echo \"$T\"")
        self.assertEqual(problems(ok), [])

    def test_a_multiline_script_is_read_to_its_end(self):
        bad = GOOD.replace("      - run: echo hi", "      - run: |\n          echo a\n          echo ${{ github.head_ref }}")
        self.assertTrue(any("env:" in p for p in problems(bad)))

    def test_the_real_workflows_pass(self):
        files = sorted((ROOT / ".github/workflows").glob("*.yml"))
        self.assertTrue(files)
        for f in files:
            self.assertEqual(W.problems(f.name, f.read_text(encoding="utf-8")), [], f.name)


ACTION = f"""name: x
description: y
inputs:
  a:
    default: ""
runs:
  using: composite
  steps:
    - uses: actions/setup-python@{SHA} # v7.1.0
    - shell: bash
      env:
        A: ${{{{ inputs.a }}}}
      run: echo "$A"
"""


def action_problems(text):
    return W.action_problems("actions/x", text)


class Actions(unittest.TestCase):
    def test_a_good_composite_action_passes(self):
        self.assertEqual(action_problems(ACTION), [])

    def test_an_action_pinned_to_a_tag_is_refused(self):
        self.assertTrue(any("not pinned" in p for p in action_problems(ACTION.replace(f"@{SHA} # v7.1.0", "@v7"))))

    def test_a_pin_without_a_version_comment_is_refused(self):
        self.assertTrue(any("no version comment" in p for p in action_problems(ACTION.replace(" # v7.1.0", ""))))

    def test_a_run_step_without_a_shell_is_refused(self):
        self.assertTrue(any("no shell" in p for p in action_problems(ACTION.replace("    - shell: bash\n", "    - name: z\n"))))

    def test_an_input_inside_a_script_is_refused(self):
        self.assertTrue(any("env:" in p for p in action_problems(ACTION.replace('echo "$A"', "echo ${{ inputs.a }}"))))

    def test_an_input_spelled_with_brackets_or_through_format_is_refused(self):
        for text in ("${{ inputs['a'] }}", "${{ format('{0}', inputs.a) }}", "${{ format('x') }}", "${{ toJSON(inputs) }}", "${{ fromJSON('{}').a || inputs.a }}"):
            self.assertTrue(any("env:" in p for p in action_problems(ACTION.replace('echo "$A"', "echo " + text))), text)

    def test_a_test_for_the_executable_bit_is_refused(self):
        bad = ACTION.replace('echo "$A"', 'if [ -x "$RUNNER_TEMP/compiler/rattle" ]; then echo "$A"; fi')
        self.assertTrue(any("-x" in p for p in action_problems(bad)))
        self.assertEqual(action_problems(ACTION.replace('echo "$A"', 'if [ -f "$RUNNER_TEMP/compiler/rattle" ]; then echo "$A"; fi')), [])

    def test_a_checkout_that_keeps_the_token_is_refused(self):
        bad = ACTION.replace("    - uses: actions/setup-python", f"    - uses: actions/checkout@{SHA} # v7.0.1\n    - uses: actions/setup-python")
        self.assertTrue(any("persist-credentials" in p for p in action_problems(bad)))

    def test_a_file_that_is_not_a_composite_action_is_refused(self):
        self.assertTrue(any("not a composite" in p for p in action_problems(ACTION.replace("composite", "node20"))))

    def test_every_local_action_a_workflow_uses_exists(self):
        used = set()
        for f in list((ROOT / ".github/workflows").glob("*.yml")) + list((ROOT / ".github/actions").glob("*/action.yml")):
            used |= set(__import__("re").findall(r"uses:\s*\./(\.github/actions/[\w-]+)", f.read_text(encoding="utf-8")))
        for d in used:
            self.assertTrue((ROOT / d / "action.yml").is_file(), d)

    def test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit(self):
        """Red tests must not hide the proofs, and the proofs that need the whole compiler take hours: they start at once, and the
        limit of a shard is the one that `select` wrote for it."""
        for name in ("ci.yml", "nightly.yml"):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            if "bazel_select.py" not in text:
                self.skipTest("this tree has no Bazel jobs")
            first, second = ("rattle-tests", "rattle-proofs") if name == "ci.yml" else ("tests", "proofs")
            for which in (first, second):
                job = text[text.index(f"\n  {which}:\n"):]
                job = job[:job.index("\n\n", 5)] if "\n\n" in job[5:] else job
                head = job[:job.index("steps:")]
                self.assertIn("timeout-minutes: ${{ matrix.limit }}", head, f"{name} {which}")
                self.assertIn("LIMIT: ${{ matrix.limit }}", job, f"{name} {which}")
                self.assertIn('--limit-minutes "$LIMIT"', job, f"{name} {which}")
            job = text[text.index(f"\n  {second}:\n"):]
            self.assertNotIn(first, job[:job.index("steps:")].split("needs:")[1].split("\n")[0], name)

    def test_tests_run_only_against_the_compiler_of_the_tree_they_judge(self):
        """Fresh: main's compiler of the base's trees, by its exact key. Stale or seed only: no such entry, so the run builds one.
        Never the newest entry of main's, which is how a pull request was once judged by a compiler of other sources."""
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        if "rattle-stamp:" not in text:
            self.skipTest("this tree has no stamp job")
        for name in ("rattle-tests", "rattle-proofs"):
            job = text[text.index(f"\n  {name}:\n"):]
            job = job[:job.index("\n\n", 5)] if "\n\n" in job[5:] else job
            self.assertIn("compiler-key: ${{ needs.rattle-stamp.outputs.key }}", job, name)
            self.assertIn("rattle-stamp", job[:job.index("steps:")], name)
            self.assertIn("needs.rattle-stamp.result == 'success'", job[:job.index("steps:")], name)
        stamp = text[text.index("\n  rattle-stamp:\n"):]
        stamp = stamp[:stamp.index("\n  rattle-compiler:")]
        self.assertIn("lookup-only: true", stamp)
        self.assertIn("compiler.py key", stamp)
        self.assertNotIn("restore-keys", stamp)
        build = text[text.index("\n  rattle-compiler:\n"):]
        cond = build[build.index("    if:"):build.index("runs-on")]
        self.assertIn("needs.rattle-stamp.outputs.fresh != 'true'", cond)
        action = (ROOT / ".github/actions/bazel/action.yml").read_text(encoding="utf-8")
        self.assertIn("inputs.compiler-key == ''", action.split("restore-keys:")[1].split("\n")[0])
        self.assertIn("steps.restore.outputs.cache-hit != 'true'", action)
        self.assertIn("exit 1", action.split("steps.restore.outputs.cache-hit != 'true'")[1].split("- name:")[0])

    def test_main_stores_the_compiler_under_the_key_of_its_trees(self):
        text = (ROOT / ".github/workflows/compiler.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [main]", text)
        self.assertIn("compiler.py key", text)
        self.assertIn("save: \"true\"", text)
        action = (ROOT / ".github/actions/compiler/action.yml").read_text(encoding="utf-8")
        self.assertIn("compiler.py\" key --rev HEAD", action)
        self.assertIn("key: ${{ steps.key.outputs.key }}", action)
        self.assertNotIn("github.sha }}\n", action.split("actions/cache/save")[1].split("key:")[1][:80] + "\n")

    def test_neither_rattle_job_waits_for_the_other_kind_to_have_targets(self):
        """A change that selects only proofs (or only tests) must not skip the other job: it starts with one empty shard and passes."""
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        if "rattle-proofs:" not in text:
            self.skipTest("this tree has no Bazel jobs")
        for name in ("rattle-tests", "rattle-proofs"):
            job = text[text.index(f"\n  {name}:\n"):]
            head = job[:job.index("steps:")]
            cond = head[head.index("    if:"):head.index("runs-on")]
            self.assertNotIn("outputs.tests", cond, name)
            self.assertNotIn("outputs.proofs", cond, name)
            self.assertNotIn("not_run", cond, name)

    def test_the_bazel_action_looks_for_the_checkout_at_the_root_unless_told_otherwise(self):
        """Every job of ci.yml checks the change out at the workspace root; `subject/` exists nowhere."""
        path = ROOT / ".github/actions/bazel/action.yml"
        if not path.is_file():
            self.skipTest("this tree has no bazel action")
        import re
        text = path.read_text(encoding="utf-8")
        default = re.search(r"\n  root:\n(?:    [^\n]*\n)*?    default:\s*(\S+)", text)
        self.assertIsNotNone(default)
        self.assertEqual(default.group(1), ".")

    def test_a_run_of_ci_started_by_hand_selects_everything_because_it_has_no_base(self):
        path = ROOT / ".github/workflows/ci.yml"
        text = path.read_text(encoding="utf-8")
        if "bazel_select.py" not in text:
            self.skipTest("this tree has no Bazel jobs")
        self.assertIn('if [ "$EVENT" = pull_request ]; then range=(--base "$(git rev-parse HEAD^1)" --head HEAD); else range=(--all); fi', text)
        self.assertNotIn("pull_request.base.sha }}\n          TOOLS", text)

    def test_every_cache_entry_is_restored_from_the_path_it_is_saved_from(self):
        """actions/cache makes the path a part of the version of an entry: another path is always a miss."""
        import re
        saved, restored = set(), {}
        files = sorted((ROOT / ".github/actions").glob("*/action.yml")) + sorted((ROOT / ".github/workflows").glob("*.yml"))
        for f in files:
            text = f.read_text(encoding="utf-8")
            for kind, path in re.findall(r"actions/cache/(save|restore)@\S+[^\n]*\n(?:[^\n]*\n)*?\s+path:\s*([^\n]+)", text):
                path = path.strip()
                (saved.add(path) if kind == "save" else restored.setdefault(path, f.name))
        if not saved:
            self.skipTest("this tree stores no cache entry")
        for path, name in restored.items():
            self.assertIn(path, saved, f"{name} restores {path}, which nothing saves")

    def test_the_real_actions_pass(self):
        files = sorted((ROOT / ".github/actions").glob("*/action.yml"))
        if not files:
            self.skipTest("this tree has no composite action yet")
        for f in files:
            self.assertEqual(W.action_problems(f.parent.name, f.read_text(encoding="utf-8")), [], f.name)


class CommandLine(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(Path(W.__file__).resolve()), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def test_help_options_print_usage_and_exit_successfully(self):
        for option in ("--help", "-h"):
            with self.subTest(option=option):
                result = self.run_script(option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("workflow_rules.py", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_a_missing_file_is_a_one_line_usage_error(self):
        result = self.run_script("missing-workflow-for-cli-test.yml")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1)


class WritePermission(unittest.TestCase):
    ISSUE = GOOD.replace("      contents: read", "      issues: write").replace("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    if: ${{ github.event_name != 'pull_request' }}\n")

    def test_a_write_job_that_a_pull_request_can_start_is_refused(self):
        bad = self.ISSUE.replace("    if: ${{ github.event_name != 'pull_request' }}\n", "")
        self.assertTrue(any("can run for a pull request" in p for p in problems(bad, "nightly.yml")))

    def test_the_same_job_guarded_against_pull_requests_is_fine(self):
        self.assertEqual([p for p in problems(self.ISSUE, "nightly.yml") if "pull request" in p], [])

    def test_a_guard_that_only_looks_like_one_is_refused(self):
        bad = self.ISSUE.replace("github.event_name != 'pull_request'", "github.event_name == 'pull_request'")
        self.assertTrue(any("can run for a pull request" in p for p in problems(bad, "nightly.yml")))

    def refused(self, condition):
        bad = self.ISSUE.replace("${{ github.event_name != 'pull_request' }}", condition)
        return any("can run for a pull request" in p for p in problems(bad, "nightly.yml"))

    def test_a_guard_with_an_or_beside_it_is_refused(self):
        self.assertTrue(self.refused("${{ github.event_name != 'pull_request' || always() }}"))

    def test_a_guard_under_a_not_is_refused(self):
        self.assertTrue(self.refused("${{ !(github.event_name != 'pull_request') }}"))

    def test_a_guard_in_a_comment_is_refused(self):
        self.assertTrue(self.refused("${{ true # github.event_name != 'pull_request' }}"))

    def test_a_guard_that_is_part_of_another_term_is_refused(self):
        self.assertTrue(self.refused("${{ github.event_name != 'pull_request' == false }}"))

    def test_a_guard_beside_other_terms_with_and_is_fine(self):
        self.assertFalse(self.refused("${{ always() && github.ref == 'refs/heads/main' && github.event_name != 'pull_request' }}"))

    def test_the_five_forms_that_the_review_found_are_refused(self):
        guard = "github.event_name != 'pull_request'"
        for condition in (f"${{{{ (always() && {guard} && always()) == false }}}}", f"${{{{ ! (always() && {guard} && always()) }}}}",
                          f"${{{{ always() }}}} && {guard}", f"x ${{{{ always() && {guard} && always() }}}}",
                          f"|\n      ${{{{ always() && {guard} && always() }}}}"):
            self.assertTrue(self.refused(condition), condition)

    def test_brackets_that_do_not_balance_are_refused_and_balanced_ones_are_fine(self):
        self.assertTrue(self.refused("${{ (always() && github.event_name != 'pull_request' }}"))
        self.assertFalse(self.refused("${{ always() && github.event_name != 'pull_request' && contains(fromJSON('[\"a\", \"b\"]'), needs.x.result) }}"))

    def test_write_all_and_an_inline_map_are_refused(self):
        for value in ("write-all", "{ issues: write }", "'write-all'"):
            bad = GOOD.replace("    permissions:\n      contents: read\n", f"    permissions: {value}\n")
            self.assertTrue(any("must be `{}` or a block" in p for p in problems(bad)), value)

    def test_an_empty_map_and_a_block_are_fine(self):
        self.assertEqual([p for p in problems(GOOD) if "must be" in p], [])
        ok = GOOD.replace("    permissions:\n      contents: read\n", "    permissions: {}\n")
        self.assertEqual([p for p in problems(ok) if "must be" in p], [])

    def test_a_quoted_write_is_still_a_write(self):
        bad = GOOD.replace("      contents: read", '      issues: "write"')
        self.assertTrue(any("write permission issues" in p for p in problems(bad, "ci.yml")))

    def test_issues_write_is_allowed_only_to_the_lanes_that_report(self):
        self.assertTrue(any("write permission issues" in p for p in problems(self.ISSUE, "ci.yml")))


if __name__ == "__main__":
    unittest.main()
