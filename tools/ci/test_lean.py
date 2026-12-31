# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""lean.py: each model is built where its lakefile is, with the Lean its lean-toolchain names."""
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lean as L  # noqa: E402
import plan as P  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def runner(version, log):
    def run(cmd, **kw):
        log.append((cmd, kw.get("cwd")))
        return types.SimpleNamespace(returncode=0, stdout=f"Lean (version {version}, x86_64-unknown-linux-gnu, commit abc, Release)")
    return run


class Models(unittest.TestCase):
    def test_every_model_the_plan_can_select_has_a_folder_and_the_other_way_round(self):
        self.assertEqual(sorted(L.FOLDERS), sorted(P.MODELS))

    def test_every_folder_holds_a_lakefile_and_a_toolchain_file(self):
        for model, sub in L.FOLDERS.items():
            d = ROOT / model / sub
            if not d.is_dir():
                self.skipTest(f"{model} is not in this checkout")
            self.assertTrue((d / "lakefile.lean").exists() or (d / "lakefile.toml").exists(), model)
            self.assertTrue((d / "lean-toolchain").exists(), model)

    def test_all_models_name_the_version_that_the_action_installs(self):
        action = (ROOT / ".github/actions/lean/action.yml").read_text(encoding="utf-8")
        version = re.search(r"VERSION: (\S+)", action).group(1)
        for model, sub in L.FOLDERS.items():
            d = ROOT / model / sub
            if d.is_dir():
                self.assertEqual(L.toolchain(d), version, model)


    @unittest.skipIf(os.name == "nt", "the action runs on Linux")
    def test_the_action_leaves_out_only_the_folder_with_the_other_projects_lean(self):
        action = (ROOT / ".github/actions/lean/action.yml").read_text(encoding="utf-8")
        line = re.search(r"^ +(want=.*)$", action, re.M).group(1)
        ours, theirs = "leanprover/lean4:v4.33.1", "leanprover/lean4:v4.36.0"

        def wanted(other):
            with tempfile.TemporaryDirectory() as t:
                for folder, text in ((".", ours), ("crosscheck/ours", ours), (other, theirs)):
                    d = Path(t, "arm64-model", folder)
                    d.mkdir(parents=True, exist_ok=True)
                    (d / "lean-toolchain").write_text(text + "\n")
                return subprocess.run(["bash", "-c", line + '; echo "$want"'], cwd=t, env=dict(os.environ, MODEL="arm64-model"),
                                      capture_output=True, text=True, check=True).stdout.split()

        self.assertEqual(wanted("crosscheck/dmoracle"), [ours])
        for other in ("crosscheck/ours", "crosscheck/dmoracle2", "oracle"):
            self.assertIn(theirs, wanted(other), other)


class Build(unittest.TestCase):
    def folder(self, text="leanprover/lean4:v4.33.1\n"):
        tmp = tempfile.TemporaryDirectory()
        d = Path(tmp.name) / "ptx-model"
        d.mkdir()
        (d / "lean-toolchain").write_text(text)
        return tmp, tmp.name

    def test_lake_build_runs_in_the_models_folder(self):
        tmp, root = self.folder()
        log = []
        with tmp:
            self.assertEqual(L.build("ptx-model", root, runner(("4.33.1"), log)), 0)
        self.assertEqual(log[-1][0], ["lake", "build"])
        self.assertTrue(str(log[-1][1]).replace("\\", "/").endswith("ptx-model"))

    def test_another_installed_version_stops_before_lake_runs(self):
        tmp, root = self.folder()
        log = []
        with tmp, self.assertRaises(SystemExit):
            L.build("ptx-model", root, runner("4.30.0", log))
        self.assertFalse([c for c, _ in log if c[0] == "lake"])

    def test_a_toolchain_that_is_not_a_plain_release_is_refused(self):
        tmp, root = self.folder("leanprover/lean4:nightly\n")
        with tmp, self.assertRaises(SystemExit):
            L.build("ptx-model", root, runner("4.33.1", []))

    def test_a_model_that_is_not_known_is_refused(self):
        with self.assertRaises(SystemExit):
            L.build("../x", ".", runner("4.33.1", []))


if __name__ == "__main__":
    unittest.main()
