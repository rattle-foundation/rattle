# Copyright 2026 Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for RFC #723: `from` in `requires` and package addresses in records."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CARGO_RATTLE = TESTS_DIR.parent / "cargo-rattle"


def load_module():
    spec = importlib.util.spec_from_loader(
        "cargo_rattle_rfc723",
        importlib.machinery.SourceFileLoader("cargo_rattle_rfc723", str(CARGO_RATTLE)),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_cli(*args, cwd):
    env = os.environ.copy()
    env.pop("RATTLE_COMPILER", None)
    r = subprocess.run(
        [sys.executable, str(CARGO_RATTLE), *args],
        cwd=str(cwd), capture_output=True, text=True, env=env,
    )
    return r.returncode, r.stdout, r.stderr


def make_version_record(name, vers, *, from_addr=None, requires=None, sha="a" * 64):
    rec = {
        "t": "version",
        "vers": vers,
        "url": f"https://github.com/someone/{name}/releases/download/v{vers}/{name}-{vers}.zip",
        "sha256": sha,
        "size": 1024,
        "crates": [name.replace("-", "_")],
        "requires": requires if requires is not None else {},
        "license": "Apache-2.0",
    }
    if from_addr is not None:
        rec["from"] = from_addr
    return rec


def write_index_pkg(index: Path, name: str, records: list):
    folder = index / "packages" / name[:2]
    folder.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"t": "owners", "github": [{"id": 1, "login": "someone"}]})]
    lines += [json.dumps(r) for r in records]
    (folder / f"{name}.json").write_text("\n".join(lines) + "\n", encoding="utf-8")


class AddressValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_valid_addresses(self):
        valid = [
            "github.com/someone/http",
            "github.com/someone/ascii",
            "example.org/sse_events",
            "gitlab.com/owner/repo/subfolder",
            "codeberg.org/user/project-v2",
            "a.io/x",
            "maraca.dev/seeds/hex_codec~1.0",
        ]
        for addr in valid:
            with self.subTest(addr=addr):
                self.assertIsNone(self.mod.address_problem(addr))

    def test_invalid_addresses(self):
        invalid = [
            "",
            "my.domain.io",  # missing path
            "https://github.com/someone/http",
            "HTTPS://github.com/someone/http",
            "github.com:443/someone/http",
            "127.0.0.1/someone/http",
            "github.com/someone/HTTP",
            "github.com/someone/http/",
            "github.com//double",
            "github.com/./dot",
            "github.com/../parent",
            "github.com/someone/http.git",
            "github.com/someone/foo bar",
            "github.com/someone/foo+bar",
            "github.com/someone/foo%20bar",
            "github.com/" + "a" * 200,
        ]
        for addr in invalid:
            with self.subTest(addr=addr):
                self.assertIsNotNone(self.mod.address_problem(addr), addr)

    def test_shared_address_vectors(self):
        """The shared vectors of rattle/tests/packages/addresses.json, which rattle/bazel/crates.bzl,
        crate_index.py and cargo-rattle all have to accept and refuse, so the three cannot drift apart."""
        vectors = json.loads((TESTS_DIR.parents[2] / "rattle" / "tests" / "packages" / "addresses.json").read_text(encoding="utf-8"))
        self.assertTrue(vectors["valid"])
        self.assertTrue(vectors["invalid"])
        for addr in vectors["valid"]:
            with self.subTest(addr=addr):
                self.assertIsNone(self.mod.address_problem(addr))
                self.assertEqual(self.mod._address(addr, "from"), addr)
        for vector in vectors["invalid"]:
            with self.subTest(case=vector["case"], addr=vector["address"]):
                self.assertIsNotNone(self.mod.address_problem(vector["address"]))
                with self.assertRaises(self.mod.Refusal):
                    self.mod._address(vector["address"], "from")


class RecordAndPackageFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_check_version_record_accepts_legacy_and_new_requires(self):
        legacy = make_version_record("http", "0.1.0", requires={"ascii": "0.2.0"})
        self.mod.check_version_record(legacy, "http")

        new_form = make_version_record(
            "http",
            "0.1.1",
            from_addr="github.com/someone/http",
            requires={"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
        )
        self.mod.check_version_record(new_form, "http")

    def test_check_version_record_rejects_bad_requires_objects(self):
        bad_cases = [
            {"ascii": {"version": "0.2.0"}},  # missing `from`
            {"ascii": {"from": "github.com/someone/ascii", "version": "0.2.0"}},  # wrong key order
            {"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii", "extra": 1}},
            {"ascii": {"version": "0.2.0", "from": "https://github.com/someone/ascii"}},
        ]
        for reqs in bad_cases:
            with self.subTest(reqs=reqs):
                rec = make_version_record("http", "0.1.0", requires=reqs)
                with self.assertRaises(self.mod.Refusal):
                    self.mod.check_version_record(rec, "http")

    def test_package_file_enforces_single_address_per_name(self):
        rec1 = make_version_record("http", "0.1.0", from_addr="github.com/alice/http")
        rec2_same = make_version_record("http", "0.1.1", from_addr="github.com/alice/http", sha="b" * 64)
        rec2_diff = make_version_record("http", "0.1.1", from_addr="github.com/bob/http", sha="b" * 64)

        good_data = (json.dumps(rec1) + "\n" + json.dumps(rec2_same) + "\n").encode("utf-8")
        pf = self.mod.PackageFile(good_data, "http")
        self.assertEqual(pf.address, "github.com/alice/http")

        bad_data = (json.dumps(rec1) + "\n" + json.dumps(rec2_diff) + "\n").encode("utf-8")
        with self.assertRaises(self.mod.Refusal) as ctx:
            self.mod.PackageFile(bad_data, "http")
        self.assertIn("one name in an index belongs to one address", ctx.exception.detail)

        rec2_omitted = make_version_record("http", "0.1.2", from_addr=None, sha="c" * 64)
        omitted_data = (json.dumps(rec1) + "\n" + json.dumps(rec2_omitted) + "\n").encode("utf-8")
        with self.assertRaises(self.mod.Refusal) as ctx2:
            self.mod.PackageFile(omitted_data, "http")
        self.assertIn("omits `from`", ctx2.exception.detail)


class AddAndUpdateResolverTests(unittest.TestCase):
    def test_add_and_update_resolve_matching_from(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.0", from_addr="github.com/someone/ascii", sha="1" * 64),
            ])
            write_index_pkg(index, "http", [
                make_version_record(
                    "http",
                    "0.1.0",
                    from_addr="github.com/someone/http",
                    requires={"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
                    sha="2" * 64,
                ),
            ])
            prog = root / "app"
            prog.mkdir()
            (prog / "Rattle.json").write_text(json.dumps({"packages": {}}) + "\n", encoding="utf-8")

            code, out, err = run_cli("add", "http", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            self.assertIn("added ascii 0.2.0, which http needs", out + err)
            manifest = json.loads((prog / "Rattle.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["packages"]["http"]["version"], "0.1.0")
            # The entry of a required package has a `from`, which the build compares (rfcs/0000-packages.md).
            self.assertEqual(manifest["packages"]["ascii"]["from"], "github.com/someone/ascii")
            self.assertEqual(manifest["packages"]["http"]["from"], "github.com/someone/http")

            code, out, err = run_cli("update", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            manifest = json.loads((prog / "Rattle.json").read_text(encoding="utf-8"))
            self.assertIn("ascii", manifest["packages"])
            self.assertEqual(manifest["packages"]["ascii"]["version"], "0.2.0")

    def test_update_refuses_mismatched_from_in_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.0", from_addr="github.com/other/ascii", sha="1" * 64),
            ])
            write_index_pkg(index, "http", [
                make_version_record(
                    "http",
                    "0.1.0",
                    from_addr="github.com/someone/http",
                    requires={"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
                    sha="2" * 64,
                ),
            ])
            prog = root / "app"
            prog.mkdir()
            (prog / "Rattle.json").write_text(json.dumps({"packages": {}}) + "\n", encoding="utf-8")

            # `add` adds what a package needs, so it refuses here already, and `update` does for a written entry
            before = (prog / "Rattle.json").read_bytes()
            code, out, err = run_cli("add", "http", "--index", str(index), cwd=prog)
            self.assertNotEqual(code, 0)
            self.assertIn("github.com/someone/ascii", out + err)
            self.assertIn("github.com/other/ascii", out + err)
            self.assertEqual((prog / "Rattle.json").read_bytes(), before)
            entry = {"version": "0.1.0", "url": "https://example.org/http-0.1.0.zip", "sha256": "2" * 64}
            (prog / "Rattle.json").write_text(json.dumps({"packages": {"http": entry}}) + "\n", encoding="utf-8")
            code, out, err = run_cli("update", "--index", str(index), cwd=prog)
            self.assertNotEqual(code, 0, out + err)
            self.assertIn("github.com/someone/ascii", out + err)
            self.assertIn("github.com/other/ascii", out + err)

    def test_update_refuses_two_packages_requiring_different_from(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "hex", [
                make_version_record("hex", "0.1.0", from_addr="github.com/alice/hex", sha="1" * 64),
            ])
            write_index_pkg(index, "alpha", [
                make_version_record(
                    "alpha",
                    "0.1.0",
                    from_addr="github.com/a/alpha",
                    requires={"hex": {"version": "0.1.0", "from": "github.com/alice/hex"}},
                    sha="2" * 64,
                ),
            ])
            write_index_pkg(index, "beta", [
                make_version_record(
                    "beta",
                    "0.1.0",
                    from_addr="github.com/b/beta",
                    requires={"hex": {"version": "0.1.0", "from": "github.com/bob/hex"}},
                    sha="3" * 64,
                ),
            ])
            prog = root / "app"
            prog.mkdir()
            (prog / "Rattle.json").write_text(json.dumps({"packages": {}}) + "\n", encoding="utf-8")

            for pkg in ("alpha", "beta"):
                code, out, err = run_cli("add", pkg, "--index", str(index), cwd=prog)
                self.assertEqual(code, 0, out + err)

            code, out, err = run_cli("update", "--index", str(index), cwd=prog)
            self.assertNotEqual(code, 0)
            msg = out + err
            self.assertIn("alpha 0.1.0", msg)
            self.assertIn("beta 0.1.0", msg)
            self.assertIn("github.com/alice/hex", msg)
            self.assertIn("github.com/bob/hex", msg)

    def test_update_warns_unchecked_from_on_fixed_path_dep_and_lock_keeps_from(self):
        """@AlxcBTW #1 & #2: fixed path dep triggers warning; lock preserves `from`."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "http", [
                make_version_record(
                    "http",
                    "0.1.0",
                    from_addr="github.com/someone/http",
                    requires={"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
                    sha="2" * 64,
                ),
            ])
            local_ascii = root / "local_ascii"
            local_ascii.mkdir()
            (local_ascii / "Rattle.json").write_text(
                json.dumps({"name": "ascii", "version": "0.2.0", "crates": {"ascii": {"path": "."}}}) + "\n",
                encoding="utf-8",
            )
            prog = root / "app"
            prog.mkdir()
            (prog / "Rattle.json").write_text(
                json.dumps({"packages": {"ascii": {"version": "0.2.0", "path": "../local_ascii"}}}) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli("add", "http", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            code, out, err = run_cli("update", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            self.assertIn("warning: http 0.1.0 asks for ascii from \"github.com/someone/ascii\", which was not checked", out)
            lock = json.loads((prog / "Rattle.lock.json").read_text(encoding="utf-8"))
            http_lock = next(p for p in lock["packages"] if p["name"] == "http")
            self.assertEqual(
                http_lock["requires"]["ascii"],
                {"version": "0.2.0", "from": "github.com/someone/ascii"},
            )

    def test_update_checks_local_root_and_path_package_from(self):
        """@PrivacyOnion #1: local root manifest and path packages keep `from`."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.0", from_addr="github.com/other/ascii", sha="1" * 64),
            ])
            prog = root / "app"
            prog.mkdir()
            (prog / "Rattle.json").write_text(
                json.dumps({
                    "requires": {"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
                    "packages": {},
                }) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli("update", "--index", str(index), cwd=prog)
            self.assertNotEqual(code, 0)
            self.assertIn("github.com/someone/ascii", out + err)
            self.assertIn("github.com/other/ascii", out + err)

            # Two path packages asking for `hex` from different addresses must be refused.
            for pkg, addr in (("p1", "github.com/alice/hex"), ("p2", "github.com/bob/hex")):
                d = root / pkg
                d.mkdir()
                (d / "Rattle.json").write_text(
                    json.dumps({
                        "name": pkg,
                        "version": "0.1.0",
                        "requires": {"hex": {"version": "0.1.0", "from": addr}},
                        "crates": {pkg: {"path": "."}},
                    }) + "\n",
                    encoding="utf-8",
                )
            prog2 = root / "app2"
            prog2.mkdir()
            (prog2 / "Rattle.json").write_text(
                json.dumps({
                    "packages": {
                        "p1": {"version": "0.1.0", "path": "../p1"},
                        "p2": {"version": "0.1.0", "path": "../p2"},
                    }
                }) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli("update", "--index", str(index), cwd=prog2)
            self.assertNotEqual(code, 0)
            self.assertIn("github.com/alice/hex", out + err)
            self.assertIn("github.com/bob/hex", out + err)

    def test_update_upgrades_legacy_movable_dep_to_addressed_release(self):
        """CodeRabbit #2: movable legacy 0.2.0 (no `from`) upgrades to compatible 0.2.1 (with `from`)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.0", from_addr=None, sha="1" * 64),
                make_version_record("ascii", "0.2.1", from_addr="github.com/someone/ascii", sha="9" * 64),
            ])
            write_index_pkg(index, "http", [
                make_version_record(
                    "http",
                    "0.1.0",
                    from_addr="github.com/someone/http",
                    requires={"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
                    sha="2" * 64,
                ),
            ])
            prog = root / "app"
            prog.mkdir()
            (prog / "Rattle.json").write_text(json.dumps({"packages": {}}) + "\n", encoding="utf-8")
            code, out, err = run_cli("add", "ascii@0.2.0", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            code, out, err = run_cli("add", "http", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            code, out, err = run_cli("update", "http", "--index", str(index), cwd=prog)
            self.assertEqual(code, 0, out + err)
            manifest = json.loads((prog / "Rattle.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["packages"]["ascii"]["version"], "0.2.1")

    def test_update_never_downgrades_to_older_addressed_backport_and_terminates(self):
        """@AlxcBTW review: never downgrade 0.2.5 (no `from`) to older 0.2.1 (with `from`),
        and terminate cleanly when a second holder requires 0.2.5."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.5", from_addr=None, sha="5" * 64),
                make_version_record("ascii", "0.2.1", from_addr="github.com/someone/ascii", sha="1" * 64),
            ])
            write_index_pkg(index, "alpha", [
                make_version_record(
                    "alpha",
                    "0.1.0",
                    from_addr="github.com/a/alpha",
                    requires={"ascii": {"version": "0.2.1", "from": "github.com/someone/ascii"}},
                    sha="2" * 64,
                ),
            ])
            write_index_pkg(index, "beta", [
                make_version_record(
                    "beta",
                    "0.1.0",
                    from_addr="github.com/b/beta",
                    requires={"ascii": "0.2.5"},
                    sha="3" * 64,
                ),
            ])

            # Case 1: single holder (alpha) with ascii 0.2.5 listed must refuse, not downgrade.
            prog1 = root / "app1"
            prog1.mkdir()
            (prog1 / "Rattle.json").write_text(json.dumps({"packages": {}}) + "\n", encoding="utf-8")
            for pkg in ("ascii@0.2.5", "alpha"):
                code, out, err = run_cli("add", pkg, "--index", str(index), cwd=prog1)
                self.assertEqual(code, 0, out + err)
            code, out, err = run_cli("update", "--index", str(index), cwd=prog1)
            self.assertNotEqual(code, 0)
            self.assertIn("github.com/someone/ascii", out + err)
            self.assertIn("no `from` address", out + err)
            manifest1 = json.loads((prog1 / "Rattle.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest1["packages"]["ascii"]["version"], "0.2.5")

            # Case 2: alpha (wants 0.2.1 with `from`) + beta (wants 0.2.5) must refuse quickly,
            # never oscillating between 0.2.1 and 0.2.5.
            prog2 = root / "app2"
            prog2.mkdir()
            (prog2 / "Rattle.json").write_text(json.dumps({"packages": {}}) + "\n", encoding="utf-8")
            for pkg in ("ascii@0.2.5", "alpha", "beta"):
                code, out, err = run_cli("add", pkg, "--index", str(index), cwd=prog2)
                self.assertEqual(code, 0, out + err)
            env = os.environ.copy()
            env.pop("RATTLE_COMPILER", None)
            proc = subprocess.run(
                [sys.executable, str(CARGO_RATTLE), "update", "--index", str(index)],
                cwd=str(prog2), capture_output=True, text=True, env=env, timeout=5,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("github.com/someone/ascii", proc.stdout + proc.stderr)
            self.assertIn("no `from` address", proc.stdout + proc.stderr)

    def test_workspace_member_from_mismatch_with_index_refused(self):
        """A real workspace member asking for `ascii` from one address is refused when the index lists another."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.0", from_addr="github.com/other/ascii", sha="1" * 64),
            ])
            ws = root / "ws"
            ws.mkdir()
            member = ws / "member1"
            member.mkdir()
            (member / "Rattle.json").write_text(
                json.dumps({
                    "name": "member1",
                    "version": "0.1.0",
                    "requires": {"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}},
                    "crates": {"member1": {"path": "."}},
                }) + "\n",
                encoding="utf-8",
            )
            (ws / "Rattle.json").write_text(
                json.dumps({"workspace": {"members": ["member1"]}}) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli("update", "--index", str(index), cwd=ws)
            self.assertNotEqual(code, 0)
            msg = out + err
            self.assertIn("github.com/someone/ascii", msg)
            self.assertIn("github.com/other/ascii", msg)

    def test_workspace_two_members_disagreeing_on_from_refused(self):
        """Two members of one workspace asking for the same package under different `from` addresses are refused."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "index"
            write_index_pkg(index, "ascii", [
                make_version_record("ascii", "0.2.0", from_addr="github.com/someone/ascii", sha="1" * 64),
            ])
            ws = root / "ws"
            ws.mkdir()
            for member_name, addr in (("member1", "github.com/someone/ascii"), ("member2", "github.com/other/ascii")):
                d = ws / member_name
                d.mkdir()
                (d / "Rattle.json").write_text(
                    json.dumps({
                        "name": member_name,
                        "version": "0.1.0",
                        "requires": {"ascii": {"version": "0.2.0", "from": addr}},
                        "crates": {member_name: {"path": "."}},
                    }) + "\n",
                    encoding="utf-8",
                )
            (ws / "Rattle.json").write_text(
                json.dumps({"workspace": {"members": ["member1", "member2"]}}) + "\n",
                encoding="utf-8",
            )
            code, out, err = run_cli("update", "--index", str(index), cwd=ws)
            self.assertNotEqual(code, 0)
            msg = out + err
            self.assertIn("github.com/someone/ascii", msg)
            self.assertIn("github.com/other/ascii", msg)


class TestAddressProtocolCase(unittest.TestCase):
    """address_problem should recognise uppercase/lowercase protocol prefixes."""

    def test_uppercase_protocol_prefix_refused(self):
        mod = load_module()
        # All uppercase
        problem = mod.address_problem("HTTPS:github.com/someone/http")
        self.assertIsNotNone(problem)
        self.assertIn("protocol", problem.lower())
        self.assertNotIn("port", problem.lower())

        # All uppercase with HTTP
        problem = mod.address_problem("HTTP:github.com/someone/http")
        self.assertIsNotNone(problem)
        self.assertIn("protocol", problem.lower())
        self.assertNotIn("port", problem.lower())

        # Mixed case
        problem = mod.address_problem("Https:github.com/someone/http")
        self.assertIsNotNone(problem)
        self.assertIn("protocol", problem.lower())
        self.assertNotIn("port", problem.lower())

        problem = mod.address_problem("HtTP:github.com/someone/http")
        self.assertIsNotNone(problem)
        self.assertIn("protocol", problem.lower())
        self.assertNotIn("port", problem.lower())


if __name__ == "__main__":
    unittest.main()
