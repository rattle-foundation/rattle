# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What a build does with a `target` folder and a manifest that came with a cloned project.

A link or a pipe where a build reads or writes a file by a name that is known in advance must neither
lead the compiler's output to another file of the user, nor make a read that never ends. A download of
a package has the limits of every other download.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import shutil
import signal
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import _cwd, cargo_rattle

POSIX = os.name != "nt"


class Hung(Exception):
    pass


class within:
    """Raises `Hung` in the code that is in its `with` after `seconds`, even in a read that blocks."""

    def __init__(self, seconds=20):
        self.seconds = seconds

    def __enter__(self):
        def stop(*_):
            raise Hung("it went on for %d seconds" % self.seconds)
        self.old = signal.signal(signal.SIGALRM, stop)
        signal.alarm(self.seconds)

    def __exit__(self, *_):
        signal.alarm(0)
        signal.signal(signal.SIGALRM, self.old)


@unittest.skipUnless(POSIX, "links and pipes")
class Target(Base):
    def victim(self, text="mine"):
        file = self.tmp / ("victim-%s.txt" % text.strip(".").replace("/", "-"))
        file.write_text(text)
        return file

    def built(self):
        folder = self.project("hello")
        self.assertEqual(self.build(folder)[0], 0)
        return folder

    def test_a_link_where_a_build_writes_does_not_lead_the_output_to_another_file(self):
        folder = self.built()
        out = folder / "target/debug"
        victims = {}
        # The temporary program, the key of the build, and (for a library) an interface.
        for name in (".hello.part", ".fingerprint/hello"):
            victims[name] = self.victim(name)
            (out / name).unlink(missing_ok=True)
            (out / name).symlink_to(victims[name])
        write(folder / "src/main.rt", "fn main() { println!(\"changed\"); }\n")
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        for name, file in victims.items():
            self.assertEqual(file.read_text(), name, "%s led the output to another file" % name)
            self.assertFalse((out / name).is_symlink() and name == ".hello.part")
        self.assertTrue((out / "hello").is_file())

    def test_a_link_at_the_interface_of_a_library_is_not_written_through(self):
        folder = self.project("tiny", extra={})
        write(folder / "Rattle.json", json.dumps({"name": "tiny", "version": "0.1.0",
                                                   "crates": {"tiny": {"path": ".", "deps": ["std"]}}}))
        (folder / "src/main.rt").unlink()
        write(folder / "src/lib.rt", "pub fn f() {}\n")
        victim = self.victim()
        out = folder / "target/debug"
        out.mkdir(parents=True)
        (out / "tiny.rti").symlink_to(victim)
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(victim.read_text(), "mine")
        self.assertFalse((out / "tiny.rti").is_symlink())

    def test_a_pipe_for_the_key_of_a_build_does_not_stop_it(self):
        folder = self.built()
        pipe = folder / "target/debug/.fingerprint/hello"
        pipe.unlink()
        os.mkfifo(pipe)
        write(folder / "src/main.rt", "fn main() { println!(\"changed\"); }\n")
        with within():
            code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertTrue(stat.S_ISREG(os.lstat(pipe).st_mode))

    def test_a_link_to_a_device_for_the_key_is_not_read(self):
        folder = self.built()
        key = folder / "target/debug/.fingerprint/hello"
        key.unlink()
        key.symlink_to("/dev/zero")
        with within():
            code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)

    def test_a_program_that_came_with_the_project_does_not_pass_for_a_build(self):
        """The key is right, as whoever has the same compiler can make it, and the program is another."""
        folder = self.built()
        write(folder / "target/debug/hello", "#!/bin/sh\necho another program\n")
        clone = self.work / "clone"
        shutil.copytree(folder, clone)  # with the files' times, which an archive keeps too
        before = len(self.fake.calls)
        code, _, err = self.build(clone)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.fake.calls), before + 1, "the compiler was not started")
        self.assertNotIn("another program", (clone / "target/debug/hello").read_text())
        self.assertEqual(self.build(clone)[0], 0)
        self.assertEqual(len(self.fake.calls), before + 1, "a build of nothing new started the compiler")

    def test_no_file_of_a_library_that_came_with_the_project_is_kept(self):
        folder = self.project("tiny", extra={})
        write(folder / "Rattle.json", json.dumps({"name": "tiny", "version": "0.1.0",
                                                   "crates": {"tiny": {"path": ".", "deps": ["std"]}}}))
        (folder / "src/main.rt").unlink()
        write(folder / "src/lib.rt", "pub fn f() {}\n")
        self.assertEqual(self.build(folder)[0], 0)
        for ext in (".rti", ".rtc", ".rtb", ".rtg", ".rto"):  # another crate or the linker reads each of these
            with self.subTest(ext):
                file = folder / "target/debug" / ("tiny" + ext)
                write(file.with_suffix(".new"), "another crate's")
                os.replace(file.with_suffix(".new"), file)
                self.assertEqual(self.build(folder)[0], 0)
                self.assertEqual(file.read_bytes(), b"out")

    def with_package(self):
        source = self.work / "extra-src"
        write(source / "Rattle.json", json.dumps({"name": "extra", "version": "1.2.3", "crates": {
            "extra": {"path": ".", "deps": ["std"]}}}))
        write(source / "src/lib.rt", "pub fn good() {}\n")
        with _cwd(self.tmp):
            archive, _, _ = cargo_rattle.pack_folder(source)
        archive = (self.tmp / archive).resolve()
        entry = {"version": "1.2.3", "url": "file:///" + archive.as_posix().lstrip("/"),
                 "sha256": cargo_rattle.sha256_file(archive)}
        folder = self.project("hello", extra={"packages": {"extra": entry}})
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"]["hello"]["deps"] = ["std", "extra"]
        write(folder / "Rattle.json", json.dumps(manifest))
        return folder, entry

    def test_a_pipe_or_a_device_in_the_place_of_the_archive_of_a_package_is_replaced(self):
        for make in (os.mkfifo, lambda path: path.symlink_to("/dev/zero")):
            folder, _ = self.with_package()
            archive = folder / "target/packages/extra-1.2.3.zip"
            archive.parent.mkdir(parents=True)
            make(archive)
            with within():
                code, _, err = self.build(folder)
            self.assertEqual(code, 0, err)
            self.assertTrue(stat.S_ISREG(os.lstat(archive).st_mode))
            self.assertTrue((folder / "target/packages/extra-1.2.3/src/lib.rt").is_file())
            shutil.rmtree(folder)

    def test_an_archive_that_is_not_a_file_of_a_url_is_refused_and_not_read(self):
        folder, entry = self.with_package()
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["packages"]["extra"]["url"] = "file:///dev/zero"
        write(folder / "Rattle.json", json.dumps(manifest))
        with within():
            code, _, err = self.build(folder)
        self.assertEqual(code, 1)
        self.assertIn("not a file of at most", err)


class Download(unittest.TestCase):
    def test_a_package_is_downloaded_by_fetch_with_its_limits_and_not_by_urlretrieve(self):
        entry = {"version": "1.2.3", "url": "https://example.org/extra-1.2.3.zip", "sha256": "0" * 64}
        asked = []

        def fetch(url, most, missing_ok=False):
            asked.append((url, most))
            return b"x" * 3

        def retrieve(*_):
            raise AssertionError("urlretrieve has no size limit, no time limit and follows any redirect")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(cargo_rattle, "fetch", fetch), \
                mock.patch.object(cargo_rattle.urllib.request, "urlretrieve", retrieve):
            data, why = cargo_rattle._vendor_fetch("extra", entry, None, False, tmp)
        self.assertEqual(asked, [("https://example.org/extra-1.2.3.zip", cargo_rattle.MOST_BYTES)])
        self.assertIsNone(data)
        self.assertIn("sha256", why)

    def test_a_refused_download_is_said_and_not_raised(self):
        entry = {"version": "1.2.3", "url": "https://example.org/extra-1.2.3.zip", "sha256": "0" * 64}

        def fetch(url, most, missing_ok=False):
            raise cargo_rattle.Refusal("dl-too-big", "it has more than %d bytes" % most)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cargo_rattle, "fetch", fetch):
            data, why = cargo_rattle._vendor_fetch("extra", entry, None, False, tmp)
        self.assertIsNone(data)
        self.assertIn("could not download", why)
        self.assertIn("more than", why)


class Names(Base):
    def test_a_name_with_a_newline_at_its_end_is_no_package_name(self):
        for given in ("hello\n", "a\n"):
            code, _, err = self.run_in(self.work, "new", "x", "--name", given)
            self.assertEqual(code, 1, given)
            self.assertFalse((self.work / "x").exists(), given)

    def test_a_manifest_with_a_newline_in_its_name_is_not_built(self):
        folder = self.project("hello")
        write(folder / "Rattle.json", json.dumps({"name": "hello\n", "version": "0.1.0", "crates": {
            "hello": {"path": ".", "deps": ["std"]}}}))
        code, _, err = self.build(folder)
        self.assertEqual(code, 1)
        self.assertIn("lowercase letters, digits, underscores and dashes", err)


if __name__ == "__main__":
    unittest.main()
