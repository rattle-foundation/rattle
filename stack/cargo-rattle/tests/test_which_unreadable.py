# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A folder on PATH that cannot be searched (a normal user with `/root/bin` left in PATH) is passed over, and
does not end a command with a traceback.

Run: python3 -m unittest discover -s tests -v
"""

import errno
import os
import stat
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from test_cargo_rattle import cargo_rattle


def deny_search(closed):
    """Use real permissions unless the runner can bypass mode 000."""
    try:
        (closed / "bin" / "cc").stat()
    except PermissionError:
        return nullcontext()
    real_stat = os.stat

    def search(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and Path(file).parent == closed / "bin":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), file)
        return real_stat(file, *args, **kwargs)

    return mock.patch.object(os, "stat", search)


class Unreadable(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_folder_that_cannot_be_searched_is_passed_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            closed, open_ = Path(tmp) / "closed", Path(tmp) / "open"
            (closed / "bin").mkdir(parents=True)
            (closed / "bin" / "cc").touch()  # A search that bypasses the denial would find this one.
            open_.mkdir()
            (open_ / "cc").write_text("#!/bin/sh\n")
            os.chmod(closed, 0)
            try:
                path = os.pathsep.join([str(closed / "bin"), str(open_)])
                with mock.patch.dict(os.environ, {"PATH": path}), deny_search(closed):
                    self.assertEqual(cargo_rattle.which_on_path("cc"), open_ / "cc")
                    self.assertIsNone(cargo_rattle.which_on_path("nothing-like-this"))
            finally:
                os.chmod(closed, stat.S_IRWXU)


if __name__ == "__main__":
    unittest.main()
