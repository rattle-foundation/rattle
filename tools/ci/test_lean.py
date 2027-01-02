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
        for model, subs in L.FOLDERS.items():
            for sub in subs:
                d = ROOT / model / sub
                if not d.is_dir():
                    self.skipTest(f"{model} is not in this checkout")
                self.assertTrue((d / "lakefile.lean").exists() or (d / "lakefile.toml").exists(), (model, sub))
                self.assertTrue((d / "lean-toolchain").exists(), (model, sub))

    def test_every_lakefile_of_the_windows_models_is_built(self):
        found = {p.parent.relative_to(ROOT / "win-model").as_posix() for p in (ROOT / "win-model").glob("*/lean/lakefile.*")}
        if not found:
            self.skipTest("win-model is not in this checkout")
        self.assertEqual(found, set(L.FOLDERS["win-model"]))

    def test_all_models_name_the_version_that_the_action_installs(self):
        action = (ROOT / ".github/actions/lean/action.yml").read_text(encoding="utf-8")
        version = re.search(r"VERSION: (\S+)", action).group(1)
        for model, subs in L.FOLDERS.items():
            for sub in subs:
                d = ROOT / model / sub
                if d.is_dir():
                    self.assertEqual(L.toolchain(d), version, (model, sub))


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

    def test_each_part_of_a_model_is_built_and_the_first_failure_ends_it(self):
        parts = ["win-user/lean", "win-load/lean", "win-call/lean"]
        for failing, built, status in ((None, parts, 0), ("win-load", parts[:2], 3), ("win-call", parts, 3)):
            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as root:
                for part in parts:
                    folder = Path(root) / "win-model" / part
                    folder.mkdir(parents=True)
                    (folder / "lean-toolchain").write_text("leanprover/lean4:v4.33.1\n")
                log = []

                def run(cmd, **kw):
                    result = runner("4.33.1", log)(cmd, **kw)
                    if cmd[:2] == ["lake", "build"] and failing and failing in str(kw["cwd"]):
                        result.returncode = 3
                    return result

                self.assertEqual(L.build("win-model", root, run), status)
                self.assertEqual([Path(cwd).relative_to(Path(root) / "win-model").as_posix()
                                  for cmd, cwd in log if cmd[0] == "lake"], built)

    def test_arm64_stops_on_a_failed_digit_pair_control(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "arm64-model"
            folder.mkdir()
            (folder / "lean-toolchain").write_text("leanprover/lean4:v4.33.1\n")
            log = []
            pair = ["lake", "env", "lean", "--run", "darwin/probes/digit_pair_controls.lean"]

            def run(cmd, **kw):
                result = runner("4.33.1", log)(cmd, **kw)
                if cmd == pair:
                    result.returncode = 5
                return result

            self.assertEqual(L.build("arm64-model", root, run), 5)
            self.assertEqual(log[1:], [(["lake", "build"], folder), (pair, folder)])

    def test_arm64_runs_the_byte_load_probe_only_after_a_successful_build(self):
        for build, probe, image, expected in ((0, 0, 0, 0), (0, 0, 5, 5), (0, 7, 0, 7), (3, 0, 0, 3)):
            with self.subTest(build=build, probe=probe, image=image), tempfile.TemporaryDirectory() as root:
                folder = Path(root) / "arm64-model"
                folder.mkdir()
                (folder / "lean-toolchain").write_text("leanprover/lean4:v4.33.1\n")
                log = []

                def run(cmd, **kw):
                    result = runner("4.33.1", log)(cmd, **kw)
                    if cmd[0] == "lake" and cmd[-1] != "darwin/probes/digit_pair_controls.lean":
                        result.returncode = build if cmd[1] == "build" else probe
                    if cmd[0] == sys.executable:
                        result.returncode = image
                    return result

                self.assertEqual(L.build("arm64-model", root, run), expected)
                calls = [(["lake", "build"], folder)]
                if not build:
                    calls.append((["lake", "env", "lean", "--run", "darwin/probes/digit_pair_controls.lean"], folder))
                    calls.append((["lake", "env", "lean", "--run", "darwin/probes/inline_read.lean"], folder))
                    if not probe:
                        calls.append(([sys.executable, "-B", "darwin/probes/tiny_image.py", "--example"], folder))
                self.assertEqual(log[1:], calls)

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
