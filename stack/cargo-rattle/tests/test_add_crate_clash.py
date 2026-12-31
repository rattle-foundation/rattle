# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle add` crate-name clash warnings and non-matching crate-name notes (#706)."""

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from test_cargo_rattle import _cwd, run_cargo_rattle


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def index_dir_path(root, name):
    return root / "packages" / name[:2] / (name + ".json")


def make_index(root, packages):
    """Build a minimal local folder index with `{name: [version_records...]}`."""
    write(root / "config.json", json.dumps({"format": 1}) + "\n")
    for name, records in packages.items():
        lines = [json.dumps({"t": "owners", "github": [{"id": 1, "login": "alice"}]})]
        for rec in records:
            row = {
                "t": "version",
                "vers": rec["vers"],
                "from": rec.get("from", "github.com/example/" + name),
                "url": rec.get("url", "https://example.com/%s-%s.zip" % (name, rec["vers"])),
                "sha256": rec.get("sha256", "a" * 64),
                "size": rec.get("size", 123),
                "crates": rec.get("crates", [name]),
                "requires": rec.get("requires", {}),
                "license": "Apache-2.0",
            }
            lines.append(json.dumps(row))
        write(index_dir_path(root, name), "\n".join(lines) + "\n")
    return root


def make_zip(path, name, version, crates):
    manifest = {"name": name, "version": version, "crates": {c: {"path": "."} for c in crates}}
    prefix = "%s-%s/" % (name, version)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(prefix + "Rattle.json", json.dumps(manifest) + "\n")
        zf.writestr(prefix + "src/lib.rt", "pub fn ok() -> u8 { 1 }\n")
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class AddCrateClashTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _program(self, name="prog"):
        folder = self.root / name
        write(folder / "Rattle.json", json.dumps({"packages": {}}) + "\n")
        return folder

    def test_transitive_clash_warns_without_refusing(self):
        """Real #706 case: vintage 0.4.2 ships `keys` and requires ratchet, which also ships `keys`."""
        idx = make_index(self.root / "idx", {
            "ratchet": [{"vers": "0.1.0", "crates": ["keys", "ratchet"]}],
            "vintage": [{"vers": "0.4.2", "crates": ["keys", "vintage"], "requires": {"ratchet": "0.1.0"}}],
        })
        prog = self._program()
        with _cwd(prog):
            code, out, err = run_cargo_rattle("add", "vintage", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("added vintage 0.4.2", out)
        self.assertIn("warning: the packages `ratchet` and `vintage` both provide the crate `keys`; "
                      "a program can't use both, and a build that meets both stops", out)
        self.assertIn("vintage: requested directly", out)
        self.assertIn("ratchet: required by vintage", out)
        manifest = json.loads((prog / "Rattle.json").read_text(encoding="utf-8"))
        self.assertIn("vintage", manifest["packages"])

    def test_pending_dep_uses_least_fitting_version_like_update(self):
        """Matches @AlxcBTW's 3-row table: `update` chooses the least usable version meeting the floor."""
        cases = [
            ("0.1.0_with_keys_0.1.1_without",
             [{"vers": "0.1.0", "crates": ["keys", "ratchet"]},
              {"vers": "0.1.1", "crates": ["ratchet"]}],
             True),
            ("0.1.0_without_0.1.1_with_keys",
             [{"vers": "0.1.0", "crates": ["ratchet"]},
              {"vers": "0.1.1", "crates": ["keys", "ratchet"]}],
             False),
            ("0.1.0_without_2.0.0_with_keys",
             [{"vers": "0.1.0", "crates": ["ratchet"]},
              {"vers": "2.0.0", "crates": ["keys", "ratchet"]}],
             False),
        ]
        for label, ratchet_versions, expect_warn in cases:
            with self.subTest(label):
                idx = make_index(self.root / ("idx_" + label), {
                    "ratchet": ratchet_versions,
                    "vintage": [{"vers": "0.4.2", "crates": ["keys", "vintage"],
                                 "requires": {"ratchet": "0.1.0"}}],
                })
                prog = self._program("prog_" + label)
                with _cwd(prog):
                    code, out, err = run_cargo_rattle("add", "vintage", "--index", str(idx))
                self.assertEqual(code, 0, err)
                if expect_warn:
                    self.assertIn("both provide the crate `keys`", out)
                else:
                    self.assertNotIn("warning:", out)

    def test_higher_requirement_floor_wins_when_two_packages_require_same_pending_dep(self):
        idx = make_index(self.root / "idx_floors", {
            "leaf": [
                {"vers": "0.1.0", "crates": ["leaf"]},
                {"vers": "0.1.5", "crates": ["keys", "leaf"]},
            ],
            "helper": [{"vers": "0.1.0", "crates": ["helper"], "requires": {"leaf": "0.1.5"}}],
            "vintage": [{"vers": "0.4.2", "crates": ["keys", "vintage"],
                         "requires": {"leaf": "0.1.0", "helper": "0.1.0"}}],
        })
        prog = self._program("prog_floors")
        with _cwd(prog):
            code, out, err = run_cargo_rattle("add", "vintage", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("both provide the crate `keys`", out)
        self.assertIn("leaf: required by helper, vintage", out)

    def test_malformed_downstream_requires_is_refused_and_nothing_is_written(self):
        """`add` also adds what a package needs, so a needed record that can't be read stops it, with a reason."""
        for i, bad_req in enumerate((5, None, [], ["a"], {"x": 1}, {})):
            with self.subTest(bad_req=bad_req):
                idx = make_index(self.root / ("idx_bad_%d" % i), {
                    "mid": [{"vers": "0.1.0", "crates": ["mid"], "requires": {"deep": bad_req}}],
                    "top": [{"vers": "0.1.0", "crates": ["top"], "requires": {"mid": "0.1.0"}}],
                })
                prog = self._program("prog_bad_%d" % i)
                before = (prog / "Rattle.json").read_bytes()
                with _cwd(prog):
                    code, out, err = run_cargo_rattle("add", "top", "--index", str(idx))
                self.assertEqual(code, 1, out + err)
                self.assertIn("skipping mid 0.1.0 of the index", err)
                self.assertIn("top 0.1.0 requires mid 0.1.0, and no version of mid meets that\n", err)
                self.assertNotIn("None", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual((prog / "Rattle.json").read_bytes(), before)

    def test_existing_private_url_package_absent_from_index_does_not_crash(self):
        idx = make_index(self.root / "idx_priv", {
            "alpha": [{"vers": "0.1.0", "crates": ["alpha"]}],
        })
        prog = self._program("prog_priv")
        write(prog / "Rattle.json", json.dumps({
            "packages": {
                "private": {"version": "0.1.0", "url": "https://example.com/private-0.1.0.zip", "sha256": "b" * 64}
            }
        }) + "\n")
        with _cwd(prog):
            code, out, err = run_cargo_rattle("add", "alpha", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("added alpha 0.1.0", out)

    def test_invalid_lockfile_does_not_abort_add(self):
        idx = make_index(self.root / "idx_badlock", {
            "alpha": [{"vers": "0.1.0", "crates": ["alpha"]}],
        })
        prog = self._program("prog_badlock")
        write(prog / "Rattle.lock.json", "{}\n")
        with _cwd(prog):
            code, out, err = run_cargo_rattle("add", "alpha", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("added alpha 0.1.0", out)

    def test_listed_intermediary_and_pending_requester_tracking(self):
        # alpha -> beta (already listed) -> leaf (pending), alpha & leaf both provide `shared`
        idx = make_index(self.root / "idx_mid", {
            "leaf": [{"vers": "0.1.0", "crates": ["shared"]}],
            "beta": [{"vers": "0.1.0", "crates": ["beta"], "requires": {"leaf": "0.1.0"}}],
            "alpha": [{"vers": "0.1.0", "crates": ["shared"], "requires": {"beta": "0.1.0"}}],
        })
        prog = self._program("prog_mid")
        with _cwd(prog):
            self.assertEqual(run_cargo_rattle("add", "beta", "--index", str(idx))[0], 0)
            code, out, err = run_cargo_rattle("add", "alpha", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("both provide the crate `shared`", out)
        self.assertIn("leaf: required by beta", out)

        # alpha -> beta (pending) -> leaf (already listed): leaf must say `required by beta`
        prog2 = self._program("prog_mid2")
        with _cwd(prog2):
            self.assertEqual(run_cargo_rattle("add", "leaf", "--index", str(idx))[0], 0)
            code, out2, err2 = run_cargo_rattle("add", "alpha", "--index", str(idx))
        self.assertEqual(code, 0, err2)
        self.assertIn("both provide the crate `shared`", out2)
        self.assertIn("leaf: required by beta", out2)

    def test_path_add_forwards_selected_index(self):
        idx = make_index(self.root / "idx_path", {
            "dep_util": [{"vers": "0.1.0", "crates": ["shared"]}],
        })
        local = self.root / "local_alpha"
        write(local / "Rattle.json", json.dumps({
            "name": "local_alpha", "version": "0.1.0",
            "crates": {"shared": {"path": "."}},
            "requires": {"dep_util": "0.1.0"},
        }) + "\n")
        write(local / "src/lib.rt", "pub fn a() -> u8 { 1 }\n")
        prog = self._program("prog_path")
        with _cwd(prog):
            code, out, err = run_cargo_rattle("add", "--path", str(local), "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("both provide the crate `shared`", out)
        self.assertIn("dep_util: required by local_alpha", out)

    def test_remote_index_caps_transitive_lookups_and_notes_truncation(self):
        from unittest import mock
        from test_cargo_rattle import cargo_rattle
        idx = make_index(self.root / "idx_cap", {
            "pkg0": [{"vers": "0.1.0", "crates": ["pkg0"], "requires": {"pkg1": "0.1.0"}}],
            "pkg1": [{"vers": "0.1.0", "crates": ["pkg1"], "requires": {"pkg2": "0.1.0"}}],
            "pkg2": [{"vers": "0.1.0", "crates": ["pkg2"], "requires": {"pkg3": "0.1.0"}}],
            "pkg3": [{"vers": "0.1.0", "crates": ["pkg3"]}],
        })
        prog = self._program("prog_cap")
        local_src = cargo_rattle.IndexSource(str(idx))
        remote_like = cargo_rattle.IndexSource("https://index.example.invalid/")
        fetches = []

        real_read = cargo_rattle.read_package

        def fake_read(src, name):
            fetches.append(name)
            return real_read(local_src, name)

        with mock.patch.object(cargo_rattle, "_CLASH_REMOTE_LIMIT", 2), \
             mock.patch.object(cargo_rattle, "read_package", side_effect=fake_read):
            import io
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cargo_rattle._warn_crate_clashes(
                    {"pkg0": {"version": "0.1.0", "url": "https://example.com/pkg0-0.1.0.zip", "sha256": "a" * 64}},
                    prog, {"pkg0"}, remote_like,
                )
        self.assertEqual(len(fetches), 2)
        self.assertIn("stopped checking transitive dependencies for crate clashes after 2 remote index lookups",
                      buf.getvalue())

    def test_version_pinned_add_uses_added_version_not_newest(self):
        """Pinning vintage@0.4.2 warns on `keys` clash even when 0.5.0 renamed `keys`."""
        idx = make_index(self.root / "idx", {
            "ratchet": [{"vers": "0.1.0", "crates": ["keys", "ratchet"]}],
            "vintage": [
                {"vers": "0.4.2", "crates": ["keys", "vintage"], "requires": {"ratchet": "0.1.0"}},
                {"vers": "0.5.0", "crates": ["vintage_keys", "vintage"], "requires": {"ratchet": "0.1.0"}},
            ],
        })
        prog = self._program()
        with _cwd(prog):
            code, out, err = run_cargo_rattle("add", "vintage@0.4.2", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("both provide the crate `keys`", out)
        self.assertIn("ratchet: required by vintage", out)

        # Adding 0.5.0 in a fresh program has no clash
        prog2 = self._program("prog2")
        with _cwd(prog2):
            code, out, err = run_cargo_rattle("add", "vintage@0.5.0", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertNotIn("warning:", out)

    def test_clash_against_existing_package_in_manifest(self):
        idx = make_index(self.root / "idx", {
            "alpha": [{"vers": "0.1.0", "crates": ["alpha", "shared"]}],
            "beta": [{"vers": "0.1.0", "crates": ["beta", "shared"]}],
        })
        prog = self._program()
        with _cwd(prog):
            code, out1, err1 = run_cargo_rattle("add", "alpha", "--index", str(idx))
            self.assertEqual(code, 0, err1)
            self.assertNotIn("warning:", out1)
            code, out2, err2 = run_cargo_rattle("add", "beta", "--index", str(idx))
        self.assertEqual(code, 0, err2)
        self.assertIn("warning: the packages `alpha` and `beta` both provide the crate `shared`", out2)
        self.assertIn("alpha: requested directly", out2)
        self.assertIn("beta: requested directly", out2)

    def test_three_packages_clash_uses_grammatical_list(self):
        idx = make_index(self.root / "idx", {
            "alpha": [{"vers": "0.1.0", "crates": ["util"]}],
            "beta": [{"vers": "0.1.0", "crates": ["util"]}],
            "gamma": [{"vers": "0.1.0", "crates": ["util"]}],
        })
        prog = self._program()
        with _cwd(prog):
            self.assertEqual(run_cargo_rattle("add", "alpha", "--index", str(idx))[0], 0)
            self.assertEqual(run_cargo_rattle("add", "beta", "--index", str(idx))[0], 0)
            code, out, err = run_cargo_rattle("add", "gamma", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertIn("the packages `alpha`, `beta` and `gamma` all provide the crate `util`", out)

    def test_no_warning_when_upgrading_same_package_in_place(self):
        idx = make_index(self.root / "idx", {
            "alpha": [
                {"vers": "0.1.0", "crates": ["alpha", "shared"]},
                {"vers": "0.2.0", "crates": ["alpha", "shared"]},
            ],
        })
        prog = self._program()
        with _cwd(prog):
            self.assertEqual(run_cargo_rattle("add", "alpha@0.1.0", "--index", str(idx))[0], 0)
            code, out, err = run_cargo_rattle("add", "alpha@0.2.0", "--index", str(idx))
        self.assertEqual(code, 0, err)
        self.assertNotIn("warning:", out)

    def test_multiple_clashing_crates_sorted_deterministically(self):
        idx = make_index(self.root / "idx", {
            "alpha": [{"vers": "0.1.0", "crates": ["zeta", "beta_crate"]}],
            "beta": [{"vers": "0.1.0", "crates": ["zeta", "beta_crate"]}],
        })
        prog = self._program()
        with _cwd(prog):
            self.assertEqual(run_cargo_rattle("add", "alpha", "--index", str(idx))[0], 0)
            code, out, err = run_cargo_rattle("add", "beta", "--index", str(idx))
        self.assertEqual(code, 0, err)
        pos_b = out.find("provide the crate `beta_crate`")
        pos_z = out.find("provide the crate `zeta`")
        self.assertGreater(pos_b, 0, out)
        self.assertGreater(pos_z, pos_b, out)

    def test_path_and_url_add_warn_on_clash(self):
        dep_a = self.root / "dep_a"
        write(dep_a / "Rattle.json", json.dumps({
            "name": "dep-a", "version": "0.1.0", "crates": {"shared": {"path": "."}},
        }) + "\n")
        write(dep_a / "src/lib.rt", "pub fn a() -> u8 { 1 }\n")

        zip_b = self.root / "dep-b-0.1.0.zip"
        make_zip(zip_b, "dep-b", "0.1.0", ["shared"])

        prog = self._program()
        with _cwd(prog):
            code, out_a, err_a = run_cargo_rattle("add", "--path", str(dep_a))
            self.assertEqual(code, 0, err_a)
            self.assertNotIn("warning:", out_a)
            self.assertIn("it has the crate `shared`", out_a)
            code, out_b, err_b = run_cargo_rattle("add", zip_b.as_uri())
        self.assertEqual(code, 0, err_b)
        self.assertIn("warning: the packages `dep-a` and `dep-b` both provide the crate `shared`", out_b)
        self.assertIn("it has the crate `shared`", out_b)

    def test_notes_other_crate_names_for_index_record(self):
        idx = make_index(self.root / "idx", {
            "vintage": [{"vers": "0.4.2", "crates": ["keys", "vintage"]}],
            "plain-pkg": [{"vers": "0.1.0", "crates": ["plain_pkg"]}],
        })
        prog = self._program()
        with _cwd(prog):
            code, out1, err1 = run_cargo_rattle("add", "vintage", "--index", str(idx))
            self.assertEqual(code, 0, err1)
            self.assertIn("it has the crate `keys`", out1)
            code, out2, err2 = run_cargo_rattle("add", "plain-pkg", "--index", str(idx))
            self.assertEqual(code, 0, err2)
            self.assertNotIn("it has the crate", out2)


if __name__ == "__main__":
    unittest.main()
