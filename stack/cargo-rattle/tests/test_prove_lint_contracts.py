# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle prove` contract lint warnings (`--warnings allow/warn/deny` and `--lint-contracts`).

Follow the `test_prove.py` harness: `ProveBase`, `make_kit`, `Exec` (the stand-in for `_prove_exec`).

Run: python3 -m unittest discover -s tests -v
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import cargo_rattle
from test_prove import ProveBase, Exec
from test_prove_kept import ReadingExec


class ContractLintBase(ProveBase):
    """Base class for contract lint tests: sets up the mock compiler with lint output."""

    # Exact format emitted by `rattle/compiler/cli/src/lints.rt` + `disk::warn`
    WEAK_WARNING = (
        "warning[unmet_requires]: this `requires` clause of `half` can never hold\n"
        " --> src/lib.rt:3:16\n"
        "  |\n"
        "3 |     requires { \u22a5 }\n"
        "  |                ^\n"
        "\n"
    )
    # Exact summary line emitted by `lints.rt` (`disk::warn` adds no `warning:` prefix)
    SUMMARY_LINE = (
        "1 contract warning. They change nothing that is proved. "
        "To silence one: #[allow(NAME, reason = \"WHY\")] on the function\n"
    )
    # The note the compiler prints when there are 0 warnings
    NOTHING_NOTE = "note: --lint-contracts found nothing to warn of\n"

    def library(self, files=None):
        """A library package with the given extra files."""
        return self.package(self.work / "p", {"sift": ("lib", ["std"], files or {})})

    def say_warnings(self, command, cwd, env, what):
        """Mock that emits a contract warning block and summary on stderr for theorem steps."""
        made = self.exec(command, cwd, env, what)
        if command[1] == "theorem" and "--lint-contracts" in command:
            status, out, err = made
            if status == 0:
                # prepend warning block and summary to stderr
                err = self.WEAK_WARNING + self.SUMMARY_LINE + err
            return status, out, err
        return made

    def say_nothing(self, command, cwd, env, what):
        """Mock that emits the 'nothing to warn of' note for theorem steps with --lint-contracts."""
        made = self.exec(command, cwd, env, what)
        if command[1] == "theorem" and "--lint-contracts" in command:
            status, out, err = made
            if status == 0:
                err = self.NOTHING_NOTE + err
            return status, out, err
        return made

    def patch_exec(self, fn):
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", fn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def json_lines(self, out):
        """Parse JSON lines from stdout text."""
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def finished_line(self, out):
        """Get the prove-finished line from JSON output."""
        lines = self.json_lines(out)
        return next((line for line in lines if line.get("reason") == "prove-finished"), None)


class TestWarningsWarn(ContractLintBase):
    """Default --warnings warn: pass --lint-contracts, show warnings, still print Proved, exit 0."""

    def test_weak_contract_shows_warning_and_proves(self):
        pkg = self.library()
        self.patch_exec(self.say_warnings)
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        self.assertIn("warning[unmet_requires]:", err)
        # --lint-contracts was passed to the theorem step
        theorem_calls = [c for c, _ in self.exec.calls if c[1] == "theorem"]
        self.assertTrue(any("--lint-contracts" in c for c in theorem_calls))

    def test_fine_contract_stays_quiet_and_proves(self):
        pkg = self.library()
        self.patch_exec(self.say_nothing)
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        self.assertNotIn("warning[unmet_requires]:", err)
        # the note is stripped from output
        self.assertNotIn("found nothing to warn of", err)

    def test_json_weak_contract_emits_error_line_and_contract_warnings_count(self):
        pkg = self.library()
        self.patch_exec(self.say_warnings)
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        lines = self.json_lines(out)
        error_lines = [ln for ln in lines if ln.get("reason") == "error" and ln.get("severity") == "warning"]
        self.assertEqual(len(error_lines), 1)
        self.assertEqual(error_lines[0].get("code"), "unmet_requires")
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        self.assertEqual(finished["verdict"], "proved")
        self.assertEqual(finished["exit_status"], 0)
        self.assertEqual(finished["errors"], 0)
        self.assertEqual(finished.get("contract_warnings"), 1)

    def test_refused_proof_still_strips_nothing_to_warn_note(self):
        pkg = self.library()
        original = self.exec.__call__

        error = "error: `f` has goals that its tactic doesn't prove"

        def fail_with_note(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts" in command:
                return 1, "", (error + "\n\n") * 2 + "found 2 errors\n" + self.NOTHING_NOTE
            return original(command, cwd, env, what)

        self.patch_exec(fail_with_note)
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 101, err)
        self.assertEqual(err.count(error), 1, err)
        self.assertIn("found 1 error\n", err)
        self.assertNotIn("found nothing to warn of", err)

    def test_refused_json_keeps_one_error_when_the_lint_note_follows_it(self):
        pkg = self.library()
        original = self.exec.__call__

        error = "error: `f` has goals that its tactic doesn't prove"

        def fail_with_note(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts" in command:
                return 1, "", (error + "\n\n") * 2 + self.NOTHING_NOTE
            return original(command, cwd, env, what)

        self.patch_exec(fail_with_note)
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 101, err)
        self.assertNotIn("found nothing to warn of", out + err)
        self.assertEqual([line["reason"] for line in self.json_lines(out)], ["error", "prove-finished"])
        finished = self.finished_line(out)
        self.assertEqual(finished["verdict"], "refused")
        self.assertEqual(finished["errors"], 1)

    def test_warn_with_proved_notes_unlinted_own_library(self):
        kept = self.work / "kept"
        pkg = self.package(self.work / "p", {
            "low": ("lib", ["std"], {}),
            "app": ("bin", ["std", "low"], {}),
        })
        self.exec = ReadingExec()
        self.patch_exec(self.exec)
        status, _, err = self.prove(pkg, "--keep-proved", str(kept))
        self.assertEqual(status, 0, err)
        self.assertIn("Kept the results of 1 library", err)
        status, _, err = self.prove(pkg, "--proved", str(kept))
        self.assertEqual(status, 0, err)
        self.assertIn("contract warnings were not checked for `low`", err)

    def test_json_fine_contract_has_no_error_lines_and_omits_contract_warnings(self):
        pkg = self.library()
        self.patch_exec(self.say_nothing)
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        lines = self.json_lines(out)
        error_lines = [ln for ln in lines if ln.get("reason") == "error"]
        self.assertEqual(len(error_lines), 0)
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        self.assertNotIn("contract_warnings", finished)


class TestWarningsAllow(ContractLintBase):
    """--warnings allow: do NOT pass --lint-contracts, no contract warning shown, exit 0."""

    def test_allow_does_not_pass_lint_contracts(self):
        pkg = self.library()
        status, out, err = self.prove(pkg, "--warnings", "allow")
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        theorem_calls = [c for c, _ in self.exec.calls if c[1] == "theorem"]
        self.assertFalse(any("--lint-contracts" in c for c in theorem_calls))

    def test_allow_shows_no_contract_warning(self):
        pkg = self.library()
        # Even if the compiler would emit warnings, they are not passed
        self.patch_exec(self.say_warnings)
        status, out, err = self.prove(pkg, "--warnings", "allow")
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        # --lint-contracts not in any theorem call, so say_warnings won't fire
        theorem_calls = [c for c, _ in self.exec.calls if c[1] == "theorem"]
        self.assertFalse(any("--lint-contracts" in c for c in theorem_calls))


class TestWarningsDeny(ContractLintBase):
    """--warnings deny: pass --lint-contracts, show warning, no Proved, exit 101."""

    def test_deny_fails_on_contract_warning(self):
        pkg = self.library()
        self.patch_exec(self.say_warnings)
        status, out, err = self.prove(pkg, "--warnings", "deny")
        self.assertEqual(status, 101)
        self.assertNotIn("Proved", err)
        self.assertIn("contract", err.lower())

    def test_deny_json_verdict_refused(self):
        pkg = self.library()
        self.patch_exec(self.say_warnings)
        status, out, err = self.prove(pkg, "--warnings", "deny", "--message-format", "json")
        self.assertEqual(status, 101)
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        self.assertEqual(finished["verdict"], "refused")
        self.assertIn("contract warnings were found", finished["message"])
        self.assertEqual(finished.get("contract_warnings"), 1)

    def test_deny_leaves_no_record_or_program(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        self.patch_exec(self.say_warnings)
        status, out, err = self.prove(pkg, "--warnings", "deny")
        self.assertEqual(status, 101)
        self.assertNotIn("Proved", err)
        self.assertFalse((pkg / "target" / "prove" / "record.json").exists())
        self.assertFalse((pkg / "target" / "prove" / "bin" / "app").exists())

    def test_deny_does_not_bypass_via_proved_cache(self):
        kept = self.work / "kept"
        pkg = self.library()
        self.exec = ReadingExec()
        self.patch_exec(self.say_warnings)
        # Keep the library under default --warnings warn (succeeds)
        status, _, err = self.prove(pkg, "--keep-proved", str(kept))
        self.assertEqual(status, 0, err)
        self.assertIn("Kept the results of 1 library", err)
        # Now run with --proved and --warnings deny: must NOT bypass warning enforcement
        status, _, err = self.prove(pkg, "--proved", str(kept), "--warnings", "deny")
        self.assertEqual(status, 101, err)
        self.assertNotIn("Proved", err)

    def test_deny_with_keep_proved_keeps_clean_library(self):
        kept = self.work / "kept"
        pkg = self.package(self.work / "p", {
            "low": ("lib", ["std"], {}),
            "app": ("bin", ["std", "low"], {}),
        })
        self.exec = ReadingExec()
        self.patch_exec(self.say_nothing)
        status, _, err = self.prove(pkg, "--warnings", "deny", "--keep-proved", str(kept))
        self.assertEqual(status, 0, err)
        self.assertIn("Kept the results of 1 library", err)

    def test_deny_refuses_when_older_compiler_cannot_lint(self):
        pkg = self.library()
        original = self.exec.__call__

        def fail_on_lint(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts" in command:
                return 1, "", "error: unknown option `--lint-contracts`\n"
            return original(command, cwd, env, what)

        self.patch_exec(fail_on_lint)
        status, out, err = self.prove(pkg, "--warnings", "deny", "--message-format", "json")
        self.assertEqual(status, 101, err)
        self.assertNotIn("Proved", err)
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        # the compiler could not look, which says nothing about the code
        self.assertEqual(finished["verdict"], "failed")
        self.assertIn("does not know `--lint-contracts`", finished["message"])
        self.assertTrue(finished.get("contract_lint_skipped"))

    def test_deny_with_fine_contract_still_proves(self):
        pkg = self.library()
        self.patch_exec(self.say_nothing)
        status, out, err = self.prove(pkg, "--warnings", "deny")
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)


class TestDependencyNotLinted(ContractLintBase):
    """Dependency crate from another package is NOT passed --lint-contracts (own crates only)."""

    def test_other_package_dependency_gets_no_lint_contracts(self):
        self.package(self.work / "dep", {"low": ("lib", ["std"], {})}, name="dep")
        app = self.package(self.work / "p", {"app": ("bin", ["std", "low"], {})})
        manifest = json.loads((app / "Rattle.json").read_text(encoding="utf-8"))
        manifest["packages"] = {"dep": {"version": "0.1.0", "path": "../dep"}}
        write(app / "Rattle.json", json.dumps(manifest))
        status, out, err = self.prove(app)
        self.assertEqual(status, 0, err)
        dep_theorems = [c for c, _ in self.exec.calls
                        if c[1] == "theorem" and "--crate-name" in c and c[c.index("--crate-name") + 1] == "low"]
        own_theorems = [c for c, _ in self.exec.calls
                        if c[1] == "theorem" and "--crate-name" in c and c[c.index("--crate-name") + 1] == "app"
                        and "--tests" not in c]
        self.assertTrue(dep_theorems)
        self.assertTrue(own_theorems)
        self.assertFalse(any("--lint-contracts" in c for c in dep_theorems))
        self.assertTrue(all("--lint-contracts" in c for c in own_theorems))


class TestOlderCompilerFallback(ContractLintBase):
    """When mock theorem fails with unknown option --lint-contracts, prove retries without it."""

    def test_retries_without_lint_contracts(self):
        pkg = self.library()
        original = self.exec.__call__

        def fail_on_lint(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts" in command:
                return 1, "", "error: unknown option `--lint-contracts`\n"
            return original(command, cwd, env, what)

        self.patch_exec(fail_on_lint)
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        self.assertIn("contract warnings are off", err)

    def test_bin_retries_without_lint_contracts(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        original = self.exec.__call__

        def fail_on_lint(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts" in command:
                return 1, "", "error: unknown option `--lint-contracts`\n"
            return original(command, cwd, env, what)

        self.patch_exec(fail_on_lint)
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        self.assertIn("contract warnings are off", err)

    def test_json_reports_contract_lint_skipped_on_older_compiler(self):
        pkg = self.library()
        original = self.exec.__call__

        def fail_on_lint(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts" in command:
                return 1, "", "error: unknown option `--lint-contracts`\n"
            return original(command, cwd, env, what)

        self.patch_exec(fail_on_lint)
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        self.assertTrue(finished.get("contract_lint_skipped"))

    def test_retries_with_lint_contracts_more(self):
        pkg = self.library()
        original = self.exec.__call__

        def fail_on_lint_more(command, cwd, env, what):
            if command[1] == "theorem" and "--lint-contracts-more" in command:
                return 1, "", "error: unknown option `--lint-contracts-more`\n"
            return original(command, cwd, env, what)

        self.patch_exec(fail_on_lint_more)
        status, out, err = self.prove(pkg, "--lint-contracts-more")
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)


class TestUnconfinedAndWithoutContract(ContractLintBase):
    """#[unconfined] and without-contract counts in finish() and prove-finished JSON."""

    def test_unconfined_and_contractless_shows_note(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "src/lib.rt": (
                "#[unconfined]\n"
                "fn prints() {}\n"
                "\n"
                "fn no_contract() {}\n"
            ),
        })})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        # Should show a note about unconfined and without-contract
        self.assertIn("unconfined", err.lower())
        self.assertIn("without a contract of its own", err.lower())
        self.assertIn("cargo rattle status", err)

    def test_all_have_contracts_omits_note(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "src/lib.rt": (
                "fn f() requires { true } ensures { true }\n"
                "{}\n"
            ),
        })})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)
        # No unconfined or without-contract note
        self.assertNotIn("without a contract", err.lower())

    def test_a_function_under_a_cfg_test_of_its_own_is_not_counted(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "src/lib.rt": (
                "fn no_contract() {}\n"
                "#[cfg(test)]\n"
                "fn helper() {}\n"
                "#[cfg(test)]\n"
                "#[unconfined]\n"
                "fn prints() {}\n"
            ),
        })})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("1 function without a contract of its own", err)
        self.assertNotIn("unconfined", err.lower())

    def test_json_reports_unconfined_and_without_contract(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "src/lib.rt": (
                "#[unconfined]\n"
                "fn prints() {}\n"
                "\n"
                "fn no_contract() {}\n"
            ),
        })})
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        self.assertEqual(finished.get("unconfined"), 1)
        self.assertEqual(finished.get("without_contract"), 1)

    def test_json_omits_zero_counts(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "src/lib.rt": "fn f() requires { true } ensures { true }\n{}\n",
        })})
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        finished = self.finished_line(out)
        self.assertIsNotNone(finished)
        self.assertNotIn("unconfined", finished)
        self.assertNotIn("without_contract", finished)


class TestLintContractsMore(ContractLintBase):
    """--lint-contracts-more flag passes both --lint-contracts and --lint-contracts-more."""

    def test_lint_contracts_more_passes_both_flags(self):
        pkg = self.library()
        status, out, err = self.prove(pkg, "--lint-contracts-more")
        self.assertEqual(status, 0, err)
        theorem_calls = [c for c, _ in self.exec.calls if c[1] == "theorem"]
        # At least one theorem call should have both flags
        self.assertTrue(any("--lint-contracts" in c and "--lint-contracts-more" in c for c in theorem_calls))

    def test_lint_contracts_more_with_allow_does_not_pass(self):
        pkg = self.library()
        status, out, err = self.prove(pkg, "--warnings", "allow", "--lint-contracts-more")
        self.assertEqual(status, 0, err)
        theorem_calls = [c for c, _ in self.exec.calls if c[1] == "theorem"]
        self.assertFalse(any("--lint-contracts" in c for c in theorem_calls))


if __name__ == "__main__":
    unittest.main()