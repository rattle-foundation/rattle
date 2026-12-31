# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A stack crate that uses other stack crates, from `pack` to a program that serves: `stack/server`,
which needs `http`, `http2`, `runtime` and `datetime`, goes into a local index, and an empty program adds it by name.

The last step builds the program and asks it over HTTP. It runs where RATTLE_COMPILER names the folder
of a built Rattle (`cargo rattle build --compiler`), and is skipped elsewhere. No test uses a network
outside this machine.

Run: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path

import test_cargo_rattle as base
from test_cargo_rattle import _cwd, run_cargo_rattle

cargo_rattle = base.cargo_rattle
STACK = Path(__file__).resolve().parents[2]
CRATES = ["http", "http2", "runtime", "datetime", "server"]  # each after what it requires
URL = "https://github.com/someone/stack/releases/download/v0.1.0/%s"
MAIN = """use http::{response::Response, router::Router};
use server::{serve, Call, Handler};

fn main() {
    let router = Router::new().route("GET", "/hello/:name", Box::new(|call: &Call| match call.param("name") {
        Some(name) => Response::text(200, &format!("hello, {name}")),
        None => Response::text(500, "no name"),
    }) as Handler);
    serve(std::net::TcpListener::bind("127.0.0.1:%d").unwrap(), router).unwrap();
}
"""


class Index(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.index, self.out = self.dir / "index", self.dir / "out"
        (self.index / "packages").mkdir(parents=True)
        self.out.mkdir()
        for name, text in (("config.json", '{"schema": 1}\n'), ("hosts.txt", "github.com\n"),
                           ("reserved.txt", "rattle\ncargo\nantt\nstd\ncore\n")):
            (self.index / name).write_text(text, encoding="utf-8", newline="\n")

    def run_in(self, folder, *argv, code=0):
        with _cwd(folder):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, code, out + err)
        return out + err

    def publish(self, folder, name):
        """pack and publish, and do by hand what the pull request on the index would: add the lines."""
        said = self.run_in(self.out, "pack", str(folder))
        archive = self.out / said.split("wrote ", 1)[1].split()[0]
        out = self.run_in(self.out, "publish", archive.name, "--index", str(self.index), "--license", "Apache-2.0",
                          "--owner", "1000001=someone", "--url", URL % archive.name)
        lines = "".join(line + "\n" for line in out.splitlines() if line.startswith('{"t"'))
        file = self.index / "packages" / name[:2] / (name + ".json")
        file.parent.mkdir(exist_ok=True)
        with open(file, "a", encoding="utf-8", newline="\n") as f:
            f.write(lines)
        return archive

    def program(self):
        self.run_in(self.dir, "new", "hello", "--no-agents")
        return self.dir / "hello"

    def manifest(self, folder):
        return json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))


class StackPackages(Index):
    def test_server_and_what_it_needs_are_added_by_name_and_the_program_serves(self):
        archives = [self.publish(STACK / name, name) for name in CRATES]
        with zipfile.ZipFile(archives[-1]) as z:
            packed = json.loads(z.read("server-0.1.0/Rattle.json"))
        self.assertNotIn("packages", packed)
        self.assertEqual(packed["requires"], {"http": "0.1.0", "http2": "0.1.0", "runtime": "0.1.0",
                                              "datetime": "0.1.0"})

        program = self.program()
        self.run_in(program, "add", "server", "--index", str(self.index))
        self.run_in(program, "add", "http", "--index", str(self.index))
        manifest = self.manifest(program)
        self.assertEqual(sorted(manifest["packages"]), sorted(CRATES))
        for name, entry in manifest["packages"].items():
            self.assertEqual(entry["sha256"], hashlib.sha256((self.out / (name + "-0.1.0.zip")).read_bytes()).hexdigest())
        self.assertEqual(manifest["crates"]["hello"]["deps"], ["std", "server", "http"])

        compiler = os.environ.get("RATTLE_COMPILER")
        if not compiler:
            self.skipTest("no RATTLE_COMPILER: the program was not built")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        for old in (program / "src").iterdir():
            old.unlink()
        (program / "src" / "main.rs").write_text(MAIN % port, encoding="utf-8")
        # The index's URL is GitHub's, and no test asks it: a build takes an archive that it has already.
        (program / "target" / "packages").mkdir(parents=True, exist_ok=True)
        for archive in archives:
            shutil.copy(archive, program / "target" / "packages")
        self.run_in(program, "build", "--offline", "--compiler", compiler)
        server = subprocess.Popen([str(program / "target" / "debug" / "hello")])
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        for _ in range(100):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/hello/stranger" % port, timeout=5) as answer:
                    self.assertEqual(answer.read(), b"hello, stranger")
                return
            except OSError:
                time.sleep(0.1)
        self.fail("the server never answered")


class UiState(Index):
    def test_ui_state_is_added_by_name_and_builds(self):
        compiler = os.environ.get("RATTLE_COMPILER")
        if not compiler:
            self.skipTest("no RATTLE_COMPILER: the program was not built")
        archives = [self.publish(STACK / folder, name)
                    for folder, name in (("foreign", "foreign"), ("ui", "ui"), ("ui-state", "ui_state"))]
        program = self.program()
        self.run_in(program, "add", "ui_state", "--index", str(self.index))
        (program / "target" / "packages").mkdir(parents=True, exist_ok=True)
        for archive in archives:
            shutil.copy(archive, program / "target" / "packages")
        self.run_in(program, "build", "--offline", "--compiler", compiler)


class Requirements(Index):
    """The rules that the one above relies on, on packages of two files."""

    def package(self, name, version="0.1.0", deps=("std",), packages=None, **more):
        folder = self.dir / "src" / (name + "-" + version)
        (folder / "src").mkdir(parents=True)
        (folder / "src" / "lib.rs").write_text("pub fn one() -> u32 { 1 }\n", encoding="utf-8")
        manifest = {"name": name, "version": version,
                    "crates": {name: {"path": ".", "deps": list(deps)}}, **more}
        if packages is not None:
            manifest["packages"] = packages
        (folder / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        return folder

    def packed(self, folder):
        self.run_in(self.out, "pack", str(folder))
        name = "-".join(folder.name.split("-")[:-1])
        with zipfile.ZipFile(self.out / (folder.name + ".zip")) as z:
            return json.loads(z.read(folder.name + "/Rattle.json"))

    def pair(self):
        self.publish(self.package("base"), "base")
        self.publish(self.package("mid", deps=["std", "base"],
                                  packages={"base": {"version": "0.1.0", "path": "../base-0.1.0"}}), "mid")

    def test_pack_takes_the_version_of_a_path_that_leads_out_and_keeps_the_rest(self):
        inside = {"version": "0.1.0", "path": "vendor/near"}
        folder = self.package("top", deps=["std", "far_more", "near"], packages={
            "far": {"version": "0.3.0", "path": "../far"}, "near": inside,
            "unused": {"version": "1.0.0", "path": "../unused"}})
        packed = self.packed(folder)
        self.assertEqual(packed["requires"], {"far": "0.3.0"})
        self.assertEqual(packed["packages"], {"near": inside})

    def test_pack_keeps_a_requirement_that_the_author_wrote(self):
        folder = self.package("top", deps=["std", "far"], requires={"far": "0.2.0"},
                              packages={"far": {"version": "0.2.5", "path": "../far"}})
        self.assertEqual(self.packed(folder)["requires"], {"far": "0.2.0"})

    def test_pack_changes_nothing_for_an_entry_that_says_more_than_a_version_and_a_path(self):
        packages = {"far": {"version": "0.1.0", "path": "../far", "features": ["x"]}}
        packed = self.packed(self.package("top", deps=["std", "far"], packages=packages))
        self.assertEqual(packed["packages"], packages)
        self.assertNotIn("requires", packed)

    def test_add_takes_the_least_version_that_is_required_and_not_the_newest(self):
        self.pair()
        self.publish(self.package("base", "0.1.1"), "base")
        program = self.program()
        self.run_in(program, "add", "mid", "--index", str(self.index))
        self.assertEqual(self.manifest(program)["packages"]["base"]["version"], "0.1.0")

    def test_add_writes_nothing_when_an_entry_that_is_there_will_not_do(self):
        self.pair()
        program = self.program()
        manifest = self.manifest(program)
        manifest["packages"] = {"base": {"version": "0.0.9", "path": "../old"}}
        (program / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        before = (program / "Rattle.json").read_bytes()
        out = self.run_in(program, "add", "mid", "--index", str(self.index), code=1)
        self.assertIn("update-conflict", out)
        self.assertEqual((program / "Rattle.json").read_bytes(), before)

    def test_add_keeps_a_folder_that_stands_in_for_a_required_package(self):
        self.pair()
        program = self.program()
        manifest = self.manifest(program)
        mine = {"version": "0.1.3", "path": "../mine"}
        manifest["packages"] = {"base": mine}
        (program / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.run_in(program, "add", "mid", "--index", str(self.index))
        self.assertEqual(self.manifest(program)["packages"]["base"], mine)

    def test_remove_takes_the_crate_out_of_deps_too(self):
        self.pair()
        program = self.program()
        self.run_in(program, "add", "mid", "--index", str(self.index))
        self.assertEqual(self.manifest(program)["crates"]["hello"]["deps"], ["std", "mid"])
        self.run_in(program, "remove", "mid")
        self.assertEqual(self.manifest(program)["crates"]["hello"]["deps"], ["std"])

    def test_remove_takes_the_crate_out_of_test_deps_too_and_keeps_the_library(self):
        self.pair()
        program = self.program()
        self.run_in(program, "add", "mid", "--index", str(self.index))
        manifest = self.manifest(program)
        manifest["crates"]["hello"]["test_deps"] = ["mid", "std"]
        (program / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.run_in(program, "remove", "mid")
        self.assertEqual(self.manifest(program)["crates"]["hello"]["test_deps"], ["std"])

    def test_remove_keeps_an_entry_that_a_listed_path_package_needs(self):
        self.pair()
        program = self.program()
        manifest = self.manifest(program)
        manifest["packages"] = {"base": {"version": "0.1.0", "path": "../src/base-0.1.0"},
                                "mid": {"version": "0.1.0", "path": "../src/mid-0.1.0"}}
        (program / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        mid = self.dir / "src" / "mid-0.1.0" / "Rattle.json"
        theirs = json.loads(mid.read_text(encoding="utf-8"))
        theirs["requires"] = {"base": "0.1.0"}
        mid.write_text(json.dumps(theirs), encoding="utf-8")
        before = (program / "Rattle.json").read_bytes()
        out = self.run_in(program, "remove", "base", code=1)
        self.assertIn("base is required by mid", out)
        self.assertEqual((program / "Rattle.json").read_bytes(), before)

    def test_add_by_url_refuses_requires_that_is_no_object(self):
        folder = self.package("top", requires=["base"])
        self.assertIn("`requires`", self.run_in(self.out, "pack", str(folder), code=1))
        with zipfile.ZipFile(self.out / "top-0.1.0.zip", "w") as archive:  # which somebody else made
            for file in sorted(folder.rglob("*")):
                if file.is_file():
                    archive.write(file, "top-0.1.0/" + file.relative_to(folder).as_posix())
        program = self.program()
        before = (program / "Rattle.json").read_bytes()
        out = self.run_in(program, "add", (self.out / "top-0.1.0.zip").as_uri(), code=1)
        self.assertIn("`requires`", out)
        self.assertEqual((program / "Rattle.json").read_bytes(), before)

    def test_publish_refuses_a_dep_that_is_no_text(self):
        for dep in (5, {"a": 1}):
            with self.subTest(dep=dep):
                folder = self.package("odd%d" % len(str(dep)), deps=["std", dep])
                self.run_in(self.out, "pack", str(folder))
                out = self.run_in(self.out, "publish", folder.name + ".zip", "--index", str(self.index),
                                  "--license", "Apache-2.0", "--owner", "1000001=someone",
                                  "--url", URL % (folder.name + ".zip"), code=1)
                self.assertIn("deps-other-package", out)

    def test_the_library_names_are_those_of_the_library(self):
        folders = (STACK.parent / "rattle" / "library").iterdir()
        names = sorted(f.name for f in folders if (f / "BUILD.bazel").exists())
        self.assertEqual(sorted(cargo_rattle._LIBRARY_CRATES), names)

    def test_a_name_of_two_characters_is_published_and_added(self):
        self.publish(self.package("ws"), "ws")
        program = self.program()
        self.run_in(program, "add", "ws", "--index", str(self.index))
        self.assertEqual(self.manifest(program)["crates"]["hello"]["deps"], ["std", "ws"])

    def test_build_refuses_a_listed_version_that_will_not_do(self):
        self.pair()
        program = self.program()
        manifest = self.manifest(program)
        manifest["packages"] = {"base": {"version": "0.0.9", "path": "../src/base-0.0.9"},
                                "mid": {"version": "0.1.0", "path": "../src/mid-0.1.0"}}
        self.package("base", "0.0.9")
        mid = self.dir / "src" / "mid-0.1.0" / "Rattle.json"
        theirs = json.loads(mid.read_text(encoding="utf-8"))
        del theirs["packages"]
        theirs["requires"] = {"base": "0.1.0"}
        mid.write_text(json.dumps(theirs), encoding="utf-8")
        (program / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        out = self.run_in(program, "build", code=1)
        self.assertIn("`mid` requires base 0.1.0", out)


if __name__ == "__main__":
    unittest.main()
