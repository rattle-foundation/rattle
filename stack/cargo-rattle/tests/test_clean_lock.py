# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""On Windows `clean` keeps the lock that it holds until the rest of the folder is gone. It names the folder in the long
form there, so the lock must not be told by the whole path.

Run: python3 -m unittest discover -s tests -v
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle


class TheLockStays(unittest.TestCase):
    def test_the_lock_stays_when_the_folder_is_spelled_another_way(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        (tmp / "target" / "debug").mkdir(parents=True)
        for file in ("prove.lock", "other", "debug/inner"):
            (tmp / "target" / file).write_bytes(b"x")
        cargo_rattle._remove_but_the_lock(Path(os.path.relpath(tmp / "target")), tmp / "target" / "prove.lock")
        self.assertEqual(sorted(p.name for p in (tmp / "target").iterdir()), ["prove.lock"])


if __name__ == "__main__":
    unittest.main()
