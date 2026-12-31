# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Which open issues or pull requests look like this one? Plain functions: no network, no model, nothing to train.

Two texts are alike when they share words that are rare among the texts that are open now (TF-IDF and the
cosine). Lines that many of them have, such as the headings of a template, don't count. The limits in
config.json come from our own history: `Bot.look_alikes` says what they would have done there.
"""
import math
import re
from collections import Counter

import rules

MAX_BODY = 6000
MAX_WORDS = 1500
STOP = frozenset("""a an and any are as at be been but by can do does each for from had has have how i if in into is it its
no not of on one only or our so than that the their them then there these they this to was we what when where which who will
with you your""".split())


def words(text):
    text = re.sub(r"https?://\S+", " ", text)
    return [w for w in re.findall(r"[a-z][a-z0-9_]+", text.lower()) if w not in STOP]


def lines(item):
    body = rules.strip_html_comments((item.get("body") or "")[:MAX_BODY])
    return [" ".join(x.lower().split()) for x in body.splitlines()]


def vectors(items):
    """{number: {word: weight}} of length one. The title counts three times."""
    seen = Counter(x for i in items for x in set(lines(i)) if x)
    often = {x for x, k in seen.items() if k >= max(4, len(items) / 10)}
    counts = {i["number"]: Counter((words(i["title"]) * 3 + words("\n".join(x for x in lines(i) if x not in often)))[:MAX_WORDS]) for i in items}
    found_in = Counter(w for c in counts.values() for w in c)
    out = {}
    for n, c in counts.items():
        v = {w: (1 + math.log(k)) * math.log((len(items) + 1) / (found_in[w] + 0.5)) for w, k in c.items()}
        size = math.sqrt(sum(x * x for x in v.values())) or 1.0
        out[n] = {w: x / size for w, x in v.items()}
    return out


def likeness(a, b):
    """0 for nothing in common, 1 for the same words."""
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(w, 0.0) for w, x in a.items())


def names(item, number):
    """Whether the text of `item` names that number: then its author knows of it."""
    return re.search(rf"(?<!\d)(?:#|/issues/|/pull/){number}(?!\d)", (item["title"] or "") + "\n" + (item.get("body") or "")) is not None


def closest(item, others, vecs, least):
    """[(likeness, other)] of the others that are at least that much alike and that neither text names, best first."""
    mine = vecs[item["number"]]
    found = [(likeness(mine, vecs[o["number"]]), o) for o in others if not names(item, o["number"]) and not names(o, item["number"])]
    return sorted(((s, o) for s, o in found if s >= least), key=lambda x: (-x[0], x[1]["number"]))


def share_of_files(mine, theirs, common=()):
    """The part of the smaller file list that both have, without files that many pull requests touch."""
    a, b = set(mine) - set(common), set(theirs) - set(common)
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0
