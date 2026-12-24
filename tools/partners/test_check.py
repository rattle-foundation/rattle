#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of the pure parts of check.py: python3 -B tools/partners/test_check.py"""
import contextlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402

GOOD = {"projects": [{"name": "bob", "address": "https://example.org/b.git", "commit": "a" * 40,
                      "layout": "third_party", "targets": [["//:bob"], ["//:bob_proved"]]}]}


def run(rc=0, sec=10.0, peak=1, size=5, total="x"):
    return {"rc": rc, "seconds": sec, "peak": peak, "size": size, "sum": total, "log": ""}


class Tests(unittest.TestCase):
    def test_the_list_that_ships_is_valid(self):
        with open(check.HERE / "projects.json", encoding="utf-8") as f:
            projects = check.validate(json.load(f))
        self.assertEqual(projects[0]["name"], "bob")

    def test_only_module_projects_override_the_compiler_pin(self):
        for layout in ("third_party", "sibling", "module"):
            project = dict(GOOD["projects"][0], layout=layout)
            check.validate({"projects": [project]})
            expected = "--override_module=rattle=/t/rattle" if layout == "module" else ""
            self.assertEqual(check.module_flag(project), expected)

    def test_a_branch_instead_of_a_commit_is_refused(self):
        bad = json.loads(json.dumps(GOOD))
        bad["projects"][0]["commit"] = "main"
        with self.assertRaisesRegex(ValueError, "40 hex"):
            check.validate(bad)

    def test_a_label_with_a_space_is_refused(self):
        bad = json.loads(json.dumps(GOOD))
        bad["projects"][0]["targets"] = [["//:bob --config=evil"]]
        with self.assertRaisesRegex(ValueError, "labels"):
            check.validate(bad)

    def test_duplicate_names_are_refused(self):
        bad = {"projects": GOOD["projects"] * 2}
        with self.assertRaisesRegex(ValueError, "unique"):
            check.validate(bad)

    def test_the_commit_of_a_package(self):
        self.assertEqual(check.build_info_commit("| Source | commit `%s` of x |" % ("b" * 40)), "b" * 40)
        with self.assertRaises(ValueError):
            check.build_info_commit("no commit here")

    def test_a_run_line(self):
        out = "noise\n@@RUN@@ rc=0 t0=100.5 t1=112.0 peak=2048\n"
        r = check.run_line(out)
        self.assertEqual((r["rc"], r["seconds"], r["peak"]), (0, 11.5, 2048 * 1024))

    def test_the_hashes_come_from_their_own_lines(self):
        files, bazel = check.hashes("@@FILE@@ bob-1 1171536 ab12\nnoise\n@@BAZEL@@ cd34\n")
        self.assertEqual(files, {"bob-1": (1171536, "ab12")})
        self.assertEqual(bazel, "cd34")

    def test_a_failed_run_keeps_the_log_tail(self):
        r = check.run_line("@@RUN@@ rc=1 t0=1 t1=2 peak=0\n@@LOG@@\nerror: no\n")
        self.assertEqual(r["rc"], 1)
        self.assertIn("error: no", r["log"])

    def test_a_container_that_printed_nothing_is_a_failure(self):
        self.assertEqual(check.run_line("")["rc"], 125)

    def test_identical_products(self):
        line = check.result_line("bob", "c", ["//:bob"], "comp", "pkg", [run(), run()])
        self.assertTrue(line["identical"])
        self.assertEqual(line["sha256"], "x")

    def test_different_products_list_both_hashes(self):
        line = check.result_line("bob", "c", ["//:bob"], "comp", "pkg", [run(total="x"), run(total="y")], 12)
        self.assertFalse(line["identical"])
        self.assertEqual(line["sha256"], ["x", "y"])
        self.assertEqual(line["differing_bytes"], 12)

    def test_no_product_is_not_called_identical(self):
        line = check.result_line("bob", "c", ["//:bob"], "comp", "pkg", [run(rc=1, total=None), run(rc=1, total=None)])
        self.assertIsNone(line["identical"])

    def test_the_table(self):
        line = check.result_line("bob", "c", ["//:bob"], "c" * 64, "pkg", [run(sec=44.5), run(sec=45.0, peak=2**30)])
        text = check.table([line])
        self.assertIn("| bob | `//:bob` | 0, 0 | 44, 45 | 1.0 GiB |", text)
        self.assertIn("yes", text)


class Command(unittest.TestCase):
    def test_a_docker_command_that_starts_with_ssh_is_refused(self):
        for bad in ("ssh host docker", "/usr/bin/ssh -p 22 host docker", "C:/Windows/System32/ssh.exe host docker", ""):
            with self.assertRaisesRegex(ValueError, "ssh"):
                check.Docker(bad, "img", 1, "1g")

    def test_docker_can_speak_ssh_itself(self):
        d = check.Docker("docker -H ssh://host", "img", 1, "1g")
        self.assertEqual(d.command, ["docker", "-H", "ssh://host"])

    def test_the_bazelisk_wrapper_is_off_in_every_bazel_step(self):
        self.assertEqual(check.BAZEL_ENV["BAZELISK_SKIP_WRAPPER"], "1")

    def test_an_unknown_project_name_is_refused(self):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            check.main(["--package", "x", "--only", "bbo"])
        self.assertEqual(e.exception.code, 2)

    def test_empty_targets_are_refused(self):
        bad = json.loads(json.dumps(GOOD))
        bad["projects"][0]["targets"] = []
        with self.assertRaisesRegex(ValueError, "empty"):
            check.validate(bad)

    def test_an_address_with_shell_syntax_is_refused(self):
        for address in ("https://e.org/$(id)", "https://e.org/a b", "https://e.org/a;b", "http://e.org/a", "https://e.org/"):
            bad = json.loads(json.dumps(GOOD))
            bad["projects"][0]["address"] = address
            with self.assertRaises(ValueError, msg=address):
                check.validate(bad)
        good = json.loads(json.dumps(GOOD))
        good["projects"][0]["address"] = "https://github.com/Bndrwe/bob.git"
        check.validate(good)

    def test_memory_is_checked_at_the_start(self):
        for bad in ("12", "g", "12 g", "1.2.3g", "12m", "0g", "0.0g"):
            with self.assertRaises(SystemExit, msg=bad), contextlib.redirect_stderr(io.StringIO()):
                check.main(["--package", "x", "--memory", bad])
        self.assertTrue(check.memory_ok("12g"))


class Differences(unittest.TestCase):
    def test_five_thousand_different_bytes_are_five_thousand(self):
        output = "@@COUNT@@ 5000\n@@FIRST@@\n" + "\n".join(f"{i} 1 2" for i in range(1, 11)) + "\n"
        count, first = check.parse_cmp(output)
        self.assertEqual(check.differing_bytes(count, 100000, 100000), 5000)
        self.assertEqual(len(first), 10)

    def test_extra_bytes_at_the_end_count_and_the_eof_message_does_not(self):
        count, first = check.parse_cmp("@@COUNT@@ 0\n@@FIRST@@\n")
        self.assertEqual(first, [])
        self.assertEqual(check.differing_bytes(count, 101000, 100000), 1000)

    def test_no_count_is_an_error_and_not_zero(self):
        for bad in ("", "docker: error", "@@COUNT@@ 3\n", "@@FIRST@@\n"):
            with self.assertRaises(ValueError):
                check.parse_cmp(bad)

    def test_a_table_row_without_a_count_says_so(self):
        d = check.result_line("bob", "c", ["//:bob"], "k" * 64, "p", [run(total="a"), run(total="b")], None)
        self.assertIn("number unknown", check.table([d]))

    def test_both_together(self):
        self.assertEqual(check.differing_bytes(7, 10, 13), 10)


FAKE = r"""
import json, os, sys
log, args = os.environ["FAKE_LOG"], sys.argv[1:]
with open(log, "a") as f:
    f.write(json.dumps(args) + "\n")
if args[:1] == ["run"] and "tar" in args and "x" in args:
    sys.stdin.buffer.read()
script = next((a for a in args if "\n" in a or a.startswith(("sha256sum", "cat "))), "")
if script.startswith("sha256sum"):
    print("k" * 64 + "  file")
elif script.startswith("cat /p"):
    print("commit `" + "b" * 40 + "`")
elif "@@RUN@@" in script:
    print("@@RUN@@ rc=0 t0=1 t1=3 peak=100\n@@LOG@@\nok")
elif "@@FILE@@" in script:
    print("@@FILE@@ product 5 " + "d" * 64)
"""


class TwoBuilds(unittest.TestCase):
    """Runs main() against a fake docker that only records its arguments: what do the two builds share?"""

    def run_main(self, keep=False, layout="third_party"):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "fake.py").write_text(FAKE, encoding="utf-8")
            members = [("rattle-x86_64-linux", "dir", None), ("rattle-x86_64-linux/rattle", "file", b"x")]
            pkg = t / "p.tar.gz"
            pkg.write_bytes(archive("w:gz", members))
            project = dict(GOOD["projects"][0], layout=layout)
            (t / "list.json").write_text(json.dumps({"projects": [project]}), encoding="utf-8")
            log = t / "log.jsonl"
            import os
            os.environ["FAKE_LOG"] = str(log)
            py = sys.executable.replace("\\", "/")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                status = check.main(["--package", str(pkg), "--list", str(t / "list.json"), "--out", str(t / "o.jsonl"),
                                     "--docker", f'"{py}" "{(t / "fake.py").as_posix()}"'] + (["--keep"] if keep else []))
            return status, [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()], err.getvalue()

    @staticmethod
    def volumes(call):
        return {call[i + 1].split(":")[0] for i, a in enumerate(call) if a == "-v"}

    def test_the_two_builds_of_a_target_share_only_read_only_volumes(self):
        status, calls, _ = self.run_main()
        self.assertEqual(status, 0)
        builds = [c for c in calls if any("@@RUN@@" in a for a in c)]
        self.assertEqual(len(builds), 4)  # two targets, two runs each
        for first, second in ((builds[0], builds[1]), (builds[2], builds[3])):
            for v in self.volumes(first) & self.volumes(second):
                for call in (first, second):
                    self.assertTrue(next(a for a in call if a.startswith(v + ":")).endswith(":ro"), f"{v} is writable in both builds")
            for path in ("/w", "/c", "/o", "/p"):
                one = [a for a in first if a.endswith(":" + path)]
                two = [a for a in second if a.endswith(":" + path)]
                self.assertTrue(one and two and one != two, path)

    def test_module_projects_use_the_release_checkout_through_product_lookup(self):
        status, calls, _ = self.run_main(layout="module")
        self.assertEqual(status, 0)
        flag = "--override_module=rattle=/t/rattle"
        fetches = [c for c in calls if any(f" fetch {flag} //" in a for a in c)]
        builds = [c for c in calls if check.BUILD in c]
        self.assertEqual((len(fetches), len(builds)), (4, 4))
        for call in builds:
            self.assertIn("MODULE_FLAG=" + flag, call)
        for command in ("build", "cquery", "info"):
            self.assertIn(f" {command} $MODULE_FLAG ", check.BUILD)

    def test_the_fetch_containers_do_not_share_a_writable_volume_either(self):
        _, calls, _ = self.run_main()
        fetches = [c for c in calls if any(" fetch //" in a for a in c)]
        self.assertEqual(len(fetches), 4)
        self.assertFalse(self.volumes(fetches[0]) & self.volumes(fetches[1]) & {a.split(":")[0] for a in fetches[0] if a.endswith((":/w", ":/c", ":/o"))})

    def test_keep_names_only_volumes_that_are_there(self):
        _, calls, err = self.run_main(keep=True)
        removed = {c[3] for c in calls if c[:3] == ["volume", "rm", "-f"]}
        kept = err.split("kept volumes: ")[1].split()
        self.assertTrue(kept)
        self.assertFalse(set(kept) & removed)


def archive(mode, members):
    """A small package in memory: members are (name, kind, data-or-target)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode=mode) as t:
        for name, kind, data in members:
            m = tarfile.TarInfo(name)
            if kind == "file":
                m.size = len(data)
                t.addfile(m, io.BytesIO(data))
            elif kind == "dir":
                m.type = tarfile.DIRTYPE
                t.addfile(m)
            else:
                m.type = tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE
                m.linkname = data
                t.addfile(m)
    return raw.getvalue()


GOOD_MEMBERS = [("rattle-x86_64-linux", "dir", None), ("rattle-x86_64-linux/rattle", "file", b"binary"),
                ("rattle-x86_64-linux/std/link", "sym", "rattle")]


def repacked(mode, members):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "p"
        path.write_bytes(archive(mode, members))
        out = io.BytesIO()
        check.repack(str(path), out)
    return tarfile.open(fileobj=io.BytesIO(out.getvalue()))


class Packages(unittest.TestCase):
    def test_both_formats_are_read(self):
        for mode in ("w:gz", "w:xz"):
            names = repacked(mode, GOOD_MEMBERS).getnames()
            self.assertEqual(names, ["rattle-x86_64-linux", "rattle-x86_64-linux/rattle", "rattle-x86_64-linux/std/link"], mode)

    def test_the_content_survives_and_the_owner_is_the_user_of_the_container(self):
        t = repacked("w:xz", GOOD_MEMBERS)
        self.assertEqual(t.extractfile("rattle-x86_64-linux/rattle").read(), b"binary")
        self.assertEqual(t.getmember("rattle-x86_64-linux/rattle").uid, 1000)

    def test_unsafe_members_are_refused(self):
        for bad in (("/etc/passwd", "file", b"x"), ("rattle-x86_64-linux/../evil", "file", b"x"), ("other/rattle", "file", b"x"),
                    ("rattle-x86_64-linux/a", "sym", "/etc/passwd"), ("rattle-x86_64-linux/a", "sym", "../../x"),
                    ("rattle-x86_64-linux/a", "lnk", "../x"), ("rattle-x86_64-linux/a", "lnk", "/etc/shadow")):
            for mode in ("w:gz", "w:xz"):
                with self.assertRaises(ValueError, msg=(bad, mode)):
                    repacked(mode, GOOD_MEMBERS[:1] + [bad])

    def test_a_link_inside_the_folder_is_fine(self):
        repacked("w:gz", GOOD_MEMBERS[:1] + [("rattle-x86_64-linux/std/a.rts", "sym", "a.rto"), ("rattle-x86_64-linux/s", "sym", ".")])

    def test_a_chain_of_links_cannot_lead_out(self):
        chain = [("rattle-x86_64-linux/s", "sym", "."), ("rattle-x86_64-linux/l", "sym", "s/s/s/../../etc")]
        with self.assertRaises(ValueError):
            repacked("w:gz", GOOD_MEMBERS[:1] + chain)


if __name__ == "__main__":
    unittest.main()
