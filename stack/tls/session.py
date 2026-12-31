#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Records TLS 1.3 sessions between two OpenSSL programs on this machine, for the tests of `record` and `schedule`.

    session.py sessions > sessions.txt      # the small ones, kept in src/openssl_sessions.rs
    session.py big > big.txt                # one with a 40,000 byte answer (records of full size); not kept

`openssl s_server` and `openssl s_client` (3.x command line, nothing else, no network but 127.0.0.1) talk through a
proxy written below that writes down every byte in each direction. Both run `TLS_CHACHA20_POLY1305_SHA256` with
X25519, and both write their traffic secrets with `-keylogfile` (the NSS key log format that Wireshark reads). As in
`capture.py`, whose code it uses, the proxy keeps its own listening socket, s_server takes a free port itself, only
the connection of the `s_client` that was started is taken (read from /proc: it records on Linux alone), and each
session has a deadline. A session is printed as text:

    session NAME
    c2s HEX       all the bytes the client sent, as one line
    s2c HEX       all the bytes the server sent
    key LABEL CLIENT_RANDOM SECRET     one line of the client's key log (the server's lines are the same)

`tls::record`'s tests decrypt each record of both directions with the secret from the key log, and seal the same
plaintext again to get the same bytes. Nothing in this file makes keys: OpenSSL does.
"""
import os, socket, subprocess, sys, tempfile, threading, time

from capture import accept_port, listener, require_peer

# How long one session may take, in seconds (it takes about one).
LONGEST = 60
SUITE = ["-tls1_3", "-ciphersuites", "TLS_CHACHA20_POLY1305_SHA256", "-groups", "X25519"]


class Proxy:
    """Accepts one connection at the socket `front`, which has to be that of the program `client`, connects it to the
    server, copies both ways until `deadline` (of `time.monotonic`) and keeps what went through."""

    def __init__(self, front, client, target, deadline):
        self.deadline = deadline
        self.late = False
        self.data = {"c2s": bytearray(), "s2c": bytearray()}
        with front:
            a, _ = front.accept()
        require_peer(client, a)
        b = socket.create_connection(("127.0.0.1", target), timeout=15)
        self.ends = (a, b)
        self.threads = [threading.Thread(target=self.pump, args=args, daemon=True)
                        for args in (("c2s", a, b), ("s2c", b, a))]
        for t in self.threads:
            t.start()

    def pump(self, name, src, dst):
        try:
            while True:
                for end in (src, dst):
                    end.settimeout(max(self.deadline - time.monotonic(), 0.001))
                chunk = src.recv(65536)
                if not chunk:
                    break
                self.data[name] += chunk
                dst.sendall(chunk)
        except socket.timeout:
            self.late = True
        except OSError:
            pass
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def finish(self):
        """Waits until both sides have ended. A session that was cut at its deadline is not a recording."""
        for t in self.threads:
            t.join()
        for end in self.ends:
            end.close()
        if self.late:
            raise RuntimeError("the session was not over at its deadline")


def wait_for(path, text, deadline):
    while time.monotonic() < deadline:
        if text in open(path, errors="replace").read():
            return
        time.sleep(0.05)
    raise SystemExit("timeout waiting for %r in %s" % (text, path))


def session(name, tmp, cert, key, server_args, client_args, lines, files=()):
    """One session. `lines` are sent to s_client one at a time, each after the answer to the one before has come."""
    for fname, content in files:
        with open(os.path.join(tmp, fname), "wb") as f:
            f.write(content)
    deadline = time.monotonic() + LONGEST
    skeys, ckeys = os.path.join(tmp, name + ".server.keys"), os.path.join(tmp, name + ".client.keys")
    cout = os.path.join(tmp, name + ".client.out")
    server = subprocess.Popen(
        ["openssl", "s_server", "-accept", "127.0.0.1:0", "-cert", cert, "-key", key, *SUITE,
         "-keylogfile", skeys, "-num_tickets", "1", *server_args],
        cwd=tmp, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    client = None
    try:
        sport = accept_port(server)
        front, pport = listener()
        client = subprocess.Popen(
            ["openssl", "s_client", "-connect", "127.0.0.1:%d" % pport, *SUITE, "-keylogfile", ckeys,
             "-servername", "localhost", *client_args],
            cwd=tmp, stdin=subprocess.PIPE, stdout=open(cout, "w"), stderr=subprocess.STDOUT)
        proxy = Proxy(front, client, sport, deadline)
        if server.poll() is not None:
            raise RuntimeError("s_server ended before the session")
        wait_for(cout, "Verify return code", deadline)
        for line, answer in lines:
            before = open(cout, errors="replace").read().count(answer) if answer else 0
            client.stdin.write(line)
            client.stdin.flush()
            if answer:
                while open(cout, errors="replace").read().count(answer) <= before:
                    if time.monotonic() > deadline:
                        raise SystemExit("no answer %r to %r" % (answer, line))
                    time.sleep(0.05)
            else:
                time.sleep(0.5)
        client.stdin.close()
        client.wait(timeout=max(deadline - time.monotonic(), 0))
        proxy.finish()
    finally:
        for program in (client, server):
            if program:
                program.kill()
                program.wait()
    keys = open(ckeys).read().split("\n")
    skeys_lines = open(skeys).read().split("\n")
    assert sorted(l for l in keys if l) == sorted(l for l in skeys_lines if l), "the two key logs differ"
    keys = [l for l in keys if "TRAFFIC_SECRET" in l]
    out = ["session " + name, "c2s " + proxy.data["c2s"].hex(), "s2c " + proxy.data["s2c"].hex()]
    # Only the traffic secrets are used. (OpenSSL logs the secret of each key update under the label ..._N.)
    out += ["key " + l for l in keys if "TRAFFIC_SECRET" in l]
    return "\n".join(out)


def make(kind):
    tmp = tempfile.mkdtemp()
    cert, key = os.path.join(tmp, "cert.pem"), os.path.join(tmp, "key.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                    "-keyout", key, "-out", cert, "-subj", "/CN=localhost", "-days", "2"],
                   check=True, capture_output=True)
    out = []
    if kind == "sessions":
        # A: a line each way, then a key update that the client asks the server to answer, then a line each way.
        out.append(session("plain", tmp, cert, key, ["-rev"], [],
                           [(b"hello\n", "olleh"), (b"K\n", None), (b"second line\n", "enil dnoces"),
                            (b"third\n", "driht")]))
        # B: every record padded to a multiple of 256 bytes by both sides.
        out.append(session("padded", tmp, cert, key, ["-rev", "-record_padding", "256"], ["-record_padding", "256"],
                           [(b"short\n", "trohs"), (b"x" * 600 + b"\n", None)]))
    else:
        data = bytes((i * 7 + i // 251) % 256 for i in range(40000))
        out.append(session("big", tmp, cert, key, ["-WWW"], [],
                           [(b"GET /big.bin HTTP/1.0\r\n\r\n", None)], files=[("big.bin", data)]))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] not in (["sessions"], ["big"]):
        raise SystemExit(__doc__)
    if not os.path.exists("/proc/net/tcp"):
        raise SystemExit("session.py records on Linux alone: it checks in /proc who is at the other end")
    sys.stdout.write(make(sys.argv[1]))
