# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""When `cargo rattle run` or `watch` is ended by a `kill` or by a terminal that closes, so is what it started.

What gets a signal here is a process of its own: with the fault that a test looks for, the signal would end the tests.

Run: python3 -m unittest discover -s tests -v
"""

import io
import os
import signal
import subprocess
import sys
import textwrap
import time
import types
import unittest
from unittest import mock

from test_cargo_rattle import cargo_rattle
from test_check_watch import Case

HERE = os.path.dirname(os.path.abspath(__file__))
START = "import os, signal, sys, time, types; sys.path.insert(0, %r)\nfrom test_cargo_rattle import cargo_rattle as m\n" % HERE
RUN = START + textwrap.dedent("""
    m.run_build = lambda args, what: (types.SimpleNamespace(quiet=True, unchecked=False), [sys.executable])
    m.cmd_run(types.SimpleNamespace(rest=["-c", sys.argv[1]]))
""")
WATCH = START + textwrap.dedent("""
    import test_check_watch as t
    class Closed:  # a terminal that isn't there any more, once the watch has stopped
        def write(self, text):
            if "stopped" in text:
                raise OSError(5, "Input/output error")
        def flush(self): pass
        def isatty(self): return False
    case = t.WatchTests("test_a_save_by_rename_is_seen")
    case.setUp()
    watch = m.Watch(case.ns(run=True), Closed())
    watch._command = lambda *words, flags=True: [sys.executable, "-c", sys.argv[1]]
    def sleep(seconds):
        if seconds != m._WATCH_SETTLE:
            case.until(lambda: watch.phases["run"].lines)
            print(watch.phases["run"].lines[0], flush=True)
            time.sleep(30)  # the signal ends this
    watch.sleep = sleep
    try:
        with t._cwd(case.folder):
            status = watch.run()
    finally:
        case.doCleanups()
    sys.exit(status)
""")
# Each prints its process id when it's ready.
READY = "print(os.getpid(),flush=True)\n"
SLEEPS = "import os,time\n" + READY + "time.sleep(60)"
HEARS = "import signal;signal.signal(signal.SIGHUP,signal.SIG_DFL)\n" + SLEEPS
DEAF = "import os,signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN)\n" + READY + "time.sleep(60)"
SAYS_WHICH = ("import os,signal,sys,time\nfor n in (1,15): signal.signal(n,lambda n,_:sys.exit(110+n))\n" + READY
              + "time.sleep(60)")
CLEANS_UP = textwrap.dedent("""
    import os,signal,sys,time
    def end(*_):
        print("told",flush=True); time.sleep(0.4); print("cleaned up",flush=True); sys.exit(0)
    signal.signal(signal.SIGTERM,end)
""") + READY + "time.sleep(60)"


@unittest.skipUnless(os.name == "posix", "signals")
class LeftRunning(Case):
    def gone(self, pid):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.02)
        os.kill(pid, signal.SIGKILL)
        return False

    def signalled(self, code, program, number, ignored=False):
        """The exit status of the Python CODE, which starts PROGRAM, after signal NUMBER (None if it goes on), and the
        process id of PROGRAM."""
        def fresh():
            signal.signal(number, signal.SIG_IGN if ignored else signal.SIG_DFL)
        proc = subprocess.Popen([sys.executable, "-B", "-c", code, program], preexec_fn=fresh,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(proc.stdout.close)
        pid = int(proc.stdout.readline())
        time.sleep(0.3)  # the program is ready a moment before `run` waits for it
        proc.send_signal(number)
        try:
            return proc.wait(1 if ignored else 20), pid
        except subprocess.TimeoutExpired:
            return None, pid
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()

    def beside_the_watch(self, *argv):
        phase = cargo_rattle._Phase("run", [sys.executable, "-B", "-c", *argv], self.folder).start()
        self.until(lambda: phase.lines)
        phase.cancel()
        return phase.lines

    def test_a_kill_of_run_ends_the_program(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number=number):
                status, pid = self.signalled(RUN, SLEEPS, number)
                self.assertTrue(self.gone(pid), "the program was left running")
                self.assertEqual(status, 101)

    def test_the_program_decides_what_a_kill_of_run_does(self):
        self.assertEqual(self.signalled(RUN, SAYS_WHICH, signal.SIGTERM)[0], 125)
        self.assertEqual(self.signalled(RUN, SAYS_WHICH, signal.SIGHUP)[0], 111)

    def test_run_under_nohup_outlives_the_terminal(self):
        self.assertIsNone(self.signalled(RUN, HEARS, signal.SIGHUP, ignored=True)[0])

    def test_a_kill_or_a_closed_terminal_ends_the_watch_and_the_program(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number=number):
                status, pid = self.signalled(WATCH, DEAF, number)
                self.assertTrue(self.gone(pid), "the program was left running")
                self.assertEqual(status, 0)

    def test_a_second_signal_does_not_stop_the_stopping(self):
        code = START + textwrap.dedent("""
            for number in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(number, signal.SIG_DFL)
            with m._stop_unwinds(once=True):
                try:
                    os.kill(os.getpid(), signal.SIGHUP)
                    time.sleep(5)
                except KeyboardInterrupt:
                    for number in (signal.SIGHUP, signal.SIGTERM):
                        os.kill(os.getpid(), number)
                        time.sleep(0.05)
                    print("unwound")
            try:  # `prove --fill` waits for its other compiler: there a second one ends the wait
                with m._stop_unwinds():
                    try:
                        os.kill(os.getpid(), signal.SIGTERM)
                        time.sleep(5)
                    except KeyboardInterrupt:
                        os.kill(os.getpid(), signal.SIGTERM)
                        time.sleep(5)
            except KeyboardInterrupt:
                print("hurried")
            print(signal.getsignal(signal.SIGHUP) == signal.SIG_DFL)
        """)
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual((done.stdout.split(), done.returncode), (["unwound", "hurried", "True"], 0), done.stderr)

    def test_the_program_of_a_watch_is_told_once_and_can_clean_up(self):
        self.assertEqual(self.beside_the_watch(RUN, CLEANS_UP)[1:], ["told", "cleaned up"])

    def test_what_a_command_beside_the_watch_left_behind_is_told_too(self):
        leader = "import subprocess,sys;subprocess.Popen([sys.executable,'-c',%r]).wait()"
        self.assertEqual(self.beside_the_watch(leader % CLEANS_UP)[1:], ["told", "cleaned up"])
        lines = self.beside_the_watch(leader % DEAF)
        self.assertTrue(self.gone(int(lines[0])), "it was left running")

    def test_a_ctrl_c_while_a_save_ends_the_old_program_leaves_nothing(self):
        leader = "import subprocess,sys;subprocess.Popen([sys.executable,'-c',%r]).wait()" % DEAF
        phase = cargo_rattle._Phase("run", [sys.executable, "-c", leader], self.folder).start()
        self.until(lambda: phase.lines)
        with mock.patch.object(cargo_rattle.time, "sleep", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, phase.cancel)
        self.assertTrue(self.gone(int(phase.lines[0])), "it was left running")

    def test_a_ctrl_c_as_a_command_is_told_to_end_leaves_nothing(self):
        leader = "import subprocess,sys;subprocess.Popen([sys.executable,'-c',%r]).wait()" % DEAF
        phase = cargo_rattle._Phase("run", [sys.executable, "-c", leader], self.folder).start()
        self.until(lambda: phase.lines)
        terminate = phase.proc.terminate

        def told():
            terminate()
            raise KeyboardInterrupt
        with mock.patch.object(phase.proc, "terminate", told):
            self.assertRaises(KeyboardInterrupt, phase.cancel)
        self.assertTrue(self.gone(int(phase.lines[0])), "it was left running")

    def test_a_ctrl_c_while_the_watch_ends_its_commands_spares_none(self):
        import test_check_watch
        case = test_check_watch.WatchTests("test_a_save_by_rename_is_seen")
        case.setUp()
        self.addCleanup(case.doCleanups)
        watch = cargo_rattle.Watch(case.ns(run=True), io.StringIO())
        ended = []

        def phase(name):
            def cancel():
                signal.raise_signal(signal.SIGINT)
                ended.append(name)
            return types.SimpleNamespace(cancel=cancel)
        watch.phases = {"run": phase("run"), "test": phase("test")}
        watch.cycle = mock.Mock(side_effect=KeyboardInterrupt)
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        with test_check_watch._cwd(case.folder):
            try:
                status = watch.run()
            except KeyboardInterrupt:  # which would end the run of the tests
                self.fail("the second Ctrl+C ended the stopping")
        self.assertEqual((status, ended), (0, ["run", "test"]))


if __name__ == "__main__":
    unittest.main()
