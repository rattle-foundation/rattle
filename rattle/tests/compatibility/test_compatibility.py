# SPDX-License-Identifier: Apache-2.0
"""Without a compiler: programs.json, the programs and the records agree."""

import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROGRAMS = json.loads((HERE / "programs.json").read_text(encoding="utf-8"))["programs"]


class Programs(unittest.TestCase):
    def test_each_name_is_used_once(self):
        names = [entry["name"] for entry in PROGRAMS]
        self.assertEqual(sorted(set(names)), sorted(names))
        self.assertGreaterEqual(len(names), 60)

    def test_each_program_says_what_it_is_for(self):
        for entry in PROGRAMS:
            self.assertTrue(entry.get("features"), entry["name"])
            self.assertEqual(("own" in entry) + ("from" in entry), 1, entry["name"])

    # A `from` program is read from the checkout of the release's tag, so it may move on main.
    def test_each_own_program_is_there_and_its_wrong_variants_change_one_place(self):
        for entry in PROGRAMS:
            if "own" not in entry:
                continue
            folder = HERE / entry["own"]
            self.assertTrue((folder / "src").is_dir(), entry["name"])
            # without a manifest of its own, the runner writes one from the entry
            self.assertTrue((folder / "Rattle.json").is_file() or "crate" in entry, entry["name"])
            for edit in entry.get("reject", []):
                text = (folder / edit["file"]).read_text(encoding="utf-8")
                self.assertEqual(text.count(edit["old"]), 1, "%s: %r" % (entry["name"], edit["old"]))

    def test_records_and_programs_are_the_same_set(self):
        records = {path.stem for path in (HERE / "expected").glob("*.json")}
        self.assertEqual(records, {entry["name"] for entry in PROGRAMS})

    def test_a_record_says_what_became_of_the_program(self):
        for entry in PROGRAMS:
            record = json.loads((HERE / "expected" / (entry["name"] + ".json")).read_text(encoding="utf-8"))
            if entry.get("no_prove"):
                self.assertEqual(record["prove"], "not asked", entry["name"])
            else:
                # a program that was only built would keep nothing of its promise to be proved
                self.assertEqual(record["prove"], "proved", entry["name"])
            self.assertEqual(record["build"], "ok", entry["name"])
            for number in range(len(entry.get("reject", []))):
                self.assertEqual(record["reject%d" % number], "refused", entry["name"])


if __name__ == "__main__":
    unittest.main()
