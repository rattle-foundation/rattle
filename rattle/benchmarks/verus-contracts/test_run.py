#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Check that the 20 Verus/Rattle contract trials, audit tables, and runner are intact and honest."""

import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run as runner  # noqa: E402

EXPECTED_TABLES = {
    "option.md": {"total": 25, "already_covered": 24, "missing": 0, "verus_stronger": 1, "not_in_rattle": 0},
    "result.md": {"total": 30, "already_covered": 28, "missing": 0, "verus_stronger": 2, "not_in_rattle": 0},
    "slice.md": {"total": 68, "already_covered": 65, "missing": 2, "verus_stronger": 1, "not_in_rattle": 0},
    "vec.md": {"total": 33, "already_covered": 25, "missing": 0, "verus_stronger": 8, "not_in_rattle": 0},
}


class VerusContractsSuiteTest(unittest.TestCase):
    def test_twenty_trials_and_files_exist(self):
        meta = json.loads((HERE / "trials.json").read_text(encoding="utf-8"))
        self.assertEqual(len(meta), 20)
        self.assertCountEqual([m["id"] for m in meta], [p.name for p in runner.TRIALS_DIR.iterdir() if p.is_dir()])
        modules = {m["module"] for m in meta}
        self.assertEqual(modules, {"Option", "Result", "slice", "Vec"})

        for m in meta:
            tid = m["id"]
            self.assertIn(m.get("expected_right"), ("proved", "refused"), tid)
            self.assertIn(m.get("fidelity"), {"standalone_wrapper", "modelled_standalone"}, f"bad fidelity in {tid}")
            self.assertTrue(m.get("fidelity_note"), f"missing fidelity_note in {tid}")
            for kind in ("right", "wrong"):
                pkg = HERE / "trials" / tid / kind
                self.assertTrue((pkg / "Rattle.json").is_file(), f"missing Rattle.json in {pkg}")
                self.assertTrue((pkg / "src" / "lib.rt").is_file(), f"missing src/lib.rt in {pkg}")
                self.assertTrue((pkg / "proofs" / "Lib.antt").is_file(), f"missing proofs/Lib.antt in {pkg}")
                self.assertFalse((pkg / "target").exists(), f"unexpected build artifact target/ in {pkg}")

                manifest = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
                self.assertNotIn("axioms", manifest)
                rt = (pkg / "src" / "lib.rt").read_text(encoding="utf-8")
                self.assertNotIn("unproved", rt)
                for antt in (pkg / "proofs").glob("*.antt"):
                    txt = antt.read_text(encoding="utf-8")
                    self.assertNotIn("axiom ", txt)

    def test_audit_tables_license_and_counts_match_readme(self):
        self.assertTrue((HERE / "LICENSE-VERUS").is_file())
        totals = {"total": 0, "already_covered": 0, "missing": 0, "verus_stronger": 0, "not_in_rattle": 0}
        row_re = re.compile(r"^\|\s*\d+\s*\|[^|]+\|\s*\d+\s*\|\s*`([^`]+)`\s*\|")
        for name, expected in EXPECTED_TABLES.items():
            path = HERE / "tables" / name
            self.assertTrue(path.is_file(), f"missing tables/{name}")
            text = path.read_text(encoding="utf-8")
            counts = {"already_covered": 0, "missing": 0, "verus_stronger": 0, "not_in_rattle": 0}
            row_total = 0
            for line in text.splitlines():
                match = row_re.match(line)
                if match:
                    row_total += 1
                    cls = match.group(1)
                    self.assertIn(cls, counts, f"unknown classification {cls!r} in {name}")
                    counts[cls] += 1
            self.assertEqual(row_total, expected["total"], f"row count mismatch in {name}")
            for key in ("already_covered", "missing", "verus_stronger", "not_in_rattle"):
                self.assertEqual(counts[key], expected[key], f"{key} mismatch in {name}")
                totals[key] += counts[key]
            totals["total"] += row_total
            self.assertIn(f"Total `assume_specification` entries: **{expected['total']}**", text)
            self.assertIn(f"Already covered in Rattle: **{expected['already_covered']}**", text)
            self.assertIn(f"Missing in Rattle: **{expected['missing']}**", text)
            self.assertIn(f"Verus stronger than Rattle: **{expected['verus_stronger']}**", text)
            self.assertIn(f"Not in Rattle: **{expected['not_in_rattle']}**", text)

        self.assertEqual(totals, {"total": 156, "already_covered": 142, "missing": 2, "verus_stronger": 12, "not_in_rattle": 0})
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        self.assertIn("**142 of 156 (91.0%)**", readme)
        self.assertIn("| **Total** | **156** | **142** | **2** | **12** | **0** |", readme)

    def run_trials(self, *ids, right, wrong="refused", goal="returns"):
        # Exercise the command line and the JSON protocol with a portable stand-in.
        with tempfile.TemporaryDirectory() as tmp:
            compiler = pathlib.Path(tmp) / "compiler.py"
            compiler.write_text(
                "import json, pathlib, sys\n"
                f"status = {right!r} if pathlib.Path.cwd().name == 'right' else {wrong!r}\n"
                "failed = status != 'proved'\n"
                "if failed:\n"
                f"    print(json.dumps(dict(version=1, reason='goal', name={goal!r}, status=status)))\n"
                "code = 101 if failed else 0\n"
                "print(json.dumps(dict(version=1, reason='prove-finished', verdict='refused' if failed else 'proved',\n"
                "                      exit_status=code, errors=0, goals=int(failed))))\n"
                "sys.exit(code)\n",
                encoding="utf-8",
            )
            out = pathlib.Path(tmp) / "out.json"
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = runner.main(["--compiler", str(compiler), "--out", str(out), "--only", *ids])
            return rc, json.loads(out.read_text(encoding="utf-8")), err.getvalue()

    def test_matching_verdicts_and_same_goal_on_t19(self):
        rc, data, err = self.run_trials("t01_array_index", right="proved")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(data["summary"]["bugs_caught"], 1)
        rc, data, err = self.run_trials("t19_result_ok", right="refused", goal="returns-clause-drops_err")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(data["summary"]["bugs_caught"], 0)
        self.assertEqual(data["summary"]["unexpected_right"], 0)

    def test_unexpected_right_in_either_direction(self):
        for tid, expected, actual in [
            ("t01_array_index", "proved", "refused"),
            ("t19_result_ok", "refused", "proved"),
        ]:
            with self.subTest(tid=tid):
                rc, data, err = self.run_trials(tid, right=actual)
                self.assertEqual(rc, 1)
                self.assertIn(f"{tid}/right: expected {expected}, got {actual}", err)
                self.assertEqual(data["trials"][0]["expected_right"], expected)
                self.assertEqual(data["summary"]["unexpected_right"], 1)
                self.assertEqual(data["summary"]["errors"], 0)

    def test_all_refused_fails(self):
        rc, data, _ = self.run_trials(right="refused")
        self.assertEqual(rc, 1)
        self.assertEqual(data["summary"]["unexpected_right"], 16)
        self.assertEqual(data["summary"]["bugs_caught"], 0)

    def test_unrelated_refusal_does_not_catch_a_bug(self):
        rc, data, _ = self.run_trials("t01_array_index", right="proved", goal="deref-ends")
        self.assertEqual(rc, 1)
        self.assertEqual(data["summary"]["bugs_caught"], 0)
        self.assertEqual(data["summary"]["unexpected_right"], 0)

    def test_wrong_must_be_refused_even_if_right_refused(self):
        rc, data, err = self.run_trials("t19_result_ok", right="refused", wrong="proved")
        self.assertEqual(rc, 1)
        self.assertIn("t19_result_ok/wrong: expected refused, got proved", err)
        self.assertEqual(data["summary"]["wrong_proved"], 1)

    def test_timeout_is_an_error_even_when_refusal_expected(self):
        rc, data, err = self.run_trials("t19_result_ok", right="timed_out")
        self.assertEqual(rc, 1)
        self.assertIn("timed_out", err)
        self.assertEqual(data["summary"]["errors"], 1)
        self.assertEqual(data["summary"]["unexpected_right"], 0)
        self.assertEqual(data["summary"]["refused"], 0)

    def test_invalid_or_missing_expectation_stops_before_proving(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(runner, "HERE", pathlib.Path(tmp)):
            for fields in ({}, {"expected_right": "error"}):
                meta = [{"id": "t01_array_index", **fields}]
                (runner.HERE / "trials.json").write_text(json.dumps(meta), encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stderr(err), mock.patch.object(runner, "prove_package") as prove:
                    self.assertEqual(runner.main(["--compiler", "unused"]), 2)
                prove.assert_not_called()
                self.assertIn("t01_array_index: expected_right", err.getvalue())

    def test_summarize_counts(self):
        sample = [
            {
                "expected_right": "proved",
                "right": {"status": "proved", "goals": [], "errors": []},
                "wrong": {"status": "refused", "goals": ["returns"], "errors": []},
            },
            {
                "expected_right": "refused",
                "right": {"status": "refused", "goals": ["deref-ends"], "errors": []},
                "wrong": {"status": "refused", "goals": ["deref-ends", "returns"], "errors": []},
            },
            {
                "expected_right": "proved",
                "right": {"status": "proved", "goals": [], "errors": []},
                "wrong": {"status": "proved", "goals": [], "errors": []},
            },
            {
                "expected_right": "proved",
                "right": {"status": "error", "goals": [], "errors": ["missing prove-finished JSON event"]},
                "wrong": {"status": "error", "goals": [], "errors": ["missing prove-finished JSON event"]},
            },
        ]
        s = runner.summarize(sample)
        self.assertEqual(
            s,
            {"total": 4, "proved": 2, "refused": 1, "errors": 1, "bugs_caught": 1, "wrong_proved": 1, "unexpected_right": 0},
        )

    def test_failing_compiler_fails_and_catches_no_mutation(self):
        with tempfile.TemporaryDirectory(prefix="rattle-verus-test-") as tmp:
            tmp_path = pathlib.Path(tmp)
            compiler_dir = tmp_path / "compiler"
            compiler_dir.mkdir()
            (compiler_dir / "cargo-rattle").write_text(
                "#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n",
                encoding="utf-8",
                newline="\n",
            )
            out_path = tmp_path / "out.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = runner.main(
                    [
                        "--compiler",
                        str(compiler_dir),
                        "--only",
                        "t01_array_index",
                        "--workers",
                        "1",
                        "--jobs",
                        "1",
                        "--out",
                        str(out_path),
                    ]
                )
            self.assertNotEqual(rc, 0, "failing stand-in compiler must fail, never return 0")
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(
                data["summary"],
                {"total": 1, "proved": 0, "refused": 0, "errors": 1, "bugs_caught": 0, "wrong_proved": 0, "unexpected_right": 0},
            )
            row = data["trials"][0]
            self.assertEqual(row["right"]["status"], "error")
            self.assertEqual(row["right"]["returncode"], 1)
            self.assertEqual(row["wrong"]["status"], "error")
            self.assertEqual(row["wrong"]["returncode"], 1)

    def test_silent_zero_exit_compiler_cannot_fake_proof(self):
        with tempfile.TemporaryDirectory(prefix="rattle-verus-test-") as tmp:
            tmp_path = pathlib.Path(tmp)
            stub = tmp_path / "silent_compiler.py"
            stub.write_text("import sys\nsys.exit(0)\n", encoding="utf-8", newline="\n")
            out_path = tmp_path / "out.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = runner.main(
                    [
                        "--compiler",
                        str(stub),
                        "--only",
                        "t01_array_index",
                        "--workers",
                        "1",
                        "--jobs",
                        "1",
                        "--out",
                        str(out_path),
                    ]
                )
            self.assertNotEqual(rc, 0, "silent zero-exit compiler must fail, never count as proved")
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(data["summary"]["proved"], 0)
            self.assertEqual(data["summary"]["errors"], 1)
            row = data["trials"][0]
            self.assertEqual(row["right"]["status"], "error")
            self.assertEqual(row["right"]["returncode"], 0)
            self.assertEqual(row["wrong"]["status"], "error")
            self.assertEqual(row["wrong"]["returncode"], 0)

    def test_classify_prove_result_accepts_valid_proved_and_refused(self):
        status, goals, errors = runner.classify_prove_result(
            0,
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0}],
        )
        self.assertEqual((status, goals, errors), ("proved", [], []))

        status, goals, errors = runner.classify_prove_result(
            101,
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                {"reason": "unfold-suggestion", "version": 1, "goal_id": 0, "name": "returns"},
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
            ],
        )
        self.assertEqual((status, goals, errors), ("refused", ["returns"], []))

    def test_classify_prove_result_rejects_missing_or_bad_counts_on_proved(self):
        cases = [
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "errors": 0}],
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0}],
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "goals": 0, "errors": 0}],
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": False, "errors": 0}],
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": -1, "errors": 0}],
            [{"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 1, "errors": 0}],
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "proved"},
                {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
            ],
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "proved"},
                {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 1, "errors": 0},
            ],
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
            ],
        ]
        for events in cases:
            status, _, errors = runner.classify_prove_result(0, events)
            self.assertEqual(status, "error", f"expected error for {events}")
            self.assertTrue(errors)

    def test_classify_prove_result_rejects_duplicate_or_non_final_prove_finished(self):
        cases = [
            (
                0,
                [
                    {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                    {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                ],
            ),
            (
                101,
                [
                    {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                    {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
                    {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
                ],
            ),
            (
                0,
                [
                    {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                    {"reason": "unfold-suggestion", "version": 1, "goal_id": 0},
                ],
            ),
        ]
        for rc, events in cases:
            status, _, errors = runner.classify_prove_result(rc, events)
            self.assertEqual(status, "error", f"expected error for {events}")
            self.assertTrue(errors)

    def test_classify_prove_result_rejects_error_events_and_malformed_errors(self):
        cases = [
            (
                0,
                [
                    {"reason": "error", "version": 1, "message": "compiler error"},
                    {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                ],
            ),
            (
                0,
                [
                    {"reason": "error", "version": 1},
                    {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                ],
            ),
            (
                0,
                [
                    {"reason": "error", "version": 1, "message": ""},
                    {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 1},
                ],
            ),
            (
                101,
                [
                    {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                    {"reason": "error", "version": 1, "message": 123},
                    {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
                ],
            ),
        ]
        for rc, events in cases:
            status, _, errors = runner.classify_prove_result(rc, events)
            self.assertEqual(status, "error", f"expected error for {events}")
            self.assertTrue(errors)

    def test_classify_prove_result_rejects_timed_out_or_open_goal_on_refused(self):
        for bad_status in ("timed_out", "open"):
            events = [
                {"reason": "goal", "version": 1, "name": "returns", "status": bad_status},
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
            ]
            status, _, errors = runner.classify_prove_result(101, events)
            self.assertEqual(status, "error", f"expected error for status {bad_status!r}")
            self.assertTrue(any(bad_status in e for e in errors))

    def test_classify_prove_result_rejects_inconsistent_goal_counts(self):
        cases = [
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 2, "errors": 0},
            ],
            [
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
            ],
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 0, "errors": 0},
            ],
            [
                {"reason": "goal", "version": 1, "name": "returns", "status": "refused"},
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 0, "goals": 1, "errors": 0},
            ],
        ]
        for events in cases:
            status, _, errors = runner.classify_prove_result(101, events)
            self.assertEqual(status, "error", f"expected error for {events}")
            self.assertTrue(errors)

    def test_classify_prove_result_rejects_malformed_goal_status_or_version(self):
        cases = [
            (
                101,
                [
                    {"reason": "goal", "version": 1, "name": "returns", "status": "unknown"},
                    {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
                ],
            ),
            (
                101,
                [
                    {"reason": "goal", "version": 1, "name": "returns"},
                    {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
                ],
            ),
            (
                101,
                [
                    {"reason": "goal", "version": 1, "name": "", "status": "refused"},
                    {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
                ],
            ),
            (
                0,
                [
                    {"reason": "prove-finished", "version": 2, "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                ],
            ),
            (
                0,
                [
                    {"reason": "prove-finished", "verdict": "proved", "exit_status": 0, "goals": 0, "errors": 0},
                ],
            ),
        ]
        for rc, events in cases:
            status, _, errors = runner.classify_prove_result(rc, events)
            self.assertEqual(status, "error", f"expected error for {events}")
            self.assertTrue(errors)

    def test_classify_prove_result_rejects_whitespace_goal_name(self):
        for bad_name in ("   ", "\t\n"):
            events = [
                {"reason": "goal", "version": 1, "name": bad_name, "status": "refused"},
                {"reason": "prove-finished", "version": 1, "verdict": "refused", "exit_status": 101, "goals": 1, "errors": 0},
            ]
            status, _, errors = runner.classify_prove_result(101, events)
            self.assertEqual(status, "error", f"expected error for whitespace goal name {bad_name!r}")
            self.assertTrue(errors)

    def test_classify_prove_result_rejects_assumed_proofs(self):
        cases = [
            [
                {
                    "reason": "prove-finished",
                    "version": 1,
                    "verdict": "proved",
                    "exit_status": 0,
                    "goals": 0,
                    "errors": 0,
                    "assumed": ["foo"],
                }
            ],
            [
                {
                    "reason": "prove-finished",
                    "version": 1,
                    "verdict": "proved",
                    "exit_status": 0,
                    "goals": 0,
                    "errors": 0,
                    "assumed_may_lack": True,
                }
            ],
        ]
        for events in cases:
            status, _, errors = runner.classify_prove_result(0, events)
            self.assertEqual(status, "error", f"expected error for assumed proof {events}")
            self.assertTrue(errors)

    def test_summarize_requires_contract_clause_goal(self):
        rows = [
            {
                "expected_right": "proved",
                "right": {"status": "proved", "goals": [], "errors": []},
                "wrong": {"status": "refused", "goals": ["unrelated-ends"], "errors": []},
            },
            {
                "expected_right": "proved",
                "right": {"status": "proved", "goals": [], "errors": []},
                "wrong": {"status": "refused", "goals": ["returns"], "errors": []},
            },
            {
                "expected_right": "proved",
                "right": {"status": "proved", "goals": [], "errors": []},
                "wrong": {"status": "refused", "goals": ["returns-then-is_in_order"], "errors": []},
            },
            {
                "expected_right": "proved",
                "right": {"status": "proved", "goals": [], "errors": []},
                "wrong": {"status": "refused", "goals": ["returns-   "], "errors": []},
            },
        ]
        s = runner.summarize(rows)
        self.assertEqual(
            s,
            {"total": 4, "proved": 4, "refused": 0, "errors": 0, "bugs_caught": 2, "wrong_proved": 0, "unexpected_right": 0},
        )

    def test_relative_compiler_paths_resolve_before_cwd(self):
        with tempfile.TemporaryDirectory(prefix="rattle-verus-rel-") as tmp:
            tmp_path = pathlib.Path(tmp)
            stub_dir = tmp_path / "stub_dir"
            stub_dir.mkdir()
            (stub_dir / "cargo-rattle").write_text(
                "#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n",
                encoding="utf-8",
                newline="\n",
            )
            stub_py = tmp_path / "stub.py"
            stub_py.write_text("import sys\nsys.exit(0)\n", encoding="utf-8", newline="\n")

            orig_cwd = pathlib.Path.cwd()
            try:
                os.chdir(tmp_path)
                for rel, expected_rc in (("./stub_dir", 1), ("./stub.py", 0)):
                    out_path = tmp_path / f"out_{expected_rc}.json"
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                        rc = runner.main(
                            [
                                "--compiler",
                                rel,
                                "--only",
                                "t01_array_index",
                                "--workers",
                                "1",
                                "--jobs",
                                "1",
                                "--out",
                                str(out_path),
                            ]
                        )
                    self.assertNotEqual(rc, 0)
                    data = json.loads(out_path.read_text(encoding="utf-8"))
                    row = data["trials"][0]
                    self.assertEqual(row["right"]["status"], "error")
                    self.assertEqual(row["right"]["returncode"], expected_rc)
                    self.assertEqual(row["wrong"]["status"], "error")
                    self.assertEqual(row["wrong"]["returncode"], expected_rc)
            finally:
                os.chdir(orig_cwd)

    def test_missing_explicit_relative_compiler_never_falls_back_to_path(self):
        with tempfile.TemporaryDirectory(prefix="rattle-verus-path-") as tmp:
            tmp_path = pathlib.Path(tmp)
            bin_dir = tmp_path / "path_bin"
            bin_dir.mkdir()
            fake = bin_dir / "cargo-rattle"
            fake.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(7)\n", encoding="utf-8", newline="\n")
            fake.chmod(0o755)

            empty_cwd = tmp_path / "empty_cwd"
            empty_cwd.mkdir()
            out_path = tmp_path / "out.json"

            orig_cwd = pathlib.Path.cwd()
            orig_path = os.environ.get("PATH", "")
            try:
                os.chdir(empty_cwd)
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{orig_path}"
                self.assertEqual(runner._compiler_command("cargo-rattle"), ["cargo-rattle"])
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    rc = runner.main(
                        [
                            "--compiler",
                            "./cargo-rattle",
                            "--only",
                            "t19_result_ok",
                            "--workers",
                            "1",
                            "--jobs",
                            "1",
                            "--out",
                            str(out_path),
                        ]
                    )
            finally:
                os.chdir(orig_cwd)
                os.environ["PATH"] = orig_path

            self.assertNotEqual(rc, 0)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertIn("t19_result_ok/right: error:", err.getvalue())
            self.assertEqual(data["summary"]["errors"], 1)
            self.assertEqual(data["summary"]["unexpected_right"], 0)
            row = data["trials"][0]
            self.assertEqual(row["right"]["status"], "error")
            self.assertEqual(row["right"]["returncode"], -1)
            self.assertEqual(row["wrong"]["status"], "error")
            self.assertEqual(row["wrong"]["returncode"], -1)


if __name__ == "__main__":
    unittest.main()
