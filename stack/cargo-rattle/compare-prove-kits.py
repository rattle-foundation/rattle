#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Compares two proof kits that were made from the same texts by two builds of the compiler.

  compare-prove-kits.py KIT KIT

A result names the build that made it, and holds hashes of files that name it. So two builds never give the same bytes, and a plain
comparison can't tell this from another proof. This one reads the formats and leaves out only what follows from the build's name:

- the id in the first line of a compiler's file (rattle/compiler/cli/src/header.rt), and the checksum at its end if more than the id differs;
- of a checked module of antt the lines `seal`, `kernel`, `head` and `digest` (antt-elab/src/artifact.rs);
- of an interface its checksums, its hash, which a record of the kit has to name, and the length of a module's file, which has to
  differ by as much as the names of the two builds (rattle/compiler/antt-facade/src/interface.rs);
- of a record what it `wrote`, and it has to have `read` what the same steps wrote, in any order (antt-facade/src/records.rs);
- of `records/built-in` the line `kernel`, the keys and the checksum;
- of KIT.json the hash of the compiler.

Any other difference in a result, a text, the recipe or what KIT.json says is printed, and the status is 1. Two kits of the same build
have to hold the same bytes. Each kit is first checked against its own KIT.json, because the checksums and hashes that are left out
would hide a damaged file. A folder that is no whole kit ends with the status 2, and so does a kit whose results come from more than
one build, or whose records name two results of one step or not what an interface is.
"""
import hashlib
import json
import re
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ID = re.compile(rb"rattle [0-9a-f]{16} ")
MODULE = re.compile(rb"--@ antt-checked \d+\n--@ seal [0-9a-f]{64}\n--@ kernel ([^\n]+)\n")
KERNEL = re.compile(rb"--@ kernel ([^\n]+)\n")
BODY = re.compile(rb"\n--@ body \d+\n")
OWN = re.compile(rb"^--@ (seal|kernel|head|digest) [^\n]*$", re.M)
RECORD = re.compile(rb'\{"checked":[^\n]*\}\n')
KEY = re.compile(rb"sha256:[0-9a-f]{64} (\d+ \d+\n)")
BLOCK, SUM = 4096, 8  # an interface has a checksum of 8 bytes for each block of its files
FORMAT = 1  # of KIT.json, as make-prove-kit.py writes it


def unique(pairs):
    """An object of KIT.json. Of a key that is there twice, json would keep the last and hide the other."""
    if len(dict(pairs)) != len(pairs):
        raise ValueError("a key is there twice")
    return dict(pairs)


def module(data):
    """A module's file without the four lines, and the name of the build."""
    m, end = MODULE.match(data), BODY.search(data).end()
    return OWN.split(data[:end]), data[end:], m[1]


def same_module(p, q):
    """Whether two builds made P and Q from the same module. Of the four lines only the name of the build has another length."""
    (h1, b1, k1), (h2, b2, k2) = module(p), module(q)
    return (h1, b1) == (h2, b2) and len(p) - len(q) == len(k1) - len(k2)


def interface(data):
    """(floors and homes, [(module, its file)]) of an interface, which starts with its checksum."""
    size_of_head = int(data[16:32], 16)
    head, at = data[32:32 + size_of_head], 32 + size_of_head
    zero = head.index(b"\0")
    count, = struct.unpack_from("<Q", head, zero + 1)
    pos, parts = zero + 9, []
    for _ in range(count):
        size, = struct.unpack_from("<Q", head, pos)
        name = head[pos + 8:pos + 8 + size]
        pos += 8 + size
        length, = struct.unpack_from("<Q", head, pos)
        pos += 8
        parts.append((name, data[at:at + length]))
        at += length
    if data[16:32] != b"%016x" % size_of_head or len(head) - pos != SUM * -(-sum(len(file) for _, file in parts) // BLOCK) or at + 32 != len(data):
        raise ValueError("an interface of another format")
    return head[:zero], parts


def rows(text):
    """The records in TEXT. Only their usual form is read: in another one, two texts could say the same and not be the same."""
    lines = RECORD.findall(text)
    found = [json.loads(line) for line in lines]
    if [json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode() + b"\n" for row in found] != lines:
        raise ValueError("a record in another format")
    return found


def origin(kit, names):
    """({what a step of KIT wrote: the step's root}, the names of the build in its results). A kit comes from one run of one build: the names
    and hashes that the comparison leaves out would hide another."""
    wrote, roots, builds, hashes = {}, {}, (set(), set()), {}
    for name in names:
        data = (kit / name).read_bytes()
        for found, build in zip((ID.findall(data[:24]), KERNEL.findall(data)), builds):
            build.update(found)
        if max(map(len, builds)) > 1:
            no_answer(kit, "its results are of more than one build (%s)" % name)
        for row in rows(data) if name.endswith((".records", ".theorem")) else ():
            if wrote.setdefault(row["wrote"], row["root"]) != row["root"]:
                raise ValueError("two steps wrote the same: %s and %s" % (wrote[row["wrote"]], row["root"]))
            if roots.setdefault(row["root"], row["wrote"]) != row["wrote"]:
                no_answer(kit, "its records name two results of %s" % row["root"])
        if name.endswith((".contracts", ".theorem")):
            hashes[name] = data[-40:-8].hex()  # of the interface: its last 32 bytes, before its length
    for name in hashes:
        if hashes[name] not in wrote:
            no_answer(kit, "%s is not what its records name" % name)
    return wrote, builds


def records(text, wrote):
    """The records without what they wrote; what they read is named by the root of the step that wrote it."""
    found = rows(text)
    for row in found:
        del row["wrote"]
        row["read"] = sorted([h in wrote, wrote.get(h, h)] for h in row["read"])
    return [json.dumps(row) for row in found]


def between(text, checksum):
    """What a compiler's file has between its records and beside CHECKSUM, without the checksum at its end."""
    return [part.split(checksum) if checksum else part for part in RECORD.split(text[:-8])]


def differences(a, b, kind, wrote):
    if a == b:
        return []
    if MODULE.match(a) and MODULE.match(b):
        return [] if same_module(a, b) else ["another module"]
    if kind == "built-in":
        x, y = (KEY.split(d[d.index(b"\n"):-16]) for d in (a, b))
        return [] if x == y and KERNEL.match(a) and KERNEL.match(b) else ["other built-in modules"]
    if not (ID.match(a) and ID.match(b)):
        return ["other bytes"]
    a, b = a[24:], b[24:]
    if a == b:
        return []
    if a[:-8] == b[:-8]:
        return ["another checksum of the same bytes"]
    found, sums = [], (None, None)
    if kind in ("contracts", "theorem"):
        (a, ia), (b, ib) = tail(a), tail(b)
        sums = ia[:16], ib[:16]
        (fa, pa), (fb, pb) = interface(ia), interface(ib)
        if fa != fb:
            found.append("other floors or homes")
        if [n for n, _ in pa] != [n for n, _ in pb]:
            return found + ["other modules"]
        for (name, p), (_, q) in zip(pa, pb):
            if not same_module(p, q):
                found.append("another module " + name.decode())
    if records(a, wrote[0]) != records(b, wrote[1]):
        found.append("other records")
    if between(a, sums[0]) != between(b, sums[1]):
        found.append("another head")
    return found


def tail(data):
    length, = struct.unpack("<Q", data[-8:])
    return data[:-8 - length], data[-8 - length:-8]


def no_answer(kit, why):
    print("error: %s is no whole proof kit: %s" % (kit, why), file=sys.stderr)
    sys.exit(2)


def whole(kit):
    """KIT.json of KIT, once each file that it lists is there with its size and hash, and no other file or link is."""
    def problem(item):
        rel, entry = item
        if rel not in found:
            return "%s is missing" % rel
        data = (kit / rel).read_bytes()
        same = json.dumps([len(data), hashlib.sha256(data).hexdigest()]) == json.dumps(entry)  # as text, true is not 1
        return None if same else "%s is not the file that KIT.json lists" % rel
    try:
        listed = json.loads((kit / "KIT.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
        files = listed["files"]
        paths = list(kit.rglob("*"))
        found = {p.relative_to(kit).as_posix() for p in paths if p.is_file()} - {"KIT.json"}
        bad = ["%s is a link" % p.relative_to(kit).as_posix() for p in paths if p.is_symlink()]
        bad += ["%s is not in KIT.json" % rel for rel in sorted(found - set(files))]
        if listed.get("format") != FORMAT:
            bad += ["its format is %r, and this program reads %d" % (listed.get("format"), FORMAT)]
        if not re.fullmatch("[0-9a-f]{64}", str(listed.get("compiler_sha256"))):
            bad += ["it names no compiler"]
        if not any(rel.startswith("prebuilt/") for rel in files):
            bad += ["it has no result of a step"]
        with ThreadPoolExecutor(8) as pool:
            bad += [p for p in pool.map(problem, sorted(files.items())) if p]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        bad = ["its KIT.json can't be read (%s)" % e]
    if bad:
        no_answer(kit, bad[0])
    return listed


def compare(kits, listed):
    """([(file, what differs)], how many results have the same bytes, how many only another build's name)."""
    texts = [{rel: entry for rel, entry in k["files"].items() if not rel.startswith("prebuilt/")} for k in listed]
    results = [sorted(rel for rel in k["files"] if rel.startswith("prebuilt/")) for k in listed]
    bad = [(rel, ["another text"]) for rel in sorted(set(texts[0]) | set(texts[1])) if texts[0].get(rel) != texts[1].get(rel)]
    # as JSON texts: null is not a missing key, and true is not 1
    facts = [{key: json.dumps(value, sort_keys=True) for key, value in k.items() if key not in ("files", "compiler_sha256")} for k in listed]
    bad += [("KIT.json", ["another " + key]) for key in sorted({*facts[0], *facts[1]}) if facts[0].get(key) != facts[1].get(key)]
    bad += [(rel, ["only in one kit"]) for rel in sorted(set(results[0]) ^ set(results[1]))]
    origins = []
    for kit, names in zip(kits, results):
        try:
            origins.append(origin(kit, names))
        except (ValueError, KeyError, TypeError) as e:
            no_answer(kit, "its records can't be read (%s)" % e)
    wrote, builds = zip(*origins)
    same = other = 0
    for rel in sorted(set(results[0]) & set(results[1])):
        a, b = ((kit / rel).read_bytes() for kit in kits)
        if a == b:
            same += 1
            continue
        try:
            kind = rel.rsplit("/", 1)[1].rsplit(".", 1)[-1]
            found = ["other bytes from the same build"] if builds[0] == builds[1] else differences(a, b, kind, wrote)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, struct.error) as e:
            found = ["other bytes, in a format that this program doesn't read (%s)" % e]
        other += not found
        bad += [(rel, found)] if found else []
    return bad, same, other


def main():
    if len(sys.argv) != 3:
        print("usage: compare-prove-kits.py KIT KIT", file=sys.stderr)
        return 2
    kits = [Path(p) for p in sys.argv[1:]]
    bad, same, other = compare(kits, [whole(kit) for kit in kits])
    for name, found in bad:
        print("%s: %s" % (name, ", ".join(found)))
    print("%d results are the same, %d are the same but for the build's name and what follows from it, %d differences" % (same, other, len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
