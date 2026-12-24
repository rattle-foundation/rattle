"""Tests for md_links.py."""
import subprocess
import sys
import unittest
from pathlib import Path

import md_links as M


def bad(text, rel="ROADMAP.md"):
    return [t for _, t in M.broken(rel, text)]


class Links(unittest.TestCase):
    def test_existing_files_and_anchors_pass(self):
        self.assertEqual(bad("[a](CONTRIBUTING.md) [b](rattle/docs/THREAT_MODEL.md#scope) [c](/README.md)"), [])

    def test_relative_to_the_file(self):
        self.assertEqual(bad("[t](THREAT_MODEL.md)", "rattle/docs/x.md"), [])
        self.assertEqual(bad("[t](THREAT_MODEL.md)"), ["THREAT_MODEL.md"])

    def test_web_mail_anchor_and_code_are_skipped(self):
        text = "[w](https://x.invalid/none.md) [m](mailto:a@b.invalid) [h](#top) `[c](nope.md)`\n```\n[f](nope.md)\n```\n"
        self.assertEqual(bad(text), [])

    def test_only_a_matching_fence_closes_code(self):
        text = (
            "````markdown\n"
            "```\n[short](short.md)\n"
            "~~~\n[mixed](mixed.md)\n"
            "````python\n[info](info.md)\n"
            "`````  \n[outside](outside.md)\n"
        )
        self.assertEqual(list(M.broken("ROADMAP.md", text)), [(9, "outside.md")])

    def test_tilde_fences_and_unclosed_fences(self):
        text = "~~~~text\n~~~\n[short](short.md)\n~~~~\n[outside](outside.md)"
        self.assertEqual(bad(text), ["outside.md"])
        self.assertEqual(bad("~~~text\n[inside](inside.md)"), [])

    def test_inline_backticks_do_not_open_a_fence(self):
        self.assertEqual(bad("```literal``` [outside](outside.md)"), ["outside.md"])

    def test_titles_and_angle_brackets(self):
        self.assertEqual(bad('[a](nope.md "title") [b](<gone.md>)'), ["nope.md", "gone.md"])

    def test_the_tree_has_no_broken_links(self):
        self.assertEqual(M.main([]), 0)


class OtherTracker(unittest.TestCase):
    URL = "https://github.com/openrattleorg/rattle/issues/405"

    def found(self, text, rel="stack/http/README.md"):
        return [u for _, u in M.foreign(rel, text)]

    def test_a_link_to_an_issue_or_pull_request_of_open_rattle_is_refused(self):
        self.assertEqual(self.found(f"Tracking: [#405]({self.URL})."), ["github.com/openrattleorg/rattle/issues/405"])
        self.assertEqual(self.found("[p](https://github.com/openrattleorg/rattle/pull/12)"), ["github.com/openrattleorg/rattle/pull/12"])

    def test_our_own_tracker_and_other_pages_of_theirs_pass(self):
        self.assertEqual(self.found("[#31](https://github.com/rattle-foundation/rattle/issues/31) [r](https://github.com/openrattleorg/rattle)"), [])

    def test_the_files_that_tell_where_the_project_came_from_may_link(self):
        for rel in M.ALLOWED_ORIGIN:
            self.assertEqual(self.found(self.URL, rel), [])

    def test_the_real_tree_has_none(self):
        for rel in M.tracked_markdown():
            self.assertEqual(list(M.foreign(rel, (M.ROOT / rel).read_text(encoding="utf-8"))), [], rel)


class CommandLine(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(Path(M.__file__).resolve()), *args],
            cwd=M.ROOT,
            capture_output=True,
            text=True,
        )

    def test_help_options_print_usage_and_exit_successfully(self):
        for option in ("--help", "-h"):
            with self.subTest(option=option):
                result = self.run_script(option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Usage:", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_a_missing_file_is_a_one_line_usage_error(self):
        result = self.run_script("missing-file-for-md-links-test.md")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
