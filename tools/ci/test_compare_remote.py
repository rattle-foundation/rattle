# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""compare_remote.py: the two sides of one run, target by target."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_remote as C  # noqa: E402

R = "Rattle, the same targets on BuildBuddy\tRun the targets\t2026-12-24T01:00:00Z "
T = "Rattle tests, shard 2 of 9\tThis shard's tests\t2026-12-24T01:00:00Z "
P = "Rattle proofs, shard 1 of 3\tThis shard's proofs\t2026-12-24T01:00:00Z "


def lines(*rows):
    return [r + "\n" for r in rows]


class Compare(unittest.TestCase):
    def test_the_same_verdicts_on_both_sides_are_the_same_answer(self):
        sides = C.read(lines(R + "//a:t_test   PASSED in 1.0s", R + "//b:p_test   (cached) PASSED in 3s", T + "//a:t_test   PASSED in 9s",
                             P + "//b:p_test                                                PASSED in 4s"))
        self.assertEqual(C.compare(sides)[0], [])

    def test_a_target_on_one_side_only_or_with_two_verdicts_is_a_difference(self):
        sides = C.read(lines(R + "//a:t_test   PASSED in 1.0s", R + "//c:only_test   PASSED in 1s", T + "//a:t_test   FAILED in 9s",
                             T + "//d:other_test   PASSED in 2s"))
        problems = C.compare(sides)[0]
        self.assertEqual(len(problems), 3)
        self.assertTrue(any("differ: //a:t_test BuildBuddy PASSED, GitHub FAILED" in p for p in problems))
        self.assertTrue(any("only on BuildBuddy: //c:only_test" in p for p in problems))
        self.assertTrue(any("only on GitHub: //d:other_test" in p for p in problems))

    def test_lines_of_other_jobs_are_not_read(self):
        sides = C.read(lines("Lean model x\tstep\t2026Z //a:t_test   PASSED in 1s", R + "//a:t_test   PASSED in 1s"))
        self.assertEqual(sides["github"], {})

    def test_a_side_that_printed_nothing_is_a_problem_and_says_which(self):
        problems = C.compare(C.read(lines(R + "//a:t_test   PASSED in 1s")))[0]
        self.assertEqual(len(problems), 1)
        self.assertIn("shards on GitHub printed no target", problems[0])
        self.assertIn("BuildBuddy printed no target", C.compare(C.read(lines(T + "//a:t_test   PASSED in 1s")))[0][0])

    def test_every_verdict_word_of_bazel_is_read(self):
        for word in ("PASSED", "FAILED", "TIMEOUT", "FLAKY", "NO STATUS", "SKIPPED", "INCOMPLETE"):
            self.assertEqual(C.read(lines(R + f"//a:t_test   {word} in 1s"))["remote"], {"//a:t_test": word})

    def test_the_command_line_exit_status(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            same, differ = os.path.join(tmp, "same.log"), os.path.join(tmp, "differ.log")
            Path(same).write_text(R + "//a:t_test   PASSED in 1s\n" + T + "//a:t_test   PASSED in 1s\n", encoding="utf-8")
            Path(differ).write_text(R + "//a:t_test   PASSED in 1s\n" + T + "//a:t_test   FAILED in 1s\n", encoding="utf-8")
            self.assertEqual((C.main([same]), C.main([differ])), (0, 1))


if __name__ == "__main__":
    unittest.main()
