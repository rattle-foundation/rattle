#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Exercise the same compiler, contracts and link records as this crate's .dev trial.
set -eu
export RATTLE_DEV_STATE=$TEST_TMPDIR/state
exec python3 - "$@" <<'PY'
import io
import json
import os
import subprocess
import sys
from pathlib import Path

dev, compiler, proof = sys.argv[1:]
path = Path(proof).absolute()
state = Path(os.environ["RATTLE_DEV_STATE"])
for extra in ([], ["--trial", "--tests"], ["--trial", "--only", "main"]):
    refused = subprocess.run(["./" + compiler, "theorem", "--crate-name", "operations", "--output", str(state),
                              "--antt-lsp", str(path.parent), *extra, "--untracked", str(path.parents[1] / "src/main.rt")],
                             capture_output=True, timeout=30)
    assert refused.returncode == 1 and b"`--antt-lsp` needs" in refused.stderr, refused


def frame(method, params, **fields):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, **fields}, ensure_ascii=False).encode()
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


text = path.read_text(encoding="utf-8")
uri = path.as_uri()
line, col = next((n, s.index("goals.main")) for n, s in enumerate(text.splitlines()) if ": goals.main" in s)
requests = [frame("initialize", {"capabilities": {}}, id=1), frame("initialized", {}),
            frame("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "antt", "text": text, "version": 1}}),
            frame("textDocument/hover", {"textDocument": {"uri": uri}, "position": {"line": line, "character": col + 8}}, id=2),
            frame("textDocument/didChange", {"textDocument": {"uri": uri, "version": 2},
                                             "contentChanges": [{"text": text.replace("src.main", "src.unknown")}]}),
            frame("shutdown", {}, id=3), frame("exit", {})]
run = subprocess.run(["./" + dev, "--antt-lsp", str(path.parent)], input=b"".join(requests),
                     stdout=subprocess.PIPE, check=True, timeout=240)
stream = io.BytesIO(run.stdout)
replies = []
while header := stream.readline():
    assert header.startswith(b"Content-Length: ") and stream.readline() == b"\r\n", header
    replies.append(json.loads(stream.read(int(header.split(b":")[1]))))
init, opened, hover, changed, shutdown = replies
assert init["result"]["capabilities"]["hoverProvider"]
assert opened["params"]["uri"] == uri and not [e for e in opened["params"]["diagnostics"] if e["severity"] == 1], opened
assert hover["id"] == 2 and hover["result"], hover
assert any("unknown" in e["message"] for e in changed["params"]["diagnostics"]), changed
assert shutdown["id"] == 3 and shutdown["result"] is None, shutdown
assert not (state / "theorem").exists()
PY
