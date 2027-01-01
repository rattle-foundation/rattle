#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Negative controls for the CI tools themselves: plant a bug, require its tests to fail.

    python3 -B tools/ci/controls.py           # run every control
    python3 -B tools/ci/controls.py --list    # name them

Each control is (file, exact text, replacement, test module, the tests that must fail).
The text must occur exactly once, so a control whose context moved is an error, never a
silent pass. The bug is planted in a copy of the tools and workflows in a temporary folder;
the module's tests run there, and the control is caught only when exactly the named tests fail
and nothing errors. Any other result (no failure, another test failing, an import error)
fails this script. Each bug is a plausible regression of the kind a hurried change makes.

A gate that passes a skipped job, a plan that forgets a dependent crate, a workflow that
loses its `!failure()`: each is here, because a check that nobody tested can go blind.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = "tools/ci/"
WF = ".github/workflows/ci.yml"

# the steps `busy` and `ask` of the job `changed` in nightly.yml, in the right order and swapped
ORDER_OK = "      # The scheduled night always runs. It takes at most 8 of the 20 jobs of the plan (max-parallel 4 for the tests and 4 for the\n      # proofs below), so pull requests keep at least 12. A night started by hand first looks whether a pull request that\n      # touches rattle/ or antt/ is running (or whether GitHub cannot say), and then ENDS RED instead of starting: a green run\n      # would count as \"checked\" for this commit, and the scheduled night would skip it. It comes BEFORE `ask`: a step that stops the job\n      # leaves no `changed` output, and `report` starts only on `changed == 'true'` (the output of a failed job is still read).\n      - id: busy\n        if: ${{ github.event_name == 'workflow_dispatch' }}\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n        run: |\n          said=$(python3 -B tools/ci/lanes.py busy --repo \"$REPO\" --workflow ci.yml --prefix rattle/ --prefix antt/ --github-output \"$GITHUB_OUTPUT\")\n          echo \"$said\"\n          case \"$said\" in\n            busy=true*)\n              echo \"**The night did not start** ($said). The run is red on purpose; start it again when the pull requests are through.\" >> \"$GITHUB_STEP_SUMMARY\"\n              exit 1;;\n          esac\n      - id: ask\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n          SHA: ${{ github.sha }}\n          EVENT: ${{ github.event_name }}\n        run: |\n          # A manual run always runs; the night asks.\n          if [ \"$EVENT\" = schedule ]; then\n            python3 -B tools/ci/lanes.py changed --repo \"$REPO\" --workflow nightly.yml --sha \"$SHA\" --github-output \"$GITHUB_OUTPUT\"\n          else\n            echo \"changed=true\" >> \"$GITHUB_OUTPUT\"\n          fi\n"
ORDER_BAD = "      - id: ask\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n          SHA: ${{ github.sha }}\n          EVENT: ${{ github.event_name }}\n        run: |\n          # A manual run always runs; the night asks.\n          if [ \"$EVENT\" = schedule ]; then\n            python3 -B tools/ci/lanes.py changed --repo \"$REPO\" --workflow nightly.yml --sha \"$SHA\" --github-output \"$GITHUB_OUTPUT\"\n          else\n            echo \"changed=true\" >> \"$GITHUB_OUTPUT\"\n          fi\n      # The scheduled night always runs. It takes at most 8 of the 20 jobs of the plan (max-parallel 4 for the tests and 4 for the\n      # proofs below), so pull requests keep at least 12. A night started by hand first looks whether a pull request that\n      # touches rattle/ or antt/ is running (or whether GitHub cannot say), and then ENDS RED instead of starting: a green run\n      # would count as \"checked\" for this commit, and the scheduled night would skip it. It comes BEFORE `ask`: a step that stops the job\n      # leaves no `changed` output, and `report` starts only on `changed == 'true'` (the output of a failed job is still read).\n      - id: busy\n        if: ${{ github.event_name == 'workflow_dispatch' }}\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n        run: |\n          said=$(python3 -B tools/ci/lanes.py busy --repo \"$REPO\" --workflow ci.yml --prefix rattle/ --prefix antt/ --github-output \"$GITHUB_OUTPUT\")\n          echo \"$said\"\n          case \"$said\" in\n            busy=true*)\n              echo \"**The night did not start** ($said). The run is red on purpose; start it again when the pull requests are through.\" >> \"$GITHUB_STEP_SUMMARY\"\n              exit 1;;\n          esac\n"


CONTROLS = [
    (CI + "proof_job_reuse.py", 'inputs["reused"] == inputs["units"]', 'inputs["reused"] > 0',
     "test_proof_job_reuse.Weights", ("test_elapsed_once_per_job_and_no_credit_for_mixed",
                                     "test_unknown_duration_is_reported_and_excluded")),
    (CI + "proof_reuse.py", "plan.affected_crates(dirty, graph)", "dirty",
     "test_proof_reuse", "test_transitive_package_reaches_suite_and_other_workspace"),
    (CI + "proof_reuse.py", "2 * option(\"optimize_too\")", "option(\"optimize_too\")",
     "test_proof_reuse", "test_bazel_variants_and_globs"),
    # --- the toolchain that Bazel downloads is checked on every host
    ("rattle/MODULE.bazel", '        "2026-08-15/rustc-nightly-x86_64-pc-windows-msvc.tar.gz": "8c7e6f0cb74cc2212251eca5b77881c481c13fcf8fff5feffc02f4aeb62f6970",\n', "",
     "test_toolchain_sums", "test_every_part_has_its_sum_for_every_host"),
    # --- a partner's build writes the line that says how it went, and images are named by a tag
    ("tools/partners/check.py", 'startswith(f"@@RUN@@ {word} ")', 'startswith("@@RUN@@ ")',
     "test_check", ("test_a_run_line", "test_a_build_cannot_write_the_line_that_says_how_it_went")),
    ("tools/partners/check.py", "peak=${peak:-0}", "peak=$(cat /tmp/peak 2>/dev/null || echo 0)",
     "test_check", "test_a_build_cannot_add_a_result_to_the_line_through_the_peak_file"),
    ("tools/partners/check.py", "default=IMAGE, help=", 'default="python:3.13-bookworm", help=', "test_check", "test_the_default_image_is_named_by_its_digest"),
    ("tools/packages/crater.py", 'v.add_argument("--image", default=IMAGE)', 'v.add_argument("--image", default="python:3.12-slim")',
     "test_crater", "test_the_default_images_are_named_by_their_digest"),
    # --- what a live script sends to the machine that builds
    ("stack/deploy/live/gcp.sh", "  sources | dk build", '  (cd "$root" && tar -cf - stack) | dk build', "test_gcp_sources", "test_only_the_files_that_git_tracks_leave_this_machine"),
    ("stack/deploy/live/gcp.sh", "  sources | dk run", '  (cd "$root" && tar -cf - stack) | dk run', "test_gcp_sources", "test_only_the_files_that_git_tracks_leave_this_machine"),
    ("stack/deploy/live/gcp.sh", "rust:1.98.0-bookworm@sha256:82150a52ec202c1b14d7817e14516c392bb7f5cfebd88f1ed531cb37ebd39922", "rust:1.98.0-bookworm",
     "test_gcp_sources", "test_the_image_that_builds_the_generator_is_named_by_its_digest"),
    # --- plan.py: the mounts' source must select the AnTT proofs job
    (CI + "plan.py", '"lib": bool(self.antt_lib or self.mounts or self.postgres or self.spec_checks or self.full),', '"lib": bool(self.antt_lib or self.postgres or self.spec_checks or self.full),',
     "test_plan", "test_the_reference_mounts_and_their_source_select_the_library_check_only"),
    # --- plan.py: the everyday spec-checks project must select it too, and the job must check it with no axiom
    (CI + "plan.py", '"lib": bool(self.antt_lib or self.mounts or self.postgres or self.spec_checks or self.full),', '"lib": bool(self.antt_lib or self.mounts or self.postgres or self.full),',
     "test_plan", ("test_the_everyday_spec_checks_select_the_library_check_and_no_antt_test",
                   "test_the_everyday_spec_checks_rule_and_the_unread_rule_meet_without_taking_from_each_other",
                   "test_a_green_ci_ok_needs_the_everyday_spec_checks_checked_never_a_silent_skip")),
    (WF, '          ./target/release/antt check --no-cache ../rattle/benchmarks/everyday/spec-checks/src\n', '',
     "test_plan", "test_the_antt_job_checks_the_everyday_spec_checks_with_the_checker_it_built"),
    (WF, '          if got != ("accepted", [], []):\n', '          if False:\n',
     "test_plan", "test_the_antt_job_checks_the_everyday_spec_checks_with_the_checker_it_built"),
    # --- plan.py: the PostgreSQL crate must select it too, for the framing proof, and the job must check that proof
    (CI + "plan.py", '"lib": bool(self.antt_lib or self.mounts or self.postgres or self.spec_checks or self.full),', '"lib": bool(self.antt_lib or self.mounts or self.spec_checks or self.full),',
     "test_plan", ("test_the_postgres_crate_selects_the_library_check_and_no_antt_test",
                   "test_a_green_ci_ok_needs_the_framing_proof_checked_never_a_silent_skip",
                   "test_the_postgres_rule_and_the_quiet_stack_rule_meet_without_taking_from_each_other")),
    (WF, '      - name: The proof about the first PostgreSQL message checks\n        run: ./target/release/antt check --no-cache ../stack/postgres/src/framing/src\n', "",
     "test_plan", "test_the_antt_job_checks_the_framing_proof_with_the_checker_it_built"),
    # A required check is judged by the newest run of its workflow: no run may leave it out (#549 stayed blocked after edits).
    (WF, 'types: [opened, synchronize, reopened, ready_for_review]', 'types: [opened, synchronize, reopened, ready_for_review, edited]',
     "test_workflow_rules", 'test_ci_does_not_run_on_an_edit_and_runs_again_on_a_reopen'),
    (WF, 'types: [opened, synchronize, reopened, ready_for_review]', 'types: [opened, synchronize, ready_for_review]',
     "test_workflow_rules", 'test_ci_does_not_run_on_an_edit_and_runs_again_on_a_reopen'),
    (WF, "    name: ci-ok\n", "    name: ${{ github.event.action == 'edited' && 'ci-edit' || 'ci-ok' }}\n",
     "test_workflow_rules", 'test_every_run_of_a_required_checks_workflow_makes_the_check'),
    (WF, "    if: ${{ always() }}\n    needs: [plan, stage1-repo", "    if: ${{ always() && github.event.action != 'edited' }}\n    needs: [plan, stage1-repo",
     "test_workflow_rules", 'test_every_run_of_a_required_checks_workflow_makes_the_check'),
    ('.github/workflows/description.yml', "    name: description\n    runs-on", "    name: description\n    if: ${{ github.event.action != 'edited' }}\n    runs-on",
     "test_workflow_rules", 'test_every_run_of_a_required_checks_workflow_makes_the_check'),
    (WF, "        if: ${{ github.event_name == 'pull_request' && github.event.pull_request.base.ref != github.event.repository.default_branch }}", "        if: ${{ github.event_name == 'pull_request' && false }}",
     "test_workflow_rules", 'test_the_gate_is_red_for_a_base_that_is_not_the_default'),
    (WF, "    if: ${{ !cancelled() && !failure() && needs.plan.result == 'success' && github.event_name != 'merge_group' && fromJSON(needs.plan.outputs.plan).lean[0]", "    if: ${{ !cancelled() && !failure() && github.event_name != 'merge_group' && fromJSON(needs.plan.outputs.plan).lean[0]",
     "test_workflow_rules", 'test_a_job_that_runs_when_another_was_skipped_still_needs_the_plan_to_have_run'),
    # A compiler out of the cache is used only if main published its sum.
    ('.github/workflows/ci.yml', '      fresh: ${{ steps.said.outputs.fresh }}', '      fresh: ${{ steps.look.outputs.cache-hit }}',
     'test_workflow_rules', 'test_the_stamp_calls_an_entry_fresh_only_if_main_published_a_sum_for_it'),
    ('.github/workflows/ci.yml', '            elif python3 -B trusted/tools/ci/compiler.py main-sums --key "$KEY" --repo "$REPO" > "$RUNNER_TEMP/sums"; then', '            elif true; then',
     'test_workflow_rules', 'test_the_stamp_calls_an_entry_fresh_only_if_main_published_a_sum_for_it'),
    ('.github/workflows/ci.yml', '  rattle-tests:\n    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && (needs.rattle-remote.result != \'success\' || needs.rattle-remote.outputs.outcome != \'pass\' || vars.BUILDBUDDY_COMPARE == \'on\') && needs.rattle-stamp.result == \'success\' && needs.rattle-select.result == \'success\' && contains(fromJSON(\'["success", "skipped"]\'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n', '  rattle-tests:\n    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && (needs.rattle-remote.result != \'success\' || needs.rattle-remote.outputs.outcome != \'pass\' || vars.BUILDBUDDY_COMPARE == \'on\') && needs.rattle-stamp.result == \'success\' && needs.rattle-select.result == \'success\' && contains(fromJSON(\'["success", "skipped"]\'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n',
     'test_workflow_rules', 'test_the_jobs_that_ask_what_main_published_may_read_the_runs_of_the_repository'),
    ('.github/workflows/ci.yml', '      contents: read\n      actions: read\n    outputs:\n      outcome:', '      contents: read\n    outputs:\n      outcome:',
     'test_workflow_rules', 'test_the_jobs_that_ask_what_main_published_may_read_the_runs_of_the_repository'),
    ('.github/actions/bazel/action.yml', 'if ! python3 -B "$TOOLS/tools/ci/compiler.py" verify --key "$KEY"', 'if false && python3 -B "$TOOLS/tools/ci/compiler.py" verify --key "$KEY"',
     'test_workflow_rules', 'test_the_bazel_action_compares_what_it_restored_with_what_main_published_before_it_uses_it'),
    ('.github/actions/bazel/action.yml', 'if [ "$EXACT" = true ]; then\n            echo "::error::', 'if [ "$EXACT" = never ]; then\n            echo "::error::',
     'test_workflow_rules', 'test_the_bazel_action_compares_what_it_restored_with_what_main_published_before_it_uses_it'),
    ('.github/actions/compiler/action.yml', '        if ! python3 -B "$TOOLS/tools/ci/compiler.py" verify --key "$KEY" --repo "$REPO" --file "$RUNNER_TEMP/compiler/rattle"; then\n          echo "::warning::the cached compiler is not one that main published: it is not used, the seed builds the tree"\n          rm -rf "$RUNNER_TEMP/compiler"\n        fi', '        true',
     'test_workflow_rules', 'test_the_compiler_action_builds_only_with_a_compiler_that_main_published'),
    ('.github/actions/publish/action.yml', "      if: ${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}\n", '',
     'test_workflow_rules', 'test_only_a_push_to_main_publishes_and_both_places_that_store_a_compiler_do'),
    ('.github/workflows/compiler.yml', "        if: ${{ steps.said.outputs.published == 'false' }}\n        uses: ./.github/actions/publish", '        uses: ./.github/actions/publish',
     'test_workflow_rules', 'test_only_a_push_to_main_publishes_and_both_places_that_store_a_compiler_do'),
    ('tools/ci/compiler.py', 'run.get("head_branch") != "main" or run.get("head_repository_id") != run.get("repository_id")', 'False',
     'test_compiler', 'test_an_artifact_of_a_pull_request_or_a_fork_is_not_main'),
    ('tools/ci/compiler.py', '(info.get("event"), info.get("path"), info.get("head_branch"), info.get("status"), info.get("conclusion")) != ("push", PUBLISHER, "main", "completed", "success")', 'False',
     'test_compiler', ('test_a_run_that_is_not_a_successful_push_of_the_publishing_workflow_of_this_repository_is_not_main',
                       'test_a_pull_request_an_expired_binary_and_a_sum_from_another_run_do_not_count')),
    ('tools/ci/compiler.py', '(info.get("head_repository") or {}).get("full_name") != repo', 'False',
     'test_compiler', 'test_a_run_that_is_not_a_successful_push_of_the_publishing_workflow_of_this_repository_is_not_main'),
    ('tools/ci/compiler.py', 'if m and not other.get("expired"):', 'if m:',
     'test_compiler', 'test_an_expired_artifact_and_a_name_of_another_tree_are_not_taken'),
    ('tools/ci/compiler.py', 'if not STAMP.match(stamp) or not REPO.match(repo):', 'if False:',
     'test_compiler', 'test_a_stamp_or_a_repository_that_is_not_one_is_refused_before_anything_is_asked'),
    ('tools/ci/compiler.py', '        if mine in sums:', '        if True:',
     'test_compiler', 'test_the_command_verifies_a_file_only_when_main_published_its_sum'),
    ('tools/ci/compiler.py', 'if artifact.get("expired") or run.get("head_branch")', 'if run.get("head_branch")',
     'test_compiler', 'test_an_expired_artifact_and_a_name_of_another_tree_are_not_taken'),
    ('tools/ci/compiler.py', '&per_page=100&page={page}"', '&per_page=100"',
     'test_compiler', 'test_artifacts_of_forks_that_fill_the_first_pages_do_not_hide_what_main_published'),
    ('tools/ci/compiler.py', 'if len(found) < 100 or enough():', 'if len(found) < 100:',
     'test_compiler', 'test_no_page_is_asked_for_after_the_one_with_main_s_run_and_never_more_than_the_limit'),
    # The check of our own proofs is required, and reports in the merge queue.
    ('.github/rulesets/main.json', ',\n          { "context": "contracts", "integration_id": 15368 }', '',
     'test_workflow_rules', 'test_every_required_check_has_a_workflow_that_runs_for_both_events_and_for_every_path'),
    ('.github/workflows/contracts.yml', '  merge_group:\n    types: [checks_requested]\n', '',
     'test_workflow_rules', 'test_every_required_check_has_a_workflow_that_runs_for_both_events_and_for_every_path'),
    ('.github/workflows/contracts.yml', "        if: ${{ github.event_name == 'merge_group' }}\n", "        if: ${{ github.event_name == 'never' }}\n",
     'test_workflow_rules', 'test_the_contracts_job_does_nothing_in_the_merge_queue_and_reads_the_change_only_for_a_pull_request'),
    ('.github/workflows/contracts.yml', "      - name: Compare the contracts with the base\n        if: ${{ github.event_name == 'pull_request' }}\n", '      - name: Compare the contracts with the base\n',
     'test_workflow_rules', 'test_the_contracts_job_does_nothing_in_the_merge_queue_and_reads_the_change_only_for_a_pull_request'),
    # --- check.py: a failing step must not fill the summary past what GitHub takes
    ("tools/check.py", 'kept = [r if len(r) <= width else r[:width] + f" ... ({len(r) - width} more characters)" for r in rows[-lines:]]',
     "kept = list(rows[-lines:])", "test_steps", "test_one_huge_line_or_many_lines_stay_far_below_the_size_github_takes"),
    ("tools/check.py", "rows[-lines:]]\n    cut =", "rows]\n    cut =",
     "test_steps", "test_one_huge_line_or_many_lines_stay_far_below_the_size_github_takes"),
    # --- steps.py: a folder of tests that no job runs is not noticed, as those of cargo-rattle were not
    (CI + "steps.py", "    left = folders - run - set(BY_HAND)\n", "    left = set()\n",
     "test_steps", ("test_a_folder_of_tests_that_nobody_runs_is_found", "test_a_workflow_that_only_names_the_folder_does_not_run_its_tests")),
    (CI + "steps.py", 'r"test_[\\w-]*\\.py", workflows)', 'r"", workflows)',
     "test_steps", "test_a_workflow_that_only_names_the_folder_does_not_run_its_tests"),
    # --- a step that needs GNU's tools is passed over elsewhere, never on Linux, where CI runs it
    (CI + "steps.py", '    if sys.platform == "linux":\n        return None\n    others', '    others', "test_steps",
     "test_a_step_for_gnu_tools_names_the_ones_that_another_system_lacks"),
    # --- gate.py: the one required check
    # A required job that was skipped passes.
    (CI + "gate.py", "        elif job in required and result != PASSED:", "        elif job in required and result == \"failure\":",
     "test_gate", ("test_a_skipped_required_job_is_red", "test_a_cancelled_required_job_is_red",
                   "test_the_command_line_exits_one_when_red_and_zero_when_green", "test_the_report_names_each_problem",
                   "test_a_pass_does_not_excuse_the_compiler_job", "test_a_pass_excuses_the_test_and_proof_jobs_and_no_others",
                   "test_a_pass_with_no_count_or_no_outputs_is_not_a_pass", "test_a_remote_run_that_is_not_in_the_gates_needs_excuses_nothing",
                   "test_every_answer_but_pass_leaves_the_skipped_jobs_red", "test_skipped_jobs_with_no_remote_run_are_red",
                   "test_the_run_itself_must_have_succeeded")),
    # A job that nothing required, and that was cancelled, passes.
    (CI + "gate.py", 'FINE_WHEN_NOT_REQUIRED = {"success", "skipped"}', 'FINE_WHEN_NOT_REQUIRED = {"success", "skipped", "cancelled"}',
     "test_gate", "test_a_cancelled_job_that_nothing_required_is_still_red"),
    # A required job that the gate does not wait for is not noticed.
    (CI + "gate.py", "        if job not in needs:\n", "        if False:\n",
     "test_gate", "test_a_required_job_the_gate_does_not_wait_for_is_red"),
    # A plan job that was skipped or cancelled is taken for a plan.
    # --- plan.py: what a change selects
    # Only the crates that use a changed crate directly are selected.
    (CI + "plan.py", "        for name, (_, deps) in graph.items():\n            if name not in reach and deps & reach:",
     "        for name, (_, deps) in graph.items():\n            if name not in reach and deps & set(changed):",
     "test_plan", "test_a_crate_change_reaches_the_crates_built_on_it_and_no_others"),
    # A path that no rule knows no longer selects everything.
    (CI + "plan.py", '        self.full.append(f"no rule for {path}")\n', "",
     "test_plan", "test_a_path_no_rule_knows_selects_everything"),
    # The shallowest crate folder wins, so a kernel's sub-crate is taken for its parent.
    (CI + "plan.py", "(best is None or len(rel) > len(graph[best][0]))", "(best is None or len(rel) < len(graph[best][0]))",
     "test_plan", "test_the_deepest_crate_folder_wins"),
    # A draft is held to the heavy stage as well.
    (CI + "plan.py", "if not (draft and j in HEAVY)]", "if not (False and j in HEAVY)]",
     "test_plan", ("test_a_draft_does_not_require_the_heavy_stage", "test_a_draft_does_not_require_them")),
    # The merge queue stops requiring the landing gate.
    (CI + "plan.py", '            jobs += ["landing", "macos"]', '            jobs += ["macos"]',
     "test_plan", "test_the_merge_queue_adds_the_landing_gate_and_drops_the_pull_request_tests"),
    # The merge queue runs only the controls that a pull request would.
    (CI + "plan.py", '        return event == "merge_group" and bool(self.stack_files or self.rows_changed)', "        return False",
     "test_plan", ("test_the_merge_queue_runs_every_control_when_stack_changed", "test_a_change_that_only_adds_a_control_runs_the_controls_of_its_crate")),
    # An unreadable dependency graph no longer selects everything.
    (CI + "plan.py", '        p.full.append("the antt dependency graph could not be read")\n', "        pass\n",
     "test_plan", "test_an_unreadable_graph_selects_everything"),
    # A crate that was never timed counts as free, so it always lands in the quick tier.
    (CI + "plan.py", "shards.DEFAULT_SECONDS if measured else FAST_SECONDS + 1.0", "0.0",
     "test_plan", ("test_crates_that_were_never_timed_are_not_free", "test_with_no_timings_at_all_nothing_is_quick")),
    # A change to the CI no longer says where to test it.
    (CI + "gate.py", "and plan.get(\"event\") == \"pull_request\"", "and False",
     "test_gate", "test_a_change_to_the_ci_says_where_to_test_it"),
    # A change to the CI tools no longer requires their controls.
    (CI + "plan.py", "            self.ci = self.scripts = True\n", "            self.scripts = True\n",
     "test_plan", "test_a_change_to_ci_requires_its_controls"),
    # --- unread.py: a folder with no BUILD file, and what every rule reads
    (CI + "unread.py", "    if GLOBAL.search(path) and not README.match(path):\n        return None\n", "",
     "test_unread", "test_what_every_rule_reads_stays_read_but_the_readmes_of_the_bootstrap_folder"),
    (CI + "unread.py", "    if not known(build_text):\n", "    if build_text is None:\n",
     "test_unread", ("test_anything_in_doubt_is_read", "test_a_glob_that_is_not_a_list_of_strings_is_in_doubt",
                     "test_a_glob_that_may_return_folders_is_in_doubt", "test_what_computes_a_name_leaves_the_file_in_doubt")),
    (CI + "unread.py", "any(_matches(a or b, name) for a, b in STRING.findall(build_text))", "any((a or b) == name for a, b in STRING.findall(build_text))",
     "test_unread", ("test_a_file_it_names_or_globs_is_read", "test_a_folder_named_as_a_source_reads_what_is_in_it",
                     "test_a_glob_of_plain_strings_is_judged_by_its_patterns", "test_a_label_written_with_a_colon_in_the_root_build_file_reads_the_file",
                     "test_a_root_build_that_reads_the_folder_makes_it_read")),
    (CI + "unread.py", "and not (labelled is not None and labelled(name))", "",
     "test_unread", "test_a_label_of_the_root_package_in_another_build_file_makes_the_file_read"),
    # The target of a link is taken for a file that nothing reads.
    (CI + "unread.py", " or tree.linked(path) or not tree.root_at_base", " or not tree.root_at_base",
     "test_unread", ("test_the_target_of_a_link_is_read", "test_a_file_below_a_linked_folder_is_read", "test_a_chain_of_links_is_followed_to_its_end",
                     "test_a_link_that_the_change_removes_still_reads_its_target", "test_a_link_that_the_change_adds_reads_its_target",
                     "test_a_chain_of_folders_reads_every_link_on_the_way", "test_a_link_that_loops_is_in_doubt",
                     "test_a_link_through_dot_dot_after_a_link_is_in_doubt", "test_a_link_to_a_folder_in_the_middle_of_a_link_path_is_read",
                     "test_the_same_when_the_change_removes_the_link_to_the_folder")),
    # A file that Bazel loads (a deleted BUILD file, a .bzl file) is taken for a file of the root package.
    (CI + "unread.py", "    if BAZEL_FILE.search(path):\n        return None\n", "",
     "test_unread", "test_a_file_that_bazel_loads_is_never_unread"),
    # A file whose package the change deletes is taken for a file of no package.
    (CI + "unread.py", " or not tree.root_at_base(path, \"rattle\")", "",
     "test_unread", ("test_a_file_of_a_package_that_the_change_deletes_is_not_unread",)),
    (CI + "plan.py", "        if why:\n            self.docs = True\n            return self.note(path, \"rattle, \" + why)\n", "",
     "test_plan", ("test_a_new_folder_with_no_build_file_under_rattle_selects_no_bazel_target",
                   "test_the_target_of_a_link_and_a_file_of_a_deleted_package_are_selected",
                   "test_the_everyday_spec_checks_rule_and_the_unread_rule_meet_without_taking_from_each_other")),
    (CI + "bazel_select.py", "            changed.remove(path)\n", "            pass\n",
     "test_bazel_select", "test_a_new_folder_with_no_build_file_reaches_nothing_and_says_so"),
    # --- stack_scope.py
    (CI + "stack_scope.py", "        if folder not in reach and deps & reach:", "        if folder not in reach and deps & changed:",
     "test_stack_scope", ("test_a_crate_change_reaches_every_crate_built_on_it", "test_parts_follow_the_number_of_controls",
                       "test_extra_crates_run_without_the_crates_built_on_them")),
    # A folder that a Rust source includes a file from is quiet again: the lsp tests would run on a changed page unseen.
    (CI + "stack_scope.py", "    return path not in included_files\n", "    return True\n",
     "test_stack_scope", ("test_a_file_that_a_rust_source_includes_is_never_quiet",)),
    # A folder in which a control plants a bug is quiet: that control would never run for a change to it.
    (CI + "stack_scope.py", "or parts[1] in planted_in:", ":",
     "test_stack_scope", "test_a_folder_that_a_control_plants_a_bug_in_is_never_quiet"),
    # test.sh may name a folder and the plan still calls it quiet.
    (CI + "stack_scope.py", '    if re.search(r"(?<![\\w.-])" + re.escape(parts[1]) + r"(?![\\w.-])", test_sh):\n        return False\n', "",
     "test_stack_scope", "test_a_folder_that_test_sh_names_is_never_quiet"),
    # A change to the code around the list is taken for a change of rows.
    (CI + "stack_scope.py", "        if [ast.dump(n) for n in rest_old] != [ast.dump(n) for n in rest_new]:\n            return None\n", "",
     "test_stack_scope", "test_a_change_to_the_code_around_the_list_runs_everything"),
    # A row counts as new only when its planted file is new: an altered row is not seen.
    (CI + "stack_scope.py", "crates = {r[0] for r in rows_new if repr(r) not in seen}", "crates = {r[0] for r in rows_new if r[1] not in {q[1] for q in rows_old}}",
     "test_stack_scope", "test_an_altered_row_names_its_crate"),
    # A row of a crate that test.sh does not build is accepted.
    (CI + "stack_scope.py", "    return crates if crates <= set(folders) else None\n", "    return crates\n",
     "test_stack_scope", "test_a_row_of_a_folder_that_test_sh_does_not_build_runs_everything"),
    # The merge queue takes a rows-only change of controls.py for a small one.
    (CI + "plan.py", "bool(self.stack_files or self.rows_changed)", "bool(self.stack_files)",
     "test_plan", "test_a_change_that_only_adds_a_control_runs_the_controls_of_its_crate"),
    # The night runs the controls of a list of crates, not of every crate.
    (".github/workflows/nightly.yml", '        run: python3 -B stack/controls.py --shard "$PART/$PARTS"\n', '        run: python3 -B stack/controls.py --shard "$PART/$PARTS" log\n',
     "test_stack_scope", "test_the_night_runs_every_planted_bug_of_stack"),
    # The night leaves out one part of AnTT's long tests.
    (".github/workflows/nightly.yml", "          - part: names-2\n            limit: 80\n", "",
     "test_antt_long", "test_the_night_runs_every_part"),
    # A red part of AnTT's long tests leaves the night green.
    (".github/workflows/nightly.yml", "select, tests, antt-long, proofs,", "select, tests, proofs,",
     "test_antt_long", "test_a_red_part_makes_the_night_red"),
    # The long tests start beside the proofs, and the night takes more jobs than its plan.
    (".github/workflows/nightly.yml", "    needs: [changed, proofs]\n", "    needs: changed\n",
     "test_antt_long", "test_it_starts_after_the_proofs_also_when_they_failed"),
    # A test name that matches nothing counts as passed: the harness says "ok. 0 passed".
    (CI + "antt_long.py", "    if ran == 0 or name and ran != 1:\n", "    if name and ran > 1:\n",
     "test_antt_long", ("test_a_name_that_ran_nothing_is_a_failure", "test_one_failure_fails_the_part_and_the_rest_still_runs")),
    # The last name of the list is in no part.
    (CI + "antt_long.py", 'PARTS.index("names-1")::2]', 'PARTS.index("names-1"):-1:2]',
     "test_antt_long", "test_the_parts_together_run_each_test_of_the_real_lists_once"),
    # A word of LANDING_SKIP that is not package:target is passed over.
    (CI + "antt_long.py", "    if odd or len(set(words)) != len(words):\n", "    if False:\n",
     "test_antt_long", "test_no_word_of_the_programs_is_dropped_unseen"),
    # The variables of the build differ from those of cache.yml, so the cache of main is never read.
    (".github/workflows/nightly.yml", "      CARGO_TERM_COLOR: always\n", "",
     "test_antt_long", "test_it_reads_the_build_cache_that_main_writes"),
    # A list that was not found counts as an empty one.
    (CI + "antt_long.py", "    if ALONE not in programs or len(programs) < 2 or len(names) < 2:\n", "    if False:\n",
     "test_antt_long", "test_a_list_that_cannot_be_read_stops_the_run"),
    # The exit status of a program without the test harness is not looked at.
    (CI + "antt_long.py", "    if status != 0:\n        return f\"ended", "    if status != 0 and harness:\n        return f\"ended",
     "test_antt_long", "test_a_program_without_the_harness_goes_by_its_status"),
    # A failed test is told, and the part ends green.
    (CI + "antt_long.py", "            bad += 1\n", "",
     "test_antt_long", "test_one_failure_fails_the_part_and_the_rest_still_runs"),
    # The report of the night does not wait for the planted bugs.
    (".github/workflows/nightly.yml", "proofs, stack-plan, stack-controls, lean]", "proofs, lean]",
     "test_stack_scope", "test_a_red_part_makes_the_night_red"),
    # A folder becomes quiet by itself, without being named in QUIET.
    (CI + "stack_scope.py", "parts[1] not in QUIET or ", "",
     "test_stack_scope", "test_a_new_folder_is_not_quiet_by_itself"),
    # controls.py is run, not read.
    (CI + "stack_scope.py", "            return ast.literal_eval(node.value)\n",
     "            ns = {\"__name__\": \"x\", \"__file__\": str(path)}\n            exec(Path(path).read_text(encoding=\"utf-8\"), ns)\n            return ns[\"CONTROLS\"]\n",
     "test_stack_scope", "test_controls_are_read_as_data_and_never_run"),
    # Linux takes a skipped test for one that cannot run there. The text is in two pieces, so that this row is not a second match.
    (CI + "controls.py", 'if platform in ("win32", ' '"darwin") and not fails', 'if platform in ("win32", ' '"darwin", "linux") and not fails',
     "test_controls_choice", "test_a_skip_is_told_apart_on_windows_and_a_mac_and_is_a_miss_elsewhere"),
    # --- shards.py
    # The longest program goes on the fullest shard.
    (CI + "shards.py", "        i = min(range(n), key=lambda j: (load[j], j))", "        i = max(range(n), key=lambda j: (load[j], j))",
     "test_shards", ("test_the_split_is_even_by_time", "test_the_commands_of_all_shards_together_run_every_program")),
    # A program that has no time is weighed as nothing.
    (CI + "shards.py", "return {u: max(known.get(whole(u)[0], default) / whole(u)[2], 0.1) for u in units}", "return {u: known.get(whole(u)[0], 0.0) / whole(u)[2] for u in units}",
     "test_shards", "test_a_unit_without_a_time_gets_the_median_never_zero"),
    # The doc tests are never run.
    # A program of any length stays in a pull request's shards.
    (CI + "shards.py", "if sec > HEAVY_SECONDS and pieces_of(u, timings) == 1}", "if sec > 10 ** 9}",
     "test_shards", ("test_a_program_too_long_for_a_pull_request_is_left_to_the_merge_queue",
                     "test_a_program_that_can_be_cut_is_no_longer_left_to_the_merge_queue")),
    # The doc tests go on the same cargo call as the other targets, which cargo refuses.
    (CI + "shards.py", '            lines.append(cargo + " --doc")', '            lines.append(cargo + " " + " ".join(args) + " --doc")',
     "test_shards", ("test_the_doc_tests_never_share_a_cargo_call_with_other_targets",
                     "test_the_commands_of_all_shards_together_run_every_program")),
    (CI + "shards.py", 'if t.get("doctest", True) and "lib" in kind:', "if False:",
     "test_shards", ("test_the_units_of_a_crate_are_its_programs", "test_the_commands_of_all_shards_together_run_every_program",
                     "test_a_skipped_program_is_left_out_and_the_crate_is_then_named_by_its_programs")),
    # A cut of a program: the first test of every piece is skipped, so the last piece runs one too few and the first is run twice.
    (CI + "shards.py", "    return sorted(mine + [name for name in names if name not in heavy][k - 1::n])",
     "    return sorted(mine + [name for name in names if name not in heavy][k::n])",
     "test_shards", ("test_the_pieces_cover_every_test_name_once", "test_the_slow_tests_are_spread_over_the_pieces_and_every_test_is_still_run_once",
                     "test_a_piece_runs_its_names_with_exact_and_fails_when_a_test_fails")),
    # The slow tests are not spread: every piece takes the ones that its names happen to give it.
    (CI + "shards.py", "    heavy = {name: sec for name, sec in (slow or {}).items() if name in present}", "    heavy = {}",
     "test_shards", "test_the_slow_tests_are_spread_over_the_pieces_and_every_test_is_still_run_once"),
    # A test that was slow is put on every piece (a name that is in the list is taken by each).
    (CI + "shards.py", "        if j == k - 1:\n            mine.append(name)", "        if True:\n            mine.append(name)",
     "test_shards", "test_the_slow_tests_are_spread_over_the_pieces_and_every_test_is_still_run_once"),
    # A program with three tests is cut into five pieces, which are then empty.
    (CI + "shards.py", "    return n if timings.get(\"tests\", {}).get(unit, 0) >= n * MIN_TESTS_PER_PIECE else 1",
     "    return n",
     "test_shards", ("test_a_long_program_with_many_tests_is_cut_and_nothing_else_is",
                     "test_a_program_that_can_be_cut_is_no_longer_left_to_the_merge_queue",
                     "test_a_program_too_long_for_a_pull_request_is_left_to_the_merge_queue")),
    # A program that cannot be listed passes without running a test.
    (CI + "shards.py", "    if not names:\n        print(f\"shards.py: no test of", "    if False:\n        print(f\"shards.py: no test of",
     "test_shards", "test_a_piece_of_a_program_that_cannot_be_listed_fails_and_never_passes_empty"),
    # A piece runs a name as a filter, so one test also runs every test whose name contains it.
    (CI + "shards.py", '"--", "--exact", *batch]', '"--", *batch]',
     "test_shards", "test_a_piece_runs_its_names_with_exact_and_fails_when_a_test_fails"),
    # The names that do not fill a last batch are dropped.
    (CI + "shards.py", "    if batch:\n        yield batch", "    if False:\n        yield batch",
     "test_shards", ("test_names_are_batched_to_fit_a_command_line_and_none_is_lost",
                     "test_a_piece_runs_its_names_with_exact_and_fails_when_a_test_fails")),
    # A failing batch of a piece is forgotten, so the piece passes.
    (CI + "shards.py", "        bad += bool(subprocess.run(line, cwd=antt_dir).returncode)", "        subprocess.run(line, cwd=antt_dir)",
     "test_shards", "test_a_piece_runs_its_names_with_exact_and_fails_when_a_test_fails"),
    # A program that can be cut stays out of the pull request's shards, as before.
    (CI + "shards.py", "if sec > HEAVY_SECONDS and pieces_of(u, timings) == 1}", "if sec > HEAVY_SECONDS}",
     "test_shards", "test_a_program_that_can_be_cut_is_no_longer_left_to_the_merge_queue"),
    # The pieces are weighed as the whole program, so they all land on one shard.
    (CI + "shards.py", "known.get(whole(u)[0], default) / whole(u)[2]", "known.get(whole(u)[0], default)",
     "test_shards", "test_the_pieces_weigh_what_the_program_weighs"),
    # No test is ever kept as slow.
    (CI + "timings.py", "float(m.group(2)) >= SLOW_TEST:", "float(m.group(2)) >= 10 ** 9:",
     "test_timings", "test_the_slow_tests_of_a_program_are_kept_by_name_and_the_quick_ones_are_not"),
    # The counts of tests are not written.
    (CI + "timings.py", "            tests[current] = tests.get(current, 0) + int(m.group(1))", "            pass",
     "test_timings", "test_the_tests_of_each_program_are_counted_for_the_cutting_of_long_ones"),
    # --- workflow_rules.py
    # Any mention of the guard counts, whatever stands beside it.
    (CI + "workflow_rules.py", '    if "${{" in text or "}}" in text:\n        return False\n    if "||" in text or re.search(r"!\\s*\\(", text) or "#" in text:\n        return False\n    terms = [term.strip() for term in text.split("&&")]\n    if not all(balanced(term) for term in terms):\n        return False\n    return any(term in GUARDS for term in terms)',
     "    return any(g in text for g in GUARDS)",
     "test_workflow_rules", ("test_a_guard_with_an_or_beside_it_is_refused", "test_a_guard_under_a_not_is_refused",
                             "test_a_guard_in_a_comment_is_refused", "test_a_guard_that_is_part_of_another_term_is_refused",
                             "test_the_five_forms_that_the_review_found_are_refused",
                             "test_brackets_that_do_not_balance_are_refused_and_balanced_ones_are_fine")),
    # The guard may be any part of the condition, not one whole term.
    (CI + "workflow_rules.py", "    return any(term in GUARDS for term in terms)", '    return any(g in text for g in GUARDS)',
     "test_workflow_rules", "test_a_guard_that_is_part_of_another_term_is_refused"),
    # Text around `${{ }}` is not looked at.
    (CI + "workflow_rules.py", '    if "${{" in text or "}}" in text:\n        return False\n', "",
     "test_workflow_rules", "test_the_five_forms_that_the_review_found_are_refused"),
    # Brackets are not counted.
    (CI + "workflow_rules.py", "    if not all(balanced(term) for term in terms):\n        return False\n", "",
     "test_workflow_rules", ("test_the_five_forms_that_the_review_found_are_refused", "test_brackets_that_do_not_balance_are_refused_and_balanced_ones_are_fine")),
    # BuildBuddy: the run takes a result that was in the cache before it.
    (CI + "remote.py", '"--noremote_accept_cached", ', "",
     "test_workflow_rules", "test_bazel_takes_no_cached_result_and_no_action_may_be_answered_by_another_ones_run"),
    # BuildBuddy: the answer of an identical action that somebody else started is taken.
    (CI + "remote.py", '"--modify_execution_info=.*=+no-remote-cache", ', "",
     "test_workflow_rules", "test_bazel_takes_no_cached_result_and_no_action_may_be_answered_by_another_ones_run"),
    (CI + "remote.py", "[*root_flags, *extra], instance, helper", "[*root_flags, *extra], a.instance, helper",
     "test_remote", ("test_every_run_has_a_cache_name_of_its_own", "test_the_key_is_in_no_command_and_no_stream_is_opened")),
    (CI + "remote.py", "if status == 0 and CACHED.search", "if False and CACHED.search",
     "test_remote", "test_a_result_from_a_cache_is_not_a_pass"),
    (CI + "remote.py", ", *FRESH_STARTUP]", "]",
     "test_workflow_rules", "test_no_repository_rule_is_answered_by_the_cache"),
    # BuildBuddy: the job is a container job again, so main's compiler is looked for under another path.
    (WF, "    outputs:\n      outcome: ${{ steps.remote.outputs.outcome }}", "    container:\n      image: x\n    outputs:\n      outcome: ${{ steps.remote.outputs.outcome }}",
     "test_workflow_rules", "test_the_job_has_no_container_of_its_own"),
    # BuildBuddy: the value of the key is written into the command line of docker.
    (WF, "--env BUILDBUDDY_API_KEY --env RUNNER_TEMP", '--env BUILDBUDDY_API_KEY="$BUILDBUDDY_API_KEY" --env RUNNER_TEMP',
     "test_plan", "test_the_key_is_given_to_the_one_step_that_runs_remote_py_and_to_no_command_line"),
    # Red tests hide the proofs.
    (WF, '    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && (needs.rattle-remote.result != \'success\' || needs.rattle-remote.outputs.outcome != \'pass\' || vars.BUILDBUDDY_COMPARE == \'on\') && needs.rattle-stamp.result == \'success\' && needs.rattle-select.result == \'success\' && contains(fromJSON(\'["success", "skipped"]\'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}',
     '    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote, rattle-tests]\n    if: ${{ !cancelled() && (needs.rattle-remote.result != \'success\' || needs.rattle-remote.outputs.outcome != \'pass\' || vars.BUILDBUDDY_COMPARE == \'on\') && needs.rattle-stamp.result == \'success\' && needs.rattle-select.result == \'success\' && contains(fromJSON(\'["success", "skipped"]\'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}',
     "test_workflow_rules", "test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit"),
    # A shard has the same limit as every other, and the proofs that take hours are killed at two.
    (WF, '    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}',
     "    timeout-minutes: 120\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}",
     "test_workflow_rules", ('test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit', 'test_the_jobs_that_ask_what_main_published_may_read_the_runs_of_the_repository')),
    (WF, '--kind proofs --index "$INDEX" --root . --limit-minutes "$LIMIT" --summary "$GITHUB_STEP_SUMMARY"', '--kind proofs --index "$INDEX" --root .',
     "test_workflow_rules", "test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit"),
    # The bazel action looks for the tree where no job has it.
    (".github/actions/bazel/action.yml", "    default: .\n  artifact:", "    default: subject\n  artifact:",
     "test_workflow_rules", "test_the_bazel_action_looks_for_the_checkout_at_the_root_unless_told_otherwise"),
    # A run started by hand has no base and still passes one.
    (".github/workflows/ci.yml", 'if [ "$EVENT" = pull_request ]; then range=(--base "$(git rev-parse HEAD^1)" --head HEAD); else range=(--all); fi', 'range=(--base "$(git rev-parse HEAD^1)" --head HEAD)',
     "test_workflow_rules", "test_a_run_of_ci_started_by_hand_selects_everything_because_it_has_no_base"),
    # A build that proves nothing.
    (CI + "bazel_select.py", 'BUILD_FLAGS = ["--define", "checked=off", "--keep_going"]', 'BUILD_FLAGS = ["--define", "checked=off", "--keep_going", "--nobuild"]',
     "test_bazel_select", "test_the_build_of_a_library_workspace_really_builds"),
    # The shards of the night are skipped with their compiler.
    (".github/workflows/nightly.yml", "    needs: select\n    if: ${{ !cancelled() && needs.select.result == 'success' }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      max-parallel: 4\n      matrix: ${{ fromJSON(needs.select.outputs.tests) }}",
     "    needs: select\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      max-parallel: 4\n      matrix: ${{ fromJSON(needs.select.outputs.tests) }}",
     "test_lanes", "test_the_shards_of_the_night_run_whenever_their_targets_were_selected"),
    # Only the first level of a stack workspace is left out.
    (CI + "plan.py", 'LEFT_OUT = re.compile(r"^(antt/|x86-model/|stack/(http|crypto)/)")', 'LEFT_OUT = re.compile(r"^(antt/|x86-model/|stack/[^/]+/proofs/)")',
     "test_plan", ("test_every_file_of_a_stack_workspace_that_reach_py_says_reaches_a_proof_is_named_as_left_out",
                   "test_a_change_that_reaches_every_proof_but_selects_no_job_says_so")),
    # The night takes every slot of the plan.
    (".github/workflows/nightly.yml", "      fail-fast: false\n      max-parallel: 4\n      matrix: ${{ fromJSON(needs.select.outputs.proofs) }}", "      fail-fast: false\n      matrix: ${{ fromJSON(needs.select.outputs.proofs) }}",
     "test_lanes", "test_the_night_looks_for_a_pull_request_first_and_takes_at_most_eight_slots"),
    # The night does not look at the pull requests.
    (".github/workflows/nightly.yml", "      - id: busy\n        if: ${{ github.event_name == 'workflow_dispatch' }}\n", "      - id: busy\n        if: ${{ false }}\n",
     "test_lanes", "test_a_night_by_hand_that_waits_ends_red_and_the_scheduled_night_never_waits"),
    # A night that waits ends green, so the scheduled night believes this commit was checked.
    (".github/workflows/nightly.yml", "              exit 1;;\n", "              ;;\n",
     "test_lanes", "test_a_night_by_hand_that_waits_ends_red_and_the_scheduled_night_never_waits"),
    # The scheduled night looks too, and may wait for ever while pull requests are open.
    (".github/workflows/nightly.yml", "        if: ${{ github.event_name == 'workflow_dispatch' }}\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n        run: |\n          said=", "        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n        run: |\n          said=",
     "test_lanes", "test_a_night_by_hand_that_waits_ends_red_and_the_scheduled_night_never_waits"),
    # The night asks about another workflow than the pull requests'.
    (CI + "lanes.py", 'f"repos/{repo}/actions/workflows/{workflow}/runs?event=pull_request', 'f"repos/{repo}/actions/workflows/nightly.yml/runs?event=pull_request',
     "test_lanes", ("test_a_pull_request_that_touches_only_other_things_does_not", "test_a_pull_request_that_touches_rattle_and_runs_makes_the_night_wait",
                    "test_a_queued_run_counts_too", "test_a_run_that_names_no_pull_request_counts", "test_nothing_running_is_not_busy")),
    # A question that GitHub does not answer counts as nobody running.
    (CI + "lanes.py", "        if code != 0:\n            found.append(-1)\n        elif any(", "        if code != 0:\n            pass\n        elif any(",
     "test_lanes", "test_a_token_that_may_not_read_the_files_of_a_pull_request_counts_as_busy"),
    # A pull request that touches rattle/ is not counted.
    (CI + "lanes.py", "        elif any(name.startswith(tuple(prefixes)) for name in out.split()):", "        elif False:",
     "test_lanes", ("test_a_pull_request_that_touches_rattle_and_runs_makes_the_night_wait", "test_a_queued_run_counts_too")),
    # The job that builds each program without proofs is green whatever it found.
    (".github/workflows/nightly.yml", '          exit "$status"\n', "",
     "test_lanes", "test_a_program_that_only_the_checks_at_run_time_break_makes_the_night_red"),
    # A night that tested nothing is green, and a red night leaves its run green.
    (".github/workflows/nightly.yml", '          if [ "$PINNED" = true ]; then case " $RESULTS " in *" skipped "*) state=red;; esac; fi\n', "",
     "test_lanes", "test_a_night_with_a_skipped_job_is_red_when_a_compiler_is_pinned"),
    (".github/workflows/nightly.yml", '          if [ "$state" = red ]; then exit 1; fi\n', "",
     "test_lanes", "test_a_red_night_makes_the_run_red_too"),
    # A cache entry is restored from another path than the one it was saved from.
    (".github/actions/bazel/action.yml", "        path: ${{ runner.temp }}/seedkept\n", "        path: ${{ runner.temp }}/seed\n",
     "test_workflow_rules", "test_every_cache_entry_is_restored_from_the_path_it_is_saved_from"),
    # bazel test is used for a workspace that holds no test.
    (CI + "bazel_select.py", "    if own is not None:\n        return float(own)\n", "",
     "test_bazel_select", ("test_the_time_of_a_target_itself_wins_over_its_package", "test_the_slowest_tests_never_meet_in_one_shard")),
    (CI + "bazel_select.py", '            rc = runner([bazel, "build", *BUILD_FLAGS, *common], cwd=cwd)\n', "            rc = 0\n",
     "test_bazel_select", ("test_proof_targets_without_a_test_are_decided_by_a_build", "test_that_build_can_fail_the_shard")),
    (CI + "bazel_select.py", 'if rc == NO_TESTS and kind == "proofs" and', "if rc == NO_TESTS and",
     "test_bazel_select", "test_a_test_shard_without_a_test_stays_red"),
    (CI + "bazel_select.py", "if rc == NO_TESTS and kind", "if rc and kind",
     "test_bazel_select", ("test_a_failed_proof_is_not_asked_again",
                           "test_no_clean_while_the_disk_is_roomy_and_a_failure_does_not_stop_the_next_package")),
    (CI + "bazel_select.py", '["test", *TEST_FLAGS] if s["ws"] == "rattle" else', '["test", *TEST_FLAGS] if True else',
     "test_bazel_select", "test_a_workspace_without_tests_is_built_not_tested"),
    # A timed label that names no target (a renamed slow test) is a weight that balances nothing and hides the rename.
    (CI + "bazel_select.py", "        found.update((n, n + \"_test\"))\n", "        found.add(n)\n",
     "test_bazel_select", ("test_names_come_from_a_name_a_macro_suffix_and_the_rows_of_a_loop",
                           "test_a_label_that_names_a_target_passes_and_one_that_names_none_is_listed_with_its_reason")),
    (CI + "bazel_select.py", "    if suffixes:\n", "    if False:\n",
     "test_bazel_select", ("test_names_come_from_a_name_a_macro_suffix_and_the_rows_of_a_loop",
                           "test_a_label_that_names_a_target_passes_and_one_that_names_none_is_listed_with_its_reason")),
    (CI + "bazel_select.py", "                if name in target_names(text):\n", "                if True:\n",
     "test_bazel_select", ("test_a_label_that_names_a_target_passes_and_one_that_names_none_is_listed_with_its_reason",
                           "test_the_command_exits_with_1_and_names_the_label")),
    (CI + "bazel_select.py", "            gone.append((label, f\"{pkg} has no BUILD file\"))\n", "            pass\n",
     "test_bazel_select", "test_a_label_that_names_a_target_passes_and_one_that_names_none_is_listed_with_its_reason"),
    (CI + "bazel_select.py", "        return 1 if gone else 0\n", "        return 0\n",
     "test_bazel_select", "test_the_command_exits_with_1_and_names_the_label"),
    (CI + "bazel_timings.json", "weights for balancing the shards, not wall time", "times of the shards",
     "test_bazel_select", "test_the_file_says_that_its_times_are_weights_and_not_wall_time"),
    # A missing lock file stops every query.
    (CI + "bazel_select.py", '"--lockfile_mode=error" if (Path(cwd) / "MODULE.bazel.lock").is_file() else "--lockfile_mode=update"', '"--lockfile_mode=error"',
     "test_bazel_select", "test_a_workspace_without_a_lock_file_updates_it_instead_of_stopping"),
    # A test for the executable bit passes (an artifact has lost it).
    (CI + "workflow_rules.py", '        if re.search(r"\\[\\s+-x\\s", line):', '        if False:',
     "test_workflow_rules", "test_a_test_for_the_executable_bit_is_refused"),
    # `permissions: write-all` and an inline map pass.
    (CI + "workflow_rules.py", '        if p and p.group(1) != "{}":', "        if False:",
     "test_workflow_rules", "test_write_all_and_an_inline_map_are_refused"),
    # A quoted `write` is not a write.
    (CI + "workflow_rules.py", '["\']?write["\']?', "write",
     "test_workflow_rules", "test_a_quoted_write_is_still_a_write"),
    # An input in brackets or through format() reaches a script.
    (CI + "workflow_rules.py", r"(\binputs\b|\bformat\s*\()", r"(\binputs\s*\.|\bformat\s*\()",
     "test_workflow_rules", "test_an_input_spelled_with_brackets_or_through_format_is_refused"),
    # --- lanes.py: a report that did not happen is not reported as done
    (CI + "lanes.py", '    if code != 0:\n        raise RuntimeError(f"{what}', '    if False:\n        raise RuntimeError(f"{what}',
     "test_lanes", ("test_a_failed_comment_on_a_red_lane_is_an_error_not_a_report", "test_a_failed_close_is_an_error_not_a_report",
                    "test_a_failed_comment_on_a_green_lane_is_an_error_and_closes_nothing")),
    (CI + "lanes.py", '            must("could not comment on the issue", gh("issue", "comment", str(number), "--repo", repo, "--body", text, runner=runner))',
     '            (lambda r: r)(gh("issue", "comment", str(number), "--repo", repo, "--body", text, runner=runner))',
     "test_lanes", "test_a_failed_comment_on_a_red_lane_is_an_error_not_a_report"),
    # --- the lanes' report jobs
    (".github/workflows/platforms.yml", "github.ref == 'refs/heads/main' && github.event_name", "github.event_name",
     "test_lanes", "test_a_report_job_runs_only_for_main"),
    (".github/workflows/stack-cloud.yml", "github.ref == 'refs/heads/main' && github.event_name", "github.event_name",
     "test_lanes", "test_a_report_job_runs_only_for_main"),
    (".github/workflows/platforms.yml", '["success", "failure", "cancelled"]', '["success", "failure"]',
     "test_lanes", "test_a_report_job_runs_when_the_lane_was_cancelled_and_says_what_to_do_then"),
    (CI + "workflow_rules.py", r'r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$"', r'r"^[\w.-]+/[\w./-]+@[0-9a-f]{7,40}$"',
     "test_workflow_rules", "test_an_action_pinned_to_a_short_commit_is_refused"),
    (CI + "workflow_rules.py", 'for forbidden in ("pull_request_target", "workflow_run"):', 'for forbidden in ("workflow_run",):',
     "test_workflow_rules", ("test_pull_request_target_is_refused", "test_a_trigger_named_in_a_flow_list_is_seen")),
    (CI + "workflow_rules.py", "        if not re.search(r\"persist-credentials:\\s*false\", step):", "        if False:",
     "test_workflow_rules", "test_a_checkout_that_keeps_the_token_is_refused"),
    # --- ci.yml
    # ci-ok stops reporting when a job failed.
    (WF, "    if: ${{ always() }}\n    needs: [plan, stage1-repo", "    needs: [plan, stage1-repo",
     "test_plan", "test_ci_ok_runs_even_when_a_job_failed_or_was_cancelled"),
    # ci-ok forgets a job.
    (WF, ", landing, macos]\n    runs-on: ubuntu-latest\n    timeout-minutes: 5", ", landing]\n    runs-on: ubuntu-latest\n    timeout-minutes: 5",
     "test_plan", "test_ci_ok_waits_for_every_other_job"),
    # The shards start after a failure in stage 1.
    (WF, "    if: ${{ !cancelled() && !failure() && needs.plan.result == 'success' && github.event_name != 'merge_group' && fromJSON(needs.plan.outputs.plan).antt.slow[0]",
     "    if: ${{ !cancelled() && github.event_name != 'merge_group' && fromJSON(needs.plan.outputs.plan).antt.slow[0]",
     "test_plan", "test_stage_two_does_not_start_after_a_failure_in_stage_one"),
    # The planner is taken from the change itself.
    (WF, "      # the rule that says what it must pass. The change itself is only read as data.\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          ref: ${{ github.event.pull_request.base.ref || github.event.merge_group.base_sha || github.sha }}\n",
     "      # the rule that says what it must pass. The change itself is only read as data.\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n",
     "test_plan", "test_the_planner_and_the_gate_come_from_the_base_of_the_change"),
    # The gate is taken from the change itself.
    (WF, "    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref || github.event.merge_group.base_sha || github.sha }}\n          path: trusted\n          sparse-checkout: tools/ci\n          persist-credentials: false\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          path: subject\n",
     "    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          path: trusted\n          sparse-checkout: tools/ci\n          persist-credentials: false\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          path: subject\n",
     "test_plan", "test_the_tools_are_resolved_once_in_the_plan_job_and_every_later_job_and_the_gate_use_that_commit"),
    # The fallback is taken even when the base has the tools: the change judges itself.
    (WF, "          WHAT: plan.py\n        run: |\n          if [ -f \"trusted/tools/ci/$WHAT\" ]; then\n            echo \"dir=trusted\"",
     "          WHAT: plan.py\n        run: |\n          if [ -f \"trusted/tools/ci/$WHAT\" ]; then\n            echo \"dir=subject\"",
     "test_plan", "test_a_base_without_the_tools_falls_back_to_the_changes_own_copy_and_says_so"),
    (WF, "          WHAT: gate.py\n        run: |\n          if [ -f \"trusted/tools/ci/$WHAT\" ]; then\n            echo \"dir=trusted\"",
     "          WHAT: gate.py\n        run: |\n          if [ -f \"trusted/tools/ci/$WHAT\" ]; then\n            echo \"dir=subject\"",
     "test_plan", "test_a_base_without_the_tools_falls_back_to_the_changes_own_copy_and_says_so"),
    # The long gate runs on every pull request.
    (WF, "    if: ${{ !cancelled() && !failure() && needs.plan.result == 'success' && github.event_name == 'merge_group' && fromJSON(needs.plan.outputs.plan).antt.run }}\n    runs-on: ubuntu-latest\n    timeout-minutes: 330",
     "    if: ${{ !cancelled() && !failure() && needs.plan.result == 'success' && github.event_name != 'x' && fromJSON(needs.plan.outputs.plan).antt.run }}\n    runs-on: ubuntu-latest\n    timeout-minutes: 330",
     "test_plan", "test_the_landing_gate_runs_only_in_the_merge_queue"),
    # --- the repository checks that the old planted-bug list covered (they still run, and are still tested)
    # Executables pass up to the huge-file limit, so a 56 MB build output slips in.
    (".github/scripts/tracked_binaries.py", "if what and size > EXECUTABLE:", "if what and size > LARGEST:",
     "test_tracked_binaries", ("test_a_large_executable_is_refused", "test_a_staged_build_output_fails_and_is_named",
                              "test_one_git_process_reads_every_large_file")),
    # A rule with no check slips through: only refs that are listed get looked at.
    (".github/scripts/floor_docs.py", "        for k in sorted(body - set(enforcement)):\n", "        for k in sorted(set()):\n",
     "test_floor_docs", "test_a_rule_with_no_check_is_refused"),
    # A required document that is missing passes.
    (".github/scripts/floor_docs.py", "            problems.append(f\"{name}.yaml: missing, and every checkout holds it\")\n", "            pass\n",
     "test_floor_docs", "test_a_missing_required_document_is_refused"),
    # Any `document:` line passes, even one naming another document.
    (".github/scripts/floor_docs.py", 'rf"^document: {re.escape(name)}$"', 'r"^document: "',
     "test_floor_docs", "test_a_required_document_that_names_another_is_refused"),
    # A ref that names a missing file is taken on trust.
    (".github/scripts/floor_docs.py", "                p = resolve(r, root)\n", "                p = None if r else resolve(r, root)\n",
     "test_floor_docs", "test_a_ref_that_does_not_resolve_is_refused"),
    (".github/scripts/floor_docs.py", "for n in sorted(real - listed)]", "for n in sorted(set())]",
     "test_floor_docs", "test_a_check_script_missing_from_the_list_is_refused"),
    # An unlisted root file or folder passes.
    (".github/scripts/repo_layout.py", "    for name in sorted(root_names - allowed_root):", "    for name in sorted(set()):",
     "test_repo_layout", ("test_an_unlisted_root_file_is_refused", "test_an_unlisted_root_folder_is_refused")),
    # An unlisted stack/ crate passes.
    (".github/scripts/repo_layout.py", "    for name in sorted(crates - allowed_crates):", "    for name in sorted(set()):",
     "test_repo_layout", ("test_an_unlisted_stack_crate_from_src_is_refused",
                          "test_an_unlisted_stack_crate_from_test_sh_is_refused")),
    # Stale entries in LAYOUT.yaml pass.
    (".github/scripts/repo_layout.py", "    for name in sorted(allowed_root - root_names):", "    for name in sorted(set()):",
     "test_repo_layout", "test_stale_root_and_stack_entries_are_refused"),
    (".github/scripts/repo_layout.py", "    for name in sorted(allowed_crates - crates):", "    for name in sorted(set()):",
     "test_repo_layout", "test_stale_root_and_stack_entries_are_refused"),
    (".github/scripts/floor_docs.py", "for n in sorted(listed - real)]", "for n in sorted(set())]",
     "test_floor_docs", "test_a_listed_script_that_is_gone_is_refused"),
    # --- compiler.py: the one compiler that CI starts from
    # The compiler inside the archive is not compared with the pin.
    (CI + "compiler.py", '    if got != seed["binary_sha256"]:', "    if False:",
     "test_compiler", "test_a_compiler_in_the_archive_that_is_not_the_pinned_one_is_refused_and_removed"),
    # A kept file is used without looking at its sum.
    (CI + "compiler.py", '        if kept.is_file() and sha256_of(kept) == seed["binary_sha256"]:', "        if kept.is_file():",
     "test_compiler", "test_a_kept_file_with_another_sum_is_not_trusted"),
    # A pin without the sum of the compiler is accepted.
    (CI + "compiler.py", '    if not SUM.match(binary or ""):', "    if False:",
     "test_compiler", "test_a_pin_without_the_sum_of_the_compiler_is_not_usable"),
    # A download is used whatever its sum.
    (CI + "compiler.py", '        if got != seed["sha256"]:', "        if False:",
     "test_compiler", "test_a_download_with_another_sum_is_refused_and_nothing_is_written"),
    # A pin may name any host, over any scheme.
    (CI + "compiler.py", 'URL = re.compile(r"^https://github\\.com/', 'URL = re.compile(r"^https?://[^/]+/',
     "test_compiler", "test_an_address_that_is_not_a_github_release_is_refused"),
    # An archive with two candidates for the compiler gives the first one.
    (CI + "compiler.py", "            if len(hits) != 1:", "            if len(hits) < 1:",
     "test_compiler", "test_an_archive_with_two_candidates_is_refused"),
    # Half a pin switches the jobs on.
    (CI + "compiler.py", '    return seed is not None and bool(seed.get("url")) and bool(seed.get("sha256")) and not problems(seed)',
     '    return seed is not None and (bool(seed.get("url")) or bool(seed.get("sha256")))',
     "test_compiler", ("test_half_a_pin_is_wrong_not_unpinned", "test_a_pin_without_the_sum_of_the_compiler_is_not_usable")),
    # --- plan.py: Rattle's tests and proofs, and the Lean models
    # Proofs that no job runs are not mentioned.
    (CI + "plan.py", '    if b.get("left_out"):', '    if False:',
     "test_plan", "test_a_change_that_reaches_every_proof_but_selects_no_job_says_so"),
    # The jobs are required although no compiler is pinned, so ci-ok could never be green.
    (CI + "plan.py", '    if plan["bazel"]["run"] and plan["bazel"]["enabled"] and event != "merge_group":', '    if plan["bazel"]["run"] and event != "merge_group":',
     "test_plan", "test_with_no_compiler_pinned_nothing_of_rattle_is_required_and_the_plan_says_so"),
    # ... or not required and not said: a green run that hides what it did not check.
    (CI + "plan.py", '    if b["run"] and not b["enabled"]:', "    if False:",
     "test_plan", "test_with_no_compiler_pinned_nothing_of_rattle_is_required_and_the_plan_says_so"),
    # A kind of target that the change does not reach makes the job vanish, and ci-ok never knows.
    (CI + "bazel_select.py", "    n = max(1, len(group))", "    n = len(group)",
     "test_bazel_select", ("test_the_matrix_has_at_least_one_entry_per_kind", "test_a_change_that_reaches_only_proofs_or_only_tests_still_gives_both_jobs_an_answer")),
    (CI + "bazel_select.py", "that is the answer, not a skipped job)\")\n        return 0", "that is the answer, not a skipped job)\")\n        return 1",
     "test_bazel_select", ("test_an_empty_shard_says_so_and_succeeds_without_calling_bazel", "test_a_change_that_reaches_only_proofs_or_only_tests_still_gives_both_jobs_an_answer")),
    (WF, '    if: ${{ !cancelled() && (needs.rattle-remote.result != \'success\' || needs.rattle-remote.outputs.outcome != \'pass\' || vars.BUILDBUDDY_COMPARE == \'on\') && needs.rattle-stamp.result == \'success\' && needs.rattle-select.result == \'success\' && contains(fromJSON(\'["success", "skipped"]\'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}', '    if: ${{ !cancelled() && (needs.rattle-remote.result != \'success\' || needs.rattle-remote.outputs.outcome != \'pass\' || vars.BUILDBUDDY_COMPARE == \'on\') && needs.rattle-stamp.result == \'success\' && needs.rattle-select.outputs.proofs != \'\' && needs.rattle-select.result == \'success\' && contains(fromJSON(\'["success", "skipped"]\'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}',
     "test_workflow_rules", "test_neither_rattle_job_waits_for_the_other_kind_to_have_targets"),
    # The plan and the gate use one commit of the tools; a push to main in between must not split them.
    (WF, "          ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref || github.event.merge_group.base_sha || github.sha }}\n          path: trusted\n          sparse-checkout: tools/ci\n", "          ref: ${{ github.event.pull_request.base.ref || github.sha }}\n          path: trusted\n          sparse-checkout: tools/ci\n",
     "test_plan", "test_the_tools_are_resolved_once_in_the_plan_job_and_every_later_job_and_the_gate_use_that_commit"),
    (CI + "gate.py", "    lacks = missing_keys(plan)\n    if lacks:", "    lacks = []\n    if lacks:",
     "test_gate", "test_a_plan_that_lacks_a_key_the_gate_knows_is_red_not_nothing_to_do"),
    # The select job does not say how many targets it left out, and the gate calls that 0.
    (CI + "gate.py", '.get("not_run", "")).strip()', '.get("not_run", "0")).strip()',
     "test_gate", "test_a_select_job_that_does_not_say_how_many_were_left_out_is_red"),
    (WF, "      not_run: ${{ steps.select.outputs.not_run }}\n", "",
     "test_plan", "test_the_select_job_hands_its_count_of_left_out_targets_to_the_gate"),
    (CI + "bazel_select.py", 'fh.write("not_run=" + str(len(sh["not_run"])) + "\\n")', 'fh.write("notrun=" + str(len(sh["not_run"])) + "\\n")',
     "test_plan", "test_the_select_job_hands_its_count_of_left_out_targets_to_the_gate"),
    # An empty tools_sha gives the change its own tools: nothing stops the plan job, and the gate has no fallback.
    (WF, '          [ -n "$sha" ] || { echo "the commit of the tools is unknown"; exit 1; }\n', "",
     "test_plan", "test_the_tools_are_resolved_once_in_the_plan_job_and_every_later_job_and_the_gate_use_that_commit"),
    (WF, "ref: ${{ needs.plan.outputs.tools_sha || github.event.pull_request.base.ref || github.event.merge_group.base_sha || github.sha }}", "ref: ${{ needs.plan.outputs.tools_sha }}",
     "test_plan", "test_the_tools_are_resolved_once_in_the_plan_job_and_every_later_job_and_the_gate_use_that_commit"),
    # A question that GitHub does not answer about the runs counts as nobody running.
    (CI + "lanes.py", "        if code != 0:\n            waiting.append(-1)\n", "        if code != 0:\n            pass\n",
     "test_lanes", "test_a_question_that_github_cannot_answer_counts_as_busy_and_is_said"),
    # The proofs that need the whole compiler are found by their dependencies, and they get a shard of their own.
    (CI + "bazel_select.py", "if l in pool and whole and n >= share * whole and n >= HEAVY_MIN_PACKAGES", "if False", "test_bazel_select",
     ("test_a_verdict_that_reaches_much_of_the_graph_is_heavy_by_its_dependencies", "test_a_new_verdict_lands_there_whatever_it_is_called",
      "test_a_theorem_test_with_as_large_a_closure_as_a_verdict_is_not_heavy", "test_a_verdict_that_reaches_less_than_a_third_of_the_packages_is_not_heavy",
      "test_select_asks_the_graph_and_hands_the_heavy_ones_on")),
    (CI + "bazel_select.py", "        out[kind] = first + [dict(s, limit=limit_of(s[\"seconds\"], shard_limit)) for s in shards_]", "        out[kind] = [dict(s, limit=limit_of(s[\"seconds\"], shard_limit)) for s in shards_] + first",
     "test_bazel_select", "test_the_heavy_ones_are_one_shard_of_their_own_with_a_limit_of_their_own_and_it_comes_first"),
    (CI + "bazel_select.py", "max(shard_limit, math.ceil(LIMIT_ROOM * seconds / 60))", "shard_limit",
     "test_bazel_select", "test_a_shard_has_room_for_twice_its_planned_time_within_what_github_allows"),
    (CI + "bazel_select.py", '"heavy": True, "limit": max(HEAVY_LIMIT_MINUTES, shard_limit)}', '"heavy": True, "limit": shard_limit}',
     "test_bazel_select", "test_the_heavy_ones_are_one_shard_of_their_own_with_a_limit_of_their_own_and_it_comes_first"),
    (CI + "bazel_select.py", "        items = [i for i in selection[kind] if i not in heavy]", "        items = list(selection[kind])",
     "test_bazel_select", "test_the_heavy_ones_are_one_shard_of_their_own_with_a_limit_of_their_own_and_it_comes_first"),
    # A shard at its limit does not say which targets are done.
    (CI + "bazel_select.py", "    if limit_minutes:\n        timer = threading.Timer(", "    if False:\n        timer = threading.Timer(",
     "test_bazel_select", ("test_a_shard_that_reaches_80_percent_of_its_limit_writes_the_warning_to_the_summary",
                           "test_a_test_that_is_only_built_is_not_done")),
    (CI + "bazel_select.py", '            for key in keys:', '            for key in ("testSummary",):',
     "test_bazel_select", ("test_finished_targets_are_read_from_the_event_file_even_when_its_last_line_is_cut",
                           "test_a_shard_that_reaches_80_percent_of_its_limit_writes_the_warning_to_the_summary")),
    # tools_sha is always empty: every job after the plan checks out the change's own tools.
    (WF, 'echo "tools_sha=$sha" >> "$GITHUB_OUTPUT"', 'echo "tools_sha=" >> "$GITHUB_OUTPUT"',
     "test_plan", "test_the_tools_are_resolved_once_in_the_plan_job_and_every_later_job_and_the_gate_use_that_commit"),
    # A question that GitHub answers with something that is not JSON counts as nobody running.
    (CI + "lanes.py", "        except ValueError:\n            waiting.append(-1)", "        except ValueError:\n            pass",
     "test_lanes", "test_an_answer_that_is_not_json_counts_as_busy_and_is_said"),
    # A night that waits has a changed output, and the report opens an issue.
    (".github/workflows/nightly.yml", ORDER_OK,
     ORDER_BAD,
     "test_lanes", "test_busy_comes_before_ask_so_that_a_night_that_waits_has_no_changed_output_and_opens_no_issue"),
    (".github/workflows/nightly.yml", ORDER_OK, ORDER_BAD, "test_night",
     ("test_busy_by_hand_the_run_is_red_the_report_does_not_start_and_the_next_night_runs", "test_free_by_hand_the_night_runs",
      "test_scheduled_with_a_pull_request_running_it_still_runs", "test_scheduled_without_a_change_it_does_not_run_and_the_run_is_green")),
    # The report starts for a night whose changed output is anything at all.
    (".github/workflows/nightly.yml", "github.event_name != 'pull_request' && needs.changed.outputs.changed == 'true' }}", "github.event_name != 'pull_request' && needs.changed.outputs.changed != '' }}",
     "test_lanes", "test_busy_comes_before_ask_so_that_a_night_that_waits_has_no_changed_output_and_opens_no_issue"),
    # The night's shards stop at 120 minutes, and one took 146.
    (".github/workflows/nightly.yml", " --max-shards 10 --shard-limit 350 --out", " --max-shards 10 --out",
     "test_lanes", "test_the_night_looks_for_a_pull_request_first_and_takes_at_most_eight_slots"),
    # No graph is read as "nothing is heavy", and nobody is told.
    (CI + "bazel_select.py", '    if done.returncode != 0 or "digraph" not in done.stdout:', "    if False:",
     "test_bazel_select", "test_the_graph_is_asked_unfactored_and_a_failing_or_empty_answer_stops_the_run"),
    (CI + "bazel_select.py", '"--output=graph", "--nograph:factored"]', '"--output=label"]',
     "test_bazel_select", "test_the_graph_is_asked_unfactored_and_a_failing_or_empty_answer_stops_the_run"),
    # A share of almost nothing: every verdict is heavy.
    (CI + "bazel_select.py", "HEAVY_SHARE = 1 / 3\n", "HEAVY_SHARE = 0.05\n",
     "test_bazel_select", "test_a_verdict_that_reaches_less_than_a_third_of_the_packages_is_not_heavy"),
    # A large workspace takes every shard, and the targets of the small ones are left out.
    (CI + "bazel_select.py", "min(room - later, math.ceil(total / budget))", "min(room, math.ceil(total / budget))",
     "test_bazel_select", ("test_a_large_workspace_leaves_a_shard_for_each_small_one",
                           "test_a_workspace_in_the_middle_that_wants_several_shards_leaves_one_for_the_last",
                           "test_the_shards_of_a_pull_request_hold_the_proofs_of_every_workspace")),
    # Only Rattle keeps shards back for the workspaces after it: one in the middle takes them, and the last is left out.
    (CI + "bazel_select.py", "min(room - later, math.ceil(total / budget))",
     "min(room - later if ws == reach.RATTLE else room, math.ceil(total / budget))",
     "test_bazel_select", ("test_a_workspace_in_the_middle_that_wants_several_shards_leaves_one_for_the_last",
                           "test_the_shards_of_a_pull_request_hold_the_proofs_of_every_workspace")),
    # The heavy shard is not counted in the cap of the shards.
    (CI + "bazel_select.py", "max(0, cap_kind - len(first))", "cap_kind",
     "test_bazel_select", ("test_the_heavy_ones_are_one_shard_of_their_own_with_a_limit_of_their_own_and_it_comes_first",
                           "test_the_shards_of_a_pull_request_hold_the_proofs_of_every_workspace")),
    # A test that is only built counts as done.
    (CI + "bazel_select.py", '("testSummary",) if kind == "tests" else ("testSummary", "targetCompleted")', '("testSummary", "targetCompleted")',
     "test_bazel_select", "test_a_test_that_is_only_built_is_not_done"),
    # Every target with a large closure is heavy, verdict or not.
    (CI + "bazel_select.py", "    pool = set(labels if candidates is None else candidates)", "    pool = set(labels)",
     "test_bazel_select", ("test_a_theorem_test_with_as_large_a_closure_as_a_verdict_is_not_heavy",
                           "test_select_asks_the_graph_and_hands_the_heavy_ones_on")),
    (CI + "bazel_select.py", "                    candidates = set(verdicts) | set(reach.built_not_tested(plan, ws))", "                    candidates = set(mine)",
     "test_bazel_select", "test_select_asks_the_graph_and_hands_the_heavy_ones_on"),
    # The tests of a pull request keep a limit of 120 minutes whatever select wrote.
    (WF, '    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n      actions: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.tests) }}',
     "    timeout-minutes: 120\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.tests) }}",
     "test_workflow_rules", ('test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit', 'test_the_jobs_that_ask_what_main_published_may_read_the_runs_of_the_repository')),
    # --- the compiler of main is found by the stamp of the base's trees, and nothing else is taken
    # a pull request is judged by the newest compiler of main, whatever it was built from
    (".github/actions/bazel/action.yml", "restore-keys: ${{ inputs.compiler-key == '' && format('rattle-compiler-{0}-', steps.pin.outputs.sha256) || '' }}",
     "restore-keys: rattle-compiler-${{ steps.pin.outputs.sha256 }}-",
     "test_workflow_rules", "test_tests_run_only_against_the_compiler_of_the_tree_they_judge"),
    # no entry under the exact key: the tests go on with the seed, without a word
    (".github/actions/bazel/action.yml", 'would judge nothing"\n        exit 1', 'would judge nothing"\n        exit 0',
     "test_workflow_rules", "test_tests_run_only_against_the_compiler_of_the_tree_they_judge"),
    # a stale or seed-only compiler is not rebuilt
    (WF, "needs.rattle-stamp.outputs.fresh != 'true'", "false",
     "test_workflow_rules", "test_tests_run_only_against_the_compiler_of_the_tree_they_judge"),
    # main stores nothing
    (".github/workflows/compiler.yml", "branches: [main]", "branches: [none]",
     "test_workflow_rules", "test_main_stores_the_compiler_under_the_key_of_its_trees"),
    # main stores the compiler under the commit, which no pull request ever asks for (or asks for any, with the prefix)
    (".github/actions/compiler/action.yml", "        path: ${{ runner.temp }}/compiler\n        key: ${{ steps.key.outputs.key }}", "        path: ${{ runner.temp }}/compiler\n        key: rattle-compiler-${{ steps.pin.outputs.sha256 }}-${{ github.sha }}",
     "test_workflow_rules", "test_main_stores_the_compiler_under_the_key_of_its_trees"),
    # the stamp does not look at what is in the files
    (CI + "compiler.py", 'h.update(f"{blob} {path}\\n".encode())', 'h.update(f"{path}\\n".encode())',
     "test_compiler", ("test_stale_a_change_to_any_tree_of_the_compiler_changes_the_key",
                      "test_a_tree_at_another_revision_is_read_from_git_not_from_the_files")),
    # the key does not name the seed
    (CI + "compiler.py", "return f\"rattle-compiler-{seed['binary_sha256']}-{stamp(rev, root)}\"", "return f\"rattle-compiler-{stamp(rev, root)}\"",
     "test_compiler", ("test_seed_only_another_seed_is_another_key_and_the_key_names_it", "test_a_key_is_never_empty_and_an_unpinned_seed_has_none")),
    # the stamp reads the files of the checkout, not the tree of the revision
    (CI + "compiler.py", '["git", "ls-tree", "-r", "-z", rev, "--", "rattle", "antt", "x86-model"]', '["git", "ls-tree", "-r", "-z", "HEAD", "--", "rattle", "antt", "x86-model"]',
     "test_compiler", "test_a_tree_at_another_revision_is_read_from_git_not_from_the_files"),
    # --- what the stamp and the plan call the inputs of the compiler
    (CI + "compiler.py", '"rattle/antt/", "rattle/third_party/", "x86-model/", "antt/")', '"rattle/antt/", "rattle/third_party/", "x86-model/")',
     "test_compiler", ("test_every_folder_that_the_bootstrap_scripts_read_is_in_the_stamp", "test_a_path_is_an_input_only_by_the_rule",
                       "test_stale_a_change_to_any_tree_of_the_compiler_changes_the_key")),
    (CI + "compiler.py", '"rattle/reference/", "rattle/logic/",', '"rattle/reference/",',
     "test_compiler", ("test_every_folder_that_the_bootstrap_scripts_read_is_in_the_stamp", "test_a_path_is_an_input_only_by_the_rule",
                       "test_stale_a_change_to_any_tree_of_the_compiler_changes_the_key")),
    (CI + "compiler.py", '"rattle/antt/", "rattle/third_party/", "x86-model/", "antt/")', '"rattle/antt/", "rattle/third_party/", "antt/")',
     "test_compiler", ("test_every_folder_that_the_bootstrap_scripts_read_is_in_the_stamp", "test_a_path_is_an_input_only_by_the_rule",
                       "test_stale_a_change_to_any_tree_of_the_compiler_changes_the_key")),
    # antt/tools/cfg is read by the build
    (CI + "compiler.py", "^antt/tools/(?!cfg/|workspace/)", "^antt/tools/",
     "test_compiler", ("test_stale_a_change_to_any_tree_of_the_compiler_changes_the_key",)),
    # the tests, examples and benches of a crate are compiled into the binary
    (CI + "compiler.py", "(tests|examples|benches)/\")", "(examples|benches)/\")",
     "test_compiler", ("test_fresh_the_same_trees_have_the_same_key_whatever_else_changed", "test_a_path_is_an_input_only_by_the_rule")),
    # third_party left out again: 778 links of the compiler's sources end there, and the blob of a link is only a path
    (CI + "compiler.py", "^antt/(docs|editors|bench|fixtures|mathlib)/|", "^antt/(docs|editors|bench|fixtures|mathlib|third_party)/|",
     "test_compiler", ("test_a_path_is_an_input_only_by_the_rule",)),
    (CI + "compiler.py", '"rattle/antt/", "rattle/third_party/", "x86-model/", "antt/")', '"rattle/antt/", "x86-model/", "antt/")',
     "test_compiler", ("test_a_path_is_an_input_only_by_the_rule", "test_a_link_that_ends_outside_the_inputs_is_found")),
    # a change to antt/ is no change to the compiler
    (CI + "plan.py", "        if compiler.is_input(path):\n            self.compiler_inputs = True\n", "        if False:\n            self.compiler_inputs = True\n",
     "test_plan", ("test_a_change_to_the_compiler_the_library_bazel_or_the_bootstrap_needs_a_compiler_built_from_the_change",
                   "test_a_green_ci_ok_needs_the_compiler_built_from_a_change_to_the_core_never_a_silent_skip")),
    # the compiler of a change that selects no Bazel target is not built
    (CI + "plan.py", '    if plan["bazel"]["compiler"] and plan["bazel"]["enabled"] and event != "merge_group":\n        jobs += ["rattle-compiler"]',
     '    if plan["bazel"]["run"] and plan["bazel"]["compiler"] and plan["bazel"]["enabled"] and event != "merge_group":\n        jobs += ["rattle-compiler"]',
     "test_plan", ("test_a_change_to_the_compiler_the_library_bazel_or_the_bootstrap_needs_a_compiler_built_from_the_change",)),
    # the shards go on although the stamp job did not succeed
    (WF, "    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && (needs.rattle-remote.result != 'success' || needs.rattle-remote.outputs.outcome != 'pass' || vars.BUILDBUDDY_COMPARE == 'on') && needs.rattle-stamp.result == 'success' && ",
     "    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && (needs.rattle-remote.result != 'success' || needs.rattle-remote.outputs.outcome != 'pass' || vars.BUILDBUDDY_COMPARE == 'on') && ",
     "test_workflow_rules", ('test_tests_run_only_against_the_compiler_of_the_tree_they_judge', 'test_a_job_that_runs_when_another_was_skipped_still_needs_the_plan_to_have_run')),
    # A skipped compiler job is fine for ci-ok.
    (CI + "gate.py", '        elif job in required and result != PASSED:', '        elif job in required and result not in (PASSED, "skipped"):',
     "test_plan", ("test_a_green_ci_ok_needs_the_compiler_built_from_a_change_to_the_core_never_a_silent_skip",
                  "test_a_skipped_tests_or_proofs_job_is_red_also_when_the_other_kind_is_all_there_is",
                  "test_a_green_ci_ok_needs_the_framing_proof_checked_never_a_silent_skip",
                  "test_a_green_ci_ok_needs_the_everyday_spec_checks_checked_never_a_silent_skip")),
    # The Lean models are never required.
    (CI + "plan.py", '    if plan["lean"] and event != "merge_group":', '    if False:',
     "test_plan", "test_a_model_change_requires_the_lean_job"),
    # --- gate.py: what did not fit is not green
    (CI + "gate.py", '        elif int(left) > 0:', '        elif False:',
     "test_gate", "test_targets_that_did_not_fit_the_shards_make_it_red"),
    # --- gate.py: ci-ok says what was not checked
    (CI + "gate.py", "    for text in not_run(needs):", "    for text in []:",
     "test_gate", "test_a_green_run_still_says_what_it_did_not_check"),
    # --- bazel_select.py
    # The disk is never given back.
    (CI + "bazel_select.py", "        if left < floor:", "        if False:",
     "test_bazel_select", "test_a_package_at_a_time_and_a_clean_when_the_disk_runs_low"),
    # The first failure is forgotten.
    (CI + "bazel_select.py", "        status = status or rc\n", "        status = rc\n",
     "test_bazel_select", "test_no_clean_while_the_disk_is_roomy_and_a_failure_does_not_stop_the_next_package"),
    # What does not fit a shard is dropped without a word.
    (CI + "bazel_select.py", "            else:\n                left.append((ws, l))\n", "            else:\n                pass\n",
     "test_bazel_select", ("test_the_summary_names_what_was_left_out", "test_what_does_not_fit_is_left_out_and_never_dropped_silently",
                           "test_a_workspace_in_the_middle_that_wants_several_shards_leaves_one_for_the_last",
                           "test_the_shards_of_a_pull_request_hold_the_proofs_of_every_workspace")),
    # A target that was never timed is free, so one shard takes everything.
    (CI + "bazel_select.py", '    return float(timings.get("defaults", {}).get(kind, DEFAULT_SECONDS[kind]))', "    return 0.0",
     "test_bazel_select", ("test_a_target_that_was_never_timed_is_not_free", "test_the_longest_measured_prefix_wins",
                           "test_what_does_not_fit_is_left_out_and_never_dropped_silently", "test_the_summary_names_what_was_left_out",
                           "test_a_large_workspace_leaves_a_shard_for_each_small_one",
                           "test_a_workspace_in_the_middle_that_wants_several_shards_leaves_one_for_the_last",
                           "test_the_time_of_a_target_itself_wins_over_its_package",
                           "test_the_slowest_tests_never_meet_in_one_shard",
                           "test_the_shards_of_a_pull_request_hold_the_proofs_of_every_workspace")),
    # The proofs of the compiler are run as plain tests.
    (CI + "bazel_select.py", "                tests += [(ws, l) for l in labels if l not in proved]", "                tests += [(ws, l) for l in labels]",
     "test_bazel_select", ("test_the_members_of_the_proved_set_are_proofs_not_tests", "test_a_change_to_a_build_input_selects_everything",
                           "test_a_full_run_selects_everything_and_says_why")),
    # Bazel's failure is not the shard's failure.
    (CI + "bazel_select.py", "        status = status or rc\n", "        status = 0\n",
     "test_bazel_select", ("test_a_status_that_is_not_zero_is_the_shards_status_in_every_workspace", "test_bazels_failure_is_the_shards_failure",
                           "test_a_failed_proof_is_not_asked_again", "test_a_test_shard_without_a_test_stays_red",
                           "test_that_build_can_fail_the_shard",
                           "test_no_clean_while_the_disk_is_roomy_and_a_failure_does_not_stop_the_next_package")),
    # A package that does not load is an empty answer.
    (CI + "bazel_select.py", "        except RuntimeError as e:\n            errors.append(str(e))", "        except RuntimeError:\n            pass",
     "test_bazel_select", "test_a_package_that_does_not_load_is_an_error_not_an_empty_answer"),
    # A path that git quotes (non-ASCII) is in no workspace, so its tests are not selected.
    (CI + "bazel_select.py", '"--name-only", "-z", "--no-renames", base, head]', '"--name-only", "--no-renames", base, head]',
     "test_bazel_select", ("test_a_changed_file_with_a_non_ascii_name_reaches_its_tests", "test_a_change_to_a_build_input_selects_everything",
                           "test_a_change_that_also_edits_a_bzl_file_skips_no_file", "test_a_new_folder_with_no_build_file_reaches_nothing_and_says_so")),
    (CI + "bazel_select.py", '["git", "ls-files", "-z"]', '["git", "ls-files"]',
     "test_bazel_select", ("test_a_file_in_a_package_with_a_non_ascii_name_reaches_that_package", "test_a_changed_file_with_a_non_ascii_name_reaches_its_tests",
                           "test_select_asks_the_graph_and_hands_the_heavy_ones_on", "test_the_members_of_the_proved_set_are_proofs_not_tests",
                           "test_a_change_to_the_compiler_also_builds_the_verdicts", "test_a_change_to_a_leaf_reaches_only_its_own_tests",
                           "test_a_change_reaches_its_tests_and_those_of_the_packages_built_on_it", "test_a_full_run_selects_everything_and_says_why",
                           "test_a_package_that_does_not_load_is_an_error_not_an_empty_answer", "test_a_change_to_a_build_input_selects_everything",
                           "test_a_change_that_no_proof_reads_selects_nothing_and_says_so",
                           "test_a_new_folder_with_no_build_file_reaches_nothing_and_says_so",
                           "test_the_target_of_a_link_and_a_deleted_build_file_are_still_reached")),
    # --- lanes.py: one issue per lane
    (CI + "lanes.py", '        if i["title"] == title:', '        if title in i["title"]:',
     "test_lanes", "test_an_issue_with_another_title_is_not_ours"),
    (CI + "lanes.py", "        if number is not None:\n            must(", "        if False:\n            must(",
     "test_lanes", ("test_red_with_an_open_issue_comments_and_opens_nothing", "test_a_failed_comment_on_a_red_lane_is_an_error_not_a_report")),
    (CI + "lanes.py", '    return last_green_sha(repo, workflow, runner) != sha', '    return (last_green_sha(repo, workflow, runner) != sha) and False',
     "test_lanes", ("test_another_commit_is_a_change", "test_a_lane_that_was_never_green_runs", "test_an_answer_that_is_not_a_commit_runs_the_lane",
                    "test_a_failing_question_runs_the_lane")),
    (CI + "lanes.py", '    must("could not close the issue", gh("issue", "close", str(number), "--repo", repo, runner=runner))\n', "",
     "test_lanes", ("test_green_closes_the_open_issue_and_says_so", "test_a_failed_close_is_an_error_not_a_report")),
    # --- the workflow that builds and tests the Windows package (windows-package.yml) and its script
    # The Windows package is not checked against its own sums.
    (".github/scripts/windows_package.py", "            if listed.get(name) != sha256(data):", "            if False:",
     "test_windows_package", ("test_a_file_that_changed_after_the_sums_were_written_is_refused",
                              "test_an_extra_file_that_the_sums_do_not_list_is_refused")),
    # A file that is no Windows program passes as one.
    (".github/scripts/windows_package.py", '        if exe in files and files[exe][:2] != b"MZ":', "        if False:",
     "test_windows_package", "test_a_program_that_is_not_a_windows_program_is_refused"),
    # The package leaves out the objects at -O3, and `build --release` takes a minute again with nobody the wiser.
    (".github/scripts/windows_package.py", ', ("bodies", "rtb"), ("optimized", "rts"))', ', ("bodies", "rtb"))',
     "test_windows_package", ("test_a_package_is_laid_out_and_passes_its_own_check", "test_a_package_without_the_objects_at_o3_is_refused")),
    # A zip with a second folder at its top passes.
    (".github/scripts/windows_package.py", "        if tops != {NAME}:", "        if False:",
     "test_windows_package", "test_a_second_folder_at_the_top_is_refused"),
    # A symlink in the zip passes.
    (".github/scripts/windows_package.py", "            if (mode & 0o170000) == 0o120000:", "            if False:",
     "test_windows_package", "test_a_symlink_is_refused"),
    # The version of cargo-rattle is stamped on a script that has no version line, or has two.
    (".github/scripts/windows_package.py", "    if text.count(old) != 1:\n        fail(\"stack/cargo-rattle/cargo-rattle has no single",
     "    if False:\n        fail(\"stack/cargo-rattle/cargo-rattle has no single",
     "test_windows_package", "test_the_stamp_needs_exactly_one_version_line"),
    # A commit that is not 40 hex digits is taken.
    (".github/scripts/windows_package.py", '    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):', "    if False:",
     "test_windows_package", "test_a_commit_that_is_not_40_hex_digits_is_refused"),
    # A missing file of the standard library is not noticed.
    (".github/scripts/windows_package.py", "            if not source.is_file():\n                fail(f\"{source} is not there\")",
     "            if False:\n                fail(f\"{source} is not there\")",
     "test_windows_package", "test_a_missing_standard_library_file_stops_the_pack"),
    # build.cmd keeps its Unix line ends.
    (".github/scripts/windows_package.py", '    return re.sub(rb"\\r?\\n", b"\\r\\n", data)', "    return data",
     "test_windows_package", "test_build_cmd_has_windows_line_ends"),
    # A link to nothing is copied as if it were fine, and a symlink goes into the zip.
    (".github/scripts/windows_package.py", "            if path.is_symlink():\n                fail(f\"{path} is a symlink, which a zip does not take\")",
     "            if False:\n                fail(f\"{path} is a symlink, which a zip does not take\")",
     "test_windows_package", "test_a_zip_with_a_symlink_in_the_folder_is_not_written"),
    # The shape of the two workflows: a pull request starts the Windows one.
    (".github/workflows/windows-package.yml", "on:\n  workflow_dispatch:\n", "on:\n  pull_request:\n  workflow_dispatch:\n",
     "test_windows_package_workflow", "test_it_runs_by_hand_and_once_a_week_and_for_nothing_else"),
    # The Windows job that tests the package takes a checkout (and with it the symlinks of the tree).
    (".github/workflows/windows-package.yml", "    needs: [package]\n    runs-on: windows-2025\n    timeout-minutes: 45\n    permissions:\n      contents: read\n    steps:\n",
     "    needs: [package]\n    runs-on: windows-2025\n    timeout-minutes: 45\n    permissions:\n      contents: read\n    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n        with:\n          persist-credentials: false\n",
     "test_windows_package_workflow", "test_the_two_windows_jobs_run_on_a_named_windows_and_check_out_nothing"),
    # The planted faults are not run on Windows.
    (".github/workflows/windows-package.yml", "-Plant $plant -SkipBuildCheck", "-SkipBuildCheck",
     "test_windows_package_workflow", "test_the_test_plants_a_fault_for_each_thing_it_looks_at"),
    (".github/workflows/windows-package.yml", "greeting = 'run prints the greeting'", "greeting = 'run prints a greeting'",
     "test_windows_package_workflow", "test_the_test_plants_a_fault_for_each_thing_it_looks_at"),
    (".github/workflows/windows-package.yml", "          exit 0  # else", "          # else",
     "test_windows_package_workflow", "test_the_planted_faults_do_not_fail_the_step_that_plants_them"),
    # --- lean.py
    # a second Lean version anywhere beside the comparison with the other model goes unseen
    (".github/actions/lean/action.yml", "arm64-model/crosscheck/dmoracle/*", "arm64-model/crosscheck/*", "test_lean",
     "test_the_action_leaves_out_only_the_folder_with_the_other_projects_lean"),
    (CI + "lean.py", "    if want != have:", "    if False:", "test_lean", "test_another_installed_version_stops_before_lake_runs"),
    # --- workflow_rules.py: the new rules
    (CI + "workflow_rules.py", "            if writes and not (cond and guarded(cond.group(1))):", "            if False:",
     "test_workflow_rules", ("test_a_write_job_that_a_pull_request_can_start_is_refused", "test_a_guard_that_only_looks_like_one_is_refused",
                            "test_a_guard_with_an_or_beside_it_is_refused", "test_a_guard_under_a_not_is_refused",
                            "test_a_guard_in_a_comment_is_refused", "test_a_guard_that_is_part_of_another_term_is_refused",
                            "test_the_five_forms_that_the_review_found_are_refused",
                            "test_brackets_that_do_not_balance_are_refused_and_balanced_ones_are_fine")),
    (CI + "workflow_rules.py", '        if not re.search(r"^\\s*(?:-\\s+)?shell:', '        if False and not re.search(r"^\\s*(?:-\\s+)?shell:',
     "test_workflow_rules", "test_a_run_step_without_a_shell_is_refused"),
    # --- the walk over the crates in rattle/bootstrap/steps.sh
    ("rattle/bootstrap/steps.sh", "for (i = n; i; --i)", "for (i = n; i > 1; --i)",
     "test_bootstrap_crates", "test_a_small_graph_with_a_cycle_a_named_target_and_shared_crates"),
    ("rattle/bootstrap/steps.sh", "count = split(line, words)", "count = 1; words[1] = line",
     "test_bootstrap_crates", "test_a_small_graph_with_a_cycle_a_named_target_and_shared_crates"),
    # --- the development image: a mark inside, a profile and a folder of its own, and no release carries it
    ("rattle/bootstrap/steps.sh", "profile=${1:-release}", "profile=${1:-dev-image}",
     "test_bootstrap_image", "test_without_an_argument_it_is_the_image_of_a_release"),
    ("rattle/bootstrap/steps.sh", "mark=(--cfg dev_image)", "mark=()",
     "test_bootstrap_image", "test_the_development_image_is_marked_and_has_a_place_of_its_own"),
    ("rattle/bootstrap.sh", "build_image", "build_image dev-image",
     "test_bootstrap_image", "test_the_bootstrap_takes_the_image_of_a_release_alone"),
    ("rattle/bootstrap/image/main.rs", "#[unsafe(no_mangle)]", "",
     "test_bootstrap_image", "test_the_mark_is_in_no_other_image_and_release_sh_looks_for_it"),
    # --- the tests of another package: left out unless `-p` names it, and said
    # --- a Ctrl+C right after a command is told to end, or while `watch` ends them, leaves none running
    ("stack/cargo-rattle/cargo-rattle", "        try:  # from the first signal on, what ends this wait still ends the group\n            proc.terminate()\n            proc.wait(2)\n", "        proc.terminate()\n        try:\n            proc.wait(2)\n",
     "test_left_running", "test_a_ctrl_c_as_a_command_is_told_to_end_leaves_nothing"),
    ("stack/cargo-rattle/cargo-rattle", "            with _not_to_be_stopped():\n                self.stop_phases()\n", "            if True:\n                self.stop_phases()\n",
     "test_left_running", "test_a_ctrl_c_while_the_watch_ends_its_commands_spares_none"),
    # --- an included file outside src/ is named with the way out
    # --- the help after a CRLF refusal names the user's file, not the copy that `prove` reads
    ("stack/cargo-rattle/cargo-rattle", 'crlf_antt_help("\\n".join(self.shown(t) for t in text), ', 'crlf_antt_help("\\n".join(text), ',
     "test_prove", "test_the_command_for_a_crlf_antt_file_turns_the_users_file_and_prove_goes_on"),
    ("stack/cargo-rattle/cargo-rattle", "stderr=subprocess.DEVNULL, timeout=30).returncode:\n                return word",
     "stderr=subprocess.DEVNULL, timeout=30).returncode in (0, 9009):\n                return word",
     "test_line_ends", "test_on_windows_the_command_starts_with_a_python_that_runs"),
    # --- the compiler of the script's own package comes before the `rattle` on PATH
    ("stack/cargo-rattle/cargo-rattle", "    own = _own_compiler()\n    if own is not None:\n        return own\n", "",
     "test_compiler_path", ("test_the_package_of_the_script_comes_before_path", "test_a_link_to_the_script_is_followed",
                            "test_doctor_names_the_other_one_on_path_with_both_versions")),
    ("stack/cargo-rattle/cargo-rattle", "    return _compiler_in(Path(__file__).resolve().parent)", "    return _compiler_in(Path(__file__).parent)",
     "test_compiler_path", "test_a_link_to_the_script_is_followed"),
    ("stack/cargo-rattle/cargo-rattle", '        for name in _outside_src(joined):\n', '        for name in []:\n',
     "test_included_files", "test_a_file_outside_src_is_named_with_the_way_out"),
    # --- what a parent takes from a left-out file of another package's proofs goes with its `mod` line
    ("stack/cargo-rattle/cargo-rattle", 'from[ \\t]+%s(?:[', 'from[ \\t]+%s_(?:[',
     "test_prove_deps", "test_what_the_parent_uses_of_a_left_out_file_goes_with_its_mod_line"),
    # --- a build's note on the packages whose contracts it did not check is one for all of them
    ("stack/cargo-rattle/cargo-rattle", '        second += "\\nnote: %s" % _not_checked_line(left)\n',
     '        second += "".join("\\nnote: %s" % _not_checked_words(e) for e in left)\n',
     "test_status.StatusTests", "test_a_build_names_every_package_whose_contracts_were_not_checked_in_one_note"),
    ("stack/cargo-rattle/cargo-rattle", "        return package is not self.project.package and package.name not in", "        return False and package.name not in",
     "test_prove", ("test_they_are_left_out_and_said", "test_the_json_line_names_them", "test_a_macro_call_is_said_without_a_count", "test_a_test_under_another_spelling_is_said_too", "test_its_test_deps_are_not_proved_as_its_tests_are_left_out", "test_a_foreign_function_of_a_crate_that_is_not_in_the_proof_is_not_said_to_be_assumed")),
    ("stack/cargo-rattle/cargo-rattle", "                self.tests_left.append({", "                str({",
     "test_prove", ("test_they_are_left_out_and_said", "test_the_json_line_names_them", "test_a_macro_call_is_said_without_a_count", "test_a_test_under_another_spelling_is_said_too", "test_its_test_deps_are_not_proved_as_its_tests_are_left_out")),
    ("stack/cargo-rattle/cargo-rattle", "        self.check_named_packages(order)\n", "",
     "test_prove", "test_a_name_that_is_not_in_the_proof_is_refused"),
    # --- a test by a path or from a `cfg_attr` is a test too: left out of another package, it is said
    ("stack/cargo-rattle/cargo-rattle", "                fn.is_test = any(map(_makes_a_test, outer))\n", '                fn.is_test = "test" in names\n',
     "test_prove", "test_a_test_under_another_spelling_is_said_too"),
    # status: a library alone is called proved-alone although what was read for it changed
    ("stack/cargo-rattle/cargo-rattle", '            if problem_of(name, alone=True) is None:', '            if shared.get("record") or _load_record(project, target)[0]:',
     'test_status', ("test_a_change_takes_the_word_back", "test_a_file_is_named_from_the_folder_of_the_manifest",
                     "test_a_file_of_a_package_elsewhere_has_its_whole_path",
                     "test_watch_finds_the_functions_of_a_crate_with_a_folder_of_its_own", "test_a_folder_that_linux_does_not_find_any_more_is_unproved", "test_a_compiler_of_the_same_size_and_time_but_other_bytes_is_unproved", "test_a_compiler_replaced_after_the_proof_is_unproved", "test_a_compiler_that_the_project_names_is_not_taken_for_the_one_that_proved", "test_a_copy_of_the_project_with_its_record_is_not_proved_here", "test_a_dependency_edited_is_unproved_whatever_its_time", "test_a_file_added_is_unproved", "test_a_file_or_folder_that_cannot_be_read_does_not_count_as_unchanged", "test_a_file_removed_is_unproved", "test_a_folder_of_records_that_leads_into_the_project_is_never_used", "test_a_kept_record_copied_from_another_project_is_refused", "test_a_kept_record_edited_by_hand_is_refused", "test_a_link_in_the_users_folder_is_refused", "test_a_manifest_edited_is_unproved", "test_a_manifest_saved_after_it_was_read_is_recorded_as_it_was_read", "test_a_named_folder_keeps_the_proof_across_jobs", "test_a_notice_beside_the_source_is_added_changed_or_removed", "test_a_project_moved_to_another_path_is_not_proved_here", "test_a_proof_kit_replaced_after_the_proof_is_unproved", "test_a_proof_kit_with_a_file_changed_is_not_taken_on_its_listing", "test_a_proof_that_stops_leaves_no_old_record_standing", "test_a_record_cut_short_or_damaged_or_missing_is_unproved", "test_a_record_of_another_program_does_not_cover_this_one", "test_a_record_of_another_user_or_open_to_writes_is_refused", "test_a_record_that_the_project_brings_never_counts", "test_a_record_with_a_sum_cut_short_is_damaged", "test_a_record_without_features_stands_for_no_features_only", "test_a_removed_result_of_the_proof_takes_the_word_back", "test_a_source_edited_with_its_old_time_restored_is_unproved", "test_a_verdict_file_replaced_is_unproved", "test_an_edit_in_the_same_tick_as_the_verdict_is_unproved", "test_no_compiler_to_check_against_means_unproved", "test_only_legacy_or_matching_proof_targets_count", "test_prove_and_status_say_the_same_of_a_library_alone", "test_the_build_summary_counts_what_the_record_vouches_for", "test_the_names_that_the_proof_gave_are_part_of_the_record_and_a_bad_list_is_damage", "test_watch_sends_nobody_to_prove_for_a_library_that_is_proved_alone")),
    # status: a library that prove said Proved of is unproved again in status
    ("stack/cargo-rattle/cargo-rattle", '        for name in self.alone:\n            theorem', '        for name in []:\n            theorem',
     'test_status', ("test_a_damaged_entry_of_a_library_counts_nothing", "test_prove_and_status_say_the_same_of_a_library_alone")),
    # status: more is claimed of a library alone than prove says of it
    ("stack/cargo-rattle/cargo-rattle", '                    proved = "proved-alone" if state', '                    proved = "proved" if state',
     'test_status', "test_prove_and_status_say_the_same_of_a_library_alone"),
    # clean: removes the target folder under a build that writes into it
    ("stack/cargo-rattle/cargo-rattle", '    busy = _folder_being_written(doomed)\n', '    busy = None\n',
     'test_clean_beside', "test_a_build_that_is_writing_stops_clean_and_nothing_is_removed"),
    # audit, update: a folder in the place of a record is a package that the index does not have
    ("stack/cargo-rattle/cargo-rattle", '            if os.path.lexists(path) and not path.is_file():', '            if False:',
     'test_index_not_a_file', ("test_a_folder_in_the_place_of_a_record", "test_a_pipe_in_the_place_of_a_record")),
    # test: what only a build that unwinds has is left out without a word
    ("stack/cargo-rattle/cargo-rattle", '    return built("unwind") - built("abort")\n', '    return set()\n',
     'test_test_functions', ("test_those_behind_panic_unwind_are_found_in_items_modules_and_files",
                             "test_one_behind_not_panic_abort_is_looked_for_and_found")),
    # test: one behind a feature that is off is counted as left out by the panic
    ("stack/cargo-rattle/cargo-rattle", 'lambda words: _linux_cfg(words, table) is True)', 'lambda words: _linux_cfg(words, table) is not False)',
     'test_test_functions', "test_what_cargo_test_would_not_run_here_either_is_not_counted"),
    # test: the count of what was left out is worked out and never said
    ("stack/cargo-rattle/cargo-rattle", '    if left_out:\n        sys.stdout.flush()\n', '    if False:\n        sys.stdout.flush()\n',
     'test_test_functions', "test_a_run_says_them_after_its_result_and_in_its_json_and_does_not_fail"),
    # test: a scan that dies changes the outcome of a run whose tests passed
    ("stack/cargo-rattle/cargo-rattle", '    except (Exception, SystemExit):  # not KeyboardInterrupt', '    except Exception:  # not KeyboardInterrupt',
     'test_test_functions', "test_a_scan_that_cannot_be_made_leaves_the_run_as_it_is_without_a_note"),
    # cargo habits: b, c, r, t and rm are no commands
    ("stack/cargo-rattle/cargo-rattle", '        aliases = dict(_SHORT_NAMES, **config["alias"])', '        aliases = config["alias"]',
     'test_cargo_habits', ("test_help_and_the_name_of_a_command", "test_the_short_names_of_cargo")),
    # cargo habits: --frozen still downloads
    ("stack/cargo-rattle/cargo-rattle", '        args.locked = args.offline = True\n', '        args.locked = True\n',
     'test_cargo_habits', "test_frozen_is_locked_and_offline"),
    # --- a weak dependency feature waits for the package's own optional dependency, as in Cargo
    ('stack/cargo-rattle/cargo-rattle', '            if (holder, waited) == edge:\n', '            if waited == edge[1]:\n',
     'test_features', 'test_a_weak_feature_waits_for_the_own_optional_dependency'),
    # --- lock --locked reads the archive that is not here, and takes no copy of requires from the lock on trust
    ('stack/cargo-rattle/cargo-rattle', '    absent = [n["name"] for n in read_graph(folder, archives)["packages"]\n', '    absent = [n["name"] for n in []\n',
     'test_lock', ('test_locked_refuses_an_edited_requires_of_an_archive_that_is_not_here',
                   'test_locked_offline_without_an_archive_says_that_it_cannot_tell')),
    # --- what only a switched-off package requires is not the program's own
    ('stack/cargo-rattle/cargo-rattle', '            if not named and any(dep not in loaded for dep in raw_packages):\n', '            if False:\n',
     'test_features', ('test_what_only_a_switched_off_package_requires_is_not_the_programs_own',
                       'test_what_only_the_requirements_of_a_package_that_is_off_turn_on_is_not_built')),
    # --- a lock file that says something twice, or whose format is no number, is not the one that `lock` writes
    ('stack/cargo-rattle/cargo-rattle', '    if twice:  # only one', '    if False:  # only one',
     'test_lock.LockTests', 'test_a_lock_file_with_one_package_twice_is_refused'),
    ('stack/cargo-rattle/cargo-rattle', 'type(lock.get("format_version")) is not int \\', 'False \\',
     'test_lock.LockTests', 'test_a_lock_file_that_is_not_one_is_refused_with_a_hint'),
    # --- `--features DEP/FEAT` counts beside --all-features, as in Cargo
    ('stack/cargo-rattle/cargo-rattle', '    for item in cli_features:  # beside --all-features too: `DEP/FEAT` asks for more than it does\n', '    for item in [] if all_features else cli_features:\n',
     'test_features', 'test_a_dependency_feature_of_the_flag_counts_beside_all_features'),
    # --- build, check, run, test and clean at the root of a workspace go through every chosen member
    ('stack/cargo-rattle/cargo-rattle', '        for i, member in enumerate(chosen):\n', '        for i, member in enumerate(chosen[:1]):\n',
     'test_workspace_commands.GoingThrough',
     ('test_a_member_that_ends_with_0_does_not_end_the_others', 'test_each_member_gets_arguments_of_its_own',
      'test_no_fail_fast_goes_through_every_member_and_fails_at_the_end')),
    # --- install --path builds a package for release
    ('stack/cargo-rattle/cargo-rattle', '    build.manifest_path, build.release, build.lib, build.target_dir = str(folder / MANIFEST), True, False, None\n', '    build.manifest_path, build.release, build.lib, build.target_dir = str(folder / MANIFEST), False, False, None\n',
     'test_workspace_commands', 'test_install_path_builds_a_package_for_release_and_puts_it_in_bin'),
    # --- `update` also skips the version that brings a new package that cannot be had
    ('stack/cargo-rattle/cargo-rattle', 'holder[0] not in self.added and (', '(',
     'test_update.UpdateTests', 'test_a_version_that_brings_a_package_that_cannot_be_had_is_skipped'),
    # --- what a taken package lists has to be in the program's `packages`, also where it asks for nothing
    ('stack/cargo-rattle/cargo-rattle', '                elif dep_name not in raw_packages:  # it asks', '                elif False:  # it asks',
     'test_features.BuildFeatures', 'test_what_a_taken_package_lists_has_to_be_there_as_for_lock'),
    # --- what a taken package only lists, for another to require, asks for nothing
    ('stack/cargo-rattle/cargo-rattle', 'opt["listed"] = not is_root and not has_opts', 'opt["listed"] = False',
     'test_features.BuildFeatures', 'test_what_a_taken_package_lists_for_another_asks_for_nothing'),
    # --- what only a switched off package's requirements turn on is not built, and no feature names itself
    ('stack/cargo-rattle/cargo-rattle', 'on = active if asked_on is None else asked_on', 'on = active',
     'test_features.BuildFeatures', 'test_what_only_the_requirements_of_a_package_that_is_off_turn_on_is_not_built'),
    ('stack/cargo-rattle/cargo-rattle', '        if name in items:\n', '        if False:\n',
     'test_features.BuildFeatures', 'test_a_feature_that_names_itself_is_refused'),
    # --- what a read package names and none requires is on with its defaults, whatever else is off
    ('stack/cargo-rattle/cargo-rattle', 'dep not in required_by_others and (not named or names_a_crate_of_it(named_by_others))', 'dep not in required_by_others and not named',
     'test_features.BuildFeatures', 'test_what_a_package_names_without_requires_keeps_its_defaults'),
    # --- a member that `-p` names and that cannot be built fails the command
    ('stack/cargo-rattle/cargo-rattle', '    if args.package and len(chosen) < len(selected):', '    if False:',
     'test_workspace_commands', 'test_a_member_of_bazel_alone_is_named'),
    # --- an optional requirement does not hold `add` back
    ('stack/cargo-rattle/cargo-rattle', 'if type(requires[name]) is dict and requires[name].get("optional") is True:', 'if False:',
     'test_features.BuildFeatures', 'test_add_is_not_held_to_a_requirement_that_is_optional'),
    # --- a program of src/bin that nothing builds is said
    ('stack/cargo-rattle/cargo-rattle', '    _warn_unlisted_programs(job.project)\n    wanted = pick_targets(job.project, args, mode)\n', '    wanted = pick_targets(job.project, args, mode)\n',
     'test_workspace_commands', ('test_a_program_in_src_bin_is_said_to_be_not_built', 'test_a_folder_of_src_bin_is_named_by_its_folder')),
    # --- a member that ends with 0 does not end the command for the others
    ('stack/cargo-rattle/cargo-rattle', '                if stop.code in (None, 0):  # that member', '                if stop.code is None:  # that member',
     'test_workspace_commands', 'test_a_member_that_ends_with_0_does_not_end_the_others'),
    # --- each member of a workspace gets arguments of its own
    ('stack/cargo-rattle/cargo-rattle', '                args.fn(_copy_of_arguments(args))  # a command', '                args.fn(args)  # a command',
     'test_workspace_commands', 'test_each_member_gets_arguments_of_its_own'),
    # --- `test --no-fail-fast` goes through every member
    ('stack/cargo-rattle/cargo-rattle', 'args.cmd == "test" and args.no_fail_fast', 'False',
     'test_workspace_commands', 'test_no_fail_fast_goes_through_every_member_and_fails_at_the_end'),
    # --- an answer in JSON for one package is not given for several
    ('stack/cargo-rattle/cargo-rattle', '    if len(chosen) > 1 and (getattr(args, "message_format", None) == "json"', '    if len(chosen) > 99 and (getattr(args, "message_format", None) == "json"',
     'test_workspace_commands', ('test_an_answer_for_one_package_is_refused_for_several', 'test_what_writes_for_one_package_is_refused_for_several')),
    # --- a member with no crates is named as left out
    ('stack/cargo-rattle/cargo-rattle', '        if member not in chosen:\n            print(', '        if False:\n            print(',
     'test_workspace_commands', 'test_a_member_of_bazel_alone_is_named'),
    # --- -p beside --manifest-path is not passed over
    ('stack/cargo-rattle/cargo-rattle', '        if picks and getattr(args, "manifest_path", None):', '        if False:',
     'test_workspace_commands', 'test_p_is_not_passed_over_beside_a_manifest_path'),
    # --- a member that ends with no proof is not counted as proved, whatever its status
    ('stack/cargo-rattle/cargo-rattle', '            if code in (None, 0) and outcome is not None:\n', '            if code in (None, 0):\n                outcome = outcome or {"assumed": False, "axioms": False, "alone": [], "left": [], "changed": lambda: None}\n',
     'test_workspace_commands',
     'test_a_member_that_ends_with_no_proof_and_status_0_is_not_proved'),
    # --- a member of the workspace that was not asked for leaves it not proved
    ('stack/cargo-rattle/cargo-rattle', '    ends += [(label, None, "not asked for") for folder, label in everyone if folder not in asked]', '    ends += []',
     'test_workspace_commands',
     ('test_a_member_that_is_added_while_the_others_are_proved_was_not_asked', 'test_an_excluded_member_leaves_the_workspace_not_proved',
      'test_p_proves_one_member_and_claims_nothing_of_the_workspace')),
    # --- the workspace is not claimed while a target or a member is left out
    ('stack/cargo-rattle/cargo-rattle', '        if left:\n            say("Proved",', '        if False:\n            say("Proved",',
     'test_workspace_commands',
     ('test_a_target_that_a_member_left_out_is_named_and_the_workspace_is_not_claimed',
      'test_a_member_without_crates_keeps_the_workspace_from_being_claimed',
      'test_a_folder_that_cannot_be_listed_keeps_the_workspace_from_being_claimed')),
    # --- tests/, examples/ and benches/ limit the sentence of a workspace and do not take it away
    ('stack/cargo-rattle/cargo-rattle', 'return target["kind"] not in _EXTRA_TARGETS or target["name"].endswith("/")', 'return True',
     'test_workspace_commands', 'test_tests_and_examples_only_limit_the_sentence_of_the_workspace'),
    # --- a folder that cannot be listed takes it away
    ('stack/cargo-rattle/cargo-rattle', 'return target["kind"] not in _EXTRA_TARGETS or target["name"].endswith("/")', 'return target["kind"] not in _EXTRA_TARGETS',
     'test_workspace_commands', 'test_a_folder_that_cannot_be_listed_keeps_the_workspace_from_being_claimed'),
    # --- `prove` says what of the package it did not prove
    ('stack/cargo-rattle/cargo-rattle', '        self.not_proved = _targets_not_proved(self.project, set(order))\n', '        self.not_proved = []\n',
     'test_prove_alone',
     ('test_the_program_that_lib_leaves_out_is_named', 'test_the_last_line_of_the_json_names_what_was_left_out',
      'test_tests_examples_and_benches_are_counted_in_the_note_and_named_in_the_json', 'test_a_workspace_is_not_claimed_while_lib_leaves_a_program_out')),
    # --- an interrupt stops the proving of a workspace
    ('stack/cargo-rattle/cargo-rattle', '                stopped = code in (_BUILD_INTERRUPTED, 128 + signal.SIGTERM)', '                stopped = False',
     'test_workspace_commands',
     'test_an_interrupt_stops_and_the_rest_is_not_run'),
    # --- the last line of a proved workspace says what it rests on
    ('stack/cargo-rattle/cargo-rattle', '        if any(o["assumed"] for o in outcomes):', '        if False:',
     'test_workspace_commands',
     'test_the_last_line_says_what_the_proof_of_a_member_rests_on'),
    # --- `prove` and `status` at the root take every member, not the default ones
    ('stack/cargo-rattle/cargo-rattle', '        args.workspace = True  # every member', '        args.workspace = False  # every member',
     'test_workspace_commands',
     ('test_an_excluded_member_leaves_the_workspace_not_proved',
      'test_every_member_is_proved_not_only_the_default_ones')),
    # --- `--fill` and `--keep-proved` are for one member
    ('stack/cargo-rattle/cargo-rattle', '        for option in ("fill", "keep_proved"):', '        for option in ():',
     'test_workspace_commands',
     'test_what_writes_for_one_package_is_refused_for_several'),
    # --- the JSON of one member does not stand for an excluded rest
    ('stack/cargo-rattle/cargo-rattle', '            and len(chosen) < len(_workspace_members_with_crates()):', '            and False:',
     'test_workspace_commands',
     'test_json_does_not_give_the_verdict_of_one_member_for_an_excluded_rest'),
    # --- `status` goes on to the next member after one that failed
    ('stack/cargo-rattle/cargo-rattle', '                keep_going = args.cmd == "status" or (', '                keep_going = False or (',
     'test_workspace_commands',
     'test_status_answers_for_every_member_also_after_one_that_failed'),
    # --- `-p` of `prove` keeps its meaning in a member
    ('stack/cargo-rattle/cargo-rattle', '    if args.cmd == "prove" and (found is None or found[1] is not None):', '    if args.cmd == "prove" and found is None:',
     'test_workspace_commands',
     'test_p_in_a_member_keeps_its_meaning_for_prove'),
    # --- the program of an example goes to target/PROFILE/examples
    ('stack/cargo-rattle/cargo-rattle', '            final = self.out / "examples" / (crate.example + suffix)', '            final = self.out / (crate.example + suffix)',
     'test_examples',
     ('test_a_named_example_is_the_only_one_built',
      'test_an_example_and_a_program_of_the_package_do_not_share_a_name',
      'test_build_examples_makes_each_program_in_target_examples',
      'test_run_starts_the_example')),
    # --- an example sees the package's libraries
    ('stack/cargo-rattle/cargo-rattle', '        if crate.package is package and crate.kind == "lib":\n            deps.append(crate.name)', '        if crate.package is package and crate.kind == "lib" and what == "test":\n            deps.append(crate.name)',
     'test_examples',
     'test_build_examples_makes_each_program_in_target_examples'),
    # --- `--examples` is every example
    ('stack/cargo-rattle/cargo-rattle', '    wanted = list(found) if getattr(args, "examples", False) else list(dict.fromkeys(named))', '    wanted = list(dict.fromkeys(named))',
     'test_examples',
     'test_build_examples_makes_each_program_in_target_examples'),
    # --- `run` takes one of --bin and --example
    ('stack/cargo-rattle/cargo-rattle', '    if mode == "run" and (getattr(args, "bin", None) or len(named) != 1):', '    if False:',
     'test_examples',
     'test_run_refuses_two_programs'),
    # --- `run --example` at a workspace root takes the member that has it
    ('stack/cargo-rattle/cargo-rattle', '            programs = [m for m in chosen if args.example in dict(example_targets(m.folder))]', '            programs = programs',
     'test_workspace_commands',
     'test_run_example_takes_the_member_that_has_it'),
    # --- a flag stands before the command too
    ('stack/cargo-rattle/cargo-rattle', '        if argv[0] in _EVERY_COMMAND_FLAGS or argv[0].startswith("--color="):', '        if argv[0].startswith("--color="):',
     'test_global_flags',
     ('test_offline_is_not_dropped_where_a_command_has_none',
      'test_quiet_before_the_command_is_quiet',
      'test_quiet_is_no_refusal_where_there_is_nothing_to_quiet')),
    # --- --offline before a command without it is refused, not dropped
    ('stack/cargo-rattle/cargo-rattle', '        elif flag not in ("-q", "--quiet", "-v", "--verbose"):', '        elif False:',
     'test_global_flags',
     'test_offline_is_not_dropped_where_a_command_has_none'),
    # --- `--color always` colors the status verbs
    ('stack/cargo-rattle/cargo-rattle', '    if _colors():  # past', '    if False:  # past',
     'test_global_flags',
     ('test_cargo_term_color_says_it_and_the_flag_wins',
      'test_color_always_colors_the_verbs',
      'test_it_stands_before_a_short_name_too')),
    # --- NO_COLOR holds on a terminal
    ('stack/cargo-rattle/cargo-rattle', 'and not os.environ.get("NO_COLOR")', 'and True',
     'test_global_flags',
     'test_no_color_holds_on_a_terminal'),
    # --- CARGO_TERM_COLOR is read, after `--color`
    ('stack/cargo-rattle/cargo-rattle', '    want = _color_choice or os.environ.get("CARGO_TERM_COLOR") or "auto"', '    want = _color_choice or "auto"',
     'test_global_flags',
     ('test_cargo_term_color_says_it_and_the_flag_wins', 'test_cargo_term_color_never_holds_on_a_terminal')),
    # --- what the help hides, a completion does not offer
    ('stack/cargo-rattle/cargo-rattle', '        if action.help is argparse.SUPPRESS:\n            continue\n        if isinstance(action, argparse._SubParsersAction):\n            for name', '        if False:\n            continue\n        if isinstance(action, argparse._SubParsersAction):\n            for name',
     'test_completions.Completions',
     'test_what_is_not_in_the_help_is_not_offered'),
    # --- a completion goes into the commands below a command
    ('stack/cargo-rattle/cargo-rattle', '                below.update(_completion_table(child, (path + " " + name).strip()))', '                pass',
     'test_completions.Completions',
     ('test_each_script_names_each_command_and_its_options',
      'test_the_commands_below_a_command_and_the_flags_before_it_are_there',
      'test_what_is_not_in_the_help_is_not_offered')),
    # --- the flags that stand before the command are completed there
    ('stack/cargo-rattle/cargo-rattle', '    table[""][0].extend(_EVERY_COMMAND_FLAGS + ("--color",))', '    table[""][0].extend(())',
     'test_completions.Completions',
     'test_the_commands_below_a_command_and_the_flags_before_it_are_there'),
    # --- a manifest that cannot be read is the command's own to say
    ('stack/cargo-rattle/cargo-rattle', '    except OSError:  # a folder that was deleted or that may not be read: the command says so, in its last line too\n        return args.fn(args)\n', '',
     'test_workspace_commands',
     'test_the_command_itself_says_what_is_wrong_with_the_folder'),
    # --- a source that changed while the other members were proved is not claimed with them
    ('stack/cargo-rattle/cargo-rattle', '        found = outcome and outcome["changed"]()\n', '        found = None\n',
     'test_workspace_commands',
     'test_a_source_that_changes_while_the_rest_is_proved_leaves_the_workspace_not_proved'),
    # --- the members of a workspace are read when its proof has ended
    ('stack/cargo-rattle/cargo-rattle', '    everyone = _workspace_members_with_crates()  # read now', '    everyone = [(m.folder, m.label) for m in chosen]  # read now',
     'test_workspace_commands',
     ('test_a_member_that_is_added_while_the_others_are_proved_was_not_asked',
      'test_an_excluded_member_leaves_the_workspace_not_proved',
      'test_p_proves_one_member_and_claims_nothing_of_the_workspace')),
    # --- the pages show only what is public
    ('stack/cargo-rattle/cargo-rattle', 'if not (public or crate.program):', 'if False:',
     'test_doc_command',
     ('test_the_list_has_each_module_its_types_then_its_functions',
      'test_the_public_items_with_their_words_and_contracts',
      'test_what_is_reexported_is_shown_where_it_is_reexported')),
    # --- a page says proved only as status does
    ('stack/cargo-rattle/cargo-rattle', 'words = _DOC_PROOF.get(state)\n', 'words = "Proved."\n',
     'test_doc_command',
     ('test_a_contract_is_proved_only_as_status_says',
      'test_a_program_that_the_last_prove_left_out_is_not_said_proved',
      'test_without_a_proof_no_page_says_proved')),
    # --- the words of a source are no markup on a page
    ('stack/cargo-rattle/cargo-rattle', 'out.append(html.escape(text[last:]))', 'out.append(text[last:])',
     'test_doc_command',
     'test_nothing_of_a_source_is_markup_and_nothing_is_fetched'),
    # --- no page of two states of the sources is written
    ('stack/cargo-rattle/cargo-rattle', '    if _differs(before, read()):\n', '    if False:\n',
     'test_doc_command',
     'test_a_source_that_changes_meanwhile_writes_no_page'),
    # --- a page is opened only when asked
    ('stack/cargo-rattle/cargo-rattle', '    if args.open:\n', '    if True:\n',
     'test_doc_command',
     'test_open_only_when_asked'),
    # --- a struct's page leaves out its private fields
    ('stack/cargo-rattle/cargo-rattle', '_doc_struct(code) if kind == "struct" else code', 'code',
     'test_doc_command',
     'test_the_public_items_with_their_words_and_contracts'),
    # --- no heading level is left out on a page
    ('stack/cargo-rattle/cargo-rattle', 'level = 3 if module else 2', 'level = 3',
     'test_doc_command',
     'test_no_heading_level_is_left_out'),
    # --- bench at a workspace root goes through the members
    ('stack/cargo-rattle/cargo-rattle', '"test", "bench", "doc", "clean"', '"test", "doc", "clean"',
     'test_more_commands',
     'test_bench_and_doc_go_through_the_members'),
    # --- a build that fails still ends its lines of JSON
    ('stack/cargo-rattle/cargo-rattle', '        _build_finished(False)\n        raise\n', '        raise\n',
     'test_more_commands',
     ('test_a_build_that_fails_says_so_in_its_last_line',
      'test_a_build_that_stops_before_the_compiler_says_so_too')),
    # --- locate-project --workspace gives the root
    ('stack/cargo-rattle/cargo-rattle', '        folder = find_workspace_root(folder) or folder\n    file', '        pass\n    file',
     'test_more_commands',
     'test_workspace_gives_the_root'),
    # --- a page shows what a glob re-exports
    ('stack/cargo-rattle/cargo-rattle', '                if alias is None:\n', '                if alias is None and False:\n',
     'test_doc_command',
     ('test_a_clause_is_one_line_that_keeps_its_indentation_when_it_wraps',
      'test_the_list_has_each_module_its_types_then_its_functions',
      'test_the_types_of_a_module_stand_before_its_functions',
      'test_what_a_trait_does_for_foreign_types_is_one_line',
      'test_what_is_reexported_is_shown_where_it_is_reexported')),
    # --- a page shows what a private module has that is re-exported
    ('stack/cargo-rattle/cargo-rattle', '                    found = [(alias, target) for c, m in modules_of', '                    found = [] and [(alias, target) for c, m in modules_of',
     'test_doc_command',
     ('test_a_clause_is_one_line_that_keeps_its_indentation_when_it_wraps',
      'test_a_crate_of_the_package_that_is_reexported_and_one_called_index',
      'test_the_list_has_each_module_its_types_then_its_functions',
      'test_what_is_reexported_is_shown_where_it_is_reexported')),
    # --- what a trait does for foreign types is one line
    ('stack/cargo-rattle/cargo-rattle', '            if item["foreign"]:\n', '            if False:\n',
     'test_doc_command',
     'test_what_a_trait_does_for_foreign_types_is_one_line'),
    # --- a Display without words or contract is not shown
    ('stack/cargo-rattle/cargo-rattle', '                and not (line["clauses"] or line["marks"] or words):\n            return\n', '                and not (line["clauses"] or line["marks"] or words):\n            pass\n',
     'test_doc_command',
     'test_what_a_trait_does_for_foreign_types_is_one_line'),
    # --- the list of a page has the types first
    ('stack/cargo-rattle/cargo-rattle', '        kind = 0 if place.item["kind"] != "fn" else 1\n', '        kind = 0\n',
     'test_doc_command',
     'test_the_types_of_a_module_stand_before_its_functions'),
    # --- the page of a crate called index is not the list
    ('stack/cargo-rattle/cargo-rattle', 'return "index-crate" if crate.lower() == "index" else crate', 'return crate',
     'test_doc_command',
     'test_a_crate_of_the_package_that_is_reexported_and_one_called_index'),
    # --- a block comment is a doc comment
    ('stack/cargo-rattle/cargo-rattle', '            if not start.startswith("/**") or start.startswith("/***"):\n', '            if True:\n',
     'test_doc_command',
     'test_what_is_reexported_is_shown_where_it_is_reexported'),
    # --- a line of a signature that wraps stands deeper
    ('stack/cargo-rattle/cargo-rattle', '% (len(line) - len(line.lstrip(" ")),', '% (0,',
     'test_doc_command',
     'test_a_clause_is_one_line_that_keeps_its_indentation_when_it_wraps'),
    # --- a link with words leads to its item
    ('stack/cargo-rattle/cargo-rattle', '            target, shown = resolve(address.strip("`"), here), _doc_inline(words, here, resolve)\n', '            target, shown = None, _doc_inline(words, here, resolve)\n',
     'test_doc_command',
     'test_what_is_reexported_is_shown_where_it_is_reexported'),
    # --- the members of a workspace share one list of pages
    ('stack/cargo-rattle/cargo-rattle', '        shared["pages"].update(pages)\n', '',
     'test_doc_command',
     'test_the_members_share_one_folder_and_one_list_at_the_root'),
    # --- A command of Cargo's that is not here is answered with ours.
    ('stack/cargo-rattle/cargo-rattle', '"info": "`cargo rattle search NAME` asks the index what it lists",',
     '"info": "",',
     'test_first_week', 'test_a_command_of_cargo_is_answered_with_one_of_ours'),
    # --- A flag of Cargo's is answered with what to type.
    ('stack/cargo-rattle/cargo-rattle', '("build", "--all-targets"): _PROGRAMS_ONLY,',
     '("build", "--all-targets"): "",',
     'test_first_week', 'test_a_flag_of_cargo_is_answered_with_what_to_type'),
    # --- A flag for the test programs is named as one.
    ('stack/cargo-rattle/cargo-rattle', 'if args.cmd == "test" and flag in _AFTER_THE_DASHES:',
     'if args.cmd == "tests" and flag in _AFTER_THE_DASHES:',
     'test_first_week', 'test_a_flag_for_the_tests_goes_after_the_dashes'),
    # --- Two packages for `add` are answered.
    ('stack/cargo-rattle/cargo-rattle', 'if args.cmd == "add" and not any(word.startswith("-") for word in unknown):',
     'if args.cmd == "adds" and not any(word.startswith("-") for word in unknown):',
     'test_first_week', 'test_two_packages_for_add_are_answered'),
    # --- The features of `add` join those of the entry.
    ('stack/cargo-rattle/cargo-rattle', 'features = list(dict.fromkeys((had if type(had) is list else []) + wanted))',
     'features = list(wanted)',
     'test_first_week', 'test_the_features_are_written_and_join_those_there'),
    # --- `add --path` refuses a feature that the folder lacks.
    ('stack/cargo-rattle/cargo-rattle', '_refuse_unknown_features(Path(args.path) / MANIFEST, features)',
     'pass',
     'test_first_week', 'test_a_feature_that_the_folder_lacks_writes_nothing'),
    # --- `add URL --features` writes them into the entry of that URL.
    ('stack/cargo-rattle/cargo-rattle', 'if type(entry) is dict and entry.get("url") == args.url]',
     'if False]',
     'test_first_week', 'test_an_add_from_an_archive_takes_them_too'),
    # --- `tree -i` goes all the way up to the program.
    ('stack/cargo-rattle/cargo-rattle', 'if edge["name"] not in seen:\n                seen.add',
     'if False:\n                seen.add',
     'test_first_week', 'test_it_lists_who_depends_on_the_package_up_to_the_program'),
    # --- `tree -i` names no package that is not there.
    ('stack/cargo-rattle/cargo-rattle', 'if name not in above and name not in tops:',
     'if False:',
     'test_first_week', 'test_a_package_that_is_not_in_the_graph_is_refused'),
    # --- `tree -i -p` starts at the chosen members.
    ('stack/cargo-rattle/cargo-rattle', 'for m in graph["workspace"]["members"] if m["path"] in chosen]',
     'for m in graph["workspace"]["members"]]',
     'test_first_week', 'test_the_chosen_members_stand_at_the_top'),
    # --- `-C DIR` works in that folder.
    ('stack/cargo-rattle/cargo-rattle', 'os.chdir(argv[1])\n            except',
     'pass\n            except',
     'test_first_week', ('test_c_works_as_if_started_in_that_folder', 'test_c_with_a_folder_that_is_not_there_is_refused')),
    # --- `-V` is `--version`.
    ('stack/cargo-rattle/cargo-rattle', 'ap.add_argument("-V", "--version",',
     'ap.add_argument("--version",',
     'test_first_week', 'test_capital_v_prints_the_version'),
    # --- `--list` names the commands.
    ('stack/cargo-rattle/cargo-rattle', 'print("    %-16s%s" % (command.dest, command.help or ""))',
     'pass',
     'test_first_week', 'test_list_names_each_command_with_its_line'),
    # --- A missing comma is marked behind the entry that lacks it.
    ('stack/cargo-rattle/cargo-rattle', 'at, hint = len(doc[:at].rstrip()), "add a `,` here"',
     'hint = "add a `,` here"',
     'test_first_week', 'test_a_missing_comma_is_shown_behind_the_entry_that_lacks_it'),
    # --- A missing end is not called a comma.
    ('stack/cargo-rattle/cargo-rattle', 'if doc[at:at + 1] in (\'"\', "{", "["):',
     'if True:',
     'test_first_week', 'test_an_end_that_is_missing_is_not_called_a_comma'),
    # --- A long line of a manifest is cut around the place.
    ('stack/cargo-rattle/cargo-rattle', 'cut = max(0, column - 80)',
     'cut = 0',
     'test_first_week', 'test_a_long_line_is_shown_around_the_place'),
    # --- A key that is nearly right is named.
    ('stack/cargo-rattle/cargo-rattle', '"; did you mean `%s`?" % near[0] if near else ""), file=sys.stderr)',
     '""), file=sys.stderr)',
     'test_first_week', 'test_a_key_that_is_nearly_right_is_named'),
    # --- A slip in `crates` is no program of Bazel.
    ('stack/cargo-rattle/cargo-rattle', 'if slip:\n            die',
     'if False:\n            die',
     'test_first_week', 'test_a_slip_in_crates_is_no_program_of_bazel'),
    # --- The wrong one of `name` and `version` is named.
    ('stack/cargo-rattle/cargo-rattle', '_NAME_OK.match(name) else "version"',
     '_NAME_OK.match(name) else "name"',
     'test_first_week', ('test_the_wrong_one_of_name_and_version_is_named', 'test_a_missing_one_is_called_missing')),
    # --- A version that `add` refuses is warned about.
    ('stack/cargo-rattle/cargo-rattle', 'if not _VERS.fullmatch(version) and not (getattr',
     'if False and not (getattr',
     'test_first_week', 'test_a_version_of_two_numbers_is_warned_about'),
    # --- A slip at `add` names what to type.
    ('stack/cargo-rattle/cargo-rattle', '_refuse_slips(args.url)\n',
     'pass\n',
     'test_first_week', 'test_each_slip_names_what_to_type'),
    # --- A manifest that `add` makes is named.
    ('stack/cargo-rattle/cargo-rattle', 'if made and (Path.cwd() / PROGRAM_MANIFEST).exists():',
     'if False:',
     'test_first_week', 'test_a_manifest_that_add_makes_is_named'),
    # --- In a folder inside a package the manifest is named.
    ('stack/cargo-rattle/cargo-rattle', 'if above is not None:\n        die',
     'if False:\n        die',
     'test_first_week', 'test_the_commands_say_where_the_manifest_is_and_make_no_second_one'),
    # --- Outside a package `new` is named.
    ('stack/cargo-rattle/cargo-rattle', 'if args.cmd in ("metadata", "remove", "tree"):\n        die',
     'if False:\n        die',
     'test_first_week', 'test_outside_a_package_new_is_named'),
    # --- A folder that is named is taken.
    ('stack/cargo-rattle/cargo-rattle', 'named = getattr(args, "manifest_path", None) or getattr(args, "folder", None)',
     'named = None',
     'test_first_week', 'test_a_folder_that_is_named_is_taken'),
    # --- A read-only program is called that.
    ('stack/cargo-rattle/cargo-rattle', 'and not os.access(_long(final), os.W_OK):',
     'and False:',
     'test_first_week', 'test_it_is_called_read_only_and_not_running'),
    # --- A version that is missing behind the `@` is called missing.
    ('stack/cargo-rattle/cargo-rattle', 'if at and not wanted:',
     'if False:',
     'test_first_week', 'test_each_slip_names_what_to_type'),
    # --- A `clean` that cannot remove a folder says so.
    ('stack/cargo-rattle/cargo-rattle', '        except OSError as e:  # a folder that is read-only',
     '        except ZeroDivisionError as e:  # a folder that is read-only',
     'test_first_week', 'test_it_says_which_folder_and_what_to_do'),
    # --- what status hashes is opened so that a save by rename is not refused
    ('stack/cargo-rattle/cargo-rattle', 'with open(path, "rb", buffering=0, opener=_sharing_delete) as f:  # `watch` reads', 'with open(path, "rb", buffering=0) as f:  # `watch` reads',
     'test_check_watch', 'test_a_file_that_the_state_of_the_proofs_reads_can_be_renamed_away'),
    # --- tree and vendor read what a member of a workspace fetched
    ('stack/cargo-rattle/cargo-rattle', '[m.folder for m in ws.members])\n              for n in sorted(merged)}', '[])\n              for n in sorted(merged)}',
     'test_tree', 'test_what_a_member_of_a_workspace_fetched_is_read'),
    # --- vendor --offline takes what a member of a workspace fetched
    ('stack/cargo-rattle/cargo-rattle', '_fetched_archive([root] + [m.folder for m in members or ()], name, entry)', '_fetched_archive([root], name, entry)',
     'test_tree', 'test_what_a_member_of_a_workspace_fetched_is_read'),
    # --- doc removes the page of a crate that is gone
    ('stack/cargo-rattle/cargo-rattle', '        _drop_old_pages(out, project)\n', '        pass\n',
     'test_doc_command', ('test_the_page_of_a_crate_that_is_gone_is_removed_and_no_other_file', 'test_a_workspace_keeps_the_pages_of_the_members_that_were_not_asked_for')),
    # --- doc keeps the pages of the other members
    ('stack/cargo-rattle/cargo-rattle', '        crates += listed\n', '        pass\n',
     'test_doc_command', ('test_a_workspace_keeps_the_pages_of_the_members_that_were_not_asked_for', 'test_the_members_share_one_folder_and_one_list_at_the_root')),
    # --- doc removes nothing from a folder that the person named
    ('stack/cargo-rattle/cargo-rattle', 'if not getattr(args, "target_dir", None):  # several projects', 'if True:  # several projects',
     'test_doc_command', 'test_a_folder_that_target_dir_names_keeps_every_page'),
    # --- doc removes no file that it did not write
    ('stack/cargo-rattle/cargo-rattle', 'if _DOC_MARK.encode() in (read_regular(page, MOST_BYTES) or b"")[:200]:', 'if True:',
     'test_doc_command', 'test_the_page_of_a_crate_that_is_gone_is_removed_and_no_other_file'),
    # --- doc removes nothing while a member lists no crates
    ('stack/cargo-rattle/cargo-rattle', '            return  # which pages are that member', '            listed = ()  # which pages are that member',
     'test_doc_command', 'test_a_member_that_does_not_list_its_crates_keeps_every_page'),
    # --- prove names a file of src/bin as not proved
    ('stack/cargo-rattle/cargo-rattle', '    left += [{"kind": "program", "name": rel} for _, rel in _unlisted_programs(project)]\n', '',
     'test_prove', 'test_a_program_of_src_bin_that_no_crate_is_made_of_is_said_not_proved'),
    # --- prove warns of a file of src/bin
    ('stack/cargo-rattle/cargo-rattle', '        job = Prove(args)\n        _warn_unlisted_programs(job.project)\n', '        job = Prove(args)\n',
     'test_prove', 'test_a_program_of_src_bin_that_no_crate_is_made_of_is_said_not_proved'),
    # --- test warns of a file of src/bin
    ('stack/cargo-rattle/cargo-rattle', '    job = Build(args, "test")\n    _warn_unlisted_programs(job.project)\n', '    job = Build(args, "test")\n',
     'test_workspace_commands', 'test_a_program_in_src_bin_is_said_to_be_not_built'),
    # --- the warning of src/bin says how to list a folder
    ('stack/cargo-rattle/cargo-rattle', 'first.parent if first.stem == "main" and first.parent.name != "bin" else first', 'first',
     'test_workspace_commands', 'test_a_folder_of_src_bin_is_named_by_its_folder'),
    # --- what reviews found: a keyword name, a dropped reason, `cfg(test)` on a function
    ('stack/cargo-rattle/cargo-rattle', '            if problem:\n                raise ValueError(problem)\n', '',
     'test_import_bazel', ('test_a_keyword_also_excludes_its_clients_but_not_its_neighbours',
                           'test_a_target_with_a_reserved_crate_name_is_skipped')),
    ('stack/cargo-rattle/cargo-rattle', ' or (name in _KEYWORDS and "`%s` is a keyword of the language" % name)\n', '\n',
     'test_import_bazel', 'test_a_keyword_also_excludes_its_clients_but_not_its_neighbours'),
    ('stack/cargo-rattle/cargo-rattle', 'if "test" in names or in_test or cfg_test:', 'if "test" in names or in_test:',
     'test_status', ('test_a_function_under_a_cfg_test_of_its_own_is_only_for_tests',
                     'test_a_proved_program_has_nothing_unproved_when_a_helper_of_its_tests_has_a_contract',
                     'test_a_trailing_comma_does_not_change_the_cfg_of_a_function')),
    # --- cargo-rattle: `status` spells an `impl` as the compiler does, and leaves a number that it cannot know open
    ('stack/cargo-rattle/cargo-rattle', '        in_comment = ch == "/" or (in_comment and ch != "\\n")', "        in_comment = False and ch",
     'test_status', ("test_a_comment_or_a_character_in_a_header_spells_the_impl_as_the_compiler_does",
                     "test_a_name_that_only_reads_like_the_header_proves_nothing",)),
    ('stack/cargo-rattle/cargo-rattle', "                        head, lambda a, b: text[starts[i + a]:ends[i + b - 1]] if b > a else \"\")\n", "                        head)\n",
     'test_status', ("test_a_comment_or_a_character_in_a_header_spells_the_impl_as_the_compiler_does",
                     "test_a_name_that_only_reads_like_the_header_proves_nothing",)),
    ('stack/cargo-rattle/cargo-rattle', "(not fn.built or not _may_be_named(fn, named))", "(not fn.built or fn.spelling not in named)",
     'test_status', ("test_a_module_under_a_cfg_is_not_called_not_compiled_when_the_proof_has_its_impls_under_other_numbers",)),
    ('stack/cargo-rattle/cargo-rattle', "                number_doubts()\n                return i + 1 if until_brace else i\n", "                return i + 1 if until_brace else i\n",
     'test_status', ("test_the_end_of_an_inner_module_leaves_the_numbers_of_its_impls_open",)),
    ('stack/cargo-rattle/cargo-rattle', "            counts[name] = count\n            return candidate\n", '            counts[name] = count\n            return "%s-2" % name\n',
     'test_status', ("test_the_third_impl_of_one_spelling_has_the_number_3",)),
    # --- cargo-rattle: in `{ 1 < 2 }` in an `impl` header a `<` opens nothing (from #1383)
    ('stack/cargo-rattle/cargo-rattle', '            depth += ((head[k] == "<") - (head[k] == ">")) * (braces == 0)\n', '            depth += (head[k] == "<") - (head[k] == ">")\n',
     'test_status_impl_names', ("test_a_comparison_or_a_shift_in_braces_is_no_bracket",)),
    ('stack/cargo-rattle/cargo-rattle', '        braces += (w == "{") - (w == "}")\n        if braces:\n            continue\n', '        braces += (w == "{") - (w == "}")\n',
     'test_status_impl_names', ("test_a_comparison_or_a_shift_in_braces_is_no_bracket",)),
    # --- import-bazel takes what Bazel builds from this root, and names a link that it does not follow
    ("stack/cargo-rattle/cargo-rattle", "not in ignored)\n", "not in ())\n",
     "test_import_bazel", "test_only_what_bazel_builds_from_this_root_is_imported"),
    ("stack/cargo-rattle/cargo-rattle", '_BAZEL_ROOTS = ("MODULE.bazel", "REPO.bazel", ', '_BAZEL_ROOTS = ("MODULE.bazel", ',
     "test_import_bazel", "test_only_what_bazel_builds_from_this_root_is_imported"),
    ("stack/cargo-rattle/cargo-rattle", '                die("%s is inside the Bazel project at', '                str("%s is inside the Bazel project at',
     "test_import_bazel", "test_only_what_bazel_builds_from_this_root_is_imported"),
    ("stack/cargo-rattle/cargo-rattle", '                say("Skipping", "%s: a link to a folder is not followed"', '                str("%s: a link to a folder is not followed"',
     "test_import_bazel", "test_no_links_out_of_the_project_even_for_a_missing_destination"),
    # --- import-bazel names what it leaves out below another project and below `target`
    ("stack/cargo-rattle/cargo-rattle", '            say("Skipping", "%s: another Bazel project starts here" % here)\n', "",
     "test_import_bazel", "test_program_library_and_proofs_stay_where_they_are"),
    ("stack/cargo-rattle/cargo-rattle", 'os.walk(here / "target", onerror', 'os.walk(here / "target" / "none", onerror',
     "test_import_bazel", "test_a_package_in_a_folder_called_target_is_named"),
    # --- cargo-rattle: a program named `test` is in the way of the folder that the tests build in
    ('stack/cargo-rattle/cargo-rattle', 'return self.out / ("test.d" if ours else "test")', 'return self.out / "test"',
     'test_test_functions', ('test_a_program_named_test_and_its_tests_have_room_for_each_other',
                             'test_adding_or_removing_a_library_keeps_the_program_and_harness_apart')),
    # --- cargo-rattle: `publish` knows Rattle's library without reserved.txt
    ('stack/cargo-rattle/cargo-rattle', '    library = set(_LIBRARY_CRATES) | set(reserved)', '    library = set(reserved)',
     'test_publish', ('test_the_library_is_known_without_reserved_txt_naming_it',
                      'test_a_dep_on_an_optional_library_crate_passes_while_it_is_not_reserved')),
    # --- cargo-rattle: `add` says what it replaces, and adds a package once
    ('stack/cargo-rattle/cargo-rattle', 'if type(old) is dict and old != packages[name]:\n', 'if False:\n',
     'test_add_errors', 'test_an_archive_that_replaces_a_version_says_which'),
    ('stack/cargo-rattle/cargo-rattle', '    if old == new:  # the entry was there', '    if False:  # the entry was there',
     'test_add_errors', 'test_a_package_that_another_one_brought_is_not_added_a_second_time'),
    # --- cargo-rattle: Ctrl+C while the program loads ends it quietly
    ('stack/cargo-rattle/cargo-rattle', '        signal.signal(signal.SIGINT, _quiet_end)\n', '        pass\n',
     'test_starter', 'test_while_the_program_imports_and_reads_its_command_line'),
    ('stack/cargo-rattle/starter.py', '    except KeyboardInterrupt:\n', '    except ZeroDivisionError:\n',
     'test_starter', 'test_while_the_starter_loads_the_program'),
    # --- cargo-rattle: what is kept of a proof is named by the program too, behind a package's starter
    ('stack/cargo-rattle/cargo-rattle', '        files.append(program)\n', '        pass\n',
     'test_starter', ("test_it_changes_with_the_program_behind_the_same_starter", "test_it_is_none_once_the_program_is_gone")),
    ('stack/cargo-rattle/cargo-rattle', 'os.path.basename(program_sum.__code__.co_filename) == program.name or ', '',
     'test_starter', "test_it_is_none_once_the_program_is_gone"),
    ('stack/cargo-rattle/cargo-rattle', '        self.script = program_sum()  #', '        self.script = sha256_file(Path(__file__).resolve())  #',
     'test_prove_kept', ("test_an_entry_of_another_program_is_not_taken", "test_a_program_that_cannot_be_read_takes_and_keeps_nothing")),
    ('stack/cargo-rattle/cargo-rattle', 'if self.script is None and (self.source or self.dest):', 'if False:',
     'test_prove_kept', "test_a_program_that_cannot_be_read_takes_and_keeps_nothing"),
    ('stack/cargo-rattle/cargo-rattle', '"program": program_sum(), "argv": words}', '"argv": words}',
     'test_prove_kept', "test_a_step_cache_of_another_program_is_not_used"),
    ('stack/cargo-rattle/cargo-rattle', 'and data["program"] == program_sum())', ')',
     'test_prove_kept', "test_a_seal_of_the_kit_of_another_program_does_not_count"),
    ('stack/cargo-rattle/cargo-rattle', 'if now is None or record.get("program_sha256") != now:', 'if False:',
     'test_status', "test_a_proof_by_another_program_does_not_count"),
    # --- cargo rattle prove: the line of a long step, on a terminal only
    ('stack/cargo-rattle/cargo-rattle', '        with self.waiting("the " + what):\n', '        with contextlib.nullcontext():\n',
     'test_prove.TheWaitingLine', 'test_a_long_step_is_named_and_its_line_taken_away'),
    ('stack/cargo-rattle/cargo-rattle', 'with self.waiting("the %s and the %s" % (first[2], second[2])):', 'with contextlib.nullcontext():',
     'test_prove.TheWaitingLine', 'test_two_steps_at_once_are_both_named'),
    ('stack/cargo-rattle/cargo-rattle', 'return _waiting(self.json is None and not self.quiet and not self.verbose, what)',
     'return _waiting(True, what)', 'test_prove.TheWaitingLine', 'test_nothing_where_no_one_waits_at_a_terminal'),
    # --- the five example programs: each wrong body still changes its file (with a compiler they are proved too)
    ('rattle/examples/programs/ring/src/main.rt', 'if self.len == 8 {', 'if self.len >= 8 {',
     'test_programs', 'test_each_wrong_body_changes_its_file'),
    # --- cargo rattle on a small machine: the words for lack of memory and for a full disk
    ('stack/cargo-rattle/cargo-rattle', 'lack of memory, " + no_refusal + needs', 'lack of memory, " + no_refusal',
     'test_prove.SmallMachine', 'test_a_step_that_was_killed_says_how_much_memory_a_proof_needs'),
    ('stack/cargo-rattle/cargo-rattle', 'how = "crashed (%s): " % exit_text(status)', 'how = needs + "crashed (%s): " % exit_text(status)',
     'test_prove.SmallMachine', 'test_any_other_end_says_nothing_of_memory'),
    ('stack/cargo-rattle/cargo-rattle', 'said += ". " + _FREE_SPACE_WORDS', 'pass',
     'test_prove.SmallMachine', 'test_a_full_disk_says_what_to_do'),
    ('stack/cargo-rattle/cargo-rattle', 'return any("(os error %d)" % code in said for code in codes)', 'return "(os error" in said',
     'test_prove.SmallMachine', 'test_another_error_of_the_system_says_nothing_of_the_disk'),
    ('stack/cargo-rattle/cargo-rattle', 'print("help: " + _FREE_SPACE_WORDS, file=sys.stderr)', 'pass',
     'test_build', 'test_a_build_on_a_full_disk_says_what_to_do'),
    # --- cargo rattle add and lock, ended in the middle
    ('stack/cargo-rattle/cargo-rattle', '                    _drop_half_writes(place)\n', '                    pass\n',
     'test_lock', 'test_what_an_ended_command_left_beside_a_file_is_removed_by_the_next'),
    ('stack/cargo-rattle/cargo-rattle', '[a-z0-9_]{8}\\.fmt")', '.*")',
     'test_lock', 'test_what_an_ended_command_left_beside_a_file_is_removed_by_the_next'),
    ('stack/cargo-rattle/cargo-rattle', 'with open(temp, "xb") as f:', 'path.write_bytes(data)\n            with open(temp, "xb") as f:',
     'test_lock', 'test_a_new_lock_file_is_there_whole_or_not_at_all'),
    # --- cargo-rattle: no foreign marker for a program that was saved while it was built
    ("stack/cargo-rattle/cargo-rattle", "                if self.unchanged(order):\n                    self.mark_foreign",
     "                if True:\n                    self.mark_foreign", "test_libc_image",
     ("test_no_marker_is_left_by_a_save_that_is_undone", "test_a_source_that_was_put_back_after_a_build_read_another_tries_the_short_way")),
    # --- tests that a macro makes are not counted, and that is said
    ("stack/cargo-rattle/cargo-rattle", "                scan.item_calls += 1\n", "                pass\n",
     "test_prove_json", "test_tests_that_a_macro_makes_are_not_passed_over_in_silence"),
    # --- two test files of one name took the note on tests that did not run with them
    ("stack/cargo-rattle/cargo-rattle", "        files = _integration_list(project.package.folder)  #", "        files = _integration_files(project.package.folder).items()  #",
     "test_prove_json", "test_two_test_files_of_one_name_are_both_counted"),
    # --- replay-prove-kit.py: a kit that vouches for what its compiler did not make, or did not check
    ("stack/cargo-rattle/replay-prove-kit.py", "if before[n] <= ended]", "if True]",
     "test_replay_prove_kit", "test_a_step_begins_only_when_what_it_reads_is_made"),
    ("stack/cargo-rattle/replay-prove-kit.py", "    if re.search(cargo_rattle._COMPILER_NOTE.pattern, said, re.M):", "    if False:",
     "test_replay_prove_kit", "test_a_compiler_that_checks_no_proof_makes_no_kit"),
    ("stack/cargo-rattle/replay-prove-kit.py", "    copy.check_replay()\n", "",
     "test_replay_prove_kit", "test_a_recipe_that_leaves_a_result_out_is_refused_before_the_first_step"),
    ("stack/cargo-rattle/replay-prove-kit.py", " or rel.casefold().startswith(\"source/\" + packer.BIN.split(\"/\")[0]):", ":",
     "test_replay_prove_kit", "test_a_result_among_the_texts_is_refused"),
    ("stack/cargo-rattle/replay-prove-kit.py", "            if hashes(work / path) != was:", "            if False:",
     "test_replay_prove_kit", "test_a_text_or_a_result_that_changes_meanwhile_leaves_no_kit"),
    # --- compare-prove-kits.py: another proof passes for another build
    ("stack/cargo-rattle/compare-prove-kits.py", "    return (h1, b1) == (h2, b2) and ", "    return h1 == h2 and ",
     "test_compare_prove_kits", "test_every_other_difference_is_named"),
    ("stack/cargo-rattle/compare-prove-kits.py", "    if records(a, wrote[0]) != records(b, wrote[1]):", "    if False:",
     "test_compare_prove_kits", "test_every_other_difference_is_named"),
    ("stack/cargo-rattle/compare-prove-kits.py", "json.dumps(value, sort_keys=True) for key, value", "value for key, value",
     "test_compare_prove_kits", "test_another_text_or_recipe_is_named"),
    ("stack/cargo-rattle/compare-prove-kits.py", "        if max(map(len, builds)) > 1:", "        if False:",
     "test_compare_prove_kits", "test_a_kit_of_more_than_one_run_is_no_answer"),
    ("stack/cargo-rattle/compare-prove-kits.py", "        return None if same else ", "        return None if True else ",
     "test_compare_prove_kits", "test_a_folder_that_is_no_whole_kit_is_no_answer"),
    # --- `prove` on Windows is about the program for Linux: a yes that does not say so is taken for the .exe
    ("stack/cargo-rattle/cargo-rattle", '            print("note: %s" % NOT_THE_EXE, file=sys.stderr)\n', '            pass\n',
     "test_prove", "test_the_text_says_which_program_it_is_about"),
    ("stack/cargo-rattle/cargo-rattle", '        line["target"] = PROOF_TARGET', '        pass',
     "test_prove_json", ("test_a_proof_ends_with_one_line_that_says_proved", "test_the_example_of_the_page_is_what_prove_prints_for_its_text")),
    ("stack/cargo-rattle/cargo-rattle", ' if IS_WINDOWS and proved else ""', ' if False else ""',
     "test_status", "test_on_windows_the_end_of_a_build_says_which_program_was_proved"),
    ("stack/cargo-rattle/cargo-rattle", "            count += _for_the_target()\n", "",
     "test_check_watch", "test_each_line_on_a_proof_names_its_target_on_windows"),
    ("stack/cargo-rattle/cargo-rattle", "% (_for_the_target(), seconds), why)]", "% (\"\", seconds), why)]",
     "test_doctor", "test_a_proof_names_its_target_on_windows"),
    # --- `--run-values` on Windows runs the program for Windows, and said of its answer that it is the one of the program that is proved
    ("stack/cargo-rattle/cargo-rattle", '            other = ran["target"] != PROOF_TARGET', '            other = False',
     "test_broken_by", "test_on_windows_a_run_is_said_to_be_of_another_program_than_the_proof"),
    # --- a disk that ignores case opens Geo.rt for `mod geo;`, and the program for Linux has no such module
    ("stack/cargo-rattle/cargo-rattle", "            if asked not in listed:\n", "            if False:\n",
     "test_prove_strays", ("test_a_file_that_the_compiler_finds_by_another_name_is_refused", "test_a_file_that_only_the_tests_ask_for_is_looked_at_too",
                           "test_the_names_are_compared_in_a_target_folder_elsewhere_too")),
    ("stack/cargo-rattle/cargo-rattle", '                if self.takes_other_names():\n                    die("the compiler gave no list', '                if False:\n                    die("the compiler gave no list',
     "test_prove_strays", "test_where_names_can_differ_there_is_no_proof_without_the_list_of_files"),
    ("stack/cargo-rattle/cargo-rattle", " or not all(type(path) is str for path in read)", "",
     "test_prove_strays", "test_where_names_can_differ_there_is_no_proof_without_the_list_of_files"),
    ("stack/cargo-rattle/cargo-rattle", "        if problem := _another_name(crate):\n", "        if False:\n",
     "test_prove_strays", ("test_the_disk_of_the_sources_is_asked_and_not_that_of_the_target_folder", "test_the_disk_that_the_path_begins_on_is_asked_too",
                           "test_on_windows_the_paths_are_looked_at_on_each_disk")),
    # --- `status` found `proofs` by that name once it was `Proofs`, and still counted the proof
    ("stack/cargo-rattle/cargo-rattle", "            if problem := shared[\"name\", b]:\n", "            if False:\n",
     "test_status", "test_a_folder_that_linux_does_not_find_any_more_is_unproved"),
    # --- a `--recheck` with a read-only kit left read-only copies, and each later `prove` failed until a `clean`
    ("stack/cargo-rattle/cargo-rattle", "            shutil.copyfile(os.path.join(base, name), there / name)\n", "            shutil.copyfile(os.path.join(base, name), there / name)\n            shutil.copymode(os.path.join(base, name), there / name)\n",
     "test_prove_recheck", "test_a_copy_of_what_is_read_only_can_be_written_and_removed"),
    # --- without a kit, `prove` on Windows named the package for Linux, whose compiler does not run there
    ("stack/cargo-rattle/cargo-rattle", '            if IS_WINDOWS:\n                die("this compiler package for Windows', '            if False:\n                die("this compiler package for Windows',
     "test_prove", ("test_a_package_without_a_kit_is_refused", "test_the_download_of_the_kit_is_the_one_of_the_compiler_s_version")),
    # --- `clean` on Windows let go of its lock before it had removed the files, and a `prove` that began then lost them
    ("stack/cargo-rattle/cargo-rattle", "os.O_CREAT if IS_WINDOWS and target.is_dir() else 0", "0",
     "test_prove_two_runs", "test_on_windows_a_proof_that_begins_while_clean_works_is_refused"),
    # --- `status` on Windows showed the functions of NAME.windows.rt in place of those that the proof read
    ("stack/cargo-rattle/cargo-rattle", "    scan.windows = windows\n", "    scan.windows = IS_WINDOWS\n",
     "test_status", ("test_status_names_unproved_target_files_even_with_a_fresh_verdict",
                     "test_the_twin_for_windows_is_read_where_the_compiler_takes_it")),
    # --- `prove --fill` that still runs is told of as one that was killed
    ("stack/cargo-rattle/cargo-rattle", "            if _process_runs(pid):\n", "            if False:\n",
     "test_fill", "test_a_run_that_still_goes_is_no_killed_one"),
    # --- `prove --fill` that is stopped: proofs/ back, no trial left running, and what a killed run left is named
    ("stack/cargo-rattle/cargo-rattle", "    with _stop_unwinds():", "    with contextlib.nullcontext():",
     "test_fill", "test_a_signal_in_the_proof_after_the_search_puts_every_byte_back"),
    ("stack/cargo-rattle/cargo-rattle", "preexec=_die_with_parent())  # no trial", "preexec=None)  # no trial",
     "test_fill", "test_a_stopped_search_leaves_no_trial_running"),
    ("stack/cargo-rattle/cargo-rattle", "        _fill_leftovers(job.project.folder)\n", "",
     "test_fill", "test_the_next_run_names_what_a_killed_one_left"),
    # --- proof_controls.py: an answer in the report is used although what it rests on has changed since, or during the run
    ("stack/proof_controls.py", 'if row.get("state") != state:', "if False:",
     "test_proof_controls", "test_an_old_answer_is_used_only_if_nothing_under_it_has_changed"),
    ("stack/proof_controls.py", "            if prover.state(args.look_again) != state:", "            if False:",
     "test_proof_controls", "test_a_crate_that_changes_during_the_run_gets_no_answer"),
    # what the second look may not say: an open change counts as caught, or isn't counted
    ("stack/proof_controls.py", '    return "open", reasons[0]', '    return "forbidden", reasons[0]',
     "test_proof_controls.JudgingGoals", ("test_the_recorded_refusals_of_cargo_rattle", "test_only_values_that_the_kernel_checked_count",
                                          "test_what_a_hand_proof_said_before_it_went_is_heard", "test_only_an_ensures_is_the_contract",
                                          "test_a_function_that_knows_more_than_code_and_contracts_is_open",
                                          "test_a_function_of_which_the_proofs_say_more_than_answers_is_open",
                                          "test_another_error_in_the_same_refusal_leaves_it_open")),
    ("stack/proof_controls.py", 'sum(r["look"] == "open" for r in looked)', 'sum(r["look"] == "forbidden" for r in looked)',
     "test_proof_controls.Judging", "test_the_table_counts_each_verdict"),
    # a goal counts as false although the kernel checked no values, or although it rests on more than the contract
    ("stack/proof_controls.py", 'the goal does not follow\\. ((?:Take `.*?: t|T)he hypotheses hold, and the goal fails\\b.*)")', '.*?(the goal fails\\b.*)")',
     "test_proof_controls.JudgingGoals", "test_only_values_that_the_kernel_checked_count"),
    ("stack/proof_controls.py", "ENSURES.fullmatch(goal) and not", "not",
     "test_proof_controls", ("test_only_an_ensures_is_the_contract", "test_the_recorded_refusals_of_cargo_rattle")),
    ("stack/proof_controls.py", "|smaller|init|preserved|by_hand)(?:-clause-|$)", "|init)(?:-clause-|$)",
     "test_proof_controls", "test_only_an_ensures_is_the_contract"),
    ("stack/proof_controls.py", "(?:ends|effects|always|finite|settled|bounded)(?:-|$)", "(?:ends)(?:-|$)",
     "test_proof_controls", "test_only_an_ensures_is_the_contract"),
    ("stack/proof_controls.py", "all(PLAIN.fullmatch(x.strip()) and", "all(True and",
     "test_proof_controls", ("test_the_recorded_refusals_of_cargo_rattle", "test_a_function_that_knows_more_than_code_and_contracts_is_open")),
    ("stack/proof_controls.py", " and not by_hand(proofs, m.group(1)):", ":",
     "test_proof_controls.JudgingGoals", "test_a_function_of_which_the_proofs_say_more_than_answers_is_open"),
    ("stack/proof_controls.py", 'not (has_operators and " ensures : " in x)', "True",
     "test_proof_controls", "test_no_call_counts_where_a_crate_has_operators_of_its_own"),
    ("stack/proof_controls.py", "judge_goals(step.text, told, before, has_operators)", "judge_goals(step.text, told, {}, has_operators)",
     "test_proof_controls", "test_what_the_proofs_state_by_hand_leaves_it_open"),
    ("stack/proof_controls.py", "if forbidden and all(FUNCTION_GOALS.match(p) for p in parts):", "if forbidden:",
     "test_proof_controls", "test_another_error_in_the_same_refusal_leaves_it_open"),
    ("stack/proof_controls.py", "return word if word and is_one and", "return word if word and",
     "test_proof_controls", "test_only_a_whole_answer_speaks_of_its_goal"),
    # a proof that only holds over a cache, without the check of its types, or that never ended, is an answer
    ("stack/proof_controls.py", 'failed = prover.from_nothing(root, folder / "clean", threads, proofs)', "failed = None",
     "test_proof_controls", "test_only_a_proof_from_nothing_with_every_step_is_allowed"),
    ("stack/proof_controls.py", '("typing", lambda: self.typing(clean, threads))', '("typing", lambda: Step(0, "", 0))',
     "test_proof_controls", ("test_only_a_proof_from_nothing_with_every_step_is_allowed", "test_each_change_that_is_noticed_gets_an_answer")),
    ("stack/proof_controls.py", "10 * self.first, contracts, proofs=proofs)", "10 * self.first, None, proofs=proofs)",
     "test_proof_controls", "test_only_a_proof_from_nothing_with_every_step_is_allowed"),
    ("stack/proof_controls.py", "            if prover.crate.unproved:", "            if False:",
     "test_proof_controls", "test_a_crate_with_an_unproved_module_allows_nothing"),
    ("stack/proof_controls.py", "        if step.status != 1:\n            return answer", "        if False:\n            return answer",
     "test_proof_controls", "test_a_proof_that_stops_says_nothing"),
    # an invariant is taken away with the proofs, or the crate's own proofs are changed and not a copy
    ("stack/proof_controls.py", "if name is None or KEPT.match(name):", "if name is None:",
     "test_proof_controls", "test_an_error_takes_only_from_the_proofs"),
    ("stack/proof_controls.py", "take_away(step.text, own, proofs, prover.crate.name)", "take_away(step.text, own, own, prover.crate.name)",
     "test_proof_controls", ("test_the_contract_decides", "test_what_proves_an_allowed_change_is_kept",
                             "test_only_a_proof_from_nothing_with_every_step_is_allowed", "test_a_proof_that_stops_says_nothing",
                             "test_a_crate_with_an_unproved_module_allows_nothing", "test_contracts_that_the_change_reaches_are_made_again",
                             "test_what_the_proofs_state_by_hand_leaves_it_open",
                             "test_no_call_counts_where_a_crate_has_operators_of_its_own")),
    # what is kept lacks the proofs that show it, and --only counts the changes that were asked for
    ("stack/proof_controls.py", 'if p.suffix in (".rt", ".antt"))', 'if p.suffix == ".rt")',
     "test_proof_controls", "test_what_proves_an_allowed_change_is_kept"),
    ("stack/proof_controls.py", "        for c in changes:\n            number += 1", "        for c in changes:\n            number += c.kind in kinds",
     "test_proof_controls", ("test_one_change_can_be_asked_for", "test_what_proves_an_allowed_change_is_kept")),
    # --- cargo-rattle: `status` calls the functions of a large crate unproved, whose names are in its pieces
    ("stack/cargo-rattle/cargo-rattle", '_named_functions(self.items[c]["pc"].theorem, pieces=True) for c',
     '_named_functions(self.items[c]["pc"].theorem) for c',
     "test_status", ("test_a_name_that_the_proof_takes_from_a_piece_of_a_large_crate_is_proved",
                     "test_split_root_names_reach_the_status_record")),
    # --- cargo-rattle: `status` leaves out a function, or says that one has a contract when it says nothing
    ("stack/cargo-rattle/cargo-rattle", '"asm", "extern", "("):',
     '"extern", "("):', "test_status", "test_an_asm_fn_is_listed_with_its_contract"),
    ("stack/cargo-rattle/cargo-rattle", 'if len(words) > 1 and words[-2]',
     'if False and words[-2]', "test_status", "test_an_asm_fn_is_listed_with_its_contract"),
    ("stack/cargo-rattle/cargo-rattle", 'while j < n and (angles > 0 or', 'while j < n and (False and angles > 0 or',
     "test_status", ("test_braces_in_the_generics_of_an_impl_are_not_its_body",
                     "test_a_comment_or_a_character_in_a_header_spells_the_impl_as_the_compiler_does",
                     "test_a_name_that_only_reads_like_the_header_proves_nothing")),
    ("stack/cargo-rattle/cargo-rattle", 'asm = asm or lexemes[i][0] == "asm"', 'asm = False',
     "test_status", "test_an_asm_fn_is_listed_with_its_contract"),
    ("stack/cargo-rattle/cargo-rattle", 'if kw != "ghost":',
     'if kw != "":', "test_status", "test_a_ghost_parameter_alone_is_no_contract"),
    ("stack/cargo-rattle/cargo-rattle", '        scan.in_bodies += sum(',
     '        scan.in_bodies += 0 * sum(', "test_status", "test_functions_inside_bodies_are_counted_and_said_not_listed"),
    ("stack/cargo-rattle/cargo-rattle", "files[key] = self.unedited.get(str(path)) or _hash_file(path)", "files[key] = _hash_file(path)",
     "test_prove_deps", "test_status_holds_the_files_to_what_they_were_before_a_mod_line_was_taken_out"),
    # --- cargo-rattle: `status` takes a module that a build without tests may have for one of tests, and leaves it out
    ("stack/cargo-rattle/cargo-rattle", '    decides = words[0] == "any"  #', "    decides = False  #", "test_status", ("test_a_file_that_starts_with_cfg_any_test_is_not_only_for_tests",
                                         "test_only_a_module_that_a_build_without_tests_cannot_have_is_for_tests",
                                         "test_a_function_under_a_cfg_test_of_its_own_is_only_for_tests",
                                         "test_a_trailing_comma_does_not_change_the_cfg_of_a_function")),
    # --- cargo-rattle: the list of what is taken on trust and the `cfg`s of the Linux build
    ('stack/cargo-rattle/cargo-rattle', '        if _NOT_BUILT in doubt and not draining:\n', '        if False:\n',
     "test_status", 'test_a_file_that_a_built_mod_reaches_too_is_listed_in_either_order'),
    ('stack/cargo-rattle/cargo-rattle', '    if scan.problems or not all(', '    if False and not all(',
     "test_status", 'test_a_file_that_only_a_left_out_mod_reaches_is_listed_when_something_else_could_reach_it'),
    ('stack/cargo-rattle/cargo-rattle', '    if scan.problems or not all(name in _NO_MODULE_MACROS', '    if scan.problems or not all(True or name in _NO_MODULE_MACROS',
     "test_status", 'test_a_file_that_only_a_left_out_mod_reaches_is_listed_when_something_else_could_reach_it'),
    ('stack/cargo-rattle/cargo-rattle', 'unbuilt.own.get(name, True) and not calls', 'True',
     "test_status", 'test_a_file_that_only_a_left_out_mod_reaches_is_listed_when_something_else_could_reach_it'),
    ('stack/cargo-rattle/cargo-rattle', '        return words[2][1:-1] in table[words[0]]\n', '        return None\n',
     "test_status", ('test_what_a_cfg_leaves_out_of_the_linux_build_is_not_taken_on_trust',
                     'test_an_impl_that_the_build_leaves_out_is_not_compiled_beside_one_of_its_spelling')),
    ('stack/cargo-rattle/cargo-rattle', '                    elif built:\n', '                    else:\n',
     "test_status", 'test_what_a_cfg_leaves_out_of_the_linux_build_is_not_taken_on_trust'),
    # --- a proof file whose name the compiler can't take, and a word for it with a second equals sign
    ("stack/cargo-rattle/cargo-rattle", '    if any("=" in part for part in below):', "    if False:",
     "test_proof_file_names", ("test_the_rule", "test_prove_refuses_it_in_a_library_below_the_program_before_any_step", "test_check_and_watch_refuse_it_and_build_does_not_read_it",
                               "test_status_counts_no_proof_with_such_a_file", "test_pack_and_the_reading_of_an_archive_refuse_it",
                               "test_the_index_has_the_same_rule")),
    ("stack/cargo-rattle/cargo-rattle", '                        refuse_proof_file("the crate `%s`" % crate.name, where)', "                        pass",
     "test_proof_file_names", ("test_prove_refuses_it_in_a_library_below_the_program_before_any_step", "test_a_line_end_in_a_name_is_refused_and_shown_in_quotes")),
    ("stack/cargo-rattle/cargo-rattle", '                        refuse_proof_file("the crate `%s`" % crate.name, rel[1:])', "                        pass",
     "test_proof_file_names", "test_check_and_watch_refuse_it_and_build_does_not_read_it"),
    ("stack/cargo-rattle/cargo-rattle", '            if not rel.startswith("src/") and proof_file_problem(rel):', "            if False:",
     "test_proof_file_names", "test_status_counts_no_proof_with_such_a_file"),
    ("stack/cargo-rattle/cargo-rattle", '        refuse_proof_file("the package", path.relative_to(folder).as_posix())\n', "",
     "test_proof_file_names", "test_pack_and_the_reading_of_an_archive_refuse_it"),
    ("stack/cargo-rattle/cargo-rattle", "        why = proof_file_problem(info.filename[len(top) + 1:])", "        why = None",
     "test_proof_file_names", "test_pack_and_the_reading_of_an_archive_refuse_it"),
    ("stack/cargo-rattle/cargo-rattle", "            text = os.path.relpath(os.path.join(base, path), base).replace(os.sep, \"/\")", "            pass",
     "test_proof_file_names", ("test_a_project_below_a_folder_with_the_sign_is_built_and_proved", "test_the_word_itself")),
    ("stack/cargo-rattle/cargo-rattle", '    signs = "=" if needs is None else "=,"', '    signs = ","',
     "test_proof_file_names", ("test_a_project_below_a_folder_with_the_sign_is_built_and_proved", "test_a_path_that_the_compiler_cannot_take_is_told_before_the_first_step", "test_the_word_itself")),
    ("stack/cargo-rattle/cargo-rattle", "        self.kit.logic_words(False, self.project.folder)  # says so if the kit lies where the compiler can't name it\n", "",
     "test_proof_file_names", "test_a_path_that_the_compiler_cannot_take_is_told_before_the_first_step"),
    # --- the index takes a package with a proof file whose name the compiler can't take
    (".github/scripts/crate_index.py", 'any("=" in part or part[0] in "-@" for part in parts[at + 1:])', "False",
     "test_crate_index", "test_each_hostile_zip_is_refused_with_its_code"),
    # --- a recheck takes a result that the kit brings, or a step that checks less
    ("stack/cargo-rattle/cargo-rattle", "        self.kit.check_replay()\n", "",
     "test_prove_recheck", ("test_a_recipe_that_leaves_a_result_unchecked_is_refused_before_any_step",
                            "test_a_recipe_with_other_options_than_the_rules_give_is_refused_before_any_step")),
    ("stack/cargo-rattle/cargo-rattle", "                    good = made.get(value) == _RECIPE_READS[word]", "                    good = True",
     "test_prove_recheck", "test_a_recipe_that_leaves_a_result_unchecked_is_refused_before_any_step"),
    ("stack/cargo-rattle/cargo-rattle", "                    good = word in _RECIPE_VALUES or word.startswith(\"--max-\")", "                    good = True",
     "test_prove_recheck", "test_a_recipe_that_leaves_a_result_unchecked_is_refused_before_any_step"),
    # --- the modules that a recheck lets a crate leave out of its proof are those of its BUILD.bazel
    ("stack/cargo-rattle/cargo-rattle", '("alloc-unproved", "object-unproved", "vec-unproved")', '("alloc-unproved", "object-unproved", "vec-unproved", "more-unproved")',
     "test_prove_recheck", "test_each_crate_may_leave_out_what_its_build_file_leaves_out"),
    ("stack/cargo-rattle/cargo-rattle", '"ptr-unproved",\n                             "slice-disjoint-unproved"),', '"ptr-unproved"),',
     "test_prove_recheck", "test_each_crate_may_leave_out_what_its_build_file_leaves_out"),
    # --- the lock file of watch: a link is followed
    ("stack/cargo-rattle/cargo-rattle", '    if is_link(path):\n        die("%s is a link, and this command locks', '    if False:\n        die("%s is a link, and this command locks',
     "test_check_watch", "test_a_link_or_a_pipe_in_the_place_of_the_lock_is_told"),
    # --- an archive with a folder that Git takes as a repository, its parts spread over two folders
    ("stack/cargo-rattle/cargo-rattle", 'if "commondir" in here or {"objects", "refs"} <= here:', 'if {"objects", "refs"} <= here:',
     "test_archive_git", "test_a_folder_that_git_takes_as_a_repository_is_refused"),
    (".github/scripts/crate_index.py", 'there(home + "/commondir") or (there(home + "/objects")', '(there(home + "/objects")',
     "test_crate_index", "test_each_hostile_zip_is_refused_with_its_code"),
    # --- the settings of a project name an index on another computer
    ("stack/cargo-rattle/cargo-rattle", 'startswith(("//", "/??/"))', 'startswith("//")',
     "test_network_addresses", ("test_the_second_spelling_of_a_device_path_is_another_computer", "test_a_file_address_is_judged_by_the_path_that_windows_makes_of_it",
                                "test_a_project_cannot_name_an_index_on_another_computer")),
    ("stack/cargo-rattle/cargo-rattle", "                if is_other_computer(index):", "                if False:",
     "test_network_addresses", "test_a_project_cannot_name_an_index_on_another_computer"),
    # --- two default indexes that differ, and a link in the index folder that a project chose
    ('stack/cargo-rattle/cargo-rattle', '    if by_default and config["conflict"] is not None and _takes_from_an_index(args):', '    if False:',
     'test_config', ('test_nothing_is_asked_of_either_index_and_both_are_named', 'test_a_known_index_and_a_project_that_only_names_another_are_two')),
    ('stack/cargo-rattle/cargo-rattle', '            if not _same_index(here, there) and not (name == other and here is None):', '            if name != other:',
     'test_config', ('test_nothing_is_asked_of_either_index_and_both_are_named', 'test_one_index_under_two_names_or_under_one_is_no_conflict')),
    ('stack/cargo-rattle/cargo-rattle', '        if links > 63 or is_other_computer(target) and not own(step):', '        if links > 63:',
     'test_config', 'test_an_index_of_a_project_reads_nothing_through_a_link_to_another_computer'),
    # --- on Windows the links on the way to a path are judged before anything asks what is there
    ('stack/cargo-rattle/cargo-rattle', '                setattr(keeper, name, value)\n\n\ndef refuse_network_paths', '                pass\n\n\ndef refuse_network_paths',
     'test_links_to_shares.EveryLook', 'test_the_functions_of_python_are_put_back'),
    ('stack/cargo-rattle/cargo-rattle', '@judged_looks()\ndef main():', 'def main():',
     'test_links_to_shares.OnThisSystem', 'test_a_build_stops_at_a_link_to_another_computer'),
    # --- the type of a pointer in an `extern` block declares no function, and nothing in a group of it does
    ('stack/cargo-rattle/cargo-rattle', 'and j + 1 < end and lexemes[j + 1][0] != "(":  # with', 'and j + 1 < end:  # with',
     'test_status', 'test_in_an_extern_block_a_macro_may_declare_more_and_a_type_declares_nothing'),
    # --- a record of an index that cannot be read is left out, and said
    ('stack/cargo-rattle/cargo-rattle', 'and vers not in file.yanked and _readable(file, vers)', 'and vers not in file.yanked',
     'test_index_unreadable', ('test_add_takes_the_newest_version_that_it_can_read',
                               'test_update_goes_on_with_every_other_package')),
    ('stack/cargo-rattle/cargo-rattle', '            skipped.append(why)\n', '            raise\n',
     'test_index_unreadable', 'test_search_of_a_site_leaves_out_an_entry_with_a_slash_in_its_name'),
    ('stack/cargo-rattle/cargo-rattle', 'for wait in (0.05, 0.1, 0.2, 0.4, 0.8):\n', 'for wait in ():\n',
     'test_half_written', 'test_a_reader_that_holds_the_file_for_a_moment_is_waited_for'),
    # --- stack/cargo-rattle: `cargo rattle doctor` (the pull request 282, and what was mended on top of it)
    ("stack/cargo-rattle/cargo-rattle", '    if _platform.machine().lower() not in ("x86_64", "amd64"):\n        return "skip", "AVX2", "not an x86 processor", None\n', '',
     'test_doctor_real', 'test_an_arm_processor_is_not_asked'),
    ("stack/cargo-rattle/cargo-rattle", '        if any("avx2" in line.lower().split() for line in cpuinfo.splitlines()\n               if line.lower().startswith("flags")):', '        if "avx2" in cpuinfo.lower():',
     'test_doctor_real', ('test_only_the_flags_line_counts', 'test_a_flag_is_a_whole_word')),
    ("stack/cargo-rattle/cargo-rattle", 'print(json.dumps(_doctor_json(results), indent=2))', 'print(json.dumps(_doctor_json(results), indent=2, ensure_ascii=False))',
     'test_doctor_real', 'test_json_is_valid_on_a_console_that_cannot_show_a_letter'),
    ("stack/cargo-rattle/cargo-rattle", '    except (OSError, RuntimeError) as e:  # the folder was removed', '    except RuntimeError as e:  # the folder was removed',
     'test_doctor_real', ('test_a_folder_that_is_gone', 'test_a_folder_that_cannot_be_read', 'test_the_real_folder_removed_under_it')),
    ("stack/cargo-rattle/cargo-rattle", '    except (OSError, RuntimeError) as e:  # the folder was removed', '    except OSError as e:  # the folder was removed',
     'test_doctor_real', 'test_no_home_folder'),
    ("stack/cargo-rattle/cargo-rattle", '    except (OSError, RuntimeError) as e:\n        return "error", "Toolchain"', '    except RuntimeError as e:\n        return "error", "Toolchain"',
     'test_doctor_real', 'test_the_toolchain_line_when_the_folder_is_gone'),
    ("stack/cargo-rattle/cargo-rattle", '        return ("error", "Proof kit", unprefixed(str(e)),', '        return ("warning", "Proof kit", unprefixed(str(e)),',
     'test_doctor test_doctor_real', ('test_kit_missing', 'test_a_kit_made_for_another_compiler_is_an_error', 'test_a_kit_with_garbage_in_it',
                                      'test_a_windows_package_whose_kit_is_a_link_that_leads_nowhere_is_broken')),
    ("stack/cargo-rattle/cargo-rattle", '    if not (done.stdout + done.stderr).strip():\n        return "error", "Compiler runs", "exit 0, but it printed nothing", again\n', '',
     'test_doctor_real', 'test_a_compiler_that_prints_nothing'),
    ("stack/cargo-rattle/cargo-rattle", '        if remedy and status != "ok":\n            lines.append', '        if remedy and status in ("error", "warning"):\n            lines.append',
     'test_doctor_real', 'test_a_skip_with_a_note_shows_it_as_a_note'),
    ("stack/cargo-rattle/cargo-rattle", '        if remedy and status != "ok":\n            entry["remedy"] = remedy', '        if remedy and status in ("error", "warning"):\n            entry["remedy"] = remedy',
     'test_doctor', 'test_no_remedy_key_for_ok'),
    ("stack/cargo-rattle/cargo-rattle", '_MIN_FREE_MEMORY = 1536 << 20', '_MIN_FREE_MEMORY = 0',
     'test_doctor_real', ('test_less_than_the_smallest_proof_needs', 'test_a_limit_of_the_container_counts')),
    ("stack/cargo-rattle/cargo-rattle", '                    used -= int(stat.get("inactive_file", 0)) + int(stat.get("active_file", 0))\n', '                    pass\n',
     'test_doctor_real', 'test_the_file_cache_of_a_container_is_not_used_memory'),
    ("stack/cargo-rattle/cargo-rattle", '            if limit.isdigit() and int(limit) < total:', '            if False:',
     'test_doctor_real', ('test_a_limit_of_the_container_counts', 'test_the_file_cache_of_a_container_is_not_used_memory')),
    ("stack/cargo-rattle/cargo-rattle", '            if status == 0 and args[0] == "run" and "42" not in out:', '            if False:',
     'test_doctor_real', 'test_a_program_that_prints_garbage_is_no_pass'),
    ("stack/cargo-rattle/cargo-rattle", '        if _windows_without_kit(compiler):\n            return [build,', '        if IS_WINDOWS:\n            return [build,',
     'test_doctor_real', 'test_on_windows_the_proof_is_left_out_only_where_there_is_no_kit'),
    ("stack/cargo-rattle/cargo-rattle", '        fix = (_LOW_MEMORY if status in (-9, 137) or "SIGKILL" in said else\n               "the trial uses the temporary folder, which is full', '        fix = (_LOW_MEMORY if status in (-9, 137) else\n               "the trial uses the temporary folder, which is full',
     'test_doctor_real', 'test_a_killed_proof_is_a_lack_of_memory'),
    ("stack/cargo-rattle/cargo-rattle", '            os.killpg(proc.pid, 9)  # it has a process group of its own (start_new_session)', '            pass',
     'test_doctor_real', 'test_a_compiler_that_hangs_is_stopped_with_what_it_started'),
    ("stack/cargo-rattle/cargo-rattle", '        return "error", "Standard library", "missing: %s" % ", ".join(missing), again', '        return "error", "Standard library", "missing: %s" % ", ".join(missing), None',
     'test_doctor_real', 'test_each_error_and_warning_has_a_remedy'),
    ("stack/cargo-rattle/cargo-rattle", '    working = compiler is not None and all(', '    working = compiler is not None or all(',
     'test_doctor_real', 'test_a_broken_compiler_gets_no_trial'),
    ("stack/cargo-rattle/cargo-rattle", '    if _windows_without_kit(compiler):\n        return ("skip", "Proof kit"', '    if False:\n        return ("skip", "Proof kit"',
     'test_doctor', 'test_a_windows_package_without_a_kit_skips'),
    # --- stack/cargo-rattle: `cargo rattle check` and `cargo rattle watch`
    ('stack/cargo-rattle/cargo-rattle', '        if mode == "check":\n            print(not_checked_note(), file=sys.stderr)\n        sys.exit(FAILED)', '        sys.exit(FAILED)',
     'test_check_watch', 'test_a_failed_check_ends_with_that_line_too_and_exits_101'),
    ('stack/cargo-rattle/cargo-rattle', '"verdict": res.verdict, "proved": False,', '"verdict": res.verdict, "proved": res.ok,',
     'test_check_watch', ('test_json_of_a_good_package_is_only_the_end', 'test_json_has_the_lines_of_a_check_for_each_cycle_and_a_last_line')),
    ('stack/cargo-rattle/cargo-rattle', ' or (x[3] is not None and y[3] is not None and x[3] != y[3])', '',
     'test_check_watch', 'test_a_save_with_the_same_size_in_the_same_second_is_seen'),
    ('stack/cargo-rattle/cargo-rattle', 'moved = result.before is not None and snapshots_differ(now, result.before)', 'moved = False',
     'test_check_watch', ('test_a_save_during_the_check_is_still_checked_again', 'test_a_save_while_the_check_runs_is_checked_at_once_and_only_the_last_state_is_shown',
                          'test_watch_rechecks_a_restored_error')),
    ('stack/cargo-rattle/cargo-rattle', '        if self.proc is not None:\n            _kill_tree(self.proc)\n        if self.thread is not None:', '        if self.thread is not None:',
     'test_check_watch', 'test_a_command_beside_the_watch_is_ended_by_cancel_with_its_children'),
    ('stack/cargo-rattle/cargo-rattle', 'text = p("warn", "proof  NOT PROVED")', 'text = p("warn", "proof  PROVED")',
     'test_check_watch', ('test_a_proof_line_never_calls_a_check_a_proof', 'test_the_first_screen_says_check_and_never_says_proved', 'test_the_proof_line_says_not_proved_for_a_package_that_was_never_proved')),
    ('stack/cargo-rattle/cargo-rattle', 'if contract and self.proved_hashes.get(n, (None,))[0] != h)', 'if self.proved_hashes.get(n, (None,))[0] != h)',
     'test_check_watch', 'test_a_function_that_changed_since_the_proof_is_named_and_one_without_a_contract_is_not'),
    ('stack/cargo-rattle/cargo-rattle', '    for package in project.packages:\n        files.append(Path(package.folder) / MANIFEST)\n    files.append(Path(project.folder) / MANIFEST)\n', '',
     'test_check_watch', ('test_a_broken_manifest_is_shown_and_the_session_goes_on', 'test_a_new_dependency_in_rattle_json_is_checked_and_then_watched')),
    ('stack/cargo-rattle/cargo-rattle', 'self.color = want == "always" or (want == "auto" and self.clear and "NO_COLOR" not in os.environ)', 'self.color = want == "always" or (want == "auto" and "NO_COLOR" not in os.environ)',
     'test_check_watch', ('test_without_a_terminal_there_are_no_colors_and_no_clearing', 'test_a_dumb_terminal_gets_no_escape_sequences_even_if_it_is_a_terminal')),
    ('stack/cargo-rattle/cargo-rattle', '        _lock_now(file)\n    except OSError as e:\n        file.close()', '        pass\n    except OSError as e:\n        file.close()',
     'test_check_watch', ('test_a_second_watch_in_the_same_package_is_refused_and_a_first_that_ended_leaves_no_lock', 'test_a_file_system_without_locks_is_not_said_to_have_another_watch')),
    ('stack/cargo-rattle/cargo-rattle', 'room = max(0, self.height() - 1 - len(head) - len(foot) - 2)', 'room = 10 ** 6',
     'test_check_watch', 'test_the_screen_is_never_higher_than_the_terminal'),
    ('stack/cargo-rattle/cargo-rattle', 'self.out.write("\\x1b[H" + "".join(l + "\\x1b[K\\n" for l in lines) + "\\x1b[J")', 'self.out.write("\\x1b[H\\x1b[2J" + "\\n".join(lines) + "\\n")',
     'test_check_watch', 'test_each_draw_goes_over_the_old_screen_and_never_blanks_it'),
    ('stack/cargo-rattle/cargo-rattle', 'start = max(0, column - room // 2) if column + 4 > room else 0', 'start = 0',
     'test_check_watch', 'test_a_narrow_window_keeps_the_words_and_the_mark_that_points_at_the_error'),
    # --- stack/cargo-rattle: what a newcomer on a bare system is told to do (tried in containers of common distributions)
    ("stack/cargo-rattle/cargo-rattle", '% newer[0] if newer else ""))', '% newer[0] if not newer else ""))',
     'test_python_version test_starter', ('test_python_3_10_is_shown_a_newer_one_that_is_there', 'test_an_old_python_is_told_what_the_program_says')),
    ("stack/cargo-rattle/cargo-rattle", '_ANTT_GLIBC if "GLIBC_" in (done.stderr or "") else', '_ANTT_GLIBC if False else',
     'test_doctor', 'test_an_old_glibc_is_named'),
    ("stack/cargo-rattle/cargo-rattle", 'isinstance(e, FileNotFoundError) and os.path.isfile(str(found))', 'isinstance(e, PermissionError)',
     'test_doctor', 'test_a_missing_loader_is_named'),
    ("stack/cargo-rattle/cargo-rattle", 'if "No space left" in said else', 'if False else',
     'test_doctor_real', 'test_a_full_temporary_folder_is_named'),
    ("stack/cargo-rattle/cargo-rattle", ' Set HOME to a folder that you can write." % e)', '" % e)',
     'test_doctor_real', 'test_no_home_names_what_to_set'),
    # --- stack/cargo-rattle/starter.py: what it keeps of the program counts for these very bytes, made by this Python, and lies beside it
    ("stack/cargo-rattle/starter.py", 'head = MAGIC_NUMBER + (3).to_bytes(4, "little") + source_hash(source)', 'head = MAGIC_NUMBER + (3).to_bytes(4, "little") + len(source).to_bytes(8, "little")',
     'test_starter', ('test_another_program_with_the_old_size_and_time_is_run', 'test_its_bytecode_is_kept_and_used')),
    ("stack/cargo-rattle/starter.py", 'if data.startswith(head):', 'if data[4:16] == head[4:]:',
     'test_starter', 'test_what_another_python_kept_is_not_used'),
    ("stack/cargo-rattle/starter.py", 'except (OSError, ValueError, EOFError, TypeError):', 'except (OSError, ValueError):',
     'test_starter', 'test_a_kept_file_that_was_cut_off_is_made_again'),
    ("stack/cargo-rattle/cargo-rattle", 'bisect, difflib, fnmatch, lzma, random = (_Later(name) for name in ("bisect", "difflib", "fnmatch", "lzma", "random"))', 'import bisect, difflib, fnmatch, lzma, random',
     'test_starter', 'test_a_command_that_needs_no_network_and_no_archive_imports_nothing_for_them'),
    # --- stack/cargo-rattle: `prove` and the seal of its proof kit, the review's decisions
    ("stack/cargo-rattle/cargo-rattle", 'return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_dev)', 'return (st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev)',
     'test_prove_floor', ('test_a_flipped_byte_with_the_old_size_and_time_is_found', 'test_another_compiler_with_the_old_size_and_time_is_found')),
    ("stack/cargo-rattle/cargo-rattle", '        if not self.kit.still_whole():', '        if False:',
     'test_prove_floor', ('test_a_kit_that_changes_while_the_proof_runs_gets_no_yes', 'test_a_proof_that_ends_with_a_changed_kit_leaves_no_program')),
    ("stack/cargo-rattle/cargo-rattle", 'max(st.st_mtime_ns, st.st_ctime_ns) < listed - _KIT_SEAL_AGE_NS', 'True',
     'test_prove_floor', 'test_a_file_of_the_kit_that_was_written_a_moment_ago_keeps_the_kit_from_being_sealed'),
    ("stack/cargo-rattle/cargo-rattle", '        prctl(1, kill, 0, 0, 0)  # PR_SET_PDEATHSIG', '        pass',
     'test_prove_floor', 'test_a_step_does_not_outlive_a_prove_that_is_killed'),
    ("stack/cargo-rattle/cargo-rattle", 'n = max(1, -(-quota // period))', 'n = max(1, quota // period)',
     'test_prove_floor', ('test_a_quota_of_a_cgroup_2_group_is_rounded_up', 'test_a_quota_of_cgroup_1')),
    ("stack/cargo-rattle/cargo-rattle", 'if known_index(name) is not None and path != own and index != known_index(name):', 'if False:',
     'test_known_indexes', 'test_a_project_may_name_a_new_index_but_not_point_a_known_name_elsewhere'),
    ("stack/cargo-rattle/cargo-rattle", 'if source is not None and not _is_on_release_page(source):', 'if False:',
     'test_toolchain', ('test_a_pin_with_a_url_that_is_not_our_release_page_downloads_nothing_and_says_the_command',
                        'test_a_pin_that_leaves_our_release_page_by_dots_downloads_nothing',
                        'test_the_command_that_is_shown_does_not_make_the_toolchain_the_default',
                        'test_a_url_with_a_query_is_quoted_so_that_every_shell_takes_it')),
    ("stack/cargo-rattle/cargo-rattle", 'return url.startswith(RELEASES + "/") and "%" not in path and not {".", ".."} & set(re.split(r"[/?#;]", path))', 'return url.startswith(RELEASES + "/")',
     'test_toolchain', 'test_a_pin_that_leaves_our_release_page_by_dots_downloads_nothing'),
    ("stack/cargo-rattle/cargo-rattle", '            if not self.unchecked and self.has_checks:\n                feats += ["--checks", name]\n', '            if False:\n                feats += ["--checks", name]\n',
     'test_build', 'test_the_steps_of_a_library_check_as_build_does'),
    ("stack/cargo-rattle/cargo-rattle", 'print(UNCHECKED_NOTE if self.unchecked else PLAIN_DIALECT_NOTE, file=sys.stderr)', 'print(PLAIN_DIALECT_NOTE, file=sys.stderr)',
     'test_build', 'test_an_unchecked_build_never_says_that_it_checks'),

    # --- stack/cargo-rattle: the program of a doc test, as rustdoc makes it
    ("stack/cargo-rattle/cargo-rattle", '    if body.rstrip().endswith("(())"):', '    if False:',
     "test_doc_tests", 'test_an_example_that_ends_in_a_unit_result_may_use_the_question_mark'),
    ("stack/cargo-rattle/cargo-rattle", '    if _MAIN.search(code):\n        lines', '    if _MAIN.search(code) and not code.rstrip().endswith("(())"):\n        lines',
     "test_doc_tests", 'test_a_program_with_main_that_ends_in_a_unit_result_is_kept'),
    ("stack/cargo-rattle/cargo-rattle", '    return "".join(l + "\\n" for l in top) + extern + "fn main() {', '    return "".join(l + "\\n" for l in top) + "fn main() {',
     "test_doc_tests", 'test_an_example_that_names_the_library_gets_extern_crate'),
    ("stack/cargo-rattle/cargo-rattle", '        return "".join(lines[:at]) + extern + "".join(lines[at:])', '        return code',
     "test_doc_tests", 'test_an_example_that_names_the_library_gets_extern_crate'),

    # --- stack/cargo-rattle: `cargo rattle try` (what it sets aside, and what it counts)
    ("stack/cargo-rattle/cargo-rattle", 'c if c in "\\r\\n" else " "', '" "',
     "test_try", 'test_blanking_keeps_every_newline_and_the_length'),
    ("stack/cargo-rattle/cargo-rattle", '                return not values[0] if values else True', '                return values[0] if values else True',
     "test_try", ('test_cfg_attr_path_moves_a_module', 'test_cfg_conditions')),
    ("stack/cargo-rattle/cargo-rattle", '            if left_out:\n', '            if False:\n',
     "test_try", 'test_an_item_that_the_parser_refuses_but_cfg_leaves_out_does_not_count'),
    ("stack/cargo-rattle/cargo-rattle", '            if not left_out and what == item.kind:\n', '            if False:\n',
     "test_try", ('test_a_method_of_a_traits_impl_takes_the_impl_along_so_that_no_default_replaces_it',
                  'test_a_destructor_that_is_set_aside_takes_its_type_along')),
    ("stack/cargo-rattle/cargo-rattle", '        elif "default" in self.features and not no_default:', '        elif "default" in self.features:',
     "test_try", ('test_a_manifest_chooses_features_as_cargo_does', 'test_default_features_are_on_unless_refused',
                  'test_features_are_what_the_crates_above_ask_for')),
    ("stack/cargo-rattle/cargo-rattle", '                if name == "cfg" and args is not None and not _try_cfg(args, self.holds):\n                    off = True', '                if False:\n                    off = True',
     "test_try", ('test_a_feature_that_is_asked_for_turns_them_on', 'test_a_feature_that_is_off_leaves_its_functions_out')),
    ("stack/cargo-rattle/cargo-rattle", 'key=lambda c: (-len(c.fns), -c.sites, c.key))', 'key=lambda c: (len(c.fns), -c.sites, c.key))',
     "test_try", 'test_causes_are_grouped_counted_and_the_most_frequent_comes_first'),
    ("stack/cargo-rattle/cargo-rattle", '        if best is not None:\n            lost[fn.key] = best["cause"]', '        if best is not None and False:\n            lost[fn.key] = best["cause"]',
     "test_try", ('test_a_function_that_did_not_build_is_never_offered', 'test_a_function_that_was_set_aside_is_decided_though_the_build_did_not_finish', 'test_a_member_that_went_with_an_item_that_was_set_aside_is_no_cause_of_its_own', 'test_a_name_that_is_not_found_is_named', 'test_a_name_that_went_with_a_part_of_a_use_is_no_cause_of_its_own', 'test_a_type_that_is_set_aside_takes_its_users_with_it_and_they_are_counted_as_following', 'test_causes_are_grouped_counted_and_the_most_frequent_comes_first',
                  'test_a_method_of_a_traits_impl_takes_the_impl_along_so_that_no_default_replaces_it', 'test_an_inherent_method_still_goes_alone')),
    ("stack/cargo-rattle/cargo-rattle", '            if fn.key in lost:\n', '            if fn.key in lost and t.complete:\n',
     "test_try", 'test_a_function_that_was_set_aside_is_decided_though_the_build_did_not_finish'),

    ("stack/cargo-rattle/cargo-rattle", ' and c["what_to_do"] == _TRY_HINTS["other"]:', ':',
     "test_try", 'test_a_wall_with_its_own_sentence_prints_it'),
    ("stack/cargo-rattle/cargo-rattle", '"pinned-method",', '"pinned",',
     "test_try", 'test_each_wall_has_a_sentence_of_its_own'),
    ("stack/cargo-rattle/cargo-rattle", '    return name == "target" and ((parent / "Cargo.toml").is_file() or (parent / name / "CACHEDIR.TAG").is_file())', '    return name == "target"',
     "test_try", 'test_a_module_called_target_is_copied_and_the_folder_where_cargo_builds_is_not'),
    ("stack/cargo-rattle/cargo-rattle", '    _try_modules_with_no_file(run, tgt, ranges)\n', '',
     "test_try", 'test_a_module_with_no_file_is_set_aside_and_the_rest_is_still_tried'),
    ("stack/cargo-rattle/cargo-rattle", '    if len(members) > _TRY_MOST_PACKAGES:', '    if False:',
     "test_try", 'test_a_workspace_with_more_packages_than_are_tried_says_so'),
    ("stack/cargo-rattle/cargo-rattle", '            return Path(os.path.relpath(path, self.env.workspace)).as_posix()', '            return Path(rel).as_posix()',
     "test_try", ('test_the_files_of_a_workspace_are_named_from_its_folder', 'test_a_file_of_a_dependency_beside_the_folder_is_named_from_the_folder')),
    ("stack/cargo-rattle/cargo-rattle", '            status, out, err = run_compiler(command, cwd, left)', '            status, out, err = run_compiler(command, cwd)',
     "test_try", ('test_a_long_step_is_cut_off_at_the_time_limit', 'test_no_compiler_step_may_run_past_the_time_limit')),
    ("stack/cargo-rattle/cargo-rattle", '        if time.monotonic() > env.deadline:  # the step was cut off, or its answer comes too late to act on\n', '        if False:\n',
     "test_try", 'test_a_long_step_is_cut_off_at_the_time_limit'),
    ("stack/cargo-rattle/cargo-rattle", '        return "name:" + name, "name", "the name `%s`, which is not found" % name, _TRY_HINTS["other"], None\n    if re.match', '        return "name:" + name, "name", "a name that is not found", _TRY_HINTS["other"], None\n    if re.match',
     "test_try", 'test_a_name_that_is_not_found_is_named'),
    ("stack/cargo-rattle/cargo-rattle", '            lost = tgt.removed_methods.get(tok) or tgt.removed_impls.get(owner)\n', '            lost = None\n',
     "test_try", 'test_a_member_that_went_with_an_item_that_was_set_aside_is_no_cause_of_its_own'),
    ("stack/cargo-rattle/cargo-rattle", '        if it.kind in ("macro", "macro-call", "other"):  # `krate::name! { .. }` is an "other"\n', '        if False:\n',
     "test_try", 'test_a_member_that_went_with_an_item_that_was_set_aside_is_no_cause_of_its_own'),
    ("stack/cargo-rattle/cargo-rattle", 'or not owner[:1].isupper() or owner in tgt.crate.defined:', 'or True:',
     "test_try", 'test_a_member_that_the_library_lacks_stays_a_cause_even_if_one_of_that_name_was_set_aside'),
    ("stack/cargo-rattle/cargo-rattle", 'for n in [toks[k][0]] + _try_leaves(toks, first - 1, last):', 'for n in [toks[k][0]]:',
     "test_try", 'test_a_name_that_went_with_a_part_of_a_use_is_no_cause_of_its_own'),
    ("stack/cargo-rattle/cargo-rattle", '            if added and err["message"].startswith(_TRY_FOLLOWS):\n', '            if False:\n',
     "test_try", 'test_an_error_that_only_follows_waits_for_the_next_round'),
    ("stack/cargo-rattle/cargo-rattle", 'if tgt.run.edition == "2015" and k is not None', 'if False and k is not None',
     "test_try", 'test_a_path_of_edition_2015_says_to_write_crate'),
    ("stack/cargo-rattle/cargo-rattle", '            path = path[1:]  # `self::std::..`, below an `extern crate std;`\n', '            pass\n',
     "test_try", 'test_a_library_path_below_self_is_named_as_the_library_has_it'),
    ("stack/cargo-rattle/cargo-rattle", 'if len(c.said) == 1 and "`_`" in c.title else c.title', 'if False else c.title',
     "test_try", 'test_a_message_of_one_kind_is_the_title_and_of_two_kinds_leaves_the_names_out'),
    ("stack/cargo-rattle/cargo-rattle", 'if getattr(args, "target_dir", None) else "target/rattle-try"\n', 'if False else "target/rattle-try"\n',
     "test_try", 'test_the_text_names_the_folder_of_the_copy'),
    ("stack/cargo-rattle/cargo-rattle", '                if t["status"] == "did not end":\n', '                if False:\n',
     "test_try", ('test_a_limit_on_the_rounds_leaves_the_rest_undecided_and_says_so', 'test_an_error_that_names_no_place_ends_the_rounds_without_a_claim')),

    # --- stack/cargo-rattle: a shared object with no checks is not taken for one that has them
    ("stack/cargo-rattle/cargo-rattle", 'self.key(order, ["shared", crate.name] + (["unchecked"] if self.unchecked else []))', 'self.key(order, ["shared", crate.name])',
     "test_shared", 'test_unchecked_and_checked_are_two_builds_and_the_note_says_which_one_it_is'),

    # --- stack/cargo-rattle: the numbers that `prove` says under a refused goal (broken by)
    ('stack/cargo-rattle/cargo-rattle', '            left = self.number(left) + right if op == "+" else max(self.number(left) - right, 0)  # ℕ stops at 0', '            left = self.number(left) + right if op == "+" else self.number(left) - right',
     'test_broken_by', 'test_arithmetic_stops_at_zero_and_binds_as_written'),
    ('stack/cargo-rattle/cargo-rattle', '        if goal["name"] != "returns" and not goal["name"].startswith("returns-"):\n            return None\n', '',
     'test_broken_by', ('test_a_clause_that_holds_for_the_run_says_that_the_values_are_no_run_of_the_program', 'test_on_windows_a_run_is_said_to_be_of_another_program_than_the_proof', 'test_a_goal_has_its_values_by_name_and_the_line_that_human_prints', 'test_a_line_stands_under_the_place_of_the_function_and_the_compilers_text_is_kept', 'test_a_loop_goal_is_never_run', 'test_if_a_fits_line_said_counterexample_the_test_for_the_word_would_see_it', 'test_the_values_are_the_users_names_in_the_order_of_the_parameters')),
    ('stack/cargo-rattle/cargo-rattle', '                if clause is None or _bb_holds(clause, env) is not True:\n                    return None', '                if False:\n                    return None',
     'test_broken_by', 'test_nothing_is_run_where_the_requires_is_not_known_to_hold'),
    ('stack/cargo-rattle/cargo-rattle', '            if not low <= number <= high:\n                return None\n', '',
     'test_broken_by', 'test_a_value_out_of_the_range_of_its_type_is_not_run'),
    ('stack/cargo-rattle/cargo-rattle', '        return -int(found.group(1)) - 1\n', '        return -int(found.group(1))\n',
     'test_broken_by', ('test_numbers_that_are_not_whole_numbers_are_dropped_and_signed_ones_are_read', 'test_the_values_of_each_recorded_goal_are_read_in_the_users_names')),
    ('stack/cargo-rattle/cargo-rattle', '        if how.startswith("proofs/") or any(_LIMIT_WORDS.search(n) for n in notes):\n            return None', '        if how.startswith("proofs/"):\n            return None',
     'test_broken_by', 'test_a_goal_that_a_tactic_gave_up_on_says_nothing'),
    ('stack/cargo-rattle/cargo-rattle', '_BB_RUNS_MOST = 4 ', '_BB_RUNS_MOST = 400 ',
     'test_broken_by', 'test_only_a_few_different_calls_are_built'),
    ('stack/cargo-rattle/cargo-rattle', '        if _BBParser(message, env).top() is not False:\n            return None', '        if _BBParser(message, env).top() is not True:\n            return None',
     'test_broken_by', ('test_a_claim_about_a_parameter_that_is_said_with_its_path_is_computed', 'test_a_field_of_a_parameter_called_args_is_not_taken_for_another_parameter', 'test_a_goal_about_a_parameter_behind_a_reference_is_computed', 'test_a_goal_has_its_values_by_name_and_the_line_that_human_prints', 'test_a_name_that_a_macro_gives_is_kept_with_its_mark', 'test_the_values_are_the_users_names_in_the_order_of_the_parameters')),
    ('stack/cargo-rattle/cargo-rattle', '            where = a + 1\n            if _BLOCK_PLACE.match', '            where = a + 1\n            if False and _BLOCK_PLACE.match',
     'test_broken_by', 'test_a_line_stands_under_the_place_of_the_function_and_the_compilers_text_is_kept'),
    ('stack/cargo-rattle/cargo-rattle', '        if entry["caveat"]:\n            text += " (%s)" % entry["caveat"]', '        if False:\n            pass',
     'test_broken_by', 'test_what_the_tactic_left_out_is_said_in_the_line'),
    ('stack/cargo-rattle/cargo-rattle', '            elif ran["holds"] is True:', '            elif ran["holds"] is None:',
     'test_broken_by', ('test_a_clause_that_cannot_be_computed_is_not_called_false', 'test_a_clause_that_holds_for_the_run_says_that_the_values_are_no_run_of_the_program', 'test_on_windows_a_run_is_said_to_be_of_another_program_than_the_proof', 'test_if_a_clause_always_held_a_wrong_run_would_be_called_right')),
    ('stack/cargo-rattle/cargo-rattle', '    if len(parts) == 2 and parts[0].startswith("loop-") and not parts[1].endswith("-initial"):', '    if len(parts) == 2 and parts[0].startswith("loop-"):',
     'test_broken_by', 'test_names_that_have_no_name_of_the_users_are_dropped'),
    ('stack/cargo-rattle/cargo-rattle', '    checked = next(filter(None, (_bb_checked(note, groups) for note in notes)), None)', '    checked = None',
     'test_broken_by', ('test_a_claim_about_a_parameter_that_is_said_with_its_path_is_computed', 'test_a_field_of_a_parameter_called_args_is_not_taken_for_another_parameter', 'test_the_compilers_own_line_is_read_for_lists_options_floats_and_structs', 'test_the_group_of_a_value_goes_by_the_tactics_own_term', 'test_the_values_that_the_compiler_says_are_taken_as_they_are')),
    ('stack/cargo-rattle/cargo-rattle', '    return parts + [text[start:].strip()] if depth == 0 else []', '    return parts + [text[start:].strip()]',
     'test_broken_by', 'test_the_values_that_the_compiler_says_are_taken_as_they_are'),
    ('stack/cargo-rattle/cargo-rattle', '        known = groups.get(_BB_PART.sub("", name))\n', '        known = None\n',
     'test_broken_by', 'test_the_group_of_a_value_goes_by_the_tactics_own_term'),
    ('stack/cargo-rattle/cargo-rattle', '        for name in {rest, path}:\n', '        for name in {rest}:\n',
     'test_broken_by', 'test_the_group_of_a_value_goes_by_the_tactics_own_term'),
    ('stack/cargo-rattle/cargo-rattle', '                path = name\n', '                pass\n',
     'test_broken_by', 'test_a_claim_about_a_parameter_that_is_said_with_its_path_is_computed'),
    ('stack/cargo-rattle/cargo-rattle', '        if any(g == "arg" and "!" in n for _, n, g, _ in values):\n            return None', '        if False:\n            return None',
     'test_broken_by', 'test_nothing_is_run_on_the_value_of_a_parameter_that_a_macro_names'),
    ('stack/cargo-rattle/cargo-rattle', ' and path not in terms and name in terms:', ':',
     'test_broken_by', 'test_a_field_of_a_parameter_called_args_is_not_taken_for_another_parameter'),
    # the `summary:` lines above a refusal
    ('stack/cargo-rattle/cargo-rattle', '-requires(?:-clause-.+)?$", "that the `requires`', '-required(?:-clause-.+)?$", "that the `requires`',
     'test_refusal_summary', ('test_a_function_with_the_name_of_a_built_in_goal', 'test_each_kind_of_goal',
                              'test_a_call_inside_a_macro_is_named_without_the_macro')),
    # `publish` names everything that is missing at once
    ('stack/cargo-rattle/cargo-rattle', 'if identity(args.owner) is None and _NAME_OK.fullmatch(name):', 'if False:',
     'test_publish', 'test_everything_that_is_missing_is_named_at_once'),
    ('stack/cargo-rattle/cargo-rattle', 'new = read_package(IndexSource(args.index), name) is None', 'new = True',
     'test_publish', 'test_no_owner_is_asked_for_a_name_that_is_in_the_index'),
    ('stack/cargo-rattle/cargo-rattle', '    args.words = argv  #', '    args.words = ["publish"]  #',
     'test_publish', 'test_everything_that_is_missing_is_named_at_once'),
    # a crate name that cannot work, in a Rattle.json that a person wrote
    ('stack/cargo-rattle/cargo-rattle', 'if dep in _KEYWORDS:  # alone', 'if False:  # alone',
     'test_crate_names', 'test_a_keyword_library_that_a_crate_needs'),
    ('stack/cargo-rattle/cargo-rattle', 'if package is project.package and name in _DOC_LIBRARIES:', 'if False:',
     'test_crate_names', 'test_a_crate_with_a_name_of_the_library'),
    ('stack/cargo-rattle/cargo-rattle', '    _refuse_untestable(target.crate.name)\n', '',
     'test_crate_names', 'test_no_tests_for_a_program_whose_name_the_harness_cannot_say'),
    ('stack/cargo-rattle/cargo-rattle', 'and name not in _TESTABLE_KEYWORDS', '',
     'test_crate_names', 'test_the_contract_words_can_be_tested'),
    ('stack/cargo-rattle/cargo-rattle', '(r"(?:\\w+!)?(.+?)', '(r"(.+?)',
     'test_refusal_summary', 'test_a_call_inside_a_macro_is_named_without_the_macro'),
    ('stack/cargo-rattle/cargo-rattle', 'parts.append((label if parts else "") + part)', 'parts.append(label + part)',
     'test_broken_by', 'test_the_line_says_then_only_after_something'),
    ('stack/cargo-rattle/cargo-rattle', '-requires(?:-clause-.+)?$",', '-requires$",',
     'test_refusal_summary', 'test_a_function_with_the_name_of_a_built_in_goal'),
    ('stack/cargo-rattle/cargo-rattle', '(r"assert(?:_\\w+)?!.*-allowed$"', '(r"assert.*-allowed$"',
     'test_refusal_summary', 'test_a_function_with_the_name_of_a_built_in_goal'),
    ('stack/cargo-rattle/cargo-rattle', '    block = errors[0]  #', '    block = errors[-1]  #',
     'test_refusal_summary', 'test_only_the_first_error_is_summed_up'),
    ('stack/cargo-rattle/cargo-rattle', '    if not answered and given:\n', '    if given:\n',
     'test_refusal_summary', 'test_a_weak_invariant_is_not_called_a_missing_one'),
    ('stack/cargo-rattle/cargo-rattle', '" ".join(statement))', 'line)',
     'test_refusal_summary', 'test_a_type_of_your_own_that_nothing_drops'),
    ('stack/cargo-rattle/cargo-rattle', 'and "sync" in line and', 'and',
     'test_refusal_summary', 'test_a_name_that_only_the_rust_dialect_has'),
    # what the first apps built on 0.1 met: a program's file has the package's name, a Rust crate called from a
    # `.rt` file, the lock's `PoisonError`, and the edition note once
    ('stack/cargo-rattle/cargo-rattle', '    return crate.program_of or crate.name\n', '    return crate.name\n',
     'test_library_and_program', ('test_check_and_build_make_both_and_the_program_is_named_after_its_package',
                                  'test_run_starts_the_program_and_lib_has_none_to_run')),
    ('stack/cargo-rattle/cargo-rattle', 'if called and called.group(1) not in ("std", "core", "alloc") and', 'if called and',
     'test_refusal_summary', 'test_a_rust_crate_used_from_a_rattle_file'),
    ('stack/cargo-rattle/cargo-rattle', 'PoisonError` is in scope" and place[0].endswith(".rt"):', 'PoisonError` is in scope":',
     'test_refusal_summary', 'test_a_rust_crate_used_from_a_rattle_file'),
    ('stack/cargo-rattle/cargo-rattle', 'if self.edition_notes > 1:\n', 'if self.edition_notes > 10:\n',
     'test_newcomer_messages.EditionOnce', 'test_the_note_is_not_said_once_for_every_crate'),
    # what somebody from Rust writes first: the `help:` lines with the text to write
    ('stack/cargo-rattle/cargo-rattle', 'if not re.search(r"\\bDrop\\b", found.group(1)) and', 'if',
     'test_refusal_summary', 'test_a_boxed_error_as_main_returns_it'),
    ('stack/cargo-rattle/cargo-rattle', 'elif message == "an associated type here isn\'t the type that is needed" and "?" in line:', 'elif message == "an associated type here isn\'t the type that is needed":',
     'test_refusal_summary', 'test_a_boxed_error_as_main_returns_it'),
    ('stack/cargo-rattle/cargo-rattle', 'if any(re.search(r"\\bDrop\\b", d) for d in derives)', 'if False',
     'test_refusal_summary', 'test_a_type_of_your_own_that_nothing_drops'),
    ('stack/cargo-rattle/cargo-rattle', 'if _NO_UNWRAP.match(message) and not guard and', 'if _NO_UNWRAP.match(message) and',
     'test_refusal_summary', 'test_an_unwrap_that_has_nothing_to_unwrap'),
    ('stack/cargo-rattle/cargo-rattle', '        for line in helps:\n            print(visible(line), file=sys.stderr)\n', '',
     'test_refusal_summary', ('test_check_says_it_below_the_compilers_words', 'test_check_and_build_name_the_way_out')),
    ('stack/cargo-rattle/cargo-rattle', '    job.summaries = True\n', '    job.summaries = False\n',
     'test_refusal_summary', ('test_check_and_build_say_it_above_the_compilers_text', 'test_check_says_it_below_the_compilers_words',
                              'test_check_and_build_name_the_way_out')),
    ('stack/cargo-rattle/cargo-rattle', '                if self.json is None:\n                    sys.stdout.flush()\n', '                if True:\n                    sys.stdout.flush()\n',
     'test_refusal_summary', 'test_json_has_none'),
    ('stack/cargo-rattle/cargo-rattle',
     'or "elements" in proofs_text',
     'or "elements" == proofs_text',
     'test_refusal_summary', 'test_get_or_in_specs_with_no_elements'),
    # --- `--fill`: the copy of a trial has to find a dependency by a `path` that leads out of the package
    ('stack/cargo-rattle/fill.py', '        options = point_out(self.package, folder / "p", self.options)\n',
     '        options = self.options\n',
     'test_fill', 'test_a_dependency_by_a_path_that_leads_out_is_found_from_the_copy'),
    ('stack/cargo-rattle/fill.py',
     '(iter|bytes|as_bytes)',
     '(iter|bytes)',
     'test_fill', 'test_a_loop_over_the_bytes_of_a_string'),
    ('stack/cargo-rattle/cargo-rattle',
     '_NEGATIVE.match(said) and place',
     'False and place',
     'test_refusal_summary', 'test_a_negative_number_in_a_clause'),
    ('stack/cargo-rattle/cargo-rattle',
     'used = _IMPORT_STATEMENT.sub("", specs_text)',
     'used = specs_text',
     'test_refusal_summary', 'test_get_or_in_an_import_block_only'),
    ('stack/cargo-rattle/cargo-rattle',
     'not any(_NO_INVARIANT in line for line in block["body"])',
     'False',
     'test_refusal_summary', 'test_a_loop_with_no_invariant'),
    ('stack/cargo-rattle/cargo-rattle',
     'if method == "chunks_exact":',
     'if False:',
     'test_refusal_summary', 'test_the_length_of_a_piece'),
    ('stack/cargo-rattle/cargo-rattle',
     'if rest in asked:',
     'if True:',
     'test_refusal_summary', 'test_pieces_taken_off_with_split_at'),
    ('stack/cargo-rattle/cargo-rattle',
     '% (i, seq, i) if finite else "")',
     '% (i, seq, i))',
     'test_refusal_summary', ('test_what_the_default_tactic_does_not_follow', 'test_one_text_to_paste_for_each_loop')),
    ('stack/cargo-rattle/cargo-rattle',
     'and any("is-finite : " in line for line in block["body"])',
     'and True',
     'test_refusal_summary', 'test_where_the_compiler_asks_for_an_end'),
    ('stack/cargo-rattle/cargo-rattle',
     'if method == "chunks" and re.search',
     'if False and re.search',
     'test_refusal_summary', 'test_a_piece_of_chunks_may_be_short'),
    ('stack/cargo-rattle/cargo-rattle',
     'and int(lengths[0]) % size == 0',
     'and True',
     'test_refusal_summary', 'test_a_piece_of_chunks_may_be_short'),
    ('stack/cargo-rattle/cargo-rattle',
     '(length now.%s-iterator.left \\u2261 length now.%s-iterator.right);',
     '(length now.%s-iterator.left \\u2261 length now.%s-iterator.left);',
     'test_refusal_summary', 'test_two_lists_walked_with_zip'),
    ('stack/cargo-rattle/cargo-rattle',
     '(?:\\.iter\\(\\)(?:\\.rev\\(\\))?)?$',
     '(?:\\.iter\\(\\))?$',
     'test_refusal_summary', 'test_a_search_from_the_end'),
    ('stack/cargo-rattle/cargo-rattle',
     'if (not known(i) and lent(seq) and',
     'if (not known(i) and',
     'test_refusal_summary', 'test_a_search_from_the_end'),
    ('stack/cargo-rattle/cargo-rattle',
     'and int(cut.group(2)) <= size and',
     'and',
     'test_refusal_summary', 'test_pieces_taken_off_with_split_at'),
    ('stack/cargo-rattle/cargo-rattle',
     'if numbered and open_:',
     'if False:',
     'test_refusal_summary', 'test_what_the_default_tactic_does_not_follow'),
    ('stack/cargo-rattle/cargo-rattle',
     'out += [x for x in _iterator_hint(',
     'out += [x for x in [] and _iterator_hint(',
     'test_refusal_summary', ('test_two_lists_walked_with_zip', 'test_pieces_taken_off_with_split_at',
                              'test_a_search_from_the_end', 'test_what_the_default_tactic_does_not_follow',
                              'test_one_text_to_paste_for_each_loop')),
    # one record for each loop: the source for a counting loop must not speak where the iterator's does
    ('stack/cargo-rattle/cargo-rattle',
     r'''_PLACES_OF = r"(\w+)\s+in\s+0\s*\.\.\s*(\w+)\.len\(\)$"''',
     r'''_PLACES_OF = r"(\w+)\s+in\s+\(?\s*0\s*\.\.\s*(\w+)\.len\(\)(?:\)\.rev\(\))?$"''',
     'test_refusal_summary', 'test_one_text_to_paste_for_each_loop'),
    # the answers for a step of an iterator
    ('stack/cargo-rattle/cargo-rattle',
     '("any", "any_passes",',
     '("any", "all_pass",',
     'test_refusal_summary', ('test_a_claim_on_a_list_that_is_written_out', 'test_any', 'test_the_items_of_a_vec')),
    ('stack/cargo-rattle/cargo-rattle',
     '("all", "all_pass",',
     '("all", "any_passes",',
     'test_refusal_summary', 'test_all'),
    ('stack/cargo-rattle/cargo-rattle',
     '("position", "places",',
     '("position", "finds",',
     'test_refusal_summary', 'test_position_with_a_captured_value'),
    ('stack/cargo-rattle/cargo-rattle',
     '("find", "finds", None),',
     '("find", "places", None),',
     'test_refusal_summary', 'test_find'),
    ('stack/cargo-rattle/cargo-rattle',
     'projection = ".0"',
     'projection = ".1"',
     'test_refusal_summary', 'test_count'),
    ('stack/cargo-rattle/cargo-rattle',
     'call = "grind only (%s, known.deref.ensures.value)" % call',
     'pass',
     'test_refusal_summary', 'test_the_items_of_a_vec'),
    ('stack/cargo-rattle/cargo-rattle',
     '!= claim.endswith("true"):',
     'is None:',
     'test_refusal_summary', 'test_a_claim_on_a_list_that_is_written_out'),
    ('stack/cargo-rattle/cargo-rattle',
     'if not asked or asked[0] != body:\n            return None\n    elif',
     'if not asked:\n            return None\n    elif',
     'test_refusal_summary', 'test_no_line_where_the_claim_is_about_another_test'),
    ('stack/cargo-rattle/cargo-rattle',
     'top = [] if header else [',
     'top = [] if False else [',
     'test_refusal_summary', 'test_the_lines_at_the_top_are_said_once'),
    ('stack/cargo-rattle/cargo-rattle',
     ' and re.search(r"\\.\\s*sort(_\\w+)?\\s*\\(", source_text)',
     '',
     'test_refusal_summary', 'test_perm_the_other_way_round'),
    ('stack/cargo-rattle/cargo-rattle',
     'found.group(1) in types_ and',
     '',
     'test_refusal_summary', 'test_a_type_of_the_program_that_the_invariant_names'),
    ('stack/cargo-rattle/cargo-rattle',
     'or not re.search(r"=\\s*0\\s*;$", starts[0])',
     '',
     'test_refusal_summary', 'test_no_clause_where_it_would_not_hold'),
    ('stack/cargo-rattle/cargo-rattle',
     'or [re.sub(r"\\s", "", x) for x in moves] != ["%s+=1;" % i] ',
     '',
     'test_refusal_summary', 'test_no_clause_where_it_would_not_hold'),
    ('stack/cargo-rattle/cargo-rattle',
     'if not re.search(r"\\bloop-%s\\b" % x[0], proofs_text)',
     '',
     'test_refusal_summary', 'test_two_lists_compared_from_the_start'),
    ('stack/cargo-rattle/cargo-rattle',
     'if not goals or "Lemmas.Loops" in proofs_text:',
     'if not goals:',
     'test_refusal_summary', 'test_a_rule_set_for_the_shape'),
    ('stack/cargo-rattle/cargo-rattle',
     '    return (len(re.findall(changed, body)) == 1 and',
     '    return (bool(changed) and',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     '            and not re.search(r"\\bcontinue\\b", body))\n\n\ndef _counting_loop',
     '            )\n\n\ndef _counting_loop',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if positive and _steps(',
     '        if _steps(',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if (len(starts) != 1 or len(re.findall(r"\\b%s\\b" % low, before)) != 1\n',
     '        if (not starts\n',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if re.search(r"\\.(now|old|new)\\b|\\bspecs\\.|\\bat\\s|get_elem|[/%]", rest):\n',
     '        if False:\n',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     '    return all(x == counter for x in grown)',
     '    return True',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if (step.group(2) != i or ',
     '    if (',
     'test_refusal_summary', 'test_none_where_more_is_needed_or_the_shape_is_not_there'),
    ('stack/cargo-rattle/cargo-rattle',
     'terms.append("length now.%s - now.%s" % (high, low) if of else',
     'terms.append("length now.%s.now - now.%s" % (high, low) if of else',
     'test_refusal_summary', 'test_the_numbers_that_fall'),
    ('stack/cargo-rattle/cargo-rattle',
     '    out = ["`from Prim.Native.Nat use %s`" % ", ".join(signs)] if signs else []',
     '    out = []',
     'test_refusal_summary', 'test_what_a_count_of_pushes_imports'),
    ('stack/cargo-rattle/cargo-rattle',
     '                written = _no_measure(name, written)\n',
     '                pass\n',
     'test_refusal_summary', 'test_no_measure_where_the_compiler_asks_for_none'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if not loop or len(said) != 1 or before.strip() or not _only_loop(header, body, before, whole):\n',
     '    if not loop or len(said) != 1:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if rest or not writes or words - plain - {x,',
     '    if not writes or words - plain - {x,',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if not base or int(base.group(1)) != start or not case:\n',
     '    if not base or not case:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if total >= 1 << int(wide.group(1)):\n            return None\n',
     '',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if not start or not bare.endswith("}" + x):\n',
     '    if not start:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '        else:\n            return None\n    if not divides and not positive:\n',
     '        else:\n            pass\n    if not divides and not positive:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if (early.group(1) != item or not _borrowed_slice(signature, seq) or not _returns(whole, other)\n',
     '    if (not _borrowed_slice(signature, seq) or not _returns(whole, other)\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if fresh != [_FILL_LINES[0]]:\n        return []\n    lib = (top',
     '    lib = (top',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if binders[0] != (miss.group(3), "\\u2115") or len(binders) > 2:\n',
     '    if len(binders) > 2:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if not made or not _returns(whole, "true"):\n',
     '    if not made:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if not re.search(r"\\b%s\\s*:\\s*&\\s*(?:\'\\w+\\s+)?str\\b" % word, signature):\n',
     '        if False:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '        signature) if (value == "true") == (sign == "≡")}\n',
     '        signature)}\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '            or not re.search(r"\\bat\\s+%s\\.now\\s+\\w+\\s*\\u2262\\s*Some\\s+%s\\b" % (seq, wanted), signature)):\n',
     '            or False):\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '            or not re.search(r"\\bif\\s+%s\\.len\\(\\)\\s*!=\\s*%s\\.len\\(\\)\\s*\\{\\s*return\\s+false\\s*;" % (left, right), before)\n',
     '',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if said not in flat:\n',
     '    if False:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if (not _new_list(before, out) or not _returns(whole, out) or _rebound(before + body, n)\n            or not re.search(r"\\b%s\\s*:\\s*(?:u\\d+|usize)\\b" % n, signature)\n',
     '    if (_rebound(before + body, n)\n            or not re.search(r"\\b%s\\s*:\\s*(?:u\\d+|usize)\\b" % n, signature)\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '            or not re.search(r"\\bresult\\s*\\u2261\\s*replicate\\s+%s\\s+%s\\s*\\}" % (times, value), signature)):\n',
     '            or False):\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '            or not re.search(r"\\bresult\\s*\\u2261\\s*reverse\\s+%s\\.now\\s*\\}" % seq, signature)):\n',
     '            or False):\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     'or not (_returns(whole, out) or _returns(whole, "Some(%s)" % out))',
     '',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if re.search(r"\\b%s\\b" % out, body.split("{")[0] if push.group(1) else ""):\n',
     '    if False:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if (not _zeroed(before, total) or ',
     '    if (',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if (not _zeroed(before, n) or ',
     '    if (',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if not re.search(r"\\bfrom\\s+%s\\s+use\\b[^;}]*\\bsum\\b" % re.escape(_TOTALS), source_text):\n',
     '        if False:\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     '        if fresh == [_FILL_LINES[0]]:\n',
     '        if True:\n',
     'test_refusal_summary', 'test_own_proofs_are_not_written_over'),
    ('stack/cargo-rattle/cargo-rattle',
     '    record = (["abbrev',
     '    fields = fields[:1]\n    record = (["abbrev',
     'test_refusal_summary', ('test_a_square_root_with_its_measure', 'test_euclid', 'test_searches')),
    ('stack/cargo-rattle/cargo-rattle',
     'r, n = root.group(1), root.group(2) or root.group(3)',
     'r, n = root.group(1), root.group(2)',
     'test_refusal_summary', 'test_a_square_root_written_as_a_product'),
    ('stack/cargo-rattle/cargo-rattle',
     ' or step.start() < compare.start()',
     '',
     'test_refusal_summary', 'test_no_clause_where_it_would_not_hold'),
    ('stack/cargo-rattle/cargo-rattle',
     '_only_swaps(body, swapped.group(1))',
     'True',
     'test_refusal_summary', 'test_no_perm_where_elements_change'),
    ('stack/cargo-rattle/cargo-rattle',
     'if len(starts) != 1 or starts[0].start() > loops.start() or',
     'if not starts or',
     'test_refusal_summary', 'test_a_length_that_counts_the_steps'),
    ('stack/cargo-rattle/cargo-rattle',
     'if moves != pushes or ',
     'if ',
     'test_refusal_summary', 'test_a_length_that_counts_the_steps'),
    ('stack/cargo-rattle/cargo-rattle',
     '            or _rebound(body, bound)):',
     '            ):',
     'test_refusal_summary', 'test_a_length_that_counts_the_steps'),
    ('stack/cargo-rattle/cargo-rattle',
     'if re.search(r"\\b(continue|break)\\b", body):',
     'if False:',
     'test_refusal_summary', 'test_two_ends'),
    ('stack/cargo-rattle/cargo-rattle',
     'if (compare and compare.start() < step.start() and',
     'if (compare and',
     'test_refusal_summary', 'test_no_pairs_where_the_step_comes_first'),
    ('stack/cargo-rattle/cargo-rattle',
     'if not calls or re.search(r"\\bself\\b", re.sub(r"\\bself\\.\\w+\\s*\\(", "(", used)):',
     'if not calls:',
     'test_refusal_summary', 'test_what_the_calls_keep'),
    ('stack/cargo-rattle/cargo-rattle',
     'if clause.replace("self.old", "self.new") not in kept:',
     'if False:',
     'test_refusal_summary', 'test_what_the_calls_keep'),
    ('stack/cargo-rattle/cargo-rattle',
     'or len(re.findall(r"\\b%s\\b" % seen, before)) != 1 ',
     '',
     'test_refusal_summary', 'test_a_set_of_what_was_walked'),
    ('stack/cargo-rattle/cargo-rattle',
     'bool(re.search(r"\\bPerm\\b|Sorted", said))',
     'True',
     'test_refusal_summary', 'test_no_order_is_asked_where_the_contract_has_none'),
    ('stack/cargo-rattle/cargo-rattle',
     ' and re.search(r"\\.sort(_unstable)?\\s*\\(\\s*\\)", parts[2])\n               ',
     '\n               ',
     'test_refusal_summary', 'test_a_search_after_a_sort'),
    ('stack/cargo-rattle/cargo-rattle',
     'if (swapped.group(2) != i or ',
     'if (',
     'test_refusal_summary', 'test_two_ends_swapped_inwards'),
    ('stack/cargo-rattle/cargo-rattle',
     'or len(re.findall(r"\\b%s\\b" % total, before)) != 1 or ',
     'or ',
     'test_refusal_summary', 'test_a_sum_of_bounded_elements'),
    ('stack/cargo-rattle/cargo-rattle',
     'if (not re.search(r"\\blet\\s+mut\\s+%s(?:\\s*:\\s*u\\d+)?\\s*=\\s*0\\s*;" % count, before)\n            or ',
     'if (',
     'test_refusal_summary', 'test_bits_counted_while_halving'),
    ('stack/cargo-rattle/cargo-rattle',
     'words = [str(a) for a in argv]  # with `--then-typing`: a library is refused without it',
     'words = [str(a) for a in argv if str(a) != "--then-typing"]',
     'test_refusal_summary', ('test_the_goal_that_is_now_false', 'test_a_goal_that_may_still_hold',
                              'test_a_step_that_was_refused_says_nothing_of_the_goal', 'test_the_answer_can_go')),
    ('stack/cargo-rattle/cargo-rattle',
     'elif text.startswith(("   ", "  | ", "  }")) and last_fact is not None:',
     'elif text.startswith("   ") and last_fact is not None:',
     'test_refusal_summary', 'test_the_goal_that_is_now_false'),
    ('stack/cargo-rattle/cargo-rattle',
     'looked = status == 0 or (bool(open_) and all(_GOALS_HEAD.match(b["message"]) for b in found))',
     'looked = True',
     'test_refusal_summary', ('test_a_step_that_was_refused_says_nothing_of_the_goal',
                              'test_a_second_run_that_says_something_else_adds_nothing')),
    ('stack/cargo-rattle/cargo-rattle',
     '        if words[i] == "--output" and i + 1 < len(words):\n            out += ["--output", str(probe_out)]',
     '        if words[i] == "--then-typing":\n            i += 1\n            continue\n        if words[i] == "--output" and i + 1 < len(words):\n            out += ["--output", str(probe_out)]',
     'test_prove_unfold', 'test_library_probe_keeps_then_typing'),
    ('stack/cargo-rattle/cargo-rattle',
     '    if not start:\n        return None\n    out = line',
     '    out = line',
     'test_refusal_summary', ('test_silent_on_what_only_looks_alike', 'test_no_clause_around_the_line', 'test_prove_writes_no_answer_into_the_project', 'test_prove_names_the_way_out', 'test_prove_says_it', 'test_prove_says_it_for_a_closure')),
    ('stack/cargo-rattle/cargo-rattle',
     'if not place or not place[0].endswith((".rt", ".rs")):\n            continue\n        source',
     'if not place:\n            continue\n        source',
     'test_refusal_summary', 'test_silent_on_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle',
     'if _SIGNED in said and not re.search(r"\\blength\\b|\\u2265| > ", out):',
     'if _SIGNED in said:',
     'test_refusal_summary', 'test_signed_numbers'),
    ('stack/cargo-rattle/cargo-rattle',
     '- {"old", "new"}:',
     ':',
     'test_refusal_summary', 'test_a_field_behind_a_mutable_reference'),
    ('stack/cargo-rattle/cargo-rattle',
     'when = "old" if start.group(1) == "requires" else "new"',
     'when = "new"',
     'test_refusal_summary', ('test_a_field_behind_a_mutable_reference', 'test_len_as_length')),
    ('stack/cargo-rattle/cargo-rattle',
     ' and _GHOST_SEMICOLON.search(whole)',
     '',
     'test_refusal_summary', 'test_a_semicolon_inside_ghost'),
    ('stack/cargo-rattle/cargo-rattle',
     'rest.removeprefix("clause-") if rest',
     'rest if rest',
     'test_refusal_summary', 'test_a_clause_is_called_by_the_name_that_the_code_gives_it'),
    # --- the mistakes of a first day, and the answer to paste
    ('stack/cargo-rattle/cargo-rattle', 'found = _SIGN_NOT_IN_SCOPE.match(said)\n        if found and place:', 'found = _SIGN_NOT_IN_SCOPE.match(said)\n        if False:',
     'test_refusal_summary', ('test_a_rust_operator', 'test_each_is_said_once')),
    ('stack/cargo-rattle/cargo-rattle', 'if found and len(said) > _LONG_MESSAGE:', 'if found:',
     'test_refusal_summary', 'test_a_long_message_about_a_wrong_name'),
    ('stack/cargo-rattle/cargo-rattle', 'if found and place and place[0].endswith(".rt"):', 'if found and place:',
     'test_refusal_summary', 'test_an_import_for_a_clause'),
    ('stack/cargo-rattle/cargo-rattle', 'if needs and not _fails_at(goal):', 'if needs:',
     'test_refusal_summary', 'test_none_for_a_goal_that_fails_or_has_its_answer'),
    ('stack/cargo-rattle/cargo-rattle', 'if not header:\n        out +=', 'if True:\n        out +=',
     'test_refusal_summary', 'test_a_file_that_has_the_header_gets_none'),
    ('stack/cargo-rattle/cargo-rattle', 'lines += answer_skeleton(_tried_goals(shown),', 'lines += [] and answer_skeleton(_tried_goals(shown),',
     'test_refusal_summary', 'test_prove_writes_no_answer_into_the_project'),
    ('stack/cargo-rattle/cargo-rattle', '(?:given loop-|goal', '(?:goal',
     'test_refusal_summary', 'test_no_advice_to_give_up_a_proof_in_a_loop'),
    ('stack/cargo-rattle/cargo-rattle', 'if head and head.group(2).startswith("its tactic")])', 'if head])',
     'test_refusal_summary', 'test_no_answer_to_paste_where_no_tactic_tried'),
    # --- the end of a refusal: the open goals again, and the goal behind a broken proof by hand
    ('stack/cargo-rattle/cargo-rattle', 'for function, goal, file in goals[:_RECAP_MOST]:', 'for function, goal, file in goals[:0]:',
     'test_refusal_summary', ('test_the_open_goals_are_said_again', 'test_where_a_goal_fails', 'test_a_long_list_is_cut')),
    ('stack/cargo-rattle/cargo-rattle', 'if found and "has a loop" in found[1]:', 'if False:',
     'test_refusal_summary', 'test_a_loop_without_an_invariant_comes_first'),
    ('stack/cargo-rattle/cargo-rattle', 'if name != goal and goal in open_]', 'if goal in open_]',
     'test_refusal_summary', 'test_a_name_that_answers_no_goal'),
    ('stack/cargo-rattle/cargo-rattle', 'return ("\\n".join(kept), name, goal) if goal else None', 'return ("\\n".join(kept), name, goal or name)',
     'test_refusal_summary', 'test_a_helper_lemma_is_not_left_out'),
    ('stack/cargo-rattle/cargo-rattle', 'and found.group(1) in _PRELUDE_NAMES):', 'and True):',
     'test_refusal_summary', 'test_the_imports_that_a_file_lacks'),
    ('stack/cargo-rattle/cargo-rattle', 'out = _antt_comments(out)', 'out = out',
     'test_refusal_summary', 'test_a_clause_over_several_lines'),
    ('stack/cargo-rattle/cargo-rattle', 'if comment and depth > 0 else comment', 'if comment else comment',
     'test_refusal_summary', 'test_a_comment_after_the_clause_stays'),
    ('stack/cargo-rattle/cargo-rattle', 'and all(op == "=" and re.match(r"\\w+$", value) for op, value in moves)):',
     '):',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle', 'if (moves and all(op == "=" and value.strip() == i for op, value in moves)\n',
     'if (moves\n',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle', 'every = re.match(',
     'every = False and re.match(',
     'test_refusal_summary', ('test_one_push_at_every_turn', 'test_a_search_from_the_end')),
    ('stack/cargo-rattle/cargo-rattle', ' and re.match(r"\\s*%s\\.push\\(" % pushed[0], body):',
     ':',
     'test_refusal_summary', 'test_none_for_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle', 'if not named and m.group(1) == "while":',
     'if False:',
     'test_refusal_summary', ('test_a_square_root', 'test_a_square_root_with_its_measure',
                              'test_a_square_root_written_as_a_product')),
    ('stack/cargo-rattle/cargo-rattle', 're.split(r",(?![^()]*\\))", found.group(2))',
     'found.group(2).split(",")',
     'test_refusal_summary', 'test_a_pair_in_a_match'),
    ('stack/cargo-rattle/cargo-rattle', 'if any(m.startswith(_NO_EXPRESSION) for m in said):',
     'if _NO_EXPRESSION in said:',
     'test_refusal_summary', 'test_len_as_length'),
    ('stack/cargo-rattle/cargo-rattle', 'return out if out != line and not _INDEXED.search(out) else None',
     'return out if out != line else None',
     'test_refusal_summary', 'test_no_line_that_still_indexes'),
    ('stack/cargo-rattle/cargo-rattle', '"%s.now." % name, out)',
     '"%s." % name, out)',
     'test_refusal_summary', 'test_a_field_behind_a_shared_reference'),
    ('stack/cargo-rattle/cargo-rattle', 'if params.get(m.group(1), "").startswith("&") and "mut" not in params[m.group(1)]',
     'if False',
     'test_refusal_summary', 'test_an_index_that_is_compared'),
    ('stack/cargo-rattle/fill.py', '            if prover.prove(files)[0]:\n                return files, prover.runs\n',
     '            if True:\n                return files, prover.runs\n',
     'test_fill', ('test_a_shape_that_the_prover_does_not_take_is_dropped', 'test_the_invariant_of_a_plain_shape_is_tried_first',
                   'test_a_measure_is_tried_only_after_the_invariant_alone')),
    ('stack/cargo-rattle/fill.py', 'for name, parts in (shapes(source) if shapes else {}).items() if name in refused}',
     'for name, parts in (shapes(source) if shapes else {}).items()}',
     'test_fill', 'test_a_shape_of_a_function_with_no_open_goal_is_not_tried'),
    ('stack/cargo-rattle/cargo-rattle', 'if not (assigned(low, ',
     'if False and (assigned(low, ',
     'test_refusal_summary', 'test_none_where_nothing_need_fall'),
    ('stack/cargo-rattle/cargo-rattle', '        if of and not _borrowed_slice(signature, high):\n',
     '        if False:\n',
     'test_refusal_summary', 'test_none_where_nothing_need_fall'),
    ('stack/cargo-rattle/cargo-rattle', 'or assigned(y, r"=(?!=)\\s*\\w+\\s*%%\\s*%s\\b" % y)) else None',
     'or True) else None',
     'test_refusal_summary', 'test_none_where_nothing_need_fall'),
    ('stack/cargo-rattle/cargo-rattle', 'if name in measured.get(function, ()):',
     'if False:',
     'test_refusal_summary', 'test_said_where_the_compiler_asks'),
    ('stack/cargo-rattle/cargo-rattle', 'if name in measured.get(function, ()):',
     'if True:',
     'test_refusal_summary', ('test_said_where_the_compiler_asks', 'test_two_lists_compared_from_the_start')),
    ('stack/cargo-rattle/cargo-rattle', 'if m and m.group(1).endswith("-measure")]))',
     'if m]))',
     'test_refusal_summary', 'test_read_from_the_output'),
    ('stack/cargo-rattle/cargo-rattle', 'if (first, second, last) != (a, b, b):',
     'if False:',
     'test_refusal_summary', 'test_silent_on_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle', 'goal["name"].startswith("overflow_add")',
     'goal["name"]',
     'test_refusal_summary', 'test_silent_on_what_only_looks_alike'),
    ('stack/cargo-rattle/cargo-rattle', 'fibonacci = _fibonacci_hint(body, function, goals)',
     'fibonacci = []',
     'test_refusal_summary', 'test_a_function_of_the_number_of_turns'),
    ('stack/cargo-rattle/fill.py', 'at.measure = measure if total else None',
     'at.measure = measure',
     'test_fill', 'test_a_measure_is_tried_only_after_the_invariant_alone'),
    ('stack/cargo-rattle/fill.py', 'for total in (False, True):',
     'for total in (False,):',
     'test_fill', 'test_a_measure_is_tried_only_after_the_invariant_alone'),
    ('stack/cargo-rattle/cargo-rattle', 'span = _clause_span(lines, place[1]) if lines else None',
     'span = None',
     'test_refusal_summary', 'test_a_clause_over_several_lines'),
    ('stack/cargo-rattle/cargo-rattle', 'return (first, last) if last >= number else None',
     'return (first, last)',
     'test_refusal_summary', 'test_no_clause_around_the_line'),
    ('stack/cargo-rattle/cargo-rattle', 'm.group(0) if "\\n" in m.group(0) else _arms_as_elim(m)',
     '_arms_as_elim(m)',
     'test_refusal_summary', 'test_a_match_over_several_lines_stays'),
    ('stack/cargo-rattle/cargo-rattle', 'out = re.sub(spaced, antt, out)',
     'out = out.replace(" %s " % sign, " %s " % antt)',
     'test_refusal_summary', 'test_a_clause_over_several_lines'),
    ('stack/cargo-rattle/cargo-rattle', '_RUST_METHOD = re.compile(r"\\.[a-z_]\\w*\\(")',
     '_RUST_METHOD = re.compile(r"\\.\\s*[a-z_]\\w*\\s*\\(")',
     'test_refusal_summary', 'test_a_term_applied_is_no_method_call'),
    ('stack/cargo-rattle/cargo-rattle', 'if not unsigned or changed or not re.search(positive, signature):',
     'if changed:',
     'test_refusal_summary', 'test_silent_where_it_need_not_hold'),
    ('stack/cargo-rattle/cargo-rattle', 'euclid = _euclid_clause(signature, header, body, before)',
     'euclid = None',
     'test_refusal_summary', 'test_the_hint_names_the_guess'),
    ('stack/cargo-rattle/cargo-rattle', 'if parts and ".entry(" in parts[2] and ',
     'if parts and ',
     'test_refusal_summary', 'test_the_rule_set_for_an_entry'),
    ('stack/cargo-rattle/cargo-rattle', ' or not block["place"][0].endswith(".rt")', '',
     'test_refusal_summary', 'test_silent_elsewhere'),
    ('stack/cargo-rattle/cargo-rattle', ' + plain_derive_hint(shown, lambda: rs_texts({n: i["crate"] for n, i in self.items.items()}))', '',
     'test_refusal_summary', 'test_prove_names_the_way_out'),
    ('stack/cargo-rattle/cargo-rattle', ' + plain_derive_hint([out, err], lambda: rs_texts(self.project.crates))', '',
     'test_refusal_summary', 'test_check_and_build_name_the_way_out'),
    ('stack/cargo-rattle/cargo-rattle', '                lines += written_out_hints(goals, source)\n', '',
     'test_refusal_summary', 'test_prove_says_it_for_a_closure'),
    ('stack/cargo-rattle/cargo-rattle', '_NEGATED[op] if call == "all" else op', 'op',
     'test_refusal_summary', 'test_all_and_any'),
    ('stack/cargo-rattle/cargo-rattle', '_slice_of(parts[1], found.group(1)) in _INTEGERS', '_slice_of(parts[1], found.group(1)) is not None',
     'test_refusal_summary', 'test_the_loop_is_offered_for_integers_only'),
    ('stack/cargo-rattle/cargo-rattle', '_slice_of(parts[1], kept.group(2)) in _INTEGERS', '_slice_of(parts[1], kept.group(2)) is not None',
     'test_refusal_summary', 'test_the_loop_is_offered_for_integers_only'),
    ('stack/cargo-rattle/cargo-rattle', 'if found and _slice_of(parts[1], found.group(1)) in _INTEGERS:', 'if found:',
     'test_refusal_summary', ('test_silent_where_the_loop_would_not_be_the_same', 'test_the_loop_is_offered_for_integers_only')),
    ('stack/cargo-rattle/cargo-rattle', 'elif kept and _slice_of(parts[1], kept.group(2)) in _INTEGERS:', 'elif kept:',
     'test_refusal_summary', ('test_silent_where_the_loop_would_not_be_the_same', 'test_the_loop_is_offered_for_integers_only')),
    ('stack/cargo-rattle/cargo-rattle', 'clauses[answer], clauses[other]', 'clauses["true"], clauses["false"]',
     'test_refusal_summary', 'test_an_item_that_ends_the_loop_with_false'),
    ('stack/cargo-rattle/cargo-rattle', 'lambda m: " ".join("(%s : %s)" % (x, m.group(2)) for x in m.group(1).split()), none)', 'lambda m: m.group(0), none)',
     'test_refusal_summary', 'test_an_item_that_ends_the_loop_with_false'),
    ('stack/cargo-rattle/cargo-rattle', 'lines += equality_hint(_tried_goals(shown), source, proofs)', 'pass',
     'test_refusal_summary', 'test_prove_says_it'),
    ('stack/cargo-rattle/cargo-rattle', 'r"\\b(String|Vec|str)\\b|&\\s*\\[", source_text)', 'r"", source_text)',
     'test_refusal_summary', 'test_silent_where_it_would_not_help'),
    ('stack/cargo-rattle/cargo-rattle', '"\\u2261" in goal["text"] and ', '',
     'test_refusal_summary', 'test_silent_where_it_would_not_help'),
    ('stack/cargo-rattle/cargo-rattle', '(re.search(r"\\bwith_lists\\b|CmpLists", proofs_text) or ', '(',
     'test_refusal_summary', 'test_silent_where_it_would_not_help'),
    ('stack/cargo-rattle/cargo-rattle', 'lines += import_hints(shown) + self.hidden_goals(argv, cwd, what, text)',
     'lines += import_hints(shown)',
     'test_refusal_summary', ('test_the_goal_is_said', 'test_a_goal_that_the_tactic_may_close',
                              'test_a_second_run_that_says_something_else_adds_nothing')),
    ('stack/cargo-rattle/cargo-rattle', 'shutil.rmtree(folder, ignore_errors=True)\n        return out', 'return out',
     'test_refusal_summary', ('test_the_goal_is_said', 'test_a_goal_that_the_tactic_may_close', 'test_a_second_run_that_says_something_else_adds_nothing')),

    # what a generator of broken input and two commands at once found
    ('stack/cargo-rattle/cargo-rattle', '        return _summary_lines(text)\n    except Exception:', '        return _summary_lines(text)\n    except ZeroDivisionError:',
     'test_broken_runs', 'test_a_number_too_long_to_read_gives_no_summary'),
    ('stack/cargo-rattle/cargo-rattle', r'"^\s*(?:\d+\s*)?\|"', r'"^\s*\d*\s*\|"',
     'test_broken_runs', 'test_a_long_blank_line_is_read_at_once'),
    ('stack/cargo-rattle/cargo-rattle', '    if _cannot_print() and not code:\n        code = 1\n', '',
     'test_broken_runs', 'test_full_output_and_full_errors_end_with_1'),
    ('stack/cargo-rattle/cargo-rattle', 'key.encode("utf-8", "surrogateescape")', 'key.encode("utf-8")',
     'test_broken_runs', 'test_status_reads_it'),
    ('stack/cargo-rattle/cargo-rattle', '_project_key(project.folder).encode("utf-8", "surrogateescape")', '_project_key(project.folder).encode("utf-8")',
     'test_broken_runs', 'test_clean_reads_it'),
    ('stack/cargo-rattle/cargo-rattle', '        _refuse_unreadable_names(self.project.folder, self.target)\n        self.out = self.target / ("check"', '        self.out = self.target / ("check"',
     'test_broken_runs', 'test_build_says_which_folder_and_what_to_do'),
    ('stack/cargo-rattle/cargo-rattle', '        _refuse_unreadable_names(self.project.folder, self.target)\n        self.out = self.target / "prove"', '        self.out = self.target / "prove"',
     'test_broken_runs', 'test_prove_says_which_folder_and_what_to_do'),
    ('stack/cargo-rattle/cargo-rattle', ' or type(it.get("login", "")) is not str', '',
     'test_broken_runs', 'test_an_owner_whose_login_is_no_text_is_refused'),
    ('stack/cargo-rattle/cargo-rattle', '        elif name not in pending:', '        elif False:',
     'test_broken_runs', 'test_a_package_that_is_gone_from_the_manifest_is_passed_over'),
    ('stack/cargo-rattle/cargo-rattle', '        with _one_at_a_time(self.out):', '        with contextlib.nullcontext():',
     'test_broken_runs', 'test_a_program_is_made_while_its_folder_is_locked'),
    ('stack/cargo-rattle/cargo-rattle', '        with _one_at_a_time(job.out):', '        with contextlib.nullcontext():',
     'test_broken_runs', 'test_the_tests_are_built_while_their_folder_is_locked'),
    ('stack/cargo-rattle/cargo-rattle', '        with _one_at_a_time(folder.parent):', '        with contextlib.nullcontext():',
     'test_broken_runs', 'test_a_package_is_put_in_place_while_the_folder_of_packages_is_locked'),
    ('stack/cargo-rattle/cargo-rattle', 'json.loads(text, object_pairs_hook=_each_key_once)', 'json.loads(text)',
     'test_broken_runs', 'test_a_key_that_is_there_twice_is_refused_and_the_file_is_kept'),
    # --- two constructor calls are a witness only if the compiler proves their outcomes different
    ('stack/cargo-rattle/cargo-rattle', 'if status != 0 and _disk_full(out + err):\n            raise Refused("the `%s` step failed, so nothing', 'if False:\n            raise Refused("the `%s` step failed, so nothing',
     'test_strength.FullDisk', 'test_a_step_that_finds_the_disk_full_gives_no_answer'),
    ('stack/cargo-rattle/cargo-rattle', 'if built.returncode != 0 and (_disk_full(said) or _no_error_of_the_code([said]) is not None):', 'if False:',
     'test_doc_tests', 'test_compile_fail_does_not_hold_for_a_compiler_that_had_no_room'),
    ('stack/cargo-rattle/cargo-rattle', '            for h in helpers:\n                self.lost(h[0], status, text)\n', '            pass\n',
     'test_strength.NoAnswer', 'test_a_trial_that_was_killed_is_noted'),
    ('stack/cargo-rattle/cargo-rattle', 'verdict.no_answer = True\n', 'pass\n',
     'test_strength.NoAnswer', 'test_an_open_function_with_an_unanswered_helper_says_why'),
    ('stack/cargo-rattle/cargo-rattle', '(unanswered or count["loose"] > count["on_purpose"])', 'count["loose"] > count["on_purpose"]',
     'test_strength.NoAnswer', 'test_deny_loose_fails_on_a_function_that_got_no_answer'),
    ('stack/cargo-rattle/fill.py', 'if verdict == "timed_out" or verdict == "failed" and ran.returncode != 3 or ran.returncode < 0:', 'if False:',
     'test_fill', 'test_a_trial_with_no_verdict_judges_no_guess'),
    ('stack/cargo-rattle/cargo-rattle', 'if not (_st_has_call(a) or _st_has_call(b)):', 'if True:',
     'test_strength.Pairs', 'test_constructor_results_need_a_proof_of_difference_and_literals_do_not'),
    ('stack/cargo-rattle/cargo-rattle', 'return "its brackets nest too deeply for `strength` to read" if isinstance(error, RecursionError) else error', 'return error',
     'test_broken_runs', 'test_braces_that_nest_too_deep_are_named_with_their_file'),
    ('stack/cargo-rattle/cargo-rattle', '    return min(number, _MOST_JOBS)\n', '    return number\n',
     'test_broken_runs', 'test_a_count_that_no_machine_has_is_cut_down'),

    # A link that another link's path goes through is not kept.
    ('tools/ci/unread.py', '                        steps.add(head)\n', '                        pass\n',
     'test_unread', ('test_a_chain_of_folders_reads_every_link_on_the_way',
                       'test_a_link_to_a_folder_in_the_middle_of_a_link_path_is_read',
                       'test_the_same_when_the_change_removes_the_link_to_the_folder')),
    # A glob that is not a list of strings is taken for known.
    ('tools/ci/unread.py', 'all(GLOB_ARGUMENT.fullmatch(a) for a in args)', 'True',
     'test_unread', ('test_a_glob_that_is_not_a_list_of_strings_is_in_doubt',
                       'test_a_glob_that_may_return_folders_is_in_doubt',
                       'test_anything_in_doubt_is_read')),
    # A glob that also returns folders is judged by its patterns alone.
    ('tools/ci/unread.py', '|include|exclude|allow_empty)*")', '|\\d|include|exclude_directories|exclude|allow_empty)*")',
     'test_unread', 'test_a_glob_that_may_return_folders_is_in_doubt'),
    # A file named BUILD below the top is not searched for labels.
    ('tools/ci/unread.py', '"BUILD", "*/BUILD", flags', '"BUILD", flags',
     'test_unread', 'test_a_label_in_a_file_named_just_build_is_read'),
    # Arithmetic, macros and comprehensions are taken for plain names.
    ('tools/ci/unread.py', 'if code is None or DOUBT.search(code) or ', 'if code is None or ',
     'test_unread', ('test_anything_in_doubt_is_read',
                       'test_what_computes_a_name_leaves_the_file_in_doubt')),
    # A change that edits a file Bazel loads skips files all the same.
    ('tools/ci/unread.py', 'tree.config_changed or tree.linked(path)', 'tree.linked(path)',
     'test_unread', 'test_a_change_that_edits_a_file_bazel_loads_skips_no_file'),
    # A label built from a variable is taken for a plain name.
    # A label built from a variable is taken for a plain name.
    ('tools/ci/unread.py', '                return False                       # `"//:" + name`', '                pass                       # `"//:" + name`',
     'test_unread', ('test_a_label_built_out_of_a_variable_makes_every_file_read',
                       'test_a_label_put_together_in_a_build_file_makes_every_file_read',
                       'test_a_label_put_together_in_a_bzl_file_makes_every_file_read',
                       'test_a_literal_that_is_assigned_or_given_to_a_call_that_is_not_listed_is_in_doubt',
                       'test_the_sites_of_the_tree_that_were_read_are_not_in_doubt_and_a_new_one_is',
                       'test_what_a_random_spelling_reads_is_never_called_unread')),
    ('tools/ci/unread.py', '            if in_doubt(text, path):', '            if False:',
     'test_unread', ('test_a_label_built_out_of_a_variable_makes_every_file_read',
                       'test_a_label_put_together_in_a_build_file_makes_every_file_read',
                       'test_a_label_put_together_in_a_bzl_file_makes_every_file_read',
                       'test_a_literal_that_is_assigned_or_given_to_a_call_that_is_not_listed_is_in_doubt',
                       'test_the_sites_of_the_tree_that_were_read_are_not_in_doubt_and_a_new_one_is',
                       'test_what_a_random_spelling_reads_is_never_called_unread')),
    # A string that is assigned, returned, or given to a call that is not listed is taken for a plain label.
    ('tools/ci/unread.py', '(joined or not known) and piece(value)', 'joined and piece(value)',
     'test_unread', ('test_a_label_put_together_in_a_build_file_makes_every_file_read',
                       'test_a_label_put_together_in_a_bzl_file_makes_every_file_read',
                       'test_a_literal_that_is_assigned_or_given_to_a_call_that_is_not_listed_is_in_doubt',
                       'test_what_a_random_spelling_reads_is_never_called_unread')),
    ('tools/ci/unread.py', 'call is not None and (call[1] in LABEL_CALLS or call[2] in LABEL_ATTRS)', 'True',
     'test_unread', ('test_a_literal_that_is_assigned_or_given_to_a_call_that_is_not_listed_is_in_doubt',
                       'test_what_a_random_spelling_reads_is_never_called_unread')),
    # A label that is followed by `+`, `%`, `.format` or an index is taken for a complete one.
    ('tools/ci/unread.py', 'joined = after in ("+", "%", ".", "[", "*") or ', 'joined = ',
     'test_unread', ('test_a_label_put_together_in_a_build_file_makes_every_file_read',
                       'test_a_label_put_together_in_a_bzl_file_makes_every_file_read',
                       'test_what_a_random_spelling_reads_is_never_called_unread')),
    # The brackets that close behind a literal hide what follows them.
    ('tools/ci/unread.py', 'after = _next(text, i, ")")', 'after = _next(text, i)',
     'test_unread', ('test_a_label_put_together_in_a_build_file_makes_every_file_read',
                       'test_a_label_put_together_in_a_bzl_file_makes_every_file_read')),
    # A label that reaches other text by a detour is taken for a complete one: it is put into a format, it is one itself, it stands behind
    # the `for` of a comprehension, or in a bracket that is indexed. And a new statement on the next line is no index.
    ('tools/ci/unread.py', 'or last == "%" or', 'or',
     'test_unread', 'test_a_label_that_reaches_other_text_by_a_detour_is_in_doubt'),
    ('tools/ci/unread.py', ' or "%" in value or "{" in value', '',
     'test_unread', 'test_a_format_that_is_given_plainly_is_in_doubt'),
    ('tools/ci/unread.py', '                        detours.append((behind_for, len(out)))', '                        pass',
     'test_unread', 'test_a_label_that_reaches_other_text_by_a_detour_is_in_doubt'),
    ('tools/ci/unread.py', '                        detours.append((first, len(out)))', '                        pass',
     'test_unread', ('test_a_label_that_reaches_other_text_by_a_detour_is_in_doubt',
                       'test_what_a_random_spelling_reads_is_never_called_unread')),
    ('tools/ci/unread.py', 'end="" if frames else "\\n"', 'end=""',
     'test_unread', 'test_a_complete_label_beside_a_comprehension_or_an_index_reads_its_own_file_only'),
    # A site of the tree that was read is no longer exempt, or every repository name counts as a piece of a label of the root package.
    ('tools/ci/unread.py', 'if line in EXEMPT.get(path, ()):', 'if False:',
     'test_unread', ('test_the_sites_of_the_tree_that_were_read_are_not_in_doubt_and_a_new_one_is')),
    ('tools/ci/unread.py', '"rattle".startswith(m.group("repo") or "")', 'True',
     'test_unread', ('test_a_joined_string_that_cannot_become_a_label_of_the_root_package_does_not_matter')),
    ('tools/ci/unread.py', 'value not in ("", "/") and', 'value != "" and',
     'test_unread', ('test_a_joined_string_that_cannot_become_a_label_of_the_root_package_does_not_matter')),
    # The path of a local override of a module is not read.
    ('tools/ci/unread.py', '                if where.startswith("rattle/"):', '                if False:',
     'test_unread', 'test_a_local_path_override_reads_the_folder_it_points_to'),
    # A link through `..` after a link is taken for a plain one.
    ('tools/ci/unread.py', '                    self.wild = True\n', '                    pass\n',
     'test_unread', 'test_a_link_through_dot_dot_after_a_link_is_in_doubt'),
    # A name that differs in case is not read.
    ('tools/ci/unread.py', '        low = name.lower()\n        return any(low ==', '        low = name\n        return any(low ==',
     'test_unread', 'test_a_label_with_a_space_or_in_a_capital_is_read'),
    # plan.py forgets that the change edits a file Bazel loads.
    ('tools/ci/plan.py', '    p.tree.config_changed = any(unread.BAZEL_FILE.search(f) for f in files)\n', '',
     'test_plan', 'test_a_new_folder_with_no_build_file_under_rattle_selects_no_bazel_target'),
    # bazel_select.py forgets the same.
    ('tools/ci/bazel_select.py', '    tree.config_changed = any(unread.BAZEL_FILE.search(p) for p in changed)    # see plan.build\n', '',
     'test_bazel_select', 'test_a_change_that_also_edits_a_bzl_file_skips_no_file'),
    # A repository rule that writes a path outside its folder is taken for one that reads only its own files.
    ('tools/ci/unread.py', '            if path in rules and literal.startswith("../"):', '            if False:',
     'test_unread', 'test_a_repository_rule_that_writes_a_path_outside_its_folder_makes_every_file_read'),
    # A folder named as a source is not read.
    ('tools/ci/unread.py', 'low.startswith(s + "/") or ', '',
     'test_unread', 'test_a_folder_named_as_a_source_reads_what_is_in_it'),
    # The words of .bazelrc are not read.
    ('tools/ci/unread.py', '                    names.add(_names(word.replace("%workspace%", "")))', '                    pass',
     'test_unread', 'test_a_word_of_bazelrc_names_what_is_read'),
    # A link that loops is taken for a link that ends.
    ('tools/ci/unread.py', '            steps.add("\\0loop")', '            pass',
     'test_unread', 'test_a_link_that_loops_is_in_doubt'),
    # a night that gives way only above the limit
    (CI + "free_night.py", "return count is not None and count >= limit", "return count is not None and count > limit",
     "test_free_night", ("test_the_night_gives_way_at_the_limit_and_not_below",)),
    # every shard of every night gets the same seeds
    (CI + "free_night.py", "return (day * SHARDS + shard) * STRIDE", "return (day * SHARDS) * STRIDE",
     "test_free_night", "test_each_date_and_shard_has_a_range_of_its_own"),
    # the night's own runs count as a queue
    (CI + "free_night.py", 'if not str(p).endswith(tuple("/" + f for f in own))', "if True",
     "test_free_night", "test_the_nights_own_runs_do_not_count"),
    # a draft is taken for the release
    (CI + "free_night.py", 'done = [r for r in releases if not r.get("draft") and r.get("published_at")]',
     'done = [r for r in releases if r.get("published_at")]', "test_free_night",
     "test_the_newest_published_release_wins_and_a_draft_is_never_taken"),
    # a package that does not match its sum is installed
    (CI + "free_night.py", "    if got != sha256:", "    if False:", "test_free_night", "test_a_package_is_checked_against_its_sum_and_unpacked"),
    # an archive may leave its folder
    (CI + "free_night.py", ' or ".." in name.split("/")', "", "test_free_night", "test_names_that_leave_the_folder_are_refused"),
    # no -O3 build at all
    (CI + "free_night.py", '"--o3-every", str(O3_EVERY)', '"--o3-every", "0"', "test_free_night", ("test_every_fourth_program_is_built_with_o3", "test_the_command_that_the_shard_gives_run_py_is_one_that_run_py_takes")),
    # a shard that compared nothing is green
    (CI + "free_night.py", "    if not compared(result):\n", "    if False:\n", "test_free_night", "test_a_run_that_compared_nothing_is_not_green"),
    # an untrusted chunk hides a difference
    (CI + "free_night.py", "    return 1 if 1 in (a, b) else max(a, b)", "    return max(a, b)", "test_free_night",
     "test_a_difference_stays_red_among_chunks_that_were_only_untrusted"),
    # a program that rustc refused turns the night red every night
    (CI + "free_night.py", "        if status == 2 and compared_in(got) and", "        if False and", "test_free_night",
     ("test_a_program_that_rustc_refuses_is_told_and_not_red_but_a_slow_build_is",
      "test_a_seed_rustc_refused_is_not_missing_from_the_interpreter_sample")),
    # the folders are kept in the order of their names as text: seed-10 before seed-2
    (CI + "free_night.py", 'key=lambda p: int(p.name.split("-")[1]))', "key=lambda p: p.name)", "test_free_night",
     "test_a_fault_that_hits_every_program_keeps_only_the_first_few"),
    # the queue is never asked while the shard runs
    (CI + "free_night.py", "        if queue is not None and result[\"chunks\"]", "        if False and result[\"chunks\"]", "test_free_night",
     "test_a_long_queue_stops_the_shard_politely_and_it_is_green"),
    # a difference does not make the night red
    (CI + "free_night.py", 'or kinds["differs"] > 0 or kinds["crashed"] > 0', 'or kinds["crashed"] > 0', "test_free_night",
     ("test_a_difference_is_red_names_its_seeds_and_keeps_no_program", "test_every_level_that_run_py_can_name_is_read_and_counted")),
    # the interpreter starts again with the first seed of every chunk
    (CI + "free_night.py", '"--interp-offset", str(offset)', '"--interp-offset", "0"',
     "test_free_night", "test_the_command_that_the_shard_gives_run_py_is_one_that_run_py_takes"),
    # a level that run.py names with a space is not read: the night counts nothing for it
    (CI + "free_night.py", 'default|--baseline|-O3(?: --whole-program)?|interp|rustc', 'default|--baseline|-O3|interp|rustc',
     "test_free_night", "test_every_level_that_run_py_can_name_is_read_and_counted"),
    # the kind is the first word after the level, and a level with a space gives the wrong word
    (CI + "free_night.py", 'and key.rsplit(" ", 1)[1] in ("same", "differs"))', 'and key.split()[1] in ("same", "differs"))',
     "test_free_night", "test_every_level_that_run_py_can_name_is_read_and_counted"),
    (CI + "free_night.py", 'kinds[key.rsplit(" ", 1)[1]] += n', "kinds[key.split()[1]] += n",
     "test_free_night", "test_every_level_that_run_py_can_name_is_read_and_counted"),
    (CI + "free_night.py", 'c[key.rsplit(" ", 1)[1]] += n', "c[key.split()[1]] += n",
     "test_free_night", "test_every_level_that_run_py_can_name_is_read_and_counted"),
    # a fourth Windows job
    (".github/workflows/nightly-fuzz.yml", "index: [12, 13, 14]", "index: [12, 13, 14, 15]", "test_free_night",
     "test_it_has_at_most_12_jobs_on_linux_and_3_on_windows_and_one_hour_each"),
    # the queue and release job also starts on a pull request
    (".github/workflows/nightly-fuzz.yml", "    name: the queue and the release\n    if: ${{ github.event_name != 'pull_request' }}\n",
     "    name: the queue and the release\n", "test_free_night", "test_nothing_but_the_selftest_starts_on_a_pull_request_and_it_takes_five_minutes"),
    # --- the nights on free runners: free_night.py, the two workflows, tools/packages
    # the part jobs get a token
    (".github/workflows/nightly-packages.yml", "    timeout-minutes: 120\n    permissions: {}\n",
     "    timeout-minutes: 120\n    permissions:\n      contents: read\n", "test_free_packages",
     "test_foreign_code_runs_only_in_the_part_jobs_and_they_hold_no_permission_no_token_and_no_artifact_of_another_run"),
    # a package that passed is not noticed when it fails
    ("tools/packages/weekly.py", 'if old and old["verdict"] == "ok" and row["verdict"] != "ok"', 'if old and old["verdict"] != "ok" and row["verdict"] != "ok"',
     "test_weekly", ("test_only_a_package_that_passed_and_does_not_now_newly_fails",
                     "test_a_name_with_an_underscore_stays_as_it_is_and_a_hash_failure_says_so")),
    # text of a package can mention somebody
    ("tools/packages/crater.py", '[`<>|\\[\\]()@*~#!]', '[`<>|\\[\\]()*~#!]', "test_weekly",
     "test_text_from_a_package_cannot_make_markup_or_a_mention"),
    # a shard that died is not noticed
    ("tools/packages/weekly.py", 'and e["name"] not in have)', 'and e["name"] in have)', "test_weekly",
     ("test_a_package_without_a_row_is_found", "test_the_command_says_one_when_a_shard_is_missing")),
    # the name of a requirement is used as a path and as an address without a look at it
    ("tools/packages/crater.py", "            if not isinstance(dep, str) or not NAME.fullmatch(dep):", "            if False:", "test_crater",
     "test_a_requirement_that_is_not_a_name_is_unmet_and_nothing_is_asked_or_written_for_it"),
    # --- model_declaration.py: a model with no version passes only as a listed pair
    (".github/scripts/model_declaration.py", "    if (harness, model) in UNVERSIONED:\n", "    if model in [m for _, m in UNVERSIONED]:\n",
     "test_model_declaration", "test_no_other_name_passes_for_it"),
    (".github/scripts/model_declaration.py", "    if (harness, model) in UNVERSIONED:\n", "    if False:\n",
     "test_model_declaration", "test_the_listed_pairs_pass_in_a_trailer_and_in_the_field"),
    # --- model_declaration.py: the label of the field and the line that a refusal shows
    # only the label `Model(s):` is read, so a box with `Model:` is taken for one that is not ticked
    (".github/scripts/model_declaration.py", 'Models?(?:\\(s\\))?\\s*\\**\\s*:', 'Model\\(s\\)\\s*\\**\\s*:',
     "test_model_declaration", ("test_a_label_with_a_final_dot_and_no_what_it_did_is_read",
                                         "test_every_form_of_the_label_is_read",
                                         "test_the_three_texts_that_stopped_contributors_pass")),
    # a label in capitals is not read
    (".github/scripts/model_declaration.py", "LABEL = re.compile(r\"^[\\s.:,;-]*\\**\\s*Models?(?:\\(s\\))?\\s*\\**\\s*:\\s*\\**\", re.I)",
     "LABEL = re.compile(r\"^[\\s.:,;-]*\\**\\s*Models?(?:\\(s\\))?\\s*\\**\\s*:\\s*\\**\")",
     "test_model_declaration", "test_every_form_of_the_label_is_read"),
    # the refusal shows an example and not the models of the commits
    (".github/scripts/model_declaration.py", 'named = ", ".join(dict.fromkeys(models)) or EXAMPLE.split(" or ")[0]',
     'named = EXAMPLE.split(" or ")[0]', "test_model_declaration",
     ("test_a_ticked_box_with_no_label_is_refused_and_shows_the_line", "test_the_refusal_shows_the_models_of_the_commits_ready_to_copy")),
    # a declaration that is refused does not come with the line to write
    (".github/scripts/model_declaration.py", '        return [f"PR description: {p}" for p in bad] + [hint(models)]', '        return [f"PR description: {p}" for p in bad]',
     "test_model_declaration", ("test_the_refusal_shows_the_models_of_the_commits_ready_to_copy",
                                         "test_what_is_refused_stays_refused")),
    # the words `and what it did` do not end the text that is read, so what was done can be refused
    ('.github/scripts/model_declaration.py', '    field = re.split(r"\\b(?:and\\s+)?what\\s+it\\s+did\\b", field, maxsplit=1, flags=re.I)[0]\n', '',
     "test_model_declaration", ("test_only_what_stands_before_and_what_it_did_is_read",
                                "test_what_it_did_ends_the_part_that_is_read_with_or_without_and")),
    # the words are found only with an `and` in front
    ('.github/scripts/model_declaration.py', '(?:and\\s+)?what', 'and\\s+what',
     "test_model_declaration", "test_what_it_did_ends_the_part_that_is_read_with_or_without_and"),
    # the words `and what it did` are found in lower case only
    ('.github/scripts/model_declaration.py', 'field, maxsplit=1, flags=re.I)[0]', 'field, maxsplit=1)[0]',
     "test_model_declaration", ("test_only_what_stands_before_and_what_it_did_is_read",
                                "test_what_it_did_ends_the_part_that_is_read_with_or_without_and")),
    # the field takes what the trailer check refuses
    ('.github/scripts/model_declaration.py', '            if problem is None:', '            if True:',
     "test_model_declaration", ("test_a_tool_with_a_version_of_its_own_is_read_as_the_tool",
                                         "test_a_vague_model_is_refused_for_a_tool_in_lower_case_and_beside_a_valid_one",
                                         "test_the_placeholder_of_the_template_is_no_declaration_and_no_problem",
                                         "test_ticked_needs_every_declaration_exact",
                                         "test_what_is_refused_stays_refused", "test_no_other_name_passes_for_it")),
    # a vague model for a tool is not refused (`opencode (auto)`)
    ('.github/scripts/model_declaration.py', '            elif known and part.lower() in FAMILY:', '            elif False:',
     "test_model_declaration", ("test_a_vague_model_is_refused_for_a_tool_in_lower_case_and_beside_a_valid_one",
                                         "test_ticked_needs_every_declaration_exact", "test_what_is_refused_stays_refused")),
    # a tool named alone before the words is passed over
    ('.github/scripts/model_declaration.py', '        if words & TOOLS and words <= TOOLS | {"code", "cli"}:', '        if False:',
     "test_model_declaration", "test_a_tool_named_alone_before_the_words_is_refused_and_a_word_in_a_sentence_is_not"),
    # a model with a comma in it, as a trailer may have, is cut at the comma
    ('.github/scripts/model_declaration.py', '[whole] if not declaration_problem(f"{harness} ({whole})") else ', '',
     "test_model_declaration", "test_a_model_in_the_field_is_what_the_trailer_check_takes"),
    # the harness is taken as one word, so `Claude Code (...)` is read as `Code (...)`
    ('.github/scripts/model_declaration.py', '        if not ok or (words and not w[0].isupper()) or len(words) == 3:\n            break\n', '        if not ok or words:\n            break\n',
     "test_model_declaration", ("test_a_list_in_one_parenthesis_passes",
                                         "test_a_model_in_the_field_is_what_the_trailer_check_takes",
                                         "test_a_tool_with_a_version_of_its_own_is_read_as_the_tool",
                                         "test_a_vague_model_is_refused_for_a_tool_in_lower_case_and_beside_a_valid_one",
                                         "test_the_harness_is_the_words_in_front_of_the_parenthesis_and_no_more")),
    # the version of a tool (`Claude Code 2.1 (claude-opus-5-6)`) stays in the harness, and the trailer's model is then refused
    ('.github/scripts/model_declaration.py', '    text = re.sub(r"\\s+v?\\d+(\\.\\d+)*\\s*$", "", text)  # the tool\'s own version (PrivacyOnion)\n', '',
     "test_model_declaration", "test_a_tool_with_a_version_of_its_own_is_read_as_the_tool"),
    # the parts overlap or leave packages out
    ("tools/packages/crater.py", "entries = entries[shard[0]::shard[1]]", "entries = entries[shard[0]:shard[1]]", "test_crater",
     "test_shards_are_every_package_exactly_once"),
    # --- BuildBuddy (tools/ci/remote.py): the run may stand in for the Rattle jobs of GitHub only by a pass that it says itself
    # a "pass" that is not `pass`: any other answer excuses the skipped jobs
    # the client writes results into the action cache
    (CI + "buildbuddy.bazelrc", "build:buildbuddy --noremote_upload_local_results\n", "", "test_remote",
     "test_the_rc_file_for_bazel_holds_no_key_and_no_header"),
    # the nightly run, the check that does not trust BuildBuddy, starts to use it
    (".github/workflows/nightly.yml", "name: nightly\n\non:", "name: nightly\nenv:\n  BUILDBUDDY_API_KEY: ${{ secrets.BUILDBUDDY_API_KEY }}\n\non:",
     "test_workflow_rules", "test_only_ci_yml_and_the_files_of_the_remote_run_name_it"),
    # the nightly run stops running every test and proof
    (".github/workflows/nightly.yml", "--kind proofs --index", "--kind proofs-none --index", "test_workflow_rules",
     "test_the_night_runs_the_shards_of_github_for_every_test_and_proof"),
    (CI + "gate.py", 'and out.get("outcome") == "pass" and', 'and out.get("outcome") != "unavailable" and',
     "test_gate", "test_every_answer_but_pass_leaves_the_skipped_jobs_red"),
    # the result of the run itself is not read
    (CI + "gate.py", 'if not isinstance(info, dict) or info.get("result") != PASSED:', "if not isinstance(info, dict):",
     "test_gate", "test_the_run_itself_must_have_succeeded"),
    # a pass with no count of the targets it ran
    (CI + "gate.py", ' and str(out.get("checked", "")).strip().isdigit()', "",
     "test_gate", "test_a_pass_with_no_count_or_no_outputs_is_not_a_pass"),
    # targets that did not fit a shard are forgotten whether or not the run covered them
    (CI + "gate.py", 'if "rattle-select" in required and not remote_passed(needs):', 'if "rattle-select" in required and False:',
     "test_gate", ("test_a_select_job_that_does_not_say_how_many_were_left_out_is_red", "test_targets_that_did_not_fit_the_shards_make_it_red")),
    # a skipped Rattle job is excused with no run on BuildBuddy at all
    (CI + "gate.py", 'elif job in COVERED and job in required and result == "skipped" and remote_passed(needs):',
     'elif job in COVERED and job in required and result == "skipped":',
     "test_gate", ("test_a_pass_with_no_count_or_no_outputs_is_not_a_pass", "test_a_remote_run_that_is_not_in_the_gates_needs_excuses_nothing",
                   "test_every_answer_but_pass_leaves_the_skipped_jobs_red", "test_skipped_jobs_with_no_remote_run_are_red",
                   "test_the_run_itself_must_have_succeeded")),
    # the GitHub jobs stay away after an answer that is not a pass (so nothing runs and ci-ok is red instead of a fallback)
    (WF, "    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && "
     + "(needs.rattle-remote.result != 'success' || needs.rattle-remote.outputs.outcome != 'pass' || vars.BUILDBUDDY_COMPARE == 'on')" + " && ", "    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-remote]\n    if: ${{ !cancelled() && needs.rattle-remote.outputs.outcome == 'failed' && ",
     "test_plan", "test_every_github_job_that_it_stands_in_for_runs_unless_the_run_succeeded_and_said_pass"),
    # the run on BuildBuddy starts for a fork's pull request, or without the switch, or a death of the run stops the jobs below
    (WF, "github.event.pull_request.head.repo.full_name == github.repository && contains(format(',on,{0},', github.event.pull_request.number), format(',{0},', vars.BUILDBUDDY)) && needs.rattle-select",
     "contains(format(',on,{0},', github.event.pull_request.number), format(',{0},', vars.BUILDBUDDY)) && needs.rattle-select", "test_plan", "test_the_buildbuddy_job_runs_only_for_our_own_pull_requests_and_when_the_switch_is_on"),
    (WF, "github.event.pull_request.head.repo.full_name == github.repository && contains(format(',on,{0},', github.event.pull_request.number), format(',{0},', vars.BUILDBUDDY)) && needs.rattle-select",
     "github.event.pull_request.head.repo.full_name == github.repository && needs.rattle-select",
     "test_plan", ("test_the_buildbuddy_job_runs_only_for_our_own_pull_requests_and_when_the_switch_is_on",
                 "test_the_switch_of_the_buildbuddy_job_is_on_for_all_or_one_number_and_nothing_else")),
    (WF, "    continue-on-error: true\n", "", "test_plan", "test_the_buildbuddy_job_runs_only_for_our_own_pull_requests_and_when_the_switch_is_on"),
    # the guards of the one job that reads the key
    (CI + "workflow_rules.py", "    for want in REMOTE_TERMS:", "    for want in ():", "test_workflow_rules",
     ("test_an_or_in_the_condition_undoes_the_guards", "test_each_guard_is_needed",
      "test_guards_under_a_not_or_inside_brackets_are_refused")),
    (CI + "workflow_rules.py", '    if re.search(r"!\\s*\\(", text) or not all(balanced(term) for term in terms):\n        terms = []\n', "",
     "test_workflow_rules", "test_guards_under_a_not_or_inside_brackets_are_refused"),
    # remote.py: a failed target is a pass; the key left in a file is not noticed; two compilers that differ are taken;
    # a command line may open a stream with the key; a selection with errors or in another workspace passes; no key runs on
    (CI + "remote.py", '    if status == 0:\n        return "pass"', '    if status in (0, 3):\n        return "pass"',
     "test_remote", "test_a_failing_target_is_not_a_pass"),
    (CI + "remote.py", '    if status == 0 and WARNED.search(output or ""):', "    if False:", "test_remote",
     "test_exit_zero_after_a_warning_from_the_service_is_not_a_pass"),
    (CI + "remote.py", "        if found:\n", "        if False:\n", "test_remote",
     ("test_java_log_is_removed_and_a_file_that_still_has_the_key_makes_the_run_fail",
      "test_after_a_timeout_the_server_is_stopped_and_the_log_removed_and_searched")),
    (CI + "remote.py", "        if any(a.startswith(f) for f in FORBIDDEN_FLAGS):", "        if False:",
     "test_remote", "test_the_flags_that_write_the_key_into_a_file_are_refused"),
    # a test that reads the whole source tree runs remotely, where it reads a part of it and passes; after a timeout `shutdown`
    # has no time left; a cleanup that nothing confirms is a pass all the same
    (CI + "remote.py", "    if whole:\n", "    if False:\n", "test_remote", "test_a_test_that_reads_the_whole_tree_is_never_run_or_counted_here"),
    (CI + "remote.py", 'CLEANUP_SECONDS if command[-1] == "shutdown" else ', "", "test_remote",
     "test_after_a_timeout_the_server_is_stopped_and_the_log_removed_and_searched"),
    (CI + "remote.py", '            if state["outcome"] == "pass":\n                state["outcome"], state["reason"] = "unavailable"',
     '            if False:\n                state["outcome"], state["reason"] = "unavailable"', "test_remote",
     "test_a_cleanup_that_can_not_be_confirmed_is_not_a_pass"),
    # status 4 from a selection of proof libraries is a failure, or any status 4 is handed to a build
    (CI + "remote.py", "        if status == NO_TESTS and not any(", "        if False and not any(", "test_remote",
     "test_proof_targets_with_no_test_among_them_are_decided_by_a_build"),
    # what the first call printed is thrown away when a build follows it
    (CI + "remote.py", "            text += more\n", "            text = more\n", "test_remote",
     "test_exit_zero_after_a_warning_from_the_service_is_not_a_pass"),
    (CI + "remote.py", ' and not any(s.get("labels") for s in shards.get("tests", []) if s.get("ws") == WORKSPACE):', ":",
     "test_remote", "test_status_four_for_a_selection_with_tests_is_not_a_pass"),
    (CI + "remote.py", '    if shards.get("errors"):', "    if False:", "test_remote", "test_a_selection_with_errors_or_in_other_workspaces_is_skipped_never_passed"),
    (CI + "remote.py", "    if others:\n", "    if False:\n", "test_remote", "test_a_selection_with_errors_or_in_other_workspaces_is_skipped_never_passed"),
    (CI + "remote.py", '    if not key:\n        state["outcome"]', '    if False:\n        state["outcome"]', "test_remote", "test_no_key_is_unavailable_and_runs_nothing"),
    (CI + "remote.py", '    if status in UNAVAILABLE_CODES or REFUSED.search(output or ""):', "    if False:", "test_remote",
     ("test_a_refusal_or_a_limit_is_unavailable_not_failed", "test_skipped_and_unavailable_say_so_in_the_summary_and_that_github_gives_the_answer")),
    # --- the workflow that runs `cargo-rattle prove` from the published package (prove-package.yml) and its script
    # A refusal with another exit status than 101 passes.
    (".github/scripts/prove_package.py", "        if status != 101:\n            problems.append(f\"the exit status is {status}, not 101\")",
     "        if False:\n            problems.append(f\"the exit status is {status}, not 101\")",
     "test_prove_package", ("test_a_refusal_with_another_status_is_a_problem", "test_a_refusal_with_the_wrong_status_fails_the_check")),
    # A refusal that says `Proved` passes.
    (".github/scripts/prove_package.py", "        if proved:\n            problems.append(\"the output says `Proved`\")",
     "        if False:\n            problems.append(\"the output says `Proved`\")",
     "test_prove_package", ("test_a_refusal_that_also_says_proved_is_a_problem", "test_a_refusal_that_says_proved_fails_the_check")),
    # A true package with no `Proved` in its output passes.
    (".github/scripts/prove_package.py", "        if not proved:\n            problems.append(\"the output has no `Proved`\")",
     "        if False:\n            problems.append(\"the output has no `Proved`\")",
     "test_prove_package", "test_a_true_package_with_status_0_and_no_proved_is_a_problem"),
    # A refusal that does not say nothing is proved passes.
    (".github/scripts/prove_package.py", '        if "nothing is proved" not in text:', "        if False:",
     "test_prove_package", "test_a_refusal_that_does_not_say_nothing_is_proved_is_a_problem"),
    # One refusal is taken for the other.
    (".github/scripts/prove_package.py", "        if other in text:", "        if False:",
     "test_prove_package", "test_one_refusal_taken_for_the_other_is_a_problem"),
    # The refusal does not have to name the goal.
    (".github/scripts/prove_package.py", "        if named not in text:", "        if False:",
     "test_prove_package", "test_a_refusal_that_does_not_name_the_goal_is_a_problem"),
    # The download is not compared with the sums.
    (".github/scripts/prove_package.py", "        if value != got:", "        if False:",
     "test_prove_package", ("test_a_download_that_differs_from_SHA256SUMS_is_refused",
                            "test_a_download_that_differs_from_the_digest_of_the_asset_is_refused")),
    # Anything unpacks, whatever its top folder.
    (".github/scripts/prove_package.py", '        if tops != {"rattle-x86_64-linux"}:', "        if False:",
     "test_prove_package", "test_an_archive_with_another_folder_at_the_top_is_refused"),
    # A draft release is taken.
    (".github/scripts/prove_package.py", 'if not r.get("draft") and', "if True and",
     "test_prove_package", "test_the_newest_published_release_with_a_linux_package_is_taken"),
    # The planted hole is always written.
    (".github/scripts/prove_package.py", '            if case == "hole" and args.plant != "hole-closed":', '            if case == "hole":',
     "test_prove_package", "test_each_planted_fault_fails_the_check_and_names_its_package"),
    # A download with no sum to compare against is taken.
    (".github/scripts/prove_package.py", "    if not wanted:\n        fail(", "    if False:\n        fail(",
     "test_prove_package", "test_a_release_that_names_no_sum_is_refused"),
    # A schedule that runs every day.
    (".github/workflows/prove-package.yml", '    - cron: "17 3 * * 0"\n', '    - cron: "17 3 * * *"\n',
     "test_prove_package_workflow", "test_it_runs_by_hand_and_once_a_week_and_for_nothing_else"),
    # The planted faults are not run on Linux.
    (".github/workflows/prove-package.yml", ' --plant "$plant" >', " >",
     "test_prove_package_workflow", "test_it_runs_the_real_check_and_then_each_planted_fault"),
    # A job gets a permission beyond reading the repository.
    (".github/workflows/prove-package.yml", "    permissions:\n      contents: read\n", "    permissions:\n      contents: read\n      actions: read\n",
     "test_prove_package_workflow", "test_it_starts_with_no_permission_and_each_job_reads_the_repository_only"),
    # --- the test of the Windows package: a step that was not tried is a failure of nothing and is said on the last line
    ("rattle/tests/windows/build/build_check.ps1", "return 'SKIP: needs -Other DIR", "return 'needs -Other DIR",
     "test_windows_package_workflow", "test_a_step_that_was_not_tried_is_said_on_the_last_line_and_never_fails_the_weekly_run"),
    (".github/scripts/windows_package_test.ps1", 'but not tried: $(', 'and: $(',
     "test_windows_package_workflow", "test_a_step_that_was_not_tried_is_said_on_the_last_line_and_never_fails_the_weekly_run"),
    # two steps at once: what each made is noted when its own compiler has ended, and there has to be room for both
    ("stack/cargo-rattle/cargo-rattle",
     '                self.note_made(first[3])\n'
     '                result.append((ended, None))\n'
     '            except BaseException as e:  # told on the main thread\n'
     '                result.append((None, e))\n'
     '\n'
     '        thread = threading.Thread(target=work)\n'
     '        with self.waiting("the %s and the %s" % (first[2], second[2])):\n'
     '            thread.start()\n'
     '            try:\n'
     '                started.wait()\n'
     '                other_command, other_argv, other_kept = self.start_step(second[0], second[1])\n'
     '                other = _prove_exec(other_command, second[1], self.env(), second[2])\n'
     '                self.note_made(second[3])\n'
     '            finally:\n'
     '                thread.join()\n',
     '                result.append((ended, None))\n'
     '            except BaseException as e:  # told on the main thread\n'
     '                result.append((None, e))\n'
     '\n'
     '        thread = threading.Thread(target=work)\n'
     '        with self.waiting("the %s and the %s" % (first[2], second[2])):\n'
     '            thread.start()\n'
     '            try:\n'
     '                started.wait()\n'
     '                other_command, other_argv, other_kept = self.start_step(second[0], second[1])\n'
     '                other = _prove_exec(other_command, second[1], self.env(), second[2])\n'
     '                self.note_made(second[3])\n'
     '            finally:\n'
     '                thread.join()\n'
     '        self.note_made(first[3])\n',
     'test_prove', 'test_what_a_step_made_is_noted_before_the_other_one_ends'),
    ("stack/cargo-rattle/cargo-rattle",
     '                self.note_made(second[3])\n'
     '            finally:\n'
     '                thread.join()\n',
     '            finally:\n'
     '                thread.join()\n'
     '        self.note_made(second[3])\n',
     'test_prove', 'test_what_a_step_made_is_noted_before_the_other_one_ends'),
    ("stack/cargo-rattle/cargo-rattle", '    return _default_threads() >= 2 and left is not None and left >= _TWO_STEPS_MEMORY', '    return True',
     'test_prove', 'test_room_needs_two_processors_and_memory'),
    # --- stack/cargo-rattle: on Windows a step without a folder for temporary files takes 7.6 GB for each worker of `verdict`
    ("stack/cargo-rattle/cargo-rattle", '        env.update(TEMP=temporary, TMP=temporary)', '        env.update(TEMP=temporary)',
     'test_prove', ('test_the_steps_get_a_folder_of_their_own_that_goes_at_the_end', 'test_it_goes_after_a_no_too',
                    'test_the_folder_lies_where_the_sentence_about_the_disk_says_that_it_can_be_put',
                    'test_a_disk_without_sparse_files_and_a_long_path_are_said_too',
                    'test_little_room_for_a_program_is_said_before_it_starts', 'test_more_threads_than_workers_take_no_more_memory',
                    'test_strength_and_the_lsp_worker_give_their_steps_a_folder_too')),
    ("stack/cargo-rattle/cargo-rattle", '        shutil.rmtree(folder, ignore_errors=True)  # a folder that', '        pass  # a folder that',
     'test_prove', ('test_the_steps_get_a_folder_of_their_own_that_goes_at_the_end', 'test_it_goes_after_a_no_too',
                    'test_a_later_run_removes_what_a_killed_one_left_and_nothing_else')),
    ("stack/cargo-rattle/cargo-rattle", '        with tempfile.NamedTemporaryFile(dir=folder):\n            yield folder', '        yield folder',
     'test_prove', 'test_a_later_run_removes_what_a_killed_one_left_and_nothing_else'),
    ("stack/cargo-rattle/cargo-rattle", '                old.rmdir()', '                pass',
     'test_prove', 'test_a_later_run_removes_what_a_killed_one_left_and_nothing_else'),
    ("stack/cargo-rattle/cargo-rattle", 'if time.time() - old.stat().st_mtime > 60:', 'if True:',
     'test_prove', 'test_a_later_run_removes_what_a_killed_one_left_and_nothing_else'),
    ("stack/cargo-rattle/cargo-rattle", 'shutil.disk_usage(folder).free < _FREE_FOR_TABLES', 'shutil.disk_usage(folder).free <= _FREE_FOR_TABLES',
     'test_prove', 'test_little_room_for_a_program_is_said_before_it_starts'),
    ("stack/cargo-rattle/cargo-rattle", '// 2 > _LONGEST_TEMPORARY:', '// 2 >= _LONGEST_TEMPORARY:',
     'test_prove', 'test_a_disk_without_sparse_files_and_a_long_path_are_said_too'),
    ("stack/cargo-rattle/cargo-rattle", 'len(folder.encode("utf-16-le", "surrogatepass")) // 2 >', 'len(folder) >',
     'test_prove', 'test_a_disk_without_sparse_files_and_a_long_path_are_said_too'),
    ("stack/cargo-rattle/cargo-rattle", '    elif not _has_sparse_files(folder):', '    elif False:',
     'test_prove', 'test_a_disk_without_sparse_files_and_a_long_path_are_said_too'),
    ("stack/cargo-rattle/cargo-rattle", '8 * min(threads, _WORKERS_OF_A_VERDICT)', '8 * threads',
     'test_prove', 'test_more_threads_than_workers_take_no_more_memory'),
    ("stack/cargo-rattle/cargo-rattle", '("ok" if why is None else "warning", "Trial proof"', '("ok", "Trial proof"',
     'test_doctor', 'test_a_folder_that_can_not_hold_the_tables_of_a_proof_is_a_warning'),
    ("stack/cargo-rattle/replay-prove-kit.py", 'cargo_rattle._step_environment(temporary)', 'cargo_rattle._step_environment(None)',
     'test_replay_prove_kit', 'test_a_step_on_windows_gets_a_folder_for_temporary_files_that_goes_with_it'),
    # --- stack/cargo-rattle: what a verdict says, and the programs that are started by their full path
    ("stack/cargo-rattle/cargo-rattle", '    if os.name == "nt":  # the system this runs on, not the compiler\'s target\n        _end_job(proc)',
     '    if os.name == "nt":  # the system this runs on, not the compiler\'s target\n        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)',
     'test_windows_programs', 'test_nothing_asks_for_taskkill'),
    ("stack/cargo-rattle/cargo-rattle", '        kit = Kit.load(compiler, sealed=quick)\n    except SystemExit as e:  # die() has the reason', '        kit = Kit.load(compiler)\n    except SystemExit as e:  # die() has the reason',
     'test_prove_floor', 'test_doctor_reads_every_file_and_does_not_trust_the_seal'),
    ("stack/cargo-rattle/cargo-rattle", 'proof = {"state": "proved", "functions": held, "up_to": summary["proved-up-to"]}', 'proof = {"state": "proved", "functions": held}',
     'test_check_watch', 'test_a_count_that_has_functions_up_to_assumptions_says_so'),
    ("stack/cargo-rattle/cargo-rattle", '_prove_json_end(job, wants_json, "proved", 0, assumed=job.assumed, may_lack', '_prove_json_end(job, wants_json, "proved", 0, may_lack',
     'test_prove_json', 'test_a_proof_of_a_program_with_foreign_functions_says_that_it_rests_on_them'),
    # Stop searching PATH on a permission error. Path.is_file() no longer raises it on Python 3.14.
    ("stack/cargo-rattle/cargo-rattle", "        if os.path.isfile(candidate):",
     "        try:\n            regular = stat.S_ISREG(candidate.stat().st_mode)\n"
     "        except PermissionError:\n            return None\n"
     "        except OSError:\n            continue\n"
     "        if regular:",
     'test_which_unreadable', 'test_a_folder_that_cannot_be_searched_is_passed_over'),
    ("stack/cargo-rattle/cargo-rattle", '            refuse_foreign_target(doomed, "cargo rattle clean")', '            pass',
     'test_delete_only_ours', ('test_a_debug_folder_of_the_person_without_our_sign_is_not_deleted', 'test_clean_of_a_named_folder_with_a_file_of_the_person_deletes_nothing',
                               'test_folders_of_those_names_with_anything_else_in_them_stay')),
    ("stack/cargo-rattle/cargo-rattle", '            refuse_foreign_target(doomed.parent, "cargo rattle clean --release", only="release")', '            pass',
     'test_delete_only_ours', ('test_clean_release_of_a_named_folder_with_a_release_folder_of_the_person_deletes_nothing', 'test_a_release_folder_that_cargo_made_is_not_deleted')),
    ("stack/cargo-rattle/cargo-rattle", '            refuse_foreign_folder(self.out, _PROVE_FOLDER_NAMES, _TARGET_SIGNS["prove"], "cargo rattle prove")', '            pass',
     'test_delete_only_ours', ('test_prove_with_a_prove_folder_of_the_person_deletes_nothing', 'test_a_refused_prove_deletes_nothing_from_a_bin_folder_of_the_person_either')),
    # a `prove` that was refused deletes `prove/bin` of the person on its way out
    ("stack/cargo-rattle/cargo-rattle", '        if getattr(self.args, "target_dir", None) and not self.out.is_symlink():', '        self.owns_out = True\n        if getattr(self.args, "target_dir", None) and not self.out.is_symlink():',
     'test_delete_only_ours', 'test_a_refused_prove_deletes_nothing_from_a_bin_folder_of_the_person_either'),
    # a folder `prove` with only a `bin` in it is taken for ours
    ("stack/cargo-rattle/cargo-rattle", ' or not any(sign in names for sign in signs)', '',
     'test_delete_only_ours', 'test_a_refused_prove_deletes_nothing_from_a_bin_folder_of_the_person_either'),
    # `clean` does not know the packages that a build unpacked and the copies of `try`, or takes everything beside them too
    ("stack/cargo-rattle/cargo-rattle", '        elif name in _TARGET_NAMES and os.path.isdir(path):', '        elif False:',
     'test_delete_only_ours', 'test_clean_takes_the_packages_and_the_copies_that_cargo_rattle_put_there'),
    ("stack/cargo-rattle/cargo-rattle", 'all(_TARGET_NAMES[name].fullmatch(entry) for entry in os.listdir(path))', 'True',
     'test_delete_only_ours', 'test_folders_of_those_names_with_anything_else_in_them_stay'),
    # a folder that Cargo built in is taken for ours
    ("stack/cargo-rattle/cargo-rattle", ' and ".cargo-lock" not in inside)', ')',
     'test_delete_only_ours', 'test_a_release_folder_that_cargo_made_is_not_deleted'),
    # a shared object that was there already says nothing of what it does not promise
    ("stack/cargo-rattle/cargo-rattle", '            self.shared_note(final)\n            return True\n', '            return True\n',
     'test_shared', 'test_a_second_build_says_again_what_the_shared_object_does_not_promise'),
    # a pattern in a Cargo workspace's `members` that this Python can't search for ends `try` with a traceback
    ("stack/cargo-rattle/cargo-rattle", '            except (ValueError, NotImplementedError):  # `a**`, `C:/x`', '            except ZeroDivisionError:  # `a**`, `C:/x`',
     'test_try', 'test_a_pattern_that_python_refuses_is_passed_over'),
    ("stack/cargo-rattle/cargo-rattle", '            ours = not inside or (any(sign in inside for sign in _TARGET_SIGNS[name]) and ".cargo-lock" not in inside)', '            ours = True',
     'test_delete_only_ours', ('test_a_debug_folder_of_the_person_without_our_sign_is_not_deleted', 'test_clean_release_of_a_named_folder_with_a_release_folder_of_the_person_deletes_nothing',
                               'test_a_release_folder_that_cargo_made_is_not_deleted')),
    # shards that all ended well and left no result make a green night
    (CI + "free_night.py", ', not gave_way', ', red', "test_free_night", "test_no_shard_without_a_reason_is_red"),
    # the rows of the twenty parts land on one file, and one part is all that the week reads
    (".github/workflows/nightly-packages.yml", 'path: ${{ runner.temp }}/rows-${{ matrix.index }}.jsonl\n', 'path: ${{ runner.temp }}/rows.jsonl\n',
     "test_free_packages", "test_the_rows_of_every_part_reach_the_report_under_a_name_of_their_own"),
    # a part with no package starts Docker for nothing, even when resuming a completed run
    ("tools/packages/crater.py", "    if not entries:", "    if False:",
     "test_crater", ("test_a_part_with_no_package_starts_no_container_and_leaves_an_empty_file",
                     "test_resumption_refuses_an_old_version_without_changing_the_results")),
    # an old result is taken as the verdict on a new version
    ("tools/packages/crater.py", 'expected.get(name) != row["version"]', "False",
     "test_crater.DockerTests", "test_resumption_refuses_an_old_version_without_changing_the_results"),
    # a package update is counted as a change of verdict on the same program
    ("tools/packages/crater.py", 'if x["version"] != y["version"]:', "if False:",
     "test_crater.CompareTests", "test_different_versions_are_named_even_when_they_both_pass"),
    # --- the stream into a volume is the same on every system, and an unpacking that failed is no volume
    ("tools/packages/crater.py", "format=tarfile.GNU_FORMAT", "format=tarfile.PAX_FORMAT", "test_crater",
     "test_the_package_goes_in_through_a_pipe_and_no_host_path_is_mounted"),
    ("tools/packages/crater.py", "    if unpack.returncode != 0:\n", "    if False:\n", "test_crater",
     "test_an_unpacking_that_fails_is_told"),
    # --- the launcher makes everything below it ignore Ctrl+C, as a null handler does
    ("stack/cargo-rattle/windows/launcher.rs", "SetConsoleCtrlHandler(Some(stay), 1);", "SetConsoleCtrlHandler(None, 1);",
     "test_windows_ctrl_c", "test_the_launcher_never_asks_windows_to_ignore_ctrl_c"),
    # --- every reparse point is a link: a project under OneDrive refuses its own target
    ("stack/cargo-rattle/cargo-rattle", "stat.FILE_ATTRIBUTE_REPARSE_POINT and info.st_reparse_tag & 0x20000000)", "stat.FILE_ATTRIBUTE_REPARSE_POINT)",
     "test_reparse_points", "test_a_junction_leads_elsewhere_and_what_onedrive_keeps_does_not"),
    # --- a library that no proved program uses is called proved with no more words, when a program is beside it
    ("stack/cargo-rattle/cargo-rattle", "        self.alone = [name for name in order if name not in used and name not in self.elsewhere]\n", "        self.alone = [name for name in order if not programs]\n",
     "test_prove_alone", ("test_a_library_beside_a_proved_program_that_does_not_use_it_is_named", "test_the_last_line_of_the_json_names_them",
                          "test_the_last_line_keeps_the_three_kinds_of_less_apart")),
    # --- prove waits for ever for the reader of a pipe that lies in the place of its lock file
    ("stack/cargo-rattle/cargo-rattle", "\n                                 | getattr(os, \"O_NONBLOCK\", 0), 0o644)", ", 0o644)",
     "test_prove_lock_pipe", "test_prove_does_not_wait_for_a_pipe_in_the_place_of_its_lock"),
    # --- the toolchain that a project names becomes the default of every other
    ("stack/cargo-rattle/cargo-rattle", "may_be_default=args.name is not None and not args.no_default)", "may_be_default=not args.no_default)",
     "test_toolchain", "test_it_is_used_in_the_project_and_is_no_default"),
    # --- a server that sends a byte now and then holds the command for ever
    ("stack/cargo-rattle/cargo-rattle", "    asking.join(_ANSWER_SECONDS)", "    asking.join()",
     "test_download_limits", "test_a_head_that_comes_byte_by_byte_is_given_up"),
    ("stack/cargo-rattle/cargo-rattle", "            if size < _SLOW_BYTES:", "            if False:",
     "test_download_limits", ("test_a_body_that_comes_byte_by_byte_is_given_up", "test_a_package_is_fetched_with_the_same_limits")),
    # --- a download that the server cuts off is taken as whole, and an index loses its last lines
    ("stack/cargo-rattle/cargo-rattle", "if announced.isdigit() and len(data) < int(announced):", "if False:",
     "test_download_limits", "test_a_download_that_ends_early_is_not_taken"),
    # --- a full disk leaves an empty lock file or a broken archive, or ends a copy in a traceback
    ('stack/cargo-rattle/cargo-rattle', '            with contextlib.suppress(OSError):\n                temp.unlink()\n',
     '            pass\n', 'test_write_plain', 'test_a_new_file_that_cannot_be_written_whole_is_not_left'),
    ("stack/cargo-rattle/cargo-rattle", "if isinstance(error, shutil.Error):  # `copytree`", "if False:  # `copytree`",
     "test_write_plain", "test_a_full_disk_while_vendoring_is_told_and_leaves_no_half_folder"),
    ("stack/cargo-rattle/cargo-rattle", "                    shutil.rmtree(dest, ignore_errors=True)\n", "                    pass\n",
     "test_write_plain", "test_a_full_disk_while_vendoring_is_told_and_leaves_no_half_folder"),
    # --- two commands write at once, or a lock is waited for without a word, or a link in its place is followed
    ("stack/cargo-rattle/cargo-rattle", "fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)\n                held = True", "pass\n                held = True",
     "test_two_at_once", ("test_the_second_waits_and_says_so_and_a_killed_first_holds_nothing", "test_two_adds_at_once_keep_both_entries")),
    ("stack/cargo-rattle/cargo-rattle", "if began and time.monotonic()", "if False and time.monotonic()",
     "test_two_at_once", "test_the_second_waits_and_says_so_and_a_killed_first_holds_nothing"),
    ("stack/cargo-rattle/cargo-rattle", "if name not in _HELD and not", "if not",
     "test_two_at_once", "test_one_process_takes_its_own_lock_again"),
    ("stack/cargo-rattle/cargo-rattle", "    @_in_turn\n    def steps(", "    def steps(",
     "test_two_at_once", "test_every_step_that_writes_into_target_takes_the_lock"),
    ("stack/cargo-rattle/cargo-rattle", "@_one_change_at_a_time(lambda args: \".\")\ndef cmd_add_any(", "def cmd_add_any(",
     "test_two_at_once", ("test_two_adds_at_once_keep_both_entries", "test_every_command_that_changes_the_manifest_takes_the_lock")),
    ("stack/cargo-rattle/cargo-rattle", "root = find_workspace_root(folder) if (folder / MANIFEST).is_file() else None",
     "found = locate(folder); root = found[0].root if found else None",
     "test_two_at_once", "test_add_does_not_judge_the_workspace_to_find_the_lock"),
    ("stack/cargo-rattle/cargo-rattle", '".git", ".cargo-rattle-lock"}', '".git"}',
     "test_two_at_once", "test_a_lock_file_that_a_killed_command_left_is_not_packed"),
    # --- a `requires` with another `from` than the entry is taken
    ("stack/cargo-rattle/cargo-rattle", "if wanted is None or listed is None or wanted == listed:", "if True:",
     "test_two_at_once", ("test_another_from_stops_the_build_and_lock_and_names_both", "test_lock_locked_stops_too")),
    ("stack/cargo-rattle/cargo-rattle", '("package", "from", "path") if', '("package", "path") if',
     "test_two_at_once", ("test_the_same_from_or_none_is_taken", "test_another_from_stops_the_build_and_lock_and_names_both")),
    # --- the note on ignored files is lost, or the folder's own settings choose a program that Git starts
    ("stack/cargo-rattle/cargo-rattle", "    if hidden:  # a file with a password", "    if False:  # a file with a password",
     "test_pack_ignored", ("test_the_note_names_the_files_that_git_ignores_and_only_them", "test_no_program_that_the_folder_s_settings_name_is_started")),
    ("stack/cargo-rattle/cargo-rattle", '"-c", "core.fsmonitor=false", ', "",
     "test_pack_ignored", "test_no_program_that_the_folder_s_settings_name_is_started"),
    ("stack/cargo-rattle/cargo-rattle", ', "GIT_ALLOW_PROTOCOL": "none"}', "}",
     "test_pack_ignored", "test_git_fetches_nothing_that_is_missing_in_the_folder"),
    # --- `pack` makes an archive with a version that `add` refuses
    ("stack/cargo-rattle/cargo-rattle", '    if not _VERS.fullmatch(version):  # the form that `add` takes too', '    if False:  # the form',
     'test_pack_version', 'test_a_version_that_add_refuses_is_refused_too'),
    # --- `pack` in src/ asks for a Rattle.json that the parent has
    ("stack/cargo-rattle/cargo-rattle", '        above = package_root(folder.resolve())\n', '        above = None\n',
     'test_pack_version', 'test_started_in_src_pack_and_publish_name_the_folder_of_the_package'),
    # --- a checkout gives CRLF proof files, or the refusal does not say what to do
    ("stack/cargo-rattle/cargo-rattle", 'files.append((attributes, GITATTRIBUTES))', 'pass',
     'test_line_ends', 'test_new_and_init_keep_antt_and_rt_files_at_lf'),
    ("stack/cargo-rattle/cargo-rattle", '    if not attributes.exists() and not attributes.is_symlink():', '    if True:',
     'test_line_ends', 'test_init_leaves_a_gitattributes_that_is_there'),
    ("stack/cargo-rattle/cargo-rattle", '+?\\.antt):\\d+', '+?\\.(?:antt|rt)):\\d+',
     'test_line_ends', 'test_no_help_for_another_error_or_another_file'),
    ("stack/cargo-rattle/cargo-rattle", '        for line in crlf_antt_help(said, self.project.folder):\n', '        for line in ():\n',
     'test_line_ends', 'test_build_and_check_print_the_help_too'),
    ("stack/cargo-rattle/cargo-rattle", '            for line in crlf_antt_help("\\n".join(self.shown(t) for t in text), self.project.folder):  # not the copy\n', '            for line in ():\n',
     'test_prove', 'test_the_command_for_a_crlf_antt_file_turns_the_users_file_and_prove_goes_on'),
    # --- the refusal does not say how large the proof kit's download is and what it takes unpacked
    ("stack/cargo-rattle/cargo-rattle", '    return "Download %s (604 MB, 3.3 GB unpacked) from %s', '    return "Download %s from %s',
     "test_prove", ("test_a_package_without_a_kit_is_refused", "test_the_download_of_the_kit_is_the_one_of_the_compiler_s_version")),
    # --- a `clean` that cannot remove a folder ends with its locks still open
    ("stack/cargo-rattle/cargo-rattle", '            for file in filter(None, held):  # or a caller that lives on keeps them\n                file.close()\n', '',
     "test_first_week", "test_it_says_which_folder_and_what_to_do"),
    # --- `--recheck` says nothing on a computer that is short of the memory one of its steps needs
    ("stack/cargo-rattle/cargo-rattle", '            _check_recheck_memory(wants_json)\n', '            pass\n',
     "test_prove_recheck", ("test_short_of_memory_it_says_so_and_goes_on", "test_with_no_way_past_it_starts_nothing",
                            "test_a_plain_prove_is_not_called_light_where_its_tables_take_memory")),
    # --- `--recheck` refuses a computer whose page file or swap could still give the memory
    ("stack/cargo-rattle/cargo-rattle", '    if most is not None and most < need:\n', '    if now < need:\n',
     "test_prove_recheck", ("test_short_of_memory_it_says_so_and_goes_on",
                            "test_a_plain_prove_is_not_called_light_where_its_tables_take_memory")),
    # --- a step of `strength` or of the `lsp` worker gets no TEMP on Windows, or `--recheck` calls a plain `prove` light where its tables take memory
    ("stack/cargo-rattle/cargo-rattle", '_step_environment(str(self.out) if IS_WINDOWS else None)', '_step_environment(None)',
     "test_prove", ("test_strength_and_the_lsp_worker_give_their_steps_a_folder_too",)),
    ("stack/cargo-rattle/cargo-rattle", '_step_environment(str(self.args.editor_target) if IS_WINDOWS else None)', '_step_environment(None)',
     "test_prove", ("test_strength_and_the_lsp_worker_give_their_steps_a_folder_too",)),
    ("stack/cargo-rattle/cargo-rattle", '"" if _tables_in_memory(_default_threads()) else ', '',
     "test_prove_recheck", ("test_a_plain_prove_is_not_called_light_where_its_tables_take_memory",)),
    # --- `status` takes a function as proved without a list of names from the compiler, or a `use` of anything that is no piece
    ("stack/cargo-rattle/cargo-rattle", 'why_not_seen = "the proof record has no list of named functions from the compiler"', 'why_not_seen = None',
     "test_status",
     ('test_with_no_list_from_the_compiler_no_function_is_reported_proved', 'test_legacy_null_names_are_not_function_proof_evidence')),
    ("stack/cargo-rattle/cargo-rattle", '"named": None if any(v is None for v in lists.values()) else lists}', '"named": {c: v or [] for c, v in lists.items()}}',
     "test_status", ("test_with_no_list_from_the_compiler_no_function_is_reported_proved",)),
    ("stack/cargo-rattle/cargo-rattle", "(0|[1-9][0-9]*)", ".*",
     "test_split_status_names", ("test_dedup_and_scope",)),
    # --- on Windows the refusal does not say which download brings the proof kit, or what to do with another one's
    ("stack/cargo-rattle/cargo-rattle", '                    "anything. %s, or prove on Linux" % (file, _windows_kit_fix(compiler.exe.parent)))', '                    "anything%s, or prove on Linux" % (file, ""))',
     'test_prove', ("test_a_package_without_a_kit_is_refused", "test_the_download_of_the_kit_is_the_one_of_the_compiler_s_version")),
    ("stack/cargo-rattle/cargo-rattle", '    where = ("%s/tag/v%s" % (_RELEASES_URL, version)) if version else', '    where = ("%s" % _RELEASES_URL) if version else',
     'test_prove', 'test_the_download_of_the_kit_is_the_one_of_the_compiler_s_version'),
    ("stack/cargo-rattle/cargo-rattle", '% (folder, compiler.exe, _other_kit_fix(compiler.exe.parent, data.get("commit"))))', '% (folder, compiler.exe, ""))',
     'test_prove', 'test_a_kit_of_another_version_says_both_commits_and_what_to_do'),
    # --- on Windows `clean` removes the lock it holds, as the long form of the folder is another path
    ("stack/cargo-rattle/cargo-rattle", "        elif path.name != lock.name:\n", "        elif path != lock:\n",
     "test_clean_lock", "test_the_lock_stays_when_the_folder_is_spelled_another_way"),
    # --- a Rattle.json that PowerShell wrote is not readable
    ("stack/cargo-rattle/cargo-rattle", 'raw.decode("utf-8-sig")', 'raw.decode("utf-8")',
     "test_text_encodings", "test_a_manifest_that_powershell_wrote_is_read"),
    # --- a file of an unpacked package is read without a look at what it is and how long
    ("stack/cargo-rattle/cargo-rattle", "all(read_regular(p, len(want[k])) == want[k] for k, p in have.items())", "all(not p.is_symlink() and p.read_bytes() == want[k] for k, p in have.items())",
     "test_unpacked_package", ("test_a_pipe_in_the_place_of_a_file_does_not_stop_the_build", "test_a_file_is_read_no_further_than_the_one_of_the_archive_is_long")),
    # --- the search for doc tests goes round a circle of module lines for ever
    ("stack/cargo-rattle/cargo-rattle", "        if real in seen:\n            continue\n        seen.add(real)\n", "        seen.add(real)\n",
     "test_doc_tests", "test_a_module_line_that_leads_back_to_a_file_does_not_read_it_again"),
    # --- a header in a tar decides how much is read into memory
    # The bound is raised, not removed: without one, Python 3.14.4 stops the test of a header of 2**70 bytes with an
    # OverflowError that older and newer Pythons do not raise, and a second test fails there.
    ("stack/cargo-rattle/cargo-rattle", "if self.type in extras and not 0 <= self.size <= MOST_FILE:",
     "if self.type in extras and not 0 <= self.size <= 4 * MOST_FILE:",
     "test_toolchain_headers", "test_a_header_of_two_mebibytes"),
    # --- a manifest that is no plain file or has no end is read all the same; JSON that nests too deeply ends in a traceback
    ("stack/cargo-rattle/cargo-rattle", "    if stat.S_ISREG(os.stat(path).st_mode):\n        with open(path, \"rb\") as f:\n            data = f.read(MOST_MANIFEST + 1)", "    if True:\n        with open(path, \"rb\") as f:\n            data = f.read(MOST_MANIFEST + 1)",
     "test_manifest_reading", ("test_a_pipe_in_place_of_a_manifest_is_not_read", "test_a_pipe_in_place_of_a_dependencys_manifest_is_a_problem_of_that_package", "test_proof_status_does_not_wait_for_a_pipe")),
    ("stack/cargo-rattle/cargo-rattle", "        if len(data) <= MOST_MANIFEST:\n            return data", "        return data",
     "test_manifest_reading", "test_a_manifest_over_the_limit_is_not_read"),
    ("stack/cargo-rattle/cargo-rattle", "    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as error:", "    except (urllib.error.URLError, OSError, ValueError) as error:",
     "test_broken_input", "test_a_server_that_breaks_off_or_does_not_speak_http"),
    # one odd record of the index ends the whole weekly fetch
    ("tools/packages/crater.py", "        if wrong:\n", "        if False:\n",
     "test_crater", "test_an_odd_record_costs_one_package_and_not_the_run"),
    # the words of a package reach the public summary as they are
    ("tools/packages/crater.py", '(len(v), clean(k), ', '(len(v), k, ',
     "test_crater", "test_the_words_of_a_package_make_no_markup_in_the_report"),
    ("tools/packages/crater.py", '(clean(cx), clean(cy))', '(cx, cy)',
     "test_crater", "test_the_words_of_a_package_make_no_markup_in_the_report"),
    # a run of a pull request, or one by hand with a few names, becomes the baseline of the week
    (".github/workflows/nightly-packages.yml", "--event schedule ", "",
     "test_free_packages", "test_the_week_compares_with_the_last_run_and_keeps_numbers_only_of_a_whole_run"),
    # tee hides what the sum of the night answers
    (".github/workflows/nightly-fuzz.yml", "        shell: bash    # with pipefail", "        # with pipefail",
     "test_free_night", "test_a_command_whose_answer_goes_through_a_pipe_runs_with_pipefail"),
    # the summary of a night names the seeds of a difference
    ("tools/ci/free_night.py", "seeds {r['first_seed']} to {int(r['first_seed']) + r['seeds'] - 1}\" for r in rows", "seeds\" for r in rows",
     "test_free_night", "test_a_difference_is_red_names_its_seeds_and_keeps_no_program"),
    # the program of a difference stays on the runner
    (".github/workflows/nightly-fuzz.yml", "        if-no-files-found: ignore\n\n  # The summary of the night",
     "        if-no-files-found: ignore\n      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2\n        with:\n          name: fuzz-found-${{ matrix.index }}\n          path: ${{ runner.temp }}/out/found\n\n  # The summary of the night",
     "test_free_night", "test_no_program_of_a_difference_leaves_the_runner"),
    ("stack/cargo-rattle/cargo-rattle", "self.exe, self.std = Path(os.path.abspath(exe)), Path(os.path.abspath(std))", "self.exe, self.std = Path(exe), Path(std)",
     'test_compiler_path', ('test_a_relative_compiler_option_is_the_file_that_was_named', 'test_a_relative_rattle_compiler_is_the_file_that_was_named', 'test_a_relative_rattle_std_is_the_folder_that_was_named')),
    # --- a proof keeps the target folder until its record is written: the lock is the file that has the name, it is looked at again, and `clean` waits for it
    ("stack/cargo-rattle/cargo-rattle", "        return (there.st_ino, there.st_dev) == (held.st_ino, held.st_dev)\n", "        return True\n",
     "test_prove_two_runs", ("test_a_run_that_lost_its_folder_to_another_says_no", "test_a_second_run_is_refused_also_once_the_lock_file_is_gone",
      "test_another_project_at_the_same_path_is_not_kept_out", "test_the_first_run_never_says_proved_over_the_program_of_another_text",
      "test_without_a_second_lock_other_numbers_end_the_run_with_a_sentence_that_names_the_way_out")),
    ("stack/cargo-rattle/cargo-rattle", "            if self.holds_lock():\n                return\n", "            if True:\n                return\n",
     "test_prove_two_runs", ("test_a_file_that_loses_its_name_before_it_is_locked_is_replaced_by_one_that_is_locked", "test_a_name_that_is_taken_every_time_ends_the_run_with_a_sentence",
      "test_a_file_system_with_other_numbers_for_the_name_rests_on_the_second_lock", "test_a_run_that_rests_on_the_second_lock_keeps_another_run_out",
      "test_without_a_second_lock_other_numbers_end_the_run_with_a_sentence_that_names_the_way_out")),
    ("stack/cargo-rattle/cargo-rattle", "        self.check_lock()  # the last look: all that the record says was read before it\n", "",
     "test_prove_two_runs", "test_a_run_whose_lock_was_removed_says_no_even_if_it_is_alone"),
    ("stack/cargo-rattle/cargo-rattle", "    if not all(map(_lock_alone, held)):\n", "    if False:\n",
     "test_prove_two_runs", ("test_clean_takes_no_folder_from_a_proof",
                              "test_on_windows_a_proof_that_begins_while_clean_works_is_refused", "test_a_run_that_rests_on_the_second_lock_keeps_another_run_out")),
    ("stack/cargo-rattle/cargo-rattle", "        self.check_own()\n", "        pass\n",
     "test_prove_two_runs", ("test_a_run_whose_lock_was_removed_says_no_even_if_it_is_alone", "test_a_run_whose_theorem_an_older_one_has_written_over_says_no",
      "test_a_run_with_a_file_of_an_older_one_in_its_folder_says_no")),
    ("stack/cargo-rattle/cargo-rattle", '        if self.holds_lock():\n            shutil.rmtree(self.out / "bin"', '        if True:\n            shutil.rmtree(self.out / "bin"',
     "test_prove_two_runs", "test_a_run_that_lost_its_folder_to_another_says_no"),
    ("stack/cargo-rattle/cargo-rattle", "                if not _lock_alone(self.outer_lock):\n                    raise BlockingIOError\n", "                if False:\n                    raise BlockingIOError\n",
     "test_prove_two_runs", ("test_a_home_whose_file_system_has_no_locks_keeps_nobody_from_proving", "test_a_second_run_is_refused_also_once_the_lock_file_is_gone",
      "test_clean_takes_no_folder_from_a_proof")),
    # --- only a lock that somebody else holds is told as one: any other error of the lock is told as what it is
    ("stack/cargo-rattle/cargo-rattle", "            except BlockingIOError:\n                self.lock.close()\n", "            except OSError:\n                self.lock.close()\n",
     "test_prove_two_runs", "test_a_target_folder_that_cannot_be_locked_is_not_said_to_be_in_use"),
    ("stack/cargo-rattle/cargo-rattle", "        if not isinstance(e, BlockingIOError):", "        if False:",
     "test_check_watch", "test_a_file_system_without_locks_is_not_said_to_have_another_watch"),
    # --- where the numbers of a file name are not those of the open file, the run rests on the second lock, and without one it says how to go on
    ("stack/cargo-rattle/cargo-rattle", "                self.names_unreliable = True\n                return\n", "                return\n",
     "test_prove_two_runs", ("test_a_file_system_with_other_numbers_for_the_name_rests_on_the_second_lock", "test_a_run_that_rests_on_the_second_lock_keeps_another_run_out")),
    ("stack/cargo-rattle/cargo-rattle", "        if self.lock is None or self.names_unreliable:\n", "        if self.lock is None:\n",
     "test_prove_two_runs", ("test_a_file_system_with_other_numbers_for_the_name_rests_on_the_second_lock", "test_a_run_that_rests_on_the_second_lock_keeps_another_run_out")),
    ("stack/cargo-rattle/cargo-rattle", "            if self.outer_lock is not None and tries == _LOCK_TRIES:\n", "            if tries == _LOCK_TRIES:\n",
     "test_prove_two_runs", ("test_a_name_that_is_taken_every_time_ends_the_run_with_a_sentence", "test_without_a_second_lock_other_numbers_end_the_run_with_a_sentence_that_names_the_way_out")),
    ("stack/cargo-rattle/cargo-rattle", 'or name a folder on a local disk with --target-dir" % (self.target', 'or name a folder on a local disk" % (self.target',
     "test_prove_two_runs", ("test_a_name_that_is_taken_every_time_ends_the_run_with_a_sentence", "test_without_a_second_lock_other_numbers_end_the_run_with_a_sentence_that_names_the_way_out")),
    # --- `prove` gives a crate the crates that `build` gives it: the crates of its kind first, then its deps, each once
    ('stack/cargo-rattle/cargo-rattle', 'for name in (at, place):', 'for name in (at,):', 'test_project_links', ('test_folders_of_links_that_change_places_give_another_hash', 'test_folders_that_link_to_each_other_are_walked_once', 'test_links_that_change_places_give_another_hash')),
    ('stack/cargo-rattle/cargo-rattle', 'while at.as_posix() not in told:', 'while at.as_posix() != ".":', 'test_project_links', 'test_a_deep_folder_is_looked_at_once'),
    ('.github/scripts/contracts.py', 'CLAUSES = ORDERED + ("canceled", "panics_only_if", "spec", "total_if")', 'CLAUSES = ORDERED', 'test_contracts', ('test_a_clause_under_another_name_is_a_row', 'test_a_weakening_in_each_form_is_risky', 'test_a_function_that_only_moved_or_was_renamed_is_still_no_row', 'test_one_function_that_left_explains_only_one_that_turned_up')),
    ('.github/scripts/contracts.py', 'return toks[i][0] in CLAUSES and (after in ("{", "*") or is_word(after[:1] or " "))', 'return toks[i][0] in CLAUSES', 'test_contracts', 'test_the_words_of_clauses_in_other_places_say_nothing'),
    ('.github/scripts/contracts.py', 'marks = result.items.setdefault("scope " + qualified("the whole file"), {})', 'marks = pending', 'test_contracts', ('test_a_mark_or_a_ghost_does_not_leave_with_its_file', 'test_a_weakening_in_each_form_is_risky', 'test_total_cannot_cover_a_changed_condition_a_lost_clause_or_an_inherited_default')),
    ('.github/scripts/contracts.py', 'if declared != declaration or tokens != now:', 'if False:', 'test_contracts',
     ('test_a_ghost_with_a_plain_value_is_compared_as_a_note', 'test_a_weakening_in_each_form_is_risky', 'test_a_ghost_value_is_not_a_moved_declaration_with_the_same_words')),
    ('.github/scripts/contracts.py', '        else:\n            rows.append(Row(UNKNOWN if declared else NOTE, "ghost removed"',
     '        elif False:\n            rows.append(Row(UNKNOWN if declared else NOTE, "ghost removed"', 'test_contracts',
     ('test_a_mark_or_a_ghost_does_not_leave_with_its_file', 'test_a_weakening_in_each_form_is_risky', 'test_a_ghost_that_stayed_put_cannot_account_for_one_that_went',
      'test_each_new_copy_accounts_for_only_one_move', 'test_a_ghost_value_is_not_a_moved_declaration_with_the_same_words')),
    ('.github/scripts/contracts.py', '            places.pop()', '            pass', 'test_contracts', 'test_each_new_copy_accounts_for_only_one_move'),
    ('.github/scripts/contracts.py', 'for path, line in places:', 'for path, line in ():', 'test_contracts',
     ('test_a_new_impl_value_shows_what_replaced_the_default', 'test_each_new_copy_accounts_for_only_one_move')),
    ('.github/scripts/contracts.py', '                self.links.append(path)  #', '                pass  #', 'test_contracts', 'test_a_symbolic_link_is_not_read'),
    ('.github/scripts/contracts.py', '    sigs_old = Counter(moved_signature(v[0]) for v in gone.values())', '    sigs_old = Counter(moved_signature(v[0]) for v in old.fns.values())', 'test_contracts', ('test_each_new_function_is_a_row_though_an_old_one_that_stays_looks_the_same',)),
    ('.github/scripts/contracts.py', '            sigs_old[moved_signature(fn)] -= 1  # each function', '            pass  # each function', 'test_contracts', ('test_one_function_that_left_explains_only_one_that_turned_up',)),
    ('.github/scripts/contracts.py', '                if hits or (crate, row.subject) in missed or row.path.endswith(READ_SPECS):', '                if hits or (crate, row.subject) in missed:', 'test_contracts', 'test_what_the_compiler_itself_reads_needs_no_citation'),
    ('.github/scripts/contracts.py', '        if any(sum(1 for a, c in group if c is it) >= MAX_ATOMS', '        if False and any(sum(1 for a, c in group if c is it) >= MAX_ATOMS', 'test_contracts', 'test_a_weakening_in_each_form_is_risky'),
    ('.github/scripts/contracts.py', '        if kind.rstrip("*") not in ORDERED and len(rows) == first and len(olds)', '        if False and kind.rstrip("*") not in ORDERED and len(rows) == first and len(olds)', 'test_contracts', 'test_a_clause_under_another_name_is_a_row'),
    ('.github/scripts/contracts.py', 'elif key[1].startswith("scope ") and set(fn.marks) & STRONG_MARKS:', 'elif False:', 'test_contracts', 'test_a_mark_or_a_ghost_does_not_leave_with_its_file'),
    ('.github/scripts/contracts.py', '            while j < n and (starts_clause(toks, j) or other_clause(toks, j)):\n                kind = toks[j][0]', '            while j < n and toks[j][0] in ORDERED:\n                kind = toks[j][0]', 'test_contracts', ('test_a_clause_under_another_name_is_a_row', 'test_a_weakening_in_each_form_is_risky',
      'test_a_ghost_clause_first_in_the_list', 'test_the_clauses_after_a_ghost_or_a_for_clause_are_read', 'test_a_function_that_only_moved_or_was_renamed_is_still_no_row', 'test_one_function_that_left_explains_only_one_that_turned_up')),
    ('.github/scripts/contracts.py', '                    elif toks[m][0] == ">" and toks[m - 1][0] not in ("-", "="):', '                    elif toks[m][0] == ">":', 'test_contracts', 'test_a_weakening_in_each_form_is_risky'),
    ('.github/scripts/contracts.py', '            elif k < n and toks[k][0] == "=":  # `ghost x = value;`', '            elif False:  # `ghost x = value;`', 'test_contracts', 'test_a_ghost_with_a_plain_value_is_compared_as_a_note'),
    ('.github/scripts/contracts.py', '        if movable[(name, toks)] > 0:\n            movable[(name, toks)] -= 1\n            continue', '        if any(n == name for (n, _) in movable):\n            continue', 'test_contracts', ('test_a_moved_axiom_shows_nothing_unless_it_says_something_else', 'test_an_allowed_axiom_with_another_statement_is_a_new_axiom', 'test_an_axiom_named_as_one_of_another_crate_is_added')),
    ('.github/scripts/contracts.py', '        kind = "axiom changed" if before else "axiom added"', '        kind = "axiom added"', 'test_contracts', 'test_an_allowed_axiom_with_another_statement_is_a_new_axiom'),
    ("stack/cargo-rattle/cargo-rattle", '        names = first + [d for d in crate.deps if d not in first]', '        names = ["core"] + [d for d in crate.deps if d != "core"]',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_a_crate_of_the_kit_beyond_them_sees_it_after_them", "test_a_crate_that_names_them_sees_each_once_and_in_the_same_order", "test_a_library_sees_alloc_and_a_program_does_not_name_it", "test_a_library_that_names_only_core_sees_core_std_and_alloc_as_in_a_build", "test_a_program_sees_core_and_std_and_what_it_names", "test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package", "test_the_two_give_the_same_crates_for_every_kind_and_for_deps_that_name_none_some_or_all_of_them")),
    ("stack/cargo-rattle/cargo-rattle", '        first = ["core"] + [c for c in reversed(self.kit.library) if c in usual and c != "core"]', '        first = ["core"] + [c for c in reversed(self.kit.library) if c in _STD_PROGRAM and c != "core"]',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_a_crate_of_the_kit_beyond_them_sees_it_after_them", "test_a_library_sees_alloc_and_a_program_does_not_name_it", "test_a_library_that_names_only_core_sees_core_std_and_alloc_as_in_a_build", "test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package", "test_the_two_give_the_same_crates_for_every_kind_and_for_deps_that_name_none_some_or_all_of_them")),
    ("stack/cargo-rattle/cargo-rattle", '        first = ["core"] + [c for c in reversed(self.kit.library) if c in usual and c != "core"]', '        first = ["core"] + [c for c in reversed(self.kit.library) if c in _STD_NEEDED and c != "core"]',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_them_sees_each_once_and_in_the_same_order", "test_a_library_sees_alloc_and_a_program_does_not_name_it", "test_a_program_gets_them_in_both_of_its_theorems_and_in_its_bodies", "test_a_program_sees_core_and_std_and_what_it_names", "test_the_two_give_the_same_crates_for_every_kind_and_for_deps_that_name_none_some_or_all_of_them")),
    ("stack/cargo-rattle/cargo-rattle", '        names = first + [d for d in crate.deps if d not in first]', '        names = [d for d in crate.deps if d not in first] + first',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_a_crate_of_the_kit_beyond_them_sees_it_after_them", "test_a_crate_that_names_them_sees_each_once_and_in_the_same_order", "test_a_program_sees_core_and_std_and_what_it_names", "test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package")),
    ("stack/cargo-rattle/cargo-rattle", '        names = first + [d for d in crate.deps if d not in first]', '        names = first + list(crate.deps)',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_them_sees_each_once_and_in_the_same_order", "test_a_library_that_names_only_core_sees_core_std_and_alloc_as_in_a_build", "test_a_program_gets_them_in_both_of_its_theorems_and_in_its_bodies", "test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package", "test_the_two_give_the_same_crates_for_every_kind_and_for_deps_that_name_none_some_or_all_of_them")),
    ("stack/cargo-rattle/cargo-rattle", '        wanted = list(self.libraries()) if self.compiler.windows else list(usual)', '        wanted = list(self.libraries()) if self.compiler.windows else list(usual) + ["heap"]',
     "test_prove_neighbors test_prove", ("test_the_two_give_the_same_crates_for_every_kind_and_for_deps_that_name_none_some_or_all_of_them")),
    ("stack/cargo-rattle/cargo-rattle", '        names = first + [d for d in crate.deps if d not in first]', '        names = first + ["heap"] + [d for d in crate.deps if d not in first]',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_a_crate_of_the_kit_beyond_them_sees_it_after_them", "test_a_crate_that_names_them_sees_each_once_and_in_the_same_order", "test_a_library_sees_alloc_and_a_program_does_not_name_it", "test_a_library_that_names_only_core_sees_core_std_and_alloc_as_in_a_build", "test_a_program_gets_them_in_both_of_its_theorems_and_in_its_bodies", "test_a_program_sees_core_and_std_and_what_it_names", "test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package", "test_the_two_give_the_same_crates_for_every_kind_and_for_deps_that_name_none_some_or_all_of_them")),
    ("stack/cargo-rattle/cargo-rattle", '        first = ["core"] + [c for c in reversed(self.kit.library) if c in usual and c != "core"]', '        first = ["core"] + [c for c in self.kit.library if c in usual and c != "core"]',
     "test_prove_neighbors test_prove", ("test_a_crate_that_names_a_crate_of_the_kit_beyond_them_sees_it_after_them", "test_a_crate_that_names_another_gets_its_contracts_and_comes_after_it", "test_a_crate_that_names_them_sees_each_once_and_in_the_same_order", "test_a_library_runs_the_steps_of_the_rules_in_order", "test_a_library_that_names_only_core_sees_core_std_and_alloc_as_in_a_build", "test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package")),
    # --- the key of a build holds what the compiler is (its sums and its version line), not only its path, size and time
    ("stack/cargo-rattle/cargo-rattle", '        parts.append("version %s" % facts["version"])\n', '        pass\n',
     'test_compiler_identity', ('test_a_compiler_that_tells_another_version_or_commit_builds_again',)),
    ("stack/cargo-rattle/cargo-rattle", '        parts.append("sha256 %s %s" % (facts["exe"], facts["std"]))\n', '        parts.append("sha256 %s %s" % ("", facts["std"]))\n',
     'test_compiler_identity', ('test_a_compiler_of_the_same_path_size_and_time_but_other_bytes_builds_again',)),
    ("stack/cargo-rattle/cargo-rattle", '        parts.append("sha256 %s %s" % (facts["exe"], facts["std"]))\n', '        parts.append("sha256 %s %s" % (facts["exe"], ""))\n',
     'test_compiler_identity', ('test_a_library_of_the_same_path_size_and_time_but_other_bytes_builds_again', 'test_each_other_file_of_std_that_changes_alone_builds_again')),
    ("stack/cargo-rattle/cargo-rattle", '        return sorted(path for path in std.iterdir() if path.is_file())\n', '        return sorted(path for path in std.iterdir() if path.name == "std.rti")\n',
     'test_compiler_identity', ('test_each_other_file_of_std_that_changes_alone_builds_again', 'test_the_sums_are_kept_for_an_old_compiler_and_read_anew_when_it_changes')),
    ("stack/cargo-rattle/cargo-rattle", '        if key[3] == 0 or max(key[1:3]) >= time.time_ns() - _COMPILER_FACTS_AGE_NS:\n', '        if key[3] == 0:\n',
     'test_compiler_identity', ('test_a_compiler_that_tells_another_version_or_commit_builds_again', 'test_a_young_compiler_is_not_kept')),
    ("stack/cargo-rattle/cargo-rattle", 'and data["keys"] == keys\n', 'and True\n',
     'test_compiler_identity', ('test_the_sums_are_kept_for_an_old_compiler_and_read_anew_when_it_changes',)),
    ("stack/cargo-rattle/cargo-rattle", '    facts = {"version": _compiler_version(exe)}\n', '    facts = {"version": ""}\n',
     'test_compiler_identity', ('test_a_compiler_that_tells_another_version_or_commit_builds_again',)),
    # --- a file in specs/, lemmas/ or proofs/ that is no .antt file is left out and said once, and a source is no such file
    ("stack/cargo-rattle/cargo-rattle", '                        if name.endswith(_PROVE_SOURCES):  # crates.bzl takes it as a source, and it is no proof\n', '                        if True:  # crates.bzl takes it as a source, and it is no proof\n',
     "test_prove_strays", ("test_a_hidden_file_is_named_and_the_litter_of_a_file_manager_is_not", "test_a_name_that_is_close_to_a_module_has_a_hint_and_comes_first", "test_a_name_with_control_characters_is_shown_as_text", "test_a_note_changes_no_input_that_status_and_the_cache_compare", "test_a_note_in_specs_and_proofs_is_left_out_and_said_once_with_its_name", "test_at_most_five_names_then_and_n_more", "test_json_has_a_line_of_its_own_for_what_was_left_out", "test_json_names_at_most_fifty_and_counts_all", "test_names_that_differ_only_in_case_are_refused", "test_only_litter_gives_no_line", "test_two_crates_with_notes_give_one_line_for_the_run")),
    ("stack/cargo-rattle/cargo-rattle", '        self.tell_left_out()\n', '',
     "test_prove_strays", ("test_a_folder_that_is_named_like_a_module_is_said_not_to_be_one", "test_a_hidden_file_is_named_and_the_litter_of_a_file_manager_is_not", "test_a_name_that_is_close_to_a_module_has_a_hint_and_comes_first", "test_a_name_with_control_characters_is_shown_as_text", "test_a_note_in_specs_and_proofs_is_left_out_and_said_once_with_its_name", "test_at_most_five_names_then_and_n_more", "test_json_has_a_line_of_its_own_for_what_was_left_out", "test_json_names_at_most_fifty_and_counts_all", "test_two_crates_with_notes_give_one_line_for_the_run")),
    ("stack/cargo-rattle/cargo-rattle", '    if ".antt" in name.lower():\n        return "not read: a module\'s name ends in exactly .antt"', '    if False:\n        return "not read: a module\'s name ends in exactly .antt"',
     "test_prove_strays", ("test_a_name_that_is_close_to_a_module_has_a_hint_and_comes_first", "test_json_has_a_line_of_its_own_for_what_was_left_out")),
    ("stack/cargo-rattle/cargo-rattle", 'ordered = sorted(strays, key=lambda item: (item[1] is None, item[0]))', 'ordered = sorted(strays, key=lambda item: item[0])',
     "test_prove_strays", "test_a_name_that_is_close_to_a_module_has_a_hint_and_comes_first"),
    ("stack/cargo-rattle/cargo-rattle", '_PROVE_STRAY_NAMES = 5 ', '_PROVE_STRAY_NAMES = 50 ',
     "test_prove_strays", "test_at_most_five_names_then_and_n_more"),
    ("stack/cargo-rattle/cargo-rattle", '    if name.lower() in _PROVE_LITTER:\n            return\n', '    if False:\n            return\n',
     "test_prove_strays", ("test_a_hidden_file_is_named_and_the_litter_of_a_file_manager_is_not", "test_only_litter_gives_no_line")),
    ("stack/cargo-rattle/cargo-rattle", '                    if folded.setdefault(taken, where) != where:', '                    if False:',
     "test_prove_strays", ("test_names_that_differ_only_in_case_are_refused", "test_two_modules_that_differ_only_in_case_are_refused")),
    ("stack/cargo-rattle/cargo-rattle", '                        if folder != "src" and stray_hint(name, True):\n', '                        if False:\n',
     "test_prove_strays", ("test_a_folder_that_is_named_like_a_module_is_said_not_to_be_one", "test_json_has_a_line_of_its_own_for_what_was_left_out")),
    ("stack/cargo-rattle/cargo-rattle", 'self.strays.append((self.path(path) + ("/" if is_folder else ""), stray_hint(name, is_folder)))', 'self.strays.append((q(self.path(path)), stray_hint(name, is_folder)))',
     "test_prove_strays", ("test_a_folder_that_is_named_like_a_module_is_said_not_to_be_one", "test_a_name_that_is_close_to_a_module_has_a_hint_and_comes_first", "test_a_note_in_specs_and_proofs_is_left_out_and_said_once_with_its_name", "test_json_has_a_line_of_its_own_for_what_was_left_out")),
    ("stack/cargo-rattle/cargo-rattle", '            if self.json is not None:  # an editor or an agent reads only the stream on standard output', '            if False:',
     "test_prove_strays", ("test_json_has_a_line_of_its_own_for_what_was_left_out", "test_json_names_at_most_fifty_and_counts_all")),
    ("stack/cargo-rattle/cargo-rattle", "[:_PROVE_STRAY_JSON]]})", "[:5]]})",
     "test_prove_strays", "test_json_names_at_most_fifty_and_counts_all"),
    ("stack/cargo-rattle/cargo-rattle", '        if self.left_out:  # files that no step read', '        if False:  # files that no step read',
     "test_prove_strays", "test_json_has_a_line_of_its_own_for_what_was_left_out"),
    # --- the contract check writes one line of JSON for each row
    (".github/scripts/contracts.py", '            fn.scopes = tuple(s[1] for s in scopes)\n', '            fn.scopes = ()\n',
     "test_contracts", ("test_a_method_has_the_name_of_its_type",)),
    (".github/scripts/contracts.py", '"rule": rule_of(self.kind), "risk": TIER_NAME[self.tier], "needs_reading": self.risky,', '"rule": rule_of(self.kind), "risk": TIER_NAME[self.tier], "needs_reading": True,',
     "test_contracts", ("test_each_row_of_the_table_is_one_line_with_the_same_facts",)),
    (".github/scripts/contracts.py", 'file=sys.stderr if wants_json else sys.stdout)', 'file=sys.stdout)',
     "test_contracts", ("test_a_named_row_gives_status_0_and_the_same_lines", "test_a_row_of_a_build_file_has_no_function_and_a_row_from_the_base_says_so", "test_each_row_of_the_table_is_one_line_with_the_same_facts", "test_the_clause_the_kind_the_label_and_the_texts_are_given", "test_the_summary_still_gets_the_table")),
    (".github/scripts/contracts.py", '"side": "base" if self.base_side else "head",', '"side": "head",',
     "test_contracts", ("test_a_row_of_a_build_file_has_no_function_and_a_row_from_the_base_says_so",)),
    (".github/scripts/contracts.py", '                text = printable(text)\n                if len(text) > JSON_TEXT:', '                if len(text) > JSON_TEXT:',
     "test_contracts", ("test_hostile_text_stays_in_one_line_of_plain_json",)),
    (".github/scripts/contracts.py", '                if len(text) > JSON_TEXT:\n', '                if False:\n',
     "test_contracts", ("test_hostile_text_stays_in_one_line_of_plain_json",)),
    (".github/scripts/contracts.py", '    if "for" in words:\n        at = words.index("for")', '    if False:\n        at = 0',
     "test_contracts", ("test_function_parts",)),
    (".github/scripts/contracts.py", '"verdict": "compared" if status in (0, 1) else "failed",', '"verdict": "compared",',
     "test_contracts", ("test_an_unknown_revision_ends_in_a_line_that_says_failed",)),
    # The check of the manual tests has to be started by the workflow, or nobody runs it.
    (WF, '          python3 -B "$TOOLS/tools/ci/manual_tests.py" check --root rattle\n', "          true\n",
     "test_workflow_rules", "test_a_change_to_a_build_file_is_checked_against_the_list_of_manual_tests"),
    # A select can follow a literal or another select; an ordinary constraint value is not a config_setting.
    (CI + "manual_tests.py", 'problems.extend(check_selects(args.root, args.bazel))', 'check_selects(args.root, args.bazel)',
     "test_manual_tests", "test_the_command_fails_even_when_the_manual_list_is_right"),
    (CI + "manual_tests.py", 'for part in attr["selectorList"]["elements"]:', 'for part in attr["selectorList"]["elements"][:1]:',
     "test_manual_tests", "test_a_constraint_in_a_later_select_names_the_target_and_attribute"),
    (CI + "manual_tests.py", 'if rule["ruleClass"] == "config_setting":', 'if rule["ruleClass"] in ("config_setting", "constraint_value"):',
     "test_manual_tests", "test_a_local_constraint_is_not_a_setting"),
    (CI + "manual_tests.py", 'if done.returncode:', 'if done.returncode not in (0, 3):',
     "test_manual_tests", "test_an_empty_or_partial_query_does_not_clear_the_check"),
    # A manual test that no pattern of the whole run reaches has to be in rattle/tests/manual-tests.txt with its reason.
    (CI + "manual_tests.py", "    for label in sorted(found - set(rows)):", "    for label in sorted(set(rows) - set(rows)):",
     "test_manual_tests", "test_a_new_manual_test_with_no_line_is_named"),
    (CI + "manual_tests.py", "    for label in sorted(set(rows) - found):", "    for label in ():",
     "test_manual_tests", "test_a_line_for_a_target_that_left_is_named"),
    (CI + "manual_tests.py", "    if not found:", "    if False:",
     "test_manual_tests", "test_an_empty_answer_is_a_broken_query_not_a_clean_tree"),
    # --- contracts.py: a line of a spec is filed under the definition that it is part of
    (".github/scripts/contracts.py", 'words[0] != "unfolding" or current is None', "True",
     "test_contracts", "test_an_unfolding_line_starts_no_definition"),
    (".github/scripts/contracts.py", 'return words[-1] == "mutual" and all(w in MODIFIERS or w == "pattern" for w in words[:-1])', 'return words == ["mutual"]',
     "test_contracts", ("test_a_marked_mutual_block_is_a_block_too", "test_no_line_of_a_block_without_a_known_definition_is_lost")),
    (".github/scripts/contracts.py", '            block["lines"].extend(words)  # the block\'s own `unfolding` line\n', '            current and items[current][1].extend(words)\n',
     "test_contracts", ("test_the_lines_of_a_mutual_block_are_its_definitions_not_the_one_before", "test_a_long_mutual_header_is_not_copied_without_end", "test_no_line_of_a_block_without_a_known_definition_is_lost")),
    (".github/scripts/contracts.py", "            if depth <= 0:\n", "            if True:\n",
     "test_contracts", "test_level_names_written_in_several_words"),
    (".github/scripts/contracts.py", '        if block and not block["members"]:  #', '        if block and not block["members"] and current is not None:  #',
     "test_contracts", "test_no_line_of_a_block_without_a_known_definition_is_lost"),
    (".github/scripts/contracts.py", " and header_goes_on(items[current][1], words):\n", " and False:\n",
     "test_contracts", "test_the_definitions_under_a_mod_header_of_several_lines"),
    (".github/scripts/contracts.py", 'return words[k + 1 : k + 2] in (["abbrev"], ["unfoldable"], ["pub"])', "return False",
     "test_contracts", "test_a_pattern_needs_no_pub"),
    (".github/scripts/contracts.py", '    if words[k] in ("ruleset", "instances"):', '    if words[k] in ():',
     "test_contracts", "test_a_set_of_lemmas_is_an_item_of_its_name"),
    (".github/scripts/contracts.py", "    if starts_signature(words[k:]):\n", "    if False:\n",
     "test_contracts", "test_a_definition_named_like_a_mark"),
    (".github/scripts/contracts.py", " or starts_signature(words)\n", "\n",
     "test_contracts", ("test_a_definition_with_no_keyword_is_an_item", "test_a_marked_mutual_block_is_a_block_too", "test_level_names_written_in_several_words",
                        "test_the_definitions_under_a_mod_header_of_several_lines", "test_the_lines_of_a_mutual_block_are_its_definitions_not_the_one_before", "test_a_long_mutual_header_is_not_copied_without_end",
                        "test_no_line_of_a_block_without_a_known_definition_is_lost")),
    # --- contracts.py: the clauses after `ghost NAME: {..}` and `for ".." {..}` are read
    (".github/scripts/contracts.py", "while j < n and (starts_clause(toks, j) or other_clause(toks, j)):", "while j < n and starts_clause(toks, j):",
     "test_contracts", ("test_the_clauses_after_a_ghost_or_a_for_clause_are_read", "test_a_ghost_clause_first_in_the_list")),
    # --- step_cache.sh goes on beside an old cache that it could not remove
    ("rattle/bazel/step_cache.sh", 'rm -rf -- "$cache" || {', 'rm -rf -- "$cache" || true || {',
     "test_step_cache", "test_the_cases_of_step_cache"),
    # --- no_secrets.py: a name that git quotes is taken as it stands, a file that git takes for binary shows no line,
    # and what a merge or a commit's own text adds is not read
    (".github/scripts/no_secrets.py", "    if name.startswith('\"'):\n", "    if False:\n",
     "test_no_secrets", ("test_a_file_whose_name_git_quotes_is_still_read", "test_a_key_file_under_a_name_git_quotes_or_ends_with_a_tab_is_refused",
                         "test_an_empty_key_file_is_refused")),
    (".github/scripts/no_secrets.py", '"--no-renames", "--text", ', '"--no-renames", ',
     "test_no_secrets", ("test_a_key_in_a_message_a_name_or_wide_letters_is_refused", "test_an_attribute_hides_no_key",
                         "test_no_name_or_text_of_a_file_hides_a_key")),
    (".github/scripts/no_secrets.py", '"log", "-p", "--remerge-diff", ', '"log", "-p", ',
     "test_no_secrets", "test_a_key_that_only_a_merge_commit_adds_is_refused"),
    (".github/scripts/no_secrets.py", "        more = scan_messages(span) + scan_wide_merges(span, base)\n", "        more = scan_wide_merges(span, base)\n",
     "test_no_secrets", "test_a_key_in_a_message_a_name_or_wide_letters_is_refused"),
    # --- devloop.sh: a lane run one at a time fails when a step in its middle fails
    ("antt/devloop.sh", '    unset "LANE_PID[$1]"\n    LANE_STATUS[$1]=$status\n', '    unset "LANE_PID[$1]"\n    LANE_STATUS[$1]=0\n',
     "test_serial_lane", ("test_a_step_that_fails_in_the_middle_of_a_lane_fails_the_lane", "test_the_status_of_the_failing_step_is_kept")),
    ("antt/devloop.sh", '    LANE_PID[$1]=$!\n    wait "${LANE_PID[$1]}" || status=$?\n    unset "LANE_PID[$1]"\n', '    wait "$!" || status=$?\n',
     "test_serial_lane", "test_a_run_that_is_ended_early_ends_the_lane_with_it"),
    # --- contracts
    ('.github/scripts/contracts.py', 'missed = {(crate, name) for crate, name, _ in changed[MAX_NAMES:]}', 'missed = set()', 'test_contracts.SearchLimits', 'test_a_definition_after_the_first_150_is_not_taken_for_uncited'),
    ('.github/scripts/contracts.py', 'for name in names:  # reached at the last step', 'for name in []:  # reached at the last step', 'test_contracts.SearchLimits', 'test_a_chain_past_the_last_step_is_not_taken_for_uncited'),
    ('.github/scripts/contracts.py', 'if len(files) > MAX_CITING_FILES or None in texts.values():', 'if False:', 'test_contracts.SearchLimits', 'test_too_many_citing_files_are_not_taken_for_none'),
    ('.github/scripts/contracts.py', 'if room[0] < 0:', 'if False:', 'test_contracts.SearchLimits', 'test_names_that_write_out_to_too_much_are_refused_before_they_are_written'),
    ('.github/scripts/contracts.py', 'if scanned[0] < 0:', 'if False:', 'test_contracts.SearchLimits', 'test_calls_inside_calls_are_refused'),
    ('.github/scripts/contracts.py', 'if macros > MAX_MACRO_DEPTH:', 'if False:', 'test_contracts.SearchLimits', 'test_macros_inside_macros_are_refused'),
    ('.github/scripts/contracts.py', 'if shared > MAX_SHARED:', 'if False:', 'test_contracts.SearchLimits', 'test_a_long_mutual_header_is_not_copied_without_end'),
    ('.github/scripts/contracts.py', '    timer.start()\n', '', 'test_contracts.SearchLimits', 'test_a_run_that_takes_too_long_says_that_it_could_not_compare'),
    ('.github/scripts/contracts.py', 'if len(bases) == 1:', 'if bases:', 'test_contracts.SeveralMergeBases', 'test_a_removal_that_one_merge_base_does_not_know_is_seen'),
    ('.github/scripts/contracts.py', 'if m[1] != "_"}', '}', 'test_contracts.SearchLimits', 'test_an_anonymous_check_is_no_definition_that_somebody_could_cite'),
    # --- what a tool reads or is sent
    ('.github/scripts/crate_index.py', 'rb"):([\\x20-\\x7e\\t]*)")', 'rb"):[ \\t]*([\\x20-\\x7e\\t]*?)[ \\t]*")', 'test_crate_index.HeaderLines', 'test_a_long_run_of_spaces_costs_one_pass'),
    ('docs/templates/project-yaml/check_project_yaml.py', 'return [shown(message) for message in _problems(templates, root)]', 'return _problems(templates, root)', 'test_project_yaml.OneLineEach', 'test_a_file_name_cannot_make_a_line_of_its_own'),
    ('.github/scripts/prove_package.py', 'if stray is not None:', 'if False:', 'test_prove_package.Outside', 'test_a_member_or_a_link_that_leaves_the_folder_is_refused'),
    ('tools/packages/crater.py', 'if downgrade or (self.allowed and not self.allowed(newurl)):', 'if downgrade:', 'test_crater.Redirects', 'test_a_redirect_to_another_host_is_not_followed'),
    ('tools/sync/sync.py', '        write(shown(line))\n', '        write(line)\n', 'test_sync.Shown', 'test_a_name_of_theirs_cannot_change_what_the_terminal_shows'),
    ('tools/sync/sync.py', 'tree_of_head, tree, "--"', 'tree_of_head, tree_of_head, "--"', 'test_sync.Shown', 'test_their_change_that_follows_our_move_into_tools_is_listed'),
    ('tools/contracts/library.py', 'len(self.modules) > MOST_MODULES or ', '', 'test_library.Expansion', 'test_modules_that_double_on_each_level_are_refused'),
    ('tools/contracts/library.py', 'if self.chars > MOST_CHARS:', 'if False:', 'test_library.Expansion', 'test_modules_that_double_on_each_level_are_refused'),
    # --- the plan and what a run selects
    ('tools/ci/plan.py', '    if graph is None:\n        # Without', '    if False:\n        # Without', 'test_plan.NoGraph', 'test_a_graph_that_cannot_be_read_makes_no_plan'),
    ('tools/ci/stack_scope.py', 'len(node.targets) == 1 and getattr(node.targets[0], "id", None) == "CONTROLS"', 'any(getattr(t, "id", None) == "CONTROLS" for t in node.targets)', 'test_stack_scope.ChainedTargets', 'test_a_second_target_runs_everything'),
    ('tools/ci/stack_scope.py', 'if old.body.index(lists_old[0]) != new.body.index(lists_new[0]):', 'if False:', 'test_stack_scope.ChainedTargets', 'test_a_list_that_moved_past_code_runs_everything'),
    ('tools/proofs/reach.py', 'elif not PLAIN_PACKAGE.fullmatch(pkg):', 'elif False:', 'test_reach.NamesInQueries', 'test_a_package_whose_name_cannot_be_written_in_a_query_selects_everything'),
    ('tools/proofs/run.py', '\'rm -f /work/pack; git archive --format=tar "$@" | tar -C /work/tree -xf -; \' % len(pack)', '"rm -f /work/pack; git archive --format=tar %s %s | tar -C /work/tree -xf -; " % (len(pack), head, " ".join(paths))', 'test_run.Staging', 'test_a_workspace_name_is_an_argument'),
    # --- comparing a release, hooks, checking a partner's package
    ('tools/release/compare_compiler.py', 'key = "/".join(parts).casefold()', 'key = "/".join(parts)', 'test_compare_compiler', 'test_a_second_member_that_unpacks_over_the_compiler_is_refused'),
    ('tools/release/compare_compiler.py', 'if compressed.last > tar.offset:', 'if False:', 'test_compare_compiler', 'test_data_after_the_end_of_the_archive_is_refused'),
    ('tools/release/compare_compiler.py', 'raise ValueError(f"archive has a link that does not stay beside', 'print(f"archive has a link that does not stay beside', 'test_compare_compiler', 'test_links_stay_beside_their_file'),
    ('tools/hooks/pre-push', 'if [ "${RATTLE_HOOKS_TRUST:-}" != 1 ]; then\n    echo "pre-push: planted', 'if false; then\n    echo "pre-push: planted', 'test_hooks.ControlsAtPush', 'test_a_change_to_a_workflow_runs_nothing_until_you_trust_it'),
    ('tools/partners/check.py', "fetch -q --depth 1 origin {p['commit']}", "fetch -q --depth 1 origin main", 'test_check.TwoBuilds', 'test_both_builds_fetch_the_partner_pin'),
    ('tools/partners/check.py', 'if size > MAX_PACKAGE or count >= MAX_MEMBERS:', 'if size > MAX_PACKAGE:', 'test_check.Limits', 'test_too_many_members_are_refused'),
    ('tools/partners/check.py', 'if self.size > MAX_HEADER:', 'if False:', 'test_check.Limits', 'test_a_large_extended_header_is_refused_before_it_is_read'),
    ('tools/partners/check.py', 'if tar.header_bytes > MAX_HEADERS or getattr(tar, "global_bytes", 0) > MAX_GLOBAL:', 'if False:', 'test_check.Limits', ('test_headers_that_add_up_are_refused', 'test_a_large_global_header_is_refused')),
    ('tools/partners/check.py', 'if self.type == tarfile.GNUTYPE_SPARSE:', 'if False:', 'test_check.Limits', 'test_a_sparse_member_is_refused'),
    ('tools/partners/check.py', 'deadline = ["timeout", "-s", "KILL", str(seconds)] if seconds else []', 'deadline = []', 'test_check.Limits', 'test_hashing_and_comparing_have_a_deadline_and_limits'),
    ('tools/partners/check.py', 'if len(commit) == 64 else', 'if len(commit) == 65 else', 'test_check.Tests', 'test_a_commit_with_a_sha256_name'),
    ('tools/partners/check.py', '[0-9a-f]{40}|[0-9a-f]{64}"', '[0-9a-f]{40,64}"', 'test_check.Tests', 'test_a_commit_with_a_sha256_name'),
    ('tools/partners/check.py', 'if not VERSION.fullmatch(version):', 'if False:', 'test_check.TwoBuilds', 'test_only_a_release_number_names_bazel'),
    ('stack/deploy/live/gcp-iac.sh', '--entrypoint sh "$tofu_image" -c', '--entrypoint sh ghcr.io/opentofu/opentofu:1.10 -c', 'test_live_scripts', 'test_an_image_that_gets_a_token_is_named_by_its_digest'),
    ('stack/deploy/live/gcp-iac.sh', 'tf init -lockfile=readonly -input=false', 'tf init -input=false', 'test_live_scripts', 'test_the_provider_is_the_one_of_the_lock_file'),
    # --- source_check.py and stage0.sh --check: what a build from source can't translate
    (CI + "source_check.py", "if status == 0 and not found:", "if not found:",
     "test_source_check", "test_a_script_that_failed_in_another_way_is_red"),
    (CI + "source_check.py", "if status == 0 and not found:", "if status == 0:",
     "test_source_check", "test_a_refusal_is_red_even_if_the_script_ended_well"),
    (CI + "source_check.py", "    if any(EVERYWHERE.match(path) for path in changed):", "    if False:",
     "test_source_check", ("test_a_change_of_the_front_end_selects_every_crate",
                           "test_a_change_of_what_the_front_end_mounts_selects_every_crate",
                           "test_a_link_stands_for_its_target")),
    # the reference's mounts and links, a deleted module, the generated listings and the check's own files
    (CI + "source_check.py", 'r"logic/(semantics|guarantees/typecheck|triples)/|"', 'r""',
     "test_source_check", ("test_a_change_of_what_the_front_end_mounts_selects_every_crate",
                           "test_every_mount_and_link_of_the_front_end_is_covered")),
    (CI + "source_check.py", 'path.startswith(folder + "/src/") and path.endswith(".rt")',
     'path.startswith(folder + "/src/") and path.endswith("lib.rt")',
     "test_source_check", ("test_a_deleted_module_selects_its_crate", "test_a_link_stands_for_its_target")),
    (CI + "source_check.py", "listings/line\\.rt$|", "",
     "test_source_check", "test_the_listing_header_selects_the_generated_crate"),
    (CI + "source_check.py", "if itself and label in GENERATED or ", "if ",
     "test_source_check", "test_a_change_of_the_check_or_of_the_generator_selects_the_generated_crates"),
    (CI + "source_check.py", "    changed = with_links(changed, root)\n", "    changed = set(changed)\n",
     "test_source_check", "test_a_link_stands_for_its_target"),
    (CI + "source_check.py", "target = Path(os.path.realpath(link))",
     "target = Path(os.path.normpath(link.parent / os.readlink(link)))",
     "test_source_check", "test_a_link_stands_for_its_target"),
    (".github/workflows/source-build.yml", "      - antt/lib/**\n", "",
     "test_source_check", "test_the_workflow_starts_for_what_selects_a_crate"),
    (".github/workflows/source-build.yml", '--base "$(git rev-parse HEAD^1)"', '--base "${{ github.event.pull_request.base.sha }}"',
     "test_source_check", "test_the_workflow_compares_with_the_main_that_it_merges_into"),
    ("rattle/reference/stage0/stage0.sh", """  grep -q " $name\\$" batches || {""", """  true || {""",
     "test_source_check", "test_a_crate_with_nothing_to_translate_stops_the_check"),
    ("rattle/reference/stage0/stage0.sh", "for name in $check; do\n  grep", "for name in $checked; do\n  grep",
     "test_source_check", "test_a_crate_with_nothing_to_translate_stops_the_check"),
    # a target of a generated crate is renamed in its BUILD file, and GENERATED no longer names it
    ("rattle/compiler/backend/abi/tables/listings/BUILD.bazel", 'name = "table_listings",', 'name = "table_listings_new",',
     "test_source_check", "test_the_generated_crates_are_crates_of_the_build"),
    ("rattle/reference/stage0/stage0.sh", '{ echo "$refused" >&2; exit 1; }', '{ echo "$refused" >&2; }',
     "test_source_check", "test_the_check_fails_on_an_unlisted_refusal"),
    # --- nightly-bench.yml: baseline upload guard, fail-closed restore, pin/report guards, bash pipefail default
    (".github/workflows/nightly-bench.yml",
     "      - if: ${{ steps.run.outputs.status == '0' && github.ref == 'refs/heads/main' }}\n        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2\n        with:\n          name: bench-baseline\n",
     "      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2\n        with:\n          name: bench-baseline\n",
     "test_nightly_bench_workflow", "test_baseline_is_uploaded_only_when_benchmarks_pass_on_main"),
    (".github/workflows/nightly-bench.yml",
     '          if [ "$state" = red ]; then exit 1; fi\n',
     "",
     "test_nightly_bench_workflow", "test_a_red_bench_night_makes_the_run_red_too"),
    (".github/workflows/nightly-bench.yml",
     "defaults:\n  run:\n    shell: bash\n",
     "",
     "test_nightly_bench_workflow", "test_defaults_sets_bash_shell_for_pipefail"),
    (".github/workflows/nightly-bench.yml",
     '          if [ "$PINNED" = true ]; then case " $RESULTS " in *" skipped "*) state=red;; esac; fi\n',
     "",
     "test_nightly_bench_workflow", "test_a_bench_night_with_a_skipped_job_is_red_when_a_compiler_is_pinned"),
    (".github/workflows/nightly-bench.yml",
     "              --jq '(.artifacts | length | tostring), (.artifacts[] | select((.expired | not) and .workflow_run.head_branch == \"main\" and .workflow_run.head_repository_id == .workflow_run.repository_id) | .workflow_run.id | tostring)')\n",
     "              --jq '(.artifacts | length | tostring), (.artifacts[] | select((.expired | not) and .workflow_run.head_branch == \"main\" and .workflow_run.head_repository_id == .workflow_run.repository_id) | .workflow_run.id | tostring)' || echo 0)\n",
     "test_nightly_bench_workflow", "test_baseline_download_fails_on_api_or_download_error"),
    (".github/workflows/nightly-bench.yml",
     '                gh run download "$id" --repo "$REPO" --name bench-baseline --dir "$RUNNER_TEMP/results"\n                test -f "$RUNNER_TEMP/results/baseline.json"\n                echo "Restored baseline from run $id." >> "$GITHUB_STEP_SUMMARY"\n                found="$id"\n                break\n',
     '                if gh run download "$id" --repo "$REPO" --name bench-baseline --dir "$RUNNER_TEMP/results" 2>/dev/null; then\n                  echo "Restored baseline from run $id." >> "$GITHUB_STEP_SUMMARY"\n                  found="$id"\n                  break\n                fi\n',
     "test_nightly_bench_workflow", "test_baseline_download_fails_on_api_or_download_error"),
    (".github/workflows/nightly-bench.yml",
     '            if [ "$count" -lt 100 ]; then\n',
     '            if true; then\n',
     "test_nightly_bench_workflow", "test_baseline_download_paginates_and_filters_to_main_nightly_bench"),
    (".github/workflows/nightly-bench.yml",
     '          elif [ "$rc" -eq 1 ] && [ ! -s "$err_file" ] && printf \'not pinned\\n\' | cmp -s - "$out_file"; then\n',
     '          elif [ "$rc" -ne 0 ]; then\n',
     "test_nightly_bench_workflow", ("test_broken_compiler_config_fails_pin_step_red",
                                     "test_exit_1_with_traceback_or_unexpected_output_fails_pin_step_red")),
    (".github/workflows/nightly-bench.yml",
     '          if [ "$state" = green ] && [ "$PINNED" != true ]; then\n            echo "no compiler pinned: nothing ran, leaving any open issue untouched"\n            exit 0\n          fi\n',
     "",
     "test_nightly_bench_workflow", "test_unpinned_run_skips_without_closing_open_issue"),
    # An index that Git for Windows checked out with CRLF line ends is refused again, or read so everywhere.
    ("stack/cargo-rattle/cargo-rattle", '            return data.replace(b"\\r\\n", b"\\n")\n', "            return data\n",
     "test_crlf_index", ("test_a_reserved_name_is_the_name_without_the_cr", "test_add_search_and_update_read_it")),
    ("stack/cargo-rattle/cargo-rattle", "if len(data) > MOST_FILE or not _CRLF_CHECKOUTS:", "if len(data) > MOST_FILE:",
     "test_crlf_index", "test_where_git_writes_no_crlf_the_cr_is_refused_as_before"),
    # `add` puts the crate of a package that is only a program into `deps`, which the next build refuses, or says
    # twice what it could not do.
    ("stack/cargo-rattle/cargo-rattle", "name, libraries, key)  # a build would refuse a program there", "name, list(manifest[\"crates\"]), key)",
     "test_newcomer_messages.AfterAdd", "test_a_package_that_is_only_a_program_is_said_to_be_one"),
    ("stack/cargo-rattle/cargo-rattle", "said = _name_in_deps(prog_manifest, name, libraries, _add_list(args))",
     "said = _name_in_deps(prog_manifest, name, list(crates) if type(crates) is dict else [], _add_list(args))",
     "test_newcomer_messages.AfterAdd", "test_a_package_that_is_only_a_program_is_said_to_be_one"),
    ("stack/cargo-rattle/cargo-rattle", "    if not said:\n        say_deps(libraries, key)\n    _note_other", "    say_deps(libraries, key)\n    _note_other",
     "test_newcomer_messages.AfterAdd", "test_where_add_cannot_tell_which_crate_it_says_so_once"),
    # `new` and `init` take the name `test`, whose program is the folder that `cargo rattle test` builds in.
    ("stack/cargo-rattle/cargo-rattle", '    if name == "test":\n        return "`test` is', '    if False:\n        return "`test` is',
     "test_package_names_extra", "test_the_name_of_the_folder_of_the_tests_is_no_name_for_a_new_package"),
    ('stack/cargo-rattle/cargo-rattle', '    if pin is not None and got["sha256"] != pin[1]:', '    if False:', 'test_toolchain_published', 'test_a_pin_with_a_sha256_has_to_match_the_release'),
    ('stack/cargo-rattle/cargo-rattle', 'and (folder / MANIFEST).is_file()', 'and True', 'test_vendor', 'test_a_folder_that_cargo_vendor_wrote_is_neither_replaced_nor_removed'),
    # Windows with LongPathsEnabled off, which is its default, and a file that another program holds.
    ('stack/cargo-rattle/cargo-rattle', 'deep = [to for _, to, why in error.args[0] if "[WinError 206]" in why', 'deep = [to for _, to, why in error.args[0] if False',
     'test_long_paths', 'test_a_copy_into_a_path_that_is_too_long_says_so'),
    ('stack/cargo-rattle/cargo-rattle', 'os.path.isfile(full) and not _opens(full):', 'os.path.isfile(full) and False:',
     'test_long_paths', 'test_a_file_that_cannot_be_opened_is_not_called_unwritable'),
    ('stack/cargo-rattle/cargo-rattle', '            _could_not_start(program, e)\n', '            die("could not start %s: %s" % (program, e))\n',
     'test_long_paths', 'test_a_test_program_with_a_path_that_is_too_long_says_what_to_do'),
    ('stack/cargo-rattle/cargo-rattle', 'return "\\\\\\\\?\\\\UNC\\\\" + full[2:]', 'return "\\\\\\\\?\\\\" + full',
     'test_long_paths', 'test_on_windows_a_path_gets_the_form_without_a_limit'),
    ('stack/cargo-rattle/cargo-rattle', 'os.replace(_long(part), _long(final))', 'os.replace(part, final)',
     'test_long_paths', 'test_the_program_goes_into_place_and_target_is_removed_by_the_long_form'),
    ('stack/cargo-rattle/cargo-rattle', '        doomed = Path(_long(doomed))  # or', '        # or',
     'test_long_paths', 'test_the_program_goes_into_place_and_target_is_removed_by_the_long_form'),
    ('stack/cargo-rattle/cargo-rattle', '        shutil.rmtree(_long(folder), ignore_errors=True)\n', '        pass\n',
     'test_long_paths', 'test_a_new_that_fails_leaves_no_folder'),
    ('stack/cargo-rattle/cargo-rattle', '    files.append((manifest, text))  # last', '    files.insert(0, (manifest, text))  # first',
     'test_long_paths', 'test_an_init_that_fails_can_be_run_again'),
    ('stack/cargo-rattle/cargo-rattle', '_fetched_archive([root] + [m.folder for m in members or ()], name, entry),', 'None,',
     'test_vendor', 'test_what_a_build_fetched_is_taken_after_its_sum_is_checked'),
    ('stack/cargo-rattle/cargo-rattle', '    if path.startswith("\\\\\\\\?\\\\"):  # the form', '    if False:  # the form',
     'test_long_paths', 'test_the_form_without_a_limit_is_not_shown'),
    ('stack/cargo-rattle/cargo-rattle', '    for wait in (0.05, 0.2, 0.8):\n        try:\n            return function(path)', '    for wait in ():\n        try:\n            return function(path)',
     'test_long_paths', 'test_a_file_that_is_held_for_a_moment_is_removed'),
    ('stack/cargo-rattle/cargo-rattle', '    if isinstance(error, PermissionError):\n        return ("%s is not readable', '    if False:\n        return ("%s is not readable',
     'test_long_paths', 'test_a_manifest_that_is_held_is_said_in_words'),
    ('stack/cargo-rattle/cargo-rattle', '    for wait in (0.05, 0.2, 0.8):\n        try:\n            return read()', '    for wait in ():\n        try:\n            return read()',
     'test_vendor', 'test_a_file_that_is_held_for_a_moment_is_read_again'),
    ('stack/cargo-rattle/cargo-rattle', '    if not done:  # there is nothing to put anywhere', '    if False:  # there is nothing to put anywhere',
     'test_vendor', 'test_with_nothing_to_vendor_it_is_said_and_nothing_is_to_be_changed'),
    ('stack/cargo-rattle/cargo-rattle', 'refusal.detail.removeprefix(q(url, 80) + " ")', 'refusal.detail',
     'test_vendor', 'test_a_failed_download_names_its_url_once'),
    ('stack/cargo-rattle/cargo-rattle', 'file = name + ".exe" if built is not None', 'file = name if built is not None',
     'test_workspace_commands', 'test_a_program_of_windows_is_installed_with_its_exe'),
    ('stack/cargo-rattle/cargo-rattle', '    build.installing = True\n', '',
     'test_workspace_commands', 'test_a_library_is_said_to_have_nothing_to_install'),
    # A read-only file must not leave half a vendored folder.
    ("stack/cargo-rattle/cargo-rattle", "if sys.version_info >= (3, 12) else \"onerror\": _make_writable})",
     "if sys.version_info >= (3, 12) else \"onerror\": None})", "test_vendor", "test_a_read_only_file_does_not_leave_half_a_folder"),
    ('stack/cargo-rattle/cargo-rattle', 'data = read_regular(path, _WATCH_HASH_MOST, follow=True)', 'data = open(path, "rb").read()', 'test_check_watch', ('test_a_download_is_no_word_of_the_compiler', 'test_a_link_to_a_pipe_among_the_sources_does_not_stop_the_look', 'test_it_is_not_what_a_compiler_said_that_failed')),
    # A package may name its crates as it likes, but not after the library, nor with another package's name before `___`.
    ("stack/cargo-rattle/cargo-rattle", "        if crate in _DOC_LIBRARIES:  # or a package", "        if False:  # or a package",
     "test_crate_names_build", "test_a_crate_with_the_name_of_one_of_the_library_is_refused"),
    # A name of the standard library stays taken for `add`; the name of an optional crate is free.
    ("stack/cargo-rattle/cargo-rattle", "    if crate_name_for(name) in _DOC_LIBRARIES:", "    if crate_name_for(name) in _LIBRARY_CRATES:",
     "test_crate_names_build", "test_add_takes_a_package_named_after_an_optional_crate_of_the_library"),
    ("stack/cargo-rattle/cargo-rattle", "if dep in _OPTIONAL_CRATES and crate.package", "if False and crate.package",
     "test_crate_names_build", "test_a_package_that_means_the_librarys_crate_is_refused_beside_another_packages_one"),
    # Two projects of one name, a missing package and an edited vendored folder (rfcs/0000-packages.md).
    ("stack/cargo-rattle/cargo-rattle", "            if first != spec[\"from\"]:", "            if False:",
     "test_crate_names_build", "test_two_requires_with_another_from_stop_the_build_and_name_both"),
    ("stack/cargo-rattle/cargo-rattle", "if type(spec.get(\"version\")) is str and _VERS.fullmatch(spec[\"version\"]):\n                entry", "if False:\n                entry",
     "test_crate_names_build", "test_the_build_prints_the_line_to_add"),
    ("stack/cargo-rattle/cargo-rattle", "warn_edited_vendor(package.name, package.folder)", "pass",
     "test_crate_names_build", ("test_a_checksum_file_that_cannot_be_read_is_said", "test_changed_added_and_removed_files_are_named")),
    # The entry that `add` writes keeps the record's `from`.
    ("stack/cargo-rattle/cargo-rattle", "return {\"version\": record[\"vers\"], \"from\": addr, ", "return {\"version\": record[\"vers\"], ",
     "test_add_address test_add_name test_network_paths test_package_names_extra test_rfc723_requires_from", ("test_a_local_index_needs_no_search_json", "test_a_moved_package_is_added_by_an_older_address_with_a_version", "test_a_moved_package_is_added_by_its_new_address", "test_a_name_is_added_by_its_address", "test_a_name_is_found_through_search_json_and_the_record_is_verified", "test_a_version_is_named_with_an_at_suffix", "test_add_and_update_resolve_matching_from")),
    # What `publish` writes and checks.
    ("stack/cargo-rattle/cargo-rattle", "name = brings.get(dep) or _provider(dep, packages)", "name = _provider(dep, packages)",
     "test_publish", "test_a_path_dependency_with_a_crate_of_another_name_is_published"),
    ("stack/cargo-rattle/cargo-rattle", "address = outside[name].get(\"from\") or (from_of", "address = (from_of",
     "test_publish", "test_the_from_of_the_entry_goes_into_requires_and_is_held_to_the_index"),
    ("stack/cargo-rattle/cargo-rattle", "or (from_of(name, version) if from_of else None)", "",
     "test_publish", ("test_a_path_dependency_with_a_crate_of_another_name_is_published", "test_the_from_of_the_index_goes_into_requires")),
    ("stack/cargo-rattle/cargo-rattle", "and dep not in library and dep not in listed \\", "and dep not in library \\",
     "test_publish", ("test_a_dep_on_a_crate_that_the_required_version_lists_passes_whatever_its_name", "test_a_path_dependency_with_a_crate_of_another_name_is_published")),
    ("stack/cargo-rattle/cargo-rattle", "        if os.path.lexists(search):\n", "        if False:\n",
     "test_publish", "test_a_search_json_that_cannot_be_written_leaves_the_index_as_it_was"),
    # `--write` checks each part below the index folder for a link.
    ("stack/cargo-rattle/cargo-rattle", "        refuse_links(folder, target, \"name another folder with --index\")\n", "        pass\n",
     "test_publish", ("test_a_link_at_packages", "test_a_link_at_the_folder_of_the_prefix")),
    # The crate under test takes its place in the project, so that the key of each step has its `test_deps`.
    ("stack/cargo-rattle/cargo-rattle", "    project.crates[plain.name] = _for_tests(project, plain)\n    try:\n        _build_tests(job, target, project.crates[plain.name])", "    try:\n        _build_tests(job, target, _for_tests(project, plain))",
     "test_test_deps", ("test_an_edit_of_such_a_crate_builds_the_tests_again", "test_the_tests_program_names_and_links_the_crate")),
    ("stack/cargo-rattle/cargo-rattle", "    _refuse_test_circles(job.project)\n", "",
     "test_test_deps", ("test_crates_that_lead_back_to_each_other_are_refused_in_the_words_of_bazel",)),
    # `requires` that is null or an empty object, and one that names the program, are refused.
    ("stack/cargo-rattle/cargo-rattle", "    if type(requires) is not dict:\n        die(\"`requires` of %s has to be an object\" % file)\n", "    requires = requires or {}\n",
     "test_requires_as_bazel", "test_requires_that_is_null_is_refused_by_both"),
    ("stack/cargo-rattle/cargo-rattle", "            if not want:\n", "            if False:\n",
     "test_requires_as_bazel", "test_each_case"),
    ("stack/cargo-rattle/cargo-rattle", "        if dep == program:", "        if False:",
     "test_requires_as_bazel", "test_the_program_is_no_requirement_of_its_packages"),
    # Doc tests name the crates of `test_deps`, their program has a name of its own, and `bench` says what it lacks.
    ("stack/cargo-rattle/cargo-rattle", "list(crates[test.crate][1]) + list(test_deps)", "list(crates[test.crate][1])",
     "test_test_deps", "test_a_doc_test_sees_the_test_deps_of_its_crate"),
    ("stack/cargo-rattle/cargo-rattle", "        own += \"_program\"\n", "        break\n",
     "test_test_deps", "test_the_program_of_an_example_has_a_name_that_no_library_has"),
    ("stack/cargo-rattle/cargo-rattle", " + [d for names in tested.values() for d in names]))", "))",
     "test_test_deps", "test_a_benchmark_is_built_with_the_packages_of_deps_and_test_deps"),
    # `prove` gives the theorem of a crate's tests the crates of `test_deps`, as Bazel's NAME.tests has them.
    ("stack/cargo-rattle/cargo-rattle", "        seen = self.test_item(item)  # with `test_deps`\n", "        seen = item\n",
     "test_prove", ("test_the_theorem_of_the_tests_has_them_and_the_crate_does_not", "test_named_with_p_its_test_deps_are_proved_and_its_tests_see_them")),
    ("stack/cargo-rattle/cargo-rattle", "        order = prove_order(self.project, wanted, lambda c: not self.leaves_tests(c))\n",
     "        order = crate_order(self.project, wanted)\n", "test_prove", ("test_named_with_p_its_test_deps_are_proved_and_its_tests_see_them", "test_a_foreign_function_of_a_crate_that_is_not_in_the_proof_is_not_said_to_be_assumed")),
    ("stack/cargo-rattle/cargo-rattle", "        seen = job.test_item(item) if tests else item\n", "        seen = item\n",
     "test_prove_kept", "test_an_edit_of_a_crate_of_test_deps_asks_for_a_new_proof"),
    ("stack/cargo-rattle/cargo-rattle", "            closure = [c for c in self.covers(name) if c in self.items]\n            entry",
     "            closure = [c for c in self.postorder(name) if c in self.items]\n            entry", "test_prove", "test_the_record_has_them_so_that_status_notices_an_edit"),
    # `prove` names as assumed only the foreign functions of the crates that it proved.
    ("stack/cargo-rattle/cargo-rattle", "_scan_crates(project).items() if name in proved}", "_scan_crates(project).items()}",
     "test_prove", "test_a_foreign_function_of_a_crate_that_is_not_in_the_proof_is_not_said_to_be_assumed"),
    # `update` calls a version out of bounds only where its number is.
    ("stack/cargo-rattle/cargo-rattle", "            within = [v for v in later if version_satisfies(v, chosen[name]) is True]\n",
     "            within = []\n", "test_update", ("test_a_version_within_bounds_whose_needs_are_not_is_not_called_out_of_bounds",)),
    # `add` keeps what a listed package requires.
    ("stack/cargo-rattle/cargo-rattle", "        met = [v for v in usable if all(version_satisfies(v, w) is True for _, w in asked)]\n",
     "        met = usable\n", "test_add_name", "test_a_name_that_a_listed_package_requires_gets_the_newest_version_that_meets_it"),
    ("stack/cargo-rattle/cargo-rattle", "    _refuse_unmet(prog_manifest, name, entry[\"version\"], index)\n", "",
     "test_add_name", "test_a_named_version_that_breaks_what_a_listed_package_requires_is_refused"),
    # `--write` and the links at the index folder and at search.json.
    ("stack/cargo-rattle/cargo-rattle", "    _refuse_link_out_of_checkout(Path(os.path.abspath(index.where)), folder)\n", "",
     "test_publish", "test_a_link_at_the_index_folder_that_leads_out_of_the_checkout"),
    ("stack/cargo-rattle/cargo-rattle", "        if is_link(search):\n", "        if False:\n",
     "test_publish", ("test_a_link_at_search_json_is_refused_before_the_line_is_added", "test_a_search_json_that_is_a_link_to_nothing_is_refused")),
    # What a dependency requires is refused as crates.bzl refuses it.
    ("stack/cargo-rattle/cargo-rattle", "    _check_dependency_requires(manifest, file, project.package.name)\n", "",
     "test_requires_as_bazel", ("test_a_package_does_not_require_itself", "test_each_case", "test_requires_that_is_null_is_refused_by_both", "test_the_program_is_no_requirement_of_its_packages")),
    ("stack/cargo-rattle/cargo-rattle", "return \"test_deps\" if getattr(args, \"dev\", False) else \"deps\"", "return \"deps\"",
     "test_test_deps", ("test_the_crate_goes_into_test_deps",)),
    ("stack/cargo-rattle/cargo-rattle", "    write_plain(search, text)\n", "",
     "test_publish", ("test_a_folder_called_index_has_its_search_json_beside_it", "test_publish_and_yank_write_the_package_file_and_search_json")),
    ("stack/cargo-rattle/cargo-rattle", "        if len(parts) > 2 or not all(part and part.strip(\"_\") == part for part in parts):", "        if False:",
     "test_publish", "test_the_name_of_a_new_package_is_package_or_owner_and_package"),
    # `tree` reads what a build fetched.
    ("stack/cargo-rattle/cargo-rattle", "    path = base / \"target\"\n", "    path = base / \"nowhere\"\n",
     "test_tree", ("test_what_a_build_fetched_into_target_is_read", "test_what_a_member_of_a_workspace_fetched_is_read")),
    ("stack/cargo-rattle/cargo-rattle", "                             or any(brings(opt, d) for opt in sorted(disabled_opt))))", "                             ))",
     "test_crate_names_build", ("test_its_crate_of_another_name_is_left_out", "test_a_name_that_no_package_brings_stays_refused")),
    ("stack/cargo-rattle/cargo-rattle", "            and (\"___\" not in crate or crate == own or crate.startswith(own + \"___\")))", "            and True)",
     "test_crate_names_build test_package_names_extra",
     ("test_three_underscores_say_whose_crate_it_is", "test_a_dashed_package_has_crates_with_underscores")),
    ("stack/cargo-rattle/cargo-rattle", " or crate == own or crate.startswith(own", " or crate.startswith(own",
     "test_package_names_extra", "test_a_dashed_package_has_crates_with_underscores"),
    ("stack/cargo-rattle/cargo-rattle", '        if name == "use":', '        if name == "usex":',
     "test_package_names_extra", "test_a_crate_named_use_is_refused_by_name"),
    ("stack/cargo-rattle/cargo-rattle", "    if not _CRATE_NAME.fullmatch(crate) or len(crate) > 64:", "    if not _CRATE_NAME.fullmatch(crate):",
     "test_package_names_extra", ("test_a_record_is_read_with_crate_names_of_128_characters_and_published_with_64",
                                  "test_what_publish_takes_and_a_reader_does_not_mind")),
    # `publish` takes any name, so only a name that starts with the package's says whose crate it is.
    ("stack/cargo-rattle/cargo-rattle", "for p in packages if _crate_has_package_prefix(crate, p))", "for p in packages if _crate_ok(crate, p))",
     "test_package_names_extra", "test_only_a_crate_named_after_a_package_is_taken_for_its_own"),
    ("stack/cargo-rattle/cargo-rattle", "type(c) is str and _crate_has_package_prefix(c, package)", "type(c) is str and _crate_ok(c, package)",
     "test_package_names_extra", "test_only_a_crate_named_after_a_package_is_taken_for_its_own"),
    # `--warnings deny` refuses at the first contract warning, and only your own crates are linted.
    ("stack/cargo-rattle/cargo-rattle", 'if self.warnings == "deny" and self.contract_warnings > 0:', 'if self.warnings == "deny" and self.contract_warnings > 1:',
     "test_prove_lint_contracts", ("test_deny_does_not_bypass_via_proved_cache",
                             "test_deny_fails_on_contract_warning",
                             "test_deny_json_verdict_refused",
                             "test_deny_leaves_no_record_or_program")),
    # A crate of another package gets no contract lint.
    ("stack/cargo-rattle/cargo-rattle", '        if crate.package is not self.project.package:\n            return []\n        flags = ["--lint-contracts"]', '        flags = ["--lint-contracts"]',
     "test_prove_lint_contracts", "test_other_package_dependency_gets_no_lint_contracts"),
    # A name in a comment or a text does not make a proof file a file about another crate.
    ("stack/cargo-rattle/cargo-rattle", 'elif not word.startswith(("--", \'"\')) or len(word) == 1:', 'elif True:',
     "test_prove_deps", "test_a_file_that_names_only_crates_that_are_there_stays_whatever_is_wrong_with_it"),
    # No file of your own package is left out of the proof.
    ("stack/cargo-rattle/cargo-rattle", 'if crate.package is project.package or crate.program_of:\n        return {}\n    there', 'if crate.program_of:\n        return {}\n    there',
     "test_prove_deps", "test_in_your_own_package_such_a_file_is_given_to_the_compiler"),
    # `checked` has the functions of a large crate's pieces, and nothing that another module has.
    ("stack/cargo-rattle/cargo-rattle", '        if pieces:\n', '        if False:\n',
     "test_prove_json_fixtures", "test_a_large_crates_names_are_those_that_it_uses_from_its_pieces"),
    # A name that is used from another module is no function of the crate.
    ("stack/cargo-rattle/cargo-rattle", 'own = re.escape(_exports_of(theorem).stem) + r"\\.piece\'(0|[1-9][0-9]*)\\..+"', 'own = r".*"',
     "test_prove_json_fixtures", "test_a_name_used_from_another_module_is_no_function_of_the_crate"),
    # A name in the index has up to 64 characters.
    ("stack/cargo-rattle/cargo-rattle", 'SHORTEST_NAME, LONGEST_NAME = 2, 64  #', 'SHORTEST_NAME, LONGEST_NAME = 2, 32  #',
     "test_long_names", ("test_a_package_with_a_name_of_64_characters_is_vendored_with_a_deep_path",
                             "test_the_index_takes_3_to_64_characters")),
    # The first-proof page and the README show the line that `prove` prints.
    ("stack/cargo-rattle/cargo-rattle", 'say("Proved", "%s (%d steps, %.1fs) for %s%s%s"', 'say("Proved", "%s (%d steps, %.1fs) of %s%s%s"',
     "test_first_proof_page", ("test_the_page_shows_what_the_tool_prints",
                             "test_the_readme_shows_what_new_run_and_prove_print")),
    # a crate counts as whole although a dependency of it is not
    ('stack/cargo-rattle/cargo-rattle', '        elif _try_broken_dependencies(run, memo):\n', '        elif False:\n',
     'test_try', ('test_a_crate_is_not_whole_when_a_dependency_of_a_dependency_is_not', 'test_a_second_version_of_a_crate_is_said_and_not_built')),
    ('stack/cargo-rattle/cargo-rattle', 'if not changed and _try_broken_dependencies(run, memo):', 'if False:',
     'test_try', ('test_a_crate_is_not_whole_when_a_dependency_of_a_dependency_is_not', 'test_a_build_script_of_a_dependency_is_not_run_and_it_is_not_whole')),
    ('stack/cargo-rattle/cargo-rattle', '        elif run.pkg.has_build_script:\n', '        elif False:\n',
     'test_try', 'test_a_build_script_of_a_dependency_is_not_run_and_it_is_not_whole'),
    # the functions of the crates of crates.io are counted as the project's
    ('stack/cargo-rattle/cargo-rattle', 'fn_totals[k] += 0 if run.registry else v', 'fn_totals[k] += v',
     'test_try', 'test_the_version_that_the_lock_names_is_built_first_and_not_counted_as_the_project'),
    # a project that is not trusted names any folder of this disk as its vendor folder
    ('stack/cargo-rattle/cargo-rattle', '            if not any(path.is_relative_to(root) for root in roots):\n', '            if False:\n',
     'test_try', 'test_a_config_that_names_a_folder_outside_the_project_is_not_followed'),
    # a version in Cargo.lock leads out of the folder of sources
    ('stack/cargo-rattle/cargo-rattle', 'if not (re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and', 'if False and not (re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and',
     'test_try', 'test_a_version_that_is_a_path_is_not_followed'),
    # what a crate above asks of a feature is lost
    ('stack/cargo-rattle/cargo-rattle', '                    wants.add(feature)\n', '                    pass\n',
     'test_try', 'test_features_are_what_the_crates_above_ask_for'),
    # the vendored sources are copied with the project
    ('stack/cargo-rattle/cargo-rattle', 'and not any(v and (here_p / d) == root for root, v in self.env.sources)', 'and True',
     'test_try', 'test_the_folder_of_cargo_vendor_is_read_where_the_config_names_it'),
    # a lock that has the project's own crate from crates.io too names no version
    ('stack/cargo-rattle/cargo-rattle', '        mine = [e for e in mine if ("source" in e) == registry]\n', '        pass\n',
     'test_try', 'test_a_crate_that_the_lock_also_has_from_crates_io_finds_its_own_entry'),
    # a renamed dependency is built under its own name, which the code does not use
    ('stack/cargo-rattle/cargo-rattle', '        lib = other.lib["name"] if dep["package"].replace("-", "_") == code_name else code_name\n',
     '        lib = other.lib["name"]\n', 'test_try', ('test_a_crate_under_two_names_is_said_and_built_under_one',
                  'test_a_renamed_dependency_is_built_under_the_name_that_the_code_uses',
                  'test_the_copy_refuses_to_leave_its_folder_when_nothing_is_there',
                  'test_the_copy_refuses_to_leave_its_folder_when_the_way_is_there')),
    # a name of a manifest that is no crate name reaches the names of folders
    ('stack/cargo-rattle/cargo-rattle', '    if not (isinstance(name, str) and _TRY_DEPENDENCY.fullmatch(name)):\n', '    if False:\n',
     'test_try', ('test_a_control_character_of_a_name_is_shown_escaped', 'test_every_kind_of_dependency_and_the_package_that_it_renames_are_checked', 'test_the_manifest_refuses_it_when_nothing_is_there', 'test_the_manifest_refuses_it_when_the_way_is_there')),
    # a copy of `try` leaves its folder
    ('stack/cargo-rattle/cargo-rattle', '    if is_link(work) or is_link(dest) or os.path.dirname(real) != os.path.normcase(os.path.realpath(work)):\n', '    if False:\n',
     'test_try', ('test_the_copy_refuses_to_leave_its_folder_when_nothing_is_there', 'test_the_copy_refuses_to_leave_its_folder_when_the_way_is_there')),
    # prove: a crate that is not built for the target of the proof is proved as an empty one
    ("stack/cargo-rattle/cargo-rattle", '            if name in wanted or own:\n', '            if False:\n',
     "test_prove", ("test_a_crate_that_is_not_built_for_the_target_is_not_proved",
                    "test_a_crate_of_which_it_cannot_be_told_whether_it_is_built_is_not_proved",
                    "test_a_crate_that_a_feature_leaves_out_is_not_proved_and_the_feature_is_named")),
    # prove: a crate of another package that is not built for the target is named as proved
    ('stack/cargo-rattle/cargo-rattle', 'for n in order if n not in self.elsewhere), self.ran,', 'for n in order), self.ran,',
     "test_prove", 'test_a_dependency_that_is_not_built_for_the_target_is_left_out_of_what_is_proved'),
    # strength: `--examples` picks the programs of examples/, so that nothing is asked about
    ("stack/cargo-rattle/cargo-rattle", 'action="store_true", dest="show_examples",', 'action="store_true",',
     "test_strength",
     ("test_a_function_is_asked_for_by_the_name_that_its_mod_line_gives",
      "test_examples_of_strength_are_not_the_example_programs")),
    # the command line: two options of one command share a name, or `strength` takes one that chooses targets
    ('stack/cargo-rattle/cargo-rattle', 'action="store_true", dest="show_examples",',
     'action="store_true", dest="lib",', "test_arguments", "test_no_command_stores_two_options_in_one_name"),
    ('stack/cargo-rattle/cargo-rattle', 'action="store_true", dest="show_examples",', 'action="store_true",',
     "test_arguments", "test_the_names_that_choose_targets_are_stored_only_where_they_choose_them"),
    # prove: a crate that its `cfg` leaves out passes
    ("stack/cargo-rattle/cargo-rattle", 'return None if True in values else "off"', 'return None',
     "test_prove", ("test_a_cfg_that_a_cfg_attr_puts_on_the_crate_counts", "test_a_crate_that_is_not_built_for_the_target_is_not_proved",
                    "test_a_dependency_that_is_not_built_for_the_target_is_left_out_of_what_is_proved",
                    "test_a_crate_that_a_feature_leaves_out_is_not_proved_and_the_feature_is_named",
                    "test_it_is_off_only_where_the_compiler_leaves_the_crate_out")),
    # prove: a crate that is off only with the tests, or only without them, is refused
    ("stack/cargo-rattle/cargo-rattle", 'return None if True in values else "off"', 'return None if all(values) else "off"',
     "test_prove", "test_it_is_off_only_where_the_compiler_leaves_the_crate_out"),
    # prove: a crate that a feature leaves out is proved as an empty one
    ("stack/cargo-rattle/cargo-rattle", 'return value in (features if words[0] == "feature" else', 'return value in ([value] if words[0] == "feature" else',
     "test_prove", ("test_a_cfg_that_a_cfg_attr_puts_on_the_crate_counts", "test_a_crate_that_a_feature_leaves_out_is_not_proved_and_the_feature_is_named",
                    "test_it_is_off_only_where_the_compiler_leaves_the_crate_out")),
    # prove: a string with an escape is compared as it is written
    ("stack/cargo-rattle/cargo-rattle", '        if "\\\\" in value:\n', '        if False:\n',
     "test_prove", "test_it_is_off_only_where_the_compiler_leaves_the_crate_out"),
    # prove: a `cfg` with a comma at its end is not read
    ("stack/cargo-rattle/cargo-rattle", '            inside = inside[:-1]\n', '            pass\n',
     "test_prove", "test_it_is_off_only_where_the_compiler_leaves_the_crate_out"),
    # prove: a crate of which it cannot be told whether it is built passes
    ("stack/cargo-rattle/cargo-rattle", '            return "unknown"\n        return None if True', '            return None\n        return None if True',
     "test_prove", ("test_a_crate_of_which_it_cannot_be_told_whether_it_is_built_is_not_proved",
                    "test_it_is_off_only_where_the_compiler_leaves_the_crate_out")),
    # test: sources with `not(panic = "abort")` alone are not scanned, so their tests are left out without a word
    ("stack/cargo-rattle/cargo-rattle", """ or b'"abort"' in said:""", ":",
     "test_test_functions", "test_one_behind_not_panic_abort_is_looked_for_and_found"),
    # --- stack/cargo-rattle: the proof kit hashed in processes, and children that the command collects itself
    ("stack/cargo-rattle/cargo-rattle", '        signal.signal(signal.SIGCHLD, signal.SIG_DFL)', '        pass',
     'test_hash_files.StartedWithSigchldIgnored.test_the_tool_collects_its_own_children', 'test_the_tool_collects_its_own_children'),
    ("stack/cargo-rattle/cargo-rattle", 'if status != 0 or len(said) != len(share):', 'if len(said) != len(share):',
     'test_hash_files.HashFiles.test_a_process_that_fails_after_its_last_file_gives_no_result',
     'test_a_process_that_fails_after_its_last_file_gives_no_result'),
    ("stack/cargo-rattle/cargo-rattle", 'for i, word in zip(share, said):', 'for i, word in zip(sorted(share), said):',
     'test_hash_files.HashFiles.test_no_thread_is_started', 'test_no_thread_is_started'),
    ("stack/cargo-rattle/cargo-rattle", '    if hasattr(signal, "SIGCHLD") and threading.current_thread() is threading.main_thread():\n',
     '    if hasattr(signal, "SIGCHLD"):\n',
     'test_hash_files.StartedWithSigchldIgnored.test_a_thread_may_call_it', 'test_a_thread_may_call_it'),
    ("stack/cargo-rattle/cargo-rattle", "            opts.threads = _default_threads()  # a container's quota counts, as it does for cargo\n",
     "            opts.threads = os.cpu_count() or 1\n",
     'test_test_functions.Arguments.test_the_default_follows_the_quota_and_what_is_asked_for_wins',
     'test_the_default_follows_the_quota_and_what_is_asked_for_wins'),
    ("stack/cargo-rattle/cargo-rattle", '        signal.signal(signal.SIGCHLD, signal.SIG_DFL)', '        pass',
     'test_prove.AStepThatEndsWithStatusOne.test_a_step_of_the_recheck',
     'test_a_step_of_the_recheck'),
    ("stack/cargo-rattle/cargo-rattle", '        signal.signal(signal.SIGCHLD, signal.SIG_DFL)', '        pass',
     'test_prove.AStepThatEndsWithStatusOne.test_the_theorem_step',
     'test_the_theorem_step'),
    ("stack/cargo-rattle/replay-prove-kit.py", '    cargo_rattle.read_exit_codes()', '    pass',
     'test_hash_files.StartedWithSigchldIgnored.test_the_replay_of_a_kit_reads_exit_codes',
     'test_the_replay_of_a_kit_reads_exit_codes'),
    ("stack/cargo-rattle/cargo-rattle", '@_system_errors_have_words()\n@judged_looks()\ndef main():', 'def main():',
     'test_newcomer_messages.WhatMainIsWrappedIn',
     ('test_an_error_of_the_system_in_a_command_ends_with_its_words', 'test_a_command_runs_with_the_looks_judged')),
]

COPY = [CI.rstrip("/"), "rattle/reference/stage0/stage0.sh", "rattle/reference/antt-project.json", "rattle/reference/stage0/antt-project.json", "tools/fuzz", "antt/tools/par-tests", "rattle/bootstrap.sh", "rattle/bootstrap/steps.sh", "rattle/bootstrap/for-musl.sh", "rattle/bootstrap/release.sh", "rattle/bootstrap/image/Cargo.toml", "rattle/bootstrap/image/main.rs", "rattle/bazel/rust.bzl", "tools/proofs", ".github/workflows", ".github/actions", ".github/scripts", "tools/check.py", "stack/test.sh", "stack/controls.py", "antt/devloop.sh", "stack/cargo-rattle", "tools/packages", ".github/rulesets", "rattle/tests/packages", "rattle/bazel/crates.bzl", "rattle/bazel/step_cache.sh", "rattle/bazel/step_cache_test.sh", "rattle/bazel/test_step_cache.py", "rattle/tests/windows/build", "rattle/compiler/syntax/tests/roundtrip/BUILD.bazel",
        "rattle/compiler/backend/abi/tables/listings/BUILD.bazel", "rattle/compiler/cli/source-hash/BUILD.bazel", "tools/release", "tools/partners", "tools/contracts", "tools/sync", "tools/hooks", "docs/templates", "rattle/bazel/test_toolchain_sums.py", "rattle/MODULE.bazel"] + ["rattle/library/%s/BUILD.bazel" % crate for crate in ("core", "os", "access", "global", "alloc", "heap", "std")]


COPY.append("stack/proof_controls.py")
COPY.append("rattle/bazel/harness")  # test_test_functions compares with it
# a line of a page that `prove` does not say is found
CONTROLS.append(("rattle/examples/programs/test_programs.py", 'want in said or head != want and', 'want in said or',
                 "test_programs.Files", "test_a_quoted_line_that_prove_does_not_say_is_found"))
COPY.append("rattle/examples/programs")  # test_programs, without a compiler
COPY.append("rattle/docs/FIRST-PROOF.md")  # test_first_proof_page reads it
COPY.append("rattle/docs/package-layout.md")  # test_prove_package reads it
# --- the first programs that the pages of stack/ give (test_first_pages)
# every page with a "A first ..." section and what its Rattle.json names, since one test compares them all
COPY.extend("stack/" + name for name in (
    "app", "args", "assets", "auth", "bindgen", "cbindgen", "client", "compress", "crypto", "csv", "datetime", "db", "deploy",
    "docs", "files", "foreign", "http", "http2", "http3", "https", "image", "jobs", "json", "load", "log", "mail", "metrics",
    "middleware", "migrate", "monitoring", "no-panic", "notes", "object-store", "orm", "postgres", "redis", "rpc", "runtime",
    "server", "serverless", "session", "tls", "toml", "ui", "uuid", "ws", "x509"))
CONTROLS.append(("stack/json/README.md", 'name: rattle\n{"name"', 'name: rust\n{"name"', "test_first_pages", "test_json"))
CONTROLS.append(("stack/db/README.md", "cargo rattle add --path ../rattle/stack/db\n", "", "test_first_pages", "test_db"))
CONTROLS.append(("stack/json/README.md", "cargo rattle new hello\ncd hello\n", "cargo rattle new hello && cd hello\n",
                 "test_first_pages", "test_json"))
CONTROLS.append(("stack/csv/README.md", "3,tea\n5,", "3,coffee\n5,", "test_first_pages", "test_csv"))
CONTROLS.append(("stack/docs/README.md", "cd rattle/stack/docs\n", "cd rattle/stack\n", "test_first_pages", "test_docs"))
CONTROLS.append(("stack/cargo-rattle/tests/test_first_pages.py", '"load", ' '"notes")', '"load")', "test_first_pages",
                 "test_every_page_with_a_first_section_is_checked_here"))
CONTROLS.append(("rattle/library/std/generate-linux-checks.py", 'reconfigure(errors="backslash' 'replace")', 'reconfigure()',
                 "test_linux_checks", "test_unproved_rt_is_what_the_generator_writes"))
CONTROLS.append(("stack/cargo-rattle/cargo-rattle", 'getattr(info, "st_ino", 0), None, _changed_ns(path, info)',
                 'getattr(info, "st_ino", 0), None, info.st_mtime_ns', "test_status",
                 "test_watch_sees_another_text_with_the_size_the_time_and_the_number_of_the_one_before"))
CONTROLS.append(("tools/ci/controls.py", 'fails and fails < wa' 'nt and', 'False and', "test_controls_choice",
                 "test_a_row_whose_other_tests_are_skipped_on_windows_or_a_mac_is_no_miss_there"))
CONTROLS.append(("tools/ci/controls.py", 'newline=en' 'ds)', 'newline=None)', "test_control_rows.Ends", "test_a_planted_bug_keeps_the_line_ends"))
CONTROLS.append(("tools/ci/controls.py", 'timeout=600, env=apa' 'rt)', 'timeout=600)', "test_control_rows.Apart",
                 "test_each_control_has_a_temporary_folder_of_its_own"))

# --- the three programs with a contract of their own that use http, crypto and json (test_prove_deps.Programs)
for part, old, new in (("http/src/main.rt", "#![dialect(Rust)]\n", ""),
                       ("crypto/Rattle.json", '"deps": ["std", "crypto"]', '"deps": ["std"]'),
                       ("json/proofs/Lib.antt", "use with_iterators", "use auto"),
                       ("json/src/main.rt", "ensures { result", "-- { result")):
    CONTROLS.append(("stack/cargo-rattle/tests/fixtures/with-contracts/" + part, old, new, "test_prove_deps", "test_the_programs_are_there_and_complete"))

# --- what generate-linux.sh writes and needs no compiler to compare
CONTROLS.append(("rattle/library/std/src/os/linux/unproved.rt", 'pub fn sched_setaffinity(number_1: u32, number_2: u32, bytes_3: Option<&[u8]>) -> isize {\n    if bytes_3.is_some() {\n        check(number_2 == 0);\n    }\n    if bytes_3.is_none() {\n        check(number_2 != 0);\n    }\n    if let Some(given) = &bytes_3 {\n        check(given.len() != number_2 as usize);\n    }\n    super::sched_setaffinity(number_1, number_2, bytes_3)\n}\n', "",
                 "test_linux_checks", "test_unproved_rt_is_what_the_generator_writes"))
CONTROLS.append(("rattle/library/std/src/os/linux.windows.rt", "crate::os::windows::files::write(number_1, bytes_2, bytes_2_size)",
                 "crate::os::windows::files::read(number_1, bytes_2, bytes_2_size)", "test_linux_checks", "test_the_windows_twins_are_what_gen_py_writes"))
CONTROLS.append((CI + "plan.py", "self.scripts = True  # tools/library/test_linux_checks.py", "pass",
                 "test_plan", "test_the_generated_files_of_std_run_the_scripts_job"))
for item in ("generate-linux-checks.py", "src/intrinsics.rt", "src/intrinsics.windows.rt", "src/os"):
    COPY.append("rattle/library/std/" + item)
COPY.append("rattle/tests/unproved/std_windows/seam")
COPY.append("tools/library")
COPY.append("stack/guide/examples/accounts")  # test_first_pages tests and proves it
COPY.append("rattle/tests/unproved/contract_list")  # test_interfaces.ProveEnds reads it


# --- a yank without a reason, a damaged archive under --offline, and `status --offline`
for old, new, module, test in (
        ('''" (reason: %s)" % q(reason, 280) if reason else ""''', '''" (reason: %s)" % q(reason, 280)''',
         "test_audit", "test_a_yank_without_a_reason_names_none"),
        ("tmp, kept=archive)", "tmp)", "test_locked_offline", "test_offline_says_that_a_damaged_archive_is_there"),
        ('''root / "target" / "packages" / str(archive_name(name, entry["version"])))''', "None)",
         "test_locked_offline", "test_offline_says_that_a_damaged_archive_is_there"),
        ('''p.add_argument("--offline", action="store_true", help="never open a network connection: a dependency that is "\n                   "not here is an error")''',
         "pass", "test_locked_offline", "test_status_takes_offline_and_downloads_nothing")):
    CONTROLS.append(("stack/cargo-rattle/cargo-rattle", old, new, module, test))
# --- a limit that the compiler only words ends with status 3, and a failed `-p` names what was asked for
for old, new, module, test in (
        (" or (status == 1 and _only_limits(text))", "", "test_prove",
         "test_a_limit_that_the_compiler_only_words_has_the_status_of_a_limit"),
        ('all(_LIMIT_REPORT.search(e["message"]) for e in errors)', 'any(_LIMIT_REPORT.search(e["message"]) for e in errors)',
         "test_prove", "test_a_limit_that_the_compiler_only_words_has_the_status_of_a_limit"),
        ('", ".join(asked_missing or missing)', '", ".join(missing)', "test_workspace_commands",
         "test_a_failed_p_names_only_what_was_asked_for")):
    CONTROLS.append(("stack/cargo-rattle/cargo-rattle", old, new, module, test))
# What test_prove.py of cargo-rattle compares its own numbers with.
COPY += ["rattle/compiler/backend/codegen/optimizing/worker/src/zeroed.windows.rt", "rattle/compiler/limits/src/lib.rt"]


# --- the refusals of the first day name the next step
for old, new, test in (
        ('if (here / name).is_file():\n            return "This folder has', 'if False:\n            return "This folder has',
         "test_sources_without_a_manifest_are_sent_to_init"),
        ("if below:\n        return \"Go into", "if False:\n        return \"Go into", "test_the_cd_after_new_is_named"),
        ("    _compiler_before_the_command(argv, sub.choices)\n", "", "test_the_compiler_flag_before_the_command_is_told_its_place"),
        ('rest[:at] + rest[at + 1:]', 'rest[at + 1:]', "test_the_compiler_flag_before_the_command_is_told_its_place"),
        ('    ("publish", "--dry-run"): ', '    ("publish", "--dry-rn"): ', "test_publish_has_no_dry_run_and_says_why_none_is_needed"),
        ('    args.packed = out  # announced once nothing about the package itself is left to refuse\n',
         '    args.packed = out\n    print("upload exactly this file")\n',
         "test_publish_without_a_license_does_not_ask_to_upload_the_archive"),
        ('". `cargo rattle test` runs the tests of its library"', '""', "test_a_library_that_is_run_is_sent_to_its_tests"),
        ("; `cargo rattle toolchain list` shows those that are\" % args.name", "\" % args.name",
         "test_a_toolchain_that_is_not_there_names_the_next_command")):
    CONTROLS.append(("stack/cargo-rattle/cargo-rattle", old, new, "test_newcomer_messages.FirstDay", test))


# --- what to write after the compiler's message for a mistake of the first day
for old, new, test in (
        ('return "write `use %s;` at the top', 'return None and "write `use %s;` at the top', "test_a_missing_import_is_written_out"),
        ("            return \"%swrite `let mut %s`", "            return None and \"%swrite `let mut %s`",
         "test_a_second_assignment_asks_for_mut"),
        ('if message == "this value may have been moved":', 'if False:', "test_a_moved_value_is_lent_or_copied_where_it_moved"),
        ("found = _WRONG_INTEGER.match(message)", "found = None",
         ("test_another_integer_type_is_converted", "test_an_operator_says_it_for_both_sides")),
        ("found = _UNHANDLED.match(message)", "found = None", "test_a_result_that_is_not_handled_says_how"),
        ('"write `#[derive(%s)]` above', '"write `#[derive(%s, Drop)]` above', "test_a_derive_that_is_missing_names_only_the_trait"),
        ("if sides:\n            return at + sides", "if False:\n            return at + sides", "test_an_operator_says_it_for_both_sides"),
        ('and "#[" in line:', 'and False:', "test_a_contract_written_as_elsewhere_is_shown_its_place"),
        (r"\b(while|for|loop)\b.*\binvariant\b", r"\b(for|loop)\b.*\binvariant\b", "test_an_invariant_in_the_loop_is_taken_out")):
    CONTROLS.append(("stack/cargo-rattle/cargo-rattle", old, new, "test_newcomer_messages.NextStep", test))
CONTROLS.append(("stack/cargo-rattle/cargo-rattle", "if _DROP_DOES_IO.match(message) and _EMPTY_DROP.match(line)",
                 "if _DROP_DOES_IO.match(message) and True", "test_newcomer_messages.NextStep",
                 "test_an_empty_drop_that_prove_refuses_is_derived_instead"))

# The two dead ends of the first hour (30 Dec).
for old, new, test in (
        ("                lines += print_mark_hint(shown, lambda path, folder=folder: _lines_of(folder, path))\n",
         "", ("test_a_print_in_a_total_function_is_moved_out", "test_a_print_in_a_total_main_has_no_caller_to_go_to")),
        ("            above += \" \" + lines[at].strip().split(\"//\")[0]\n", "            pass\n",
         ("test_a_print_in_a_total_function_is_moved_out", "test_a_print_in_a_total_main_has_no_caller_to_go_to",
          "test_the_mark_is_read_past_comments_and_other_attributes")),
        ("                lines += call_result_hint(goals, source)\n", "",
         "test_a_goal_about_a_call_names_the_callees_ensures"),
        ("for n in _CALL_RESULT.findall(goal[\"text\"]) if n in own)", "for n in _CALL_RESULT.findall(goal[\"text\"]))",
         "test_a_call_of_the_library_is_not_named"),
        ("    (r\"(e?print(?:ln)?)!.*-(?:allowed|ends)$\",", "    (r\"(e?print(?:ln)?)!.*-(?:never)$\",",
         "test_a_print_goal_is_not_taken_for_an_iterator")):
    CONTROLS.append(("stack/cargo-rattle/cargo-rattle", old, new, "test_newcomer_messages.FirstHour", test))

# Forty first mistakes (31 Dec): a crate from outside, `a.max(b)`, a total `main`, 32 bits, a dep of no crate.
for old, new, where, test in (
        ("        outside = _NOTHING_NAMED.match(message)\n", "        outside = None\n",
         "test_newcomer_messages.NextStep", "test_a_crate_from_outside_is_said_to_be_none"),
        ("            new = _max_and_min(new, ", "            new = (lambda clause, signature: clause)(new, ",
         "test_newcomer_messages.NextStep", "test_max_and_min_are_written_as_antt_has_them"),
        ("            if _RUST_METHOD.search(new):\n", "            if False:\n",
         "test_newcomer_messages.NextStep", "test_max_and_min_are_written_as_antt_has_them"),
        ('if found.group(2) != "main":', "if True:",
         "test_newcomer_messages.FirstHour", "test_a_print_in_a_total_main_has_no_caller_to_go_to"),
        ("                    lines += targets_hint(shown, source)\n", "                    pass\n",
         "test_newcomer_messages.FirstHour", "test_a_goal_that_32_bits_break_names_the_targets_line"),
        ('Take `%s` out of its `deps` in Rattle.json', 'Look at `%s` in Rattle.json', "test_build",
         "test_a_circle_a_missing_crate_and_a_program_as_a_dependency_are_refused")):
    CONTROLS.append(("stack/cargo-rattle/cargo-rattle", old, new, where, test))

CONTROLS.append(("stack/cargo-rattle/cargo-rattle", "    if _NO_MEMORY.search(said):", "    if False:",
                 "test_interfaces.ProveEnds", "test_a_step_that_got_no_memory_says_so"))


# --- `publish` without --url names the file to upload
CONTROLS.append(("stack/cargo-rattle/cargo-rattle", 'return visible(str(getattr(args, "packed", None) or args.source))',
                 'return "the archive"', "test_publish.TheArchiveToUpload",
                 "test_the_zip_that_was_written_or_named_is_in_the_words"))


# --- one figure of memory, and the OK line of `doctor` names both
CONTROLS.append(("stack/cargo-rattle/cargo-rattle", 'serves = "and" if free >= _SERVER_MEMORY else "not"',
                 'serves = "and"', "test_doctor_real.MemoryTests", "test_four_gib_is_enough"))


# A package on another drive of Windows has no relative path, and `prove` still says where it is.
CONTROLS.append(("stack/cargo-rattle/cargo-rattle", "with contextlib.suppress(ValueError):  # another drive", "if True:  # another drive",
                 "test_prove_deps", "test_a_package_on_another_drive_of_windows_is_named_by_its_whole_path"))

# --- the Windows program list builds again what changed, and a KNOWN failure is the recorded one
COPY += ["rattle/tests/windows/std", "rattle/tests/windows/programs"]
for old, new, test in (
        ('sources(p["root"]), [keys[d]', '[keys[d]', ("test_the_program_changed", "test_a_file_beside_the_root_changed",
                                                      "test_a_program_that_no_longer_builds_leaves_no_file")),
        ('sources(p["root"]), [keys[d] for d in below])', 'sources(p["root"]))', "test_a_crate_below_changed"),
        ('contents(compiler), b"" if a.linux else contents(linker))', 'contents(compiler))', "test_the_linker_changed"),
        ('and contents(output + ".key") == key.encode())', ')', ("test_the_program_changed", "test_a_file_beside_the_root_changed", "test_a_crate_below_changed", "test_the_linker_changed",
                                                                   "test_a_program_that_no_longer_builds_leaves_no_file",
                                                                   "test_a_crate_that_no_longer_builds_leaves_no_manifest")),
        ('        return "built", ""\n    discard(exe)\n', '        return "built", ""\n', "test_a_program_that_no_longer_builds_leaves_no_file"),
        ("        note(exe, key)\n    else:\n        discard(exe)\n", "        note(exe, key)\n", "test_a_program_that_no_longer_links_leaves_no_file"),
        ('    discard(os.path.join(out, "manifest.json"))', '    pass', "test_a_crate_that_no_longer_builds_leaves_no_manifest"),
        ('            discard(crate_dir(label) + ".object")\n', "", "test_a_crate_that_no_longer_builds_leaves_no_manifest")):
    CONTROLS.append(("rattle/tests/windows/programs/build.py", old, new, "test_programs_build", test))
for old, new, test in (
        ("if problems and recorded == did:", "if problems and recorded:", "test_a_known_failure_is_the_recorded_one"),
        ('if recorded == (p["build_failed"], "-"):', "if recorded:", "test_a_known_build_failure_is_the_recorded_one")):
    CONTROLS.append(("rattle/tests/windows/std/compare.py", old, new, "test_compare", test))


# The planted bugs in the shards of these controls.
CONTROLS += [
    (CI + "controls.py", "rows[part - 1" + "::parts]", "rows[part::parts]", "test_controls_choice",
     "test_the_shards_together_are_every_row_and_no_row_twice"),
    (CI + "controls.py", "if not " + "controls:", "if not controls and only:",
     "test_controls_choice",
     "test_a_shard_with_no_row_fails"),
    (CI + "controls.py", 'environ.pop("CONTROLS' + '_SHARD", "")',
     'environ.get("CONTROLS_SHARD", "")',
     "test_controls_choice", "test_the_shard_comes_from_the_environment_and_is_taken_out_of_it"),
    (CI + "plan.py", "math.ceil(rows / ROWS_PER_PART)", "1", "test_plan",
     "test_few_rows_are_one_job_and_many_are_several_and_none_is_empty"),
    (".github/workflows/ci.yml",
     "part: ${{ fromJSON(needs.plan.outputs.controls_parts || '[1]') }}", "part: [1]",
     "test_workflow_rules", "test_every_part_of_the_planted_bugs_is_a_job_that_is_told_its_part"),
    (".github/workflows/ci.yml", '          export CONTROLS_SHARD="$PART/$PARTS"\n', "",
     "test_workflow_rules", "test_every_part_of_the_planted_bugs_is_a_job_that_is_told_its_part"),
]

def apply(base, rel, old, new):
    path = base / rel
    text = path.read_text(encoding="utf-8")
    ends = "\r\n" if b"\r\n" in path.read_bytes() else "\n"  # as they were: Windows would write \r\n into an LF file
    if text.count(old) != 1:
        raise SystemExit(f"ci-controls: the text of a control on {rel} occurs {text.count(old)} times, not once; repair the control")
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline=ends)


RESULT = re.compile(r"^(FAIL|ERROR): (\w+) \(", re.M)
SKIPPED = re.compile(r"^(\w+) \(.*\)(?:\n[^\n]*)? \.\.\. skipped (.*)$", re.M)


def run(control):
    rel, old, new, module, test = control
    # Each control has a temporary folder of its own too: a planted bug in the cleanup of temporary folders would else remove
    # those of the controls that run beside it, and their tests fail for no reason of theirs.
    with tempfile.TemporaryDirectory(prefix="ci-controls-") as tmp, \
            tempfile.TemporaryDirectory(prefix="ci-tmp-", ignore_cleanup_errors=True) as own:
        apart = dict(os.environ, TMPDIR=own, TEMP=own, TMP=own)
        base = pathlib.Path(tmp)
        for item in COPY:
            src = ROOT / item
            if not src.exists():
                continue
            dst = base / item
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(src, dst)
        (base / "docs" / "project").mkdir(parents=True, exist_ok=True)
        apply(base, rel, old, new)
        named = module.split()[0].split(".")[0]  # `test_x.Class` runs that class of test_x.py alone
        dirs = (".github/scripts", "tools/packages", "rattle/bazel", "tools/proofs", "stack/deploy/live", "tools/release", "tools/partners", "tools/contracts", "rattle/examples/programs", "stack/cargo-rattle/tests", "tools/library", "rattle/tests/windows/std")
        where = next((base / d for d in dirs if (base / d / f"{named}.py").is_file()), base / "tools" / "ci")
        if rel.startswith("stack/cargo-rattle/"):
            where = base / "stack" / "cargo-rattle" / "tests"
        if rel.startswith("rattle/tests/windows/std/"):  # (tools/library has a test_compare too)
            where = base / "rattle" / "tests" / "windows" / "std"
        out = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *module.split()], cwd=where,
                             capture_output=True, text=True, timeout=600, env=apart)
    found = RESULT.findall(out.stderr)
    fails = {name for what, name in found if what == "FAIL"}
    errors = {name for what, name in found if what == "ERROR"}
    if out.returncode != 0 and not found:
        errors = {"(the module did not run: " + (out.stderr.strip().splitlines() or ["?"])[-1] + ")"}
    return fails, errors, dict(SKIPPED.findall(out.stderr))


def verdict(want, fails, errors, skipped, platform):
    """("caught" | "skipped" | "missed", why). A test that cannot run on this system (a step in bash, a link that the account may not
    make, a signal that only Linux has) is no catch; it is told apart from a miss on Windows and on a Mac, where those tests are
    skipped for a reason that they print. On any other system a skip is a miss: CI runs the whole set on Linux, and that machine must
    run every test."""
    if fails == want and not errors:
        return "caught", ""
    if platform in ("win32", "darwin") and not fails and not errors and want <= set(skipped):
        return "skipped", "; ".join(sorted({skipped[t] for t in want}))
    if platform in ("win32", "darwin") and not errors and fails and fails < want and want - fails <= set(skipped):
        return "skipped", "; ".join(sorted({skipped[t] for t in want - fails})) + " (the other tests named failed)"
    return "missed", "no test failed" if not fails and not errors else f"failed {sorted(fails)}, errored {sorted(errors)}"


def names(test):
    return "+".join(test) if isinstance(test, tuple) else test


def arguments(argv, environ):
    """The command line, with the shard that ci.yml names in CONTROLS_SHARD. It is taken out of the
    environment: the tests that the rows run start this file too."""
    shard = environ.pop("CONTROLS_SHARD", "")
    return argv + [f"--shard={shard}"] if shard else argv


def shard_of(rows, shard):
    """The rows of shard "I/N": every Nth one, so that the slow rows of one module are spread."""
    part, parts = map(int, shard.split("/"))
    if not 1 <= part <= parts:
        raise SystemExit(f"ci-controls: there is no shard {shard}")
    return rows[part - 1::parts]


def main(argv):
    only = [a for a in argv if not a.startswith("--")]  # words: only the rows whose file or module has one
    controls = [c for c in CONTROLS if not only or any(o in c[0] or o in c[3] for o in only)]
    for shard in (a.partition("=")[2] for a in argv if a.startswith("--shard=")):
        controls = shard_of(controls, shard)
    if not controls:  # a word that picks no row is a typo, a shard with no row checks nothing
        print(f"ci-controls: no control matches {only} in this shard: nothing was run",
              file=sys.stderr)
        return 2
    if "--list" in argv:
        for rel, _, _, module, test in controls:
            print(f"{rel}: {module}.{names(test)}")
        return 0
    missed, not_run = [], 0
    # Each control runs in a copy of its own; the report keeps the order of the list.
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for control, (fails, errors, skipped) in zip(controls, pool.map(run, controls)):
            rel, _, _, module, test = control
            want = set(test) if isinstance(test, tuple) else {test}
            if rel.startswith("stack/cargo-rattle/") and not any(e.startswith("(") for e in errors):
                fails, errors = fails | errors, set()  # a test that raises is a test that notices
            state, why = verdict(want, fails, errors, skipped, sys.platform)
            if state == "caught":
                print(f"caught  {module}.{names(test)}")
                continue
            if state == "skipped":
                not_run += 1
                print(f"SKIPPED {module}.{names(test)} ({rel}): the test does not run on this system: {why}")
                continue
            missed.append(f"MISSED  {module}.{names(test)} ({rel}): {why}")
            print(missed[-1])
    # Once more at the end: check.py shows only the last lines of a step, and hundreds may follow a miss.
    for line in missed:
        print(line)
    print(f"ci-controls: {len(controls) - len(missed) - not_run} of {len(controls)} caught" + (f", {not_run} cannot run on this system" if not_run else ""))
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main(arguments(sys.argv[1:], os.environ)))
