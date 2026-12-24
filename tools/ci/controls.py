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
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = "tools/ci/"
WF = ".github/workflows/ci.yml"

# the steps `busy` and `ask` of the job `changed` in nightly.yml, in the right order and swapped
ORDER_OK = "      # The scheduled night always runs. It takes at most 8 of the 20 jobs of the plan (max-parallel 4 for the tests and 4 for the\n      # proofs below), so pull requests keep at least 12. A night started by hand first looks whether a pull request that\n      # touches rattle/ or antt/ is running (or whether GitHub cannot say), and then ENDS RED instead of starting: a green run\n      # would count as \"checked\" for this commit, and the scheduled night would skip it. It comes BEFORE `ask`: a step that stops the job\n      # leaves no `changed` output, and `report` starts only on `changed == 'true'` (the output of a failed job is still read).\n      - id: busy\n        if: ${{ github.event_name == 'workflow_dispatch' }}\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n        run: |\n          said=$(python3 -B tools/ci/lanes.py busy --repo \"$REPO\" --workflow ci.yml --prefix rattle/ --prefix antt/ --github-output \"$GITHUB_OUTPUT\")\n          echo \"$said\"\n          case \"$said\" in\n            busy=true*)\n              echo \"**The night did not start** ($said). The run is red on purpose; start it again when the pull requests are through.\" >> \"$GITHUB_STEP_SUMMARY\"\n              exit 1;;\n          esac\n      - id: ask\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n          SHA: ${{ github.sha }}\n          EVENT: ${{ github.event_name }}\n        run: |\n          # A manual run always runs; the night asks.\n          if [ \"$EVENT\" = schedule ]; then\n            python3 -B tools/ci/lanes.py changed --repo \"$REPO\" --workflow nightly.yml --sha \"$SHA\" --github-output \"$GITHUB_OUTPUT\"\n          else\n            echo \"changed=true\" >> \"$GITHUB_OUTPUT\"\n          fi\n"
ORDER_BAD = "      - id: ask\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n          SHA: ${{ github.sha }}\n          EVENT: ${{ github.event_name }}\n        run: |\n          # A manual run always runs; the night asks.\n          if [ \"$EVENT\" = schedule ]; then\n            python3 -B tools/ci/lanes.py changed --repo \"$REPO\" --workflow nightly.yml --sha \"$SHA\" --github-output \"$GITHUB_OUTPUT\"\n          else\n            echo \"changed=true\" >> \"$GITHUB_OUTPUT\"\n          fi\n      # The scheduled night always runs. It takes at most 8 of the 20 jobs of the plan (max-parallel 4 for the tests and 4 for the\n      # proofs below), so pull requests keep at least 12. A night started by hand first looks whether a pull request that\n      # touches rattle/ or antt/ is running (or whether GitHub cannot say), and then ENDS RED instead of starting: a green run\n      # would count as \"checked\" for this commit, and the scheduled night would skip it. It comes BEFORE `ask`: a step that stops the job\n      # leaves no `changed` output, and `report` starts only on `changed == 'true'` (the output of a failed job is still read).\n      - id: busy\n        if: ${{ github.event_name == 'workflow_dispatch' }}\n        env:\n          GH_TOKEN: ${{ github.token }}\n          REPO: ${{ github.repository }}\n        run: |\n          said=$(python3 -B tools/ci/lanes.py busy --repo \"$REPO\" --workflow ci.yml --prefix rattle/ --prefix antt/ --github-output \"$GITHUB_OUTPUT\")\n          echo \"$said\"\n          case \"$said\" in\n            busy=true*)\n              echo \"**The night did not start** ($said). The run is red on purpose; start it again when the pull requests are through.\" >> \"$GITHUB_STEP_SUMMARY\"\n              exit 1;;\n          esac\n"


CONTROLS = [
    # --- plan.py: the mounts' source must select the AnTT proofs job
    (CI + "plan.py", '"lib": bool(self.antt_lib or self.mounts or self.postgres or self.full),', '"lib": bool(self.antt_lib or self.postgres or self.full),',
     "test_plan", "test_the_reference_mounts_and_their_source_select_the_library_check_only"),
    # --- plan.py: the PostgreSQL crate must select it too, for the framing proof, and the job must check that proof
    (CI + "plan.py", '"lib": bool(self.antt_lib or self.mounts or self.postgres or self.full),', '"lib": bool(self.antt_lib or self.mounts or self.full),',
     "test_plan", ("test_the_postgres_crate_selects_the_library_check_and_no_antt_test",
                   "test_a_green_ci_ok_needs_the_framing_proof_checked_never_a_silent_skip")),
    (WF, '      - name: The proof about the first PostgreSQL message checks\n        run: ./target/release/antt check --no-cache ../stack/postgres/src/framing/src\n', "",
     "test_plan", "test_the_antt_job_checks_the_framing_proof_with_the_checker_it_built"),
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
    # --- gate.py: the one required check
    # A required job that was skipped passes.
    (CI + "gate.py", "        elif job in required and result != PASSED:", "        elif job in required and result == \"failure\":",
     "test_gate", ("test_a_skipped_required_job_is_red", "test_a_cancelled_required_job_is_red",
                   "test_the_command_line_exits_one_when_red_and_zero_when_green", "test_the_report_names_each_problem")),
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
    (CI + "plan.py", '        return event == "merge_group" and bool(self.stack_files)', "        return False",
     "test_plan", "test_the_merge_queue_runs_every_control_when_stack_changed"),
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
    # --- stack_scope.py
    (CI + "stack_scope.py", "        if folder not in reach and deps & reach:", "        if folder not in reach and deps & changed:",
     "test_stack_scope", ("test_a_crate_change_reaches_every_crate_built_on_it", "test_parts_follow_the_number_of_controls")),
    # controls.py is run, not read.
    (CI + "stack_scope.py", "            return ast.literal_eval(node.value)\n",
     "            ns = {\"__name__\": \"x\", \"__file__\": str(path)}\n            exec(Path(path).read_text(encoding=\"utf-8\"), ns)\n            return ns[\"CONTROLS\"]\n",
     "test_stack_scope", "test_controls_are_read_as_data_and_never_run"),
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
    # Red tests hide the proofs.
    (WF, "    needs: [plan, rattle-select, rattle-compiler, rattle-stamp]\n    if: ${{ !cancelled() && needs.rattle-stamp.result == 'success' && needs.rattle-select.result == 'success' && contains(fromJSON('[\"success\", \"skipped\"]'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}",
     "    needs: [plan, rattle-select, rattle-compiler, rattle-stamp, rattle-tests]\n    if: ${{ !cancelled() && needs.rattle-stamp.result == 'success' && needs.rattle-select.result == 'success' && contains(fromJSON('[\"success\", \"skipped\"]'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}",
     "test_workflow_rules", "test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit"),
    # A shard has the same limit as every other, and the proofs that take hours are killed at two.
    (WF, "    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}",
     "    timeout-minutes: 120\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}",
     "test_workflow_rules", "test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit"),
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
    # A night that tested nothing is green, and a red night leaves its run green.
    (".github/workflows/nightly.yml", '          if [ "$PINNED" = true ]; then case " $RESULTS " in *" skipped "*) state=red;; esac; fi\n', "",
     "test_lanes", "test_a_night_with_a_skipped_job_is_red_when_a_compiler_is_pinned"),
    (".github/workflows/nightly.yml", '          if [ "$state" = red ]; then exit 1; fi\n', "",
     "test_lanes", "test_a_red_night_makes_the_run_red_too"),
    # A cache entry is restored from another path than the one it was saved from.
    (".github/actions/bazel/action.yml", "        path: ${{ runner.temp }}/seedkept\n", "        path: ${{ runner.temp }}/seed\n",
     "test_workflow_rules", "test_every_cache_entry_is_restored_from_the_path_it_is_saved_from"),
    # bazel test is used for a workspace that holds no test.
    (CI + "bazel_select.py", '["test", *TEST_FLAGS] if s["ws"] == "rattle" else', '["test", *TEST_FLAGS] if True else',
     "test_bazel_select", "test_a_workspace_without_tests_is_built_not_tested"),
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
    (WF, "    if: ${{ !cancelled() && !failure() && github.event_name != 'merge_group' && fromJSON(needs.plan.outputs.plan).antt.slow[0]",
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
    (WF, "    if: ${{ !cancelled() && !failure() && github.event_name == 'merge_group' && fromJSON(needs.plan.outputs.plan).antt.run }}\n    runs-on: ubuntu-latest\n    timeout-minutes: 330",
     "    if: ${{ !cancelled() && !failure() && github.event_name != 'x' && fromJSON(needs.plan.outputs.plan).antt.run }}\n    runs-on: ubuntu-latest\n    timeout-minutes: 330",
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
    (WF, "    if: ${{ !cancelled() && needs.rattle-stamp.result == 'success' && needs.rattle-select.result == 'success' && contains(fromJSON('[\"success\", \"skipped\"]'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}", "    if: ${{ !cancelled() && needs.rattle-stamp.result == 'success' && needs.rattle-select.outputs.proofs != '' && needs.rattle-select.result == 'success' && contains(fromJSON('[\"success\", \"skipped\"]'), needs.rattle-compiler.result) }}\n    runs-on: ubuntu-latest\n    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.proofs) }}",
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
    (CI + "bazel_select.py", "        out[kind] = first + [dict(s, limit=shard_limit) for s in shards_]", "        out[kind] = [dict(s, limit=shard_limit) for s in shards_] + first",
     "test_bazel_select", "test_the_heavy_ones_are_one_shard_of_their_own_with_a_limit_of_their_own_and_it_comes_first"),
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
     "test_bazel_select", "test_a_large_workspace_leaves_a_shard_for_each_small_one"),
    # The heavy shard is not counted in the cap of the shards.
    (CI + "bazel_select.py", "max(0, cap_kind - len(first))", "cap_kind",
     "test_bazel_select", "test_the_heavy_ones_are_one_shard_of_their_own_with_a_limit_of_their_own_and_it_comes_first"),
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
    (WF, "    timeout-minutes: ${{ matrix.limit }}\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.tests) }}",
     "    timeout-minutes: 120\n    permissions:\n      contents: read\n    strategy:\n      fail-fast: false\n      matrix: ${{ fromJSON(needs.rattle-select.outputs.tests) }}",
     "test_workflow_rules", "test_the_proofs_do_not_wait_for_the_tests_and_every_shard_has_its_own_limit"),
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
    (".github/actions/compiler/action.yml", "        key: ${{ steps.key.outputs.key }}", "        key: rattle-compiler-${{ steps.pin.outputs.sha256 }}-${{ github.sha }}",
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
    (WF, "    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp]\n    if: ${{ !cancelled() && needs.rattle-stamp.result == 'success' && ",
     "    name: Rattle tests, shard ${{ matrix.index }} of ${{ matrix.of }}\n    needs: [plan, rattle-select, rattle-compiler, rattle-stamp]\n    if: ${{ !cancelled() && ",
     "test_workflow_rules", "test_tests_run_only_against_the_compiler_of_the_tree_they_judge"),
    # A skipped compiler job is fine for ci-ok.
    (CI + "gate.py", '        elif job in required and result != PASSED:', '        elif job in required and result not in (PASSED, "skipped"):',
     "test_plan", ("test_a_green_ci_ok_needs_the_compiler_built_from_a_change_to_the_core_never_a_silent_skip",
                  "test_a_skipped_tests_or_proofs_job_is_red_also_when_the_other_kind_is_all_there_is",
                  "test_a_green_ci_ok_needs_the_framing_proof_checked_never_a_silent_skip")),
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
     "test_bazel_select", ("test_the_summary_names_what_was_left_out", "test_what_does_not_fit_is_left_out_and_never_dropped_silently")),
    # A target that was never timed is free, so one shard takes everything.
    (CI + "bazel_select.py", '    return float(timings.get("defaults", {}).get(kind, DEFAULT_SECONDS[kind]))', "    return 0.0",
     "test_bazel_select", ("test_a_target_that_was_never_timed_is_not_free", "test_the_longest_measured_prefix_wins",
                           "test_what_does_not_fit_is_left_out_and_never_dropped_silently", "test_the_summary_names_what_was_left_out",
                           "test_a_large_workspace_leaves_a_shard_for_each_small_one")),
    # The proofs of the compiler are run as plain tests.
    (CI + "bazel_select.py", "                tests += [(ws, l) for l in labels if l not in proved]", "                tests += [(ws, l) for l in labels]",
     "test_bazel_select", ("test_the_members_of_the_proved_set_are_proofs_not_tests", "test_a_change_to_a_build_input_selects_everything",
                           "test_a_full_run_selects_everything_and_says_why")),
    # Bazel's failure is not the shard's failure.
    (CI + "bazel_select.py", "        status = status or rc\n", "        status = 0\n",
     "test_bazel_select", ("test_a_status_that_is_not_zero_is_the_shards_status_in_every_workspace", "test_bazels_failure_is_the_shards_failure",
                           "test_no_clean_while_the_disk_is_roomy_and_a_failure_does_not_stop_the_next_package")),
    # A package that does not load is an empty answer.
    (CI + "bazel_select.py", "        except RuntimeError as e:\n            errors.append(str(e))", "        except RuntimeError:\n            pass",
     "test_bazel_select", "test_a_package_that_does_not_load_is_an_error_not_an_empty_answer"),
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
    # --- lean.py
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
]

COPY = [CI.rstrip("/"), "rattle/bootstrap.sh", "rattle/bootstrap/steps.sh", "tools/proofs", ".github/workflows", ".github/actions", ".github/scripts", "tools/check.py", "stack/test.sh", "stack/controls.py", "antt/devloop.sh"]



def apply(base, rel, old, new):
    path = base / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"ci-controls: the text of a control on {rel} occurs {text.count(old)} times, not once; repair the control")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


RESULT = re.compile(r"^(FAIL|ERROR): (\w+) \(", re.M)


def run(control):
    rel, old, new, module, test = control
    with tempfile.TemporaryDirectory(prefix="ci-controls-") as tmp:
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
        where = base / ".github" / "scripts" if (base / ".github" / "scripts" / f"{module}.py").is_file() else base / "tools" / "ci"
        out = subprocess.run([sys.executable, "-B", "-m", "unittest", module], cwd=where,
                             capture_output=True, text=True, timeout=600)
    found = RESULT.findall(out.stderr)
    fails = {name for what, name in found if what == "FAIL"}
    errors = {name for what, name in found if what == "ERROR"}
    if out.returncode != 0 and not found:
        errors = {"(the module did not run: " + (out.stderr.strip().splitlines() or ["?"])[-1] + ")"}
    return fails, errors


def names(test):
    return "+".join(test) if isinstance(test, tuple) else test


def main(argv):
    if "--list" in argv:
        for rel, _, _, module, test in CONTROLS:
            print(f"{rel}: {module}.{names(test)}")
        return 0
    bad = 0
    for control in CONTROLS:
        rel, _, _, module, test = control
        fails, errors = run(control)
        want = set(test) if isinstance(test, tuple) else {test}
        if fails == want and not errors:
            print(f"caught  {module}.{names(test)}")
            continue
        bad += 1
        why = "no test failed" if not fails and not errors else f"failed {sorted(fails)}, errored {sorted(errors)}"
        print(f"MISSED  {module}.{names(test)} ({rel}): {why}")
    print(f"ci-controls: {len(CONTROLS) - bad} of {len(CONTROLS)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
