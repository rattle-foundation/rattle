# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""The minimum macOS version check, with the OS queries mocked on any host."""
import subprocess
import unittest
import unittest.mock as mock

from test_cargo_rattle import cargo_rattle as m


class MacOSVersionTests(unittest.TestCase):
    def check(self, version, response=None, *, failure=None):
        with mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m._platform, "mac_ver", return_value=(version, ("", "", ""), "arm64")), \
                mock.patch.object(m.subprocess, "run", return_value=response, side_effect=failure):
            return m._doctor_check_os()

    def test_unknown_version_is_not_reported_as_ok(self):
        for version, response, failure in (
            ("", None, OSError("no sw_vers")),
            ("", subprocess.CompletedProcess([], 0, "", ""), None),
            ("", subprocess.CompletedProcess([], 1, "15.4\n", ""), None),
            ("15.apple", subprocess.CompletedProcess([], 0, "bad", ""), None),
        ):
            with self.subTest(version=version, response=response, failure=failure):
                status, label, detail, fix = self.check(version, response, failure=failure)
                self.assertEqual((status, label), ("warning", "macOS"))
                self.assertIn("sw_vers", fix)

    def test_failed_query_does_not_replace_a_known_old_version(self):
        failed = subprocess.CompletedProcess([], 1, "15.4\n", "")
        self.assertEqual(self.check("10.15", failed)[:3], ("error", "macOS", "10.15"))
        status, label, detail, _ = self.check("10.16", failed)
        self.assertEqual((status, label), ("warning", "macOS"))
        self.assertTrue(detail.startswith("10.16"))

    def test_valid_fallback_and_supported_and_old_versions(self):
        ok = subprocess.CompletedProcess([], 0, "15.4\n", "")
        for version, status, detail in (
            ("", "ok", "15.4"), ("bad", "ok", "15.4"), ("10.16", "ok", "15.4"),
            ("14.6.1", "error", "14.6.1"), ("15.0", "ok", "15.0"), ("27.0.1", "ok", "27.0.1"),
        ):
            with self.subTest(version=version):
                self.assertEqual(self.check(version, ok)[:3], (status, "macOS", detail))
