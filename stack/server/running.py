#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs RUNNING.md: its files and commands are read from the page, so the two cannot differ.

    python3 -B stack/server/running.py

Linux, with rustc, cc, curl with HTTP/2, openssl and nginx. It uses the ports 8080, 8081 and 8443 and writes
to a temporary HOME. A block after `<!-- file: NAME -->` is saved as ~/app/NAME and the blocks after `<!-- run -->`
run in order in one shell, from the root of the repository; their lines `#>` are exactly what they print (a block after
`<!-- skip -->`, for Windows or a compiler package, is not run). Then the numbers
of the table of limits are checked against the source, and the limits against the running program.
"""
import os
import re
import resource
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAGE = (HERE / "RUNNING.md").read_text(encoding="utf-8")
BLOCK = re.compile(r"(?:<!-- (file|run|skip)(?:: (\S+))? -->\n)?```(\w+)\n(.*?)^```$", re.M | re.S)


def fail(message):
    sys.exit(f"running.py: {message}")


def page():
    """The files of the page, and its commands as (script, expected output)."""
    files, runs = {}, []
    for kind, name, language, body in BLOCK.findall(PAGE):
        if kind == "file":
            files[name] = body
        elif kind == "run":
            expected = "".join(line[3:] for line in body.splitlines(True) if line.startswith("#> "))
            runs.append((body, expected))
        elif kind != "skip":
            fail(f"a {language} block that is neither a file nor a command: {body[:60]!r}")
    return files, runs


def commands(home, files, runs):
    app = home / "app"
    app.mkdir()
    for name, body in files.items():
        (app / name).write_text(body, encoding="utf-8")
    # A command that fails must not leave a server behind that holds the output open.
    script = "set -euo pipefail\nset -m\ntrap 'kill $(jobs -p) 2>/dev/null || true' EXIT\n"
    for number, (body, _) in enumerate(runs):
        script += f"echo '@@ {number}'\n{body}"
    done = subprocess.run(["bash", "-c", script], cwd=ROOT, env={**os.environ, "HOME": str(home)},
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1800)
    said = re.split(r"^@@ \d+\n", done.stdout, flags=re.M)[1:]
    for number, (body, expected) in enumerate(runs):
        got = said[number] if number < len(said) else "(not run)\n"
        # With `set -m` the shell reports the jobs that it ends.
        got = "".join(line for line in got.splitlines(True) if not re.match(r"\[\d+\][+-]? ", line))
        if got != expected:
            fail(f"command block {number + 1}:\n{body}--- expected\n{expected}--- got\n{got}")
        print(f"ok   command block {number + 1}")
    if done.returncode:
        fail(f"the commands ended with status {done.returncode}:\n{done.stdout[-2000:]}")


def numbers():
    """Each constant that the table of limits names has the value that the table states."""
    server = (ROOT / "stack/server/src/lib.rs").read_text(encoding="utf-8")
    asynch = (ROOT / "stack/server/src/asynch.rs").read_text(encoding="utf-8")
    request = (ROOT / "stack/http/src/request.rs").read_text(encoding="utf-8")
    h2io = (ROOT / "stack/server/src/asynch/h2io.rs").read_text(encoding="utf-8")
    source = server + asynch + h2io + request
    wanted = {
        "MAX_CONNECTIONS": ("256", "256 open"),
        "MAX_BODY": ("1024 * 1024", "1 MiB"),
        "MAX_HEAD": ("16 * 1024", "16 KiB"),
        "MAX_HEADERS": ("100", "100, then 431"),
        "MAX_REQUESTS": ("100", "100, then it"),
        "MAX_HANDSHAKES": ("64", "64 handshakes"),
        "MAX_ASYNC_HANDSHAKES": ("1024", "1024"),
        "MAX_ASYNC_BODIES": ("64 * 1024 * 1024", "64 MiB"),
        "MAX_ASYNC_CONNECTIONS": ("10_000", None),
    }
    table = PAGE.split("## 2. Limits", 1)[1].split("## 3.", 1)[0]
    for name, (value, text) in wanted.items():
        found = re.search(rf"const {name}: \w+ = ([^;]+);", source)
        if not found or (value and found[1] != value):
            fail(f"{name} is {found[1] if found else 'missing'} in the source, the page assumes {value}")
        if text and not any(f"`{name}`" in row and text in row for row in table.splitlines() if row):
            fail(f"no row of the table says {text!r} beside {name}")
    if not re.search(r"loops: 2, workers: 8, max_connections: MAX_ASYNC_CONNECTIONS, timeout: TIMEOUT", asynch):
        fail("the defaults of AsyncConfig changed")
    if not re.search(r"const TIMEOUT: Duration = Duration::from_secs\(10\);", server):
        fail("TIMEOUT changed")
    print("ok   the numbers of the table are those of the source")


def connect(port=8080):
    return socket.create_connection(("127.0.0.1", port), timeout=20)


def ask(sock, head=b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"):
    sock.sendall(head)
    return sock.recv(65536)


class Running:
    def __init__(self, program, *args, files=None):
        def limit():
            if files:
                resource.setrlimit(resource.RLIMIT_NOFILE, (files, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
        self.args = [str(program), *args]
        self.limit = limit

    def __enter__(self):
        self.process = subprocess.Popen(self.args, preexec_fn=self.limit, stderr=subprocess.DEVNULL,
                                        cwd=Path(self.args[0]).parent)
        for _ in range(100):
            try:
                connect().close()
                time.sleep(0.2)
                return self.process
            except OSError:
                time.sleep(0.05)
        fail(f"{self.args} does not listen")

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()


def check(what, got, expected):
    if got != expected:
        fail(f"{what}: expected {expected!r}, got {got!r}")
    print(f"ok   {what}: {got}")


def status(answer):
    return answer.split(b"\r\n", 1)[0].decode()


def limits(app):
    with Running(app / "app"):
        with connect() as s:
            head = b"GET / HTTP/1.1\r\nHost: h\r\nA: " + b"a" * 17000 + b"\r\n\r\n"
            check("a head over 16 KiB", status(ask(s, head)).split()[1], "431")
        with connect() as s:
            head = b"GET / HTTP/1.1\r\nHost: h\r\n" + b"A: b\r\n" * 100 + b"\r\n"
            check("101 header fields", status(ask(s, head)).split()[1], "431")
        with connect() as s:
            answers = [ask(s) for _ in range(100)]
            closing = [i + 1 for i, a in enumerate(answers) if b"Connection: close" in a]
            check("the request that closes the connection", closing, [100])
        with connect() as s:
            start = time.monotonic()
            check("an idle connection is closed", s.recv(1), b"")
            check("after about 10 s", 9 <= time.monotonic() - start <= 13, True)
    # Open files: with a limit of 100, the connections that are served at once.
    with Running(app / "app", files=100) as process:
        time.sleep(0.5)
        base = len(os.listdir(f"/proc/{process.pid}/fd"))
        held, served = [], 0
        for _ in range(100):
            s = connect()
            held.append(s)
            s.settimeout(1)
            try:
                ask(s)
                served += 1
            except TimeoutError:
                break
        check("connections at `ulimit -n 100`", served, 100 - base)
        for s in held:
            s.close()
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (16384, hard))
    with Running(app / "app", files=16384):
        time.sleep(0.5)
        held = [connect() for _ in range(10_000)]
        one_more = connect()
        check("connection 10,001", status(one_more.recv(100)), "HTTP/1.1 503 Service Unavailable")
        check("connection 10,000 is served", status(ask(held[-1])), "HTTP/1.1 200 OK")
        for s in held:
            s.close()
    # `serve` in place of `serve_async`, as the page says it.
    source = (app / "main.rs").read_text(encoding="utf-8")
    line = "server.serve_async(router, config)?;"
    check("the line to replace is in the program", source.count(line), 1)
    (app / "threads.rs").write_text(source.replace(line, "server.serve(router)?;"), encoding="utf-8")
    out = ROOT / "out"
    subprocess.run(["rustc", "--edition", "2024", "-L", out, *[f"--extern={c}={out}/lib{c}.rlib"
                    for c in ("http", "server", "https")], app / "threads.rs", "-o", app / "threads"],
                   check=True, stderr=subprocess.DEVNULL)
    with Running(app / "threads"):
        time.sleep(1.5)
        held = [connect() for _ in range(256)]
        for s in held:
            ask(s)
        check("connection 257 with serve", status(connect().recv(100)), "HTTP/1.1 503 Service Unavailable")
        for s in held:
            s.close()
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-noenc", "-keyout", "rsa.key", "-out", "rsa.pem",
                    "-subj", "/CN=localhost"], cwd=app, check=True, stderr=subprocess.DEVNULL)
    done = subprocess.run([app / "app", "127.0.0.1:8443", "rsa.pem", "rsa.key"], cwd=app, capture_output=True,
                          text=True, timeout=20)
    check("an RSA key is refused", done.returncode != 0 and "RSA" in done.stderr, True)


def notes(app):
    """What the page says of `Host` and `Origin`, with the example app behind the page's nginx."""
    out = ROOT / "out"
    subprocess.run([ROOT / "stack/test.sh", "notes"], check=True, stdout=subprocess.DEVNULL,
                   env={**os.environ, "STACK_OUT": str(out), "STACK_BUILD_ONLY": "1"})
    nginx = ["nginx", "-e", "stderr", "-p", str(app), "-c", "nginx.conf"]
    env = {**os.environ, "NOTES_SECURE": "1", "NOTES_CLIENT_HEADER": "X-Real-IP", "NOTES_DB": str(app / "notes.db")}
    program = subprocess.Popen([out / "notes", "127.0.0.1:8080"], env=env, stderr=subprocess.DEVNULL)

    def signup(origin, name):
        body = f'{{"name": "{name}", "password": "correct horse"}}'
        return subprocess.check_output(
            ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", "--retry", "5", "--retry-connrefused",
             "--cacert", "fullchain.pem", "-H", f"Origin: {origin}", "-d", body,
             "https://localhost:8443/api/signup"], cwd=app, text=True)

    try:
        time.sleep(1)
        subprocess.run(nginx, check=True)
        check("notes behind nginx, its own origin", signup("https://localhost:8443", "ana"), "201")
        check("notes behind nginx, another origin", signup("https://other.example", "bob"), "403")
        subprocess.run([*nginx, "-s", "stop"], check=True)
        time.sleep(1)
        source = (app / "nginx.conf").read_text(encoding="utf-8")
        check("the Host line is in the configuration", source.count("proxy_set_header Host $http_host;"), 1)
        (app / "nginx.conf").write_text(source.replace("proxy_set_header Host $http_host;", ""), encoding="utf-8")
        subprocess.run(nginx, check=True)
        time.sleep(0.5)
        check("notes without the Host line", signup("https://localhost:8443", "cy"), "403")
        subprocess.run([*nginx, "-s", "stop"], check=True)
    finally:
        program.kill()
        program.wait()


def main():
    files, runs = page()
    with tempfile.TemporaryDirectory() as home:
        commands(Path(home), files, runs)
        numbers()
        limits(Path(home) / "app")
        notes(Path(home) / "app")


if __name__ == "__main__":
    main()
