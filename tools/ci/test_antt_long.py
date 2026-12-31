# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""antt_long.py and its job in nightly.yml: every long test of AnTT is in one part, and one that ran nothing fails."""
import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import antt_long as L

ROOT = Path(__file__).resolve().parents[2]
NIGHT = ROOT / ".github/workflows/nightly.yml"
ELAB = ("-p", "antt-elab", "--lib")


def job(name):
    text = NIGHT.read_text(encoding="utf-8")
    body = text[text.index(f"\n  {name}:\n") + 1:]
    end = re.search(r"(?m)^  [A-Za-z0-9_-]+:\n", body[len(f"  {name}:\n"):])
    return body[:len(f"  {name}:\n") + end.start()] if end else body


class Lists(unittest.TestCase):
    def lists(self, skip, names):
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp, "tools/par-tests")
            tools.mkdir(parents=True)
            (tools / "par_tests.py").write_bytes((ROOT / "antt/tools/par-tests/par_tests.py").read_bytes())
            (tools / "landing-skip-tests.txt").write_text(names, encoding="utf-8")
            Path(tmp, "devloop.sh").write_text(f"LANDING_SKIP=({skip})\n", encoding="utf-8")
            return L.lists(Path(tmp))

    def test_a_test_that_is_added_to_a_list_is_run(self):
        programs, names = self.lists("antt:incremental_oracle antt:walks_oracle\n  antt-elab:new",
                                     "# why\n[antt-elab:antt_elab (unit tests)]\na::b\nc::d\n[antt:other]\ne\n")
        self.assertEqual(programs, [("antt", "incremental_oracle"), ("antt", "walks_oracle"), ("antt-elab", "new")])
        self.assertEqual(names, [(ELAB, "a::b"), (ELAB, "c::d"), (("-p", "antt", "--test", "other"), "e")])

    def test_a_list_that_cannot_be_read_stops_the_run(self):
        good = "[antt-elab:antt_elab (unit tests)]\na\nb\n"
        for skip, names in (("", good), ("antt:walks_oracle antt:other", good), ("antt:incremental_oracle antt:walks_oracle", "# none\n")):
            with self.assertRaisesRegex(SystemExit, "the lists do not hold"):
                self.lists(skip, names)

    def test_no_word_of_the_programs_is_dropped_unseen(self):
        read = L.landing_skip("X=1 # LANDING_SKIP=(no:no)\nLANDING_SKIP=(antt:a # slow (very)\n  antt:b)\nY=(c:d)\n")
        self.assertEqual(read, [("antt", "a"), ("antt", "b")])
        for words in ("antt:a antt/b", "antt:a antt:b.c", "antt:a $MORE", "antt:a antt:a"):
            with self.assertRaisesRegex(SystemExit, "a word twice, or one that is not"):
                L.landing_skip(f"LANDING_SKIP=({words})\n")

    def test_the_parts_together_run_each_test_of_the_real_lists_once(self):
        programs, names = L.lists(ROOT / "antt")
        parts = [L.work(part, programs, names) for part in L.PARTS]
        self.assertTrue(all(parts))
        everything = [(("-p", p, "--test", t), None) for p, t in programs] + names
        self.assertEqual(sorted(map(str, sum(parts, []))), sorted(map(str, everything)))
        self.assertEqual(parts[0], [(("-p", "antt", "--test", "incremental_oracle"), None)])


class Runs(unittest.TestCase):
    def test_a_name_that_ran_nothing_is_a_failure(self):
        none, one, two = (f"\ntest result: ok. {n} passed; 0 failed; 0 ignored\n" for n in (0, 1, 2))
        self.assertIsNone(L.verdict(0, one, "a::b", True))
        self.assertIsNone(L.verdict(0, two, None, True))
        self.assertEqual(L.verdict(0, none, "a::b", True), "ran 0 tests")
        self.assertEqual(L.verdict(0, two, "a::b", True), "ran 2 tests")
        self.assertEqual(L.verdict(0, none, None, True), "ran 0 tests")
        self.assertEqual(L.verdict(0, "", None, True), "ran 0 tests")

    def test_a_program_without_the_harness_goes_by_its_status(self):
        self.assertIsNone(L.verdict(0, "", None, False))
        self.assertEqual(L.verdict(1, "", None, False), "ended with status 1")
        self.assertEqual(L.verdict(101, "\ntest result: ok. 1 passed;", "a::b", True), "ended with status 101")

    def test_the_harness_is_read_from_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp, "Cargo.toml")
            manifest.write_text('[[test]]\nname = "walks"\nharness = false\n[[test]]\nname = "plain"\n', encoding="utf-8")
            for name, harness in (("walks", False), ("plain", True), ("not_named", True)):
                line = L.json.dumps({"executable": "/x", "profile": {"test": True}, "manifest_path": str(manifest), "target": {"name": name}})
                with mock.patch.object(L.subprocess, "run", return_value=mock.Mock(returncode=0, stdout='{"reason":"other"}\n' + line)):
                    self.assertEqual(L.build(("--test", name)), ("/x", tmp, harness))

    def test_a_build_that_fails_or_gives_no_single_program_stops_the_run(self):
        line = L.json.dumps({"executable": "/x", "profile": {"test": True}}) + "\n"
        for status, out, why in ((101, line, "did not build"), (0, "", "gave 0 test programs"), (0, line * 2, "gave 2 test programs")):
            with mock.patch.object(L.subprocess, "run", return_value=mock.Mock(returncode=status, stdout=out)):
                with self.assertRaisesRegex(SystemExit, why):
                    L.build(ELAB)

    def play(self, *ends, todo=None, summary=""):
        """main with one stand-in run for each (status, output)."""
        todo = todo or [(ELAB, f"t{n}") for n in range(len(ends))]
        runs = [mock.Mock(returncode=status, stdout=said) for status, said in ends]
        said = io.StringIO()
        with mock.patch.object(L, "lists", return_value=([], [])), mock.patch.object(L, "work", return_value=todo), \
             mock.patch.object(L, "build", return_value=("/x", "/f", True)), mock.patch.dict(L.os.environ, {"GITHUB_STEP_SUMMARY": summary}), \
             mock.patch.object(L.subprocess, "run", side_effect=runs) as run, contextlib.redirect_stdout(said):
            return L.main(["names-1"]), said.getvalue(), run

    def test_one_failure_fails_the_part_and_the_rest_still_runs(self):
        ok = (0, "test result: ok. 1 passed;")
        code, said, run = self.play((101, "the reason"), ok)
        self.assertEqual((code, run.call_count), (1, 2))
        self.assertIn("the reason", said)
        self.assertIn("1 of 2 passed", said)
        self.assertEqual(self.play((0, "test result: ok. 0 passed;"), ok)[0], 1)
        code, said, run = self.play(ok, ok)
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args_list[1].args[0], ["/x", "--ignored", "--exact", "t1"])

    def test_a_whole_program_runs_in_its_package_and_the_summary_shows_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp, "summary")
            code, _, run = self.play((0, "test result: ok. 7 passed; 0 failed; 2 ignored; 0 measured"),
                                     todo=[(("-p", "antt", "--test", "schedule"), None)], summary=str(summary))
            self.assertRegex(summary.read_text(encoding="utf-8"), r"ok +0 s  schedule \(2 ignored\)\n +1 of 1 passed\n$")
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args.args[0], ["/x"])
        self.assertEqual((run.call_args.kwargs["cwd"], run.call_args.kwargs["env"]["CARGO_MANIFEST_DIR"]), ("/f", "/f"))


class Night(unittest.TestCase):
    def setUp(self):
        self.job = job("antt-long")

    def test_the_night_runs_every_part(self):
        self.assertEqual(tuple(re.findall(r"- part: (\S+)", self.job)), L.PARTS)
        self.assertIn('python3 -B tools/ci/antt_long.py "$PART"', self.job)
        self.assertNotIn("continue-on-error", self.job)
        self.assertIn("fail-fast: false", self.job)    # one red part does not stop the others

    def test_a_part_may_take_about_twice_its_measured_minutes(self):
        self.assertIn("timeout-minutes: ${{ matrix.limit }}", self.job)
        measured = dict(zip(L.PARTS, (48, 32, 50, 40), strict=True))
        limits = re.findall(r"- part: (\S+)\n +limit: (\d+)\n", self.job)
        self.assertTrue(limits)
        for part, limit in limits:
            self.assertTrue(1.8 * measured[part] <= int(limit) <= 2.2 * measured[part], part)

    def test_it_reads_the_build_cache_that_main_writes(self):
        cache = (ROOT / ".github/workflows/cache.yml").read_text(encoding="utf-8")
        words = r"(?m)^ +(CARGO_\w+: .*)$"
        self.assertEqual(sorted(re.findall(words, self.job)), sorted(set(re.findall(words, cache))))
        self.assertIn("rust-key: antt-test\n", self.job)
        self.assertIn("shared-key: antt-test\n", cache)

    def test_it_starts_after_the_proofs_also_when_they_failed(self):
        self.assertIn("needs: [changed, proofs]", self.job)
        self.assertIn("if: ${{ !cancelled() && needs.changed.outputs.changed == 'true' }}", self.job)

    def test_a_red_part_makes_the_night_red(self):
        self.assertIn("antt-long", re.search(r"needs: \[([^\]]+)\]", job("report")).group(1).split(", "))


if __name__ == "__main__":
    unittest.main()
