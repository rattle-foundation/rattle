# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle toolchain`, `+NAME` and rattle-toolchain.toml.

No test runs a compiler or opens a connection: a toolchain here is a folder with a stand-in
`rattle` and `std/std.rti`, downloads come from a fake, and ~/.rattle is a folder of the test.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import errno
import hashlib
import io
import json
import os
import stat
import tarfile
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, interface_package, no_compiler_to_find, run_cargo_rattle

FILES = (("rattle", b"#!/bin/sh\necho one\n", 0o755), ("std/std.rti", b"std", 0o644))


def deny_access(shut, *behind):
    """Use the real mode of `shut` unless this runner can search it anyway.

    Root is answered yes by `os.access` for any folder carrying one execute bit, and reads through
    the mode as well, so on a root runner -- a container, a CI image -- the mode proves nothing.
    Standing the answer in keeps the test about what the code does with a refusal, rather than
    skipping where a refusal cannot be arranged; `tests/test_which_unreadable.py` stands `os.stat`
    in for the same reason.

    Both of what the code asks are stood in, not only `os.access`: `_compiler_problem` reads the
    two parts first and asks `_unsearchable` only when one is missing, so as root -- which reads
    them through a shut folder -- the package counts as complete and the refusal is never looked
    for. Reported by AlxcBTW in review, who ran it as root on Linux and found `_compiler_problem`
    answering None there with only `os.access` stood in.

    `behind` names what is reached through `shut` and is not in it, as `pack` is in `shut/../pack`.

    Making `os.access` answer yes is not enough to see that without being root: the mode still
    refuses the two reads, so the cases pass with `os.path.isfile` left alone.
    """
    if not os.access(shut, os.X_OK):
        return contextlib.nullcontext()
    real_access, real_isfile = os.access, os.path.isfile

    # By what the paths are, not by how they are spelled: past a link the walk may ask about
    # `<link>/shut` where the test holds `<target>/shut`.
    def same(path):
        return os.path.realpath(path) == os.path.realpath(shut)

    hidden = {Path(os.path.realpath(folder)) for folder in (shut, *behind)}

    def under(path):
        return not hidden.isdisjoint(Path(os.path.realpath(path)).parents)

    def answer(path, mode, *args, **kwargs):
        if mode == os.X_OK and isinstance(path, (str, os.PathLike)) and same(path):
            return False
        return real_access(path, mode, *args, **kwargs)

    def isfile(path):
        return not under(path) and real_isfile(path)

    both = contextlib.ExitStack()
    both.enter_context(mock.patch.object(os, "access", answer))
    both.enter_context(mock.patch.object(os.path, "isfile", isfile))
    return both


def tar(entries, mode="w:gz"):
    """An archive of (name, bytes, mode) files, or of ready TarInfo entries."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as archive:
        for entry in entries:
            if isinstance(entry, tarfile.TarInfo):
                archive.addfile(entry)
                continue
            name, data, bits = entry
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), bits
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def special(name, kind, target=""):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info


class Case(unittest.TestCase):
    def setUp(self):
        self.enterContext(interface_package())
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "home" / ".rattle"
        self.work = self.base / "work"
        self.work.mkdir()
        for patch in (mock.patch.object(cargo_rattle, "_toolchains_home", lambda: self.home),
                      mock.patch.object(urllib.request, "build_opener", self.opener),
                      mock.patch.dict(os.environ)):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("RATTLE_COMPILER", None)
        self.served = {}

    def opener(self, *handlers):
        self.assertEqual(handlers, (cargo_rattle._Redirects,))
        test = self

        class Opener:
            def open(self, request, timeout):
                if request.full_url not in test.served:
                    raise AssertionError("opened a connection to " + request.full_url)
                return contextlib.closing(io.BytesIO(test.served[request.full_url]))
        return Opener()

    def run_in(self, *argv, code=0, cwd=None):
        with _cwd(cwd or self.work):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, code, out + err)
        return out if code == 0 else err

    def need_links(self):
        """Skip, with the reason, when this account may not make a link. Asked here and now: only a missing right skips."""
        probe = self.base / "link-probe"
        try:
            os.symlink(self.base, probe, target_is_directory=True)
        except (OSError, NotImplementedError) as why:
            self.skipTest("this account may not make a symbolic link (%s)" % why)
        probe.unlink()

    def tc(self, *argv, **how):
        return self.run_in("toolchain", *argv, **how)

    def archive(self, entries=FILES, name="c.tar.gz", mode="w:gz"):
        path = self.base / name
        path.write_bytes(tar(entries, mode))
        return str(path), hashlib.sha256(path.read_bytes()).hexdigest()

    def install(self, name="one", entries=FILES, *extra, code=0):
        path, sha = self.archive(entries)
        return self.tc("install", name, path, "--sha256", sha, *extra, code=code)

    def folder(self, name="one"):
        return self.home / "toolchains" / name

    def built(self, name="built"):
        folder = self.base / name
        (folder / "std").mkdir(parents=True)
        for file, data, bits in FILES:
            (folder / file).write_bytes(data)
            os.chmod(folder / file, bits)
        return folder

    def pin(self, text, folder=None):
        (folder or self.work).joinpath("rattle-toolchain.toml").write_text(text)

    def left_over(self):
        """What a refused install left in the toolchains folder."""
        folder = self.home / "toolchains"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


class Install(Case):
    def test_an_archive_becomes_a_toolchain_and_the_first_one_the_default(self):
        out = self.install()
        self.assertIn("one is the default now", out)
        self.assertEqual((self.folder() / "std/std.rti").read_bytes(), b"std")
        if os.name != "nt":
            self.assertEqual((self.folder() / "rattle").stat().st_mode & 0o777, 0o755)
            self.assertEqual((self.folder() / "std/std.rti").stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.left_over(), ["one"])
        self.assertNotIn("default", self.install("two"))
        self.assertEqual(self.tc("list"), "one (default)\ntwo\n")

    def test_one_top_folder_and_the_other_compressions_work(self):
        inside = [("rattle-1/" + n, d, b) for n, d, b in FILES]
        for name, mode in (("a", "w:xz"), ("b", "w:bz2"), ("c", "w:gz")):
            path, sha = self.archive(inside, name, mode)
            self.tc("install", name, path, "--sha256", sha)
            self.assertTrue((self.folder(name) / "rattle").is_file())

    def test_the_attribute_files_of_macos_tar_are_left_out(self):
        self.install("one", [("._c", b"x", 0o644), *[("c/" + n, d, b) for n, d, b in FILES],
                             ("c/std/._std.rti", b"x", 0o644)])
        found = sorted(p.name for p in self.folder().rglob("*") if p.is_file())
        self.assertEqual(found, [".rattle-toolchain.json", "rattle", "std.rti"])

    def test_what_finder_and_the_zip_of_macos_add_is_left_out(self):
        """`ditto` writes an entry for the folder __MACOSX itself. It isn't a second folder beside the package's.
        What only looks like these names is installed."""
        inside = [("__MACOSX2/" + n, d, b) for n, d, b in (*FILES, (".DS_Store2", b"", 0o644), ("__MACOSX/f", b"", 0o644))]
        self.install("tar", [(".DS_Store", b"x", 0o644), *inside, ("__MACOSX2/std/.DS_Store", b"x", 0o644)])
        path = self.base / "mac.zip"
        with zipfile.ZipFile(path, "w") as out:
            for name, data, bits in inside:
                entry = zipfile.ZipInfo(name)
                entry.external_attr = (0o100000 | bits) << 16
                out.writestr(entry, data)
            for name in ("__MACOSX/", "__MACOSX/__MACOSX2/", "__MACOSX/__MACOSX2/._rattle", ".DS_Store"):
                out.writestr(name, b"")
        self.tc("install", "zip", str(path), "--sha256", hashlib.sha256(path.read_bytes()).hexdigest())
        for name in ("tar", "zip"):
            found = sorted(p.name for p in self.folder(name).rglob("*") if p.is_file())
            self.assertEqual(found, [".DS_Store2", ".rattle-toolchain.json", "f", "rattle", "std.rti"], name)
            self.assertEqual(sorted(p.name for p in self.folder(name).iterdir() if p.is_dir()), ["__MACOSX", "std"], name)

    def test_another_sha256_installs_nothing(self):
        path, sha = self.archive()
        err = self.tc("install", "one", path, "--sha256", "0" * 64, code=1)
        self.assertIn("has the sha256 " + sha, err)
        self.assertEqual(self.left_over(), [])

    def test_the_sha256_is_required_and_has_one_spelling(self):
        path, sha = self.archive()
        self.assertIn("--sha256 is required", self.tc("install", "one", path, code=1))
        for bad in (sha.upper().replace("0", "A"), sha[:-1], "sha256:" + sha):
            self.assertIn("64 digits", self.tc("install", "one", path, "--sha256", bad, code=1))

    def test_an_entry_outside_the_folder_a_link_or_a_double_is_refused(self):
        bad = {
            "up": ("../rattle", b"x", 0o755), "root": ("/tmp/rattle", b"x", 0o755),
            "inner": ("std/../../x", b"x", 0o644), "back": ("std\\x", b"x", 0o644),
            "drive": ("C:x", b"x", 0o644), "line": ("a\nb", b"x", 0o644),
            "twice": ("RATTLE", b"x", 0o755),
            "symlink": special("std/l", tarfile.SYMTYPE, "/etc"),
            "hardlink": special("std/l", tarfile.LNKTYPE, "rattle"),
            "fifo": special("std/l", tarfile.FIFOTYPE),
        }
        for what, entry in bad.items():
            with self.subTest(what):
                err = self.install("one", [*FILES, entry], code=1)
                self.assertIn("nothing was installed", err)
                self.assertRegex(err, "not allowed|not a plain file|there twice|not inside the archive")
                self.assertEqual(self.left_over(), [])
        self.assertFalse((self.base / "x").exists())

    def test_an_archive_with_no_compiler_or_none_at_all_is_refused(self):
        for entries in (FILES[:1], FILES[1:], [("rattle", b"", 0o644), FILES[1]], []):
            if os.name == "nt" and len(entries) == 2:
                continue  # Windows has no executable bit
            self.assertIn("holds no compiler", self.install("one", entries, code=1))
        path = self.base / "junk"
        path.write_bytes(b"not a tar")
        sha = hashlib.sha256(b"not a tar").hexdigest()
        self.assertIn("cannot be unpacked", self.tc("install", "one", str(path), "--sha256", sha, code=1))
        cut = self.base / "cut"
        cut.write_bytes(tar([*FILES, ("std/big", os.urandom(200_000), 0o644)])[:100_000])
        sha = hashlib.sha256(cut.read_bytes()).hexdigest()
        self.assertIn("cannot be unpacked", self.tc("install", "one", str(cut), "--sha256", sha, code=1))
        self.assertEqual(self.left_over(), [])

    def test_the_limits_on_entries_and_bytes(self):
        for limit, value in (("MOST_TOOLCHAIN_ENTRIES", 1), ("MOST_TOOLCHAIN_UNPACKED", 5)):
            with self.subTest(limit), mock.patch.object(cargo_rattle, limit, value):
                self.assertIn("it has more than", self.install(code=1))

    def test_force_replaces_and_a_refused_one_keeps_the_old(self):
        self.install()
        new = [("rattle", b"two", 0o755), FILES[1]]
        self.assertIn("installed already", self.install("one", new, code=1))
        self.install("one", FILES[:1], "--force", code=1)
        self.assertEqual((self.folder() / "rattle").read_bytes(), FILES[0][1])
        self.install("one", new, "--force")
        self.assertEqual((self.folder() / "rattle").read_bytes(), b"two")
        self.assertEqual(self.left_over(), ["one"])

    def test_force_over_a_link_leaves_the_linked_folder(self):
        self.need_links()
        built = self.built()
        self.tc("link", "one", str(built))
        self.install("one", FILES, "--force")
        self.assertFalse(self.folder().is_symlink())
        self.assertTrue((built / "rattle").is_file())

    def test_a_name_that_is_a_path_is_refused_everywhere(self):
        path, sha = self.archive()
        for bad in ("..", ".x", "a/b", "a\\b", "", "a.", "nul", "con.1", "x" * 65, "a b", "-x"):
            for argv in (("install", "--sha256", sha, "--", bad, path), ("uninstall", "--", bad),
                         ("default", "--", bad), ("link", "--", bad, str(self.base))):
                with self.subTest(argv=argv):
                    self.assertIn("cannot name a toolchain", self.tc(*argv, code=1))
        self.assertIn("cannot name", self.run_in("+../x", "toolchain", "show", code=1))

    def test_only_https_is_downloaded_and_the_size_has_a_limit(self):
        data = tar(FILES)
        sha = hashlib.sha256(data).hexdigest()
        url = "https://example.org/c.tar.gz"
        self.served[url] = data
        self.tc("install", "one", url, "--sha256", sha)
        record = json.loads((self.folder() / ".rattle-toolchain.json").read_text())
        self.assertEqual(record, {"format_version": 1, "sha256": sha, "source": url})
        self.assertIn("has to start with https://", self.tc(
            "install", "two", "http://example.org/c.tar.gz", "--sha256", sha, code=1))
        with mock.patch.object(cargo_rattle, "MOST_TOOLCHAIN_ARCHIVE", len(data) - 1):
            self.assertIn("dl-too-big", self.tc("install", "two", url, "--sha256", sha, code=1))
        self.assertEqual(self.left_over(), ["one"])

    def test_a_name_alone_has_to_be_a_published_version(self):
        self.served["https://rattlefoundation.org/releases.json"] = json.dumps(
            {"schema": 1, "releases": []}).encode()
        self.assertIn("not a published version", self.tc("install", "stable", code=1))


class LinkAndRemove(Case):
    def test_a_link_is_used_and_its_removal_keeps_the_folder(self):
        self.need_links()
        built = self.built()
        self.tc("link", "dev", str(built))
        self.assertEqual(self.tc("list"), "dev -> %s\n" % built)
        self.assertEqual(self.run_in("+dev", "toolchain", "which"), "%s\n" % (built / "rattle"))
        self.assertIn("installed already", self.tc("link", "dev", str(built), code=1))
        self.tc("uninstall", "dev")
        self.assertTrue((built / "rattle").is_file())
        self.assertEqual(self.tc("list"), "no installed toolchains\n")

    def test_a_folder_with_no_compiler_is_not_linked(self):
        self.assertIn("is not a compiler package", self.tc("link", "dev", str(self.work), code=1))

    def test_a_folder_missing_one_part_is_told_which_one(self):
        """The refusal must not name the part that is there.

        The test was an `or` while the sentence said `and`, so a folder holding one of the two was
        told it held neither, and the reader went looking for a file that was on the disk. The
        words are written out here rather than read from the module, so that rewording the
        sentence has to touch this test too.
        """
        for gone, there in (("rattle", "std/std.rti"), ("std/std.rti", "rattle")):
            with self.subTest(missing=gone):
                pack = self.built("without-" + gone.replace("/", "-"))
                (pack / gone).unlink()
                said = self.tc("link", "dev", str(pack), code=1)
                self.assertIn("is not a compiler package", said)
                self.assertIn("it has no `%s`" % gone, said)
                self.assertNotIn("`%s`" % there, said)

    def test_a_folder_missing_both_parts_says_no_before_each(self):
        """The sentence `no ` + `rattle` + ` and ` + `std/std.rti` reads as though the second were
        there, so the message says `and no`. A backslash before a backtick is no escape in Python:
        one on this line made Python warn about it."""
        said = self.tc("link", "dev", str(self.work), code=1)
        self.assertIn("it has no `rattle` and no `std/std.rti`", said)

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_folder_that_cannot_be_searched_is_not_called_empty(self):
        """A part that is there, under a folder that refuses, must not be reported as absent.

        Three kinds of folder are read through on the way to the two parts, and each is shut in
        turn over a package that is complete: the `std/`, the package's own folder, and a folder
        above it. The last one matters because the path arrives absolute, so nothing walked down
        to the package and a refusal above it was never met.

        Up to 3.13 `Path.is_file()` raises here and the command ended in a traceback, which `main`
        turned into `cannot write ...: permission denied` about a file nothing was writing; from
        3.14 it answers `False`, and the refusal was reported as absence.
        """
        for where in ("std", "itself", "above"):
            with self.subTest(shut=where):
                above = self.base / ("above-" + where)
                above.mkdir()
                pack = above / "pack"
                (pack / "std").mkdir(parents=True)
                for file, data, bits in FILES:  # Both there: the refusal must not deny either.
                    (pack / file).write_bytes(data)
                    os.chmod(pack / file, bits)
                shut = {"std": pack / "std", "itself": pack, "above": above}[where]
                os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
                try:
                    with deny_access(shut):
                        said = cargo_rattle._compiler_problem(pack)
                    self.assertIsNotNone(said)
                    self.assertIn("cannot be searched", said)
                    self.assertIn(str(shut), said)
                    self.assertNotIn("has no", said)
                finally:
                    os.chmod(shut, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_refusal_is_found_through_a_link_and_through_a_dot_dot(self):
        """A complete package is not called empty however the path that names it is spelled.

        `_unsearchable` walked `os.path.abspath(folder)`, which answers neither shape: it does not
        follow a link, and it removes `..` before anything is asked, while the walk the system
        makes passes through the folder that precedes the `..`. Both printed "it has no `rattle`
        and no `std/std.rti`" about two files that were on the disk. Found by CodeRabbit on #824.

        Through a link the sentence names both paths, because the reader typed one of them and
        the mode that has to change belongs to the other.
        """
        for shape in ("link", "dot-dot", "link-to-a-dot-dot"):
            with self.subTest(path=shape):
                above = self.base / ("through-" + shape)
                above.mkdir()
                if shape == "dot-dot":
                    # The package is a sibling of the shut folder, not under it: `..` has to
                    # erase the refusal for the fault to show. A `..` that leaves a folder and
                    # comes back leaves it on the normalised path, so `abspath` still finds it
                    # and the test would pass against the code it is meant to catch.
                    pack = self.base / "beside-dot-dot"
                    named = above / ".." / pack.name
                else:
                    self.need_links()
                    pack = above / "pack" if shape == "link" else self.base / "beside-link"
                    named = self.base / ("alias-" + shape)
                self.built(pack.relative_to(self.base))
                if shape == "link":
                    named.symlink_to(pack)
                elif shape == "link-to-a-dot-dot":
                    # The `..` is in the link's TARGET, one indirection further in. Normalising
                    # the joined target, as the precedent does, erases the refusal again.
                    named.symlink_to(str(above) + "/.." + "/" + pack.name)
                os.chmod(above, stat.S_IRUSR | stat.S_IWUSR)
                try:
                    with deny_access(above, pack):
                        said = cargo_rattle._compiler_problem(named)
                    self.assertIsNotNone(said)
                    if shape == "dot-dot":
                        self.assertEqual(said, "`%s` cannot be searched, so what it holds cannot be read" % above)
                    else:
                        self.assertEqual(said, "`%s` leads to `%s`, which cannot be searched" % (named, above))
                finally:
                    os.chmod(above, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_link_straight_to_the_shut_folder_names_both(self):
        """`os.access` follows a link, so the link itself seemed to refuse. Found by CodeRabbit on #910."""
        self.need_links()
        shut = self.built("shut")
        alias, second = self.base / "alias", self.base / "second"
        alias.symlink_to(shut)
        second.symlink_to(alias)
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(shut):
                said = [cargo_rattle._compiler_problem(path) for path in (alias, second, shut)]
        finally:
            os.chmod(shut, stat.S_IRWXU)
        self.assertEqual(said, ["`%s` leads to `%s`, which cannot be searched" % (alias, shut),
                                "`%s` leads to `%s`, which cannot be searched" % (second, shut),
                                "`%s` cannot be searched, so what it holds cannot be read" % shut])

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_link_that_is_not_followed_is_asked_about_itself(self):
        """macOS lets a link refuse to be read, and past the limit none is followed: then the link is all we can name."""
        self.need_links()
        shut, alias = self.built("shut"), self.base / "alias"
        alias.symlink_to(shut)
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        refused = "`%s` cannot be searched, so what it holds cannot be read" % alias
        read = os.readlink

        def refuse(path, *args, **kwargs):  # Only to the walk, which asks with a `Path`: `deny_access` reads links too.
            if isinstance(path, Path):
                raise PermissionError
            return read(path, *args, **kwargs)

        try:
            with deny_access(shut):
                with mock.patch.object(cargo_rattle.os, "readlink", refuse):
                    self.assertEqual(cargo_rattle._compiler_problem(alias), refused)
                with mock.patch.object(cargo_rattle, "_LINKS_FOLLOWED_MOST", 0):
                    self.assertEqual(cargo_rattle._compiler_problem(alias), refused)
        finally:
            os.chmod(shut, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "a backslash cannot be part of a name on Windows")
    def test_only_windows_takes_a_prefix_off_the_target_of_a_link(self):
        """Elsewhere `\\\\?\\closed` is a name like any other, and `closed` is another folder.

        Found by CodeRabbit on #910.
        """
        self.need_links()
        prefixed, closed = self.base / "\\\\?\\closed", self.base / "closed"
        for folder in (prefixed, closed):
            folder.mkdir()
        alias, full = self.base / "alias", self.base / "full"
        alias.symlink_to(prefixed.name)
        full.symlink_to("\\\\?\\" + str(closed))  # As Windows writes a target that it keeps as a full name.
        os.chmod(closed, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(closed):
                self.assertEqual(cargo_rattle._compiler_problem(alias), "it has no `rattle` and no `std/std.rti`")
                with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
                    self.assertEqual(cargo_rattle._unsearchable(full), (closed, str(full)))
        finally:
            os.chmod(closed, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_link_in_the_middle_of_a_path_keeps_what_follows_it(self):
        """What comes after a link is still asked, and a folder off the way is not named."""
        self.need_links()
        nest = self.base / "nest"
        nest.mkdir()
        real = self.base / "real"
        pack = real / "b"
        (pack / "std").mkdir(parents=True)
        (pack / "std" / "std.rti").write_bytes(b"std")  # Present; `rattle` is not.
        beside = real / "std"  # Off the way to the package, and shut.
        beside.mkdir()
        (nest / "link").symlink_to(real)
        named = nest / "link" / "b"
        os.chmod(beside, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(beside):
                said = cargo_rattle._compiler_problem(named)
            self.assertIsNotNone(said)
            self.assertNotIn(str(beside), said)       # It is not on the way, so it is not named.
            self.assertNotIn("cannot be searched", said)
            self.assertIn("rattle", said)             # The truth: the compiler is the missing part.
        finally:
            os.chmod(beside, stat.S_IRWXU)
        os.chmod(pack, stat.S_IRUSR | stat.S_IWUSR)   # Now shut the package itself, behind the link.
        try:
            with deny_access(pack):
                said = cargo_rattle._compiler_problem(named)
            self.assertIn("cannot be searched", said)
            self.assertIn(str(named), said)
            # The folder named is the one the walk reached, which is this package and not the link
            # above it. Compared by what the paths are, since the walk spells it through the link.
            inside = said.split("`")[3]
            self.assertEqual(os.path.realpath(inside), os.path.realpath(pack))
            self.assertNotEqual(os.path.realpath(inside), os.path.realpath(nest / "link"))
        finally:
            os.chmod(pack, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_links_the_system_gives_up_on_are_named_before_a_refusal(self):
        """The walk still finds the shut folder behind them, but opening it would not help."""
        self.need_links()
        far, pack = self.base / "far", self.built("whole")
        shut = far / "shut"
        self.built("far/shut/pack")
        (pack / "std").rename(far / "std")
        previous = far
        for step in range(cargo_rattle._LINKS_FOLLOWED_MOST + 2):
            link = self.base / ("hop%d" % step)
            link.symlink_to(previous)
            previous = link
        (pack / "std").symlink_to(previous / "std")
        for closed, folder, named in ((shut, previous / "shut" / "pack", previous / "shut" / "pack"),
                                      (far / "std", pack, pack / "std")):
            with self.subTest(closed=closed.name):
                os.chmod(closed, stat.S_IRUSR | stat.S_IWUSR)
                try:
                    with deny_access(closed), self.assertRaises(OSError) as why:
                        os.stat(named)
                    self.assertEqual(why.exception.errno, errno.ELOOP)
                    with deny_access(closed):
                        found, _ = cargo_rattle._unsearchable(folder)
                        said = cargo_rattle._compiler_problem(folder)
                    self.assertIsNotNone(found)
                    self.assertTrue(os.path.samefile(found, closed))
                    self.assertEqual(said, "`%s` is reached through more links than this system will follow" % named)
                finally:
                    os.chmod(closed, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_a_link_that_points_at_itself_ends_the_walk(self):
        """Following links ends rather than spins, and says something rather than raising.

        `os.readlink` reads the link itself and opens nothing where it leads, so a link that
        points at itself raises nothing; `resolve()` would raise a `RuntimeError` on one up to
        3.12, where `main` catches only `OSError`.
        """
        self.need_links()
        loop = self.base / "loop"
        loop.symlink_to(loop)
        self.assertEqual(cargo_rattle._unsearchable(loop), (None, None))
        said = cargo_rattle._compiler_problem(loop)
        self.assertIsNotNone(said)
        self.assertIn("more links than this system will follow", said)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_path_is_asked_about_from_its_first_component(self):
        """`$RATTLE_COMPILER` reaches `_compiler_problem` as it was typed, so a path may be relative."""
        self.need_links()
        above = self.base / "shut-above"
        pack = self.built("shut-above/pack")
        (self.base / "typed").symlink_to(pack)
        plain = "`%s` cannot be searched, so what it holds cannot be read"
        for shut, where, typed, expected in (
                (above, self.base, "shut-above/pack", plain % above),
                (pack / "std", pack, ".", plain % (pack / "std")),
                (above, self.base, "/.." + str(pack), plain % above),
                (above, self.base, "typed", "`typed` leads to `%s`, which cannot be searched" % above)):
            with self.subTest(typed=typed), _cwd(where):
                os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
                try:
                    with deny_access(shut):
                        said = cargo_rattle._compiler_problem(Path(typed))
                finally:
                    os.chmod(shut, stat.S_IRWXU)
                self.assertEqual(said, expected)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_the_walk_ends_where_the_system_does(self):
        """A shut folder after a name that is missing, or is a file, is not what stops the reader."""
        self.need_links()
        shut = self.base / "shut"
        self.built("shut/pack")
        (self.base / "file").write_bytes(b"x")
        (self.base / "dangling").symlink_to(self.base / "gone")
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(shut):
                for first in ("missing", "file", "dangling", "a\0b"):
                    with self.subTest(first=first):
                        named = self.base / first / ".." / "shut" / "pack"
                        self.assertEqual(cargo_rattle._unsearchable(named), (None, None))
        finally:
            os.chmod(shut, stat.S_IRWXU)

    def test_a_name_the_system_cannot_take_is_only_missing(self):
        self.assertEqual(cargo_rattle._compiler_problem(self.base / "a\0b"), "it has no `rattle` and no `std/std.rti`")

    @unittest.skipIf(os.name == "nt", "a folder in use cannot be removed on Windows")
    def test_an_absolute_path_needs_no_current_folder(self):
        gone = self.base / "gone"
        gone.mkdir()
        with _cwd(gone):
            gone.rmdir()
            said = cargo_rattle._compiler_problem(self.work)
        self.assertEqual(said, "it has no `rattle` and no `std/std.rti`")

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_relative_target_starts_beside_its_link(self):
        self.need_links()
        shut = self.base / "real" / "pack"
        self.built("real/pack")
        (self.base / "names").mkdir()
        link = self.base / "names" / "relative"
        link.symlink_to(Path("..") / "real")
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(shut):
                said = cargo_rattle._compiler_problem(link / "pack")
        finally:
            os.chmod(shut, stat.S_IRWXU)
        self.assertEqual(said, "`%s` leads to `%s`, which cannot be searched" % (link / "pack", shut))

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_line_end_in_a_name_starts_no_line(self):
        """`die` keeps a line end before a space, and a link's target is not what the reader typed."""
        self.need_links()
        shut = self.base / "first\n second"
        pack = self.built("first\n second/pack")
        link, loop = self.base / "a\n link", self.base / "a\n loop"
        link.symlink_to(pack)
        loop.symlink_to(loop)
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(shut):
                said = [cargo_rattle._compiler_problem(path) for path in (pack, link, loop)]
        finally:
            os.chmod(shut, stat.S_IRWXU)
        first, link, loop = (str(path).replace("\n", "\ufffd") for path in (shut, link, loop))
        self.assertEqual(said, ["`%s` cannot be searched, so what it holds cannot be read" % first,
                                "`%s` leads to `%s`, which cannot be searched" % (link, first),
                                "`%s` is reached through more links than this system will follow" % loop])

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_the_walk_follows_as_many_links_as_its_limit(self):
        self.need_links()
        shut = self.base / "shut"
        previous = self.built("shut/pack")
        for step in range(cargo_rattle._LINKS_FOLLOWED_MOST):
            link = self.base / ("link%d" % step)
            link.symlink_to(previous)
            previous = link
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(shut):
                self.assertEqual(cargo_rattle._unsearchable(previous), (shut, str(previous)))
        finally:
            os.chmod(shut, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_dot_dot_after_a_link_is_the_parent_of_its_target(self):
        """One link more than the walk follows, so the last is still a link when `..` comes."""
        self.need_links()
        (self.base / "real" / "x").mkdir(parents=True)
        shut = self.base / "real" / "beside"
        shut.mkdir()
        previous = self.base / "real" / "x"
        for step in range(cargo_rattle._LINKS_FOLLOWED_MOST + 1):
            link = self.base / ("up%d" % step)
            link.symlink_to(previous)
            previous = link
        os.chmod(shut, stat.S_IRUSR | stat.S_IWUSR)
        try:
            with deny_access(shut):
                for path in (previous / ".." / "beside", previous / ".." / ".." / "real" / "beside"):
                    with self.subTest(path=path):
                        found, _ = cargo_rattle._unsearchable(path)
                        self.assertIsNotNone(found)
                        self.assertTrue(os.path.samefile(found, shut))
        finally:
            os.chmod(shut, stat.S_IRWXU)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_a_link_to_a_package_that_can_be_read_is_still_accepted(self):
        """The walk refuses nothing on its own.

        Asked of `_unsearchable` as well, because `_compiler_problem` calls the walk only when a
        part is missing and so never reaches it for a complete package.
        """
        self.need_links()
        pack = self.base / "open-pack"
        self.built("open-pack")
        named = self.base / "alias-open"
        named.symlink_to(pack)
        self.assertEqual(cargo_rattle._unsearchable(named), (None, None))
        self.assertIsNone(cargo_rattle._compiler_problem(named))

    def test_uninstall_removes_all_or_none_and_clears_the_default(self):
        self.install()
        self.install("two")
        self.assertIn("not installed: three", self.tc("uninstall", "one", "three", code=1))
        self.assertEqual(self.left_over(), ["one", "two"])
        self.tc("uninstall", "one")
        self.assertEqual(self.left_over(), ["two"])
        self.assertIn("no default toolchain", self.tc("default", code=1))

    def test_a_link_whose_folder_is_gone_can_be_removed(self):
        self.need_links()
        built = self.built()
        self.tc("link", "dev", str(built))
        built.rename(self.base / "moved")
        self.assertIn("is not installed", self.run_in("+dev", "toolchain", "show", code=1))
        self.tc("uninstall", "dev")
        self.assertEqual(self.left_over(), [])


class Choose(Case):
    def setUp(self):
        super().setUp()
        for name in ("one", "two", "three"):
            self.install(name)
            # on Windows the compiler of a toolchain is `rattle.exe`, and `find_compiler` looks for that
            program = self.folder(name) / cargo_rattle.compiler_names()[0]
            if not program.exists():
                program.write_bytes(b"one")

    def shown(self, *plus, cwd=None):
        return self.run_in(*plus, "toolchain", "show", cwd=cwd).split(" ")[0].strip()

    def test_the_order_is_plus_the_environment_the_file_the_default(self):
        inner = self.work / "a" / "b"
        inner.mkdir(parents=True)
        self.assertEqual(self.shown(cwd=inner), "one")
        self.pin('[toolchain]\nchannel = "two"\n')
        self.assertEqual(self.shown(cwd=inner), "two")
        self.pin('[toolchain]\nchannel = "three"\n', inner.parent)
        self.assertEqual(self.shown(cwd=inner), "three")
        built = self.built("built toolchain Ω")
        os.environ["RATTLE_COMPILER"] = str(built)
        self.assertEqual(self.tc("show", cwd=inner), "%s ($RATTLE_COMPILER)\n" % built)
        self.assertEqual(self.shown("+two", cwd=inner), "two")
        self.assertEqual(cargo_rattle.find_compiler(None), self.folder("two").resolve())

    def test_a_plus_lasts_for_one_run(self):
        self.shown("+two")
        self.assertEqual(self.shown(), "one")

    def test_the_commands_that_build_use_it_and_compiler_wins(self):
        self.tc("default", "two")
        with _cwd(self.work):
            self.assertEqual(cargo_rattle.find_compiler(None), self.folder("two").resolve())
            self.assertEqual(cargo_rattle.find_compiler(str(self.folder("three"))),
                             self.folder("three").resolve())
        self.assertIn("give one", self.run_in("+one", "bench", "--compiler", "x", code=1))

    def test_no_choice_is_no_compiler(self):
        self.tc("uninstall", "one")
        with _cwd(self.work), no_compiler_to_find():
            self.assertIsNone(cargo_rattle.find_compiler(None))
        self.assertIn("no toolchain is chosen", self.tc("show", code=1))

    def test_a_missing_toolchain_is_named_and_not_replaced_by_the_default(self):
        self.pin('[toolchain]\nchannel = "four"\n')
        err = self.tc("show", code=1)
        self.assertIn("four", err)
        self.assertIn("rattle-toolchain.toml", err)
        self.assertIn("four", self.run_in("+four", "toolchain", "which", code=1))
        self.assertIn("is not installed", self.tc("default", "four", code=1))


class Pin(Case):
    URL = cargo_rattle.RELEASES + "/download/v1/c.tar.gz"

    def setUp(self):
        super().setUp()
        self.served[self.URL] = tar(FILES)
        self.sha = hashlib.sha256(self.served[self.URL]).hexdigest()
        self.text = '[toolchain]\nchannel = "one"\nurl = "%s"\nsha256 = "%s"\n' % (self.URL, self.sha)

    def test_install_takes_the_pin_and_a_second_run_does_nothing(self):
        self.pin(self.text)
        self.assertIn("toolchain install", self.tc("show", code=1))
        self.tc("install")
        self.assertIn("one (", self.tc("show"))
        self.served.clear()
        self.assertIn("unchanged", self.tc("install"))

    def test_a_pin_with_a_url_that_is_not_our_release_page_downloads_nothing_and_says_the_command(self):
        elsewhere = "https://example.org/c.tar.gz"
        self.served.clear()  # a connection to any address fails the test
        self.pin(self.text.replace(self.URL, elsewhere))
        err = self.tc("install", code=1)
        self.assertIn(elsewhere, err)
        self.assertIn(self.sha, err)
        self.assertIn("cargo rattle toolchain install one %s --sha256 %s" % (elsewhere, self.sha), err)
        self.assertEqual(self.left_over(), [])
        self.assertIn("--force", self.tc("install", "--force", code=1))
        # the command that is shown installs exactly that
        self.served[elsewhere] = tar(FILES)
        self.sha = hashlib.sha256(self.served[elsewhere]).hexdigest()
        self.tc("install", "one", elsewhere, "--sha256", self.sha)
        self.assertEqual(self.left_over(), ["one"])

    def test_the_command_that_is_shown_does_not_make_the_toolchain_the_default(self):
        elsewhere = "https://example.org/c.tar.gz"
        self.served[elsewhere] = self.served[self.URL]  # the same bytes: a new archive holds the time
        self.pin(self.text.replace(self.URL, elsewhere))
        shown = self.tc("install", code=1).split("cargo rattle toolchain install ")[1].split()
        self.assertIn("--no-default", shown)
        self.tc("install", *shown)
        self.assertEqual(self.left_over(), ["one"])
        self.assertIsNone(cargo_rattle.read_default_toolchain())

    def test_a_url_that_a_shell_would_act_on_is_refused_and_not_printed(self):
        """The url is printed inside a command to copy, also for cmd, where '...' quotes nothing."""
        for bad in ("a&calc&", "a|calc", "a>b", "a^b", "a b", 'a\\"b', "a'b", "a`b`", "a$(calc)", "a;calc", "a%PATH%",
                    "a!b", "a\\n    cargo rattle evil", "a\\r\\n x", "a\\u001b[2Jb", "a\\u2028 b"):
            with self.subTest(bad=bad):
                url = "https://x.invalid/" + bad
                self.pin(self.text.replace('"%s"' % self.URL, '"%s"' % url))
                err = self.tc("install", code=1)
                self.assertIn("url may hold only", err)
                self.assertNotIn("x.invalid", err)
                self.assertEqual(self.left_over(), [])

    def test_a_url_that_is_not_printed_stops_no_other_command(self):
        """With the toolchain installed, the url of the pin is not used."""
        path = self.base / "pinned.tar.gz"
        path.write_bytes(self.served[self.URL])  # the pinned bytes: a new archive holds the time
        self.tc("install", "one", str(path), "--sha256", self.sha)
        self.pin(self.text.replace(self.URL, "https://x.invalid/c.tar.gz?a=1&b=2"))
        self.assertIn("one", self.tc("show"))
        self.assertIn("url may hold only", self.tc("install", code=1))

    def test_a_url_with_a_query_is_quoted_so_that_every_shell_takes_it(self):
        url = "https://example.org/c.tar.gz?v=1,2@x%20y"
        self.served[url] = tar(FILES)
        self.pin(self.text.replace(self.URL, url))
        self.assertIn(' "%s" --sha256' % url, self.tc("install", code=1))

    def test_a_pin_that_leaves_our_release_page_by_dots_downloads_nothing(self):
        for up in ("../../..", "%2e%2e/%2E%2e/..", "%252e%252e/../..", "x/../../../.."):
            away = "%s/%s/someone/else/releases/download/v1/c.tar.gz" % (cargo_rattle.RELEASES, up)
            self.served[away] = tar(FILES)
            with self.subTest(up):
                self.pin(self.text.replace("\"" + self.URL + "\"", "'" + away + "'"))
                self.assertIn("not this project's release page", self.tc("install", code=1))
                self.assertEqual(self.left_over(), [])

    def test_a_pin_on_the_release_page_still_installs_by_the_short_command(self):
        self.pin(self.text)
        self.tc("install")
        self.assertEqual(self.left_over(), ["one"])

    def test_a_version_number_takes_only_files_of_its_own_release(self):
        """The files of an older release, under a newer version's name, would serve every project that pins it."""
        download = cargo_rattle.RELEASES + "/download/"
        for channel, url in (("0.1.0-preview.3", download + "v0.1.0-preview.1/c.tar.gz"),
                             ("v0.1.0-preview.3", download + "v0.1.0-preview.1/c.tar.gz"),
                             ("0.1.0", download + "v0.1.0-preview.1/c.tar.gz"),
                             ("0.1.0-preview.3", "https://example.org/v0.1.0-preview.3/c.tar.gz")):
            self.served[url] = tar(FILES)
            with self.subTest(channel=channel, url=url):
                self.pin(self.text.replace(self.URL, url).replace('"one"', '"%s"' % channel))
                err = self.tc("install", "--force", code=1)
                self.assertIn("a published version", err)
                self.assertNotIn("toolchain install %s" % channel, err)  # no command to do it by hand
                self.assertEqual(self.left_over(), [])
        url = download + "v0.1.0-preview.3/c.tar.gz"
        self.served[url] = self.served[self.URL]  # the same bytes: a new archive holds the time
        self.pin(self.text.replace(self.URL, url).replace('"one"', '"0.1.0-preview.3"'))
        self.tc("install")
        self.assertEqual(self.left_over(), ["0.1.0-preview.3"])

    def test_a_toolchain_with_another_sha256_is_not_used_for_the_pin(self):
        self.install("one", [("rattle", b"other", 0o755), FILES[1]])
        self.pin(self.text)
        self.assertIn("wants the toolchain one with the sha256", self.tc("which", code=1))
        self.assertIn("installed already", self.tc("install", code=1))
        self.tc("install", "--force")
        self.tc("which")

    def test_a_linked_toolchain_has_no_sha256_to_match(self):
        self.need_links()
        self.tc("link", "one", str(self.built()))
        self.pin(self.text)
        self.assertIn("was linked", self.tc("which", code=1))
        self.assertEqual(self.run_in("+one", "toolchain", "show").split()[0], "one")

    def test_a_file_that_is_wrong_is_refused(self):
        for text, why in (
                ("channel = 'one'", "one table"), ("[toolchain]\n", "no channel"),
                ("[toolchain]\nchannel = 1", "cannot name"),
                ("[toolchain]\nchannel = 'one'\ntargets = []", "is not supported"),
                ("[toolchain]\nchannel = 'one'\nsha256 = 'x'", "64 digits"),
                ("[toolchain]\nchannel = 'one'\nurl = 'https://a.b/c'", "with the sha256"),
                (self.text.replace("https", "http"), "https:// address"),
                ("[toolchain", "cannot be read")):
            with self.subTest(text):
                self.pin(text)
                self.assertIn(why, self.tc("show", code=1))
        self.assertEqual(self.left_over(), [])

    def test_install_with_no_pin_or_no_url_says_what_is_missing(self):
        self.assertIn("no rattle-toolchain.toml", self.tc("install", code=1))
        self.pin('[toolchain]\nchannel = "one"\n')
        self.assertIn("no url to install it from", self.tc("install", code=1))

    def test_a_pin_stops_only_a_command_that_needs_a_compiler(self):
        self.pin(self.text)
        (self.work / "Rattle.json").write_text(json.dumps(
            {"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": ".", "deps": []}}}))
        (self.work / "src").mkdir()
        source = self.work / "src" / "lib.rt"
        source.write_text("pub fn f() {}\n")
        self.run_in("test", "--doc")
        source.write_text("/// ```\n/// tiny::f();\n/// ```\npub fn f() {}\n")
        self.assertIn("is not installed", self.run_in("test", "--doc", code=1))


class Settings(Case):
    def test_a_settings_file_with_something_else_is_never_replaced(self):
        self.install()
        settings = self.home / "settings.toml"
        self.assertEqual(settings.read_text(), 'default_toolchain = "one"\n')
        settings.write_text('default_toolchain = "one"\nprofile = "x"\n')
        self.assertIn("does not know", self.tc("default", "one", code=1))
        self.assertIn("profile", settings.read_text())



class OfAProject(Case):
    """A toolchain that a project's rattle-toolchain.toml names is for that project, and not the default of every other."""

    def pinned(self):
        data = tar(FILES)
        url, sha = cargo_rattle.RELEASES + "/download/v1/c.tar.gz", hashlib.sha256(data).hexdigest()
        self.served[url] = data
        (self.work / cargo_rattle.TOOLCHAIN_FILE).write_text(
            '[toolchain]\nchannel = "theirs"\nurl = "%s"\nsha256 = "%s"\n' % (url, sha), encoding="utf-8")
        return data, sha

    def test_it_is_used_in_the_project_and_is_no_default(self):
        self.pinned()
        out = self.tc("install")
        self.assertIn("installed the toolchain theirs", out)
        self.assertIn("`cargo rattle toolchain default theirs` makes it that", out)
        self.assertIsNone(cargo_rattle.read_default_toolchain())
        self.assertIn("theirs", self.tc("show"))
        self.tc("show", code=1, cwd=self.base)

    def test_one_that_you_install_yourself_is_the_default_and_stays_it(self):
        data, sha = self.pinned()
        (self.base / "mine.tar.gz").write_bytes(data)
        self.assertIn("mine is the default now", self.tc("install", "mine", str(self.base / "mine.tar.gz"), "--sha256", sha))
        self.assertNotIn("there is no default", self.tc("install"))
        self.assertEqual(cargo_rattle.read_default_toolchain(), "mine")


if __name__ == "__main__":
    unittest.main()
