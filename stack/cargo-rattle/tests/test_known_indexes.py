# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the choice of an index: `add`, `search` and `update` have no default index. Without
a choice they say which indexes are known, that others run them, the exact command, and the
line that chooses for good; a choice (`--index NAME`, `--registry NAME`, or `registry.default`
in the settings) is used without another word. No test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import io
import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex, entry

MARACA = "https://maraca.dev/rattle-index/"


class Served:
    """`fetch` for tests: the files of a FakeIndex, as an https:// address serves them."""

    def __init__(self, folder, base=MARACA, search=None):
        self.folder, self.base, self.search, self.asked = Path(folder), base, search, []

    def __call__(self, url, most, missing_ok=False):
        self.asked.append(url)
        assert url.startswith(self.base), "asked another address: %s" % url
        rel = url[len(self.base):]
        if rel == "search.json" and self.search is not None:
            return self.search
        if rel == "config.json":
            return b'{"schema": 1}'
        path = self.folder / rel
        return path.read_bytes() if path.is_file() else None


class KnownIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.home = self.top / "home"
        self.prog = self.top / "work" / "prog"
        self.home.mkdir()
        self.prog.mkdir(parents=True)
        home = mock.patch.object(cargo_rattle, "_home", lambda: self.home)
        home.start()
        self.addCleanup(home.stop)
        self.index = FakeIndex(self.top / "index")
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}})
        self.manifest = self.prog / "Rattle.json"

    def run_in(self, *argv, code=0, serve=None):
        served = serve or Served(self.index.folder)
        with mock.patch.object(cargo_rattle, "fetch", served), _cwd(self.prog):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, code, out + err)
        return out, err, served

    def settings(self, folder, text):
        (folder / ".rattle").mkdir(exist_ok=True)
        (folder / ".rattle" / "config.toml").write_text(text, encoding="utf-8")

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"]

    # --- no choice: no default

    def test_the_table_has_maraca_with_an_https_address(self):
        names = [name for name, _address, _who in cargo_rattle.KNOWN_INDEXES]
        self.assertEqual(names[0], "maraca")
        self.assertEqual(cargo_rattle.known_index("maraca"), MARACA)
        self.assertEqual(cargo_rattle.known_index("den"), "https://den.rattle.fast/rattle-index/")
        self.assertEqual(len(names), len(set(names)))
        for _name, address, who in cargo_rattle.KNOWN_INDEXES:
            self.assertTrue(address.startswith("https://") and address.endswith("/"))
            self.assertTrue(who)

    def test_add_without_a_choice_says_what_is_known_and_what_to_type_and_asks_nobody(self):
        _, err, served = self.run_in("add", "tiny", code=1)
        self.assertEqual(served.asked, [])  # no address was asked: there is no default
        self.assertIn("refused (index-none)", err)
        self.assertIn("no default", err)
        self.assertIn("maraca", err)
        self.assertIn(MARACA, err)
        self.assertIn("run by others and not by this project", err)
        self.assertIn("cargo rattle add tiny --index maraca", err)
        self.assertIn('registry.default = "maraca"', err)
        self.assertIn(".rattle/config.toml", err)
        self.assertFalse(self.manifest.exists())

    def test_the_command_that_is_shown_keeps_the_version_that_was_typed(self):
        _, err, _ = self.run_in("add", "tiny@0.1.0", code=1)
        self.assertIn("cargo rattle add tiny@0.1.0 --index maraca", err)

    def test_search_and_update_say_it_with_their_own_command(self):
        _, err, served = self.run_in("search", "flac", "player", code=1)
        self.assertIn("cargo rattle search flac player --index maraca", err)
        self.assertEqual(served.asked, [])
        self.manifest.write_text(json.dumps({"packages": {"tiny": entry("tiny", "0.1.0")}}))
        _, err, served = self.run_in("update", code=1)
        self.assertIn("cargo rattle update --index maraca", err)
        self.assertEqual(served.asked, [])

    def test_the_line_that_is_shown_chooses_for_good_when_it_is_put_into_the_settings(self):
        _, err, _ = self.run_in("add", "tiny", code=1)
        line = next(l.strip() for l in err.splitlines() if l.strip().startswith("registry.default"))
        self.assertEqual(tomllib.loads(line), {"registry": {"default": "maraca"}})  # one line of TOML
        self.settings(self.prog, line + "\n")
        out, err, served = self.run_in("add", "tiny")
        self.assertEqual(err, "")  # used without another word
        self.assertEqual(served.asked[0], MARACA + "packages/ti/tiny.json")
        self.assertEqual(self.packages()["tiny"]["version"], "0.1.1")

    def test_an_update_of_path_packages_needs_no_index(self):
        self.manifest.write_text(json.dumps({"packages": {
            "tiny": {"version": "0.1.0", "path": "../tiny"}}}))
        (self.prog.parent / "tiny").mkdir()
        (self.prog.parent / "tiny" / "Rattle.json").write_text(json.dumps(
            {"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": "."}}}))
        _, _, served = self.run_in("update")
        self.assertEqual(served.asked, [])

    def test_publish_and_yank_still_name_the_index_of_this_project(self):
        self.assertTrue(cargo_rattle.INDEX.startswith("https://"))
        self.assertIn("runs no package index of its own yet", cargo_rattle.NO_INDEX)
        self.assertIn("--index maraca", cargo_rattle.NO_INDEX)

    # --- a choice

    def test_index_maraca_is_the_address_of_the_known_index(self):
        out, err, served = self.run_in("add", "tiny", "--index", "maraca")
        self.assertEqual(served.asked[0], MARACA + "packages/ti/tiny.json")
        self.assertEqual(err, "")
        self.assertIn("added tiny 0.1.1", out)
        self.assertEqual(self.packages()["tiny"], entry("tiny", "0.1.1"))

    def test_registry_maraca_and_a_default_of_maraca_do_the_same(self):
        self.run_in("add", "tiny", "--registry", "maraca")
        self.manifest.unlink()
        self.settings(self.prog, '[registry]\ndefault = "maraca"\n')
        out, err, served = self.run_in("add", "tiny@0.1.0")
        self.assertEqual(err, "")
        self.assertEqual(served.asked[0], MARACA + "packages/ti/tiny.json")
        self.assertEqual(self.packages()["tiny"]["version"], "0.1.0")

    def test_search_reads_the_search_json_beside_the_known_index(self):
        listing = json.dumps([{"name": "flac", "version": "1.0.0", "yanked": False,
                               "description": "a decoder"}]).encode()
        served = Served(self.index.folder, search=listing)
        out, err, served = self.run_in("search", "flac", "--index", "maraca", serve=served)
        self.assertEqual(served.asked, [MARACA + "search.json"])
        self.assertEqual(out, 'flac = "1.0.0"    # a decoder\n')

    def test_the_settings_of_the_home_folder_beat_the_table(self):
        self.settings(self.home, '[registry]\ndefault = "maraca"\n'
                                 '[registries.maraca]\nindex = "%s"\n' % (self.top / "index").as_posix())
        out, err, served = self.run_in("add", "tiny")
        self.assertEqual(served.asked, [])  # the folder of the settings was read
        self.assertEqual(self.packages()["tiny"]["version"], "0.1.1")

    def test_a_project_may_name_a_new_index_but_not_point_a_known_name_elsewhere(self):
        self.settings(self.prog, '[registry]\ndefault = "mine"\n'
                                 '[registries.mine]\nindex = "../../index"\n')
        out, err, served = self.run_in("add", "tiny")
        self.assertEqual(served.asked, [])  # a new name is fine
        self.manifest.unlink()
        self.settings(self.prog, '[registry]\ndefault = "maraca"\n'
                                 '[registries.maraca]\nindex = "https://example.org/elsewhere/"\n')
        _, err, served = self.run_in("add", "tiny", code=1)
        self.assertEqual(served.asked, [])  # nothing was asked of the other address
        self.assertIn("points the known index `maraca` somewhere else", err)
        self.assertIn("only your own", err)
        self.assertFalse(self.manifest.exists())
        # the same address as the known one is no redirect
        self.settings(self.prog, '[registries.maraca]\nindex = "%s"\n' % MARACA)
        self.run_in("add", "tiny", "--index", "maraca")

    def test_a_folder_of_that_name_does_not_replace_the_known_index(self):
        """A cloned project can bring a folder `maraca`; `--index maraca` still means the known index."""
        FakeIndex(self.prog / "maraca").add("mine", {"0.1.0": {}})
        out, err, served = self.run_in("add", "tiny", "--index", "maraca")
        self.assertNotEqual(served.asked, [])
        self.assertEqual(self.packages()["tiny"]["version"], "0.1.1")
        _, err, _ = self.run_in("add", "mine", "--index", "maraca", code=1)
        self.assertNotIn("added mine", err)

    def test_a_folder_is_named_with_a_path(self):
        FakeIndex(self.prog / "maraca").add("mine", {"0.1.0": {}})
        out, err, served = self.run_in("add", "mine", "--index", "./maraca")
        self.assertEqual(served.asked, [])
        self.assertIn("added mine 0.1.0", out)

    def test_index_and_registry_are_still_not_given_together(self):
        _, err, _ = self.run_in("add", "tiny", "--index", "maraca", "--registry", "maraca", code=1)
        self.assertIn("cannot be used together", err)

    def test_an_unknown_registry_names_what_is_known(self):
        _, err, _ = self.run_in("add", "tiny", "--registry", "nosuch", code=1)
        self.assertIn('no registry "nosuch"', err)
        self.assertIn("maraca", err)

    def test_the_help_of_the_commands_says_there_is_no_default(self):
        for command in ("add", "search", "update"):
            with self.subTest(command), contextlib.redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(SystemExit):
                    run_cargo_rattle_help(command)
            self.assertIn("no default", " ".join(out.getvalue().split()))


def run_cargo_rattle_help(command):
    old = cargo_rattle.sys.argv
    cargo_rattle.sys.argv = ["cargo-rattle", "rattle", command, "--help"]
    try:
        cargo_rattle.main()
    finally:
        cargo_rattle.sys.argv = old


if __name__ == "__main__":
    unittest.main()
