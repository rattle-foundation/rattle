#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""How the Mac runner selects and runs standalone shell tests."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import check_programs


class Standalone(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="standalone test ")
        self.addCleanup(directory.cleanup)
        self.scratch = Path(directory.name).resolve()
        self.builder = check_programs.Builder(Path(__file__), self.scratch, 1)
        self.builder.graph.read("tests/unproved")

    def test_only_the_standalone_scripts_run(self):
        selected = []
        for label, test in self.builder.graph.tests.items():
            if test.kind == "logic_test" and check_programs.checks_of(self.builder, test)[label] is not None:
                selected.append(label)
        self.assertCountEqual(selected, ["//tests/unproved:explained_test", "//tests/unproved:lints_test",
                                         "//tests/unproved:levels_test", "//tests/unproved:tables_test",
                                         "//tests/unproved:stale_test"])

    def test_the_link_scripts_use_the_compiler_and_a_private_directory(self):
        for name in ("levels", "tables", "stale"):
            with self.subTest(name=name), patch.object(check_programs, "run_limited") as run:
                label = f"//tests/unproved:{name}_test"
                test = self.builder.graph.tests[label]
                run.return_value = subprocess.CompletedProcess([], 0, b"", b"")
                check_programs.checks_of(self.builder, test)[label](self.scratch)
                words, seconds = run.call_args.args
                script = check_programs.RATTLE / "tests/unproved" / f"{name}.sh"
                self.assertEqual(words, ["/bin/bash", str(script), str(self.scratch)])
                self.assertEqual(seconds, 1800)
                self.assertEqual(run.call_args.kwargs["cwd"], self.scratch)
                env = run.call_args.kwargs["env"]
                self.assertEqual(env["RATTLE"], str(self.builder.compiler))
                self.assertEqual(env["TMPDIR"], str(self.scratch))

    def test_a_changed_rule_cannot_silently_pass(self):
        label = "//tests/unproved:explained_test"
        test = self.builder.graph.tests[label]
        for change in ({"program": "lints.sh"}, {"args": ["extra"]}, {"data": []}, {"size": "large"}):
            with self.subTest(change=change):
                changed = check_programs.Test(label, test.kind, test.attributes | change)
                with patch.object(check_programs, "run_limited") as run:
                    with self.assertRaises(check_programs.Failure):
                        check_programs.checks_of(self.builder, changed)[label](self.scratch)
                    run.assert_not_called()

    def test_a_script_failure_reaches_the_report(self):
        label = "//tests/unproved:lints_test"
        check = check_programs.checks_of(self.builder, self.builder.graph.tests[label])[label]
        with patch.object(check_programs, "run_limited") as run:
            run.return_value = subprocess.CompletedProcess([], 1, b"expected", b"actual")
            with self.assertRaisesRegex(check_programs.Failure, "actual"):
                check(self.scratch)
            words, seconds = run.call_args.args
            self.assertEqual(words, ["/bin/bash", str(check_programs.RATTLE / "tests/unproved/lints.sh"), str(self.scratch)])
            self.assertEqual(seconds, 600)
            self.assertEqual(run.call_args.kwargs["env"]["RATTLE"], str(self.builder.compiler))
            self.assertEqual(run.call_args.kwargs["cwd"], self.scratch)


if __name__ == "__main__":
    unittest.main()
