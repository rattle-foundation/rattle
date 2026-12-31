# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""compare-prove-kits.py: two builds of the compiler make the same kit but for their names, and any other difference is named.

The kits here are small and made up, in the formats that antt and the compiler write.
Run: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "compare-prove-kits.py"


def sha(*parts):
    return hashlib.sha256(repr(parts).encode()).hexdigest()


class Build:
    """What one build of the compiler makes. `change` is {place: other text}: what this build made otherwise."""

    def __init__(self, name, change):
        self.name, self.change = name, change

    def text(self, place, usual):
        return self.change.get(place, usual)

    def module(self, name):
        body = self.text("body of " + name, "the body of %s\n" % name * 300)  # more than one block of an interface
        axioms = self.text("axioms of " + name, "[]")
        own = [sha(word, self.name, name, body) for word in ("seal", "head")] + [self.text("digest of " + name, sha("digest", self.name, name, body))]
        return ("--@ antt-checked 1\n--@ seal %s\n--@ kernel %s\n--@ head %s\n--@ digest %s\n--@ axioms %s\n--@ body 7\n%s"
                % (own[0], self.name, own[1], own[2], axioms, body)).encode()

    def interface(self, root, names):
        """What the step of ROOT wrote, with the hash that its record names."""
        parts = [self.module(n) for n in names]
        head = self.text("floors", "floor 1 home 2").encode() + b"\0" + struct.pack("<Q", len(parts))
        for name, part in zip(names, parts):
            head += struct.pack("<Q", len(name)) + name.encode() + struct.pack("<Q", len(part))
        head += b"blocksum" * -(-sum(map(len, parts)) // 4096) + self.text("more sums", "").encode()
        rest = self.text("form of a length", "%016x").encode() % len(head) + head + b"".join(parts)
        return sha("checksum", rest)[:16].encode() + rest + bytes.fromhex(self.text("hash of " + root, self.wrote(root)))

    def wrote(self, root):
        return sha(self.name, "wrote", root)

    def record(self, root, reads):
        row = {"checked": self.text("checked of " + root, "[true,null]"), "lines": 3,
               "read": [self.text("read of " + root, self.wrote(r)) for r in reads], "root": root, "wrote": self.wrote(root)}
        return json.dumps(row, separators=(",", self.text("colon", ":"))).encode() + b"\n"

    def file(self, body):
        """A file of the compiler: the id of the build, and at the end a checksum of the rest."""
        return b"rattle %s " % sha(self.name)[:16].encode() + body + hashlib.sha256(body).digest()[:8]

    def rows(self, crate, reads):
        """The records of CRATE: one of its own, and one of a step before it."""
        rows = [self.record(crate, reads), self.record(crate + ".more", [])]
        return b"".join(rows[::-1] if "order of " + crate in self.change else rows)

    def result(self, root, rows, names):
        interface = self.interface(root, names)
        head = self.text("inputs of " + root, "inputs of %s\n" % root).encode() + rows + self.text("sum of " + root, interface[:16].decode()).encode()
        return self.file(head) + interface + struct.pack("<Q", len(interface))

    def make(self, folder):
        library = folder / "prebuilt" / "library"
        logic = folder / "prebuilt" / "checked_logic"
        for crate, reads in (("core", []), ("std", ["core"])):
            (library / crate).mkdir(parents=True)
            names, root = self.text("modules of " + crate, "A B").split(), crate + ".theorem"
            rows = self.rows(crate, reads) + self.record(root, [crate] + [r + ".theorem" for r in reads])
            (library / crate / (crate + ".contracts")).write_bytes(self.result(crate, b"", names))
            (library / crate / root).write_bytes(self.result(root, rows, names + ["C"]))
            (library / crate / (crate + ".contracts.records")).write_bytes(self.file(b"records\n" + self.rows(crate, reads)))
            (library / crate / (crate + ".rti")).write_bytes(self.file(self.text("rti of " + crate, "an interface").encode()))
        (logic / "records").mkdir(parents=True)
        (logic / "std.L.oantt").write_bytes(self.module("L"))
        rows = "".join("sha256:%s %d 4\n%s\n" % (sha(self.name, n), n, self.text("built-in %d" % n, "module")) for n in range(2))
        (logic / "records" / "built-in").write_bytes(("--@ kernel %s\n%s" % (self.name, rows)).encode() + sha(self.name)[:16].encode())
        for name in ("recipe.json", "source/library/core/src/lib.rt"):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(self.text(name, "the text of " + name))
        return folder


def seal(kit, more=()):
    """Writes KIT.json for what KIT holds now."""
    files = {p.relative_to(kit).as_posix(): [p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()]
             for p in kit.rglob("*") if p.is_file() and p.name != "KIT.json"}
    (kit / "KIT.json").write_text(json.dumps(dict({"format": 1, "commit": "1" * 40, "compiler_sha256": sha(str(kit)), "library": ["core", "std"],
                                                   "files": files}, **dict(more))))
    return kit


class Compare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="compare-kits-")
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.first = seal(Build("0.1.0-linux", {}).make(self.tmp / "first"))

    def second(self, name, change=None):
        return Build(name, change or {}).make(self.tmp / ("second%d" % len(list(self.tmp.iterdir()))))

    def run_tool(self, *kits):
        done = subprocess.run([sys.executable, str(TOOL), *map(str, kits)], capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    def compare(self, name, change=None, before=None, more=()):
        second = self.second(name, change)
        if before:
            before(second)
        status, said, err = self.run_tool(self.first, seal(second, more))
        self.assertEqual(err, "")
        return status, said

    def test_the_same_build_gives_the_same_files(self):
        self.assertEqual(self.compare("0.1.0-linux"), (0, "10 results are the same, 0 are the same but for the build's name and what "
                                                          "follows from it, 0 differences\n"))

    def test_another_build_differs_only_by_its_name(self):
        for name in ("0.1.0-win32", "a build with a longer name"):  # the length of a name is in the interfaces
            with self.subTest(name):
                self.assertEqual(self.compare(name), (0, "0 results are the same, 10 are the same but for the build's name and what "
                                                         "follows from it, 0 differences\n"))

    def test_every_other_difference_is_named(self):
        for change, file, why in (
                ({"body of B": "another body\n"}, "library/core/core.contracts", "another module B"),
                ({"axioms of A": "[choice]"}, "library/core/core.contracts", "another module A"),
                ({"body of B": "The body of B\n" * 300}, "library/core/core.contracts", "another module B"),  # of the same length
                ({"axioms of A": "()"}, "library/core/core.contracts", "another module A"),
                ({"body of L": "The body of L\n" * 300}, "checked_logic/std.L.oantt", "another module"),
                ({"body of L": "another body\n"}, "checked_logic/std.L.oantt", "another module"),
                ({"body of C": "another body\n"}, "library/std/std.theorem", "another module C"),
                ({"digest of A": "0" * 63}, "library/core/core.contracts", "another module A"),  # by its length
                ({"digest of L": "0" * 63}, "checked_logic/std.L.oantt", "another module"),
                ({"modules of std": "A D"}, "library/std/std.contracts", "other modules"),
                ({"form of a length": "+%015x"}, "library/core/core.contracts", "in a format that this program doesn't read"),
                ({"sum of core": "CHECKSUM"}, "library/core/core.contracts", "another head"),
                ({"read of core.theorem": "0" * 64}, "library/core/core.theorem", "other records"),
                ({"floors": "floor 9 home 2"}, "library/core/core.contracts", "other floors or homes"),
                ({"more sums": "blocksum"}, "library/core/core.contracts",
                 "in a format that this program doesn't read"),
                ({"checked of core": "[null,null]"}, "library/core/core.contracts.records", "other records"),
                ({"read of std": "0" * 64}, "library/std/std.contracts.records", "other records"),
                ({"read of std": "core"}, "library/std/std.contracts.records", "other records"),  # the root in place of the hash
                ({"order of std": ""}, "library/std/std.contracts.records", "other records"),
                ({"order of std": ""}, "library/std/std.theorem", "other records"),
                ({"inputs of std": "other inputs\n"}, "library/std/std.contracts", "another head"),
                ({"rti of std": "another interface"}, "library/std/std.rti", "another head"),
                ({"built-in 1": "other"}, "checked_logic/records/built-in", "other built-in modules")):
            for name in ("0.1.0-linux", "0.1.0-win32"):  # also where the build says that it is the same
                with self.subTest(change=change, name=name):
                    status, said = self.compare(name, change)
                    self.assertEqual(status, 1, said)
                    line = next((l for l in said.splitlines() if l.startswith("prebuilt/" + file + ": ")), said)
                    if name == "0.1.0-win32":
                        self.assertIn(why, line)

    def test_a_file_that_one_kit_lacks_is_named(self):
        lost = "prebuilt/library/std/std.rti"
        status, said = self.compare("0.1.0-win32", before=lambda kit: (kit / lost).unlink())
        self.assertEqual(status, 1, said)
        self.assertIn(lost + ": only in one kit", said)

    def test_another_text_or_recipe_is_named(self):
        for name in ("recipe.json", "source/library/core/src/lib.rt"):
            with self.subTest(name):
                status, said = self.compare("0.1.0-win32", {name: "another"})
                self.assertEqual((status, said.splitlines()[0]), (1, name + ": another text"))
        for more in ({"commit": "2" * 40}, {"library": ["core"]}, {"other": 1}, {"other": None}, {"format": True}):
            with self.subTest(more):
                status, said = self.compare("0.1.0-win32", more=more)
                self.assertEqual((status, said.splitlines()[0]), (1, "KIT.json: another " + list(more)[0]))

    def test_a_checksum_that_no_other_byte_explains_is_a_difference(self):
        rti = "prebuilt/library/std/std.rti"
        for name in ("0.1.0-linux", "0.1.0-win32"):
            with self.subTest(name):
                status, said = self.compare(name, before=lambda kit: (kit / rti).write_bytes((kit / rti).read_bytes()[:-8] + bytes(8)))
                self.assertEqual((status, said.splitlines()[0][:len(rti)]), (1, rti), said)

    def test_a_key_that_is_no_hash_is_a_difference(self):
        built_in, key = "prebuilt/checked_logic/records/built-in", b"sha256:" + sha("0.1.0-win32", 1).encode()
        status, said = self.compare("0.1.0-win32", before=lambda kit: (kit / built_in).write_bytes(
            (kit / built_in).read_bytes().replace(key, b"KEY")))
        self.assertEqual((status, said.splitlines()[0]), (1, built_in + ": other built-in modules"))

    def test_the_same_build_may_make_no_other_bytes(self):
        def other_hash(kit):
            for name in ("std.contracts", "std.contracts.records", "std.theorem"):
                path, was = kit / "prebuilt/library/std" / name, Build("0.1.0-linux", {}).wrote("std")
                path.write_bytes(path.read_bytes().replace(was.encode(), b"0" * 64).replace(bytes.fromhex(was), bytes(32)))
        status, said = self.compare("0.1.0-linux", before=other_hash)
        self.assertEqual((status, said.count("other bytes from the same build")), (1, 3), said)

    def test_a_kit_of_more_than_one_run_is_no_answer(self):
        def from_another(name, build="0.1.0-linux"):
            return lambda kit: (kit / "prebuilt" / name).write_bytes((self.second(build) / "prebuilt" / name).read_bytes())

        def another_run(kit):  # `std` read what an earlier run of `core` wrote, and that run is in the kit too
            path = kit / "prebuilt/library/std/std.contracts.records"
            old = Build("0.1.0-win32", {"core": 1}).record("core", [])
            path.write_bytes(path.read_bytes() + old.replace(Build("0.1.0-win32", {}).wrote("core").encode(), b"0" * 64))
        for why, mix in (("more than one build", from_another("library/std/std.rti")),
                         ("more than one build", from_another("library/std/std.contracts")),
                         ("more than one build", from_another("checked_logic/std.L.oantt")),
                         ("more than one build", from_another("checked_logic/records/built-in", "a third")),
                         ("name two results of core", another_run),
                         ("std.contracts is not what its records name", {"hash of std": "0" * 64}),
                         ("std.theorem is not what its records name", {"hash of std.theorem": "0" * 64})):
            with self.subTest(why):
                kit = self.second("0.1.0-win32", mix if isinstance(mix, dict) else None)
                if callable(mix):
                    mix(kit)
                for kits in ((self.first, seal(kit)), (kit, self.first)):
                    status, said, err = self.run_tool(*kits)
                    self.assertEqual((status, said), (2, ""), err)
                    self.assertIn(why, err)

    def test_a_file_that_ends_early_is_named(self):
        for name in ("library/core/core.contracts", "library/core/core.contracts.records", "checked_logic/std.L.oantt",
                     "checked_logic/records/built-in"):
            whole = (self.first / "prebuilt" / name).stat().st_size
            for size in (0, 20, 40, whole // 2, whole - 40, whole - 1):
                with self.subTest(name, size=size):
                    kit = self.second("0.1.0-win32")
                    (kit / "prebuilt" / name).write_bytes((kit / "prebuilt" / name).read_bytes()[:size])
                    status, said, err = self.run_tool(self.first, seal(kit))
                    if name.endswith(".contracts"):  # its hash is at its end, and a record names that
                        self.assertEqual((status, said), (2, ""), err)
                        self.assertIn("prebuilt/%s is not what its records name" % name, err)
                    else:
                        self.assertEqual((status, err), (1, ""), said)
                        self.assertIn("prebuilt/%s: " % name, said)

    def test_a_folder_that_is_no_whole_kit_is_no_answer(self):
        def flip(kit):
            path = kit / "prebuilt/library/std/std.rti"
            path.write_bytes(path.read_bytes()[:-1] + b"?")  # in the checksum, which the comparison leaves out

        def broken_record(kit, line):
            path = kit / "prebuilt/library/std/std.contracts.records"
            path.write_bytes(path.read_bytes() + b"\n" + line + b"\n")
            seal(kit)

        def no_compiler(kit):
            listed = json.loads((kit / "KIT.json").read_text())
            del listed["compiler_sha256"]
            (kit / "KIT.json").write_text(json.dumps(listed))

        def twice(kit, name, old, new):
            self.assertIn(old, (kit / name).read_bytes())
            (kit / name).write_bytes((kit / name).read_bytes().replace(old, new))
            if name != "KIT.json":
                seal(kit)

        def record(new):
            return lambda kit: twice(kit, "prebuilt/library/std/std.contracts.records", b'"lines":3', new)

        def one_byte(kit):  # `true` is 1 for Python, and no size
            (kit / "source/library/core/src/lib.rt").write_text("x")
            listed = json.loads((seal(kit) / "KIT.json").read_text())
            listed["files"]["source/library/core/src/lib.rt"][0] = True
            (kit / "KIT.json").write_text(json.dumps(listed))

        def outside(kit):
            (kit.parent / "outside").write_bytes(b"")
            listed = json.loads((kit / "KIT.json").read_text())
            listed["files"]["../outside"] = [0, hashlib.sha256(b"").hexdigest()]
            (kit / "KIT.json").write_text(json.dumps(listed))
        for why, damage in (("is not the file that KIT.json lists", flip),
                            ("std.rti is missing", lambda kit: (kit / "prebuilt/library/std/std.rti").unlink()),
                            ("more is not in KIT.json", lambda kit: (kit / "more").write_text("x")),
                            ("KIT.json can't be read", lambda kit: (kit / "KIT.json").unlink()),
                            ("KIT.json can't be read", lambda kit: (kit / "KIT.json").write_text("[]")),
                            ("its format is 2", lambda kit: seal(kit, {"format": 2})),
                            ("it names no compiler", lambda kit: seal(kit, {"compiler_sha256": None})),
                            ("it names no compiler", lambda kit: seal(kit, {"compiler_sha256": "0" * 63})),
                            ("it names no compiler", no_compiler),
                            ("a key is there twice", lambda kit: twice(kit, "KIT.json", b'{"format": 1,', b'{"format": 1, "commit": "2",')),
                            ("a record in another format", record(b'"lines":4,"lines":3')),
                            ("a record in another format", record(b'"lines": 3')),
                            ("source/library/core/src/lib.rt is not the file", one_byte),
                            ("its records can't be read", lambda kit: broken_record(kit, b'{"checked":x}')),
                            ("its records can't be read", lambda kit: broken_record(kit, b'{"checked":1}')),
                            ("../outside is missing", outside),
                            ("it has no result of a step", lambda kit: (shutil.rmtree(kit / "prebuilt"), seal(kit)))):
            with self.subTest(why):
                kit = seal(self.second("0.1.0-win32"))
                damage(kit)
                for kits in ((self.first, kit), (kit, self.first)):
                    status, said, err = self.run_tool(*kits)
                    self.assertEqual((status, said), (2, ""), err)
                    self.assertIn("%s is no whole proof kit: " % kit, err)
                    self.assertIn(why, err)
        self.assertEqual(self.run_tool(self.tmp / "none", self.tmp / "none")[0], 2)

    def test_a_kit_with_a_link_is_no_answer(self):
        for link in (lambda kit: (kit / "more").symlink_to(self.first, target_is_directory=True),
                     lambda kit: (kit / "recipe.json").unlink() or (kit / "recipe.json").symlink_to(self.first / "recipe.json")):
            kit = seal(self.second("0.1.0-win32"))
            try:
                link(kit)
            except OSError:
                self.skipTest("this account may make no links")
            status, said, err = self.run_tool(self.first, kit)
            self.assertEqual((status, said), (2, ""), err)
            self.assertIn(" is a link", err)


if __name__ == "__main__":
    unittest.main()
