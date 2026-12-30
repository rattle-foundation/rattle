# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle prove --run-tests`."""

import json
import os
import stat
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from test_build import make_compiler, write
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_prove import make_kit

REAL = os.environ.get("RATTLE_COMPILER")

FAKE_COMPILER = """#!/bin/sh
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
printf '%s\\n' "$*" >> "$DIR/calls.log"
step=$1
out= root= crate= prev=
for word in "$@"; do
    case "$prev" in
        --output|--codegen-output|--export-output)
            mkdir -p "$(dirname "$word")"
            printf 'out' > "$word"
            [ "$prev" = --output ] && out=$word
            ;;
        --crate-name) crate=$word ;;
    esac
    case "$word" in *.rt|*.rs) root=$word ;; esac
    prev=$word
done
if [ "$step" = interface ]; then
    case "$*" in *"--checks x"*) exit 1 ;; esac
fi
if [ "$step" = contract-list ]; then
    printf '{"reason":"crate","version":1,"files":[{"path":"%s"}],"included_files":[]}\\n' "$root" > "$out"
    printf '{"reason":"contracts-finished","version":1}\\n' >> "$out"
    exit 0
fi
if [ "$step" = contracts ] && [ -n "$out" ]; then
    printf 'out' > "$out.below"
    printf 'out' > "$out.layouts"
    printf 'out' > "$out.records"
fi
if [ "$step" = theorem ] && [ -f "$DIR/fail_prove" ]; then
    echo "error: \\`$crate\\` has goals that its tactic doesn't prove" >&2
    exit 101
fi
if [ "$step" = test-list ]; then
    list=$(dirname "$root")/$crate.list
    [ -f "$list" ] || { echo "error: \\`$crate\\` has no tests" >&2; exit 1; }
    cp "$list" "$out"
    exit 0
fi
if [ "$step" = link ]; then
    printf '#!/bin/sh\\necho "output of $1"\\nexit $(( 0x$1 %% 256 ))\\n' > "$out"
    chmod +x "$out"
    exit 0
fi
if [ "$step" = build ]; then
    ex=
    for word in "$@"; do
        case "$word" in app=*) ex=${word#app=}; ex=${ex%%,*} ;; esac
    done
    if [ -n "$ex" ] && grep -q 'DOC_FAIL' "$ex" 2>/dev/null; then
        printf '#!/bin/sh\\necho "doc failure"\\nexit 1\\n' > "$out"
    else
        printf '#!/bin/sh\\necho "doc-ok"\\nexit 0\\n' > "$out"
    fi
    chmod +x "$out"
    exit 0
fi
exit 0
"""


def _make_fake_compiler(folder):
    comp = make_compiler(folder)
    rattle = comp / "rattle"
    rattle.write_text(FAKE_COMPILER, encoding="utf-8", newline="\n")
    rattle.chmod(rattle.stat().st_mode | stat.S_IXUSR)
    make_kit(comp)
    return comp


def _calls(compiler):
    log = Path(compiler) / "calls.log"
    if not log.is_file():
        return []
    return log.read_text(encoding="utf-8").splitlines()


def _test_calls(compiler):
    return [line for line in _calls(compiler) if line.startswith(("test-list ", "link ", "build "))]


class ProveRunTestsCli(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="cargo-rattle-prove-rt-")
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name).resolve()
        self.pkg = self.tmp / "pkg"
        write(self.pkg / "Rattle.json", json.dumps({
            "name": "pkg", "version": "0.1.0",
            "crates": {"pkg": {"path": ".", "deps": ["std"]}},
        }) + "\n")
        write(self.pkg / "src/lib.rt", "pub fn f() {}\n")
        self.comp = make_compiler(self.tmp / "compiler")
        make_kit(self.comp)

    def test_help_mentions_run_tests(self):
        code, out, err = run_cargo_rattle("prove", "--help")
        self.assertEqual(code, 0, err)
        self.assertIn("--run-tests", out)

    def test_check_kit_rejects_run_tests(self):
        code, _, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--check-kit", "--run-tests")
        self.assertEqual(code, 1)
        self.assertIn("--run-tests", err)

    def test_json_format_rejects_run_tests(self):
        with _cwd(self.pkg):
            code, _, err = run_cargo_rattle("prove", "--compiler", str(self.comp),
                                            "--message-format", "json", "--run-tests")
        self.assertEqual(code, 1)
        self.assertIn("--run-tests", err)

    def test_package_flag_rejects_run_tests(self):
        with _cwd(self.pkg):
            code, _, err = run_cargo_rattle("prove", "--compiler", str(self.comp),
                                            "-p", "dep", "--run-tests")
        self.assertEqual(code, 1)
        self.assertIn("--run-tests", err)

    def test_test_parser_defaults_come_from_one_place(self):
        original = cargo_rattle._make_test_parser
        captured = []

        def extended_parser(sub=None):
            parser = original(sub)
            parser.add_argument("--warned", action="store_true", default=False)
            return parser

        project = cargo_rattle.load_project(
            cargo_rattle.argparse.Namespace(manifest_path=str(self.pkg / "Rattle.json"))
        )
        prove_args = cargo_rattle.argparse.Namespace(
            manifest_path=str(self.pkg / "Rattle.json"),
            compiler=str(self.comp),
            run_tests=True,
        )
        with mock.patch.object(cargo_rattle, "_make_test_parser", side_effect=extended_parser), \
             mock.patch.object(cargo_rattle, "run_package_tests", side_effect=captured.append):
            cargo_rattle._prove_run_tests(prove_args, project)
        self.assertEqual(len(captured), 1)
        self.assertFalse(captured[0].warned)
        self.assertEqual(captured[0].rest, [])


@unittest.skipIf(os.name == "nt", "the stand-in compiler is a shell script")
class ProveRunTestsEndToEnd(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="cargo-rattle-prove-rt-")
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name).resolve()
        self.comp = _make_fake_compiler(self.tmp / "compiler")

    def _make_lib_package(self, name="pkg", test_list="132 pkg::tests::good\n", doc_code="let x = 1;"):
        pkg = self.tmp / name
        write(pkg / "Rattle.json", json.dumps({
            "name": name, "version": "0.1.0",
            "features": {"default": ["alpha"], "alpha": [], "extra": []},
            "crates": {name: {"path": ".", "deps": ["std"]}},
        }) + "\n")
        doc = ""
        if doc_code is not None:
            doc = "/// ```\n/// %s\n/// ```\n" % doc_code
        write(pkg / "src/lib.rt", doc + "pub fn f() {}\n\n#[test]\nfn good() {}\n")
        write(pkg / "proofs/Lib.antt", cargo_rattle.DEFAULT_TACTIC + "\n")
        if test_list is not None:
            write(pkg / ("src/%s.list" % name), test_list)
        return pkg

    def _clear_calls(self):
        log = self.comp / "calls.log"
        if log.is_file():
            log.unlink()

    def test_prove_run_tests_runs_unit_and_doc_tests_and_suppresses_note(self):
        pkg = self._make_lib_package()
        with _cwd(pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--no-cache")
        self.assertEqual(code, 0, out + err)
        self.assertIn("`prove` ran no tests", err)
        self.assertEqual(_test_calls(self.comp), [])

        self._clear_calls()
        with _cwd(pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--no-cache", "--run-tests")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("`prove` ran no tests", err)
        self.assertIn("test tests::good ... ok", out)
        self.assertIn("Doc-tests pkg", out)
        self.assertIn("test result: ok. 1 passed; 0 failed", out)

    def test_refused_proof_does_not_run_tests(self):
        pkg = self._make_lib_package()
        write(self.comp / "fail_prove", "1\n")
        with _cwd(pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--no-cache", "--run-tests")
        self.assertEqual(code, 101, out + err)
        self.assertEqual(_test_calls(self.comp), [])
        self.assertNotIn("running ", out)

    def test_timed_out_proof_does_not_run_tests(self):
        pkg = self._make_lib_package()
        with mock.patch.object(cargo_rattle.Prove, "run",
                               side_effect=cargo_rattle.StepTimedOut("step timed out after 1s")):
            with _cwd(pkg):
                code, out, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--no-cache", "--run-tests")
        self.assertEqual(code, 1, out + err)
        self.assertIn("timed out", err)
        self.assertEqual(_test_calls(self.comp), [])

    def test_failing_unit_test_exits_101_after_passing_proof(self):
        pkg = self._make_lib_package(test_list="132 pkg::tests::good\n233 pkg::tests::bad\n")
        with _cwd(pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--no-cache", "--run-tests")
        self.assertEqual(code, 101, out + err)
        self.assertIn("Proved", err)
        self.assertIn("test tests::good ... ok", out)
        self.assertIn("test tests::bad ... FAILED", out)

    def test_failing_doc_test_exits_101_after_passing_proof(self):
        pkg = self._make_lib_package(doc_code="DOC_FAIL")
        with _cwd(pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", str(self.comp), "--no-cache", "--run-tests")
        self.assertEqual(code, 101, out + err)
        self.assertIn("Doc-tests pkg", out)
        self.assertIn("FAILED", out)

    def test_forwards_compatible_flags_to_test_run(self):
        pkg = self._make_lib_package()
        # Generate a valid Rattle.lock.json so --locked passes both prove and test.
        code, out, err = run_cargo_rattle("lock", str(pkg))
        self.assertEqual(code, 0, out + err)
        custom_target = self.tmp / "custom-target"
        empty = self.tmp / "empty"
        empty.mkdir()
        self._clear_calls()
        with mock.patch.object(cargo_rattle, "run_package_tests",
                               wraps=cargo_rattle.run_package_tests) as spy, _cwd(empty):
            code, out, err = run_cargo_rattle(
                "prove",
                "--manifest-path", str(pkg / "Rattle.json"),
                "--target-dir", str(custom_target),
                "--compiler", str(self.comp),
                "--no-cache",
                "--unchecked",
                "--no-default-features",
                "--features", "extra",
                "--locked",
                "--offline",
                "--verbose",
                "-j", "2",
                "--lib",
                "--run-tests",
            )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(spy.call_count, 1)
        targs = spy.call_args.args[0]
        self.assertEqual(Path(targs.manifest_path).resolve(), (pkg / "Rattle.json").resolve())
        self.assertEqual(Path(targs.target_dir).resolve(), custom_target.resolve())
        self.assertEqual(Path(targs.compiler).resolve(), self.comp.resolve())
        self.assertTrue(targs.unchecked)
        self.assertTrue(targs.no_default_features)
        self.assertEqual(targs.features, ["extra"])
        self.assertTrue(targs.locked)
        self.assertTrue(targs.offline)
        self.assertTrue(targs.verbose)
        self.assertEqual(targs.jobs, 2)
        self.assertTrue(targs.lib)
        self.assertEqual(targs.bin, [])
        self.assertTrue((custom_target / "debug" / "test").is_dir())
        calls = _calls(self.comp)
        test_list_calls = [c for c in calls if c.startswith("test-list ")]
        self.assertEqual(len(test_list_calls), 1, calls)
        self.assertIn("--feature pkg/extra", test_list_calls[0])
        self.assertNotIn("--feature pkg/alpha", test_list_calls[0])
        # --unchecked skips runtime checks when compiling test bodies/objects.
        obj_calls = [c for c in calls if c.startswith("object ")]
        self.assertTrue(obj_calls, calls)
        for oc in obj_calls:
            self.assertNotIn("--checks", oc)
        # --verbose prints compiler commands to stderr; --lib skips doc tests.
        self.assertIn("test-list", err)
        self.assertNotIn("Doc-tests", out)

        # Also check --all-features and --quiet.
        self._clear_calls()
        with _cwd(pkg):
            code, out, err = run_cargo_rattle(
                "prove",
                "--compiler", str(self.comp),
                "--no-cache",
                "--all-features",
                "--quiet",
                "--run-tests",
            )
        self.assertEqual(code, 0, out + err)
        test_list_calls = [c for c in _calls(self.comp) if c.startswith("test-list ")]
        self.assertEqual(len(test_list_calls), 1)
        self.assertIn("--feature pkg/alpha", test_list_calls[0])
        self.assertIn("--feature pkg/extra", test_list_calls[0])
        self.assertNotIn("test tests::good ... ok", out)

    def test_lib_and_bin_normalizes_internal_bin_name(self):
        pkg = self.tmp / "combo"
        write(pkg / "Rattle.json", json.dumps({
            "name": "combo", "version": "0.1.0",
            "crates": {"combo": {"path": ".", "deps": ["std"]}},
        }) + "\n")
        write(pkg / "src/lib.rt", "pub fn helper() -> u32 { 1 }\n\n#[test]\nfn lib_test() {}\n")
        write(pkg / "src/main.rt", "fn main() {}\n\n#[test]\nfn bin_test() {}\n")
        write(pkg / "proofs/Lib.antt", cargo_rattle.DEFAULT_TACTIC + "\n")
        write(pkg / "src/combo.list", "132 combo::tests::lib_test\n")
        write(pkg / "src/combo_main.list", "132 combo_main::tests::bin_test\n")

        for flag in ("combo_main", "combo"):
            with _cwd(pkg):
                code, out, err = run_cargo_rattle(
                    "prove", "--compiler", str(self.comp), "--no-cache",
                    "--bin", flag, "--run-tests",
                )
            self.assertEqual(code, 0, "%s: %s" % (flag, out + err))
            self.assertIn("test tests::bin_test ... ok", out)
            self.assertNotIn("lib_test", out)

    def test_manifest_path_runs_selected_package_doc_tests_from_empty_dir(self):
        pkg = self._make_lib_package(name="selected", test_list="132 selected::tests::good\n", doc_code="let x = 1;")
        empty = self.tmp / "no_pkg_here"
        empty.mkdir()
        with _cwd(empty):
            code, out, err = run_cargo_rattle(
                "prove", "--compiler", str(self.comp), "--no-cache",
                "--manifest-path", str(pkg / "Rattle.json"), "--run-tests",
            )
        self.assertEqual(code, 0, out + err)
        self.assertIn("Doc-tests selected", out)
        self.assertIn("test result: ok. 1 passed; 0 failed", out)

        # A failing doc test in the selected package must fail when run from outside.
        write(pkg / "src/lib.rt", "/// ```\n/// DOC_FAIL\n/// ```\npub fn f() {}\n\n#[test]\nfn good() {}\n")
        with _cwd(empty):
            code, out, err = run_cargo_rattle(
                "prove", "--compiler", str(self.comp), "--no-cache",
                "--manifest-path", str(pkg / "Rattle.json"), "--run-tests",
            )
        self.assertEqual(code, 101, out + err)
        self.assertIn("Doc-tests selected", out)
        self.assertIn("FAILED", out)

    def test_manifest_path_runs_selected_package_doc_tests_from_other_package(self):
        selected = self._make_lib_package(name="selected", test_list="132 selected::tests::good\n", doc_code="let x = 1;")
        other = self._make_lib_package(name="other", test_list="132 other::tests::good\n", doc_code="DOC_FAIL")
        with _cwd(other):
            code, out, err = run_cargo_rattle(
                "prove", "--compiler", str(self.comp), "--no-cache",
                "--manifest-path", str(selected / "Rattle.json"), "--run-tests",
            )
        self.assertEqual(code, 0, out + err)
        self.assertIn("Doc-tests selected", out)
        self.assertNotIn("Doc-tests other", out)

    def test_fill_keeps_proved_files_when_a_test_fails(self):
        pkg = self._make_lib_package(test_list="233 pkg::tests::bad\n", doc_code=None)
        old_lib = (pkg / "proofs/Lib.antt").read_bytes()
        new_lib = cargo_rattle.DEFAULT_TACTIC + "\n-- filled\n"
        new_inv = "-- guessed invariant\n"
        fail_marker = self.comp / "fail_prove"
        write(fail_marker, "1\n")

        def fake_fill(args, job):
            fail_marker.unlink()  # verification proof succeeds once filled proofs are written
            return (
                {"Invariants.antt": new_inv, "Lib.antt": new_lib},
                {"Invariants.antt": None, "Lib.antt": old_lib},
            )

        with mock.patch.object(cargo_rattle, "_prove_fill", side_effect=fake_fill):
            with _cwd(pkg):
                code, out, err = run_cargo_rattle(
                    "prove", "--compiler", str(self.comp), "--no-cache", "--fill", "--run-tests",
                )
        self.assertEqual(code, 101, out + err)
        self.assertIn("note: --fill wrote proofs/", err)
        self.assertIn("test tests::bad ... FAILED", out)
        self.assertEqual((pkg / "proofs/Invariants.antt").read_text(encoding="utf-8"), new_inv)
        self.assertEqual((pkg / "proofs/Lib.antt").read_text(encoding="utf-8"), new_lib)
        self.assertFalse((pkg / cargo_rattle._FILL_PENDING).exists())

    def test_fill_rolls_back_and_skips_tests_when_verification_proof_fails(self):
        pkg = self._make_lib_package(test_list="132 pkg::tests::good\n", doc_code=None)
        old_lib = (pkg / "proofs/Lib.antt").read_bytes()
        new_lib = cargo_rattle.DEFAULT_TACTIC + "\n-- bad guess\n"
        new_inv = "-- bad invariant\n"
        write(self.comp / "fail_prove", "1\n")

        def fake_fill(args, job):
            # Keep fail_prove in place so the verification proof fails.
            return (
                {"Invariants.antt": new_inv, "Lib.antt": new_lib},
                {"Invariants.antt": None, "Lib.antt": old_lib},
            )

        with mock.patch.object(cargo_rattle, "_prove_fill", side_effect=fake_fill):
            with _cwd(pkg):
                code, out, err = run_cargo_rattle(
                    "prove", "--compiler", str(self.comp), "--no-cache", "--fill", "--run-tests",
                )
        self.assertEqual(code, 101, out + err)
        self.assertFalse((pkg / "proofs/Invariants.antt").exists())
        self.assertEqual((pkg / "proofs/Lib.antt").read_bytes(), old_lib)
        self.assertEqual(_test_calls(self.comp), [])


@unittest.skipUnless(REAL, "set RATTLE_COMPILER to a compiler package with prove/ to run these")
class WithTheRealCompiler(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="cargo-rattle-prove-rt-real-")
        self.addCleanup(self._td.cleanup)
        self.pkg = Path(self._td.name).resolve() / "realpkg"
        write(self.pkg / "Rattle.json", json.dumps({
            "name": "realpkg", "version": "0.1.0",
            "crates": {"realpkg": {"path": ".", "deps": ["std"]}},
        }) + "\n")
        write(self.pkg / "proofs/Lib.antt", cargo_rattle.DEFAULT_TACTIC + "\n")
        write(self.pkg / "src/lib.rt", textwrap.dedent("""\
            /// ```
            /// assert_eq!(realpkg::inc(41), 42);
            /// ```
            pub fn inc(x: u32) -> u32
                requires { x < 1000 }
                ensures { result ≡ x + 1 }
            {
                x + 1
            }

            #[cfg(test)]
            mod tests {
                use super::*;

                #[test]
                fn inc_works() {
                    assert_eq!(inc(41), 42);
                }
            }
        """))

    def test_real_proof_kit_prove_run_tests_pass_fail_and_refuse(self):
        # 1. Passing proof + passing unit test + passing doc test from outside dir via --manifest-path.
        outside = self.pkg.parent / "outside"
        outside.mkdir()
        with _cwd(outside):
            code, out, err = run_cargo_rattle(
                "prove", "--compiler", REAL, "--manifest-path", str(self.pkg / "Rattle.json"), "--run-tests",
            )
        self.assertEqual(code, 0, out + err)
        self.assertIn("Proved", err)
        self.assertNotIn("`prove` ran no tests", err)
        self.assertIn("test tests::inc_works ... ok", out)
        self.assertIn("Doc-tests realpkg", out)
        self.assertIn("test result: ok. 1 passed; 0 failed", out)

        # 2. Passing proof + failing #[test] -> exits 101.
        write(self.pkg / "src/lib.rt", textwrap.dedent("""\
            pub fn inc(x: u32) -> u32
                requires { x < 1000 }
                ensures { result ≡ x + 1 }
            {
                x + 1
            }

            #[cfg(test)]
            mod tests {
                use super::*;

                #[test]
                fn inc_fails() {
                    assert_eq!(inc(41), 99);
                }
            }
        """))
        with _cwd(self.pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", REAL, "--run-tests")
        self.assertEqual(code, 101, out + err)
        self.assertIn("Proved", err)
        self.assertIn("test tests::inc_fails ... FAILED", out)

        # 3. Refused proof -> exits 101 and runs no tests.
        write(self.pkg / "src/lib.rt", textwrap.dedent("""\
            pub fn inc(x: u32) -> u32
                requires { x < 1000 }
                ensures { result ≡ x + 2 }
            {
                x + 1
            }

            #[cfg(test)]
            mod tests {
                use super::*;

                #[test]
                fn inc_works() {
                    assert_eq!(inc(41), 42);
                }
            }
        """))
        with _cwd(self.pkg):
            code, out, err = run_cargo_rattle("prove", "--compiler", REAL, "--run-tests")
        self.assertEqual(code, 101, out + err)
        self.assertNotIn("running ", out)
        self.assertNotIn("inc_works", out)


if __name__ == "__main__":
    unittest.main()
