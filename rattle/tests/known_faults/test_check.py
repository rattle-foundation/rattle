# Copyright 2026 The TwinRattle authors
# SPDX-License-Identifier: Apache-2.0

"""Run with python3 test_check.py, on Linux or macOS. Needs neither Rattle nor rustc: a script stands in for each."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import check

# Builds the empty program, and does with any other what its MODE says.
STAND_IN = """#!/bin/sh
for word; do
    case "$before" in --output|-o) out=$word;; esac
    case "$word" in *empty.rs*) empty=yes;; esac
    before=$word
done
if [ "$empty" = yes ] && [ "$MODE" != nothing ]; then MODE='exit 0'; fi
case "$MODE" in
    exit*) printf '#!/bin/sh\\n%s\\n' "$MODE" > "$out"; chmod +x "$out";;
    hangs) exec sleep 30;;
    crashes) echo 'error: half a message' >&2; kill -s SEGV $$;;
    silent) exit 1;;
    bug) echo 'error: compiler bug: lost' >&2; exit 1;;
    nothing) echo 'error: no library' >&2; exit 1;;
    *) echo "error: $MODE" >&2; exit 1;;
esac
"""


@unittest.skipIf(os.name == "nt", "the stand-ins are shell scripts")
class Check(unittest.TestCase):
    def check(self, mode, *options, ours="error: too new", today="refused", rustc="status 3"):
        """The exit status, the text, and the file afterwards, for one program whose recorded answer is given."""
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "001").mkdir()
            for file in ("main.rt", "twin.rs"):
                (folder / "001" / file).write_text("", encoding="utf-8")
            item = dict(program="001", documented="a fault", rustc=rustc, today=today, ours=ours)
            (folder / "answers.json").write_text(json.dumps([item]), encoding="utf-8")
            for compiler in ("rattle", "rustc"):
                (folder / compiler).write_text(STAND_IN, encoding="utf-8")
                (folder / compiler).chmod(0o755)
            said = io.StringIO()
            with mock.patch.object(check, "HERE", name), mock.patch.object(check, "BUILD_LIMIT", 2), \
                    mock.patch.dict(os.environ, MODE=mode, PATH=name + os.pathsep + os.environ["PATH"]), \
                    mock.patch.object(sys, "argv", ["", "--rattle", name + "/rattle", "--std", name, *options]), \
                    contextlib.redirect_stdout(said):
                try:
                    status = check.main()
                except SystemExit as stop:
                    status = stop.code
            return status, said.getvalue(), json.loads((folder / "answers.json").read_text(encoding="utf-8"))[0]

    def test_the_recorded_answer_passes(self):
        self.assertEqual(self.check("too new")[0], 0)
        self.assertEqual(self.check("exit 4", ours="status 4", today="differs")[0], 0)

    def test_a_breakdown_is_no_refusal(self):
        for mode in ("hangs", "crashes", "silent", "bug"):
            for options in ([], ["--update"]):
                with self.subTest(mode=mode, options=options):
                    status, _, item = self.check(mode, *options)
                    self.assertIn("001, our compiler: broken", str(status))
                    self.assertEqual(item["ours"], "error: too new")

    def test_a_missing_library_is_no_refusal(self):
        status = self.check("nothing", ours="error: no library")[0]
        self.assertIn("Our compiler doesn't build an empty program", str(status))

    def test_a_breakdown_of_rustc_is_no_refusal(self):
        # The stand-ins do the same, so Rattle's part is replaced here.
        with mock.patch.object(check, "with_rattle", side_effect=lambda *a: ("status 0", "")):
            for mode in ("hangs", "crashes", "bug"):
                with self.subTest(mode=mode):
                    status = self.check(mode, "--rustc", ours="status 0", today="differs", rustc="refused")[0]
                    self.assertIn("001, rustc: broken", str(status))
            status = self.check("nothing", "--rustc", ours="status 0", today="differs", rustc="refused")[0]
            self.assertIn("rustc doesn't build an empty program", str(status))

    def test_another_error_or_another_ending_is_a_change(self):
        status, said, _ = self.check("another reason")
        self.assertEqual(status, 1)
        self.assertIn("error: another reason", said)
        status, said, _ = self.check("exit 5", ours="status 4", today="differs")
        self.assertEqual(status, 1)
        self.assertIn("status 5", said)

    def test_a_fault_that_is_gone_is_a_change(self):
        status, said, _ = self.check("exit 3", ours="status 4", today="differs")
        self.assertEqual(status, 1)
        self.assertIn("as rustc", said)

    def test_update_writes_the_new_answer(self):
        status, _, item = self.check("exit 3", "--update", ours="status 4", today="differs")
        self.assertEqual((status, item["today"], item["ours"]), (0, "as rustc", "status 3"))


if __name__ == "__main__":
    unittest.main()
