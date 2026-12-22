# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Mutants of the accept fixtures, and what the two Rust kernels say of each.

    python3 tools/mutate.py             writes the mutants below $SCRATCH, asks the three commands, fills corpus/mutants.tsv
    python3 tools/mutate.py --summary   reads the table

A mutant is one small edit of one fixture. Which edits are taken is decided by SEED and the fixture's name alone, so the
texts are made again from the table's seed and are not kept in the repository.
"""

import collections
import random
import re
import sys
from pathlib import Path

import fixtures as f

SEED = 1
PER_KIND = 4
# Of the kernel's own tests, which are few and all of whose text is of the fragment
PER_KIND_OWN = 40
TABLE = f.CORPUS / "mutants.tsv"
NAMES = ["file", "kind", "number", "sha256", "antt", "new", "proved"]
MUTANTS = f.SCRATCH / "rattle-kernel-mutants"

PUNCTUATION = r"(){}:;,.=→λ×⊔?|\[\]@↦∧∨⊤⊥⟨⟩\""
TOKEN = re.compile(
    r"(?P<space>[ \n]+)|(?P<comment>--[^\n]*)|(?P<quoted>\.?\"[^\"\n]*\")"
    rf"|(?P<literal>\\[^\s]+ [^\s{PUNCTUATION}]+)"
    rf"|(?P<proj>(?<=[^\s])\.[^\s\\{PUNCTUATION}]+)"
    rf"|(?P<word>[^\s\\{PUNCTUATION}]+)|(?P<mark>.)"
)
KEYWORDS = set(
    "let in the Type record sealed symbol axiom + data where elim com 𝕀 𝔽 Υ * Ext PathP Path coe fcoe tcoe hcom V vin "
    "vproj box cap in_s out_s Sub ≤".split()
)
OPEN, CLOSE = "([{⟨", ")]}⟩"


class Token:
    __slots__ = ("kind", "text", "start", "end", "match")

    def __init__(self, kind, text, start, end):
        self.kind, self.text, self.start, self.end, self.match = kind, text, start, end, None

    @property
    def name(self):
        return self.kind == "quoted" and self.text[0] == '"' or (
            self.kind == "word" and self.text not in KEYWORDS and not self.text.isdigit()
        )


def tokens_of(text):
    """The tokens of a text without block comments, each bracket with the place of the one that it matches."""
    found, stack = [], []
    for m in TOKEN.finditer(text):
        if m.lastgroup in ("space", "comment"):
            continue
        token = Token(m.lastgroup, m[0], m.start(), m.end())
        if token.text in OPEN and token.kind == "mark":
            stack.append(len(found))
        elif token.text in CLOSE and token.kind == "mark" and stack:
            token.match = stack.pop()
            found[token.match].match = len(found)
        found.append(token)
    return found


class Source:
    """One fixture's text, cut into tokens and declaration blocks."""

    def __init__(self, text):
        self.text = text
        self.toks = tokens_of(text)
        starts = [k for k, t in enumerate(self.toks) if t.start == 0 or text[t.start - 1] == "\n"]
        self.blocks = list(zip(starts, starts[1:] + [len(self.toks)]))
        self.constructors = {}  # name -> the constructors of its declaration
        self.sites = set()  # places where a constructor or an item is declared
        self.types, self.values = [], []  # (block, name) of each item, in order
        for b, (lo, hi) in enumerate(self.blocks):
            self.read_block(b, lo, hi)

    def read_block(self, b, lo, hi):
        t = self.toks
        head = t[lo].text
        if head in ("data", "record") and lo + 1 < hi:
            self.sites.add(lo + 1)
            self.types.append((b, t[lo + 1].text))
            where = next((k for k in range(lo, hi) if t[k].text == "where"), hi)
            names, indent = [], None
            for k in range(where + 1, hi - 1):
                line = self.text.rfind("\n", 0, t[k].start) + 1
                column = t[k].start - line
                if self.text[line : t[k].start].strip() == "" and column and (indent is None or column == indent):
                    indent = column
                    if t[k].name and t[k + 1].text == ":":
                        names.append(t[k].text)
                        self.sites.add(k)
            if head == "data":
                for name in names:
                    self.constructors[name] = names
        else:
            k = lo + 1 if head in ("sealed", "symbol", "axiom") else lo
            if k < hi and t[k].name:
                self.sites.add(k)
                if (b, t[k].text) not in self.values and not any(n == t[k].text for _, n in self.values):
                    self.values.append((b, t[k].text))

    def edit(self, *changes):
        """An edit: each (start, end, new words), in order. There are many more edits than mutants, so no text is made yet."""
        return tuple(sorted(changes))

    def edited(self, changes):
        """The text with the edit made."""
        out, at = [], 0
        for start, end, words in changes:
            out += [self.text[at:start], words]
            at = end
        return "".join(out + [self.text[at:]])

    def put(self, k, words):
        return self.edit((self.toks[k].start, self.toks[k].end, words))

    def swap(self, a, b):
        """Swaps two spans (first token, last token), a before b."""
        (a0, a1), (b0, b1) = [(self.toks[x].start, self.toks[y].end) for x, y in (a, b)]
        return self.edit((a0, a1, self.text[b0:b1]), (b0, b1, self.text[a0:a1]))

    def level_places(self):
        """Tokens that stand in a level: after `Type`, and in the braces after a name or `elim X`."""
        t, inside = self.toks, set()
        for k, token in enumerate(t):
            if token.text == "Type" and k + 1 < len(t):
                inside.update(range(k + 1, (t[k + 1].match or k + 1) + 1))
            if token.text == "{" and token.match and k and t[k - 1].name and k + 2 < len(t) and k - 1 not in self.sites:
                if t[k + 1].text != "}" and t[k + 2].text != ":":
                    inside.update(range(k + 1, token.match))
        return inside


def level(s):
    for k in sorted(s.level_places()):
        t = s.toks[k]
        if t.text.isdigit():
            yield s.put(k, str(int(t.text) + 1))
            if t.text != "0":
                yield s.put(k, str(int(t.text) - 1))
        elif t.name and s.toks[k - 1].text == "Type":
            yield s.put(k, f"({t.text} + 1)")
            yield s.put(k, "0")


def binders(s, lo, hi):
    """The places in a block where a variable is bound."""
    t, found = s.toks, []
    for k in range(lo, hi):
        if not t[k].name:
            continue
        a, z = k, k
        while a > lo and t[a - 1].name:
            a -= 1
        while z + 1 < hi and t[z + 1].name:
            z += 1
        before = t[a - 1].text if a > lo else ""
        after = t[z + 1].text if z + 1 < hi else ""
        if (before, after) in (("λ", "."), ("(", ":"), ("⟨", "⟩"), ("(", "."), ("let", ":")) or (before == ")" and after == "."):
            found.append(k)
    return found


def names(s):
    """A bound variable where another one of its declaration stood, and two binders side by side in the other order."""
    for lo, hi in s.blocks:
        bound = binders(s, lo, hi)
        places = set(bound)
        for a, b in zip(bound, bound[1:]):
            if b == a + 1 and s.toks[a].text != s.toks[b].text:
                yield s.swap((a, a), (b, b))
        first = {}
        for k in bound:
            if s.toks[k].text != "_":
                first.setdefault(s.toks[k].text, k)
        for k in range(lo, hi):
            if k in places or s.toks[k].text not in first:
                continue
            for other, at in first.items():
                if at < k and other != s.toks[k].text:
                    yield s.put(k, other)


def systems(s):
    """(bracket, [(first, last) token of each component]) of each `[φ ↦ t | …]`."""
    t = s.toks
    for k, token in enumerate(t):
        if token.text != "[" or not token.match:
            continue
        parts, at, j, arrow = [], k + 1, k + 1, False
        while j < token.match:
            if t[j].text == "↦":
                arrow = True
            if t[j].text == "|":
                parts.append((at, j - 1))
                at = j + 1
            j = t[j].match + 1 if t[j].match and t[j].match > j else j + 1
        if arrow:
            yield k, parts + [(at, token.match - 1)]


def drop_part(s, parts, k):
    a, z = parts[k]
    if len(parts) == 1:
        return s.edit((s.toks[a].start, s.toks[z].end, ""))
    if k + 1 < len(parts):
        return s.edit((s.toks[a].start, s.toks[parts[k + 1][0]].start, ""))
    return s.edit((s.toks[parts[k - 1][1]].end, s.toks[z].end, ""))


def face_dropped(s):
    for _, parts in systems(s):
        for k in range(len(parts)):
            yield drop_part(s, parts, k)


def face_added(s):
    for k, parts in systems(s):
        end = s.toks[parts[-1][1]].end
        for a, z in parts:
            words = s.text[s.toks[a].start : s.toks[z].end]
            face, arrow, body = words.partition("↦")
            for turned in (face.replace("0", "\0").replace("1", "0").replace("\0", "1"), "⊤ "):
                if turned != face:
                    yield s.edit((end, end, f" | {turned}{arrow}{body}"))


def endpoint(s):
    inside = s.level_places()
    for k, t in enumerate(s.toks):
        if t.text in ("0", "1") and k not in inside and s.toks[k - 1].text not in ("{", ";"):
            yield s.put(k, "1" if t.text == "0" else "0")


def argument(s):
    """Two arguments of one application, side by side, in the other order."""
    t = s.toks

    def atom(k):
        """The last token of the atom at k, or None."""
        if t[k].match and t[k].match > k and t[k].text != "⟨":
            z = t[k].match
        elif t[k].name or t[k].text in ("0", "1", "*", "⊤", "⊥"):
            z = k
            if k + 2 < len(t) and t[k + 1].text == "{" and t[k + 1].match and t[k + 1].start == t[k].end:
                z = t[k + 1].match
        else:
            return None
        while z + 1 < len(t) and (t[z + 1].kind == "proj" or t[z + 1].text.startswith('."')):
            z += 1
        return z

    block_starts = {lo for lo, _ in s.blocks}
    k = 0
    while k < len(t):
        z = atom(k)
        if z is None:
            k += 1
            continue
        run, at = [(k, z)], z + 1
        while at < len(t) and at not in block_starts and (e := atom(at)) is not None:
            run.append((at, e))
            at = e + 1
        after = t[at].text if at < len(t) else ""
        if after not in (":", ".") and t[k - 1].text not in ("λ", "⟨"):
            for a, b in zip(run[1:], run[2:]):
                if s.text[t[a[0]].start : t[a[1]].end] != s.text[t[b[0]].start : t[b[1]].end]:
                    yield s.swap(a, b)
        k += 1


def field(s):
    """A record type or a record literal without one of its fields."""
    t = s.toks
    inside = s.level_places()
    for k, token in enumerate(t):
        if token.text != "{" or not token.match or token.match == k + 1 or k + 1 in inside or k + 2 >= len(t):
            continue
        if t[k + 2].text not in (":", "="):
            continue
        parts, at, j = [], k + 1, k + 1
        while j < token.match:
            if t[j].text == ";":
                parts.append((at, j - 1))
                at = j + 1
            j = t[j].match + 1 if t[j].match and t[j].match > j else j + 1
        parts.append((at, token.match - 1))
        for p in range(len(parts)):
            yield drop_part(s, parts, p)


def constructor(s):
    for k, t in enumerate(s.toks):
        if k in s.sites or t.text not in s.constructors:
            continue
        for other in s.constructors[t.text]:
            if other != t.text:
                yield s.put(k, other)


def let_dropped(s):
    t = s.toks
    for k, token in enumerate(t):
        if token.text != "let":
            continue
        depth, j = 1, k + 1
        while j < len(t) and depth:
            depth += {"let": 1, "in": -1}.get(t[j].text, 0)
            j = t[j].match + 1 if t[j].match and t[j].match > j else j + 1
        if not depth and j < len(t):
            yield s.edit((token.start, t[j].start, ""))


def another_type(s):
    yield from another(s, s.types)


def another_item(s):
    yield from another(s, s.values)


def another(s, items):
    known = {name for _, name in items}
    for b, (lo, hi) in enumerate(s.blocks):
        for k in range(lo, hi):
            if k in s.sites or s.toks[k].text not in known:
                continue
            for at, other in items:
                if at < b and other != s.toks[k].text:
                    yield s.put(k, other)


KINDS = {
    "level": level,
    "names": names,
    "face-dropped": face_dropped,
    "face-added": face_added,
    "endpoint": endpoint,
    "argument": argument,
    "field": field,
    "constructor": constructor,
    "let-dropped": let_dropped,
    "another-type": another_type,
    "another-item": another_item,
}


def mutants_of(path):
    """(kind, number, text) of each mutant of one fixture."""
    text = path.read_text(encoding="utf-8")
    if "{-" in text:
        return []
    source, seen, out = Source(text), {text}, []
    most = PER_KIND_OWN if path.is_relative_to(f.OWN) else PER_KIND
    for kind, make in KINDS.items():
        # (a dict keeps the order in which they are found: a set's order changes from run to run)
        every = list(dict.fromkeys(make(source)))
        random.Random(f"{SEED}:{f.name_of(path)}:{kind}").shuffle(every)
        number = 0
        for changes in every:
            mutant = source.edited(changes)
            if mutant not in seen:
                seen.add(mutant)
                out.append((kind, number, mutant))
                number += 1
                if number == most:
                    break
    return out


def has_a_reference(text):
    return f.HEADER.match(text.split("\n", 1)[0]) and f.natives_of(text) != "own" and not f.PRINTS.search(text)


def mutated_files():
    return [p for p in f.fixture_files() if "reject" not in p.parts and has_a_reference(p.read_text(encoding="utf-8"))]


def path_of(name, kind, number):
    return MUTANTS / f"{Path(name).name[: -len('.core.antt')]}.{kind}.{number}.core.antt"


def write(path):
    """Writes one fixture's mutants, and says which there are."""
    rows = []
    for kind, number, text in mutants_of(path):
        name = f.name_of(path)
        data = text.encode()
        path_of(name, kind, number).write_bytes(data)
        rows.append({"file": name, "kind": kind, "number": str(number), "sha256": f.sha256(data)[:16]})
    return rows


def written():
    """The mutants, made again; each fixture's names are its own, so no two share a file."""
    MUTANTS.mkdir(parents=True, exist_ok=True)
    rows = [row for rows in f.in_parallel(write, mutated_files()) for row in rows]
    assert len({path_of(r["file"], r["kind"], r["number"]) for r in rows}) == len(rows), "two mutants share a file"
    return rows


def ask(row):
    path = path_of(row["file"], row["kind"], row["number"])
    three, _, _ = f.verdicts(path, path.read_text(encoding="utf-8"))
    return {**row, **dict(zip(("antt", "new", "proved"), three))}


def key(row):
    return row["file"], row["kind"], row["number"], row["sha256"]


def text_key(row):
    """The verdicts are of the text, whichever edit made it."""
    return row["file"], row["sha256"]


def make():
    known = {text_key(r): r for r in f.read_table(TABLE)} if TABLE.exists() else {}
    rows = written()
    fresh = [r for r in rows if text_key(r) not in known]
    known.update((text_key(r), r) for r in f.in_parallel(ask, fresh))
    f.write_table(TABLE, NAMES, [{**known[text_key(r)], **r} for r in rows])
    print(f"{len(fresh)} mutants run, {len(rows)} in {TABLE.name}")


def summary():
    rows = f.read_table(TABLE)
    count = collections.Counter((r["kind"], f.yes(r["new"])) for r in rows)
    parse = sum(r["antt"] == "reject Parse" for r in rows)
    print(f"{len(rows)} mutants, seed {SEED}: {sum(f.yes(r['new']) for r in rows)} yes, {sum(not f.yes(r['new']) for r in rows)} no (by the main kernel; {parse} of the no are Parse)")
    for kind in KINDS:
        print(f"  {kind:13} yes {count[kind, True]:5}  no {count[kind, False]:5}")
    apart = [r for r in rows if f.disagree([r["antt"], r["new"], r["proved"]])]
    odd = [r for r in rows if any(r[k].startswith(("fault", "limit")) for k in ("antt", "new", "proved"))]
    print(f"the three disagree on {len(apart)}")
    for r in apart + odd:
        print(f"  {r['file']} {r['kind']} {r['number']}: antt {r['antt']}; new {r['new']}; proved {r['proved']}")
    return 1 if apart else 0


if __name__ == "__main__":
    sys.exit(summary() if "--summary" in sys.argv[1:] else make())
