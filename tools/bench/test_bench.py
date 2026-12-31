# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of the scripts and the suite of tools/bench (no perf required):
    python3 -m unittest discover -s tools/bench -p 'test_*.py'
"""
import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare as C  # noqa: E402
import measure as M  # noqa: E402
import nightly as N  # noqa: E402


class ParsePerf(unittest.TestCase):
    def test_csv_instructions_line(self):
        stderr = "123456789,,instructions:u,45678901,100.00,,\n"
        self.assertEqual(M.parse_instructions(stderr), 123456789)

    def test_hybrid_cpu_pmus_are_summed(self):
        stderr = (
            "100000,,cpu_core/instructions:u/,50000,100.00,,\n"
            "25000,,cpu_atom/instructions:u/,12000,100.00,,\n"
        )
        self.assertEqual(M.parse_instructions(stderr), 125000)

    def test_not_counted_or_not_supported_returns_none(self):
        self.assertIsNone(M.parse_instructions("<not counted>,,instructions:u,0,100.00,,\n"))
        self.assertIsNone(M.parse_instructions("<not supported>,,instructions:u,0,100.00,,\n"))
        self.assertIsNone(M.parse_instructions(""))


class ParseFallbacks(unittest.TestCase):
    def test_summary_and_line_counting(self):
        self.assertEqual(M.count_fallbacks("checked 10 fns; 3 functions fell back to slower generator\n"), 3)
        self.assertEqual(M.count_fallbacks("fallbacks: 4\n"), 4)
        self.assertEqual(M.count_fallbacks("fn a: falling back to slow gen\nfn b: ok\nfn c: fallback used\n"), 2)
        self.assertEqual(M.count_fallbacks("all functions verified cleanly\n"), 0)

    def test_rattle_o3_declined_summary_and_no_double_counting(self):
        out = (
            "note: O3 declined 2 of 12 functions, which aren't optimized\n"
            "note: `foo` is left to the baseline generator (o3: too large)\n"
            "note: `bar` is left to the baseline generator (o3: loop depth)\n"
        )
        self.assertEqual(M.count_fallbacks(out), 2)

    def test_multiple_o3_declined_summaries_are_summed(self):
        out = (
            "note: O3 declined 2 of 10 functions, which aren't optimized\n"
            "note: O3 declined 1 of 4 functions, which aren't optimized\n"
        )
        self.assertEqual(M.count_fallbacks(out), 3)

    def test_rattle_per_function_baseline_generator_notes_without_summary(self):
        out = (
            "note: `alpha` is left to the baseline generator (o3: register pressure)\n"
            "note: `beta` is left to the baseline generator (o3: budget)\n"
        )
        self.assertEqual(M.count_fallbacks(out), 2)

    def test_unrelated_rattle_optimizer_notes_are_not_counted_as_fallbacks(self):
        out = "\n".join([
            "note: `a` isn't simplified (simplify: budget)",
            "note: `b` is simplified only in part (simplify: budget)",
            "note: `c` gets no specializing or inlining (inline: limit)",
            "note: `d` gets a plain frame (frame: large)",
            "note: `e` grew too much, and is optimized again with less (o3: size)",
            "note: `f` stays shared in `caller` (specialize: depth)",
            "note: `g` stays a call in `caller` and 2 more (inline: loop)",
        ]) + "\n"
        self.assertEqual(M.count_fallbacks(out), 0)

    def test_cli_flags_like_no_fallback_are_never_counted_as_fallbacks(self):
        out = "\n".join([
            "rattle build --unproved --no-fallback -O3",
            "error: the first try failed, and `--no-fallback` allows no other: budget",
            "usage: --no-fallback    with -O3, or for a verdict, fail if the first try fails",
            "flags: --fallback --no-fallback=1 --fallback=2 no-fallback fallback-mode",
        ]) + "\n"
        self.assertEqual(M.count_fallbacks(out), 0)

    def test_whole_build_retry_fallback_notes_from_notes_rt_are_counted(self):
        self.assertEqual(
            M.count_fallbacks("note: the first try failed, so the library isn't optimized: budget\n"),
            1,
        )
        self.assertEqual(
            M.count_fallbacks("note: the specialized program failed a check, so nothing is optimized: check\n"),
            1,
        )
        self.assertEqual(
            M.count_fallbacks("note: the optimized MIR failed a check, so nothing is specialized or inlined: check\n"),
            1,
        )
        combined = (
            "note: the first try failed, so the library isn't optimized: budget\n"
            "note: O3 declined 2 of 10 functions, which aren't optimized\n"
        )
        self.assertEqual(M.count_fallbacks(combined), 3)
        self.assertEqual(
            M.count_fallbacks("note: the first try failed, so the library isn't optimized: fallback budget\n"),
            1,
        )

    def test_custom_pattern(self):
        self.assertEqual(M.count_fallbacks("SLOW_GEN a\nOK b\nSLOW_GEN c\n", pattern=r"^SLOW_GEN\b"), 2)


def perf_says(cmd, text):
    """What `perf stat -o FILE` does: write the counts to FILE, not to stderr."""
    Path(cmd[cmd.index("-o") + 1]).write_text(text, encoding="utf-8")


class Measure(unittest.TestCase):
    def test_what_the_measured_program_prints_is_not_counted(self):
        def fake_runner(cmd, cwd, env):
            perf_says(cmd, "# started on today\n\n1000,,instructions:u,500,100.00,,\n")
            return 0, "", "120 instructions selected\n7,,instructions:u,1,100.00,,\n", 0.1

        entry = M.normalize_entry(["build"])
        self.assertEqual(M.measure_perf_entry(entry, root=".", runner=fake_runner)["instructions"], 1000)

    def test_measure_uses_perf_stat_instructions_u_and_takes_median(self):
        seen = []
        counts = iter([1000, 1400, 1100])

        def fake_runner(cmd, cwd, env):
            seen.append((cmd, cwd, env))
            perf_says(cmd, f"{next(counts)},,instructions:u,500,100.00,,\n")
            return 0, "", "", 0.25

        suite = {
            "builds": {"matmul": M.normalize_entry(["build-matmul"])},
            "programs": {},
            "proofs": {},
        }
        res = M.measure_suite(suite, root=Path("/repo"), commit="abc123def4567890", runs=3, runner=fake_runner)
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[0][0][:5] + seen[0][0][6:],
                         ["perf", "stat", "-x", ",", "-o", "-e", "instructions:u", "--", "build-matmul"])
        self.assertEqual(res["builds"]["matmul"]["status"], "ok")
        self.assertEqual(res["builds"]["matmul"]["instructions"], 1100)
        self.assertEqual(res["builds"]["matmul"]["samples"], [1000, 1400, 1100])

    def test_o3_builds_record_fallbacks_under_perf_and_wall_counters(self):
        def fake_perf_runner(cmd, cwd, env):
            perf_says(cmd, "5000,,instructions:u,500,100.00,,\n")
            if "summary" in cmd:
                err = (
                    "note: O3 declined 2 of 10 functions, which aren't optimized\n"
                    "note: `f` is left to the baseline generator (o3: budget)\n"
                    "note: `g` is left to the baseline generator (o3: size)\n"
                )
            elif "perfn" in cmd:
                err = "note: `h` is left to the baseline generator (o3: loop depth)\n"
            else:
                err = "args: --no-fallback\n"
            return 0, "", err, 0.3

        def fake_wall_runner(cmd, cwd, env):
            if "summary" in cmd:
                return 0, "", "note: O3 declined 3 of 12 functions, which aren't optimized\n", 0.4
            if "perfn" in cmd:
                return 0, "", "note: `k` is left to the baseline generator (o3: budget)\n", 0.4
            return 0, "", "args: --no-fallback\n", 0.2

        suite = {
            "builds": {
                "summary": M.normalize_entry(["build", "summary"]),
                "perfn": M.normalize_entry(["build", "perfn"]),
                "clean": M.normalize_entry(["build", "clean"]),
            },
            "programs": {"p": M.normalize_entry(["run", "p"])},
            "proofs": {},
        }
        perf_res = M.measure_suite(suite, root=Path("/repo"), commit="abc123", counter="perf", runner=fake_perf_runner)
        self.assertEqual(perf_res["builds"]["summary"]["fallbacks"], 2)
        self.assertEqual(perf_res["builds"]["perfn"]["fallbacks"], 1)
        self.assertEqual(perf_res["builds"]["clean"]["fallbacks"], 0)
        self.assertNotIn("fallbacks", perf_res["programs"]["p"])

        wall_res = M.measure_suite(suite, root=Path("/repo"), commit="abc123", counter="wall", runner=fake_wall_runner)
        self.assertEqual(wall_res["builds"]["summary"]["fallbacks"], 3)
        self.assertEqual(wall_res["builds"]["perfn"]["fallbacks"], 1)
        self.assertEqual(wall_res["builds"]["clean"]["fallbacks"], 0)
        self.assertNotIn("fallbacks", wall_res["programs"]["p"])

    def test_failed_command_or_uncounted_perf_is_recorded_as_failed(self):
        def fake_runner(cmd, cwd, env):
            if "broken" in cmd:
                return 2, "", "compiler crashed\n", 0.1
            return 0, "", "<not counted>,,instructions:u,0,100.00,,\n", 0.1

        suite = {
            "builds": {"broken": M.normalize_entry(["broken"]), "uncounted": M.normalize_entry(["ok"])},
            "programs": {},
            "proofs": {},
        }
        res = M.measure_suite(suite, root=Path("/repo"), commit="deadbeef0000", runner=fake_runner)
        self.assertEqual(res["builds"]["broken"]["status"], "failed")
        self.assertEqual(res["builds"]["broken"]["exit"], 2)
        self.assertEqual(res["builds"]["uncounted"]["status"], "failed")
        self.assertTrue(M.has_failures(res))

    def test_missing_perf_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc = M.main(
                ["--build", "m=echo hi", "--commit", "111122223333", "--out-dir", tmp],
                runner=lambda *a, **k: (0, "", "", 0.0),
                which=lambda _: None,
            )
            self.assertEqual(rc, 2)

    def test_wall_counter_measures_seconds_without_perf_and_never_forges_instructions(self):
        seen = []
        times = iter([1.2, 0.8, 1.0, 0.4, 0.5, 0.6])

        def fake_runner(cmd, cwd, env):
            seen.append(cmd)
            return 0, "", "", next(times)

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "wall.json"
            rc = M.main(
                [
                    "--build", "b=compile",
                    "--program", "p=run",
                    "--counter", "wall",
                    "--runs", "3",
                    "--commit", "111122223333",
                    "--out", str(out_file),
                ],
                runner=fake_runner,
                which=lambda _: None,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(seen, [["compile"]] * 3 + [["run"]] * 3)
            data = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(data["event"], "seconds")
            self.assertEqual(data["builds"]["b"]["seconds"], 1.0)
            self.assertEqual(data["programs"]["p"]["seconds"], 0.5)
            self.assertNotIn("instructions", data["builds"]["b"])
            self.assertNotIn("instructions", data["programs"]["p"])

    def test_wall_counter_records_failed_command(self):
        def fake_runner(cmd, cwd, env):
            return 3, "", "failed to link\n", 0.2

        res = M.measure_suite(
            {"builds": {"b": M.normalize_entry(["build"])}, "programs": {}, "proofs": {}},
            root=Path("/repo"),
            commit="deadbeef0000",
            counter="wall",
            runner=fake_runner,
        )
        self.assertEqual(res["event"], "seconds")
        self.assertEqual(res["builds"]["b"]["status"], "failed")
        self.assertEqual(res["builds"]["b"]["exit"], 3)
        self.assertTrue(M.has_failures(res))

    def test_proofs_run_in_suite_insertion_order_not_alphabetical(self):
        order = []

        def fake_runner(cmd, cwd, env):
            order.append(cmd[-1])
            return 0, "", "", 0.5

        with tempfile.TemporaryDirectory() as tmp:
            suite_file = Path(tmp) / "suite.json"
            suite_file.write_text(json.dumps({
                "proofs": {
                    "core": ["prove", "core"],
                    "std": ["prove", "std"],
                    "bank": ["prove", "bank"],
                    "alpha": ["prove", "alpha"],
                }
            }), encoding="utf-8")
            out_file = Path(tmp) / "out.json"
            rc = M.main(
                ["--suite", str(suite_file), "--commit", "abcd1234", "--out", str(out_file)],
                runner=fake_runner,
                which=lambda _: None,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(order, ["core", "std", "bank", "alpha"])
            raw = out_file.read_text(encoding="utf-8")
            # Output JSON still keeps sort_keys=True for deterministic diffs.
            self.assertLess(raw.index('"alpha"'), raw.index('"core"'))

    def test_writes_one_file_per_commit_and_roundtrips_with_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            suite_file = tmp_path / "suite.json"
            suite_file.write_text(json.dumps({
                "builds": {"matmul": ["build", "matmul"], "zlib": ["build", "zlib"]},
                "programs": {"matmul": ["run", "matmul"], "zlib": ["run", "zlib"]},
                "proofs": {"core": ["prove", "core"]},
            }), encoding="utf-8")
            out_dir = tmp_path / "results"

            def make_runner(build_m, build_z, prog_m, prog_z, proof_s, proof_out):
                def runner(cmd, cwd, env):
                    if cmd[-2:] == ["build", "matmul"]:
                        perf_says(cmd, f"{build_m},,instructions:u,1,100.00,,\n")
                        return 0, "", "", 0.5
                    if cmd[-2:] == ["build", "zlib"]:
                        perf_says(cmd, f"{build_z},,instructions:u,1,100.00,,\n")
                        return 0, "", "", 0.5
                    if cmd[-2:] == ["run", "matmul"]:
                        perf_says(cmd, f"{prog_m},,instructions:u,1,100.00,,\n")
                        return 0, "", "", 0.2
                    if cmd[-2:] == ["run", "zlib"]:
                        perf_says(cmd, f"{prog_z},,instructions:u,1,100.00,,\n")
                        return 0, "", "", 0.2
                    if cmd == ["prove", "core"]:
                        return 0, proof_out, "", proof_s
                    raise AssertionError(f"unexpected cmd: {cmd}")
                return runner

            rc1 = M.main(
                ["--suite", str(suite_file), "--commit", "aaaa111122223333", "--out-dir", str(out_dir)],
                runner=make_runner(1000, 2000, 5000, 8000, 10.0, "1 function fell back\n"),
                which=lambda _: "/usr/bin/perf",
            )
            rc2 = M.main(
                ["--suite", str(suite_file), "--commit", "bbbb444455556666", "--out-dir", str(out_dir)],
                runner=make_runner(1010, 2200, 4500, 8050, 12.0, "3 functions fell back\n"),
                which=lambda _: "/usr/bin/perf",
            )
            self.assertEqual((rc1, rc2), (0, 0))
            base_file = out_dir / "aaaa11112222.json"
            head_file = out_dir / "bbbb44445555.json"
            self.assertTrue(base_file.is_file())
            self.assertTrue(head_file.is_file())

            buf = io.StringIO()
            rc_cmp = C.main([str(base_file), str(head_file), "--limit", "2.0", "--proof-limit", "10.0"], out=buf)
            text = buf.getvalue()
            self.assertEqual(rc_cmp, 1)
            # build/zlib (+10%), program/matmul (-10%), proof/core seconds (+20%) and fallbacks (+2) moved;
            # build/matmul (+1%) and program/zlib (+0.625%) stayed within the 2% limit.
            self.assertIn("builds/zlib", text)
            self.assertIn("programs/matmul", text)
            self.assertIn("proofs/core (seconds)", text)
            self.assertIn("proofs/core (fallbacks)", text)
            self.assertNotIn("builds/matmul", text)
            self.assertNotIn("programs/zlib", text)


class Compare(unittest.TestCase):
    def sample(self, commit, builds=None, programs=None, proofs=None):
        return {
            "schema": 1,
            "commit": commit,
            "builds": builds or {},
            "programs": programs or {},
            "proofs": proofs or {},
        }

    def test_within_limit_and_exact_boundary_pass(self):
        base = self.sample("aaa", builds={"a": {"status": "ok", "instructions": 1000}})
        head = self.sample("bbb", builds={"a": {"status": "ok", "instructions": 1020}})
        rep = C.compare(base, head, limit=2.0)
        self.assertEqual(rep["moved"], [])
        self.assertIn("No metric moved", C.render_text(rep))

    def test_above_limit_names_regressions_and_improvements(self):
        base = self.sample("aaa", programs={
            "slow": {"status": "ok", "instructions": 1000},
            "fast": {"status": "ok", "instructions": 1000},
        })
        head = self.sample("bbb", programs={
            "slow": {"status": "ok", "instructions": 1050},
            "fast": {"status": "ok", "instructions": 940},
        })
        rep = C.compare(base, head, limit=2.0)
        self.assertEqual(len(rep["regressions"]), 1)
        self.assertEqual(rep["regressions"][0]["name"], "slow")
        self.assertEqual(len(rep["improvements"]), 1)
        self.assertEqual(rep["improvements"][0]["name"], "fast")
        md = C.render_markdown(rep)
        self.assertIn("`slow`", md)
        self.assertIn("+5.00% (slower)", md)
        self.assertIn("-6.00% (faster)", md)

    def test_regressions_only_flag_ignores_improvements_for_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = Path(tmp) / "b.json"
            h = Path(tmp) / "h.json"
            b.write_text(json.dumps(self.sample("aaa", programs={"p": {"status": "ok", "instructions": 1000}})), encoding="utf-8")
            h.write_text(json.dumps(self.sample("bbb", programs={"p": {"status": "ok", "instructions": 900}})), encoding="utf-8")
            self.assertEqual(C.main([str(b), str(h), "--limit", "2.0"], out=io.StringIO()), 1)
            self.assertEqual(C.main([str(b), str(h), "--limit", "2.0", "--regressions-only"], out=io.StringIO()), 0)

    def test_zero_baseline_and_added_removed_failed(self):
        base = self.sample(
            "aaa",
            builds={
                "gone": {"status": "ok", "instructions": 100},
                "broken": {"status": "ok", "instructions": 100},
            },
            proofs={"p": {"status": "ok", "seconds": 1.0, "fallbacks": 0}},
        )
        head = self.sample(
            "bbb",
            builds={
                "new": {"status": "ok", "instructions": 100},
                "broken": {"status": "failed", "error": "boom"},
            },
            proofs={"p": {"status": "ok", "seconds": 1.0, "fallbacks": 2}},
        )
        rep = C.compare(base, head, limit=2.0)
        self.assertEqual(rep["added"], [{"section": "builds", "name": "new"}])
        self.assertEqual(rep["removed"], [{"section": "builds", "name": "gone"}])
        self.assertEqual(len(rep["failed"]), 1)
        self.assertEqual(rep["failed"][0]["name"], "broken")
        self.assertEqual(len(rep["moved"]), 1)
        self.assertEqual(rep["moved"][0]["metric"], "fallbacks")
        self.assertEqual(rep["moved"][0]["delta"], 2)

    def test_build_fallback_regression_is_detected_by_compare_and_nightly(self):
        base = self.sample("aaa", builds={"matmul": {"status": "ok", "instructions": 1000, "fallbacks": 0}})
        head = self.sample("bbb", builds={"matmul": {"status": "ok", "instructions": 1005, "fallbacks": 2}})
        rep = C.compare(base, head, limit=2.0, fallback_limit=0)
        self.assertEqual(len(rep["regressions"]), 1)
        self.assertEqual(rep["regressions"][0]["section"], "builds")
        self.assertEqual(rep["regressions"][0]["name"], "matmul")
        self.assertEqual(rep["regressions"][0]["metric"], "fallbacks")
        self.assertEqual(rep["regressions"][0]["delta"], 2)

        with tempfile.TemporaryDirectory() as folder:
            suite = Path(folder) / "suite.json"
            suite.write_text(json.dumps({"builds": {"matmul": ["build", "matmul"]}}), encoding="utf-8")
            report = Path(folder) / "report.md"

            def run_night(commit, err):
                out = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = N.main(
                        ["--results", folder, "--suite", str(suite), "--commit", commit,
                         "--counter", "wall", "--limit", "15.0", "--report", str(report)],
                        out=out,
                        runner=lambda cmd, cwd, env: (0, "", err, 1.0),
                        which=lambda _: None,
                    )
                return rc, report.read_text(encoding="utf-8")

            rc1, md1 = run_night("aaaa1111", "")
            self.assertEqual(rc1, 0)
            self.assertIn("0 fallbacks", md1)
            rc2, md2 = run_night("bbbb2222", "note: O3 declined 1 of 4 functions, which aren't optimized\n")
            self.assertEqual(rc2, 1)
            self.assertIn("builds", md2)
            self.assertIn("fallbacks", md2)
            self.assertIn("Verdict: **FAIL**", md2)

    def test_invalid_input_returns_exit_2(self):
        self.assertEqual(C.main(["/no/such/base.json", "/no/such/head.json"], out=io.StringIO()), 2)

    def test_wall_event_defaults_to_advisory_timing_and_still_supports_explicit_limit(self):
        base = {
            "schema": 1,
            "commit": "aaa",
            "event": "seconds",
            "builds": {"b": {"status": "ok", "seconds": 10.0, "fallbacks": 0}},
            "programs": {"p": {"status": "ok", "seconds": 0.002}},
            "proofs": {"core": {"status": "ok", "seconds": 20.0, "fallbacks": 0}},
        }
        head = {
            "schema": 1,
            "commit": "bbb",
            "event": "seconds",
            "builds": {"b": {"status": "ok", "seconds": 12.0, "fallbacks": 0}},
            "programs": {"p": {"status": "ok", "seconds": 0.003}},
            "proofs": {"core": {"status": "ok", "seconds": 25.0, "fallbacks": 0}},
        }
        # Default under event == "seconds": timings are shown only, not regressions.
        rep_adv = C.compare(base, head)
        self.assertEqual(rep_adv["event"], "seconds")
        self.assertEqual(rep_adv["metric"], "seconds")
        self.assertIsNone(rep_adv["limits"]["seconds_pct"])
        self.assertIsNone(rep_adv["limits"]["proof_seconds_pct"])
        self.assertEqual(rep_adv["moved"], [])
        self.assertEqual(rep_adv["regressions"], [])
        self.assertEqual(len(rep_adv["advisory"]), 3)
        text_adv = C.render_text(rep_adv)
        self.assertIn("seconds shown only, proofs shown only", text_adv)
        self.assertIn("0.002s -> 0.003s  +50.00% (slower)", text_adv)
        self.assertIn("20.000s -> 25.000s  +25.00% (slower)", text_adv)
        md_adv = C.render_markdown(rep_adv)
        self.assertIn("Timings (shown only, not gated)", md_adv)
        self.assertIn("0.002s | 0.003s | +50.00% (slower)", md_adv)

        # Explicit numeric limits still enforce thresholds when requested.
        rep = C.compare(base, head, limit=15.0, proof_limit=10.0)
        self.assertEqual(len(rep["regressions"]), 3)
        self.assertEqual(rep["advisory"], [])
        text = C.render_text(rep)
        self.assertIn("seconds >15.0%", text)
        self.assertIn("10.000s -> 12.000s", text)

    def test_perf_mode_keeps_two_percent_limit_while_proof_limit_none_is_display_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = Path(tmp) / "b.json"
            h_ok = Path(tmp) / "h_ok.json"
            h_slow = Path(tmp) / "h_slow.json"
            b.write_text(json.dumps({
                "schema": 1, "commit": "aaa", "event": "instructions:u",
                "builds": {"b": {"status": "ok", "instructions": 1000, "fallbacks": 0}},
                "programs": {"p": {"status": "ok", "instructions": 1000}},
                "proofs": {"core": {"status": "ok", "seconds": 20.0, "fallbacks": 0}},
            }), encoding="utf-8")
            # Program within 2% (+1%), proof slower by +25% -> PASS with --proof-limit none.
            h_ok.write_text(json.dumps({
                "schema": 1, "commit": "bbb", "event": "instructions:u",
                "builds": {"b": {"status": "ok", "instructions": 1010, "fallbacks": 0}},
                "programs": {"p": {"status": "ok", "instructions": 1010}},
                "proofs": {"core": {"status": "ok", "seconds": 25.0, "fallbacks": 0}},
            }), encoding="utf-8")
            # Program slower by +5% -> FAIL even with --proof-limit none.
            h_slow.write_text(json.dumps({
                "schema": 1, "commit": "ccc", "event": "instructions:u",
                "builds": {"b": {"status": "ok", "instructions": 1010, "fallbacks": 0}},
                "programs": {"p": {"status": "ok", "instructions": 1050}},
                "proofs": {"core": {"status": "ok", "seconds": 20.0, "fallbacks": 0}},
            }), encoding="utf-8")
            out_ok = io.StringIO()
            self.assertEqual(C.main([str(b), str(h_ok), "--limit", "2.0", "--proof-limit", "none", "--regressions-only"], out=out_ok), 0)
            self.assertIn("20.000s -> 25.000s  +25.00% (slower)", out_ok.getvalue())
            out_slow = io.StringIO()
            self.assertEqual(C.main([str(b), str(h_slow), "--limit", "2.0", "--proof-limit", "none", "--regressions-only"], out=out_slow), 1)
            self.assertIn("programs/p (instructions)", out_slow.getvalue())

    def test_mismatched_events_return_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = Path(tmp) / "b.json"
            h = Path(tmp) / "h.json"
            b.write_text(json.dumps({"event": "instructions:u", "builds": {"a": {"status": "ok", "instructions": 100}}}), encoding="utf-8")
            h.write_text(json.dumps({"event": "seconds", "builds": {"a": {"status": "ok", "seconds": 1.0}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                C.compare(json.loads(b.read_text(encoding="utf-8")), json.loads(h.read_text(encoding="utf-8")))
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(C.main([str(b), str(h)], out=io.StringIO()), 2)

    def test_empty_or_malformed_baseline_returns_exit_2(self):
        head = {"event": "seconds", "builds": {"b": {"status": "ok", "seconds": 1.0}}}
        for bad_base in (
            {"event": "seconds"},
            {"event": "seconds", "builds": {}, "programs": {}, "proofs": {}},
            {"event": "seconds", "builds": []},
            {"event": "seconds", "proofs": "bad"},
        ):
            with self.assertRaises(ValueError):
                C.compare(bad_base, head)
            with tempfile.TemporaryDirectory() as tmp:
                b = Path(tmp) / "b.json"
                h = Path(tmp) / "h.json"
                b.write_text(json.dumps(bad_base), encoding="utf-8")
                h.write_text(json.dumps(head), encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = C.main([str(b), str(h)], out=io.StringIO())
                self.assertEqual(rc, 2)
                self.assertIn("compare.py:", err.getvalue())

    def test_malformed_fallbacks_count_returns_exit_2(self):
        head = {
            "event": "seconds",
            "builds": {"bank": {"status": "ok", "seconds": 1.0, "fallbacks": 3}},
            "proofs": {"matmul": {"status": "ok", "seconds": 1.0, "fallbacks": 3}},
        }
        for bad_val in (None, "0", False, -1, []):
            for section, name in (("builds", "bank"), ("proofs", "matmul")):
                base = {
                    "event": "seconds",
                    "builds": {"bank": {"status": "ok", "seconds": 1.0, "fallbacks": 0}},
                    "proofs": {"matmul": {"status": "ok", "seconds": 1.0, "fallbacks": 0}},
                }
                base[section][name]["fallbacks"] = bad_val
                with self.assertRaises(ValueError):
                    C.compare(base, head)
                with tempfile.TemporaryDirectory() as tmp:
                    b = Path(tmp) / "b.json"
                    h = Path(tmp) / "h.json"
                    b.write_text(json.dumps(base), encoding="utf-8")
                    h.write_text(json.dumps(head), encoding="utf-8")
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(C.main([str(b), str(h)], out=io.StringIO()), 2)


class Gone(unittest.TestCase):
    def test_a_benchmark_that_is_gone_fails_unless_it_is_meant(self):
        with tempfile.TemporaryDirectory() as folder:
            base, head = Path(folder) / "base.json", Path(folder) / "head.json"
            base.write_text(json.dumps({"builds": {"a": {"status": "ok", "instructions": 1}}}), encoding="utf-8")
            head.write_text(json.dumps({"builds": {}}), encoding="utf-8")
            self.assertEqual(C.main([str(base), str(head)], out=io.StringIO()), 1)
            self.assertEqual(C.main([str(base), str(head), "--allow-removed"], out=io.StringIO()), 0)


class Nightly(unittest.TestCase):
    def night(self, folder, commit, count, code=0):
        def fake_runner(cmd, cwd, env):
            perf_says(cmd, f"{count},,instructions:u,1,100.00,,\n")
            return code, "", "", 0.1

        suite = Path(folder) / "suite.json"
        suite.write_text(json.dumps({"programs": {"p": ["run"]}}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()):
            rc = N.main(["--results", folder, "--suite", str(suite), "--commit", commit],
                        out=out, runner=fake_runner, which=lambda _: "perf")
        return rc, out.getvalue().splitlines()[-1]

    def baseline(self, folder):
        return json.loads((Path(folder) / "baseline.json").read_text(encoding="utf-8"))["commit"]

    def test_a_slower_night_fails_until_the_cause_is_gone(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.night(folder, "a", 1000), (0, "PASS"))
            self.assertEqual(self.night(folder, "b", 1100), (1, "FAIL"))
            self.assertEqual(self.night(folder, "c", 1100), (1, "FAIL"))
            self.assertEqual(self.baseline(folder), "a")
            self.assertEqual(self.night(folder, "d", 900), (0, "PASS"))
            self.assertEqual(self.baseline(folder), "d")
            self.assertTrue((Path(folder) / "b.json").is_file())

    def test_a_failed_first_night_is_no_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.night(folder, "a", 1000, code=1), (1, "FAIL"))
            self.assertFalse((Path(folder) / "baseline.json").exists())

    def test_a_baseline_that_cannot_be_read_gives_no_verdict_and_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "baseline.json").write_text("cut off {", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                rc = N.main(["--results", folder, "--commit", "a"], out=io.StringIO(),
                            runner=lambda *a, **k: (1, "", "", 0.0), which=lambda _: "perf")
            self.assertEqual(rc, 2)
            self.assertEqual((Path(folder) / "baseline.json").read_text(encoding="utf-8"), "cut off {")

    def test_wall_counter_timing_jitter_passes_and_shows_deltas(self):
        with tempfile.TemporaryDirectory() as folder:
            suite = Path(folder) / "suite.json"
            suite.write_text(json.dumps({
                "builds": {"bank": ["build", "bank"]},
                "programs": {"bank": ["run", "bank"]},
                "proofs": {"core": ["prove", "core"]},
            }), encoding="utf-8")
            report = Path(folder) / "report.md"

            def run_night(commit, build_s, prog_s, proof_s):
                def fake_runner(cmd, cwd, env):
                    if cmd == ["build", "bank"]:
                        return 0, "", "", build_s
                    if cmd == ["run", "bank"]:
                        return 0, "", "", prog_s
                    if cmd == ["prove", "core"]:
                        return 0, "", "", proof_s
                    raise AssertionError(f"unexpected cmd: {cmd}")

                out = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = N.main(
                        ["--results", folder, "--suite", str(suite), "--commit", commit,
                         "--counter", "wall", "--report", str(report)],
                        out=out, runner=fake_runner, which=lambda _: None,
                    )
                return rc, out.getvalue(), report.read_text(encoding="utf-8")

            rc1, _, md1 = run_night("aaaa1111", 0.500, 0.002, 20.0)
            self.assertEqual(rc1, 0)
            self.assertIn("Verdict: **PASS**", md1)
            self.assertEqual(self.baseline(folder), "aaaa1111")

            # Program goes from 0.002s to 0.003s (+50%) and proof goes from 20.0s to 25.0s (+25%):
            # under --counter wall, timing deltas are shown and the night still passes.
            rc2, text2, md2 = run_night("bbbb2222", 0.650, 0.003, 25.0)
            self.assertEqual(rc2, 0)
            self.assertIn("0.002s -> 0.003s  +50.00% (slower)", text2)
            self.assertIn("20.000s -> 25.000s  +25.00% (slower)", text2)
            self.assertIn("PASS", text2.splitlines()[-1])
            self.assertIn("0.002s | 0.003s | +50.00% (slower)", md2)
            self.assertIn("20.000s | 25.000s | +25.00% (slower)", md2)
            self.assertIn("Verdict: **PASS**", md2)
            self.assertEqual(self.baseline(folder), "bbbb2222")

    def test_wall_counter_fails_on_new_fallback_failed_entry_or_missing_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            suite = Path(folder) / "suite.json"
            full_suite = {
                "builds": {"bank": ["build", "bank"]},
                "programs": {"bank": ["run", "bank"]},
                "proofs": {"core": ["prove", "core"]},
            }
            suite.write_text(json.dumps(full_suite), encoding="utf-8")
            report = Path(folder) / "report.md"

            def run_night(commit, build_err="", proof_err="", prog_rc=0, extra=()):
                def fake_runner(cmd, cwd, env):
                    if cmd == ["build", "bank"]:
                        return 0, "", build_err, 0.500
                    if cmd == ["run", "bank"]:
                        return prog_rc, "", "crash\n" if prog_rc else "", 0.002
                    if cmd == ["prove", "core"]:
                        return 0, "", proof_err, 20.0
                    raise AssertionError(f"unexpected cmd: {cmd}")

                out = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = N.main(
                        ["--results", folder, "--suite", str(suite), "--commit", commit,
                         "--counter", "wall", "--report", str(report), *extra],
                        out=out, runner=fake_runner, which=lambda _: None,
                    )
                return rc, out.getvalue(), report.read_text(encoding="utf-8")

            # Establish green baseline.
            self.assertEqual(run_night("aaaa1111")[0], 0)
            self.assertEqual(self.baseline(folder), "aaaa1111")

            # New O3 fallback on build -> FAIL, baseline stays at aaaa1111.
            rc_fb_build, _, md_fb_build = run_night(
                "bbbb2222",
                build_err="note: O3 declined 1 of 5 functions, which aren't optimized\n",
            )
            self.assertEqual(rc_fb_build, 1)
            self.assertIn("fallbacks", md_fb_build)
            self.assertIn("Verdict: **FAIL**", md_fb_build)
            self.assertEqual(self.baseline(folder), "aaaa1111")

            # New whole-build retry fallback (notes.rt:59) on proof -> FAIL, baseline stays at aaaa1111.
            rc_fb_proof, _, md_fb_proof = run_night(
                "cccc3333",
                proof_err="note: the first try failed, so the library isn't optimized: budget\n",
            )
            self.assertEqual(rc_fb_proof, 1)
            self.assertIn("fallbacks", md_fb_proof)
            self.assertIn("Verdict: **FAIL**", md_fb_proof)
            self.assertEqual(self.baseline(folder), "aaaa1111")

            # Failed entry -> FAIL, baseline stays at aaaa1111.
            rc_fail, _, md_fail = run_night("dddd4444", prog_rc=1)
            self.assertEqual(rc_fail, 1)
            self.assertIn("Failed:", md_fail)
            self.assertIn("Verdict: **FAIL**", md_fail)
            self.assertEqual(self.baseline(folder), "aaaa1111")

            # Missing entry (removed from suite) -> FAIL, baseline stays at aaaa1111.
            suite.write_text(json.dumps({
                "builds": {"bank": ["build", "bank"]},
                "programs": {},
                "proofs": {"core": ["prove", "core"]},
            }), encoding="utf-8")
            rc_gone, _, md_gone = run_night("eeee5555")
            self.assertEqual(rc_gone, 1)
            self.assertIn("Removed:", md_gone)
            self.assertIn("Verdict: **FAIL**", md_gone)
            self.assertEqual(self.baseline(folder), "aaaa1111")

            # Restore suite and confirm custom --fallbacks-limit 1 allows +1 fallback -> PASS.
            suite.write_text(json.dumps(full_suite), encoding="utf-8")
            rc_allow, _, md_allow = run_night(
                "ffff6666",
                proof_err="note: O3 declined 1 of 5 functions, which aren't optimized\n",
                extra=("--fallbacks-limit", "1"),
            )
            self.assertEqual(rc_allow, 0)
            self.assertIn("Verdict: **PASS**", md_allow)
            self.assertEqual(self.baseline(folder), "ffff6666")

    def test_counter_mismatch_with_baseline_gives_exit_2_and_keeps_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            suite = Path(folder) / "suite.json"
            suite.write_text(json.dumps({"programs": {"p": ["run"]}}), encoding="utf-8")
            (Path(folder) / "baseline.json").write_text(
                json.dumps({"schema": 1, "commit": "base1", "event": "instructions:u",
                            "builds": {}, "programs": {"p": {"status": "ok", "instructions": 100}}, "proofs": {}}),
                encoding="utf-8",
            )
            report = Path(folder) / "report.md"
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                rc = N.main(
                    ["--results", folder, "--suite", str(suite), "--commit", "head2",
                     "--counter", "wall", "--report", str(report)],
                    out=io.StringIO(), runner=lambda *a, **k: (0, "", "", 0.5), which=lambda _: None,
                )
            self.assertEqual(rc, 2)
            self.assertEqual(self.baseline(folder), "base1")
            self.assertIn("no verdict", report.read_text(encoding="utf-8"))

    def test_non_finite_or_invalid_limits_are_rejected(self):
        base = {"commit": "a", "event": "instructions:u", "builds": {"b": {"status": "ok", "instructions": 1000}}, "programs": {}, "proofs": {}}
        head = {"commit": "b", "event": "instructions:u", "builds": {"b": {"status": "ok", "instructions": 2000}}, "programs": {}, "proofs": {}}
        for bad in ("NaN", "nan", "inf", "-inf", "1e999", "-1", True):
            with self.assertRaises(argparse.ArgumentTypeError):
                C.parse_pct_limit(bad)
        for bad_val in (float("nan"), float("inf"), float("-inf"), -1.0, True):
            with self.assertRaises(ValueError):
                C.compare(base, head, limit=bad_val)
            with self.assertRaises(ValueError):
                C.compare(base, head, proof_limit=bad_val)
        with self.assertRaises(ValueError):
            C.compare(base, head, fallback_limit=True)


class Suite(unittest.TestCase):
    def test_six_builds_and_the_six_programs_they_write_from_sources_that_exist(self):
        suite = M.load_suite(N.SUITE)
        self.assertEqual(len(suite["builds"]), 6)
        self.assertEqual(set(suite["builds"]), set(suite["programs"]))
        for name, build in suite["builds"].items():
            cmd = build["cmd"]
            self.assertEqual(cmd[cmd.index("--output") + 1], suite["programs"][name]["cmd"][0])
            source = cmd[-1].split("=", 1)[1].split(",")[0]
            self.assertTrue((M.ROOT / build["cwd"] / source).is_file(), source)

    def test_eight_proofs_in_dependency_order_with_existing_bazel_targets(self):
        raw_proofs = json.loads(N.SUITE.read_text(encoding="utf-8"))["proofs"]
        suite = M.load_suite(N.SUITE)
        expected_modes = {
            "core": "library",
            "std": "library",
            "bank": "dev",
            "game_of_life": "dev",
            "matmul": "o3",
            "poly_eval": "dev",
            "prime_explorer": "dev",
            "sequences": "dev",
        }
        self.assertEqual(list(suite["proofs"].keys()), list(expected_modes.keys()))
        expected_prefix = ["bazel", "build", "--config=small-disk", "--define", "checked=off", "--noshow_progress", "--curses=no"]
        for name, proof in suite["proofs"].items():
            self.assertEqual(proof["cwd"], "rattle", name)
            self.assertEqual(proof["cmd"][:-1], expected_prefix, name)
            target = proof["cmd"][-1]
            self.assertTrue(target.startswith("//") and ":" in target, target)
            pkg, label = target[2:].split(":", 1)
            build_file = M.ROOT / "rattle" / pkg / "BUILD.bazel"
            self.assertTrue(build_file.is_file(), str(build_file))
            build_text = build_file.read_text(encoding="utf-8")
            self.assertIn(f'name = "{label}"', build_text, target)
            mode = raw_proofs[name].get("mode")
            self.assertEqual(mode, expected_modes[name], name)
            if mode == "library":
                self.assertIn("rattle_library(", build_text, name)
            elif mode == "o3":
                self.assertIn("o3 = True", build_text, name)
            else:
                self.assertIn("program_test(", build_text, name)
                self.assertNotIn("o3 = True", build_text, name)
                self.assertNotIn("optimize_too = True", build_text, name)


if __name__ == "__main__":
    unittest.main()
