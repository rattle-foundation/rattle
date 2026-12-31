# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`prove --recheck` with a kit that came from a stranger: a recipe that does not make every result of the
library again, from the kit's texts and the results of earlier steps, is refused before the first step.

Run: python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import cargo_rattle
from test_prove import LIB_DEPS, REAL, ProveBase, seal

BIN = "bazel-out/k8-fastbuild/bin/"
CHECKED = BIN + "bazel/checked_logic"
CHECKED_LINUX = BIN + "bazel/checked_linux_logic"


def result(crate, ext):
    return "%slibrary/%s/%s.%s" % (BIN, crate, crate, ext)


def replayed(recipe):
    """RECIPE, a stand-in's, with the steps that the Bazel rules make: both logics, and for each crate of the
    library its interface, bodies, contracts, theorem and typing."""
    logic = {s["label"].rpartition(":")[2]: s for s in recipe if s["mnemonic"] == "RattleLogic"}
    steps = []
    for name, copy_from in (("checked_logic", None), ("checked_linux_logic", CHECKED)):
        step = logic[name]
        args = [BIN + "bazel/" + a if a.endswith(".hashes") else a for a in step["args"]]
        steps.append(dict(step, args=args + ["--output", BIN + "bazel/" + name], copy_from=copy_from,
                          writes=[BIN + "bazel/" + name]))
    done = []
    for name in ("core", "os", "access", "global", "alloc", "heap", "std"):
        root = "library/%s/src/lib.rt" % name
        deps = LIB_DEPS[name]
        ifaces = [w for d in deps for w in ("--interface", result(d, "rti"))]
        below = [w for d in deps for w in ("--contracts", result(d, "contracts"))]
        logic_words = ["--logic-hashes", BIN + "bazel/logic.hashes", "--logic", "std=antt/lib/src",
                       "--logic", "native=antt/lib/native/src", "--checked-logic", CHECKED]

        def step(kind, args, exts):
            steps.append({"label": "//library/%s:%s" % (name, name), "mnemonic": "Rattle" + kind.title(),
                          "args": [kind, "--crate-name", name] + args, "copy_from": None,
                          "writes": [result(name, e) for e in exts]})
        step("interface", ["--output", result(name, "rti")] + ifaces + ["--codegen-output", result(name, "rtc"), root],
             ["rti", "rtc"])
        step("bodies", ["--output", result(name, "rtb")] + ifaces + ["--export-output", result(name, "rtg"), root],
             ["rtb", "rtg"])
        step("contracts", ["--output", result(name, "contracts")] + logic_words + ifaces + below
             + ["--antt", "Lib.antt=library/%s/specs/Lib.antt" % name, "--untracked", root],
             ["contracts", "contracts.below", "contracts.layouts", "contracts.records"])
        step("theorem", ["--output", result(name, "theorem"), "--max-type-depth", "2"] + logic_words + ifaces + below
             + ["--contracts", result(name, "contracts")] + (["--unproved-module", "mem-unproved"] if name == "core" else [])
             + ["--sliced", "--then-typing", "--untracked", root], ["theorem"])
        step("typing", ["--output", result(name, "typing")] + logic_words + below + [result(name, "theorem"), "--sliced"],
             ["typing"])
        done.append(name)
    return steps


class Recheck(ProveBase):
    """`--recheck` trusts no result of the kit, so a recipe that does not make each of them again is refused."""

    windows = os.name == "nt"  # so that no test here needs the right to make a link

    def setUp(self):
        super().setUp()
        self.recipe = replayed(json.loads((self.kit / "recipe.json").read_text()))
        write(self.kit / "source/library/core/src/lib.rt", "fn f() {}\n")

        def in_its_folder(command, cwd, env, what):
            """As the stand-in, for a step that names its results from its own folder, and for the logic's folder."""
            words = [str(Path(cwd) / w) if at and command[at - 1] in ("--output", "--codegen-output", "--export-output")
                     else w for at, w in enumerate(command)]
            if command[1] == "logic":
                Path(words[words.index("--output") + 1]).mkdir(parents=True, exist_ok=True)
                self.exec.calls.append((words, Path(cwd)))
                return 0, "", ""
            return self.exec(words, cwd, env, what)
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", in_its_folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def recheck(self, recipe):
        write(self.kit / "recipe.json", json.dumps(recipe))
        seal(self.compiler)
        self.exec.calls.clear()
        return self.prove(self.package(self.work / "p", {"sift": ("lib", ["std"], {})}), "--recheck")

    def step(self, recipe, crate, kind):
        return next(s for s in recipe if s["args"][0] == kind and s["label"].endswith(":" + crate))

    def test_a_note_beside_the_proofs_is_left_out_as_in_any_proof(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {"proofs/AGENTS.md": "x", "specs/Later.antt.later": "x"})})
        write(self.kit / "recipe.json", json.dumps(self.recipe))
        seal(self.compiler)
        self.exec.calls.clear()
        status, _, err = self.prove(pkg, "--recheck")
        self.assertEqual(status, 0, err)
        self.assertIn("rechecked from its texts", err)
        lines = [line for line in err.splitlines() if line.startswith("note: ") and ".antt file, so" in line]
        self.assertEqual(len(lines), 1, err)
        self.assertIn("Later.antt.later", lines[0])

    def short(self, windows, now, most):
        self.memory.return_value = (now, most)
        package = self.work / "p"
        if not package.exists():
            self.package(package, {"sift": ("lib", ["std"], {})})
            write(self.kit / "recipe.json", json.dumps(self.recipe))
            seal(self.compiler)
        self.exec.calls.clear()
        if windows is None:  # this system, so that the steps can run
            return self.prove(package, "--recheck", "--message-format", "json")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):  # the check comes before the compiler is looked for
            return self.prove(package, "--recheck")

    def test_short_of_memory_it_says_so_and_goes_on(self):
        for most in (None, 1 << 40):  # a page file that Windows manages, and swap enough
            status, out, err = self.short(None, 6 << 30, most)
            self.assertEqual(status, 0, err)
            self.assertTrue(self.exec.calls)
            self.assertIn("and only 6.0 GB are free now: the computer may become slow", err)
            first = json.loads(out.splitlines()[0])
            self.assertEqual((first["reason"], first["free"]), ("low-memory", 6 << 30))
            self.assertIn(first["message"], err)

    def test_a_plain_prove_is_not_called_light_where_its_tables_take_memory(self):
        for why, said in ((None, True), ("the disk has less than 8.6 GB free", False)):
            with mock.patch.object(cargo_rattle, "_tables_in_memory", return_value=why):
                _, _, err = self.short(None, 6 << 30, None)
            self.assertEqual("needs far less" in err, said, err)

    def test_with_no_way_past_it_starts_nothing(self):
        for windows, need in ((True, 13), (False, 10)):
            status, _, err = self.short(windows, 6 << 30, 8 << 30)
            self.assertEqual((status, self.exec.calls), (1, []), err)
            self.assertIn("needs about %d GB" % need, err)
            self.assertIn("this computer can give it 8.0 GB at most", err)
            self.assertEqual("page file" in err, windows, err)

    def test_how_far_the_page_files_may_grow(self):
        for files, most in ((["C:\\pagefile.sys 16384 16384"], 16 << 30), (["C:\\pagefile.sys 1024 2048", "D:\\pagefile.sys 0 0"], None),
                            (["?:\\pagefile.sys"], None), (["c:\\pagefile.sys 0 0"], None), ([], 0), ([""], 0)):
            registry = mock.MagicMock()
            registry.QueryValueEx.return_value = (files, 7)
            with mock.patch.dict(sys.modules, {"winreg": registry}):
                self.assertEqual(cargo_rattle._windows_page_file_most(), most, files)

    def test_a_fixed_page_file_counts_what_it_may_still_grow(self):
        status = mock.Mock(total=16 << 30, most=20 << 30, to_commit=6 << 30)
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                mock.patch.object(cargo_rattle, "_windows_memory_status", return_value=status), \
                mock.patch.object(cargo_rattle, "_windows_page_file_most", return_value=8 << 30):
            self.assertEqual(self.real_memory(), (6 << 30, 10 << 30))

    def test_on_linux_swap_counts_and_a_hard_limit_bounds(self):
        files = {"/proc/meminfo": b"MemAvailable: 4194304 kB\nSwapFree: 2097152 kB\n"}

        def read(path, mode="r"):
            if path not in files:
                raise FileNotFoundError(path)
            return io.BytesIO(files[path])

        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), mock.patch.object(cargo_rattle, "open", read, create=True):
            self.assertEqual(self.real_memory(), (4 << 30, 6 << 30))
            files["/sys/fs/cgroup/memory.max"] = b"%d\n" % (5 << 30)
            self.assertEqual(self.real_memory()[1], 5 << 30)

    def test_a_recipe_with_every_step_is_replayed(self):
        status, _, err = self.recheck(self.recipe)
        self.assertEqual(status, 0, err)
        self.assertIn("rechecked from its texts", err)
        self.assertEqual(len(self.exec.calls), len(self.recipe) + 5)

    @unittest.skipUnless(os.name == "nt", "the other systems let each account make a link")
    def test_on_windows_the_sources_are_copied(self):
        with mock.patch.object(os, "symlink", side_effect=OSError(1314, "A required privilege is not held by the client")):
            self.test_a_recipe_with_every_step_is_replayed()

    def test_a_copy_of_what_is_read_only_can_be_written_and_removed(self):
        """Else a `--recheck` with a read-only kit leaves files that stop each later `prove`, also one that is killed after its first file."""
        source, dest = self.work / "source", self.work / "copy"
        write(source / "deep/lib.rt", "fn f() {}\n")
        was = {path: path.stat().st_mode for path in (source / "deep/lib.rt", source / "deep", source)}
        for path in was:
            os.chmod(path, 0o555 if path.is_dir() else 0o444)
        copied = []

        def copy(was, now):
            shutil_copyfile(was, now)
            copied.append([path.stat().st_mode & 0o200 for path in (Path(now), *Path(now).parents) if dest in (path, *path.parents)])
        shutil_copyfile = shutil.copyfile
        try:
            with mock.patch.object(shutil, "copyfile", copy):
                cargo_rattle._copy_to_write(source, dest)
        finally:
            for path, mode in reversed(was.items()):
                os.chmod(path, mode)
        self.assertEqual(copied, [[0o200] * 3])
        for path in (dest, dest / "deep", dest / "deep/lib.rt"):
            self.assertTrue(path.stat().st_mode & 0o200, path)
        self.assertEqual((dest / "deep/lib.rt").read_bytes(), (source / "deep/lib.rt").read_bytes())
        shutil.rmtree(dest)
        self.assertFalse(dest.exists())

    def test_a_copy_that_would_lack_something_is_an_error(self):
        write(self.work / "source/lib.rt", "fn f() {}\n")
        for source in ("source/lib.rt", "gone"):
            with self.subTest(source), self.assertRaises(OSError):
                cargo_rattle._copy_to_write(self.work / source, self.work / "copy")

    def test_a_recipe_that_leaves_a_result_unchecked_is_refused_before_any_step(self):
        kept = "prebuilt/library/std/std.contracts"  # a file of the kit in the place of what a step makes

        def without(crate, kind):
            return lambda r: r.remove(self.step(r, crate, kind))

        def more(crate, kind, *words):
            return lambda r: self.step(r, crate, kind)["args"].extend(words)

        def swap(crate, kind, old, new):
            def change(r):
                args = self.step(r, crate, kind)["args"]
                args[args.index(old)] = new
            return change

        def also_writes(crate, kind, path):
            return lambda r: self.step(r, crate, kind)["writes"].append(path)

        def copy(crate, kind, path):
            return lambda r: self.step(r, crate, kind).update(copy_from=path)

        def late(r):
            step = self.step(r, "core", "contracts")
            r.remove(step)
            r.append(step)

        def renamed(r):
            self.step(r, "std", "theorem")["mnemonic"] = "RattleTyping"

        changes = {
            "no contracts step": without("core", "contracts"), "no theorem step": without("core", "theorem"),
            "no typing step": without("std", "typing"), "no bodies step": without("heap", "bodies"),
            "a crate that is not proved": more("core", "theorem", "--unproved"),
            "casts that no proof covers": more("core", "contracts", "--lossy-casts", "core"),
            "a part of the theorem": more("core", "theorem", "--only", "f"),
            "an axiom": more("core", "theorem", "--axiom", "Prim.Axiom.lem"),
            "the tests' theorem in its place": more("core", "theorem", "--tests"),
            "contracts of the kit": swap("std", "theorem", result("std", "contracts"), kept),
            "a theorem of the kit": swap("core", "typing", result("core", "theorem"), "library/core/core.theorem"),
            "a logic of the kit": swap("core", "theorem", CHECKED, "prebuilt/checked_logic"),
            "an output elsewhere": swap("core", "theorem", result("core", "theorem"), BIN + "library/core/other.theorem"),
            "another crate's name": swap("core", "theorem", "core", "os"),
            "a copy in a proof step": copy("core", "theorem", "library/core"),
            "a logic copied from the texts": lambda r: r[1].update(copy_from="antt/lib"),
            "a logic copied from no step": lambda r: r[0].update(copy_from=CHECKED),
            "a result written twice": also_writes("os", "theorem", result("core", "theorem")),
            "a write into the checked logic": also_writes("core", "theorem", CHECKED + "/x"),
            "a write into the texts": also_writes("core", "theorem", "library/core/src/new.rt"),
            "contracts used before they are made": late,
            "a step under another name": renamed,
        }
        for what, change in changes.items():
            with self.subTest(what):
                recipe = json.loads(json.dumps(self.recipe))
                change(recipe)
                status, _, err = self.recheck(recipe)
                self.assertNotEqual(status, 0, err)
                self.assertIn("the recipe of the proof kit", err)
                self.assertNotIn("Proved", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.exec.calls, [])

    def test_a_recipe_with_other_options_than_the_rules_give_is_refused_before_any_step(self):
        """Each of these has every step, from the kit's texts and the results of earlier steps, as the check of the
        results sees it, and still proves less than the rules do (or another crate's text)."""
        def args(r, crate, kind):
            return self.step(r, crate, kind)["args"]

        def drop(crate, kind, word):
            def change(r):
                a = args(r, crate, kind)
                del a[a.index(word):a.index(word) + 2]
            return change

        def set_to(crate, kind, word, value):
            def change(r):
                a = args(r, crate, kind)
                a[a.index(word) + 1] = value
            return change

        def swap(crate, kind, old, new):
            def change(r):
                a = args(r, crate, kind)
                a[a.index(old)] = new
            return change

        def more(crate, kind, *words):
            return lambda r: args(r, crate, kind).extend(words)

        def extra_interface(r):
            step = json.loads(json.dumps(self.step(r, "core", "interface")))
            other = BIN + "library/core/other"
            step["args"] = [other + ".rti" if w == result("core", "rti") else other + ".rtc" if w == result("core", "rtc")
                            else w for w in step["args"]]
            step["writes"] = [other + ".rti", other + ".rtc"]
            r.insert(r.index(self.step(r, "core", "interface")) + 1, step)
            swap("os", "theorem", result("core", "rti"), other + ".rti")(r)

        def tests_flag(r):
            self.step(r, "core", "theorem")["label"] = "//library/core:core.tests"

        changes = {
            "an unproved module that no BUILD.bazel names": set_to("core", "theorem", "--unproved-module", "core"),
            "another crate's unproved module": set_to("core", "theorem", "--unproved-module", "error-unproved"),
            "an unproved module of a crate that has none": more("os", "theorem", "--unproved-module", "mem-unproved"),
            "a type depth that is no number": set_to("core", "theorem", "--max-type-depth", "-1"),
            "another type depth than the other steps": more("core", "contracts", "--max-type-depth", "1"),
            "no contracts of its own in the theorem": drop("core", "theorem", "--contracts"),
            "its own contracts in the typing": more("std", "typing", "--contracts", result("std", "contracts")),
            "no logic hashes": drop("core", "theorem", "--logic-hashes"),
            "no logic": drop("core", "theorem", "--logic"),
            "no checked logic": drop("os", "contracts", "--checked-logic"),
            "no interface in the bodies": drop("std", "bodies", "--interface"),
            "no contracts of a dependency in the typing": drop("std", "typing", "--contracts"),
            "no contracts of a dependency in the contracts": drop("std", "contracts", "--contracts"),
            "the interface of another crate": swap("std", "theorem", result("core", "rti"), result("os", "rti")),
            "the contracts of another crate": swap("std", "theorem", result("core", "contracts"), result("os", "contracts")),
            "the text of another crate": swap("std", "theorem", "library/std/src/lib.rt", "library/core/src/lib.rt"),
            "the specs of another crate": swap("core", "contracts", "Lib.antt=library/core/specs/Lib.antt", "Lib.antt=library/os/specs/Lib.antt"),
            "a logic text that the logic steps do not check": more("core", "theorem", "--logic", "evil=library/core/src"),
            "an interface that a result of another step replaces": extra_interface,
            "a label that says tests, and no --tests": tests_flag,
            "a crate that is not of the library": more("core", "theorem", "--crate-name", "zz"),
        }
        for what, change in changes.items():
            with self.subTest(what):
                recipe = json.loads(json.dumps(self.recipe))
                change(recipe)
                status, _, err = self.recheck(recipe)
                self.assertNotEqual(status, 0, err)
                self.assertIn("the recipe of the proof kit", err)
                self.assertNotIn("Proved", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.exec.calls, [])


@REAL
class RealRecipe(unittest.TestCase):
    def test_the_recipe_of_the_package_makes_every_result(self):
        compiler = cargo_rattle._named_compiler(os.environ["RATTLE_COMPILER"], "$RATTLE_COMPILER")
        cargo_rattle.Kit.load(compiler).check_replay()


LIBRARY = Path(__file__).resolve().parents[3] / "rattle" / "library"
CRATES = ("core", "os", "access", "global", "alloc", "heap", "std")


@unittest.skipUnless((LIBRARY / "core" / "BUILD.bazel").is_file(), "needs rattle/library of the repository")
class UnprovedModules(unittest.TestCase):
    def test_each_crate_may_leave_out_what_its_build_file_leaves_out(self):
        table = cargo_rattle._RECIPE_UNPROVED
        self.assertLessEqual(set(table), set(CRATES))
        for crate in CRATES:
            text = (LIBRARY / crate / "BUILD.bazel").read_text(encoding="utf-8")
            lists = re.findall(r"\bunproved\s*=\s*\[(.*?)\]", text, re.S)
            self.assertLessEqual(len(lists), 1, crate)
            named = sorted(re.findall(r'"([^"]+)"', lists[0])) if lists else []
            self.assertEqual(sorted(table.get(crate, ())), named, crate)


if __name__ == "__main__":
    unittest.main()
