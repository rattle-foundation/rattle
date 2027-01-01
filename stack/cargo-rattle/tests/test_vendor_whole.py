# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""`vendor` replaces a package whole: wherever a run stops, the old package or the new one is on the disk, and the next
run puts it in its place. A folder that is not as `vendor` wrote it is kept beside the new one.

The stops are at each line of what replaces the package, not after some time.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import errno
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from test_cargo_rattle import SCRIPT, _cwd, cargo_rattle, run_cargo_rattle
from test_vendor import make_archive

NAMES = (".tiny.vendor-new", ".tiny.vendor-old")


class Whole(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.vendor = self.prog / "vendor"
        self.archives = {version: make_archive(self.dir, "tiny", version, {
            "src/lib.rt": "// %s\n" % version, "src/a/b.rt": "// b\n", "+": "before the mark by its name",
            "src/.cargo-checksum.json": "of the package"}) for version in ("0.1.0", "0.2.0")}
        self.version("0.2.0")
        self.run_vendor()
        self.new = self.files()
        self.assertIn("src/.cargo-checksum.json", self.new)  # only the one at the top is of `vendor`
        self.version("0.1.0")
        self.run_vendor()
        self.old = self.files()
        self.assertNotEqual(self.old, self.new)
        self.version("0.2.0")

    def version(self, version, **more):
        self.archive, digest = self.archives[version]
        self.manifest({"tiny": {"version": version, "url": self.archive.as_uri(), "sha256": digest}, **more})

    def manifest(self, packages):
        (self.prog / "Rattle.json").write_text(json.dumps({"packages": packages}))

    def run_vendor(self, *more, status=0):
        with _cwd(self.prog):
            code, _, err = run_cargo_rattle("vendor", *more)
        self.assertEqual(code, status, err)
        return err

    def files(self, name="tiny"):
        folder = self.vendor / name
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def beside(self):
        return sorted(p.name for p in self.vendor.iterdir() if p.name != "tiny")

    def again(self):
        """A folder with the old package, and the manifest for the new one."""
        shutil.rmtree(self.vendor)
        self.version("0.1.0")
        self.run_vendor()
        self.version("0.2.0")

    def stopped(self, at, killed=False):
        """Runs `vendor` up to line number AT of what checks and replaces a package.
        If the run is KILLED, nothing puts the package back after that line. Without AT: where each line is first and last."""
        seen, settle = [], getattr(cargo_rattle, "_vendor_settle", None)

        def step(frame, event, _):
            name = frame.f_code.co_name
            if name in ("_vendor_fetch", "_vendor_unpack", "_vendor_alone") or not name.startswith("_vendor_"):
                return None
            if event == "line":
                seen.append(frame.f_lineno)
                if len(seen) == at:
                    if killed:
                        cargo_rattle._vendor_settle = lambda dest: None
                    raise KeyboardInterrupt
            return step
        before = sys.gettrace()
        sys.settrace(step)
        try:
            with _cwd(self.prog):
                run_cargo_rattle("vendor")
        finally:
            sys.settrace(before)
            cargo_rattle._vendor_settle = settle
        return sorted({seen.index(line) + 1 for line in seen} | {len(seen) - seen[::-1].index(line) for line in seen})

    def test_a_run_that_is_stopped_at_any_line_leaves_the_old_package_or_the_new_one(self):
        steps, missing = self.stopped(None), 0
        self.assertGreater(len(steps), 40)
        self.assertEqual(self.files(), self.new)
        for killed in (False, True):
            for at in steps:
                self.again()
                self.stopped(at, killed)
                if killed:  # then the next run brings it back, also without the archive
                    missing += not (self.vendor / "tiny").exists()
                    away = self.archive.rename(self.dir / "away.zip")
                    self.run_vendor(status=1)
                    away.rename(self.archive)
                self.assertIn(self.files(), (self.old, self.new), at)
                self.run_vendor()
                self.assertEqual((self.files(), self.beside()), (self.new, []), at)
        self.assertGreater(missing, 0)  # it did stop between the two moves

    def test_a_package_that_is_beside_its_place_comes_back_when_the_manifest_has_its_path_again(self):
        (self.vendor / "tiny").rename(self.vendor / NAMES[1])  # a run that was killed between the two moves
        self.manifest({"tiny": {"version": "0.1.0", "path": "vendor/tiny"}})  # as git gives the manifest back
        self.assertNotIn("removed", self.run_vendor())
        self.assertEqual((self.files(), self.beside()), (self.old, []))

    def test_what_vendor_has_nothing_to_do_with_stays(self):
        (self.vendor / "mine").mkdir()
        (self.vendor / "mine/note").write_text("mine")
        (self.vendor / "note").write_text("mine")
        (self.vendor / ".vscode").mkdir()  # empty, as a package that `vendor` has just begun
        self.version("0.2.0", other={"version": "0.1.0", "path": "../other"})  # one that is not checked out
        self.assertNotIn("waiting for another", self.run_vendor())
        self.assertEqual((self.files(), self.beside()), (self.new, [".vscode", "mine", "note"]))
        self.assertEqual(self.files("mine"), {"note": b"mine"})

    def test_a_signal_between_the_two_moves_counts_after_them(self):
        rename = os.rename
        for number in (signal.SIGINT, signal.SIGTERM):
            self.again()
            there = []

            def stop(*_):
                there.append((self.vendor / "tiny").exists())
                raise KeyboardInterrupt

            def move(source, dest):
                rename(source, dest)
                if Path(dest).name == NAMES[1]:
                    signal.raise_signal(number)
            before = signal.signal(number, stop)
            try:
                with mock.patch.object(os, "rename", move):
                    self.run_vendor(status=130)
            finally:
                signal.signal(number, before)
            self.assertEqual(there, [True])
            self.assertEqual((self.files(), self.beside()), (self.new, []))

    def test_a_junction_to_a_package_is_not_emptied(self):
        # a folder stands for the junction: `is_link` alone knows one, `Path.is_symlink` does not
        shutil.copytree(self.vendor / "tiny", self.vendor / "joined")
        is_link = cargo_rattle.is_link
        with mock.patch.object(cargo_rattle, "is_link", lambda path: Path(path).name == "joined" or is_link(path)):
            self.run_vendor()
        self.assertEqual(self.files("joined"), self.old)

    def test_a_junction_in_a_package_is_not_entered(self):
        away = self.vendor / "tiny/joined"  # as above
        away.mkdir()
        (away / "far").write_text("far")
        is_link = cargo_rattle.is_link
        with mock.patch.object(cargo_rattle, "is_link", lambda path: Path(path).name in ("joined", "far") or is_link(path)):
            self.assertIsNone(cargo_rattle._plain_sum(away / "far"))  # nor is a file that leads elsewhere read
            self.assertEqual([rel for rel, _ in cargo_rattle._files_below(self.vendor / "tiny") if "joined" in rel], ["joined"])
            self.assertIn("because joined in it", self.run_vendor())
        self.assertEqual((self.vendor / ".tiny.vendor-kept-1/joined/far").read_text(), "far")

    def test_what_is_beside_a_package_that_nobody_names_goes(self):
        (self.vendor / ".gone.vendor-new").mkdir()
        shutil.copytree(self.vendor / "tiny", self.vendor / ".first.vendor-new")  # nothing was at its place yet
        shutil.copytree(self.vendor / "tiny", self.vendor / ".gone.vendor-old")
        self.run_vendor()
        self.assertEqual((self.files(), self.beside()), (self.new, []))

    def test_a_copy_that_fails_leaves_the_old_package(self):
        copyfile = shutil.copyfile
        for after in range(4):
            done = []

            def copy(source, dest, **how):
                if len(done) == after:
                    raise PermissionError(errno.EACCES, "Permission denied", str(dest))
                done.append(copyfile(source, dest, **how))
                return dest
            with mock.patch.object(shutil, "copyfile", copy):
                self.run_vendor(status=1)
            self.assertEqual((self.files(), self.beside()), (self.old, []), after)

    def test_a_package_that_the_system_refuses_to_move_stays(self):
        rename = os.rename

        def refuse(source, dest):
            if Path(source).name == "tiny":
                raise PermissionError(errno.EACCES, "Permission denied", str(source), None, str(dest))
            rename(source, dest)
        with mock.patch.object(os, "rename", refuse):
            self.run_vendor(status=1)
        self.assertEqual((self.files(), self.beside()), (self.old, []))

    @unittest.skipIf(os.name == "nt", "Windows opens no folder, so it has no such lock")
    def test_a_second_run_in_the_same_folder_waits_for_the_first(self):
        copy, unpack, others = shutil.copyfile, cargo_rattle._vendor_unpack, []

        def second_begins(*given):
            if not others:
                others.append(subprocess.Popen([sys.executable, str(SCRIPT), "vendor"], cwd=self.prog, text=True,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
                limit = threading.Timer(60, others[0].kill)  # so that one which says nothing ends the line below
                limit.start()
                self.addCleanup(limit.cancel)
                self.assertEqual(others[0].stderr.readline(),
                                 "cargo rattle: waiting for another `cargo rattle vendor` in %s\n" % self.vendor)
            return copy(*given)
        for there in (True, False):  # before a first run has the folder there is nothing to lock: then it is locked when it is made
            with self.subTest(there=there), mock.patch.object(shutil, "copyfile", second_begins):
                if not there:
                    shutil.rmtree(self.vendor)
                self.run_vendor()
                _, err = others[0].communicate(timeout=60)
                self.assertEqual(others.pop().returncode, 0, err)
                self.assertEqual((self.files(), self.beside()), (self.new, []))
        shutil.rmtree(self.vendor)

        def second_ends(*given):
            with mock.patch.object(cargo_rattle, "_vendor_unpack", unpack):
                self.run_vendor()
            return unpack(*given)
        with mock.patch.object(cargo_rattle, "_vendor_unpack", second_ends):
            self.run_vendor()  # the other one began later and has ended
        self.assertEqual((self.files(), self.beside()), (self.new, []))

    def test_pack_leaves_out_what_vendor_set_aside_and_no_file_of_that_name(self):
        (self.prog / "src").mkdir(exist_ok=True)
        (self.prog / "src/lib.rt").write_text("")
        (self.prog / "src/.a.vendor-old").write_text("mine")
        (self.prog / "src/.b.vendor-kept-1").mkdir()
        (self.prog / "src/.b.vendor-kept-1/c.rt").write_text("")
        if os.name == "posix":  # one that may not be read stops nothing
            (self.prog / "src/.b.vendor-kept-1").chmod(0)
            self.addCleanup((self.prog / "src/.b.vendor-kept-1").chmod, 0o700)
        manifest = json.loads((self.prog / "Rattle.json").read_text())
        (self.prog / "Rattle.json").write_text(json.dumps({"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}, **manifest}))
        with _cwd(self.prog):
            code, _, err = run_cargo_rattle("pack")
        self.assertEqual(code, 0, err)
        with zipfile.ZipFile(self.prog / "prog-0.1.0.zip") as archive:
            names = archive.namelist()
        self.assertIn("prog-0.1.0/src/.a.vendor-old", names)
        self.assertFalse([name for name in names if "kept-1" in name])

    @unittest.skipIf(os.name == "nt", "a link needs a right there")
    def test_pack_says_so_of_a_link_of_that_name(self):  # `vendor` makes none
        (self.prog / "src").mkdir(exist_ok=True)
        (self.prog / "src/lib.rt").write_text("")
        outside = self.prog.parent / "outside"
        outside.mkdir()
        (self.prog / "src/.a.vendor-old").symlink_to(outside, target_is_directory=True)
        manifest = json.loads((self.prog / "Rattle.json").read_text())
        (self.prog / "Rattle.json").write_text(json.dumps({"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}, **manifest}))
        with _cwd(self.prog):
            code, _, err = run_cargo_rattle("pack")
        self.assertEqual(code, 1, err)
        self.assertIn("src/.a.vendor-old is a link that leads out of the package", err)

    @unittest.skipIf(os.name == "nt", "a link needs a right there")
    def test_pack_follows_a_link_of_that_name_but_none_to_such_a_folder(self):
        kept = self.prog / "lib" / self.kept()
        (kept / "src").mkdir(parents=True)
        (kept / "src/mine.rt").write_text("mine")
        (self.prog / "lib/real").mkdir()
        (self.prog / "lib/real/a.rt").write_text("")
        (self.prog / "lib/.b.vendor-old").write_text("a file")
        (self.prog / "Rattle.json").write_text('{"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}}')
        for link, to in ((".c.vendor-old", "real"), ("to-file", ".b.vendor-old"), ("whole", kept.name), ("below", kept.name + "/src"),
                         ("one.rt", kept.name + "/src/mine.rt")):
            (self.prog / "lib" / link).symlink_to(to)
        own = self.dir / ".prog.vendor-old"  # the name of a folder above the package says nothing
        self.prog.rename(own)
        err = io.StringIO()
        with _cwd(self.dir), contextlib.redirect_stderr(err):
            archive = cargo_rattle.pack_folder(own)[0].resolve()
        with zipfile.ZipFile(archive) as z:
            self.assertEqual({name.split("/", 2)[2] for name in z.namelist() if "/lib/" in name},
                             {"real/a.rt", ".c.vendor-old/a.rt", ".b.vendor-old", "to-file"})
        said = err.getvalue().splitlines()
        self.assertEqual(sorted(said[:-1]), ['cargo rattle: note: "%s" leads into a copy that is `cargo rattle vendor`\'s own, and nothing '
                                             "in there goes into the archive" % (own / "lib" / link) for link in ("below", "one.rt", "whole")])
        self.assertTrue(said[-1].endswith(' its own copies: "lib/%s"' % kept.name), said)

    def test_a_folder_that_another_run_makes_meanwhile_is_left_to_it(self):  # as on Windows, which has no lock
        mine, same = self.vendor / NAMES[0], cargo_rattle._same_files

        def meanwhile(stage, dest):
            mine.mkdir()
            (mine / "half").write_text("half")
            return same(stage, dest)
        with mock.patch.object(cargo_rattle, "_same_files", meanwhile):
            self.assertIn("another `cargo rattle vendor` writes to %s. Run" % self.vendor, self.run_vendor(status=1))
        self.assertEqual((self.files(), self.files(NAMES[0])), (self.old, {"half": b"half"}))

    def test_a_folder_that_another_run_makes_before_the_lock_is_not_tidied_up(self):
        away = self.dir / "away"
        self.vendor.rename(away)
        alone = cargo_rattle._vendor_alone

        def other_first(out, held):
            locked = alone(out, held)
            if not out.exists():  # the other run is in the middle of its copy
                shutil.copytree(away / "tiny", out / NAMES[0])
            return locked
        with mock.patch.object(cargo_rattle, "_vendor_alone", other_first):
            self.assertIn("another `cargo rattle vendor` writes to", self.run_vendor(status=1))
        self.assertEqual(self.files(NAMES[0]), self.old)

    def test_the_program_in_a_folder_with_a_name_of_vendor_is_not_removed(self):
        for name in (*NAMES, ".tiny.vendor-kept-1"):
            for inner in ("", "inner"):
                with self.subTest(name=name, inner=inner):
                    here = self.vendor / name / inner
                    shutil.copytree(self.vendor / "tiny", here)
                    (self.vendor / name / cargo_rattle.CHECKSUM_FILE).write_bytes(self.old[cargo_rattle.CHECKSUM_FILE])
                    before = self.files(name)
                    with _cwd(here):
                        code, _, err = run_cargo_rattle("vendor", str(self.vendor), "--no-delete")
                    self.assertEqual((code, "for its own copies" in err), (1, True), err)
                    self.assertEqual(self.files(name), before)
                    shutil.rmtree(self.vendor / name)

    def test_the_mark_of_vendor_goes_last_and_a_stopped_removal_goes_on(self):
        unlink, gone = os.unlink, []

        def stop(path, **how):
            if len(gone) == 1:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            unlink(path, **how)
            gone.append(Path(path).name)
        self.manifest({})
        with mock.patch.object(os, "unlink", stop):
            self.run_vendor(status=1)
        gone.clear()
        with mock.patch.object(os, "unlink", lambda path, **how: (unlink(path, **how), gone.append(Path(path).name))):
            self.run_vendor()
        self.assertEqual(gone[-1], cargo_rattle.CHECKSUM_FILE)
        self.assertEqual(list(self.vendor.iterdir()), [])

    def test_a_file_that_goes_with_another_one_is_no_error(self):
        # on an exFAT disk of a Mac `._NAME` holds the tags of NAME, and goes with it
        unlink = os.unlink
        for packages in (None, {}):
            self.again()
            for name in ("Rattle.json", "+", "src/lib.rt", "src/a/b.rt", "src/.cargo-checksum.json"):
                path = self.vendor / "tiny" / name
                path.with_name("._" + path.name).write_text("tag")
            if packages is not None:
                self.manifest(packages)
            gone = []

            def both(path, *, dir_fd=None):
                unlink(path, dir_fd=dir_fd)
                folder, name = os.path.split(path)
                with contextlib.suppress(FileNotFoundError):  # whichever of the two goes first
                    os.remove(os.path.join(folder, name[2:] if name.startswith("._") else "._" + name), dir_fd=dir_fd)
                    gone.append(name)
            with self.subTest(packages=packages), mock.patch.object(os, "unlink", both):
                self.run_vendor()
                self.assertEqual(len(gone), 5)
                self.assertEqual((self.files(), self.beside()), (self.new if packages is None else {}, []))

    def test_a_refusal_below_an_old_package_is_said(self):
        unlink, asked = os.unlink, []

        def refuse(path, **how):
            asked.append(os.path.basename(path))
            if asked.count("b.rt") == 1 and asked[-1] == "b.rt":  # the one of the old package, and not that of the archive
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            unlink(path, **how)
        with mock.patch.object(os, "unlink", refuse):
            said = self.run_vendor(status=1)
        self.assertRegex(said, r"cannot \w+ [^\n]*(src/a|b\.rt): permission denied")  # which of them depends on Python
        self.assertEqual((self.files(), self.beside()), (self.new, [NAMES[0]]))
        self.run_vendor()
        self.assertEqual((self.files(), self.beside()), (self.new, []))

    def test_an_old_package_stays_while_something_else_is_at_its_place(self):
        tiny, old = self.vendor / "tiny", self.vendor / NAMES[1]
        path = {"tiny": {"version": "0.1.0", "path": "../tiny"}}
        for kind in ("link", "file", "folder"):
            if kind == "link" and os.name == "nt":
                continue  # making one needs a privilege
            self.again()
            tiny.rename(old)  # a run that was killed between the two moves
            {"link": lambda: tiny.symlink_to("nowhere"), "file": lambda: tiny.write_text("mine"), "folder": tiny.mkdir}[kind]()
            for packages in ({}, path):
                with self.subTest(kind=kind, packages=packages):
                    self.manifest(packages)
                    self.run_vendor()
                    self.assertEqual(self.files(NAMES[1]), self.old)
                    self.assertTrue(os.path.lexists(tiny))
            self.version("0.2.0")
            self.assertIn("tiny exists and was not written by", self.run_vendor(status=1))
            tiny.rmdir() if kind == "folder" else tiny.unlink()
            self.archive.rename(self.dir / "away.zip")
            self.run_vendor(status=1)
            self.assertEqual((self.files(), self.beside()), (self.old, []))
            (self.dir / "away.zip").rename(self.archive)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes")
    def test_a_named_pipe_in_place_of_the_folder_is_not_waited_for(self):
        shutil.rmtree(self.vendor)
        os.mkfifo(self.vendor)
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), "vendor"], cwd=self.prog, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, "is not a folder" in done.stderr), (1, True), done.stderr)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_a_link_at_the_two_names_is_not_followed(self):
        away = self.dir / "away"
        shutil.copytree(self.vendor / "tiny", away)
        for name in NAMES:
            (self.vendor / name).symlink_to(away, target_is_directory=True)
            self.assertIn("was not written by", self.run_vendor(status=1))
            self.assertTrue((away / "Rattle.json").is_file())
            (self.vendor / name).unlink()
        shutil.copytree(self.vendor / "tiny", self.vendor / NAMES[0])
        (self.vendor / NAMES[0] / "link").symlink_to(away, target_is_directory=True)
        self.run_vendor()  # the link goes, and not what is there
        self.assertEqual((self.files(), self.beside(), (away / "Rattle.json").is_file()), (self.new, [], True))

    def test_a_marker_that_is_a_folder_is_not_ours(self):
        mark = self.vendor / "tiny" / cargo_rattle.CHECKSUM_FILE
        mark.unlink()
        mark.mkdir()
        self.assertIn("was not written by", self.run_vendor(status=1))
        self.manifest({})
        self.assertNotIn("tiny", self.run_vendor())
        self.assertTrue(mark.is_dir())

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a folder that this user can't read")
    def test_a_package_folder_without_rights_is_named(self):
        (self.vendor / "tiny").chmod(0)
        self.addCleanup((self.vendor / "tiny").chmod, 0o700)
        self.assertIn("vendor/tiny exists and was not written by `cargo rattle vendor`, or can't be read", self.run_vendor(status=1))

    @contextlib.contextmanager
    def never_asked(self, away):
        """Nothing asks what is at AWAY, which a link leads to."""
        ask, asked = os.stat, []

        def stat(path, *how, follow_symlinks=True, **more):
            if follow_symlinks and not isinstance(path, int) and away in (Path(os.path.realpath(path)), *Path(os.path.realpath(path)).parents):
                asked.append(path)
            return ask(path, *how, follow_symlinks=follow_symlinks, **more)
        with mock.patch.object(os, "stat", stat):
            yield
        self.assertEqual(asked, [])

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_a_marker_that_is_a_link_is_not_ours(self):
        away = self.dir / "away"
        shutil.copytree(self.vendor / "tiny", away)
        before = {p: p.read_bytes() for p in away.rglob("*") if p.is_file()}
        for name, status in (("tiny", 1), (NAMES[0], 1), (NAMES[1], 1), (".gone.vendor-new", 0), (".gone.vendor-old", 0), ("gone", 0)):
            with self.subTest(name=name):
                self.again()
                if name != "tiny":
                    shutil.copytree(self.vendor / "tiny", self.vendor / name)
                mark = self.vendor / name / cargo_rattle.CHECKSUM_FILE
                mark.unlink()
                mark.symlink_to(away / cargo_rattle.CHECKSUM_FILE)
                there = self.files(name)
                with self.never_asked(away):
                    said = self.run_vendor(status=status)
                self.assertEqual("%s exists and was not written by" % (self.vendor / name) in said, bool(status), said)
                self.assertEqual((self.files(name), mark.is_symlink()), (there, True))
                self.assertEqual(self.files(), self.new if not status else there if name == "tiny" else self.old)
        self.assertEqual({p: p.read_bytes() for p in away.rglob("*") if p.is_file()}, before)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_what_a_link_leads_to_is_never_asked(self):
        away = self.dir / "away"
        away.mkdir()
        shutil.copytree(self.vendor / "tiny", self.vendor / NAMES[0])
        (self.vendor / NAMES[0] / "link").symlink_to(away)
        with self.never_asked(away):
            cargo_rattle._vendor_drop(self.vendor / NAMES[0])
        (self.vendor / "tiny/link").symlink_to(away)
        scandir = os.scandir

        # a name and no more: what an entry says of itself is of what it leads to
        with self.never_asked(away), mock.patch.object(os, "scandir", lambda path: [entry.path for entry in scandir(path)]):
            self.assertIn("link", dict(cargo_rattle._files_below(self.vendor / "tiny")))

    def test_a_name_of_dots_is_no_package(self):
        for name in (".", "..", "..."):
            with self.subTest(name=name):
                self.again()
                mine = [self.vendor / (".%s.vendor-new" % name), self.prog / ".vendor.vendor-new", self.prog / ".vendor.vendor-old", self.dir / ".prog.vendor-new"]
                for folder in mine:
                    folder.mkdir()
                    (folder / cargo_rattle.CHECKSUM_FILE).write_text("{}")
                for folder in (self.vendor, self.prog):
                    (folder / cargo_rattle.CHECKSUM_FILE).write_text("{}")
                self.run_vendor()
                self.assertEqual([folder.name for folder in mine if not (folder / cargo_rattle.CHECKSUM_FILE).is_file()], [])
                self.assertEqual(self.files(), self.new)
                for folder in mine:
                    shutil.rmtree(folder)

    def test_a_package_that_cannot_be_put_back_is_named_and_the_next_run_does_it(self):
        rename = os.rename

        def refuse(source, dest):
            if Path(dest).name == "tiny":
                raise PermissionError(errno.EACCES, "Permission denied", str(dest))
            rename(source, dest)
        with mock.patch.object(os, "rename", refuse):
            said = self.run_vendor(status=1)
        self.assertIn("cannot rename %s to %s: permission denied" % (self.vendor / NAMES[1], self.vendor / "tiny"), said)
        self.assertEqual(self.files(NAMES[1]), self.old)
        self.archive.unlink()
        self.run_vendor(status=1)
        self.assertEqual((self.files(), self.beside()), (self.old, []))

    def test_what_vendor_did_not_write_at_the_two_names_is_refused(self):
        for name in NAMES:
            mine = self.vendor / name
            mine.mkdir()
            (mine / "note").write_text("mine")
            self.assertIn("%s exists and was not written by" % mine, self.run_vendor(status=1))
            self.manifest({})
            self.run_vendor("--no-delete")
            self.assertEqual((mine / "note").read_text(), "mine")
            shutil.rmtree(mine)
            self.version("0.2.0")
            mine.write_text("mine")  # nor a file
            self.assertIn("%s exists and was not written by" % mine, self.run_vendor(status=1))
            self.assertEqual(mine.read_text(), "mine")
            mine.unlink()
        self.assertEqual(self.files(), self.old)
        shutil.rmtree(self.vendor / "tiny")
        (self.vendor / "tiny").mkdir()  # an empty folder is one of `vendor` only at the two names
        self.assertIn("was not written by", self.run_vendor(status=1))

    # What is not as `vendor` wrote it is kept.

    def kept(self, number=1):
        return ".tiny.vendor-kept-%d" % number

    def check_kept(self, file, text):
        """A new version, and no entry: FILE with TEXT, put into the package, is in the folder beside it, with the rest."""
        for packages, after in ((None, self.new), ({}, {})):
            with self.subTest(file=file, text=text[:20], packages=packages):
                self.again()
                path = self.vendor / "tiny" / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text)
                if packages is not None:
                    self.manifest(packages)
                said = self.run_vendor()
                self.assertIn("the old folder of tiny is now %s, because %s in it was changed or added, or can't be read. "
                              "Take what is yours out of it, then remove it\n" % (self.vendor / self.kept(), file), said)
                self.assertEqual("set aside tiny (no entry names it)" in said, packages is not None)
                self.assertNotIn("removed", said)
                self.assertNotIn("old folder", self.run_vendor())  # a run that changes nothing keeps nothing
                self.assertEqual((self.files(), self.beside()), (after, [self.kept()]))
                self.assertEqual(self.files(self.kept()), {**self.old, file: text})

    def test_a_file_that_was_changed_or_added_is_kept(self):
        self.check_kept("src/lib.rt", b"// my edit\n")
        self.check_kept("src/a_lib.rt", b"// mine\n")  # `lib.rt` is there too, but this is no `._lib.rt`

    def test_what_a_build_or_git_left_is_kept_with_a_new_version(self):
        self.check_kept("target/inner/Rattle.json", b"{}")
        self.check_kept(".git/config", b"[core]")
        self.check_kept("desktop.ini/mine", b"mine")

    def test_a_checksum_file_that_was_changed_keeps_the_folder(self):
        mark = self.old[cargo_rattle.CHECKSUM_FILE]
        by_hand = json.dumps(json.loads(mark), indent=2).encode()  # the same sums in another form
        for text in (by_hand, mark + b"\n ", mark + b"\n" * (32 << 20), b'{"files": {}}', b'{"files":{"a":"b"},"package":"","path":"//host/x"}', b"{", b"[]", b"\xff", b"[" * 1000000,
                     b'{"files":{},"package":""}', b'{"files":{"a":"b"}}', b'{"files":null,"package":""}'):
            self.check_kept(cargo_rattle.CHECKSUM_FILE, text)

    def test_an_edit_is_kept_and_the_same_version_put_back(self):
        self.version("0.1.0")
        for number in (1, 2):  # the next free number, and the first copy stays as it is
            (self.vendor / "tiny/src/lib.rt").write_text("edit %d" % number)
            self.assertIn(self.kept(number), self.run_vendor())
            self.assertEqual(self.files(), self.old)
            self.assertNotIn("old folder", self.run_vendor())
        self.assertEqual(self.beside(), [self.kept(1), self.kept(2)])
        self.assertEqual([self.files(self.kept(n))["src/lib.rt"] for n in (1, 2)], [b"edit 1", b"edit 2"])

    def test_a_missing_file_a_system_file_and_other_line_ends_keep_nothing(self):
        for packages in (None, {}):
            for change in ("missing", "system", "crlf", "last line end"):
                with self.subTest(packages=packages, change=change):
                    self.again()
                    tiny = self.vendor / "tiny"
                    if change == "missing":
                        (tiny / "src/lib.rt").unlink()
                    elif change == "system":
                        for name in (".DS_Store", "Thumbs.db", "Desktop.ini", "src/._lib.rt"):
                            (tiny / name).write_text("system")
                    elif change == "last line end":  # as a hook of Git puts it into each file that has none
                        with open(tiny / cargo_rattle.CHECKSUM_FILE, "ab") as mark:
                            mark.write(b"\n")
                    else:
                        (tiny / "src/lib.rt").write_bytes(b"// 0.1.0\r\n")
                    if packages is not None:
                        self.manifest(packages)
                    self.run_vendor()
                    self.assertEqual((self.files(), self.beside()), (self.new if packages is None else {}, []))
        self.check_kept("src/._gone.rt", b"no tags of a file that is there")
        self.again()
        read = cargo_rattle.read_regular
        with mock.patch.object(cargo_rattle, "read_regular", lambda path, most: read(path, most) if path.name == cargo_rattle.CHECKSUM_FILE else None):
            # a file of the package of any size that is as it was
            self.assertIsNone(cargo_rattle._vendor_changed(self.vendor / "tiny"))

    def test_a_target_of_a_build_leaves_the_same_version_as_it_is(self):
        self.version("0.1.0")
        built = self.vendor / "tiny/target/packages/a"
        built.parent.mkdir(parents=True)
        built.write_text("built")
        self.assertIn("unchanged tiny", self.run_vendor())
        self.assertEqual((built.read_text(), self.beside()), ("built", []))
        (self.vendor / "tiny/targets").write_text("mine")  # only that folder
        self.assertIn("because targets in it", self.run_vendor())

    def test_a_package_with_names_that_a_build_and_the_system_use(self):
        archive, digest = make_archive(self.dir, "tiny", "0.3.0", {"src/lib.rt": "// a\r\n", "target/a.rt": "a", "desktop.ini": "of the package"})
        entry = {"tiny": {"version": "0.3.0", "url": archive.as_uri(), "sha256": digest}}
        self.manifest(entry)
        self.run_vendor()
        self.assertIn("unchanged tiny", self.run_vendor())
        (self.vendor / "tiny/src/lib.rt").write_bytes(b"// a\n")  # as Git writes it on Linux
        self.version("0.2.0")
        self.run_vendor()
        self.assertEqual((self.files(), self.beside()), (self.new, []))
        for file in ("target/a.rt", "desktop.ini"):
            self.manifest(entry)
            self.run_vendor()
            (self.vendor / "tiny" / file).write_text("mine")
            self.assertIn("because %s in it" % file, self.run_vendor())  # the same version is put back
            self.version("0.2.0")
            self.run_vendor()
        self.assertEqual([(self.vendor / self.kept(n) / file).read_text() for n, file in ((1, "target/a.rt"), (2, "desktop.ini"))], ["mine", "mine"])

    def test_a_package_that_a_killed_run_left_beside_its_place_is_asked_too(self):
        for there in (True, False):  # the new package was in its place, or not yet
            self.again()
            tiny = self.vendor / "tiny"
            (tiny / "src/mine.rt").write_text("mine")
            tiny.rename(self.vendor / NAMES[1])
            if there:
                shutil.copytree(self.vendor / NAMES[1], tiny)
            self.assertIn(self.kept(), self.run_vendor())
            self.assertEqual(self.files(self.kept()), {**self.old, "src/mine.rt": b"mine"})
            self.assertEqual(self.files(), self.new)

    def test_ctrl_c_at_any_line_keeps_the_file_of_a_person(self):
        def mine():
            return [p for p in self.vendor.rglob("mine.rt") if p.read_text() == "mine"]
        def begin(packages):
            self.again()
            (self.vendor / "tiny/src/mine.rt").write_text("mine")
            if packages is not None:
                self.manifest(packages)
        for packages in (None, {}):
            begin(packages)
            steps = self.stopped(None)
            self.assertGreater(len(steps), 40)
            for killed in (False, True):
                for at in steps:
                    begin(packages)
                    self.stopped(at, killed)
                    self.assertEqual(len(mine()), 1, at)
                    self.run_vendor()
                    self.assertEqual(len(mine()), 1, at)
                    self.assertEqual((self.files(), self.beside()), (self.new if packages is None else {}, [self.kept()]), at)

    def test_a_removal_that_is_stopped_never_leaves_half_a_package_for_an_entry(self):
        for killed in (False, True):
            self.again()
            self.manifest({})
            steps = self.stopped(None)
            self.assertGreater(len(steps), 40)
            for at in steps:
                self.again()
                self.manifest({})
                self.stopped(at, killed)
                self.manifest({"tiny": {"version": "0.1.0", "path": "vendor/tiny"}})  # as git gives the manifest back
                self.run_vendor()
                self.assertIn(self.files(), (self.old, {}), at)
                self.assertEqual(self.beside(), [], at)

    def test_a_folder_that_cannot_be_listed_is_an_error_and_not_left_out(self):
        scandir, same = os.scandir, cargo_rattle._same_files

        def failing(end):
            def scan(path="."):
                if not isinstance(path, int) and Path(path).as_posix().endswith(end):
                    raise OSError(errno.EIO, "Input/output error", str(path))
                return scandir(path)
            return mock.patch.object(os, "scandir", scan)
        with failing("stage/tiny/src"):  # when the sums are written
            with self.assertRaises(OSError):
                self.run_vendor()
        self.assertEqual((self.files(), self.beside()), (self.old, []))

        def then(stage, dest):  # when the two were compared, and the copy begins
            found = same(stage, dest)
            patch.start()
            return found
        patch = failing("stage/tiny/src")
        try:
            with mock.patch.object(cargo_rattle, "_same_files", then):
                self.run_vendor()
        finally:
            patch.stop()
        self.assertEqual((self.files(), self.beside()), (self.new, []))
        self.again()
        with failing("vendor/tiny/src"), failing(".vendor-old/src"):  # in the old package it could be of the person
            self.assertIn("because src in it", self.run_vendor())
        self.assertEqual((self.files(), self.beside()), (self.new, [self.kept()]))
        self.assertEqual(self.files(self.kept()), self.old)
        with mock.patch.object(cargo_rattle, "sha256_file", side_effect=OSError(errno.EIO, "Input/output error")):  # it names no file
            self.assertIn(cargo_rattle._vendor_changed(self.vendor / "tiny"), self.new)

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a folder that this user can't read")
    def test_a_folder_without_rights_is_kept(self):
        for packages in (None, {}):
            self.again()
            if packages is not None:
                self.manifest(packages)
            (self.vendor / "tiny/src").chmod(0)
            try:
                self.assertIn("because src in it", self.run_vendor())
            finally:
                for path in self.vendor.glob("**/src"):
                    path.chmod(0o700)
            self.assertEqual(self.files(self.kept()), self.old)
            self.assertEqual(self.files(), self.new if packages is None else {})

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_a_link_in_an_old_package_is_kept_and_not_followed(self):
        away = self.dir / "away"
        shutil.copytree(self.vendor / "tiny", away)
        for name, to in (("src/lib.rt", away / "src/lib.rt"), ("mine", away), ("gone", "nowhere"), (".DS_Store", away)):
            self.again()
            link = self.vendor / "tiny" / name
            link.unlink(missing_ok=True)
            link.symlink_to(to)
            self.assertIn("because %s in it" % name, self.run_vendor())
            self.assertEqual((self.files(), self.beside()), (self.new, [self.kept()]))
            self.assertTrue((self.vendor / self.kept() / name).is_symlink())
        self.assertTrue((away / "Rattle.json").is_file())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes")
    def test_a_named_pipe_in_an_old_package_is_not_waited_for(self):
        for name in ("src/lib.rt", "pipe"):
            self.again()
            path = self.vendor / "tiny" / name
            path.unlink(missing_ok=True)
            os.mkfifo(path)
            done = subprocess.run([sys.executable, "-B", str(SCRIPT), "vendor"], cwd=self.prog, capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, "because %s in it" % name in done.stderr), (0, True), done.stderr)

    @unittest.skipIf(os.name == "nt", "Windows has no such names")
    def test_a_name_with_a_line_end_starts_no_line_of_its_own(self):
        (self.vendor / "tiny/a\ncargo rattle: b\x1b").write_text("mine")
        self.assertIn("because a\ufffdcargo rattle: b\ufffd in it", self.run_vendor())

    def test_a_kept_folder_is_not_packed(self):
        (self.prog / "Rattle.json").write_text('{"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}}')
        for name in (self.kept(), *NAMES, "tiny.vendor-kept-1", ".tiny.vendor-kept-x"):
            (self.vendor / name / "src").mkdir(parents=True)
            (self.vendor / name / "src/lib.rt").write_text("mine")
        closed = self.vendor / self.kept() / "src"
        closed.chmod(0)  # it can be kept since it can't be read
        self.addCleanup(closed.chmod, 0o700)
        for outside in ("target", ".git"):  # these are never packed, so nothing is said about them
            (self.prog / outside / ".x.vendor-old").mkdir(parents=True)
        err = io.StringIO()
        with _cwd(self.dir), contextlib.redirect_stderr(err):
            archive = cargo_rattle.pack_folder(self.prog)[0].resolve()
        self.assertEqual(err.getvalue(), "cargo rattle: note: not in this archive, because `cargo rattle vendor` gives such names to its own "
                         'copies: "vendor/.tiny.vendor-kept-1", "vendor/.tiny.vendor-new", "vendor/.tiny.vendor-old"\n')
        with zipfile.ZipFile(archive) as z:
            packed = {name.split("/")[2] for name in z.namelist() if "/vendor/" in name}
        self.assertEqual(packed, {"tiny", "tiny.vendor-kept-1", ".tiny.vendor-kept-x"})

    def test_pack_names_five_of_the_folders_that_it_leaves_out(self):
        (self.prog / "Rattle.json").write_text('{"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}}')
        err = io.StringIO()
        with _cwd(self.dir), contextlib.redirect_stderr(err):
            cargo_rattle.pack_folder(self.prog)
        self.assertEqual(err.getvalue(), "")
        for count, said in ((5, '"src/.f.vendor-kept-5"\n'), (6, '"src/.f.vendor-kept-5", ...\n')):
            (self.prog / ("src/.f.vendor-kept-%d" % count)).mkdir(parents=True)
            for number in range(1, count):
                (self.prog / ("src/.f.vendor-kept-%d" % number)).mkdir(exist_ok=True)
            err = io.StringIO()
            with self.subTest(count), _cwd(self.dir), contextlib.redirect_stderr(err):
                cargo_rattle.pack_folder(self.prog)
            self.assertTrue(err.getvalue().endswith(said), err.getvalue())

    def workspace(self, members):
        (self.dir / "Rattle.json").write_text(json.dumps({"workspace": {"members": members}}))

    def test_a_member_that_came_with_the_package_is_updated_with_it(self):
        self.manifest({})
        self.run_vendor()  # an earlier package of this test class goes
        inner = json.dumps({"name": "inner", "version": "0.1.0", "crates": {"inner": {"path": "."}}})
        self.archives = {version: make_archive(self.dir, "tiny", version, {
            "src/lib.rt": "// %s\n" % version, "inner/Rattle.json": inner, "inner/src/lib.rt": "// %s\n" % version})
            for version in ("0.1.0", "0.2.0")}
        self.workspace(["prog", "prog/vendor/tiny", "prog/vendor/tiny/inner"])

        def version(version):
            archive, digest = self.archives[version]
            (self.prog / "Rattle.json").write_text(json.dumps({
                "name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}},
                "packages": {"tiny": {"version": version, "url": archive.as_uri(), "sha256": digest}}}))
        (self.dir / "Rattle.json").unlink()
        version("0.1.0")
        self.run_vendor()
        self.workspace(["prog", "prog/vendor/tiny", "prog/vendor/tiny/inner"])
        version("0.2.0")
        self.assertIn("updated tiny", self.run_vendor())
        self.assertEqual((self.files()["inner/src/lib.rt"], self.beside()), (b"// 0.2.0\n", []))
        # without the list of its files a package is kept, and a member that is the package itself still has a new one
        self.workspace(["prog", "prog/vendor/tiny"])
        (self.vendor / "tiny/.cargo-checksum.json").write_text("{}")
        version("0.1.0")
        self.assertIn(self.kept(), self.run_vendor())
        self.assertEqual(self.files()["src/lib.rt"], b"// 0.1.0\n")

    def test_a_program_that_is_a_vendored_folder_stops_the_run(self):
        tiny = self.vendor / "tiny"
        (tiny / "Rattle.json").write_text((self.prog / "Rattle.json").read_text())
        before = self.files()
        with _cwd(tiny):
            code, _, err = run_cargo_rattle("vendor", "..")
        self.assertEqual(code, 1, err)
        self.assertIn("/tiny and this program are the same folder or one holds the other", err.replace("\\", "/"))
        self.assertEqual((self.files(), self.beside()), (before, []))

    def test_an_edit_is_named_before_what_a_build_left(self):
        for name in ("target/a.bin", "src/mine.rt"):
            (self.vendor / "tiny" / name).parent.mkdir(exist_ok=True)
            (self.vendor / "tiny" / name).write_text("x")
        below = cargo_rattle._files_below
        with mock.patch.object(cargo_rattle, "_files_below", lambda folder: sorted(below(folder), reverse=True)):  # target first
            self.assertIn("because src/mine.rt in it was changed or added", self.run_vendor())

    def test_a_kept_folder_is_no_member_of_a_workspace(self):
        manifest = json.loads((self.prog / "Rattle.json").read_text())
        (self.prog / "Rattle.json").write_text(json.dumps({"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}, **manifest}))
        self.workspace(["prog", "prog/vendor/*"])
        (self.vendor / "tiny/src/mine.rt").write_text("mine")
        self.assertIn(self.kept(), self.run_vendor())
        self.assertEqual([m.path for m in cargo_rattle.load_workspace(self.dir).members], ["prog", "prog/vendor/tiny"])
        self.assertNotIn("old folder", self.run_vendor())

    def test_a_member_or_the_program_in_a_vendored_folder_stops_the_run(self):
        """Set aside, a folder that the workspace names would be gone for the next command."""
        manifest = json.loads((self.prog / "Rattle.json").read_text())
        (self.prog / "Rattle.json").write_text(json.dumps({"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}, **manifest}))
        inner = self.vendor / "tiny/inner"
        (inner / "src").mkdir(parents=True)
        (inner / "src/lib.rt").write_text("mine")
        (inner / "Rattle.json").write_text(json.dumps({"name": "inner", "version": "0.1.0", "packages": manifest["packages"]}))
        self.workspace(["prog", "prog/vendor/tiny/inner"])
        before = self.files()
        self.assertIn("one holds the other", self.run_vendor(status=1))
        self.assertEqual((self.files(), self.beside()), (before, []))
        (self.dir / "Rattle.json").unlink()  # and with no workspace, the program that runs is the one in the folder
        with _cwd(inner):
            code, _, err = run_cargo_rattle("vendor", "../..")
        self.assertEqual(code, 1, err)
        self.assertIn("one holds the other", err)
        self.assertEqual((self.files(), self.beside()), (before, []))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes")
    def test_a_checksum_file_above_a_member_is_read_to_a_limit_and_a_pipe_is_not_waited_for(self):
        (self.prog / "Rattle.json").write_text(json.dumps({"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}, "packages": {}}))
        self.run_vendor()
        inner, mark = self.vendor / "group/inner", self.vendor / "group/.cargo-checksum.json"
        inner.mkdir(parents=True)
        (inner / "Rattle.json").write_text(json.dumps({"name": "inner", "version": "0.1.0"}))
        self.workspace(["prog", "prog/vendor/group/inner"])
        listed = b'{"files":{"inner/Rattle.json":""},"package":""}'
        for text, known in ((listed, True), (listed + b"\n" * (32 << 20), False), (None, False)):
            mark.unlink(missing_ok=True)
            os.mkfifo(mark) if text is None else mark.write_bytes(text)
            code = ("import sys; sys.path.insert(0, %r)\nfrom pathlib import Path\nfrom test_cargo_rattle import cargo_rattle\n"
                    "print(cargo_rattle._vendor_has(Path(%r), Path(%r)))" % (str(Path(__file__).parent), str(self.vendor), str(inner / "Rattle.json")))
            done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.stdout, "%s\n" % known, done.stderr)

    def test_a_member_that_a_killed_run_left_beside_its_place_is_put_back_first(self):
        manifest = json.loads((self.prog / "Rattle.json").read_text())
        (self.prog / "Rattle.json").write_text(json.dumps({"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}, **manifest}))
        self.workspace(["prog", "prog/vendor/tiny"])
        (self.vendor / "tiny").rename(self.vendor / NAMES[1])
        self.run_vendor()
        self.assertEqual((self.files(), self.beside()), (self.new, []))

    def test_a_folder_of_an_image_that_cannot_be_renamed(self):
        rename = os.rename

        def refuse(*names):
            def move(source, dest):
                if Path(source).name in names:
                    raise OSError(errno.EXDEV, "Invalid cross-device link", str(source), None, str(dest))
                rename(source, dest)
            return mock.patch.object(os, "rename", move)
        self.manifest({})
        with refuse("tiny"):
            self.assertIn("removed tiny", self.run_vendor())
        self.assertEqual(list(self.vendor.iterdir()), [])
        self.again()
        with refuse("tiny"), mock.patch.object(cargo_rattle, "_vendor_changed", lambda folder: "src/lib.rt"):
            self.assertIn("cannot rename %s to %s: invalid cross-device link. Change its permissions, close the program that uses it, or "
                          "move the folder away yourself, and run the command again" % (self.vendor / "tiny", self.vendor / NAMES[1]), self.run_vendor(status=1))
        self.assertEqual((self.files(), self.beside()), (self.old, []))
        shutil.copytree(self.vendor / "tiny", self.vendor / NAMES[1])  # the image has what a killed run left
        with refuse("tiny", NAMES[1]):
            self.run_vendor()
        self.assertEqual((self.files(), self.beside()), (self.new, []))
        self.again()
        (self.vendor / "tiny").rename(self.vendor / NAMES[1])
        with refuse(NAMES[1]):  # the only copy is not removed
            self.assertIn("cannot rename", self.run_vendor(status=1))
        self.assertEqual(self.files(NAMES[1]), self.old)

    def test_the_only_copy_of_a_package_comes_to_its_place(self):
        rename = os.rename

        def refuse(source, dest):
            if Path(source).name == "tiny":  # the disk can't rename it, so it is removed where it is
                raise OSError(errno.EXDEV, "Invalid cross-device link", str(source), None, str(dest))
            if Path(dest).name == "tiny":
                raise PermissionError(errno.EACCES, "Permission denied", str(dest))
            rename(source, dest)
        with mock.patch.object(os, "rename", refuse):
            self.assertIn("cannot rename %s to %s: permission denied" % (self.vendor / NAMES[0], self.vendor / "tiny"), self.run_vendor(status=1))
        self.assertEqual((self.files(NAMES[0]), self.beside()), (self.new, [NAMES[0]]))
        away = self.archive.rename(self.dir / "away.zip")
        self.run_vendor(status=1)
        self.assertEqual((self.files(), self.beside()), (self.new, []))
        away.rename(self.archive)

        package = self.dir / "package"
        shutil.copytree(self.vendor / "tiny", package)

        def left(*others, torn=None, missing=None, mark=None):
            """What is there after a run that can't get the new package, if a stopped one left it at NEW, and the old one at OTHERS."""
            self.again()
            (self.vendor / "tiny").rename(self.dir / "old")
            for name in others:
                shutil.copytree(self.dir / "old", self.vendor / name)
            shutil.rmtree(self.dir / "old")
            shutil.copytree(package, self.vendor / NAMES[0])
            if torn:
                (self.vendor / NAMES[0] / torn).write_text("to")
            if missing:
                (self.vendor / NAMES[0] / missing).unlink()
            if mark:
                (self.vendor / NAMES[0] / ".cargo-checksum.json").write_text(mark)
            self.archive.rename(away)
            self.assertIn("nothing was vendored", self.run_vendor(status=1))
            away.rename(self.archive)
            self.assertEqual(self.beside(), [])
            return self.files()
        self.assertEqual(left(), self.new)
        self.assertEqual(left(NAMES[1]), self.old)  # the package that was in use
        self.assertEqual(left("tiny"), self.old)
        for file in ("src/a/b.rt", ".cargo-checksum.json"):
            self.assertEqual(left(torn=file), {}, file)
        self.assertEqual(left(missing="src/a/b.rt"), {})
        sums = json.loads((package / ".cargo-checksum.json").read_text())
        for more in ("//server/share/a", "src"), ("path", "//server/share/a"), ("/", ""):  # names that no folder can have are not asked for
            mark = json.dumps({**sums, "files": {**sums["files"], more[0]: more[1]}}, sort_keys=True, separators=(",", ":"))
            self.assertEqual(left(mark=mark), {}, more)
        for mark in ("[]", '{"files":[],"package":""}', '{"files":{"a":[]},"package":"' + "a" * 64 + '"}', "[" * 100000):
            self.assertEqual(left(mark=mark), {}, mark[:50])

    def test_an_only_copy_that_no_entry_names_goes_in_the_same_run(self):
        for more, there in ((["--no-delete"], self.old), ([], {})):
            self.again()
            (self.vendor / "tiny").rename(self.vendor / NAMES[0])  # killed between the last move and the removal
            self.manifest({})
            self.assertEqual("removed tiny (no entry names it)" in self.run_vendor(*more), not more)
            self.assertEqual((self.files(), self.beside()), (there, []))

    def test_a_vendored_folder_with_another_name_is_removed_or_kept_too(self):
        for name in ("My tiny", *(["My\ntiny"] if os.name != "nt" else [])):
            for mine in (False, True):
                self.again()
                (self.vendor / "tiny").rename(self.vendor / name)
                if mine:
                    (self.vendor / name / "note").write_text("mine")
                said = self.run_vendor()
                self.assertIn("%s %s (no entry names it)" % ("set aside" if mine else "removed", name.replace("\n", "\ufffd")), said)
                for _ in range(2):
                    self.assertEqual(self.beside(), [".%s.vendor-kept-1" % name] if mine else [])
                    self.run_vendor()


if __name__ == "__main__":
    unittest.main()
