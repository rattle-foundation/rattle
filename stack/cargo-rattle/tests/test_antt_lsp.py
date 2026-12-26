# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The proof stays open. Only the compiler can tell what its three imports mean."""

import io
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import SCRIPT
from test_cargo_rattle import cargo_rattle as cargo


class Transport(unittest.TestCase):
    def test_lengths_are_bytes_and_messages_can_follow_each_other(self):
        msg = {"method": "initialize", "params": {"name": "𝓁"}}
        pipe = io.BytesIO(cargo._lsp_frame(msg) + b"Content-Length: 2\r\n\r\n{}")
        self.assertEqual(cargo._lsp_message(pipe), msg)
        self.assertEqual(cargo._lsp_message(pipe), {})
        for length in (b"-1", b"268435457", b"22"):
            with self.assertRaises(ValueError):
                cargo._lsp_message(io.BytesIO(b"Content-Length: " + length + b"\r\n\r\n{}"))

    def test_stalled_worker_cannot_block_initialization(self):
        # The deadline covers a full pipe even if the compiler never consumes initialize.
        cmd = [sys.executable, "-c", "import time; time.sleep(30)"]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
            try:
                with self.assertRaises(cargo.StepTimedOut):
                    cargo._start_editor(proc, {"method": "initialize", "params": {"data": "x" * 1048576}}, 0.2)
                self.assertNotEqual(proc.wait(timeout=5), 0)
            finally:
                proc.kill()

    def test_no_reply_before_deadline(self):
        cmd = [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc:
            with self.assertRaises(cargo.StepTimedOut):
                cargo._start_editor(proc, {"method": "initialize"}, 0.2)
            self.assertNotEqual(proc.wait(timeout=5), 0)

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


@unittest.skipUnless(sys.platform == "linux" and (Path(os.environ.get("RATTLE_COMPILER", "")) / "prove").is_dir(),
                     "needs a Linux compiler package with the editor and proof kit")
class Operations(unittest.TestCase):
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
        self.log = self.enterContext(tempfile.TemporaryFile())
        self.proc = subprocess.Popen([sys.executable, str(SCRIPT), "antt-lsp", "--crate", "operations", "-j", "2"],
                                     cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, bufsize=0)
        self.addCleanup(self.finish)
        self.send("initialize", {"capabilities": {}}, 1)
        self.assertTrue(self.read()["result"]["capabilities"]["hoverProvider"])
        self.send("initialized", {})

    def save_manifest(self):
        (self.root / "Rattle.json").write_text(json.dumps(self.manifest), encoding="utf-8")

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

    def read(self):
        if select.select([self.proc.stdout], [], [], 120)[0]:
            msg = cargo._lsp_message(self.proc.stdout)
            if msg:
                return msg
        self.log.seek(0)
        self.fail("no LSP reply: " + self.log.read().decode(errors="replace"))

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
