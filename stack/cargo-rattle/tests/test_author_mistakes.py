# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""What a package author reads after a mistake says what to do next, not only what is wrong."""

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from test_add_crate_clash import make_index
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_vendor import make_archive


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path, self.sha = make_archive(self.root, "low", "0.1.0")

    def fetched(self, sha, url=None):
        entry = {"version": "0.1.0", "url": url or self.path.as_uri(), "sha256": sha}
        return cargo_rattle._vendor_fetch("low", entry, None, False, self.root)[1]

    def test_a_wrong_sha256_says_where_the_right_one_comes_from(self):
        why = self.fetched("0" * 64)
        self.assertIn("`cargo rattle add low@0.1.0` writes the index's `url` and `sha256`", why)
        self.assertIn("Do not copy the new one without knowing why it differs", why)

    def test_an_address_that_gives_no_archive_names_the_key(self):
        refusal = cargo_rattle.Refusal("dl-unreachable", '"https://a.test/x.zip" answered 404')
        with mock.patch.object(cargo_rattle, "fetch", side_effect=refusal):
            why = self.fetched(self.sha, "https://a.test/x.zip")
        self.assertIn("check the `url` of `low` in `packages`", why)

    def test_an_archive_of_another_version_says_which_keys(self):
        why = cargo_rattle._vendor_unpack(self.path.read_bytes(), "low", "0.9.0", self.root / "out")
        self.assertIn("set `version`, `url` and `sha256` in `packages` to one release", why)

    def test_a_link_in_the_archive_says_who_can_mend_it(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("low-0.1.0/Rattle.json", '{"name": "low", "version": "0.1.0", "crates": {"low": {"path": "."}}}')
            link = zipfile.ZipInfo("low-0.1.0/src/other.rt")
            link.external_attr = 0o120777 << 16
            z.writestr(link, "/etc/hostname")
        why = cargo_rattle._vendor_unpack(data.getvalue(), "low", "0.1.0", self.root / "out")
        self.assertIn("its publisher has to release the package without the link", why)


class Manifest(unittest.TestCase):
    def test_the_from_that_publish_writes_into_requires_is_a_known_key(self):
        said = []
        with mock.patch.object(cargo_rattle, "_config_warning", lambda file, key: said.append(key)):
            cargo_rattle.warn_unused_keys("Rattle.json", {"requires": {"low": {"version": "0.1.0", "from": "a.test/x/low"}}})
        self.assertEqual(said, [])


class Index(unittest.TestCase):
    def test_an_address_with_no_index_says_to_check_it(self):
        with mock.patch.object(cargo_rattle, "fetch", return_value=None):
            with self.assertRaises(cargo_rattle.Refusal) as caught:
                cargo_rattle.IndexSource("https://a.test/old/").require()
        self.assertIn("Check the address: an index that moved has a new one", caught.exception.detail)

    def test_a_requirement_that_only_yanked_versions_meet_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = make_index(root / "index", {"deep": [{"vers": "0.1.0"}],
                                                "top": [{"vers": "0.1.0", "requires": {"deep": "0.1.0"}}]})
            file = index / "packages/de/deep.json"
            file.write_text(file.read_text() + '{"t":"yank","vers":"0.1.0","reason":"x"}\n', newline="")
            (root / "app/src").mkdir(parents=True)
            (root / "app/Rattle.json").write_text('{"name": "app", "version": "0.1.0", "crates": {"app": {"path": "."}}}')
            (root / "app/src/main.rt").write_text("fn main() {}\n")
            with _cwd(root / "app"):
                code, out, err = run_cargo_rattle("add", "top", "--index", str(index))
        self.assertEqual(code, 1, out + err)
        self.assertIn("0.1.0 would meet it and is yanked; `cargo rattle add deep@0.1.0` takes it anyway", err)


if __name__ == "__main__":
    unittest.main()
