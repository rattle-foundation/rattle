# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import naming
from project_dir import PROJECT

ROOT = naming.ROOT


def tree(files, words=("http", "ui", "web", "crates"), retired=(("buzztail", "`cargo rattle`", "rfcs/old.md"),)):
    d = Path(tempfile.mkdtemp())
    rows = "".join("  - " + json.dumps({"word": w, "meaning": "x"}) + "\n" for w in words)
    gone = "".join("  - " + json.dumps({"name": n, "instead": u, "kept_only_in": [k]}) + "\n" for n, u, k in retired)
    (d / PROJECT).mkdir(parents=True)
    (d / PROJECT / "NAMING.yaml").write_text(f"schema: naming-v1\nwords:\n{rows}retired:\n{gone}")
    for path, body in files.items():
        (d / path).parent.mkdir(parents=True, exist_ok=True)
        (d / path).write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    return d, [f"{PROJECT}/NAMING.yaml", *files]


class Naming(unittest.TestCase):
    def test_the_repository_follows_its_naming_rule(self):
        self.assertEqual(naming.check(ROOT, naming.tracked(ROOT)), [])

    def test_plain_names_pass(self):
        root, files = tree({"stack/ui-web/README.md": "", "stack/http2/README.md": "", "rattle/bazel/crates.bzl": ""})
        self.assertEqual(naming.check(root, files), [])

    def test_an_invented_crate_folder_is_refused(self):
        root, files = tree({"stack/snakeskin/README.md": ""})
        [error] = naming.check(root, files)
        self.assertIn("stack/snakeskin/: the word 'snakeskin'", error)

    def test_an_invented_word_in_a_bazel_file_is_refused(self):
        root, files = tree({"rattle/bazel/fangs.bzl": ""})
        [error] = naming.check(root, files)
        self.assertIn("rattle/bazel/fangs.bzl", error)

    def test_a_retired_name_in_text_or_a_path_is_refused(self):
        root, files = tree({"docs/a.md": "Install Buzztail first", "tools/buzztail.sh": ""})
        errors = naming.check(root, files)
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(all("retired name 'buzztail'" in e for e in errors))

    def test_a_retired_name_stays_in_the_files_its_row_keeps(self):
        root, files = tree({"rfcs/old.md": "The draft's name, Buzztail, was dropped."})
        self.assertEqual(naming.check(root, files), [])

    def test_the_licence_lines_do_not_count_but_other_mentions_do(self):
        kept = (("open rattle", "Rattle", "README.md"),)
        root, files = tree({"a.rs": "// Copyright 2026 Open Rattle contributors\n// Modified by the Open Rattle contributors\n",
                            "README.md": "It carries on work from Open Rattle."}, retired=kept)
        self.assertEqual(naming.check(root, files), [])
        root, files = tree({"docs/b.md": "A fork of Open Rattle."}, retired=kept)
        [error] = naming.check(root, files)
        self.assertIn("docs/b.md: uses the retired name 'open rattle'", error)
        root, files = tree({"docs/c.md": "Copyright 2026 Open Rattle contributors, and Open Rattle again"}, retired=kept)
        self.assertEqual(len(naming.check(root, files)), 1)

    def test_multiple_retired_names_keep_their_own_exceptions_and_order(self):
        root, files = tree({"docs/a.md": "DEMO-TOOL and old-tool", "docs/demo-tool.md": "old-tool"},
                           retired=(("old-tool", "new tool", "docs/a.md"),
                                    ("demo-tool", "new demo", "docs/demo-tool.md")))
        self.assertEqual(naming.check(root, files), [
            "docs/demo-tool.md: uses the retired name 'old-tool'; use new tool (NAMING.yaml)",
            "docs/a.md: uses the retired name 'demo-tool'; use new demo (NAMING.yaml)",
        ])

    def test_a_retired_name_only_in_a_body_is_refused(self):
        root, files = tree({"docs/a.md": "Plain\n" * 1000 + "then bUzZtAiL.\n"})
        self.assertEqual(naming.check(root, files),
                         ["docs/a.md: uses the retired name 'buzztail'; use `cargo rattle` (NAMING.yaml)"])

    def test_a_retired_name_only_in_a_path_is_refused(self):
        root, files = tree({"tools/BuzzTail.sh": "echo plain\n", "tools/buzztail.bin": b"\xff\x00"})
        # Tracked, but not in the working tree.
        self.assertEqual(naming.check(root, [*files, "gone/buzztail"]),
                         [f"{path}: uses the retired name 'buzztail'; use `cargo rattle` (NAMING.yaml)"
                          for path in ("tools/BuzzTail.sh", "tools/buzztail.bin", "gone/buzztail")])

    def test_a_file_that_is_not_utf8_has_no_text(self):
        root, files = tree({"a.bin": b"buzztail \xff", "b.bin": b"\xff buzztail"})
        self.assertEqual(naming.check(root, files), [])

    def test_a_name_beside_text_outside_ascii_is_refused(self):
        root, files = tree({"a.md": "caf\u00e9 \u4e2d Buzztail", "b.md": "caf\u00e9 \u4e2d"})
        [error] = naming.check(root, files)
        self.assertIn("a.md: ", error)

    def test_letters_that_unicode_takes_for_ascii_ones_count(self):
        gone = (("mask-tip", "x", "k"),)
        root, files = tree({"a": "ma\u017fk-tip", "b": "mas\u212a-tip", "c": "mask-t\u0130p", "d": "mask-t\u0131p",
                            "e": "MASK-TIP", "f": "m\u00e1sk-tip"}, retired=gone)
        self.assertEqual([e.split(":")[0] for e in naming.check(root, files)], ["a", "b", "c", "d", "e"])

    def test_the_lookalikes_are_all_there_are(self):
        others = "".join(map(chr, [*range(0x80, 0xD800), *range(0xE000, sys.maxunicode + 1)]))
        # Each letter alone, as a literal, since that is how a name is searched.
        found = {c for letter in map(chr, range(0x80))
                 for c in re.findall(re.escape(letter), others, re.IGNORECASE)}
        self.assertEqual({c.encode() for c in found}, set(naming.ASCII_LOOKALIKES))

    def test_a_retired_name_outside_ascii_is_refused(self):
        root, files = tree({"a.md": "The CAF\u00c9 tool", "b.md": "The cafe tool", "c.md": "mask"},
                           retired=(("caf\u00e9", "x", "k"), ("mas\u212a", "x", "k")))
        self.assertEqual([e.split(":")[0] for e in naming.check(root, files)], ["a.md", "c.md"])

    def test_a_name_with_a_line_end_is_found_whatever_the_line_end(self):
        root, files = tree({"a": "old\nname", "b": "old\r\nname", "c": "old\rname", "d": "old name"},
                           retired=(("old\nname", "x", "k"),))
        self.assertEqual([e.split(":")[0] for e in naming.check(root, files)], ["a", "b", "c"])

    def test_a_name_joined_when_a_license_line_goes_is_refused(self):
        root, files = tree({"a.rs": "buzzCopyright 2025-2026 OPEN Rattle contributorstail",
                            "b.rs": "buzzModified by the Open Rattle contributorstail",
                            "c.rs": "// Copyright 2026 Open Rattle contributors\n"})
        self.assertEqual([e.split(":")[0] for e in naming.check(root, files)], ["a.rs", "b.rs"])


if __name__ == "__main__":
    unittest.main()
