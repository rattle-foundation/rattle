"""Tests for trusted_base.py: which paths are trusted, and what counts as a reason."""
import os
import re
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

import trusted_base as T

def git(cwd, *args, data=None, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, input=data,
                          env=env).stdout


class WhatTheProofsRestOn(unittest.TestCase):
    """The list has to grow with the build: what a trusted part is built from is trusted too."""

    def setUp(self):
        self.pats = T.patterns()

    def test_each_crate_below_a_trusted_crate_is_trusted(self):
        members = {}
        for manifest in [*T.ROOT.glob("antt/crates/*/Cargo.toml"), *T.ROOT.glob("antt/kernels/*/Cargo.toml")]:
            data = tomllib.loads(manifest.read_text())
            needs = {**data.get("dependencies", {}), **data.get("build-dependencies", {})}
            members[data["package"]["name"]] = (manifest.parent.relative_to(T.ROOT).as_posix() + "/src/lib.rs", needs)
        image = tomllib.loads((T.ROOT / "rattle/bootstrap/image/Cargo.toml").read_text())["dependencies"]
        for name in image:
            if name in members:
                self.assertTrue(T.trusted(members[name][0], self.pats), f"{name}, which the compiler links")
        for name, (path, needs) in members.items():
            if T.trusted(path, self.pats):
                for need in needs:
                    if need in members:
                        self.assertTrue(T.trusted(members[need][0], self.pats), f"{need}, which {name} needs")

    def test_each_library_that_the_logic_imports_is_trusted(self):
        build = (T.ROOT / "rattle/bazel/BUILD.bazel").read_text()
        folders = {label.replace(":", "/") for label in re.findall(r'"//([a-z0-9_/-]+(?::[a-z0-9_-]+)?)": "[A-Za-z0-9_.]+"\s*[,}]', build)}
        self.assertIn("antt/seplogic", folders)
        self.assertIn("logic/linux/host", folders)  # alone on its line, so no comma follows it
        for folder in folders:
            here = T.ROOT / "rattle" / folder
            if folder.startswith("antt/"):
                name = folder.split("/")[1]
                here = next((p for p in (T.ROOT / "antt/port" / name, T.ROOT / "antt/lib" / name) if p.is_dir()), T.ROOT / "antt/lib")
            self.assertTrue(T.trusted(here.relative_to(T.ROOT).as_posix() + "/src/Lib.antt", self.pats), folder)

    def test_the_program_that_gives_the_verdict_is_trusted(self):
        # Its exit status is what the build believes (rattle/bazel/antt.bzl), and nothing trusted depends on it.
        for path in ("antt/crates/antt/src/main.rs", "antt/crates/antt-cli/src/lib.rs", "rattle/BUILD.bazel"):
            self.assertTrue((T.ROOT / path).is_file(), path)
            self.assertTrue(T.trusted(path, self.pats), path)

    def test_what_sets_up_the_build_is_trusted(self):
        for path in ("antt/Cargo.toml", "rattle/bootstrap.sh", "rattle/MODULE.bazel", "rattle/MODULE.bazel.lock",
                     "rattle/.bazelrc", "rattle/.bazelversion", "rattle/antt/BUILD.bazel",
                     # None of these is there, and cargo, rustup or bazelisk obeys each one as soon as it is.
                     "antt/.cargo/config.toml", ".cargo/config.toml", "antt/kernels/proved/.cargo/config", "rust-toolchain",
                     "antt/rust-toolchain", "antt/crates/rust-toolchain.toml", "rattle/tools/bazel", "rattle/user.bazelrc",
                     "rattle/.bazeliskrc", "rattle/.bazelignore"):
            self.assertTrue(T.trusted(path, self.pats), path)


class Repo:
    """main with a few files."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        git(self.dir, "init", "-q", "-b", "main")
        self.write("docs/guide.md", "# Guide\n")
        self.write("antt/crates/antt-core/src/lib.rs", "pub fn core() {}\n")
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-qm", "base")

    def write(self, path, text):
        p = self.dir / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode())


def criss_cross(dir):
    """main and pr share two merge bases; pr's merge commit quietly reverts antt-core.

    Returns the head commit. A diff from either one merge base can miss the
    revert; the real merge result keeps it.
    """
    core = "antt/crates/antt-core/src/lib.rs"
    git(dir, "checkout", "-q", "-b", "b", "main")
    (dir / core).write_text("pub fn core() { checked() }\n")
    git(dir, "commit", "-qam", "b", when="2026-01-01T00:00:00Z")
    git(dir, "checkout", "-q", "-b", "a", "main")
    (dir / "docs/a.md").write_text("# A\n")
    git(dir, "add", "-A")
    git(dir, "commit", "-qm", "a", when="2026-01-02T00:00:00Z")
    git(dir, "checkout", "-q", "main")
    git(dir, "merge", "-q", "--no-ff", "-m", "main takes a and b", "a", "b", when="2026-01-03T00:00:00Z")
    git(dir, "checkout", "-q", "-b", "evil", "b")
    git(dir, "merge", "-q", "--no-ff", "--no-commit", "a")
    (dir / core).write_text("pub fn core() {}\n")
    git(dir, "add", "-A")
    git(dir, "commit", "-qm", "merge a", when="2026-01-03T00:00:00Z")
    git(dir, "checkout", "-q", "main")
    # The newest merge base, the one a three-dot diff reads from, hides it.
    assert core not in git(dir, "diff", "--name-only", "main...evil").decode().split()
    return core

PATS = T.patterns("* @o\n/antt/kernels/ @o\n/antt/devloop.sh @o\n**/lean-toolchain @o\n**/third_party/ @o\n/.github/ @o\n")


class Paths(unittest.TestCase):
    def test_trusted(self):
        for path in ("antt/kernels/a.rs", "antt/devloop.sh", "x86-model/lean-toolchain", "lean-toolchain",
                     "rattle/third_party/x/y", "third_party/z", ".github/workflows/a.yml"):
            self.assertTrue(T.trusted(path, PATS), path)

    def test_not_trusted(self):
        for path in ("antt/devloop.sh.bak", "antt/kernelsX/a", "x/lean-toolchain.txt", "my_third_party/a",
                     "stack/ui/src/lib.rs", "github/a", "antt/docs/kernels/a.md"):
            self.assertFalse(T.trusted(path, PATS), path)

    def test_another_case_is_no_way_round(self):
        for path in ("antt/.Cargo/config.toml", "\u017ftack/crypto/src/lib.rs"):
            self.assertTrue(T.looks_trusted(path, T.patterns()), path)

    def test_a_link_with_the_name_of_a_trusted_folder_is_trusted(self):
        for path in ("antt/.cargo", ".cargo", "antt/kernels", "antt/third_party"):
            self.assertTrue(T.looks_trusted(path, T.patterns()), path)
        self.assertFalse(T.looks_trusted("stack/ui/src/lib.rs", T.patterns()))

    def test_the_real_list_reads(self):
        self.assertIn("/antt/kernels/", T.patterns())


class FailsClosed(unittest.TestCase):
    def test_unknown_pattern_forms_are_refused(self):
        for bad in ("*.rs", "docs", "/antt/crates/antt-*/", "antt/lib/", "/a/[ab]/"):
            with self.assertRaises(T.BadPattern, msg=bad):
                T.patterns(f"{bad} @o\n")


class Reasons(unittest.TestCase):
    def test_text_counts(self):
        self.assertTrue(T.soundness_text("## Soundness\nThe kernel is unchanged.\n## Other\n"))

    def test_missing_empty_or_comment_only_does_not(self):
        for body in ("", "## Summary\nx", "## Soundness\n\n## Next\ny", "## Soundness\n<!-- say why -->\n"):
            self.assertFalse(T.soundness_text(body), body)


class MergeResult(unittest.TestCase):
    def test_a_revert_hidden_by_two_merge_bases_is_seen(self):
        repo = Repo()
        self.addCleanup(repo.tmp.cleanup)
        core = criss_cross(repo.dir)
        self.assertIn(core, T.changed_files("main", "evil", cwd=repo.dir))

    def test_a_conflict_is_refused(self):
        repo = Repo()
        self.addCleanup(repo.tmp.cleanup)
        git(repo.dir, "checkout", "-q", "-b", "x", "main")
        repo.write("docs/guide.md", "x\n")
        git(repo.dir, "commit", "-qam", "x")
        git(repo.dir, "checkout", "-q", "main")
        repo.write("docs/guide.md", "y\n")
        git(repo.dir, "commit", "-qam", "y")
        self.assertIsNone(T.changed_files("main", "x", cwd=repo.dir))


class CheckedCodeIsListed(unittest.TestCase):
    """What the checker and the compiler are built from is in the real CODEOWNERS."""

    def local_dependencies(self, manifest):
        """The folders of this repository that a Cargo.toml builds against, without its tests' own (dev) dependencies."""
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        found = set()
        for table in (data, *data.get("target", {}).values()):
            for kind in ("dependencies", "build-dependencies"):
                for name, spec in table.get(kind, {}).items():
                    if isinstance(spec, dict) and spec.get("workspace"):
                        spec = self.shared.get(name, {})
                        folder = T.ROOT / "antt"
                    else:
                        folder = manifest.parent
                    if isinstance(spec, dict) and "path" in spec:
                        found.add((folder / spec["path"]).resolve())
        return found

    def test_every_crate_that_the_checker_is_built_from(self):
        root = T.ROOT.resolve()
        self.shared = tomllib.loads((root / "antt/Cargo.toml").read_text(encoding="utf-8"))["workspace"]["dependencies"]
        todo, crates = [root / "antt/crates/antt", root / "antt/crates/antt-core"], set()
        while todo:
            crate = todo.pop()
            if crate not in crates:
                crates.add(crate)
                todo += self.local_dependencies(crate / "Cargo.toml")
        self.assertGreater(len(crates), 10)  # a walk that finds nothing would prove nothing
        pats = T.patterns()
        missing = [p for p in sorted(c.relative_to(root).as_posix() for c in crates) if not T.trusted(p + "/src/lib.rs", pats)]
        self.assertEqual(missing, [], "part of the checker, and not in .github/CODEOWNERS")

    def test_the_build_files_and_the_crates_beside_tls(self):
        pats = T.patterns()
        for path in ("antt/Cargo.toml", "rattle/antt/BUILD.bazel", "rattle/bootstrap.sh", "rattle/BUILD.bazel", "rattle/MODULE.bazel",
                     "rattle/MODULE.bazel.lock", "rattle/REPO.bazel", "rattle/.bazelrc", "rattle/.bazelversion",
                     "x86-model/lake-manifest.json", "stack/x509/src/lib.rs", "stack/https/src/lib.rs", "stack/http3/src/lib.rs"):
            with self.subTest(path):
                self.assertTrue((T.ROOT / path).is_file(), "gone: say here what took its place")
                self.assertTrue(T.trusted(path, pats), "not in .github/CODEOWNERS")


class Teams(unittest.TestCase):
    def test_every_owner_in_the_real_file_is_the_one_team(self):
        owned = {o for line in (T.ROOT / ".github/CODEOWNERS").read_text().splitlines()
                 if line.strip() and not line.startswith("#") for o in line.split("#")[0].split()[1:]}
        self.assertEqual(owned, {"@rattle-foundation/core"})

    def test_prose_lines_are_owned_and_not_trusted(self):
        co = "* @o\n/antt/kernels/ @o\n/README.md @o # prose\n"
        pats = T.patterns(co)
        self.assertNotIn("/README.md", pats)
        self.assertFalse(T.trusted("README.md", pats))
        self.assertIn("/antt/kernels/", pats)

    def test_the_governance_paths_are_the_trusted_base(self):
        for path in ("MAINTAINERS", "GOVERNANCE.md", ".github/CODEOWNERS", "tools/check.py", "SECURITY.md"):
            self.assertTrue(T.trusted(path, T.patterns()), path)


if __name__ == "__main__":
    unittest.main()
