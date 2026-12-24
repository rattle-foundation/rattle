# SPDX-License-Identifier: Apache-2.0
"""Build, verify PEP 427 RECORD hashes, pip install, and test the rattle_py wheel."""

import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from build_wheel import _kernel_lib_name, build_wheel


class TestWheel(unittest.TestCase):
    def test_build_record_install_and_run_numpy_suite(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="rattle_wheel_test_") as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist"
            install_dir = tmp_path / "site"

            # RATTLE_PY_LIBRARY: the library that the Rattle compiler built (//examples/python:shared).
            # Without it, rustc builds the same source.
            library = os.environ.get("RATTLE_PY_LIBRARY")
            whl = build_wheel(dist_dir, source_root=here, library=library)
            self.assertTrue(whl.is_file())
            self.assertIn("-cp311-abi3-", whl.name)
            self.assertTrue(whl.name.endswith(".whl"))

            with zipfile.ZipFile(whl, "r") as zf:
                names = zf.namelist()
                record_names = [n for n in names if n.endswith(".dist-info/RECORD")]
                self.assertEqual(len(record_names), 1)
                record_name = record_names[0]
                dist_info = record_name.rsplit("/", 1)[0]
                self.assertIn(f"{dist_info}/METADATA", names)
                self.assertIn(f"{dist_info}/WHEEL", names)

                recorded = {}
                for line in zf.read(record_name).decode("utf-8").splitlines():
                    path, digest, size = line.split(",")
                    recorded[path] = (digest, size)

                self.assertEqual(set(recorded.keys()), set(names))
                self.assertEqual(recorded[record_name], ("", ""))

                if library:
                    # The library in the wheel is the one that was given, not one that rustc built.
                    packed = zf.read(f"rattle_py/{_kernel_lib_name()}")
                    self.assertEqual(
                        hashlib.sha256(packed).hexdigest(),
                        hashlib.sha256(Path(library).read_bytes()).hexdigest(),
                    )

                for name in names:
                    if name == record_name:
                        continue
                    data = zf.read(name)
                    expected_b64 = (
                        base64.urlsafe_b64encode(hashlib.sha256(data).digest())
                        .rstrip(b"=")
                        .decode("ascii")
                    )
                    self.assertEqual(recorded[name], (f"sha256={expected_b64}", str(len(data))))

            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--no-deps",
                    "--no-index",
                    "--target",
                    str(install_dir),
                    str(whl),
                ],
                check=True,
            )

            env = os.environ.copy()
            existing = env.get("PYTHONPATH")
            env["PYTHONPATH"] = (
                f"{install_dir}{os.pathsep}{existing}" if existing else str(install_dir)
            )
            check_loc = subprocess.run(
                [
                    sys.executable,
                    "-P",
                    "-c",
                    "import rattle_py; print(rattle_py.__file__)",
                ],
                cwd=str(install_dir),
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            imported_from = Path(check_loc.stdout.strip()).resolve()
            self.assertTrue(
                imported_from.is_relative_to(install_dir.resolve()),
                f"expected wheel import under {install_dir}, got {imported_from}",
            )
            subprocess.run(
                [sys.executable, "-P", str(here / "test_numpy.py"), "-v"],
                cwd=str(install_dir),
                env=env,
                check=True,
            )

    def test_build_from_prebuilt_library(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="rattle_wheel_prebuilt_") as tmp:
            tmp_path = Path(tmp)
            prebuilt_lib = tmp_path / _kernel_lib_name()
            subprocess.run(
                [
                    "rustc",
                    "--edition",
                    "2024",
                    "--crate-name",
                    "rattle_py_kernel",
                    "--crate-type=cdylib",
                    "-D",
                    "warnings",
                    str(here / "src" / "kernel.rs"),
                    "-o",
                    str(prebuilt_lib),
                ],
                check=True,
            )

            dist_dir = tmp_path / "dist"
            dist_dir_2 = tmp_path / "dist2"
            install_dir = tmp_path / "site"
            whl = build_wheel(dist_dir, source_root=here, library=prebuilt_lib)
            whl_2 = build_wheel(dist_dir_2, source_root=here, library=prebuilt_lib)
            self.assertTrue(whl.is_file())
            self.assertEqual(
                hashlib.sha256(whl.read_bytes()).hexdigest(),
                hashlib.sha256(whl_2.read_bytes()).hexdigest(),
            )

            with zipfile.ZipFile(whl, "r") as zf:
                names = zf.namelist()
                record_name = next(n for n in names if n.endswith(".dist-info/RECORD"))
                recorded = {
                    line.split(",")[0]: tuple(line.split(",")[1:])
                    for line in zf.read(record_name).decode("utf-8").splitlines()
                }
                self.assertEqual(set(recorded.keys()), set(names))
                for name in names:
                    if name == record_name:
                        continue
                    data = zf.read(name)
                    expected_b64 = (
                        base64.urlsafe_b64encode(hashlib.sha256(data).digest())
                        .rstrip(b"=")
                        .decode("ascii")
                    )
                    self.assertEqual(recorded[name], (f"sha256={expected_b64}", str(len(data))))

            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--no-deps",
                    "--no-index",
                    "--target",
                    str(install_dir),
                    str(whl),
                ],
                check=True,
            )

            env = os.environ.copy()
            existing = env.get("PYTHONPATH")
            env["PYTHONPATH"] = (
                f"{install_dir}{os.pathsep}{existing}" if existing else str(install_dir)
            )
            subprocess.run(
                [
                    sys.executable,
                    "-P",
                    "-c",
                    (
                        "import numpy as np, rattle_py; "
                        "a = np.array([1.0, 2.0, 3.0], dtype=np.float32); "
                        "b = np.array([4.0, 5.0, 6.0], dtype=np.float32); "
                        "assert abs(rattle_py.dot(a, b) - 32.0) < 1e-5"
                    ),
                ],
                cwd=str(install_dir),
                env=env,
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
