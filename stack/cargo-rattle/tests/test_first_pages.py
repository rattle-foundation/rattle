# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""The section "A first ..." of a page of `stack/`, typed as the page gives it: the commands that set up the
package, the program, the commands that run and prove it, and what it prints.

Without a compiler, each page is checked for its form (commands, program, output) and the commands that set
up a package are run. Where RATTLE_COMPILER names the folder of a built Rattle (`cargo rattle build
--compiler`), the programs are also built, run, compared with the page and, on Linux, proved; a program that
needs a server of its own (PostgreSQL, Redis, mail, S3) is only built. No test uses a network outside this
machine. Every page of `stack/` with such a section has to be in PRINTED, SERVED, TOOLS or NEEDS_SERVER.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from test_cargo_rattle import _cwd, run_cargo_rattle

STACK = Path(__file__).resolve().parents[2]
# What the programs print. Without a compiler the page is compared with this; with one, so is the program.
PRINTED = {
    "args": '"a.txt" into "backup", 4 at once, replace: false\n"-notes.txt" into "backup", 4 at once, replace: false\n',
    "auth": 'Some(true)\nSome(false)\n',
    "client": '200 hello, world\n',
    "compress": '28 bytes packed, hello hello hello hello hello hello\n',
    "crypto": 'true\nfalse\n',
    "csv": '3,tea\n5,"cake, large"\n7,\'=1+1\n',
    "datetime": '1798544096 seconds after 1970\n2026-12-29T12:34:56+01:00\n',
    "db": '[[Int(1), Text("tea")]]\n',
    "files": 'hello\n',
    "http": 'path: /hello\nHTTP/1.1 200 OK\nContent-Type: text/plain; charset=utf-8\nContent-Length: 2\n\nhi\n',
    "http2": '1 byte -> :method: GET\n',
    "http3": '3 bytes: Some(37) Some(15293)\n',
    "image": '2 by 1\n',
    "jobs": 'attempt 1\nattempt 2\ndone: 1, failed: 0\n',
    "json": 'name: rattle\n{"name":"rattle","stars":5}\n',
    "log": '{"time":"2026-12-29T12:00:00.000Z","level":"info","msg":"listening","port":8080,"token":"[hidden]"}\n',
    "mail": 'sent\n',
    "metrics": '# HELP jobs_total Jobs run.\n# TYPE jobs_total counter\njobs_total 3\n# HELP metrics_refused_series_total Label combinations refused because a metric had too many series.\n# TYPE metrics_refused_series_total counter\nmetrics_refused_series_total 0\n',
    "migrate": 'applied now: 2\n',
    "monitoring": '{"_aws":{"Timestamp":1798544096000,"CloudWatchMetrics":[{"Namespace":"shop","Dimensions":[[]],"Metrics":[{"Name":"jobs","Unit":"Count"}]}]},"jobs":3}\n',
    "object-store": 'buy tea\n',
    "orm": '1 buy tea\n',
    "postgres": 'Some("alice")\n',
    "redis": 'hello\n1\n',
    "rpc": '12\n',
    "runtime": 'hello\n',
    "server": 'hello, world\n',
    "session": 'user=42\nchanged value taken: false\n',
    "tls": '1 certificate\na P-256 key: true\n',
    "toml": 'Some("localhost")\nSome(8080)\n',
    "uuid": 'abcdef01-2345-6789-abcd-ef0123456789\nversion 6\n',
    "x509": '1 name(s) in the certificate\n',
}
# Programs that serve until they are stopped: what the page says a browser or `curl` gets, checked below.
SERVED = ("https", "middleware", "serverless", "ws")
# Programs that need a server which is not part of the test.
NEEDS_SERVER = ("mail", "object-store", "postgres", "redis")
# Commands of the source, which `cargo rattle build --release` builds in their own folder.
TOOLS = ("app", "assets", "bindgen", "cbindgen", "deploy", "docs", "load", "notes")
# Lines of an output that change from run to run.
VARYING = ((re.compile(r'"time":"[^"]*"'), '"time":""'), (re.compile(r"^wrote .*[/\\]shop[/\\]dist$", re.M), "wrote shop/dist"),
           (re.compile(r"\.[0-9a-f]{16}\."), ".HASH."),
           (re.compile(r"\.\\shop"), "./shop"))  # Windows writes a `\`


def same(said):
    for pattern, put in VARYING:
        said = pattern.sub(put, said)
    return said



class FirstPages(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.compiler = os.environ.get("RATTLE_COMPILER")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]

    def run_in(self, folder, *argv):
        with _cwd(folder):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, 0, out + err)
        return out + err

    def clone(self, name):
        """What `git clone` brings of the crate NAME and of the crates that it names."""
        into = self.dir / "rattle" / "stack" / name
        if into.exists():
            return
        shutil.copytree(STACK / name, into, ignore=shutil.ignore_patterns("target"))
        manifest = json.loads((into / "Rattle.json").read_text(encoding="utf-8"))
        for package in manifest.get("packages", {}).values():
            self.clone(os.path.basename(package["path"]))

    def section(self, name):
        page = (STACK / name / "README.md").read_text(encoding="utf-8")
        section = page.split("\n## A first ", 1)[1].split("\n## ", 1)[0]
        return section, re.findall(r"^```(\w+)\n(.*?)^```$", section, re.S | re.M)

    def commands(self, folder, setup):
        """Types the lines of a setup block in FOLDER and returns the folder they end in."""
        # Windows PowerShell 5.1 has no `&&`, and its `>` writes UTF-16.
        self.assertNotRegex(setup, r"&&|[|>]")
        for command in setup.splitlines():
            words = command.split("#")[0].split()
            if words[:2] == ["git", "clone"]:
                continue
            if words[0] == "cd":
                folder = folder / words[1]
            elif words[0] == "rm":
                (folder / words[1]).unlink()
            else:
                self.assertEqual(words[:2], ["cargo", "rattle"], command)
                flags = words[2:]
                if flags[0] == "build":
                    if not self.compiler:
                        continue
                    flags += ["--compiler", self.compiler]
                self.run_in(folder, *flags)
        return folder

    def typed(self, name):
        """The package that the page of NAME makes, the run and prove lines, and what the page says is printed."""
        section, blocks = self.section(name)
        printed = blocks[3][1] if name not in SERVED else None
        self.assertEqual([b[0] for b in blocks][:3], ["sh", "rust", "sh"])
        if name not in SERVED:
            self.assertEqual(blocks[3][0], "text")
        setup, program, use = (b[1] for b in blocks[:3])
        self.clone(name)
        for other in re.findall(r"\.\./rattle/stack/([\w-]+)", setup):
            self.clone(other)
        folder = self.commands(self.dir, setup)
        manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        self.assertIn(name.replace("-", "_"), manifest["crates"][folder.name]["deps"])
        before = section[:section.index("```rust")]
        file = re.findall(r"`(src/main\.r[st])`", before)
        self.assertTrue(file, "the page does not say where the program goes")
        where = file[0]
        self.assertEqual([p.name for p in (folder / "src").iterdir()],
                         [] if where.endswith(".rs") else ["main.rt"])
        (folder / where).write_text(program.replace(":8080", ":%d" % self.port).replace(":8443", ":%d" % self.port),
                                    encoding="utf-8")
        if '"features": {"rpc_server": []}' in section:
            text = (folder / "Rattle.json").read_text(encoding="utf-8")
            (folder / "Rattle.json").write_text(text.replace('"crates"', '"features": {"rpc_server": []},\n  "crates"'),
                                                encoding="utf-8")
        return folder, use.splitlines(), printed

    def openssl(self, name, folder):
        """The certificate that the page tells a reader to make."""
        command = re.search(r"`(openssl req [^`]*)`", self.section(name)[0])
        if not command:
            return
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("no openssl on the PATH")
        done = subprocess.run([openssl] + shlex.split(command.group(1))[1:], cwd=folder, capture_output=True, text=True,
                              errors="replace", env={**os.environ, "MSYS_NO_PATHCONV": "1"})
        self.assertEqual(done.returncode, 0, "%s: %s" % (openssl, done.stderr))

    def built(self, folder, flags=()):
        self.run_in(folder, "build", *flags, "--compiler", self.compiler)
        profile = "release" if "--release" in flags else "debug"
        return folder / "target" / profile / (folder.name + (".exe" if os.name == "nt" else ""))

    def serve(self, argv, folder, url, context=None):
        """Starts ARGV in FOLDER and returns what URL answers."""
        server = subprocess.Popen(argv, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        for _ in range(100):
            try:
                with urllib.request.urlopen(url, timeout=5, context=context) as answer:
                    return answer.read().decode()
            except urllib.error.HTTPError as error:
                return error.code
            except OSError:
                time.sleep(0.1)
        self.fail("the server never answered")

    def served(self, name, folder, binary):
        """What the page of NAME says that its server does."""
        url = "http://127.0.0.1:%d/" % self.port
        if name == "https":
            self.openssl(name, folder)
            context = ssl.create_default_context(cafile=str(folder / "fullchain.pem"))
            said = self.serve([str(binary)], folder, "https://localhost:%d/" % self.port, context)
            self.assertEqual(said, "hello over TLS")
        elif name == "serverless":
            self.assertEqual(self.serve([str(binary)], folder, url), "hello")
        elif name == "middleware":
            self.assertEqual(self.serve([str(binary)], folder, url), "hello")
            got = [self.serve([sys.executable, "-c", "pass"], folder, url) for _ in range(3)]
            self.assertEqual(got, ["hello", "hello", 429])
        else:
            self.serve([str(binary)], folder, url)
            for origin, status in (("http://example.com", b"403"), ("http://127.0.0.1:%d" % self.port, b"101")):
                with socket.create_connection(("127.0.0.1", self.port), 5) as s:
                    s.sendall(("GET /echo HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                               "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n"
                               "Origin: %s\r\n\r\n" % origin).encode())
                    head = b""
                    while b"\r\n\r\n" not in head:
                        byte = s.recv(1)
                        self.assertTrue(byte, head)
                        head += byte
                    self.assertIn(status, head.split(b"\r\n")[0])
                    if status == b"101":
                        s.sendall(b"\x81\x82\x00\x00\x00\x00hi")  # "hi", masked with zeros
                        got = b""
                        while len(got) < 4:
                            got += s.recv(4 - len(got))
                        self.assertEqual(got, b"\x81\x02hi")

    def follow(self, name):
        folder, use, printed = self.typed(name)
        runs = [shlex.split(line, comments=True) for line in use if line.startswith("cargo rattle run")]
        proves = [shlex.split(line, comments=True) for line in use if line.startswith("cargo rattle prove")]
        self.assertEqual((len(runs), len(runs) + len(proves)), (1, len(use)), use)
        url = re.search(r"open (http://127\.0\.0\.1:8080\S*) in a browser", "".join(use))
        words = runs[0][3:]
        flags = words[:words.index("--")] if "--" in words else words
        words = words[len(flags):]
        if name not in SERVED:
            self.assertEqual(same(printed), same(PRINTED[name]), "the page shows another output")
        if not self.compiler:
            self.skipTest("no RATTLE_COMPILER: the program was not built")
        first_server = "](../server/README.md#a-first-server)" in (STACK / name / "README.md").read_text(encoding="utf-8")
        binary = self.built(folder, flags)
        if name in SERVED:
            self.served(name, folder, binary)
        elif name in NEEDS_SERVER:
            pass
        else:
            self.openssl(name, folder)
            if first_server:
                server, _, _ = self.typed("server")
                self.serve([str(self.built(server))], server, "http://127.0.0.1:%d/hello/world" % self.port)
            if url:
                said = self.serve([str(binary)], folder, url.group(1).replace(":8080", ":%d" % self.port))
                said = said.rstrip("\n") + "\n"
            else:
                done = subprocess.run([str(binary)] + words[1:], cwd=folder, capture_output=True,
                                      timeout=60, check=False)
                self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
                said = done.stdout.decode()
            self.assertEqual(same(said.replace("\r\n", "\n")), same(printed))
        if proves and sys.platform.startswith("linux"):
            self.assertIn("Proved", self.run_in(folder, "prove", *proves[0][3:], "--compiler", self.compiler))

    def tool(self, name):
        """A command of the source: the page builds it in its own folder and runs it there."""
        section, blocks = self.section(name)
        if name == "bindgen" and os.name == "nt" and self.compiler:
            self.skipTest("bindgen: `cargo rattle` does not build it on Windows")
        self.clone(name)
        if name == "docs":
            self.clone("uuid")
        setup = blocks[0][1]
        self.assertEqual(setup.splitlines()[-2:], ["cd rattle/stack/%s" % name, "cargo rattle build --release"])
        folder = self.commands(self.dir, setup)
        extra = [b for b in blocks[1:] if b[0] in ("rust", "c")]
        if extra:
            file = re.findall(r"`(point\.(?:rs|h))`", section)
            self.assertTrue(file, "the page does not say where the file goes")
            (folder / file[0]).write_text(extra[0][1], encoding="utf-8")
        run = next(b[1] for b in blocks[1:] if b[0] == "sh")
        lines = [shlex.split(line, comments=True) for line in run.splitlines()]
        for words in lines:
            self.assertEqual(words[0], "./target/release/%s" % name)
        printed = next((b[1] for b in blocks if b[0] == "text"), None)
        if not self.compiler:
            self.skipTest("no RATTLE_COMPILER: the command was not built")
        if name == "bindgen" and not shutil.which("cc"):
            self.skipTest("no C compiler")
        binary = str(folder / "target" / "release" / (name + (".exe" if os.name == "nt" else "")))
        if name == "notes":
            argv = [binary, "127.0.0.1:%d" % self.port]
            self.assertEqual(self.serve(argv, folder, "http://127.0.0.1:%d/health" % self.port), "ok")
            return
        if name == "load":
            server = subprocess.Popen([sys.executable, "-m", "http.server", str(self.port), "--bind", "127.0.0.1"],
                                      cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(server.wait)
            self.addCleanup(server.kill)
            self.serve([sys.executable, "-c", "pass"], folder, "http://127.0.0.1:%d/" % self.port)
        said = ""
        for words in lines:
            words = [w.replace(":8080/health", ":%d/" % self.port) for w in words[1:]]
            done = subprocess.run([binary] + words, cwd=folder, capture_output=True, timeout=120, check=False)
            self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
            said += done.stdout.decode().replace("\r\n", "\n")
        if printed is None:
            self.assertRegex(said, r"100 sent, 100 answered, 0 failed")
        else:
            self.assertEqual(same(said), same(printed))

    def test_every_page_with_a_first_section_is_checked_here(self):
        # `secrets` is left out by its name before anything in it is read.
        readmes = [p / "README.md" for p in STACK.iterdir() if p.name != "secrets" and (p / "README.md").is_file()]
        pages = {p.parent.name for p in readmes if "\n## A first " in p.read_text(encoding="utf-8")}
        self.assertEqual(pages, set(PRINTED) | set(SERVED) | set(TOOLS) | set(NEEDS_SERVER))

    def test_args(self):
        self.follow("args")

    def test_auth(self):
        self.follow("auth")

    def test_client(self):
        self.follow("client")

    def test_compress(self):
        self.follow("compress")

    def test_crypto(self):
        self.follow("crypto")

    def test_csv(self):
        self.follow("csv")

    def test_datetime(self):
        self.follow("datetime")

    def test_db(self):
        self.follow("db")

    def test_files(self):
        self.follow("files")

    def test_http(self):
        self.follow("http")

    def test_http2(self):
        self.follow("http2")

    def test_http3(self):
        self.follow("http3")

    def test_https(self):
        self.follow("https")

    def test_image(self):
        self.follow("image")

    def test_jobs(self):
        self.follow("jobs")

    def test_json(self):
        self.follow("json")

    def test_log(self):
        self.follow("log")

    def test_mail(self):
        self.follow("mail")

    def test_metrics(self):
        self.follow("metrics")

    def test_middleware(self):
        self.follow("middleware")

    def test_migrate(self):
        self.follow("migrate")

    def test_monitoring(self):
        self.follow("monitoring")

    def test_object_store(self):
        self.follow("object-store")

    def test_orm(self):
        self.follow("orm")

    def test_postgres(self):
        self.follow("postgres")

    def test_redis(self):
        self.follow("redis")

    def test_rpc(self):
        self.follow("rpc")

    def test_runtime(self):
        self.follow("runtime")

    def test_server(self):
        self.follow("server")

    def test_serverless(self):
        self.follow("serverless")

    def server_section(self, heading):
        """The program of the section HEADING of the server's page, in the package of its first section: tested
        and, on Linux, proved."""
        page = (STACK / "server" / "README.md").read_text(encoding="utf-8")
        program = page.split("\n## %s\n" % heading, 1)[1].split("```rust\n", 1)[1].split("\n```\n", 1)[0]
        self.assertIn("#[cfg(test)]", program)
        folder, _, _ = self.typed("server")
        (folder / "src" / "main.rt").write_text(program.replace(":8080", ":%d" % self.port) + "\n", encoding="utf-8")
        if not self.compiler:
            self.skipTest("no RATTLE_COMPILER: the program was not built")
        self.assertIn("test result: ok. 1 passed", self.run_in(folder, "test", "--compiler", self.compiler))
        if sys.platform.startswith("linux"):
            self.assertIn("Proved", self.run_in(folder, "prove", "--compiler", self.compiler))

    def test_server_sharing_state(self):
        self.server_section("Sharing state between routes")

    def test_server_testing_your_program(self):
        self.server_section("Testing your program")

    def test_notes_is_tested_and_proved(self):
        """What the notes app's page says under "Tests" of `cargo rattle`."""
        page = (STACK / "notes" / "README.md").read_text(encoding="utf-8")
        said = page.split("\n## Tests\n", 1)[1]
        self.assertIn("`cargo rattle test`", said)
        self.assertIn("`cargo rattle prove`", said)
        if not self.compiler:
            self.skipTest("no RATTLE_COMPILER: the app was not tested or proved")
        self.clone("notes")
        folder = self.dir / "rattle" / "stack" / "notes"
        self.assertIn("test result: ok.", self.run_in(folder, "test", "--compiler", self.compiler))
        if sys.platform.startswith("linux"):
            said = self.run_in(folder, "prove", "--compiler", self.compiler)
            print(said)
            self.assertIn("Proved", said)

    def test_the_accounts_example_is_tested_and_proved(self):
        """The one small app, as its page tells a reader to use it."""
        example = STACK / "guide" / "examples" / "accounts"
        page = (example / "README.md").read_text(encoding="utf-8")
        for command in ("cargo rattle run", "cargo rattle test", "cargo rattle prove"):
            self.assertIn("$ " + command + "\n", page)
        folder = self.dir / "rattle" / "stack" / "guide" / "examples" / "accounts"
        shutil.copytree(example, folder, ignore=shutil.ignore_patterns("target", "notes.db"))
        manifest = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
        for package in manifest["packages"].values():
            self.clone(os.path.basename(package["path"]))
        if not self.compiler:
            self.skipTest("no RATTLE_COMPILER: the app was not tested or proved")
        self.assertIn("test result: ok.", self.run_in(folder, "test", "--compiler", self.compiler))
        if sys.platform != "darwin":  # the package for a Mac has no `rattle_format`
            self.run_in(folder, "fmt", "--check", "--compiler", self.compiler)
        if sys.platform.startswith("linux"):
            self.assertIn("Proved", self.run_in(folder, "prove", "--compiler", self.compiler))

    def test_session(self):
        self.follow("session")

    def test_tls(self):
        self.follow("tls")

    def test_toml(self):
        self.follow("toml")

    def test_uuid(self):
        self.follow("uuid")

    def test_ws(self):
        self.follow("ws")

    def test_x509(self):
        self.follow("x509")

    def test_app(self):
        self.tool("app")

    def test_assets(self):
        self.tool("assets")

    def test_bindgen(self):
        self.tool("bindgen")

    def test_cbindgen(self):
        self.tool("cbindgen")

    def test_deploy(self):
        self.tool("deploy")

    def test_docs(self):
        self.tool("docs")

    def test_load(self):
        self.tool("load")

    def test_notes(self):
        self.tool("notes")


if __name__ == "__main__":
    unittest.main()
