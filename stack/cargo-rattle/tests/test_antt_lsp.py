# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The proof stays open. Only the compiler can tell what its three imports mean."""

import argparse
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_build import make_compiler, write
from test_cargo_rattle import SCRIPT, _cwd, run_cargo_rattle
from test_cargo_rattle import cargo_rattle as cargo
from test_prove import make_kit


class Transport(unittest.TestCase):
    def test_lengths_are_bytes_and_messages_can_follow_each_other(self):
        msg = {"method": "initialize", "params": {"name": "𝓁"}}
        frame = cargo._lsp_frame(msg)
        pipe = bytearray(frame[:-1])
        self.assertIsNone(cargo._lsp_message(pipe))
        pipe.extend(frame[-1:] + b"Content-Length: 2\r\n\r\n{}")
        self.assertEqual(cargo._lsp_message(pipe), msg)
        self.assertEqual(cargo._lsp_message(pipe), {})
        for length in (b"-1", b"268435457"):
            with self.assertRaises(ValueError):
                cargo._lsp_message(bytearray(b"Content-Length: " + length + b"\r\n\r\n{}"))

    def test_platform_and_timeout(self):
        for platform in ("darwin", "win32"):
            with mock.patch.object(sys, "platform", platform):
                self.assertIn("Linux proof kit", run_cargo_rattle("antt-lsp")[2])
        with mock.patch.object(sys, "platform", "linux"):
            for seconds in ("0", "-1"):
                code, _, error = run_cargo_rattle("antt-lsp", "--startup-timeout", seconds)
                self.assertNotEqual(code, 0)
                self.assertIn("--startup-timeout", error)

    def test_offline_editor_reads_only_the_checked_archive(self):
        with tempfile.TemporaryDirectory() as tmp, _cwd(tmp):
            root = Path.cwd()
            dep = root / "extra"
            write(dep / "Rattle.json", json.dumps({"name": "extra", "version": "1.2.3", "crates": {"extra": {}}}))
            write(dep / "src/lib.rt", "pub fn answer() -> u8 { 7 }\n")
            archive = cargo.pack_folder(dep)[0]
            entry = {"version": "1.2.3", "url": "https://example.invalid/extra.zip", "sha256": cargo.sha256_file(archive)}
            write(root / "Rattle.json", json.dumps({"name": "app", "version": "0.1.0", "packages": {"extra": entry},
                                                     "crates": {"app": {"deps": ["extra"]}}}))
            write(root / "src/main.rt", "fn main() {}")
            for target in (None, root / "another target"):
                cache = (target or root / "target") / "packages"
                cached = cache / "extra-1.2.3.zip"
                stale = cache / "extra-1.2.3/src/lib.rt"
                write(stale, "in progress")
                shutil.copyfile(archive, cached)
                args = argparse.Namespace(target_dir=target, editor_target=root / "private", editor_archives=[],
                                          offline=True, quiet=True)
                project = cargo.load_project(args)
                extra = project.crates["extra"]
                self.assertTrue(extra.root.is_relative_to(args.editor_target))
                self.assertEqual(extra.root.read_bytes(), (dep / "src/lib.rt").read_bytes())
                self.assertEqual(stale.read_bytes(), b"in progress")
                self.assertEqual(cached.read_bytes(), archive.read_bytes())
                shutil.rmtree(args.editor_target)
                cached.write_bytes(b"wrong")
                with self.assertRaisesRegex(SystemExit, "sha256"):
                    cargo.load_project(args)
                cached.unlink()
                with self.assertRaisesRegex(SystemExit, "offline"):
                    cargo.load_project(args)

    def test_editor_files_do_not_invalidate_a_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            proofs = base / "proofs"
            proofs.mkdir()
            before = cargo._proof_inputs([base], [])
            swap = proofs / ".Lib.antt.swp"
            swap.write_bytes(b"a")
            self.assertEqual(cargo._proof_inputs([base], []), before)
            swap.unlink()
            self.assertEqual(cargo._proof_inputs([base], []), before)
            (proofs / "Lib.antt").write_text("mod proofs")
            self.assertNotEqual(cargo._proof_inputs([base], []), before)

    def test_a_folder_that_is_gone_by_now_has_no_files(self):
        self.assertEqual(list(cargo._editor_files(Path("there/is/no such folder"))), [])

    def test_restored_time_new_and_deleted_input(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            src = base / "src" / "lib.rt"
            src.parent.mkdir()
            src.write_bytes(b"fn a() {}")
            before = cargo._proof_inputs([base], [])
            old = src.stat()
            other = src.with_suffix(".new")
            other.write_bytes(b"fn b() {}")
            os.utime(other, ns=(old.st_atime_ns, old.st_mtime_ns))
            other.replace(src)
            self.assertNotEqual(before[src], cargo._proof_inputs([base], [])[src])
            src.unlink()
            self.assertNotIn(src, cargo._proof_inputs([base], []))


class Client(unittest.TestCase):
    def start(self, *options, **kwargs):
        self.log = self.enterContext(tempfile.TemporaryFile())
        self.buffer = bytearray()
        self.proc = subprocess.Popen([sys.executable, str(SCRIPT), "antt-lsp", *options],
                                     cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.log, bufsize=0, **kwargs)
        self.addCleanup(self.finish)
        self.send("initialize", {"capabilities": {}, "initializationOptions": getattr(self, "options", None)}, 1)
        self.assertTrue(self.read()["result"]["capabilities"]["hoverProvider"])
        self.send("initialized", {})

    def finish(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def send(self, method, params, key=None):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if key is not None:
            msg["id"] = key
        frame = memoryview(cargo._lsp_frame(msg))
        while frame:
            frame = frame[self.proc.stdin.write(frame):]

    def read(self, timeout=120):
        end = time.monotonic() + timeout
        while (msg := cargo._lsp_message(self.buffer)) is None:
            if not select.select([self.proc.stdout], [], [], max(0, end - time.monotonic()))[0]:
                break
            chunk = self.proc.stdout.read(65536)
            if not chunk:
                break
            self.buffer.extend(chunk)
        if msg is not None:
            return msg
        self.log.seek(0)
        self.fail("no LSP reply: " + self.log.read().decode(errors="replace"))


@unittest.skipUnless(sys.platform == "linux", "Linux process groups")
class Cancellation(Client):
    """Stall an actual subprocess, not the driver's clock or select loop."""

    def compiler(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        compiler = make_compiler(self.root / "kit")
        caps = cargo._lsp_frame({"id": 1, "result": {"capabilities": {"hoverProvider": True}}})
        write(compiler / "antt", f"#!{sys.executable}\nimport sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write({caps!r})\n")
        (compiler / "antt").chmod(0o755)
        return compiler

    def open_document(self, step, seconds=60, *, replay=0):
        compiler = self.compiler()
        # The marker pipe tells the client exactly when the requested step has started.
        self.marker = self.root / "started"
        os.mkfifo(self.marker)
        self.events = self.enterContext(open(self.marker, "r+b", buffering=0))
        write(compiler / "rattle", f"""#!{sys.executable}
import json, os, signal, sys
assert sys.argv[1] == {step!r}, sys.argv
if {replay!r}:
    def read():
        stream = sys.stdin.buffer
        size = int(stream.readline().split(b':')[1])
        assert stream.readline() == b'\\r\\n'
        return json.loads(stream.read(size))
    init = read()
    assert init['method'] == 'initialize'
    os.write(1, {cargo._lsp_frame({"id": 1, "result": {}})!r})
    assert read()['method'] == 'initialized'
    opened = read()
    assert opened['method'] == 'textDocument/didOpen'
    doc = opened['params']['textDocument']
    body = json.dumps(dict(method='textDocument/publishDiagnostics',
                           params=dict(uri=doc['uri'], version=doc['version'], diagnostics=[]))).encode()
    os.write(1, b'Content-Length: %d\\r\\n\\r\\n' % len(body) + body)
    if {replay == 2!r}:
        assert read()['method'] == 'textDocument/didOpen'
elif sys.argv[1] == 'theorem':
    os.write(1, b'Content-Length: 1000\\r\\n\\r\\n{{')
with open({str(self.marker)!r}, 'wb') as f:
    f.write(os.getpid().to_bytes(8, 'little'))
signal.pause()
""")
        (compiler / "rattle").chmod(0o755)
        make_kit(compiler)
        crates = {"app": {"deps": ["dep"] if step == "interface" else []}}
        if step == "interface":
            crates["dep"] = {"path": "dep"}
            write(self.root / "dep/src/lib.rt", "pub fn f() {}")
        write(self.root / "src/main.rt", "fn main() {}")
        write(self.root / "Rattle.json", json.dumps({"name": "app", "version": "0.1.0", "crates": crates}))
        self.options = "x" * 1048576  # even initialize alone exceeds the worker socket's capacity
        self.start("--compiler", str(compiler), "--crate", "app", "--startup-timeout", str(seconds),
                   env=dict(os.environ, TMPDIR=str(self.root)))
        self.uri = (self.root / "proofs/Lib.antt").as_uri()
        opened_at = time.monotonic()
        self.send("textDocument/didOpen", {"textDocument": {"uri": self.uri, "version": 1, "text": "mod proofs"}})
        if replay == 2:
            other = (self.root / "proofs/Other.antt").as_uri()
            self.send("textDocument/didOpen", {"textDocument": {"uri": other, "version": 1, "text": "mod Other"}})
        return opened_at

    def launch(self, step, *, replay=0):
        self.open_document(step, replay=replay)
        return self.started()

    def started(self):
        self.assertTrue(select.select([self.events], [], [], 8)[0], "the step didn't start")
        return int.from_bytes(self.events.read(8), "little")

    def ended(self, status):
        self.assertEqual(self.proc.wait(timeout=5), status)
        self.assertEqual(list(self.root.glob("rattle-antt-*")), [])

    def test_shutdown_during_interface(self):
        self.launch("interface")
        self.send("shutdown", {}, 3)
        self.assertEqual(self.read(5)["id"], 3)
        self.send("exit", {})
        self.ended(0)

    def test_exit_during_interface(self):
        self.launch("interface")
        self.send("exit", {})
        self.ended(1)

    def test_eof_during_interface(self):
        self.launch("interface")
        self.proc.stdin.close()
        self.ended(1)

    def test_terminate_during_interface(self):
        self.launch("interface")
        self.proc.terminate()
        self.ended(143)

    def test_deadline_and_retry_with_a_full_socket(self):
        # The deadline includes starting the worker. On a busy machine one
        # second can expire before the retry writes its pid to the pipe.
        seconds = 3
        # A wait for the pid could hide a timeout already in the pipe.
        opened_at = self.open_document("theorem", seconds=seconds)
        self.assertIn("--startup-timeout", str(self.read(5)))
        self.assertGreaterEqual(time.monotonic() - opened_at, seconds)
        first = self.started()
        self.assertNotEqual(first, self.started())
        self.assertIn("--startup-timeout", str(self.read(5)))
        self.send("textDocument/didSave", {"textDocument": {"uri": self.uri}})
        self.started()

    def test_each_recovered_worker_can_be_replaced(self):
        pid = self.launch("theorem", replay=1)
        self.assertEqual(self.read(5)["params"]["version"], 1)
        for version in (2, 3):
            os.kill(pid, 9)
            self.assertIn("compiler stopped", str(self.read(5)))
            self.send("textDocument/didChange", {"textDocument": {"uri": self.uri, "version": version},
                                                  "contentChanges": [{"text": f"mod proofs -- {version}"}]})
            pid = self.started()
            self.assertEqual(self.read(5)["params"], {"uri": self.uri, "version": version, "diagnostics": []})

    def test_crash_on_replay_does_not_keep_restarting(self):
        pid = self.launch("theorem", replay=2)
        for attempt in range(2):
            if attempt:
                pid = self.started()
            self.assertEqual(self.read(5)["params"]["diagnostics"], [])  # only the first proof got a reply
            os.kill(pid, 9)
            for _ in range(2):
                self.assertIn("compiler stopped", str(self.read(5)))
        self.assertFalse(select.select([self.events], [], [], 3)[0], "unbounded retries after initialize")
        self.send("textDocument/didSave", {"textDocument": {"uri": self.uri}})
        self.started()

    def test_removing_private_packages_is_not_an_edit(self):
        compiler = self.compiler()
        tmp = self.root / "linked tmp"
        tmp.symlink_to(self.root, target_is_directory=True)
        dep = self.root / "dep"
        write(dep / "Rattle.json", json.dumps({"name": "dep", "version": "1.0.0", "crates": {"dep": {}}}))
        write(dep / "src/lib.rt", "pub fn f() {}")
        with _cwd(self.root):
            archive = cargo.pack_folder(dep)[0].resolve()
        entry = {"version": "1.0.0", "url": "https://example.invalid/dep.zip", "sha256": cargo.sha256_file(archive)}
        cached = self.root / "target/packages/dep-1.0.0.zip"
        cached.parent.mkdir(parents=True, exist_ok=True)
        archive.replace(cached)
        # Fail after reading the private manifest, before any compiler step.
        write(self.root / "Rattle.json", json.dumps({"name": "app", "version": "0.1.0", "packages": {"dep": entry},
                                                     "crates": {"app": {"deps": ["dep", "missing"]}}}))
        write(self.root / "src/main.rt", "fn main() {}")
        self.start("--compiler", str(compiler), env=dict(os.environ, TMPDIR=str(tmp)))
        doc = {"uri": (self.root / "proofs/Lib.antt").as_uri()}
        self.send("textDocument/didOpen", {"textDocument": dict(doc, version=1, text="mod proofs")})
        self.assertIn("`missing`", str(self.read(5)))
        # Each request refreshes the watch list. No new diagnostic until a real input changes.
        for key in (2, 3):
            self.send("textDocument/hover", {"textDocument": doc, "position": {"line": 0, "character": 0}}, key)
            self.assertEqual(self.read(5), {"jsonrpc": "2.0", "id": key, "result": None})
        cached.write_bytes(b"invalid")
        self.assertIn("sha256", str(self.read(5)))

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid(), "needs permissions that hold for this user")
    def test_a_folder_that_cannot_be_read_is_reported_and_the_server_goes_on(self):
        self.launch("interface")
        shut = self.root / "dep/src"
        self.addCleanup(shut.chmod, 0o755)
        shut.chmod(0)
        self.assertIn("Permission denied: '%s'" % shut, self.read(5)["params"]["diagnostics"][0]["message"])
        shut.chmod(0o755)
        self.send("textDocument/didSave", {"textDocument": {"uri": self.uri}})
        self.started()
        self.proc.terminate()
        self.ended(143)

    def test_worker_lost_mid_frame(self):
        pid = self.launch("theorem")
        os.kill(pid, 9)
        self.assertIn("short LSP message", str(self.read(5)))
        self.assertNotEqual(pid, self.started())
        self.send("shutdown", {}, 4)
        self.assertEqual(self.read(5)["id"], 4)


@unittest.skipUnless(sys.platform == "linux" and (Path(os.environ.get("RATTLE_COMPILER", "")) / "prove").is_dir(),
                     "needs a Linux compiler package with the editor and proof kit")
class Operations(Client):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="editor space ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        example = SCRIPT.parents[2] / "rattle/tests/programs/operations"
        for folder in ("src", "proofs"):
            shutil.copytree(example / folder, self.root / folder)
        self.manifest = {"name": "operations", "version": "0.1.0", "crates": {"operations": {"path": ".", "deps": ["std"]}}}
        self.save_manifest()
        self.source = self.root / "src/main.rt"
        self.program = self.source.read_text(encoding="utf-8")
        self.proof = self.root / "proofs/Lib.antt"
        self.text = self.proof.read_text(encoding="utf-8")
        self.uri = self.proof.as_uri()
        self.start("--crate", "operations", "-j", "2")

    def save_manifest(self):
        (self.root / "Rattle.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def diagnostics(self):
        msg = self.read()
        self.assertEqual(msg.get("method"), "textDocument/publishDiagnostics", msg)
        self.assertEqual(msg["params"]["uri"], self.uri)
        return [d for d in msg["params"]["diagnostics"] if d["severity"] == 1]

    def hover(self, word):
        # Hover over the use in a term, not the import or an alias.
        line, col = next((n, line.index(word)) for n, line in enumerate(self.text.splitlines())
                         if line.startswith(" ") and word in line)
        self.send("textDocument/hover", {"textDocument": {"uri": self.uri},
                                         "position": {"line": line, "character": col + len(word) - 1}}, 2)
        msg = self.read()
        self.assertEqual(msg.get("id"), 2, msg)
        return msg["result"]

    def test_dependency_and_spec(self):
        self.manifest["crates"]["operations"]["deps"].append("helper")
        self.manifest["crates"]["helper"] = {"path": "crates/helper", "deps": ["std"]}
        self.save_manifest()
        helper = self.root / "crates/helper/src/lib.rt"
        helper.parent.mkdir(parents=True)
        helper.write_text("pub fn number() -> u8 ensures { result ≡ 7 } { 7 }", encoding="utf-8")
        spec = self.root / "specs/Lib.antt"
        spec.parent.mkdir()
        expected = "from Prim.Native.Nat use ℕ\nabbrev pub expected : ℕ\nexpected = 7\n"
        spec.write_text(expected, encoding="utf-8")
        self.source.write_text(self.program.replace("result ≡ 7", "result ≡ specs.expected"), encoding="utf-8")
        self.send("textDocument/didOpen", {"textDocument": {"uri": self.uri, "languageId": "antt",
                                                             "version": 1, "text": self.text}})
        self.assertEqual(self.diagnostics(), [])
        helper.write_text("pub fn number(", encoding="utf-8")
        self.assertIn("Cannot load", str(self.diagnostics()))
        helper.write_text("pub fn number() -> u8 { 7 }", encoding="utf-8")
        self.assertEqual(self.diagnostics(), [])
        spec.write_text(expected.replace("= 7", "= 8"), encoding="utf-8")
        errors = self.diagnostics()
        self.assertTrue(errors)
        self.assertNotIn("Cannot load", str(errors))
        spec.write_text(expected, encoding="utf-8")
        self.assertEqual(self.diagnostics(), [])

    def test_archive_appears_after_open(self):
        dep = self.root / "helper"
        write(dep / "Rattle.json", json.dumps({"name": "helper", "version": "0.1.0", "crates": {"helper": {}}}))
        write(dep / "src/lib.rt", "pub fn number() -> u8 { 7 }\n")
        with _cwd(self.root):
            archive = cargo.pack_folder(dep)[0].resolve()
        self.manifest["packages"] = {"helper": {"version": "0.1.0", "url": "https://example.invalid/helper.zip",
                                                "sha256": cargo.sha256_file(archive)}}
        self.manifest["crates"]["operations"]["deps"].append("helper")
        self.save_manifest()
        cache = self.root / "target/packages/helper-0.1.0.zip"
        stale = write(cache.parent / "helper-0.1.0/src/lib.rt", "not a crate")
        self.send("textDocument/didOpen", {"textDocument": {"uri": self.uri, "languageId": "antt",
                                                            "version": 1, "text": self.text}})
        self.assertIn("--offline", str(self.diagnostics()))
        cache.write_bytes(b"wrong archive")
        self.assertIn("sha256", str(self.diagnostics()))
        archive.replace(cache)
        self.assertEqual(self.diagnostics(), [])
        self.assertIsNotNone(self.hover("main-contract"))
        self.assertEqual(stale.read_bytes(), b"not a crate")
        self.assertFalse((self.root / "target/prove").exists())

    def test_saved_unfinished_proof_through_symlink(self):
        alias = self.root / "linked package"
        alias.symlink_to(self.root, target_is_directory=True)
        self.uri = (alias / "proofs/Lib.antt").as_uri()
        incomplete = self.text + "\nunfinished : (\n"
        self.proof.write_text(incomplete, encoding="utf-8")
        self.send("textDocument/didOpen", {"textDocument": {"uri": self.uri, "languageId": "antt",
                                                            "version": 1, "text": incomplete}})
        errors = self.diagnostics()
        self.assertIn("Parse", [e.get("code") for e in errors], errors)
        self.assertIsNotNone(self.hover("goals.main"))
        self.send("textDocument/didChange", {"textDocument": {"uri": self.uri, "version": 2},
                                             "contentChanges": [{"text": self.text}]})
        self.assertEqual(self.diagnostics(), [])
        self.assertIsNotNone(self.hover("goals.main"))
        self.proof.write_text(self.text, encoding="utf-8")
        self.assertEqual(self.diagnostics(), [])

    def test_generated_imports_and_reload(self):
        marker = self.root / "target/prove/record.json"
        marker.parent.mkdir(parents=True)
        marker.write_text("untouched")
        self.proof.with_name(".#Lib.antt").symlink_to("user@host.1234")
        self.proof.with_name(".Lib.antt.swp").write_bytes(b"swap")
        self.proof.with_name("#Lib.antt#").write_text("an unfinished buffer")
        self.proof.with_name("Lib.antt~").write_text("old proof")
        self.send("textDocument/didOpen", {"textDocument": {"uri": self.uri, "languageId": "antt",
                                                             "version": 1, "text": self.text}})
        self.assertEqual(self.diagnostics(), [])
        for word in ("goals.main", "src.main", "main-contract"):
            self.assertIsNotNone(self.hover(word), word)
        # Keep the whole proof unchanged and save a different postcondition. The worker must
        # publish the refusal without waiting for another edit or even a hover.
        self.source.write_text(self.program.replace("result ≡ 7", "result ≡ 8"), encoding="utf-8")
        errors = self.diagnostics()
        self.assertTrue(errors)
        self.assertNotIn("Cannot load", str(errors))
        self.source.write_text("fn main(\n", encoding="utf-8")
        self.assertIn("Cannot load", str(self.diagnostics()))
        self.assertIsNone(self.hover("goals.main"))
        self.source.write_text(self.program, encoding="utf-8")
        self.assertEqual(self.diagnostics(), [])
        self.assertIsNotNone(self.hover("goals.main"))
        # A different store changes the generated code, without changing the contract.
        self.source.write_text(self.program.replace("address), 7", "address), 8"), encoding="utf-8")
        errors = self.diagnostics()
        leaving = next(n for n, line in enumerate(self.text.splitlines()) if "leaving []" in line)
        self.assertIn(leaving, [e["range"]["start"]["line"] for e in errors], errors)
        self.source.write_text(self.program, encoding="utf-8")
        self.assertEqual(self.diagnostics(), [])
        self.send("textDocument/didChange", {"textDocument": {"uri": self.uri, "version": 2},
                                             "contentChanges": [{"text": self.text.replace("src.main", "src.unknown")}]})
        self.assertIn("unknown", str(self.diagnostics()))
        self.source.write_text(self.program + "\n", encoding="utf-8")
        self.assertIn("unknown", str(self.diagnostics()))
        self.send("textDocument/didClose", {"textDocument": {"uri": self.uri}})
        self.assertEqual(self.diagnostics(), [])
        self.send("shutdown", {}, 3)
        self.assertEqual(self.read().get("id"), 3)
        self.send("exit", {})
        self.assertEqual(self.proc.wait(timeout=10), 0)
        self.assertEqual(marker.read_text(), "untouched")
        self.assertEqual(self.proof.read_text(encoding="utf-8"), self.text)
