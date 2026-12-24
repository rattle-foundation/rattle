# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for repo_layout.py: root entries and stack/ crates stay within LAYOUT.yaml."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import repo_layout
from project_dir import PROJECT

SAMPLE_LAYOUT = """schema: layout-v1
document: LAYOUT
root:
  - .github
  - README.md
  - docs
  - stack
stack_crates:
  - core
  - http
"""

SAMPLE_TEST_SH = """#!/bin/sh
CRATES=(
    "core:core:"
    "http:http:core"
)
"""


def make_tree(layout=SAMPLE_LAYOUT, test_sh=SAMPLE_TEST_SH):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / PROJECT).mkdir(parents=True)
    (root / PROJECT / repo_layout.LAYOUT_FILE).write_text(layout, encoding="utf-8")
    if test_sh is not None:
        (root / "stack").mkdir(parents=True, exist_ok=True)
        (root / "stack" / "test.sh").write_text(test_sh, encoding="utf-8")
    return tmp, root


BASE_FILES = [
    ".github/workflows/ci.yml",
    "README.md",
    "docs/project/LAYOUT.yaml",
    "stack/test.sh",
    "stack/core/src/lib.rt",
    "stack/http/src/lib.rt",
    "stack/cargo-rattle/cargo-rattle",
    "stack/cloud/README.md",
]


class RepoLayout(unittest.TestCase):
    def test_the_real_tree_passes(self):
        root = Path(__file__).resolve().parents[2]
        if not (root / PROJECT / repo_layout.LAYOUT_FILE).is_file():
            self.skipTest("a copy of .github alone (ci_controls); repo_layout.py runs on the checkout in CI")
        self.assertEqual(repo_layout.check(root), [])

    def test_a_clean_tree_passes_and_ignores_non_crate_stack_folders(self):
        tmp, root = make_tree()
        with tmp:
            self.assertEqual(repo_layout.check(root, BASE_FILES), [])

    def test_an_unlisted_root_file_is_refused(self):
        tmp, root = make_tree()
        with tmp:
            problems = repo_layout.check(root, BASE_FILES + ["stray.txt"])
            self.assertEqual(len(problems), 1)
            self.assertIn("root file 'stray.txt'", problems[0])
            self.assertIn("docs/", problems[0])
            self.assertIn("tools/", problems[0])

    def test_an_unlisted_root_folder_is_refused(self):
        tmp, root = make_tree()
        with tmp:
            problems = repo_layout.check(root, BASE_FILES + ["scratch/notes.md"])
            self.assertEqual(len(problems), 1)
            self.assertIn("root folder 'scratch'", problems[0])
            self.assertIn("docs/", problems[0])
            self.assertIn("tools/", problems[0])

    def test_an_unlisted_stack_crate_from_src_is_refused(self):
        tmp, root = make_tree()
        with tmp:
            problems = repo_layout.check(root, BASE_FILES + ["stack/extra/src/lib.rt"])
            self.assertEqual(len(problems), 1)
            self.assertIn("stack/extra/", problems[0])
            self.assertIn("named in an issue", problems[0])

    def test_an_unlisted_stack_crate_from_test_sh_is_refused(self):
        test_sh = SAMPLE_TEST_SH.replace(')\n', '    "extra:extra:core"\n)\n')
        tmp, root = make_tree(test_sh=test_sh)
        with tmp:
            problems = repo_layout.check(root, BASE_FILES)
            self.assertEqual(len(problems), 1)
            self.assertIn("stack/extra/", problems[0])
            self.assertIn("named in an issue", problems[0])

    def test_stale_root_and_stack_entries_are_refused(self):
        layout = SAMPLE_LAYOUT + "  - gone\n"
        tmp, root = make_tree(layout=layout)
        with tmp:
            files = [f for f in BASE_FILES if f != "README.md"]
            problems = repo_layout.check(root, files)
            self.assertEqual(len(problems), 2)
            self.assertTrue(any("root entry 'README.md'" in p for p in problems))
            self.assertTrue(any("stack crate 'gone'" in p for p in problems))

    def test_untracked_files_are_ignored(self):
        tmp, root = make_tree()
        with tmp:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            for rel in BASE_FILES:
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.exists():
                    p.write_text("", encoding="utf-8")
            subprocess.run(["git", "add", "--", *BASE_FILES], cwd=root, check=True)
            # Untracked local scratch file and crate directory must be ignored.
            (root / "local.tmp").write_text("x", encoding="utf-8")
            (root / "stack" / "local_build" / "src").mkdir(parents=True)
            (root / "stack" / "local_build" / "src" / "lib.rt").write_text("", encoding="utf-8")
            self.assertEqual(repo_layout.check(root), [])


if __name__ == "__main__":
    unittest.main()
