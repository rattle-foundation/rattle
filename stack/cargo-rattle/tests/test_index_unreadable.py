# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A record of an index that this program cannot read, as one whose `requires` has an object for a value: `add`,
`update` and `search` leave that record out, say so and go on. A folder is the index, and no test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import json
import unittest
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex, UpdateTests, entry

NEWER = {"ascii": {"version": "0.1.0", "features": ["more"]}}  # the object form, which no record has today
SAID = 'warning: skipping tiny 0.1.1 of the index: the index has `requires` of tiny "0.1.1"'


class Unreadable(UpdateTests):
    def index_with_a_newer_form(self):
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": NEWER})

    def run_here(self, *argv, code=0):
        with _cwd(self.prog):
            got, out, err = run_cargo_rattle(*argv, "--index", str(self.index.folder))
        self.assertEqual(got, code, out + err)
        return out, err

    def test_add_takes_the_newest_version_that_it_can_read(self):
        self.index_with_a_newer_form()
        self.program({})
        _, err = self.run_here("add", "tiny")
        self.assertIn(SAID, err)
        self.assertEqual(json.loads(self.manifest.read_text(encoding="utf-8"))["packages"]["tiny"], entry("tiny", "0.1.0"))
        _, err = self.run_here("add", "tiny@0.1.1", code=1)  # asked for by its number, it is refused as before
        self.assertIn("index-invalid", err)

    def test_add_with_no_readable_version_says_why(self):
        self.index.add("tiny", {"0.1.1": NEWER})
        self.program({})
        _, err = self.run_here("add", "tiny", code=1)
        self.assertIn('refused (index-invalid): the index has `requires` of tiny "0.1.1"', err)

    def test_update_goes_on_with_every_other_package(self):
        self.index_with_a_newer_form()
        self.index.add("other", {"0.1.0": {}, "0.1.1": {}})
        self.program({"other": entry("other", "0.1.0"), "tiny": entry("tiny", "0.1.0")})
        _, err = self.run_here("update")
        self.assertIn(SAID, err)
        packages = json.loads(self.manifest.read_text(encoding="utf-8"))["packages"]
        self.assertEqual(packages, {"other": entry("other", "0.1.1"), "tiny": entry("tiny", "0.1.0")})

    def test_an_entry_whose_own_record_it_cannot_read_is_warned_of(self):
        """With no archive here and no lock file, nothing says what the package needs, and `update` stops."""
        self.index_with_a_newer_form()
        self.program({"tiny": entry("tiny", "0.1.1")})
        _, err = self.run_here("update", code=1)
        self.assertIn(SAID, err)
        self.assertIn("tiny: what it requires is not known", err)

    def test_search_of_a_folder_leaves_out_the_record_and_a_broken_file(self):
        self.index_with_a_newer_form()
        self.index.add("other", {"0.1.0": {}})
        broken = self.index.folder / "packages" / "br" / "broken.json"
        broken.parent.mkdir(parents=True)
        broken.write_text("no record\n", encoding="utf-8")
        out, err = self.run_here("search")
        self.assertEqual(out, 'other = "0.1.0"\ntiny = "0.1.0"\n')
        self.assertIn(SAID, err)
        self.assertIn("warning: skipping broken of the index: ", err)

    def test_search_of_a_site_leaves_out_an_entry_with_a_slash_in_its_name(self):
        listing = [{"name": name, "version": "0.1.0", "description": "", "yanked": False} for name in ("a/b", "tiny")]
        with mock.patch.object(cargo_rattle, "fetch", lambda *_, **__: json.dumps(listing).encode()), _cwd(self.dir):
            code, out, err = run_cargo_rattle("search", "--index", "https://index.example.org/index/")
        self.assertEqual((code, out), (0, 'tiny = "0.1.0"\n'), err)
        self.assertIn("warning: skipping an entry: ", err)


for name in [name for name in dir(UpdateTests) if name.startswith("test_") and name not in vars(Unreadable)]:
    setattr(Unreadable, name, None)  # they run in their own module
del UpdateTests

if __name__ == "__main__":
    unittest.main()
