# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Run with python3 test_compare.py. No Windows host or compiler needed."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Compare(unittest.TestCase):
    def test_duplicate_result(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest, results = root / "manifest.json", root / "results.txt"
            manifest.write_text(json.dumps([dict(key="calls", status=42, output=None)]), encoding="ascii")
            for first, last in [(43, 42), (42, 43), (42, 42)]:
                with self.subTest(first=first, last=last):
                    results.write_text(f"RESULT calls {first} 1  \nRESULT calls {last} 2  \n", encoding="ascii")
                    run = subprocess.run(
                        [sys.executable, Path(__file__).with_name("compare.py"), manifest, results, root],
                        capture_output=True, text=True)
                    self.assertEqual(run.returncode, 1, run.stderr)
                    self.assertIn("duplicate result for calls", run.stderr)

    def test_redirected_results(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest, results = root / "manifest.json", root / "results.txt"
            manifest.write_text(json.dumps([dict(key="calls", status=42, output=None)]), encoding="ascii")
            for encoding in ("utf-8", "utf-8-sig", "utf-16"):
                for status in (42, 43):
                    with self.subTest(encoding=encoding, status=status):
                        results.write_bytes(f"RESULT calls {status} 1  \r\n".encode(encoding))
                        run = subprocess.run(
                            [sys.executable, Path(__file__).with_name("compare.py"), manifest, results, root],
                            capture_output=True, text=True)
                        self.assertEqual(run.returncode, int(status != 42), run.stderr)
                        self.assertIn("1 of 1" if status == 42 else "exit 43, wanted 42", run.stdout)

    def known(self, entry, **program):
        """compare.py over one program with the KNOWN entry `entry`; it prints `partial` and ends with 1 where 0 is wanted."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest, results, differences = root / "manifest.json", root / "results.txt", root / "differences.py"
            manifest.write_text(json.dumps([dict(key="calls", status=0, output=None, **program)]), encoding="ascii")
            differences.write_text(f'KNOWN = {{"calls": ("by design", "why", {entry!r})}}\n', encoding="ascii")
            results.write_text("RESULT calls 1 1 cGFydGlhbA== \n", encoding="ascii")
            run = subprocess.run([sys.executable, Path(__file__).with_name("compare.py"), manifest, results, root, differences],
                                 capture_output=True, text=True)
            return run.returncode, run.stdout

    def test_a_known_failure_is_the_recorded_one(self):
        did = hashlib.sha256(b"partial").hexdigest()[:16]
        self.assertEqual(self.known(("1", did))[0], 0)
        for other in [("2", did), ("1", hashlib.sha256(b"other").hexdigest()[:16]), ("build_failed", "-")]:
            with self.subTest(recorded=other):
                status, text = self.known(other)
                self.assertEqual(status, 1, text)
                self.assertIn("KNOWN records another failure than exit 1, output " + did, text)

    def test_a_known_build_failure_is_the_recorded_one(self):
        self.assertEqual(self.known(("link_failed", "-"), build_failed="link_failed")[0], 0)
        status, text = self.known(("link_failed", "-"), build_failed="build_failed")
        self.assertEqual(status, 1, text)
        self.assertIn("build_failed, which KNOWN does not record", text)


if __name__ == "__main__":
    unittest.main()
