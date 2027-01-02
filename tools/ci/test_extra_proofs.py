# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""extra_proofs.py: every group of the disk model's planted errors and every Windows library is checked."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extra_proofs as E  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def tree(folder, projects=("win-user", "win-load"), groups=("model", "log")):
    root = Path(folder)
    planted = root / E.PLANTED
    planted.parent.mkdir(parents=True)
    planted.write_text("GROUPS = {%s}\n" % ", ".join(f'"{g}": (X, [], X)' for g in groups), encoding="utf-8")
    (root / "x86-model").mkdir()
    (root / "antt/lib").mkdir(parents=True)
    for name in projects:
        project = root / "win-model" / name / "antt"
        project.mkdir(parents=True)
        (project / "antt-project.json").write_text(json.dumps({"src": "Lib_" + name}), encoding="utf-8")
    return root


def run(root, argv, fails=()):
    ran = []

    def fake(command, cwd):
        ran.append(command)
        return 1 if any(f in command for f in fails) else 0

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        status = E.main(argv, root=root, run=fake)
    return status, ran


class Disk(unittest.TestCase):
    def test_every_group_runs_also_after_one_has_failed(self):
        with tempfile.TemporaryDirectory() as folder:
            status, ran = run(tree(folder), ["disk", "antt"], fails=("model",))
        self.assertEqual(status, 1)
        self.assertEqual([c[-2] for c in ran], ["model", "log"])

    def test_passes_when_every_group_does(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(run(tree(folder), ["disk", "antt"])[0], 0)

    def test_no_group_is_a_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(run(tree(folder, groups=()), ["disk", "antt"])[0], 1)


class WinModel(unittest.TestCase):
    def test_every_library_is_checked_and_a_refused_one_is_a_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = tree(folder)
            status, ran = run(root, ["win-model", "antt"], fails=("win-model/win-load/antt/Lib_win-load",))
            self.assertTrue((root / E.LINK).exists())
        self.assertEqual(status, 1)
        self.assertEqual([c[1:] for c in ran], [["check", "--no-cache", "win-model/win-load/antt/Lib_win-load"],
                                                ["check", "--no-cache", "win-model/win-user/antt/Lib_win-user"]])

    def test_no_library_is_a_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(run(tree(folder, projects=()), ["win-model", "antt"])[0], 1)


class TheTree(unittest.TestCase):
    def test_the_job_of_the_release_build_runs_both(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        job = re.search(r"^  antt-proofs:\n(.*?)^  [a-z0-9-]+:\n", text, re.M | re.S)[1]
        recheck = job.index("recheck_proved.sh")
        for what in ("disk", "win-model"):
            self.assertGreater(job.find(f"extra_proofs.py {what} antt/target/release/antt"), recheck, what)


if __name__ == "__main__":
    unittest.main()
