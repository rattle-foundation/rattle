#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Wrong versions of a library's own items, given to this kernel after the library: library_mutants.py KERNEL COUNT SEED FILE...

The files are a library as `library.py` or `antt print --standalone` leaves it, the first with the names under `Prim`, which antt-core has built in. A mutant is an
item under a new name with one name, variable or level in it, or in its type, replaced by another. What this kernel accepts, antt-core
has to accept too: it is asked once, about the library and all of these. What this kernel refuses is counted and not judged, for antt-core stops at the first error."""
import collections
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import fixtures as f
import library

NAME = re.compile(r'"((?:[^"\\]|\\.)*)"')
WORD = re.compile(r"(?<![\w.@{'])[^\W\d_][\w'′]*(?![\w.:])")
LEVEL = re.compile(r"(?<=\{)\d(?=\})|(?<=Type )\d")
WORDS_OF_THE_LANGUAGE = {"Type", "let", "in", "the", "Path", "Sub", "Ext", "coe", "hcom", "inS", "outS", "V", "vin", "vproj", "Σ", "λ", "Υ", "I", "F"}


def levels_of(block):
    found = re.match(r'"(?:[^"\\]|\\.)*" \{([^}]*)\} :', block)
    return len(found[1].split()) if found else 0


def replaced(text, blocks, by_levels, rng, way):
    """The text with one place changed: another name with as many levels, another variable of the text, or another level."""
    if way == "level":
        places = list(LEVEL.finditer(text))
        new = lambda place: str(rng.choice([n for n in (0, 1, 2) if str(n) != place[0]]))
    elif way == "variable":
        bare = NAME.sub(lambda m: '"' + "0" * (len(m[0]) - 2) + '"', text)
        places = [m for m in WORD.finditer(bare) if m[0] not in WORDS_OF_THE_LANGUAGE]
        words = sorted({m[0] for m in places})
        if len(words) < 2:
            return None
        new = lambda place: rng.choice([w for w in words if w != place[0]])
    else:
        places = [m for m in NAME.finditer(text) if m[1] in blocks]
        def new(place):
            levels = levels_of(blocks[place[1]])
            near = [m[1] for m in places if m[1] != place[1] and levels_of(blocks[m[1]]) == levels]
            return '"' + rng.choice(near if near and rng.random() < 0.7 else by_levels[levels]) + '"'
    if not places:
        return None
    place = rng.choice(places)
    return text[:place.start()] + new(place) + text[place.end():]


def mutant(blocks, names, by_levels, rng, number):
    """An item with one fault, or None if the one that was drawn has no place for it."""
    name = rng.choice(names)
    block = blocks[name].strip("\n")
    parts = block.split(f'\n"{name}"', 1)
    if not block.startswith(f'"{name}"') or len(parts) != 2 or len(block) > 4000:
        return None
    signature, body = parts[0][len(name) + 2:], parts[1]
    way = rng.choice(["name", "variable", "variable", "level"])
    if rng.random() < 0.6:
        body = replaced(body, blocks, by_levels, rng, way)
    else:
        signature = replaced(signature, blocks, by_levels, rng, way)
    if body is None or signature is None:
        return None
    fresh = f'"mutant.{number}"'
    return f"{fresh}{signature}\n{fresh}{body}\n"


def main():
    kernel, count, seed, files = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
    rng, blocks = random.Random(seed), {}
    for path in files[1:]:
        blocks.update(library.blocks_of(Path(path).read_text(encoding="utf-8")))
    names, made, by_levels = list(blocks), {}, {}
    for name in names:
        by_levels.setdefault(levels_of(blocks[name]), []).append(name)
    while len(made) < count:
        text = mutant(blocks, names, by_levels, rng, len(made))
        if text is not None:
            made[f"mutant.{len(made)}"] = text
    folder = Path(tempfile.mkdtemp(prefix="library-mutants-", dir=f.SCRATCH))
    paths = []
    for name, text in made.items():
        paths.append(folder / f"{name}.core.antt")
        paths[-1].write_text(text, encoding="utf-8")
    flags = ["--allow-axioms", library.AXIOMS, "--allow-native-ext"]
    start = time.monotonic()
    done = subprocess.run([kernel, *flags, library.NATIVES, "--library", *files, *map(str, paths)], capture_output=True, text=True)
    # each mutant is a file of its own, for one that cannot be read takes all of its file with it, and only a line that says `accept` counts as a yes
    yes = {m[1] for m in re.finditer(r"^accept 1 of 1 items: .*/(mutant\.\d+)\.core\.antt$", done.stdout, re.M)}
    no = re.findall(r"^refused.*/mutant\.\d+\.core\.antt\n  (\w+ \S+)", done.stdout, re.M)
    print(f"status {done.returncode}, {len(yes)} accepted and {len(no)} refused of {count}, {time.monotonic() - start:.0f} s")
    if len(yes) + len(no) != count:
        print("no answer for some", done.stdout[-300:], done.stderr[-300:])
        return 2
    print(", ".join(f"{n} {cause}" for cause, n in collections.Counter(no).most_common()))
    accepted = [text for name, text in made.items() if name in yes]
    (folder / "accepted.core.antt").write_text("\n".join(accepted) + "\n", encoding="utf-8")
    core = subprocess.run([str(f.TOOLS / "antt-core"), "--kernel", "new", "-j", "1", *flags, "nat,list,char,string", *files[1:], str(folder / "accepted.core.antt")], capture_output=True, text=True)
    print(f"antt-core on the {len(accepted)} accepted: status {core.returncode}")
    if core.returncode != 0:
        print("FALSE_YES?", (core.stdout + core.stderr)[-600:], folder)
    return core.returncode


if __name__ == "__main__":
    sys.exit(main())
