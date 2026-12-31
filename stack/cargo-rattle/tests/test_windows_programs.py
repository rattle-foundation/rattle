# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What the watch and `doctor` start is ended with all that it started, by a job of Windows and not by `taskkill`:
that one asks WMI, which Windows refuses to a user without administrator rights who is signed in from another
computer (over SSH for one). Nothing is started to end a tree, so no `taskkill.exe` of a downloaded package can be.

Run: python3 -m unittest discover -s tests -v
"""

import ctypes
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import SCRIPT, cargo_rattle

WINDOWS = os.name == "nt"
# a program that starts another one, says its number and stays
TREE = ("import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(p.pid, flush=True); time.sleep(60)\n")


class NoTaskkill(unittest.TestCase):
    def test_nothing_asks_for_taskkill(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("taskkill.exe", text)
        self.assertNotIn('"taskkill"', text)


@unittest.skipUnless(WINDOWS, "a job is Windows'")
class TreeEnds(unittest.TestCase):
    def opened(self, pid):
        """A handle to wait for the end of process PID. Not `tasklist`: it too asks WMI, and where that is refused it
        lists nothing, so that a living process looked ended."""
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x100001, False, pid)  # SYNCHRONIZE, and to terminate it if the test fails
        self.assertTrue(handle, "the second program is not there")
        handle = wintypes.HANDLE(handle)
        self.addCleanup(kernel.CloseHandle, handle)
        self.addCleanup(kernel.TerminateProcess, handle, 1)
        return lambda: kernel.WaitForSingleObject(handle, 15000) == 0  # WAIT_OBJECT_0: ended

    def test_a_command_of_the_watch_ends_with_its_children(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            phase = cargo_rattle._Phase("run", [sys.executable, "-c", TREE], Path(folder)).start()
            self.addCleanup(phase.cancel)
            for _ in range(1500):
                if phase.lines:
                    break
                phase.done.wait(0.01)
            ended = self.opened(int(phase.lines[0]))
            phase.cancel()
            self.assertTrue(ended(), "the tree was not ended")
            self.assertIsNotNone(phase.proc.poll())

    def test_a_step_that_hangs_is_stopped_with_its_children(self):
        proc = cargo_rattle._start_in_job([sys.executable, "-c", TREE], stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.kill)
        ended = self.opened(int(proc.stdout.readline()))
        cargo_rattle._stop_tree(proc)
        self.assertTrue(ended(), "the tree was not ended")
        self.assertIsNotNone(proc.wait(15))

    def test_a_step_of_doctor_is_started_in_a_job(self):
        started = []
        real = cargo_rattle._start_in_job

        def watching(*args, **kw):
            started.append(real(*args, **kw))
            return started[-1]
        compiler = mock.Mock(exe=sys.executable)
        with mock.patch.object(cargo_rattle, "_start_in_job", watching), tempfile.TemporaryDirectory() as folder:
            cargo_rattle._doctor_step(["--version"], folder, compiler)
        self.assertEqual(len(started), 1)
        self.assertNotIn("job", started[0].__dict__)  # ended and closed with the step


if __name__ == "__main__":
    unittest.main()
