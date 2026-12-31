# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The workflow that runs the nightly benchmarks (nightly-bench.yml): the shape decided for it stays.

It runs once a night on main and by hand (never on a pull request), checks whether main changed,
fails red on a broken compiler pin while cleanly skipping without closing open issues when unpinned,
reuses the cached compiler when available, paginates bench-baseline artifacts on main without
swallowing API or download errors, runs tools/bench/nightly.py with a PMU-or-wall counter fallback,
uploads bench-baseline only when benchmarks pass on main, and reports a red night to one issue while
exiting 1 so lanes.py changed does not count a red night as checked.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / ".github/workflows/nightly-bench.yml"


def text(path):
    if not path.is_file():
        raise unittest.SkipTest(f"{path.name} is not in this tree")
    return path.read_text(encoding="utf-8")


def triggers(workflow):
    block = re.search(r"^on:\n((?:  .*\n|\n)+)", workflow, re.M).group(1)
    return set(re.findall(r"^  ([a-z_]+):", block, re.M))


def jobs(workflow):
    """{job id: its text}, from the `jobs:` key to the end."""
    body = workflow[workflow.index("\njobs:\n") + 1:]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def step_script(job_text, marker):
    """Extract the multiline `run: |` script of the step containing `marker`."""
    for block in job_text.split("\n      - ")[1:]:
        if marker in block:
            run = block[block.index("        run: |\n") + len("        run: |\n"):]
            lines = []
            for line in run.splitlines():
                if line and not line.startswith("          "):
                    break
                lines.append(line[10:] if line.startswith("          ") else "")
            return "\n".join(lines)
    raise AssertionError(f"step with marker {marker!r} not found")


def run_bash(script, cwd, env):
    bash = shutil.which("bash")
    if not bash:
        raise unittest.SkipTest("bash is not installed")
    prelude = 'if command -v cygpath >/dev/null; then FAKE_DIR=$(cygpath -u "$FAKE_DIR"); fi; PATH="$FAKE_DIR:$PATH"\n'
    return subprocess.run(
        [bash, "-eo", "pipefail", "-c", prelude + script],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


class Shape(unittest.TestCase):
    def setUp(self):
        self.workflow = text(BENCH)
        self.jobs = jobs(self.workflow)

    def test_it_runs_once_a_night_and_by_hand_only(self):
        self.assertEqual(triggers(self.workflow), {"schedule", "workflow_dispatch"})
        crons = re.findall(r'cron:\s*"([^"]+)"', self.workflow)
        self.assertEqual(len(crons), 1)
        minute, hour, day, month, week = crons[0].split()
        self.assertTrue(minute.isdigit() and hour.isdigit() and day == "*" and month == "*" and week == "*", crons[0])

    def test_permissions_are_minimal_and_only_report_writes_issues(self):
        self.assertRegex(self.workflow, r"(?m)^permissions: \{\}$")
        for job in ("changed", "compiler", "bench"):
            perms = re.findall(r"(?m)^    permissions:\n((?:      .*\n)+)", self.jobs[job])
            self.assertEqual(perms, ["      actions: read\n      contents: read\n"], job)
        report_perms = re.findall(r"(?m)^    permissions:\n((?:      .*\n)+)", self.jobs["report"])
        self.assertEqual(report_perms, ["      contents: read\n      issues: write\n"])

    def test_it_uses_no_secret_and_has_non_cancelling_concurrency(self):
        self.assertNotIn("secrets.", self.workflow)
        self.assertRegex(
            self.workflow,
            r"(?m)^concurrency:\n  group: nightly-bench-\$\{\{ github\.ref \}\}-\$\{\{ github\.event_name \}\}\n  cancel-in-progress: false$",
        )

    def test_defaults_sets_bash_shell_for_pipefail(self):
        self.assertRegex(self.workflow, r"(?m)^defaults:\n  run:\n    shell: bash$")


class NightlyBench(unittest.TestCase):
    def setUp(self):
        self.workflow = text(BENCH)
        self.jobs = jobs(self.workflow)

    def test_four_jobs_in_order(self):
        self.assertEqual(list(self.jobs), ["changed", "compiler", "bench", "report"])

    def test_changed_checks_nightly_bench_and_pin_status(self):
        changed = self.jobs["changed"]
        self.assertIn("--workflow nightly-bench.yml", changed)
        self.assertIn("tools/ci/compiler.py status", changed)

    def test_compiler_probes_cache_at_compiler_path_and_builds_only_on_miss(self):
        comp = self.jobs["compiler"]
        self.assertIn("tools/ci/compiler.py key --rev HEAD --root .", comp)
        self.assertIn("path: ${{ runner.temp }}/compiler", comp)
        self.assertIn("lookup-only: true", comp)
        self.assertIn("if: ${{ steps.have.outputs.cache-hit != 'true' }}", comp)
        self.assertIn("uses: ./.github/actions/compiler", comp)

    def test_bench_prebuilds_prerequisites_restores_baseline_and_probes_pmu(self):
        bench = self.jobs["bench"]
        self.assertIn("runs-on: ubuntu-24.04", bench)
        self.assertIn("compiler-key: ${{ needs.compiler.outputs.built != 'true' && needs.compiler.outputs.key || '' }}", bench)
        self.assertIn("--jobs=4 --local_resources=cpu=4 --local_resources=memory=14000", bench)
        self.assertIn("--output_groups=code //library/{core,os,access,heap,global,alloc,std}", bench)
        self.assertIn("//bazel:checked_linux_logic", bench)
        self.assertIn("actions/artifacts?name=bench-baseline&per_page=100&page=$page", bench)
        self.assertIn('if [ "$id" = "$RUN_ID" ]; then', bench)
        self.assertIn("perf stat -x , -e instructions:u -- true", bench)
        self.assertIn("COUNTER=perf", bench)
        self.assertIn("LIMIT=2.0", bench)
        self.assertIn("COUNTER=wall", bench)
        self.assertIn("LIMIT=none", bench)
        self.assertIn("--proof-limit none", bench)
        self.assertIn("tools/bench/nightly.py", bench)
        self.assertIn("name: bench-results", bench)
        self.assertIn('exit "${STATUS:-1}"', bench)

    def test_baseline_is_uploaded_only_when_benchmarks_pass_on_main(self):
        bench = self.jobs["bench"]
        self.assertIn("name: bench-baseline", bench)
        block = bench[:bench.index("name: bench-baseline")]
        step = block[block.rindex("      - "):]
        self.assertIn("if: ${{ steps.run.outputs.status == '0' && github.ref == 'refs/heads/main' }}", step)

    def test_a_bench_night_with_a_skipped_job_is_red_when_a_compiler_is_pinned(self):
        report = self.jobs["report"]
        self.assertIn("PINNED: ${{ needs.changed.outputs.pinned }}", report)
        self.assertIn('if [ "$PINNED" = true ]; then case " $RESULTS " in *" skipped "*) state=red;; esac; fi', report)

    def test_a_red_bench_night_makes_the_run_red_too(self):
        report = self.jobs["report"]
        self.assertIn('--title "CI lane red: nightly-bench"', report)
        self.assertIn('if [ "$state" = red ]; then exit 1; fi', report)
        self.assertLess(report.index("lanes.py report"), report.index('if [ "$state" = red ]; then exit 1; fi'))


class StepBehavior(unittest.TestCase):
    """Execute the real bash steps of nightly-bench.yml with stubbed tools."""

    def setUp(self):
        self.workflow = text(BENCH)
        self.jobs = jobs(self.workflow)

    def run_baseline_step(self, gh_body, run_id="999"):
        script = step_script(self.jobs["bench"], "name: Download previous baseline")
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            gh = tmp / "gh"
            gh.write_text("#!/usr/bin/env bash\n" + gh_body + "\n", encoding="utf-8", newline="\n")
            os.chmod(gh, 0o755)
            summary = tmp / "summary"
            summary.write_text("", encoding="utf-8")
            runner_temp = tmp / "runner"
            runner_temp.mkdir()
            env = dict(
                os.environ,
                FAKE_DIR=str(tmp),
                GH_TOKEN="x",
                REPO="o/r",
                RUN_ID=run_id,
                RUNNER_TEMP=str(runner_temp),
                GITHUB_STEP_SUMMARY=str(summary),
            )
            done = run_bash(script, ROOT, env)
            baseline = runner_temp / "results" / "baseline.json"
            return done, baseline.read_text(encoding="utf-8") if baseline.is_file() else None, summary.read_text(encoding="utf-8")

    def test_baseline_download_paginates_and_filters_to_main_nightly_bench(self):
        gh_body = """
if [ "$1" = api ]; then
  case "$2" in
    *"actions/artifacts?name=bench-baseline&per_page=100&page=1")
      printf '100\\n999\\n501\\n'
      exit 0;;
    *"actions/artifacts?name=bench-baseline&per_page=100&page=2")
      printf '1\\n502\\n'
      exit 0;;
    *"actions/runs/501")
      echo ".github/workflows/other.yml|main|completed|success|o/r"
      exit 0;;
    *"actions/runs/502")
      echo ".github/workflows/nightly-bench.yml|main|completed|success|o/r"
      exit 0;;
  esac
  exit 1
elif [ "$1" = run ] && [ "$2" = download ] && [ "$3" = 502 ]; then
  out=""
  while [ $# -gt 0 ]; do
    if [ "$1" = --dir ]; then out="$2"; shift 2; else shift; fi
  done
  printf '{"commit":"base502"}\\n' > "$out/baseline.json"
  exit 0
fi
exit 1
"""
        done, baseline, summary = self.run_baseline_step(gh_body)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("base502", baseline or "")
        self.assertIn("Restored baseline from run 502.", summary)

    def test_baseline_download_accepts_workflow_path_with_ref_suffix(self):
        for ref_suffix in ("@main", "@refs/heads/main"):
            gh_body = f"""
if [ "$1" = api ]; then
  case "$2" in
    *"actions/artifacts?name=bench-baseline&per_page=100&page=1")
      printf '2\\n501\\n502\\n'
      exit 0;;
    *"actions/runs/501")
      echo ".github/workflows/other.yml|main|completed|success|o/r"
      exit 0;;
    *"actions/runs/502")
      echo ".github/workflows/nightly-bench.yml{ref_suffix}|main|completed|success|o/r"
      exit 0;;
  esac
  exit 1
elif [ "$1" = run ] && [ "$2" = download ] && [ "$3" = 502 ]; then
  out=""
  while [ $# -gt 0 ]; do
    if [ "$1" = --dir ]; then out="$2"; shift 2; else shift; fi
  done
  printf '{{"commit":"base502"}}\\n' > "$out/baseline.json"
  exit 0
fi
exit 1
"""
            done, baseline, summary = self.run_baseline_step(gh_body)
            self.assertEqual(done.returncode, 0, f"{ref_suffix}: {done.stderr}")
            self.assertIn("base502", baseline or "")
            self.assertIn("Restored baseline from run 502.", summary)

    def test_baseline_download_handles_genuine_empty_history(self):
        gh_body = """
if [ "$1" = api ]; then
  echo "0"
  exit 0
fi
exit 1
"""
        done, baseline, summary = self.run_baseline_step(gh_body)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(baseline)
        self.assertIn("No previous bench-baseline artifact found on main.", summary)

    def test_baseline_download_fails_on_api_or_download_error(self):
        # API error while listing artifacts must fail non-zero (never silent PASS).
        done, baseline, _ = self.run_baseline_step('echo "HTTP 500" >&2; exit 1')
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(baseline)

        # API error while checking a candidate run must fail non-zero.
        gh_run_err = """
if [ "$1" = api ]; then
  case "$2" in
    *"actions/artifacts"*) printf '1\\n502\\n'; exit 0;;
    *"actions/runs/502") echo "HTTP 502" >&2; exit 1;;
  esac
fi
exit 1
"""
        done, _, _ = self.run_baseline_step(gh_run_err)
        self.assertNotEqual(done.returncode, 0)

        # Download error after finding a valid artifact must fail non-zero.
        gh_dl_err = """
if [ "$1" = api ]; then
  case "$2" in
    *"actions/artifacts"*) printf '1\\n502\\n'; exit 0;;
    *"actions/runs/502") echo ".github/workflows/nightly-bench.yml|main|completed|success|o/r"; exit 0;;
  esac
elif [ "$1" = run ] && [ "$2" = download ]; then
  echo "download failed" >&2
  exit 1
fi
exit 1
"""
        done, _, _ = self.run_baseline_step(gh_dl_err)
        self.assertNotEqual(done.returncode, 0)

    def run_pin_step(self, compiler_exit, stdout="", stderr=""):
        script = step_script(self.jobs["changed"], "id: pin")
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            stdout_file = tmp / "fake_stdout"
            stderr_file = tmp / "fake_stderr"
            stdout_file.write_text(stdout, encoding="utf-8", newline="\n")
            stderr_file.write_text(stderr, encoding="utf-8", newline="\n")
            py = tmp / "python3"
            py.write_text(
                f'#!/usr/bin/env bash\ncat "{stdout_file.as_posix()}"\ncat "{stderr_file.as_posix()}" >&2\nexit {compiler_exit}\n',
                encoding="utf-8",
                newline="\n",
            )
            os.chmod(py, 0o755)
            out = tmp / "output"
            out.write_text("", encoding="utf-8")
            summary = tmp / "summary"
            summary.write_text("", encoding="utf-8")
            env = dict(
                os.environ,
                FAKE_DIR=str(tmp),
                GITHUB_OUTPUT=str(out),
                GITHUB_STEP_SUMMARY=str(summary),
            )
            done = run_bash(script, ROOT, env)
            return done, out.read_text(encoding="utf-8"), summary.read_text(encoding="utf-8")

    def test_broken_compiler_config_fails_pin_step_red(self):
        done0, out0, _ = self.run_pin_step(0, stdout="pinned\n")
        self.assertEqual(done0.returncode, 0, done0.stderr)
        self.assertIn("pinned=true", out0)

        done1, out1, summary1 = self.run_pin_step(1, stdout="not pinned\n")
        self.assertEqual(done1.returncode, 0, done1.stderr)
        self.assertIn("pinned=false", out1)
        self.assertIn("No compiler is pinned yet", summary1)

        done2, out2, _ = self.run_pin_step(2, stderr="the sha256 is not 64 lowercase hex digits\n")
        self.assertEqual(done2.returncode, 2)
        self.assertNotIn("pinned=false", out2)

    def test_exit_1_with_traceback_or_unexpected_output_fails_pin_step_red(self):
        done_tb, out_tb, _ = self.run_pin_step(
            1,
            stderr="Traceback (most recent call last):\nTypeError: expected str\n",
        )
        self.assertEqual(done_tb.returncode, 1)
        self.assertNotIn("pinned=false", out_tb)
        self.assertIn("TypeError: expected str", done_tb.stderr)

        done_weird, out_weird, _ = self.run_pin_step(1, stdout="unexpected output\n")
        self.assertEqual(done_weird.returncode, 1)
        self.assertNotIn("pinned=false", out_weird)

        done_both, out_both, _ = self.run_pin_step(1, stdout="not pinned\n", stderr="warning\n")
        self.assertEqual(done_both.returncode, 1)
        self.assertNotIn("pinned=false", out_both)

        # Trailing extra newlines and newline-only stderr must not be stripped by command substitution.
        done_nl, out_nl, _ = self.run_pin_step(1, stdout="not pinned\n\n")
        self.assertEqual(done_nl.returncode, 1)
        self.assertNotIn("pinned=false", out_nl)

        done_err_nl, out_err_nl, _ = self.run_pin_step(1, stdout="not pinned\n", stderr="\n")
        self.assertEqual(done_err_nl.returncode, 1)
        self.assertNotIn("pinned=false", out_err_nl)

        # Exit 0 with unexpected output or non-empty stderr must fail non-zero.
        done_ok_weird, out_ok_weird, _ = self.run_pin_step(0, stdout="something else\n")
        self.assertEqual(done_ok_weird.returncode, 1)
        self.assertNotIn("pinned=true", out_ok_weird)

        done_ok_err, out_ok_err, _ = self.run_pin_step(0, stdout="pinned\n", stderr="\n")
        self.assertEqual(done_ok_err.returncode, 1)
        self.assertNotIn("pinned=true", out_ok_err)

    def run_measure_step(self, perf_body=None):
        script = step_script(self.jobs["bench"], "name: Measure and compare benchmarks")
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            log = tmp / "nightly.log"
            py = tmp / "python3"
            py.write_text(f'#!/usr/bin/env bash\necho "$@" >> "{log.as_posix()}"\n', encoding="utf-8", newline="\n")
            os.chmod(py, 0o755)
            if perf_body is not None:
                perf = tmp / "perf"
                perf.write_text("#!/usr/bin/env bash\n" + perf_body + "\n", encoding="utf-8", newline="\n")
                os.chmod(perf, 0o755)
            out = tmp / "output"
            out.write_text("", encoding="utf-8")
            summary = tmp / "summary"
            summary.write_text("", encoding="utf-8")
            runner_temp = tmp / "runner"
            (runner_temp / "results").mkdir(parents=True)
            env = dict(
                os.environ,
                FAKE_DIR=str(tmp),
                SHA="a" * 40,
                RUNNER_TEMP=str(runner_temp),
                GITHUB_OUTPUT=str(out),
                GITHUB_STEP_SUMMARY=str(summary),
            )
            done = run_bash(script, ROOT, env)
            calls = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
            return done, calls, out.read_text(encoding="utf-8"), summary.read_text(encoding="utf-8")

    def test_perf_probe_rejects_not_supported_exit_zero_and_selects_wall(self):
        done, calls, out, summary = self.run_measure_step(
            'printf "<not supported>,,instructions:u,0,100.00,,\\n" >&2\nexit 0'
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("--counter wall --limit none --proof-limit none", calls[0])
        self.assertIn("status=0", out)
        self.assertIn("hardware PMU instructions:u is unavailable", summary)

    def test_perf_probe_selects_perf_when_numeric_instructions_counted(self):
        done, calls, out, summary = self.run_measure_step(
            'printf "12345,,instructions:u,500,100.00,,\\n" >&2\nexit 0'
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("--counter perf --limit 2.0 --proof-limit none", calls[0])
        self.assertIn("status=0", out)
        self.assertNotIn("hardware PMU instructions:u is unavailable", summary)

    def test_perf_probe_selects_wall_when_perf_fails(self):
        done, calls, out, summary = self.run_measure_step('echo "permission denied" >&2\nexit 1')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("--counter wall --limit none --proof-limit none", calls[0])
        self.assertIn("status=0", out)
        self.assertIn("hardware PMU instructions:u is unavailable", summary)

    def run_report_step(self, results, pinned, event="schedule"):
        script = step_script(self.jobs["report"], "lanes.py report")
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            log = tmp / "lanes.log"
            py = tmp / "python3"
            py.write_text(f'#!/usr/bin/env bash\necho "$@" >> "{log.as_posix()}"\n', encoding="utf-8", newline="\n")
            os.chmod(py, 0o755)
            env = dict(
                os.environ,
                FAKE_DIR=str(tmp),
                GH_TOKEN="x",
                REPO="o/r",
                SHA="a" * 40,
                RESULTS=results,
                EVENT=event,
                PINNED=pinned,
                URL="https://github.com/o/r/actions/runs/1",
            )
            done = run_bash(script, ROOT, env)
            calls = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
            return done, calls

    def test_unpinned_run_skips_without_closing_open_issue(self):
        done, calls = self.run_report_step("success skipped skipped", pinned="false")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, [])

    def test_broken_compiler_failure_reports_red_to_lanes(self):
        done, calls = self.run_report_step("failure skipped skipped", pinned="")
        self.assertEqual(len(calls), 1, done.stderr)
        self.assertIn("--state red", calls[0])

    def test_pinned_green_run_reports_green_to_lanes(self):
        done, calls = self.run_report_step("success success success", pinned="true")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("--state green", calls[0])


if __name__ == "__main__":
    unittest.main()
