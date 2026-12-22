# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""tools/sync/sync.py: their tree is moved into our layout, then merged."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "sync"))
import sync as S  # noqa: E402

TABLE = {"moves": {"MISTAKES.yaml": "docs/project/MISTAKES.yaml"}, "drop_prefixes": ["site/"],
         "drop_files": [".github/workflows/pages.yml"], "ours": ["CONTRIBUTING.yaml"]}
ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


class Repo:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write({"MISTAKES.yaml": "a\nb\nc\n", "site/index.html": "<p>x</p>\n", "README.md": "r\n",
                    "antt/x.rs": "fn x() {}\n", "CONTRIBUTING.yaml": "c: 1\n"})
        self.commit("base")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, env=dict(os.environ, **ENV)).stdout.decode().strip()

    def write(self, files):
        for path, text in files.items():
            p = self.dir / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, newline="\n")

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def show(self, rev, path):
        return self.git("show", f"{rev}:{path}")


def build(their_mistakes):
    r = Repo()
    r.git("checkout", "-q", "-b", "theirs")
    r.write({"MISTAKES.yaml": their_mistakes, "site/index.html": "<p>y</p>\n", "site/new.html": "n\n",
             "antt/x.rs": "fn x() { 1; }\n", "CONTRIBUTING.yaml": "c: 2\n"})
    r.commit("their change")
    r.git("checkout", "-q", "main")
    r.git("mv", "MISTAKES.yaml", "docs-project-tmp")  # moved by hand, as the layout change did
    (r.dir / "docs" / "project").mkdir(parents=True)
    r.git("mv", "docs-project-tmp", "docs/project/MISTAKES.yaml")
    r.write({"docs/project/MISTAKES.yaml": "A\nb\nc\n"})
    r.git("rm", "-rq", "site", "CONTRIBUTING.yaml")
    r.write({"CONTRIBUTING.md": "# ours\n", "README.md": "ours\n"})
    r.commit("our layout")
    return r


class Sync(unittest.TestCase):
    def run_sync(self, r, **kw):
        lines = []
        code = S.sync("theirs", cwd=r.dir, table=TABLE, branch="refs/heads/merged", out=lines.append, **kw)
        return code, lines

    def test_their_edit_lands_in_the_moved_file_and_the_rest_follows(self):
        r = build("a\nb\nC\n")
        self.addCleanup(r.tmp.cleanup)
        code, lines = self.run_sync(r)
        self.assertEqual(code, 0, lines)
        self.assertEqual(r.show("merged", "docs/project/MISTAKES.yaml"), "A\nb\nC")
        self.assertEqual(r.show("merged", "antt/x.rs"), "fn x() { 1; }")
        self.assertEqual(r.show("merged", "README.md"), "ours")
        self.assertEqual(r.git("ls-tree", "--name-only", "merged", "site/"), "")
        self.assertEqual(len(r.git("rev-list", "--parents", "-n1", "merged").split()), 3)

    def test_what_they_changed_in_a_dropped_or_rewritten_file_is_shown_not_taken(self):
        r = build("a\nb\nC\n")
        self.addCleanup(r.tmp.cleanup)
        _, lines = self.run_sync(r)
        text = "\n".join(lines)
        self.assertIn("not taken (we dropped it): site/index.html", text)
        self.assertIn("not taken (we rewrote it): CONTRIBUTING.yaml", text)
        self.assertEqual(r.show("merged", "CONTRIBUTING.md"), "# ours")

    def test_a_real_conflict_is_reported_with_its_path_and_markers(self):
        r = build("X\nb\nc\n")
        self.addCleanup(r.tmp.cleanup)
        code, lines = self.run_sync(r)
        self.assertEqual(code, 1)
        self.assertIn("conflict: docs/project/MISTAKES.yaml", lines)
        self.assertIn("<<<<<<<", r.show("merged", "docs/project/MISTAKES.yaml"))

    def test_a_dry_run_makes_nothing(self):
        r = build("a\nb\nC\n")
        self.addCleanup(r.tmp.cleanup)
        code, lines = self.run_sync(r, dry=True)
        self.assertEqual(code, 0)
        self.assertEqual(subprocess.run(["git", "rev-parse", "--verify", "-q", "merged"], cwd=r.dir).returncode, 1)

    def test_nothing_to_take_when_their_main_is_already_in(self):
        r = build("a\nb\nC\n")
        self.addCleanup(r.tmp.cleanup)
        r.git("merge", "-q", "-s", "ours", "-m", "take", "theirs")
        code, lines = self.run_sync(r)
        self.assertEqual(code, 0)
        self.assertIn("nothing to take", lines[0])


class Table(unittest.TestCase):
    def test_the_real_table_is_well_formed(self):
        table = json.loads((ROOT / "tools/sync/moves.json").read_text(encoding="utf8"))
        for old, new in table["moves"].items():
            self.assertTrue(new.startswith("docs/project/"), old)
            self.assertTrue((ROOT / new).exists(), new)
        tracked = set(subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n"))
        for prefix in table["drop_prefixes"]:
            self.assertTrue(prefix.endswith("/"), prefix)
            self.assertFalse([p for p in tracked if p.startswith(prefix)], prefix)
        for path in table["drop_files"] + table["ours"]:
            self.assertNotIn(path, tracked)


if __name__ == "__main__":
    unittest.main()
