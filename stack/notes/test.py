#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""The real notes program ends by itself on SIGTERM and SIGINT, as `docker stop` and Ctrl-C ask (Unix only).

Run: python3 -B stack/notes/test.py [PROGRAM]
Without a PROGRAM it builds one with stack/test.sh.
"""

import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

STACK = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def stops(program, work, name):
    port = free_port()
    env = {**os.environ, "NOTES_DB": str(work / f"{name}.db")}
    env.pop("PORT", None)
    process = subprocess.Popen([program, f"127.0.0.1:{port}"], env=env, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.05)
        begun = time.monotonic()
        process.send_signal(getattr(signal, name))
        _, said = process.communicate(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()
    took = time.monotonic() - begun
    if process.returncode != 0 or "stopped, 0 connection(s) cut off" not in said:
        sys.exit(f"FAIL {name}: status {process.returncode} after {took:.1f} s: {said}")
    print(f"ok: {name} ends the program with status 0 in {took:.2f} s")


def main():
    if os.name != "posix":
        print("skipped: signals are Unix's")
        return
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if len(sys.argv) > 1:
            program = Path(sys.argv[1]).resolve()
        else:
            subprocess.run([STACK / "test.sh", "notes"], check=True, env={**os.environ, "STACK_OUT": str(work / "out")}, cwd=STACK)
            program = work / "out" / "notes"
        for name in ("SIGTERM", "SIGINT"):
            stops(program, work, name)


if __name__ == "__main__":
    main()
