# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the `"axioms"` setting in Rattle.json: validation, `--axiom` flags, caching,
kept results, records, status, JSON output and the real compiler end-to-end."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_prove import ProveBase, REAL


def _prove_refused(case, folder, expected, status=1):
    got, _, err = case.prove(folder)
    case.assertEqual(got, status, err)
    case.assertIn(expected, err)
    case.assertNotIn("Proved", err)
    return err


def write(path, text=""):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


# ---------------------------------------------------------------------------
# Mocked unit tests (no real compiler)
# ---------------------------------------------------------------------------

class AxiomSettings(ProveBase):
    """The `"axioms"` setting is validated before any step runs."""

    def lib(self, **settings):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        if settings:
            data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
            data["crates"]["sift"].update(settings)
            write(pkg / "Rattle.json", json.dumps(data))
        return pkg

    def test_valid_axioms_pass_to_every_step(self):
        pkg = self.lib(axioms=["Prim.Axiom.lem"])
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        for i in range(len(self.exec.calls)):
            step = self.exec.steps()[i]
            if step in ("contracts", "theorem", "typing", "verdict"):
                self.assertEqual(self.exec.words(i, "--axiom"), ["Prim.Axiom.lem"])

    def test_multiple_axioms_sorted(self):
        pkg = self.lib(axioms=["Prim.Axiom.lem", "Prim.Axiom.ac"])
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        for i in range(len(self.exec.calls)):
            step = self.exec.steps()[i]
            if step in ("contracts", "theorem", "typing", "verdict"):
                self.assertEqual(self.exec.words(i, "--axiom"), ["Prim.Axiom.ac", "Prim.Axiom.lem"])

    def prove_refused(self, folder, expected, status=1):
        return _prove_refused(self, folder, expected, status)

    def test_bad_type_string(self):
        pkg = self.lib(axioms="Prim.Axiom.lem")
        self.prove_refused(pkg, "has to be a list of axiom names")
        self.assertEqual(self.exec.calls, [])

    def test_bad_type_int(self):
        pkg = self.lib(axioms=1)
        self.prove_refused(pkg, "has to be a list of axiom names")

    def test_bad_type_list_of_ints(self):
        pkg = self.lib(axioms=[1])
        self.prove_refused(pkg, "has to be a list of axiom names")

    def test_none(self):
        pkg = self.lib(axioms=None)
        self.prove_refused(pkg, "has to be a list of axiom names")

    def test_duplicate_names(self):
        pkg = self.lib(axioms=["Prim.Axiom.lem", "Prim.Axiom.lem"])
        self.prove_refused(pkg, "names an axiom twice")

    def test_unknown_axiom_added_postulate(self):
        pkg = self.lib(axioms=["Added.postulate"])
        err = self.prove_refused(pkg, "not an axiom of the logic")
        self.assertIn("`Added.postulate`", err)
        self.assertNotIn("``Added.postulate``", err)
        self.assertIn("Prim.Axiom.lem", err)
        self.assertIn("Prim.Axiom.ac", err)
        self.assertEqual(self.exec.calls, [])

    def test_unknown_axiom_bogus(self):
        pkg = self.lib(axioms=["Prim.Axiom.bogus"])
        self.prove_refused(pkg, "not an axiom of the logic")


class AxiomPropagation(ProveBase):
    """A crate that depends on one with axioms must list them too."""

    def prove_refused(self, folder, expected, status=1):
        return _prove_refused(self, folder, expected, status)

    def test_direct_dep(self):
        pkg = self.package(self.work / "p", {
            "lib": ("lib", ["std"], {}),
            "app": ("bin", ["lib"], {}),
        })
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["lib"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        err = self.prove_refused(pkg, "the crate `app` needs `lib`, which accepts `Prim.Axiom.lem`")
        self.assertIn('"Prim.Axiom.lem"', err)
        self.assertIn("Rattle.json", err)
        self.assertEqual(self.exec.calls, [])

    def test_transitive_dep(self):
        pkg = self.package(self.work / "p", {
            "base": ("lib", ["std"], {}),
            "mid": ("lib", ["base"], {}),
            "app": ("bin", ["mid"], {}),
        })
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["base"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        self.prove_refused(pkg, "the crate `mid` needs `base`, which accepts `Prim.Axiom.lem`")
        self.assertEqual(self.exec.calls, [])

    def test_transitive_dep_when_mid_lists_but_app_omits(self):
        pkg = self.package(self.work / "p", {
            "base": ("lib", ["std"], {}),
            "mid": ("lib", ["base"], {}),
            "app": ("bin", ["mid"], {}),
        })
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["base"]["axioms"] = ["Prim.Axiom.lem"]
        data["crates"]["mid"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        self.prove_refused(pkg, "the crate `app` needs `mid`, which accepts `Prim.Axiom.lem`")
        self.assertEqual(self.exec.calls, [])

    def test_partial_axioms_missing_one_of_two(self):
        pkg = self.package(self.work / "p", {
            "lib": ("lib", ["std"], {}),
            "app": ("bin", ["lib"], {}),
        })
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["lib"]["axioms"] = ["Prim.Axiom.lem", "Prim.Axiom.ac"]
        data["crates"]["app"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        self.prove_refused(pkg, "the crate `app` needs `lib`, which accepts `Prim.Axiom.ac`")
        self.assertEqual(self.exec.calls, [])

    def test_transitive_dep_direct_check_on_top_crate(self):
        """Calling _axioms_problem directly on `app` catches an axiom from transitive dep `base`."""
        pkg = self.package(self.work / "p", {
            "base": ("lib", ["std"], {}),
            "mid": ("lib", ["base"], {}),
            "app": ("bin", ["mid"], {}),
        })
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["base"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        project = cargo_rattle.load_project(
            cargo_rattle.argparse.Namespace(manifest_path=str(pkg / "Rattle.json"))
        )
        problem = cargo_rattle._axioms_problem(project.crates, "app")
        self.assertIsNotNone(problem)
        self.assertIn("the crate `app` needs `base`, which accepts `Prim.Axiom.lem`", problem)

    def test_propagation_ok_when_parent_lists_it(self):
        pkg = self.package(self.work / "p", {
            "lib": ("lib", ["std"], {}),
            "app": ("bin", ["lib"], {}),
        })
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["lib"]["axioms"] = ["Prim.Axiom.lem"]
        data["crates"]["app"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)


class AxiomLibBin(ProveBase):
    """A single-folder lib+bin inherits axioms cleanly."""

    def test_both_get_axioms(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        write(pkg / "crates/sift/src/main.rt", "fn main() {}\n")
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved `sift`, `sift_main`", err)
        for i in range(len(self.exec.calls)):
            step = self.exec.steps()[i]
            if step in ("contracts", "theorem", "typing", "verdict"):
                self.assertEqual(self.exec.words(i, "--axiom"), ["Prim.Axiom.lem"])


class AxiomStderrNote(ProveBase):
    """prove stderr note names accepted axioms."""

    def test_note_printed_when_axioms_accepted(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.lem", "Prim.Axiom.ac"]
        write(pkg / "Rattle.json", json.dumps(data))
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("proved up to axioms: Prim.Axiom.ac, Prim.Axiom.lem", err)

    def test_no_note_without_axioms(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertNotIn("proved up to axioms", err)


class AxiomJson(ProveBase):
    """prove --message-format json: prove-finished includes "axioms" when set, omits when empty."""

    def test_axioms_in_json(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        lines = [json.loads(line) for line in out.splitlines()]
        finished = lines[-1]
        self.assertEqual(finished["reason"], "prove-finished")
        self.assertEqual(finished["axioms"], ["Prim.Axiom.lem"])

    def test_no_axioms_key_when_empty(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        lines = [json.loads(line) for line in out.splitlines()]
        finished = lines[-1]
        self.assertNotIn("axioms", finished)


class AxiomCache(ProveBase):
    """ProveCache invalidation: cached step from run with axioms is NOT reused when axioms change."""

    def _prove_with_fake_cache(self, pkg):
        def make_cache(command, cwd, env, what):
            result = self.exec(command, cwd, env, what)
            if command[1] in ("contracts", "theorem", "typing", "verdict") and result[0] == 0:
                output = Path(command[command.index("--output") + 1])
                cache_dir = Path(str(output) + ".cache")
                cache_dir.mkdir(parents=True, exist_ok=True)
                write(cache_dir / "entry.oantt", "cached\n")
            return result

        with mock.patch.object(cargo_rattle, "_prove_exec", make_cache):
            return self.prove(pkg)

    def test_cache_reused_when_same_axioms_and_invalidated_when_changed_or_removed(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))

        status, _, err = self._prove_with_fake_cache(pkg)
        self.assertEqual(status, 0, err)
        self.assertNotIn("Reused", err)

        # Identical run reuses cache
        status, _, err = self._prove_with_fake_cache(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Reused", err)

        # Changing axioms invalidates cache
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.ac"]
        write(pkg / "Rattle.json", json.dumps(data))
        self.exec.calls.clear()
        status, _, err = self._prove_with_fake_cache(pkg)
        self.assertEqual(status, 0, err)
        self.assertNotIn("Reused", err)
        for i in range(len(self.exec.calls)):
            if self.exec.steps()[i] == "theorem":
                self.assertEqual(self.exec.words(i, "--axiom"), ["Prim.Axiom.ac"])

        # Removing axioms invalidates cache
        del data["crates"]["sift"]["axioms"]
        write(pkg / "Rattle.json", json.dumps(data))
        self.exec.calls.clear()
        status, _, err = self._prove_with_fake_cache(pkg)
        self.assertEqual(status, 0, err)
        self.assertNotIn("Reused", err)
        for i in range(len(self.exec.calls)):
            if self.exec.steps()[i] == "theorem":
                self.assertEqual(self.exec.words(i, "--axiom"), [])


class AxiomKeptResults(ProveBase):
    """Kept library results (--keep-proved / --proved) are NOT reused after axioms change."""

    def test_kept_result_invalidated_when_axioms_change(self):
        from test_prove_kept import ReadingExec
        self.exec = ReadingExec()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)

        kept_dir = self.work / "kept"
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))

        status, _, err = self.prove(pkg, "--no-cache", "--keep-proved", str(kept_dir))
        self.assertEqual(status, 0, err)

        # Unchanged axioms: takes kept result
        status, _, err = self.prove(pkg, "--proved", str(kept_dir))
        self.assertEqual(status, 0, err)
        self.assertIn("Taking", err)

        # Changed axioms: does NOT take kept result
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.ac"]
        write(pkg / "Rattle.json", json.dumps(data))
        status, _, err = self.prove(pkg, "--proved", str(kept_dir))
        self.assertEqual(status, 0, err)
        self.assertNotIn("Taking", err)

        # Removed axioms: does NOT take kept result
        del data["crates"]["sift"]["axioms"]
        write(pkg / "Rattle.json", json.dumps(data))
        status, _, err = self.prove(pkg, "--proved", str(kept_dir))
        self.assertEqual(status, 0, err)
        self.assertNotIn("Taking", err)


class AxiomRecord(ProveBase):
    """Status record invalidation: kept verdict record is NOT reused after axioms change."""

    def test_record_not_reused_after_axioms_change(self):
        from test_status import Writer, write_package, APP
        folder = self.work / "pkg"
        folder.mkdir()
        self.exec = Writer()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        write_package(folder, {"app": {"path": ".", "deps": ["std"], "axioms": ["Prim.Axiom.lem"]}},
                      {"src/main.rt": APP})
        status, _, err = self.prove(folder)
        self.assertEqual(status, 0, err)

        # Remove axioms from Rattle.json without re-proving
        data = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        del data["crates"]["app"]["axioms"]
        write(folder / "Rattle.json", json.dumps(data))

        code, out, err = run_cargo_rattle("status", "--manifest-path", str(folder / "Rattle.json"),
                                          "--compiler", str(self.compiler), "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["summary"]["proved"], 0)
        self.assertEqual(report["summary"]["proved-up-to"], 0)
        self.assertIn("the axioms of `app` differ from those that were proved", report["crates"][0]["why"])


class AxiomSidecar(ProveBase):
    """Verdict .axioms sidecar file is copied to target/prove/bin/<name>.axioms."""

    def test_sidecar_copied_for_lib_and_program(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        write(pkg / "crates/sift/src/main.rt", "fn main() {}\n")
        data = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        data["crates"]["sift"]["axioms"] = ["Prim.Axiom.lem"]
        write(pkg / "Rattle.json", json.dumps(data))

        def make_sidecar(command, cwd, env, what):
            result = self.exec(command, cwd, env, what)
            if command[1] == "verdict" and result[0] == 0:
                output = Path(command[command.index("--output") + 1])
                write(Path(str(output) + ".axioms"), "axiom Prim.Axiom.lem\n")
            return result

        with mock.patch.object(cargo_rattle, "_prove_exec", make_sidecar):
            status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        sidecar = pkg / "target/prove/bin/sift.axioms"
        self.assertTrue(sidecar.is_file(), "sidecar not copied to bin/sift.axioms")
        self.assertIn("Prim.Axiom.lem", sidecar.read_text(encoding="utf-8"))


class AxiomStatus(ProveBase):
    """Status and status --json mark functions proved-up-to, include axiom in up_to."""

    PURE_APP = (
        "#[total]\n"
        "fn answer() -> u8\n"
        "    ensures { result \u2261 1 }\n"
        "{\n"
        "    1\n"
        "}\n"
        "fn main() {\n"
        "    let _ = answer();\n"
        "}\n"
    )

    def test_status_shows_proved_up_to(self):
        from test_status import Writer, write_package
        folder = self.work / "pkg"
        folder.mkdir()
        self.exec = Writer()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        write_package(folder, {"app": {"path": ".", "deps": ["std"], "axioms": ["Prim.Axiom.lem"]}},
                      {"src/main.rt": self.PURE_APP})
        code, _, err = self.prove(folder)
        self.assertEqual(code, 0, err)
        code, out, err = run_cargo_rattle("status", "--manifest-path", str(folder / "Rattle.json"),
                                          "--compiler", str(self.compiler), "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["assumptions"], [])
        self.assertEqual(report["summary"]["proved"], 0)
        self.assertEqual(report["summary"]["proved-up-to"], 1)
        answer_fn = next(f for c in report["crates"] for f in c["functions"] if f["name"] == "app::answer")
        self.assertEqual(answer_fn["state"], "proved-up-to")
        self.assertEqual(answer_fn["up_to"], ["Prim.Axiom.lem"])
        self.assertIn("axioms", report)
        self.assertIn("Prim.Axiom.lem", [a["name"] for a in report["axioms"]])

    def test_status_text_and_lines_name_axioms(self):
        from test_status import Writer, write_package
        folder = self.work / "pkg"
        folder.mkdir()
        self.exec = Writer()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        write_package(folder, {"app": {"path": ".", "deps": ["std"], "axioms": ["Prim.Axiom.lem"]}},
                      {"src/main.rt": self.PURE_APP})
        code, _, err = self.prove(folder)
        self.assertEqual(code, 0, err)
        code, out, err = run_cargo_rattle("status", "--manifest-path", str(folder / "Rattle.json"),
                                          "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertIn("proved-up-to", out)
        self.assertIn("up to Prim.Axiom.lem", out)
        self.assertIn("accepted logic axioms", out)

    def test_status_blocks_on_missing_dep_axiom(self):
        from test_status import Writer, write_package, APP
        folder = self.work / "pkg"
        folder.mkdir()
        self.exec = Writer()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        write_package(
            folder,
            {
                "lib": {"path": "lib", "deps": ["std"], "axioms": ["Prim.Axiom.lem"]},
                "app": {"path": "app", "deps": ["std", "lib"]},
            },
            {"lib/src/lib.rt": "pub fn one() -> u8 { 1 }\n", "app/src/main.rt": APP},
        )
        code, out, err = run_cargo_rattle("status", "--manifest-path", str(folder / "Rattle.json"),
                                          "--compiler", str(self.compiler), "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        app_entry = next(c for c in report["crates"] if c["name"] == "app")
        self.assertEqual(app_entry["state"], "unproved")
        self.assertIn("needs `lib`, which accepts `Prim.Axiom.lem`", app_entry["why"])

    def test_status_handles_non_string_and_unhashable_axiom_entries(self):
        from test_status import Writer, write_package, APP
        for bad_axioms in (["Prim.Axiom.lem", 1], [{}]):
            with self.subTest(bad_axioms=bad_axioms):
                folder = self.work / ("bad_%d" % len(str(bad_axioms)))
                folder.mkdir(exist_ok=True)
                self.exec = Writer()
                with mock.patch.object(cargo_rattle, "_prove_exec", self.exec):
                    write_package(
                        folder,
                        {"app": {"path": ".", "deps": ["std"], "axioms": bad_axioms}},
                        {"src/main.rt": APP},
                    )
                    code, out, err = run_cargo_rattle(
                        "status", "--manifest-path", str(folder / "Rattle.json"),
                        "--compiler", str(self.compiler), "--json",
                    )
                self.assertEqual(code, 0, err)
                report = json.loads(out)
                app_entry = next(c for c in report["crates"] if c["name"] == "app")
                self.assertEqual(app_entry["state"], "unproved")
                self.assertIn("has to be a list of axiom names", app_entry["why"])


# ---------------------------------------------------------------------------
# Real compiler end-to-end test
# ---------------------------------------------------------------------------

@REAL
class RealAxioms(unittest.TestCase):
    """With the real compiler: a small lemma using Prim.Axiom.lem proves when
    "axioms": ["Prim.Axiom.lem"] is set, and is refused when it is removed."""

    LEM_PROOF = (
        "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"
        "from Prim.Axiom use lem\n"
        "from Prim.Native.Nat use \u25cc\u2264\u25cc\n"
        "from native.Bridge use le_prop\n"
        "pub lem_proof : 1 \u2264 9\n"
        "lem_proof = elim (lem (1 \u2264 9) le_prop) [ yes it \u21a6 it | no _ \u21a6 omega ]\n"
    )

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.work = Path(self.dir.name)

    def package(self, with_axioms=True, with_bin=False):
        from test_prove import LIB_SOURCE, PROGRAM
        folder = self.work / ("mini_bin" if with_bin else "mini")
        write(folder / "src/lib.rt", LIB_SOURCE % 1)
        write(folder / "proofs/Lib.antt", self.LEM_PROOF)
        if with_bin:
            write(folder / "src/main.rt", PROGRAM)
        crates = {"mini": {"path": ".", "deps": ["std"]}}
        if with_axioms:
            crates["mini"]["axioms"] = ["Prim.Axiom.lem"]
        write(folder / "Rattle.json",
              json.dumps({"name": "mini", "version": "0.1.0", "crates": crates}))
        return folder

    def prove(self, folder):
        with _cwd(folder):
            return run_cargo_rattle("prove", "--compiler", os.environ["RATTLE_COMPILER"],
                                    "--message-format", "json")

    def test_proves_with_axioms_and_writes_sidecar(self):
        folder = self.package(with_axioms=True, with_bin=True)
        got, out, err = self.prove(folder)
        self.assertEqual(got, 0, err)
        rows = [json.loads(line) for line in out.splitlines()]
        finished = rows[-1]
        self.assertEqual(finished["reason"], "prove-finished")
        self.assertEqual(finished["verdict"], "proved")
        self.assertEqual(finished["axioms"], ["Prim.Axiom.lem"])
        self.assertIn("proved up to axioms: Prim.Axiom.lem", err)
        sidecar = folder / "target/prove/bin/mini.axioms"
        self.assertTrue(sidecar.is_file(), "expected real verdict .axioms sidecar")
        self.assertIn("Prim.Axiom.lem", sidecar.read_text(encoding="utf-8"))

        with _cwd(folder):
            code, status_out, status_err = run_cargo_rattle(
                "status", "--compiler", os.environ["RATTLE_COMPILER"], "--json"
            )
        self.assertEqual(code, 0, status_err)
        report = json.loads(status_out)
        self.assertEqual(report["summary"]["proved"], 0)
        self.assertGreater(report["summary"]["proved-up-to"], 0)
        self.assertIn("Prim.Axiom.lem", [a["name"] for a in report["axioms"]])

    def test_refuses_without_axioms(self):
        folder = self.package(with_axioms=False, with_bin=False)
        got, out, err = self.prove(folder)
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)
        self.assertIn("Prim.Axiom.lem", out + err)


if __name__ == "__main__":
    unittest.main()
