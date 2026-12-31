# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Each planted bug of controls.py still finds its place. The rows run only for a change to the workflows or tools/ci,
so a change to another tool could else leave a row behind that fails a later pull request of somebody else."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controls  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class Rows(unittest.TestCase):
    def test_the_text_of_each_planted_bug_occurs_once(self):
        stale = []
        for rel, old, *_ in controls.CONTROLS:
            path = ROOT / rel
            count = path.read_text(encoding="utf-8").count(old) if path.is_file() else 0
            if count != 1:
                stale.append((rel, count, old))
        self.assertEqual(stale, [], "repair these rows of tools/ci/controls.py together with the change")


class Ends(unittest.TestCase):  # its own class: its row runs it in a copy, where the test above fails by nature
    def test_a_planted_bug_keeps_the_line_ends(self):
        for end in (b"\n", b"\r\n"):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "f").write_bytes(end.join((b"a", b"b", b"")))
                controls.apply(Path(tmp), "f", "b", "c")
                self.assertEqual((Path(tmp) / "f").read_bytes(), end.join((b"a", b"c", b"")))


class Apart(unittest.TestCase):
    def test_each_control_has_a_temporary_folder_of_its_own(self):
        seen = []

        def ran(command, **options):
            env = options.get("env") or dict(os.environ)
            own = env.get("TMPDIR", "")
            seen.append((own, env.get("TEMP"), env.get("TMP"), os.path.isdir(own)))
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(controls, "COPY", []), mock.patch.object(controls, "apply"), \
                mock.patch.object(controls.subprocess, "run", ran):
            for _ in range(2):
                controls.run(("f", "old", "new", "test_x", "test_y"))
        for own, temp, tmp, there in seen:
            self.assertEqual((temp, tmp, there), (own, own, True))
            self.assertFalse(os.path.exists(own))
        self.assertEqual(len({own for own, *_ in seen}), 2)


if __name__ == "__main__":
    unittest.main()
