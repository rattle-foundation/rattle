# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""`_hash_files`: many large files are hashed in forked processes on Linux, with no thread of the interpreter.

CPython 3.13 aborted on Linux while a pool of threads hashed the proof kit, once in some hundreds or thousands of runs
("__pthread_mutex_cond_lock: assertion failed: mutex->__data.__owner == 0")."""

import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import cargo_rattle

LINUX = sys.platform.startswith("linux")


class HashFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths, self.sums = [], []
        for i in range(40):
            data = bytes([i]) * (i * 997)
            path = Path(tmp.name) / ("f%02d" % i)
            path.write_bytes(data)
            self.paths.append(path)
            self.sums.append(hashlib.sha256(data).hexdigest())
        self.missing = Path(tmp.name) / "missing"
        # as large sets are hashed, and on a machine with one processor too
        for patcher in (mock.patch.object(cargo_rattle, "_HASH_APART_FROM", 0),
                        mock.patch.object(cargo_rattle.os, "cpu_count", lambda: 4)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_every_digest_in_its_place(self):
        self.assertEqual(cargo_rattle._hash_files(self.paths), self.sums)
        self.assertEqual(cargo_rattle._hash_files([]), [])
        self.assertEqual(cargo_rattle._hash_files(self.paths[3:4]), self.sums[3:4])

    def test_a_file_that_cannot_be_read_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            cargo_rattle._hash_files(self.paths + [self.missing])

    @unittest.skipUnless(LINUX, "other systems hash in a pool of threads")
    def test_no_thread_is_started(self):
        def refuse(*args, **kwargs):
            raise AssertionError("a thread was started")
        with mock.patch.object(threading.Thread, "start", refuse):
            self.assertEqual(cargo_rattle._hash_files(self.paths), self.sums)

    @unittest.skipUnless(LINUX, "other systems hash in a pool of threads")
    def test_beside_another_thread_nothing_is_forked(self):
        done = threading.Event()
        other = threading.Thread(target=done.wait)
        other.start()
        try:
            with mock.patch.object(cargo_rattle.os, "fork", side_effect=AssertionError("forked")):
                self.assertEqual(cargo_rattle._hash_files(self.paths), self.sums)
        finally:
            done.set()
            other.join()

    @unittest.skipUnless(LINUX, "other systems hash in a pool of threads")
    def test_a_hashing_process_that_dies_gives_no_result(self):
        real, parent, victim = cargo_rattle._hash_file, os.getpid(), self.paths[7]

        def die_in_a_child(path):
            if os.getpid() != parent and Path(path) == victim:
                os.kill(os.getpid(), signal.SIGABRT)
            return real(path)

        with mock.patch.object(cargo_rattle, "_hash_file", die_in_a_child):
            with self.assertRaises(SystemExit) as stopped:
                cargo_rattle._hash_files(self.paths)
        self.assertIn("SIGABRT", str(stopped.exception.code))
        self.assertIn("nothing is taken from it", str(stopped.exception.code))
        with self.assertRaises(ChildProcessError):  # and none is left behind
            os.waitpid(-1, os.WNOHANG)

    @unittest.skipUnless(LINUX, "other systems hash in a pool of threads")
    def test_a_process_that_fails_after_its_last_file_gives_no_result(self):
        real = os._exit  # only the hashing processes end this way
        with mock.patch.object(cargo_rattle.os, "_exit", lambda status: real(3)):
            with self.assertRaises(SystemExit) as stopped:
                cargo_rattle._hash_files(self.paths)
        self.assertIn("exit status: 3", str(stopped.exception.code))

    @unittest.skipUnless(LINUX, "other systems hash in a pool of threads")
    def test_where_no_process_is_given_the_files_are_hashed_here(self):
        real, calls = os.fork, []

        def twice():
            calls.append(None)
            if len(calls) > 2:
                raise BlockingIOError("no more processes")
            return real()

        for fork in (twice, mock.Mock(side_effect=BlockingIOError("none"))):
            with mock.patch.object(cargo_rattle.os, "fork", fork):
                self.assertEqual(cargo_rattle._hash_files(self.paths), self.sums)

    @unittest.skipUnless(LINUX, "other systems hash in a pool of threads")
    def test_an_interrupted_wait_leaves_no_process(self):
        real, calls = os.waitpid, []

        def interrupted_once(pid, options):
            calls.append(None)
            if len(calls) == 1:
                raise KeyboardInterrupt
            return real(pid, options)

        with mock.patch.object(cargo_rattle.os, "waitpid", interrupted_once):
            with self.assertRaises(KeyboardInterrupt):
                cargo_rattle._hash_files(self.paths)
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)


STARTED = """
import signal, subprocess, sys
sys.path.insert(0, sys.argv[1])
from test_cargo_rattle import cargo_rattle
cargo_rattle._HASH_APART_FROM = 0
cargo_rattle.os.cpu_count = lambda: 4
paths, sys.argv = sys.argv[2:], ["cargo-rattle", "--list"]
try:
    cargo_rattle.main()
except SystemExit:
    pass
print("digests", " ".join(cargo_rattle._hash_files(paths)))
print("status", subprocess.run([sys.executable, "-c", "raise SystemExit(3)"]).returncode)
print("child", subprocess.run([sys.executable, "-c", "import signal; print(int(signal.getsignal(signal.SIGCHLD)))"],
                              capture_output=True, text=True).stdout.strip())
"""


REPLAY = """
import importlib.util, signal, sys
from importlib.machinery import SourceFileLoader
loader = SourceFileLoader("replay", sys.argv[1])
replay = importlib.util.module_from_spec(importlib.util.spec_from_loader("replay", loader))
loader.exec_module(replay)
sys.argv = ["replay-prove-kit.py", "--help"]
try:
    replay.main()
except SystemExit:
    pass
print("child %d" % signal.getsignal(signal.SIGCHLD))
"""


@unittest.skipUnless(hasattr(signal, "SIGCHLD"), "Windows has no SIGCHLD, so nobody can start the tool with it ignored")
class StartedWithSigchldIgnored(unittest.TestCase):
    """Exit codes are read correctly whatever the starting process set for SIGCHLD."""

    @unittest.skipUnless(hasattr(signal, "SIGCHLD"), "a POSIX signal")
    def test_a_thread_may_call_it(self):
        raised = []

        def call():
            try:
                cargo_rattle.read_exit_codes()
            except ValueError as error:
                raised.append(error)

        thread = threading.Thread(target=call)
        thread.start()
        thread.join()
        self.assertEqual(raised, [])

    def test_the_tool_collects_its_own_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(8):
                path = Path(tmp) / str(i)
                path.write_bytes(bytes([i]) * 100)
                paths.append(str(path))
            done = subprocess.run(
                [sys.executable, "-c", STARTED, str(Path(__file__).parent), *paths], capture_output=True, text=True,
                preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN))
        said = done.stdout.splitlines()[-3:]
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(said, ["digests " + " ".join(hashlib.sha256(bytes([i]) * 100).hexdigest() for i in range(8)),
                                "status 3", "child %d" % signal.SIG_DFL])

    def test_the_replay_of_a_kit_reads_exit_codes(self):
        done = subprocess.run(
            [sys.executable, "-B", "-c", REPLAY, str(Path(__file__).parent.parent / "replay-prove-kit.py")],
            capture_output=True, text=True, preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN))
        self.assertEqual(done.stdout.splitlines()[-1:], ["child %d" % signal.SIG_DFL], done.stderr)


def real_kit():
    named = os.environ.get("RATTLE_COMPILER")
    return bool(named) and (Path(named) / "prove" / "KIT.json").is_file()


@unittest.skipUnless(hasattr(signal, "SIGCHLD") and real_kit(),
                     "needs SIGCHLD (Windows has none) and $RATTLE_COMPILER, a compiler package with a prove/ folder")
class RefusedProofWithSigchldIgnored(unittest.TestCase):
    """A refused proof is refused, whatever the starting process set for SIGCHLD."""

    def test_a_refused_proof_is_refused(self):
        fixtures = Path(__file__).parent / "fixtures" / "planted-cheats"
        with tempfile.TemporaryDirectory() as tmp:
            for source in (fixtures / "base", fixtures / "11-stale-goal-import-mutant"):
                shutil.copytree(source, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns("rattle.toml", "CASE.txt"))
            (Path(tmp) / "Rattle.json").write_text(
                '{"name": "planted_base", "version": "0.1.0", "crates": {"planted_base": {"path": ".", "deps": ["std"]}}}',
                encoding="utf-8", newline="\n")
            done = subprocess.run(
                [sys.executable, cargo_rattle.__file__, "prove", "--compiler", os.environ["RATTLE_COMPILER"],
                 "--offline", "--no-cache", "--no-unfold"], cwd=tmp, capture_output=True, text=True,
                preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN))
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNone(re.search(r"\bProved\b", done.stdout + done.stderr), done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
