#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Everything that some modules rest on, given to both kernels: closures.py KERNEL FOLDER FILE.antt...

`antt print --standalone` writes a module with all that it mentions, directly or not. The closures of the modules are merged into one library in FOLDER, in pieces of
40 MB: an item that is there already is left out if its text is the same, and it is an error if it is not. The items under `Prim` go first, in a piece of their own,
since antt-core has them built in. FOLDER keeps the pieces, so a second run with no FILE asks the kernels again. A big closure takes gigabytes of disk and memory."""
import hashlib
import subprocess
import sys
from pathlib import Path

import fixtures as f
import library

PIECE = 40_000_000
TIME = ["/usr/bin/time", "-f", "%U s of CPU, %M KB, status %x"]


class Pieces:
    def __init__(self, folder):
        self.folder, self.seen, self.prelude, self.piece, self.size, self.number = folder, {}, [], [], 0, 0

    def write(self):
        if self.piece:
            self.number += 1
            (self.folder / f"{self.number:04}.core.antt").write_text("\n".join(self.piece) + "\n", encoding="utf-8")
            self.piece, self.size = [], 0

    def add(self, name, text):
        digest = hashlib.sha256(text.encode()).digest()
        if name in self.seen:
            assert self.seen[name] == digest, f"two texts for {name}"
            return
        self.seen[name] = digest
        if name.startswith("Prim."):
            self.prelude.append(text.rstrip("\n"))
            return
        self.piece.append(text.rstrip("\n"))
        self.size += len(text)
        if self.size > PIECE:
            self.write()

    def end(self):
        self.write()
        (self.folder / "0000.core.antt").write_text("\n".join(self.prelude) + "\n", encoding="utf-8")


def main():
    kernel, folder, modules = sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
    if modules:
        folder.mkdir()
        pieces = Pieces(folder)
        for module in modules:
            before = len(pieces.seen)
            blocks = library.blocks_of(library.antt("--standalone", module))
            for name, text in blocks.items():
                pieces.add(name, text)
            print(f"{module}: {len(blocks)} items, {len(pieces.seen) - before} new", flush=True)
        pieces.end()
    files = sorted(str(p) for p in folder.glob("*.core.antt"))
    print(f"{len(files)} pieces, {sum(Path(p).stat().st_size for p in files) >> 20} MB", flush=True)
    flags = ["--allow-axioms", library.AXIOMS, "--allow-native-ext"]
    ours = subprocess.run([*TIME, kernel, *flags, library.NATIVES, "--library", *files], capture_output=True, text=True)
    for line in ours.stdout.splitlines():
        if not line.startswith("accept "):
            print(line)
    print("kernel:", ours.stderr.strip().splitlines()[-1], flush=True)
    core = subprocess.run([*TIME, str(f.TOOLS / "antt-core"), "--kernel", "new", "-j", "1", *flags, "nat,list,char,string", *files[1:]], capture_output=True, text=True)
    print("antt-core:", core.stdout.strip().splitlines()[-1] if core.stdout else "", core.stderr.strip().splitlines()[-1])
    return 1 if ours.returncode or core.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
