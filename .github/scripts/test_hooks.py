# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The local git hooks run no code of a branch that somebody else wrote, neither on checkout nor on commit."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipIf(os.name == "nt", "the hooks are bash scripts")
class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.ran = self.dir / "ran"
        up = self.dir / "up"
        shutil.copytree(ROOT / "tools/hooks", up / "tools/hooks")
        (up / "tools/no-core-in-checkout.sh").write_text("#!/bin/bash\nexit 0\n")
        (up / "tools/no-core-in-checkout.sh").chmod(0o755)
        self.git(up, "init", "-q", "-b", "main")
        self.commit(up, "base")
        self.git(up, "checkout", "-q", "-b", "theirs")
        marker = "#!/bin/bash\necho x >> '%s'\n" % self.ran
        for file in ("tools/hooks/post-checkout", "tools/hooks/pre-commit", "tools/no-core-in-checkout.sh"):
            (up / file).write_text(marker)
            (up / file).chmod(0o755)
        self.commit(up, "theirs")
        self.git(up, "checkout", "-q", "main")
        self.clone = self.dir / "clone"
        self.git(self.dir, "clone", "-q", str(up), str(self.clone))

    def git(self, cwd, *args, **env):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd,
                              capture_output=True, text=True, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, **env})
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout + done.stderr

    def commit(self, cwd, text):
        self.git(cwd, "add", "-A")
        return self.git(cwd, "commit", "-q", "--allow-empty", "-m", text)

    def install(self):
        return subprocess.run(["bash", "tools/hooks/install.sh"], cwd=self.clone, capture_output=True, text=True)

    def test_a_branch_of_somebody_else_runs_nothing(self):
        self.git(self.clone, "config", "core.hooksPath", "tools/hooks")  # what the docs once said
        self.assertEqual(self.install().returncode, 0)
        self.git(self.clone, "checkout", "-q", "origin/theirs")
        said = self.commit(self.clone, "a commit on their branch")
        self.assertFalse(self.ran.exists())
        self.assertIn("NOT RUN", said)

    def test_every_spelling_of_the_old_setting_is_taken_back(self):
        everywhere = self.dir / "gitconfig"
        for where, value in (("--local", "tools/hooks/"), ("--local", "./tools/hooks"),
                             ("--local", str(self.clone / "tools/hooks")), ("--global", "tools/hooks")):
            with self.subTest(where=where, value=value):
                everywhere.write_text("")
                env = {"GIT_CONFIG_GLOBAL": str(everywhere)}
                self.git(self.clone, "config", where, "core.hooksPath", value, **env)
                done = subprocess.run(["bash", "tools/hooks/install.sh"], cwd=self.clone, capture_output=True, text=True,
                                      env={**os.environ, **env})
                self.assertEqual(done.returncode, 0, done.stderr)
                self.git(self.clone, "checkout", "-q", "origin/theirs", **env)
                self.git(self.clone, "checkout", "-q", "main", **env)
                self.assertFalse(self.ran.exists())

    def test_a_setting_that_stays_is_said_and_not_called_gone(self):
        other = self.dir / "other"
        other.write_text("[core]\n\thooksPath = tools/hooks\n")
        self.git(self.clone, "config", "extensions.worktreeConfig", "true")
        for args in (("--worktree", "core.hooksPath", "tools/hooks"), ("--local", "include.path", str(other))):
            with self.subTest(args):
                self.git(self.clone, "config", *args)
                done = self.install()
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("STILL", done.stderr)
                self.assertNotIn("no longer", done.stdout)
                self.git(self.clone, "config", args[0], "--unset-all", args[1])

    def test_a_folder_of_another_worktree_is_a_tree_too(self):
        self.git(self.clone, "config", "core.hooksPath", str(self.clone / "tools/hooks"))
        side = self.dir / "side"
        self.git(self.clone, "worktree", "add", "-q", str(side), "origin/main")
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--allow-empty",
                               "-m", "x"], cwd=side, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("install.sh", done.stderr)
        done = subprocess.run(["bash", "tools/hooks/install.sh"], cwd=side, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.git(self.clone, "checkout", "-q", "origin/theirs")
        self.assertFalse(self.ran.exists())

    def test_a_link_in_place_of_the_folder_is_not_written_through(self):
        hooks = self.clone / ".git/hooks"
        shutil.rmtree(hooks)
        hooks.symlink_to("../tools/hooks")
        done = self.install()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("is a link", done.stderr)

    def test_a_clone_with_the_old_setting_is_told_at_the_next_commit(self):
        self.git(self.clone, "config", "core.hooksPath", "tools/hooks")
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--allow-empty",
                               "-m", "x"], cwd=self.clone, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("install.sh", done.stderr)

    def test_a_toolchain_file_of_a_branch_stops_the_guards(self):
        self.assertEqual(self.install().returncode, 0)
        for file in ("rust-toolchain", "rust-toolchain.toml", "antt/rust-toolchain", "antt/rust-toolchain.toml",
                     "antt/.Cargo/config.toml"):
            with self.subTest(file):
                self.git(self.clone, "checkout", "-q", "-B", "one", "origin/main")
                (self.clone / file).parent.mkdir(parents=True, exist_ok=True)
                (self.clone / file).write_text("[toolchain]\npath = '/nowhere'\n")
                self.git(self.clone, "add", "-A")
                self.assertIn("NOT RUN", self.commit(self.clone, "a toolchain"))
        for hook in ("pre-commit", "pre-push"):
            self.assertIn("{,antt/}rust-toolchain{,.toml}", (ROOT / "tools/hooks" / hook).read_text())

    def test_the_guards_run_on_a_branch_of_ours_and_when_told_to(self):
        self.assertEqual(self.install().returncode, 0)
        self.git(self.clone, "checkout", "-q", "-b", "ours")
        (self.clone / "x.txt").write_text("x\n")
        self.assertNotIn("NOT RUN", self.commit(self.clone, "ours"))
        (self.clone / "tools/no-core-in-checkout.sh").write_text("#!/bin/bash\necho x >> '%s'\n" % self.ran)
        self.git(self.clone, "add", "-A")
        self.git(self.clone, "commit", "-q", "-m", "changed", RATTLE_HOOKS_TRUST="1")
        self.assertTrue(self.ran.exists())

    def test_install_refuses_on_a_branch_whose_hooks_differ_from_main(self):
        self.git(self.clone, "checkout", "-q", "origin/theirs")
        done = self.install()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("origin/main", done.stderr)
        self.assertFalse((self.clone / ".git/hooks/pre-commit").exists())

    def test_a_hook_that_is_not_ours_stays(self):
        hook = self.clone / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\n")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(hook.read_text(), "#!/bin/sh\n")

    def test_no_document_tells_people_to_point_git_at_the_folder(self):
        for file in ("tools/README.md", "docs/project/DOCUMENTATION.yaml", "docs/project/SECURITY-BASELINE.md",
                     "tools/hooks/pre-commit", "tools/hooks/pre-push"):
            self.assertNotIn("core.hooksPath tools/hooks", (ROOT / file).read_text(encoding="utf-8"), file)


if __name__ == "__main__":
    unittest.main()
