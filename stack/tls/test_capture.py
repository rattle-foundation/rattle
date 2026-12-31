#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What `capture.py` and `session.py` ask of the other end of their sockets: a record or a session in
time, from the program they started. Uses only its own sockets; no `openssl`, no `curl`."""
import os
import socket
import subprocess
import sys
import threading
import time
import unittest

import capture
import session


def pair():
    server, port = capture.listener()
    other = socket.create_connection(("127.0.0.1", port), timeout=15)
    ours, _ = server.accept()
    server.close()
    return ours, other


class Capture(unittest.TestCase):
    def test_a_record_that_trickles_in_ends_at_its_deadline(self):
        ours, other = pair()
        stop = threading.Event()

        def trickle():
            other.sendall(b"\x16\x03\x03\x01\x00")
            while not stop.wait(0.05):
                other.sendall(b"x")

        sender = threading.Thread(target=trickle, daemon=True)
        sender.start()
        started = time.monotonic()
        try:
            with self.assertRaisesRegex((RuntimeError, socket.timeout), "in time|timed out"):
                capture.read_record(ours, started + 0.5)
            self.assertLess(time.monotonic() - started, 5)
        finally:
            stop.set()
            sender.join()
            ours.close()
            other.close()

    @unittest.skipUnless(os.path.exists("/proc/net/tcp"), "needs /proc")
    def test_only_the_program_that_holds_the_other_end_is_taken(self):
        ours, other = pair()
        stranger = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            self.assertFalse(capture.held_by(stranger, ours))
            with self.assertRaisesRegex(RuntimeError, "not the program"):
                capture.require_peer(stranger, ours)
        finally:
            stranger.kill()
            stranger.wait()
            other.close()

    @unittest.skipUnless(os.path.exists("/proc/net/tcp"), "needs /proc")
    def test_the_program_that_was_started_is_taken(self):
        server, port = capture.listener()
        code = "import socket, time; s = socket.create_connection(('127.0.0.1', %d)); time.sleep(60)" % port
        child = subprocess.Popen([sys.executable, "-c", code])
        try:
            conn, _ = server.accept()
            capture.require_peer(child, conn)
            conn.close()
        finally:
            child.kill()
            child.wait()
            server.close()


@unittest.skipUnless(os.path.exists("/proc/net/tcp"), "needs /proc")
class Session(unittest.TestCase):
    """The proxy of `session.py`: a Python program stands for `s_client`, a socket of the test for `s_server`."""

    def setUp(self):
        self.front, self.port = capture.listener()
        self.server, self.server_port = capture.listener()
        self.addCleanup(self.front.close)
        self.addCleanup(self.server.close)

    def client(self, code):
        child = subprocess.Popen([sys.executable, "-c", "import socket, time; " + code])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def proxy(self, client, seconds):
        return session.Proxy(self.front, client, self.server_port, time.monotonic() + seconds)

    def test_a_connection_of_another_program_is_refused_and_never_reaches_the_server(self):
        other = socket.create_connection(("127.0.0.1", self.port), timeout=15)
        self.addCleanup(other.close)
        other.sendall(b"not the client")
        with self.assertRaisesRegex(RuntimeError, "not the program"):
            self.proxy(self.client("time.sleep(60)"), 15)
        self.server.setblocking(False)
        with self.assertRaises(BlockingIOError):
            self.server.accept()

    def test_what_the_client_and_the_server_say_is_kept_whole(self):
        connect = "s = socket.create_connection(('127.0.0.1', %d)); " % self.port
        proxy = self.proxy(self.client(connect + "s.sendall(b'c' * 100000); s.recv(1)"), 15)
        server, _ = self.server.accept()
        with server:
            capture.read_exactly(server, 100000, time.monotonic() + 15, "the proxy ended early")
            server.sendall(b"s")
            self.assertEqual(server.recv(1), b"")
        proxy.finish()
        self.assertEqual(proxy.data, {"c2s": b"c" * 100000, "s2c": b"s"})

    def test_a_session_that_goes_on_is_refused_at_its_deadline(self):
        connect = "s = socket.create_connection(('127.0.0.1', %d)); " % self.port
        started = time.monotonic()
        proxy = self.proxy(self.client(connect + "s.sendall(b'c'); time.sleep(60)"), 0.5)
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            proxy.finish()
        self.assertLess(time.monotonic() - started, 10)


if __name__ == "__main__":
    unittest.main()
