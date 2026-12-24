# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of the scripts and the suite of tools/bench (no perf required):
    python3 -m unittest discover -s tools/bench -p 'test_*.py'
"""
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

    def test_invalid_input_returns_exit_2(self):
        self.assertEqual(C.main(["/no/such/base.json", "/no/such/head.json"], out=io.StringIO()), 2)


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


if __name__ == "__main__":
    unittest.main()
