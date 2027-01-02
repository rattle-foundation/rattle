# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""stack_rattle.py: what the change breaks under Rattle turns the job red, and what was broken before does not."""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stack_rattle as S  # noqa: E402

OK = (0, "test result: ok. 2 passed")
NO_BUILD = (101, "error: could not compile `one`")


def fails(*tests):
    return 101, "".join(f"test {t} ... FAILED\n" for t in tests) + "test result: FAILED. 0 passed\n"


def check(head, base=None, script=0, argv=(), new=False, known="", fmt=(0, "Ran 1 test\n\nOK\n"), build=0):
    """`head` and `base` are what `cargo rattle test` of the crate `one-a` answers there, `build` and `fmt` what the
    formatter's build and tests do. The answer counts the runs of rattle.sh and of the crate."""
    ran = []
    with tempfile.TemporaryDirectory() as folder:
        top = Path(folder).resolve()
        for tree in ("head", "base"):
            crate = top / tree / "stack/one-a"
            crate.mkdir(parents=True)
            if tree == "head" or not new:
                (crate / "Rattle.json").write_text("{}", encoding="utf-8")
        (top / "head/stack/test.sh").write_text('CRATES=(\n  "one-a:one_a:"\n)\n', encoding="utf-8")
        (top / "head/stack/rattle.sh").write_text(f"KNOWN_TEST_FAILS=(\n{known})\n", encoding="utf-8")

        def fake(command, **options):
            if command[:2] == ["bash", "-c"]:
                if not build:
                    (Path(command[4]) / "cli").write_bytes(b"")
                return subprocess.CompletedProcess(command, build)
            if "unittest" in command:
                return subprocess.CompletedProcess(command, fmt[0], fmt[1].encode())
            ran.append(command[0])
            if command[0] == "bash":
                return subprocess.CompletedProcess(command, script)
            status, said = head if options["cwd"] == top / "head/stack/one-a" else base
            return subprocess.CompletedProcess(command, status, said.encode())

        (top / "pkg").mkdir()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = S.main([str(top / "pkg"), str(top / "base"), *argv], root=top / "head", run=fake)
    return status, ran


class Verdict(unittest.TestCase):
    def test_a_crate_that_passes_is_not_run_in_the_base(self):
        status, ran = check(OK)
        self.assertEqual((status, len(ran)), (0, 2))

    def test_a_crate_that_built_in_the_base_and_does_not_now_is_red(self):
        self.assertEqual(check(NO_BUILD, OK)[0], 1)
        self.assertEqual(check(NO_BUILD, fails("t::a"))[0], 1)

    def test_a_crate_that_did_not_build_in_the_base_either_is_not(self):
        self.assertEqual(check(NO_BUILD, NO_BUILD)[0], 0)
        self.assertEqual(check(fails("t::a"), NO_BUILD)[0], 0)

    def test_a_test_that_fails_now_is_red_and_one_that_failed_before_is_not(self):
        self.assertEqual(check(fails("t::a"), OK)[0], 1)
        self.assertEqual(check(fails("t::a"), fails("t::a"))[0], 0)
        self.assertEqual(check(fails("t::a", "t::b"), fails("t::a"))[0], 1)

    def test_a_known_failure_of_rattle_sh_may_fail(self):
        status, ran = check(fails("t::a"), OK, known='  "one_a::t::a|a panic aborts"\n')
        self.assertEqual((status, len(ran)), (0, 2))

    def test_a_new_crate_has_to_pass(self):
        self.assertEqual(check(NO_BUILD, new=True)[0], 1)
        self.assertEqual(check(fails("t::a"), new=True)[0], 1)
        self.assertEqual(check(OK, new=True)[0], 0)

    def test_a_doc_test_that_only_moved_is_the_same_one(self):
        self.assertEqual(check(fails("src/lib.rs - (line 12)"), fails("src/lib.rs - (line 8)"))[0], 0)

    def test_rattle_sh_alone_makes_it_red(self):
        self.assertEqual(check(OK, script=1)[0], 1)

    def test_a_formatter_that_does_not_build_or_fails_its_tests_is_red(self):
        self.assertEqual(check(OK, build=1)[0], 1)
        self.assertEqual(check(OK, fmt=(1, "Ran 1 test\nFAILED\n"))[0], 1)

    def test_tests_of_the_formatter_that_are_skipped_are_red(self):
        self.assertEqual(check(OK, fmt=(0, "x ... skipped 'no'\nRan 1 test\n\nOK (skipped=1)\n"))[0], 1)
        self.assertEqual(check(OK, fmt=(0, "Ran 0 tests\n\nOK\n"))[0], 1)

    def test_an_unknown_name_checks_nothing_and_is_red(self):
        self.assertEqual(check(OK, argv=("two",)), (2, []))


if __name__ == "__main__":
    unittest.main()
