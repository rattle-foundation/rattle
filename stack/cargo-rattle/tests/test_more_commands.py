# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`locate-project`, `build --message-format json`, and `bench` and `doc` at the root of a workspace."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import cargo_rattle
from test_workspace_commands import Workspace


class LocateProject(Workspace):
    def located(self, folder, *argv):
        code, out, err = self.run_in(folder, "locate-project", *argv)
        self.assertEqual(code, 0, err)
        return out

    def test_the_nearest_manifest_as_cargo_writes_it(self):
        out = self.located(self.ws / "mathx/src")
        self.assertEqual(json.loads(out), {"root": str(self.ws.resolve() / "mathx/Rattle.json")})
        self.assertEqual(self.located(self.ws / "mathx", "--message-format", "plain"),
                         "%s\n" % (self.ws.resolve() / "mathx/Rattle.json"))

    def test_workspace_gives_the_root(self):
        for folder in (self.ws / "mathx", self.ws):
            out = self.located(folder, "--workspace", "--message-format", "plain")
            self.assertEqual(out, "%s\n" % (self.ws.resolve() / "Rattle.json"))

    def test_outside_a_package_it_fails(self):
        code, out, err = self.run_in(self.work, "locate-project")
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn("Rattle.json", err)


class BuildAsJson(Base):
    def built(self, folder, *argv):
        code, out, err = self.build(folder, "--message-format", "json", *argv)
        return code, [json.loads(line) for line in out.splitlines()], err

    def test_each_program_and_the_end(self):
        folder = self.project()
        code, lines, err = self.built(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual([line["reason"] for line in lines], ["compiler-artifact", "build-finished"])
        self.assertEqual(lines[0]["target"], {"name": "hello", "kind": ["bin"]})
        self.assertEqual(Path(lines[0]["executable"]), folder.resolve() / "target/debug/hello")
        self.assertIs(lines[1]["success"], True)

    def test_a_build_that_fails_says_so_in_its_last_line(self):
        folder = self.project()
        self.fake.fail_on = "build"
        code, lines, err = self.built(folder)
        self.assertNotEqual(code, 0, err)
        self.assertEqual(lines, [{"reason": "build-finished", "success": False}])

    def test_a_build_that_stops_before_the_compiler_says_so_too(self):
        folder = self.project()
        code, lines, err = self.built(folder, "--bin", "nothing")
        self.assertEqual(code, 1, err)
        self.assertEqual(lines, [{"reason": "build-finished", "success": False}])


class AtTheRoot(Workspace):
    def ran(self, command, *argv):
        seen = []
        with mock.patch.object(cargo_rattle, "cmd_" + command, lambda args: seen.append(Path.cwd().name)):
            code, _, err = self.run_in(self.ws, command, *argv)
        return code, seen, err

    def test_bench_and_doc_go_through_the_members(self):
        for command in ("bench", "doc"):
            with self.subTest(command):
                code, seen, err = self.ran(command)
                self.assertEqual((code, seen), (0, ["app", "mathx", "textx"]), err)
                code, seen, err = self.ran(command, "-p", "mathx")
                self.assertEqual((code, seen), (0, ["mathx"]), err)


if __name__ == "__main__":
    unittest.main()
