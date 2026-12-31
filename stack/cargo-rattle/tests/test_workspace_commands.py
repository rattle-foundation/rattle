# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""`build`, `check`, `run`, `test` and `clean` at the root of a workspace and with `-p`, as Cargo has them.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import _cwd, cargo_rattle


class Workspace(Base):
    def setUp(self):
        super().setUp()
        self.ws = self.work / "ws"
        write(self.ws / "Rattle.json", json.dumps({"workspace": {"members": ["app", "mathx", "textx"]}}))
        for name, root in (("app", "main.rt"), ("mathx", "lib.rt"), ("textx", "lib.rt")):
            write(self.ws / name / "src" / root, "fn main() {}\n" if root == "main.rt" else "pub fn f() {}\n")
            write(self.ws / name / "Rattle.json", json.dumps(
                {"name": name, "version": "0.1.0", "crates": {name: {"path": ".", "deps": ["std"]}}}))

    def built(self):
        """The members that the compiler ran in, in the order of the first run of each."""
        return list(dict.fromkeys(cwd.name for _, cwd in self.fake.calls))

    def command(self, *argv, folder=None, code=0):
        got, out, err = self.run_in(folder or self.ws, *argv, *(() if argv[0] == "clean" else
                                                               ("--compiler", str(self.compiler))))
        self.assertEqual(got, code, err)
        return err


class AtTheRoot(Workspace):
    def test_build_and_check_go_through_every_member(self):
        self.command("build")
        self.assertEqual(self.built(), ["app", "mathx", "textx"])
        self.fake.calls.clear()
        self.command("check")
        self.assertEqual(self.built(), ["app", "mathx", "textx"])
        for name in ("app", "mathx", "textx"):
            self.assertTrue((self.ws / name / "target").is_dir(), name)

    def test_clean_at_the_root_cleans_every_member(self):
        self.command("build")
        code, _, err = self.clean(self.ws)
        self.assertEqual(code, 0, err)
        for name in ("app", "mathx", "textx"):
            self.assertFalse((self.ws / name / "target").exists(), name)

    def test_p_picks_a_member_from_the_root_and_from_another_member(self):
        self.command("build", "-p", "mathx")
        self.assertEqual(self.built(), ["mathx"])
        self.command("build", "-p", "textx", folder=self.ws / "app")
        self.assertEqual(self.built(), ["mathx", "textx"])
        err = self.command("build", "-p", "nosuch", code=1)
        self.assertIn('no member "nosuch" in the workspace', err)
        self.fake.calls.clear()
        self.command("check", "--workspace", "--exclude", "app", folder=self.ws / "app")
        self.assertEqual(self.built(), ["mathx", "textx"])

    def test_a_member_alone_is_as_before_and_one_package_takes_its_own_name(self):
        self.command("build", folder=self.ws / "mathx")
        self.assertEqual(self.built(), ["mathx"])
        lone = self.work / "lone"
        write(lone / "src" / "lib.rt", "pub fn f() {}\n")
        write(lone / "Rattle.json", json.dumps({"name": "lone", "version": "0.1.0",
                                                "crates": {"lone": {"path": ".", "deps": ["std"]}}}))
        self.command("build", "-p", "lone", folder=lone)
        self.assertIn("lone", self.built())
        self.assertIn("is not in a workspace", self.command("build", "-p", "other", folder=lone, code=1))

    def test_run_takes_the_one_member_with_a_program(self):
        self.command("run", "-p", "mathx", code=1)
        write(self.ws / "textx" / "src" / "main.rt", "fn main() {}\n")
        self.assertIn("`run` needs one program, and the workspace has app, textx: name one with -p",
                      self.command("run", code=1))
        self.assertEqual(self.built(), [])


class GoingThrough(Workspace):
    """What `_over_members` does with the answer of each member; the command itself is a stand-in."""

    def stand_in(self, command, act, *argv):
        ran = []

        def fn(args):
            ran.append(Path.cwd().name)
            act(args, Path.cwd().name)

        with mock.patch.object(cargo_rattle, "cmd_" + command, fn):
            code, out, err = self.run_in(self.ws, command, *argv)
        return ran, code, out, err

    def test_a_member_that_ends_with_0_does_not_end_the_others(self):
        for command in ("build", "check", "test", "clean"):
            with self.subTest(command):
                for status in (0, None):
                    ran, code, _, err = self.stand_in(command, lambda args, name: sys.exit(status))
                    self.assertEqual((ran, code), (["app", "mathx", "textx"], 0), err)

    def test_the_first_failure_ends_the_command_and_names_what_did_not_run(self):
        ran, code, _, err = self.stand_in("test", lambda args, name: sys.exit(101 if name == "app" else 0))
        self.assertEqual((ran, code), (["app"], 101), err)
        self.assertIn("app failed, so these members were not run: mathx, textx", err)

    def test_no_fail_fast_goes_through_every_member_and_fails_at_the_end(self):
        ran, code, _, err = self.stand_in("test", lambda args, name: sys.exit(101 if name != "textx" else 0),
                                          "--no-fail-fast")
        self.assertEqual((ran, code), (["app", "mathx", "textx"], 101), err)
        self.assertIn("failed in these members: app, mathx", err)

    def test_each_member_gets_arguments_of_its_own(self):
        seen = []

        def act(args, name):
            seen.append((args.filter, getattr(args, "warned", False), list(args.rest)))
            args.filter, args.warned = "of " + name, True
            args.rest.append(name)

        ran, code, _, err = self.stand_in("test", act)
        self.assertEqual((len(ran), code), (3, 0), err)
        self.assertEqual(seen, [(None, False, [])] * 3)


class Answers(Workspace):
    def test_an_answer_for_one_package_is_refused_for_several(self):
        got, out, err = self.run_in(self.ws, "check", "--message-format", "json", "--compiler", str(self.compiler))
        self.assertEqual(got, 1, err)
        last = json.loads(out.splitlines()[-1])
        self.assertEqual((last["reason"], last["exit_status"]), ("check-finished", 1))
        self.assertIn("name one with -p", last["message"])
        self.assertIn("name one with -p", self.command("test", "--json", code=1))
        self.assertEqual(self.fake.calls, [])
        got, out, err = self.run_in(self.ws, "check", "--message-format", "json", "-p", "mathx",
                                    "--compiler", str(self.compiler))
        self.assertEqual((got, json.loads(out.splitlines()[-1])["exit_status"]), (0, 0), err)

    def test_a_member_of_bazel_alone_is_named(self):
        write(self.ws / "textx" / "Rattle.json", json.dumps({"name": "textx", "version": "0.1.0"}))
        err = self.command("build")
        self.assertIn("textx lists no `crates` (Bazel builds its targets), so it is left out", err)
        self.assertEqual(self.built(), ["app", "mathx"])
        err = self.command("build", "-p", "textx", code=1)
        self.assertIn("there is nothing to build", err)
        self.fake.calls.clear()
        err = self.command("test", "-p", "mathx", "-p", "textx", code=1)
        self.assertIn("textx lists no `crates`", err)
        self.assertEqual(self.built(), [])

    def test_p_is_not_passed_over_beside_a_manifest_path(self):
        err = self.command("build", "-p", "mathx", "--manifest-path", str(self.ws / "app" / "Rattle.json"), code=1)
        self.assertIn("--manifest-path names one package", err)
        self.assertEqual(self.built(), [])

    def test_what_is_for_one_package_is_refused_at_the_root(self):
        for argv in (("watch",), ("contracts",), ("strength",)):
            with self.subTest(argv):
                got, out, err = self.run_in(self.ws, *argv)
                self.assertNotEqual(got, 0, out)
                self.assertIn("is a workspace root", err + out)
                self.assertNotIn("Proved", out + err)


PROVED = {"assumed": False, "axioms": False, "alone": [], "left": [], "changed": lambda: None}


class ProveAndStatus(Workspace):
    """`prove` and `status` at the root; the command of one member is a stand-in."""

    def stand_in(self, command, act, *argv, folder=None):
        ran = []

        def fn(args):
            ran.append(Path.cwd().name)
            act(args, Path.cwd().name)

        with mock.patch.object(cargo_rattle, "cmd_" + command, fn):
            code, out, err = self.run_in(folder or self.ws, command, *argv)
        return ran, code, out, err

    def proves(self, *argv, **but):
        def act(args, name):
            how = but.get(name, PROVED)
            if isinstance(how, dict):
                args.proved_outcome = how
            elif isinstance(how, BaseException):
                raise how
            elif callable(how):
                how()
                args.proved_outcome = PROVED
        return self.stand_in("prove", act, *argv)

    def assertNotProved(self, got, status, *names):
        ran, code, out, err = got
        self.assertEqual(code, status, err)
        self.assertNotIn("Proved", out + err)
        self.assertIn("the workspace is not proved: see %s above" % ", ".join(names), err)

    def test_the_workspace_is_proved_when_every_member_is(self):
        ran, code, _, err = self.proves()
        self.assertEqual((ran, code), (["app", "mathx", "textx"], 0), err)
        self.assertIn("      Proved the workspace: app, mathx, textx\n", err)

    def test_the_last_line_says_what_the_proof_of_a_member_rests_on(self):
        ran, code, _, err = self.proves(mathx=dict(PROVED, assumed=True), textx=dict(PROVED, left=["dep"]))
        self.assertIn("mathx: proved up to assumptions (foreign functions)", err)
        self.assertIn("textx: proved without the contracts of dep", err)
        self.assertIn("Proved the workspace up to assumptions, without the contracts of dep: app", err)

    def test_a_target_that_a_member_left_out_is_named_and_the_workspace_is_not_claimed(self):
        ran, code, _, err = self.proves(mathx=dict(PROVED, not_proved=[{"kind": "program", "name": "mathx_main"}]))
        self.assertEqual(code, 0, err)
        self.assertNotIn("Proved the workspace", err)
        self.assertIn("mathx: proved, but not its program `mathx_main`", err)
        self.assertIn("      Proved app, mathx, textx, but not the whole workspace. "
                      "Not proved: program `mathx_main` of mathx\n", err)

    def test_tests_and_examples_only_limit_the_sentence_of_the_workspace(self):
        extras = [{"kind": "test", "name": "slow"}, {"kind": "example", "name": "demo"}]
        ran, code, _, err = self.proves(mathx=dict(PROVED, not_proved=extras))
        self.assertEqual(code, 0, err)
        self.assertIn("mathx: proved without its tests/ and examples/", err)
        self.assertIn("      Proved the workspace without its tests/ and examples/: app, mathx, textx\n", err)
        self.assertNotIn("slow", err)

    def test_a_folder_that_cannot_be_listed_keeps_the_workspace_from_being_claimed(self):
        ran, code, _, err = self.proves(mathx=dict(PROVED, not_proved=[{"kind": "test", "name": "tests/"}]))
        self.assertEqual(code, 0, err)
        self.assertNotIn("Proved the workspace", err)
        self.assertIn("Not proved: test `tests/` of mathx", err)

    def test_a_member_without_crates_keeps_the_workspace_from_being_claimed(self):
        write(self.ws / "old/Rattle.json", json.dumps({"name": "old", "version": "0.1.0"}))
        write(self.ws / "Rattle.json", json.dumps({"workspace": {"members": ["app", "mathx", "textx", "old"]}}))
        ran, code, _, err = self.proves()
        self.assertEqual(code, 0, err)
        self.assertNotIn("Proved the workspace", err)
        self.assertIn("but not the whole workspace. Not proved: all of old, which lists no `crates`\n", err)

    def test_a_failed_member_leaves_the_workspace_not_proved_and_the_others_run(self):
        for how, status in ((SystemExit(101), 101), (SystemExit("cargo rattle: no"), 1)):
            got = self.proves(app=how)
            self.assertEqual(got[0], ["app", "mathx", "textx"])
            self.assertNotProved(got, status, "app")
            self.assertIn("mathx: proved", got[3])

    def test_a_member_that_ends_with_no_proof_and_status_0_is_not_proved(self):
        for how in (None, SystemExit(0), SystemExit(None)):
            self.assertNotProved(self.proves(mathx=how), 1, "mathx")

    def test_a_source_that_changes_while_the_rest_is_proved_leaves_the_workspace_not_proved(self):
        source = self.ws / "mathx/src/lib.rt"
        was = source.read_bytes()
        got = self.proves(app=dict(PROVED, changed=lambda: None if source.read_bytes() == was else "it changed"),
                          textx=lambda: source.write_bytes(was + b"\n"))
        self.assertNotProved(got, 1, "app")
        self.assertIn("app: proved, but then it changed: prove again", got[3])

    def test_a_member_that_is_added_while_the_others_are_proved_was_not_asked(self):
        def add():
            write(self.ws / "late/Rattle.json", json.dumps({"name": "late", "version": "0.1.0", "crates": {
                "late": {"path": ".", "deps": ["std"]}}}))
            write(self.ws / "late/src/lib.rt", "")
            write(self.ws / "Rattle.json",
                  json.dumps({"workspace": {"members": ["app", "mathx", "textx", "late"]}}))

        got = self.proves(textx=add)
        self.assertNotProved(got, 1, "late")

    def test_an_interrupt_stops_and_the_rest_is_not_run(self):
        for how in (SystemExit(130), KeyboardInterrupt()):
            got = self.proves(mathx=how)
            self.assertEqual(got[0], ["app", "mathx"])
            self.assertNotProved(got, 130, "mathx", "textx")
            self.assertIn("textx: not run", got[3])

    def test_an_excluded_member_leaves_the_workspace_not_proved(self):
        got = self.proves("--workspace", "--exclude", "textx")
        self.assertEqual(got[0], ["app", "mathx"])
        self.assertNotProved(got, 1, "textx")

    def test_every_member_is_proved_not_only_the_default_ones(self):
        write(self.ws / "Rattle.json", json.dumps({"workspace": {"members": ["app", "mathx", "textx"],
                                                                "default-members": ["app"]}}))
        ran, code, _, err = self.proves()
        self.assertEqual((ran, code), (["app", "mathx", "textx"], 0), err)

    def test_p_proves_one_member_and_claims_nothing_of_the_workspace(self):
        ran, code, out, err = self.proves("-p", "mathx")
        self.assertEqual((ran, code), (["mathx"], 0), err)
        self.assertNotIn("Proved", out + err)
        self.assertIn("not the workspace: nothing is said of app, textx", err)
        self.assertLess(err.index("app: not asked for"), err.index("mathx: proved"))

    def test_a_failed_p_names_only_what_was_asked_for(self):
        got = self.proves("-p", "mathx", mathx=SystemExit(101))
        self.assertNotProved(got, 101, "mathx")

    def test_p_in_a_member_keeps_its_meaning_for_prove(self):
        seen = []
        ran, code, _, err = self.stand_in("prove", lambda args, name: seen.append(args.package), "-p", "mathx",
                                          folder=self.ws / "app")
        self.assertEqual((ran, code, seen), (["app"], 0, [["mathx"]]), err)

    def test_what_writes_for_one_package_is_refused_for_several(self):
        for argv, why in ((("--fill",), "--fill writes for one package"),
                          (("--keep-proved", "kept"), "--keep-proved writes for one package"),
                          (("--message-format", "json"), "name one with -p")):
            ran, code, out, err = self.proves(*argv)
            self.assertEqual((ran, code), ([], 1), err)
            self.assertIn(why, out + err)
        self.assertEqual(json.loads(out.splitlines()[-1])["verdict"], "failed")

    def test_json_does_not_give_the_verdict_of_one_member_for_an_excluded_rest(self):
        ran, code, out, err = self.proves("--workspace", "--exclude", "textx", "--exclude", "mathx",
                                          "--message-format", "json")
        self.assertEqual((ran, code), ([], 1), err)
        self.assertEqual(json.loads(out.splitlines()[-1])["verdict"], "failed")

    def test_status_answers_for_every_member_also_after_one_that_failed(self):
        def act(args, name):
            if name == "app":
                sys.exit("cargo rattle: broken")
        ran, code, _, err = self.stand_in("status", act)
        self.assertEqual((ran, code), (["app", "mathx", "textx"], 1), err)
        self.assertEqual(self.stand_in("status", lambda args, name: None, "-p", "textx")[:2], (["textx"], 0))


class FoldersThatCannotBeRead(Workspace):
    def test_the_command_itself_says_what_is_wrong_with_the_folder(self):
        ran = []

        def gone(*_):
            raise FileNotFoundError("deleted")

        for name, where in (("package_root", cargo_rattle), ("cwd", cargo_rattle.Path)):
            with self.subTest(name), mock.patch.object(cargo_rattle, "cmd_prove", lambda args: ran.append(name)):
                with _cwd(self.ws), mock.patch.object(where, name, gone), \
                        mock.patch.object(cargo_rattle, "read_config", lambda *_: {"alias": {}}), \
                        mock.patch.object(cargo_rattle, "refuse_two_compilers", lambda *_: None):
                    code = run_over("prove")
                self.assertEqual(code, 0)
        self.assertEqual(ran, ["package_root", "cwd"])


def run_over(command):
    args = argparse.Namespace(cmd=command, fn=cargo_rattle.cmd_prove, workspace=False, package=[], exclude=[],
                              manifest_path=None, message_format="human", check_kit=False)
    cargo_rattle._over_members(args)
    return 0


class RunAnExample(Workspace):
    def test_run_example_takes_the_member_that_has_it(self):
        write(self.ws / "mathx/examples/demo.rt", "fn main() {}\n")
        ran = []

        def fn(args):
            ran.append(Path.cwd().name)

        with mock.patch.object(cargo_rattle, "cmd_run", fn):
            code, _, err = self.run_in(self.ws, "run", "--example", "demo")
        self.assertEqual((ran, code), (["mathx"], 0), err)


class InstallAPackage(Base):
    def test_install_path_builds_a_package_for_release_and_puts_it_in_bin(self):
        folder = self.work / "hello"
        write(folder / "src" / "main.rt", "fn main() {}\n")
        write(folder / "Rattle.json", json.dumps({"name": "hello", "version": "0.1.0",
                                                  "crates": {"hello": {"path": ".", "deps": ["std"]}}}))
        root = self.tmp / "root"
        code, out, err = self.run_in(self.work, "install", "--path", "hello", "--root", str(root),
                                     "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertIn("-O3", self.fake.commands("build")[-1])
        self.assertTrue((root / "bin" / "hello").is_file())
        self.assertIn("installed hello into", out)
        code, out, _ = self.run_in(self.work, "install", "--list", "--root", str(root))
        self.assertIn("hello v0.1.0", out)
        code, _, err = self.run_in(self.work, "uninstall", "hello", "--root", str(root))
        self.assertEqual(code, 0, err)
        self.assertFalse((root / "bin" / "hello").exists())

    def test_a_program_of_windows_is_installed_with_its_exe(self):
        folder = self.work / "hello"
        write(folder / "src" / "main.rt", "fn main() {}\n")
        write(folder / "Rattle.json", json.dumps({"name": "hello", "version": "0.1.0",
                                                  "crates": {"hello": {"path": ".", "deps": ["std"]}}}))
        built = self.tmp / "hello.exe"
        write(built, "MZ")
        root = self.tmp / "root"
        with mock.patch.object(cargo_rattle, "_build_to_install", lambda args, folder: (built, "hello")):
            code, _, err = self.run_in(self.work, "install", "--path", "hello", "--root", str(root))
        self.assertEqual(code, 0, err)
        self.assertEqual([p.name for p in (root / "bin").iterdir()], ["hello.exe"])
        code, _, err = self.run_in(self.work, "uninstall", "hello", "--root", str(root))
        self.assertEqual(code, 0, err)
        self.assertEqual(list((root / "bin").iterdir()), [])

    def test_a_library_is_said_to_have_nothing_to_install(self):
        folder = self.work / "onlylib"
        write(folder / "src" / "lib.rt", "pub fn f() {}\n")
        write(folder / "Rattle.json", json.dumps({"name": "onlylib", "version": "0.1.0",
                                                  "crates": {"onlylib": {"path": ".", "deps": ["std"]}}}))
        code, _, err = self.run_in(self.work, "install", "--path", "onlylib", "--root", str(self.tmp / "root"),
                                   "--compiler", str(self.compiler))
        self.assertEqual(code, 1, err)
        self.assertIn("a package with no program cannot be installed", err)
        for name in ("a", "b"):
            write(folder / name / "src" / "main.rt", "fn main() {}\n")
        write(folder / "Rattle.json", json.dumps({"name": "onlylib", "version": "0.1.0", "crates": {
            "a": {"path": "a", "deps": ["std"]}, "b": {"path": "b", "deps": ["std"]}}}))
        code, _, err = self.run_in(self.work, "install", "--path", "onlylib", "--root", str(self.tmp / "root"),
                                   "--compiler", str(self.compiler))
        self.assertIn("`cargo rattle install` could not determine which program to install", err)


class SrcBin(Base):
    def test_a_program_in_src_bin_is_said_to_be_not_built(self):
        folder = self.work / "hello"
        write(folder / "src" / "main.rt", "fn main() {}\n")
        write(folder / "src" / "bin" / "two.rt", "fn main() {}\n")
        write(folder / "Rattle.json", json.dumps({"name": "hello", "version": "0.1.0",
                                                  "crates": {"hello": {"path": ".", "deps": ["std"]}}}))
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertIn("warning: src/bin/two.rt is not built", err)
        self.assertIn('move it to two/src/main.rt and add "two": {"path": "two", "deps": ["std"]} to `crates`', err)
        for command in ("check", "test"):
            code, _, err = self.run_in(folder, command, "--compiler", str(self.compiler))
            self.assertIn("warning: src/bin/two.rt is not built", err, command)

    def test_a_folder_of_src_bin_is_named_by_its_folder(self):
        folder = self.work / "hello"
        write(folder / "src" / "main.rt", "fn main() {}\n")
        write(folder / "src" / "bin" / "my-tool" / "main.rt", "fn main() {}\n")
        write(folder / "Rattle.json", json.dumps({"name": "hello", "version": "0.1.0",
                                                  "crates": {"hello": {"path": ".", "deps": ["std"]}}}))
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertIn('move it to my_tool/src/main.rt and add "my_tool": {"path": "my_tool"', err)


if __name__ == "__main__":
    unittest.main()
