# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""stack_rattle.py reads the lists of stack/test.sh and stack/rattle.sh as they are written in the tree."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stack_rattle as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class TheTree(unittest.TestCase):
    def test_the_lists_of_the_tree_are_read(self):
        self.assertEqual(S.crates(ROOT)["ui-state"], "ui_state")
        self.assertIn("runtime::tests::executor::a_panic_fails_only_its_task", S.known(ROOT))


if __name__ == "__main__":
    unittest.main()
