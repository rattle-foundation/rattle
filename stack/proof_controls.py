#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Plants bugs in proved Rattle code, one at a time, and asks whether the proof notices.

A proof shows that the code keeps its contract. If the contract says too little, wrong code keeps it
too. `stack/controls.py` plants a bug and asks for a failing test; this plants one and proves the crate again.

    stack/proof_controls.py --package DIR stack/crypto/aead              # every change it can plant there
    stack/proof_controls.py --package DIR stack/crypto/aead --list       # only say what it would plant
    stack/proof_controls.py --package DIR stack/crypto/poly1305 --most 40 --seed 7   # a random 40 of them
    stack/proof_controls.py --package DIR rattle/library/core --files 'src/slice/*' --most 100
    stack/proof_controls.py --package DIR stack/crypto/aead --look-again --keep allowed   # does the contract forbid them?
    stack/proof_controls.py --package DIR stack/crypto/aead --look-again --keep allowed --only 17   # change 17 of --list
    stack/proof_controls.py --package DIR --case --keep allowed FOLDER...   # the same question to planted-cheats cases
    stack/proof_controls.py --table a.jsonl b.jsonl                      # the tables of earlier runs

DIR is an unpacked Linux package of a release: its `rattle` proves, and its `prove/` holds the proved
standard library. The library's sources in this checkout have to be the package's.

Six kinds of change, in the bodies of functions and nowhere else:

    compare   a comparison turned round: `<` for `>`, `<=` for `>=`, `==` for `!=`
    index     an index, the end of a range or the limit of a comparison off by one
    branch    a branch of an `if` that never runs, or an arm of a `match` left out
    swap      two operands or two neighboring arguments swapped
    write     an assignment (also at the end of a block) or a call made for its effect left out
    panic     the whole body is `panic!()`: does the contract say that the function returns at all?

The last kind is asked of all functions of the crate at once, in one proof, since a contract is all that one function
knows of another. The hand proofs speak of steps that such a body doesn't have, so that proof has only the library's
default tactic. What it refuses is that the function may panic there. A `const fn` is left out, since a constant may need
its value.

A contract, `specs/` and `proofs/` stay as they are, and everything happens in copies. What it says of a change:

    noticed   the compiler takes the code, and the proof is refused
    survived  the proof is accepted, first over the cache of the honest proof and then from nothing, as a build
              does it. A survivor needs a look: the change makes no difference, the function promises nothing
              about it, or its contract is too weak
    stopped   the proof met a limit, or took more than ten times as long as the honest one, so nobody knows
    no build  the compiler refuses the code itself, so it says nothing about the proof

`noticed` says that this proof doesn't fit the changed code. It doesn't say that no other proof would.
So a noticed change comes with the first thing that was refused, and `by name` marks those where the proof only
missed a step that the change renamed: they say little about the contract.

`--look-again` asks what the contract says. It takes away the hand proofs that the compiler says don't fit any more, with
stale imports, and proves the crate again, so that the default tactic tries what they answered. Invariants stay, since they
are part of what is asked. A noticed change is then one of three:

    allowed    the crate is proved with the change in place, also from nothing. That is a proof: no contract of the crate
               forbids the change. `--keep` gets a patch with the change and the proofs that are left. After `git apply`,
               `--kind compare --most 0` proves the crate as it then is, and plants nothing
    forbidden  an `ensures` is false at values that AnTT's kernel has checked, in a function that takes only numbers and truth
               values, and of which `proofs/` says nothing by hand but answers. So no other hand proof can answer that goal.
               Each function that it calls must say with an equation what it gives: else that promise may be the weak one
    open       neither, or the proof met a limit. Nobody knows, so it doesn't count as caught. Most changes end here

`allowed` may be a change that makes no difference, as a survivor may, and a contract that cites a constant changes with it.
A goal that is false, but may rest on an invariant or on something else by hand, is `open`, and so is `panic`.

Taking stale names out before a refusal counts comes from apenugon's maraca. rattle-mutate, in dhruvildarji/rattle-audit, also
tries a refused body again without its hand proofs, and `proof_followup` in saromanov/rattle-coverage has the three outcomes.
"""
import argparse
import ast
import concurrent.futures
import difflib
import fnmatch
import glob
import hashlib
import json
import os
import queue
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOP = Path(__file__).resolve().parent.parent
KINDS = ("compare", "index", "branch", "swap", "write", "panic")
VERDICTS = ("noticed", "survived", "stopped", "no build")
TUNING = "glibc.malloc.top_pad=67108864:glibc.malloc.hugetlb=1:glibc.malloc.tcache_count=1000"
STALE = "the crate's own contracts are out of date"
LIMIT_STATUS = 3  # the compiler met one of its limits, which says nothing against the code

# --- reading Rattle's source

# The braces after one of these words hold AnTT, which isn't read as Rust.
CLAUSES = {"requires", "ensures", "always", "canceled", "panics_only_if", "total_if", "spec", "ghost"}
TOKEN = re.compile(
    r"""(?P<space>\s+|//[^\n]*)
    |(?P<string>(?:b|c|br|cr|r)?"(?:\\.|[^"\\])*")
    |(?P<char>b?'(?:\\(?:x[0-9a-fA-F]{2}|u\{[^}]*\}|.)|[^'\\\n])')
    |(?P<life>'[A-Za-z_]\w*)
    |(?P<number>\d(?:[\w]|\.(?=\d))*)
    |(?P<word>(?:\$|r\#)?[A-Za-z_]\w*)
    |(?P<sign><<=|>>=|\.\.\.|\.\.=|::|->|=>|==|!=|<=|>=|&&|\|\||\+=|-=|\*=|/=|%=|\^=|&=|\|=|<<|>>|\.\.|[^\w\s])""",
    re.VERBOSE | re.DOTALL)
OPEN, CLOSE = {"(": ")", "[": "]", "{": "}"}, {")", "]", "}"}


class Unreadable(Exception):
    """A file that the reader here can't follow. It is never a reason to skip a file in silence."""


class Item:
    """A token, or a group in brackets with its items. `antt` marks a group whose text is AnTT."""
    __slots__ = ("kind", "text", "start", "end", "items", "before")

    def __init__(self, kind, text, start, end, items=None, before=False):
        self.kind, self.text, self.start, self.end = kind, text, start, end
        self.items, self.before = items, before  # before: whether a space or a comment stands before it

    def is_(self, *texts):
        return self.items is None and self.text in texts

    def group(self, opening):
        return self.kind == "group" and self.text == opening


def comment_end(text, at):
    depth, i = 0, at
    while i < len(text):
        if text.startswith("/*", i):
            depth, i = depth + 1, i + 2
        elif text.startswith("*/", i):
            depth, i = depth - 1, i + 2
            if depth == 0:
                return i
        else:
            i += 1
    raise Unreadable("a comment never ends")


def antt_end(text, at):
    """The end of the braces that open at `at`, read as AnTT, where `--` starts a comment."""
    depth, i = 0, at
    while i < len(text):
        if text.startswith("--", i) and (i == 0 or text[i - 1].isspace()):
            i = text.find("\n", i)
            if i < 0:
                break
            continue
        depth += (text[i] == "{") - (text[i] == "}")
        i += 1
        if depth == 0:
            return i
    raise Unreadable("the braces of a clause never close")


def opens_antt(items):
    """Whether a `{` after these items starts AnTT: a clause with its name, a ghost field or `prove!`."""
    back = items[-3:]
    if back and back[-1].is_("!") and len(back) > 1 and back[-2].is_("prove"):
        return True
    if len(back) > 1 and back[-1].is_("=") and back[-2].kind == "antt":  # a ghost member's type, then its default
        return True
    while back and (back[-1].is_("*", ":", "=") or back[-1].kind == "word" and back[-1].text not in CLAUSES):
        if back[-1].kind == "word" and len(back) == 1:
            return False
        back.pop()
    return bool(back) and back[-1].kind == "word" and back[-1].text in CLAUSES


class _MacroTokens(list):
    """These braces can hold a macro's own syntax, not a Rust block."""
    __slots__ = ()


def read(text):
    """The items of a file."""
    stack, items, i, space = [], [], 0, False
    while i < len(text):
        if text.startswith("/*", i):
            i, space = comment_end(text, i), True
            continue
        raw = re.compile(r'(?:b|c)?r(#+)"').match(text, i)
        if raw:
            end = text.find('"' + raw.group(1), raw.end())
            if end < 0:
                raise Unreadable("a raw string never ends")
            end += 1 + len(raw.group(1))
            items.append(Item("string", text[i:end], i, end, before=space))
            i, space = end, False
            continue
        m = TOKEN.match(text, i)
        if not m:
            raise Unreadable("line %d can't be read" % (text.count("\n", 0, i) + 1))
        kind, word = m.lastgroup, m.group()
        if kind == "space":
            i, space = m.end(), True
            continue
        if kind == "sign" and word == "{" and opens_antt(items):
            end = antt_end(text, i)
            items.append(Item("antt", text[i:end], i, end, before=space))
            i, space = end, False
            continue
        if kind == "sign" and word in OPEN:
            stack.append((items, word, i, space))
            # `if !{ ... }` negates an expression. `check!{ ... }` and `r#if!{ ... }` take tokens.
            invocation = (len(items) >= 2 and items[-1].is_("!") and items[-2].kind == "word"
                          and items[-2].text not in STOPS)
            rules = len(items) >= 3 and items[-3].is_("macro_rules") and items[-2].is_("!")
            items = _MacroTokens() if invocation or rules or isinstance(items, _MacroTokens) else []
        elif kind == "sign" and word in CLOSE:
            if not stack or OPEN[stack[-1][1]] != word:
                raise Unreadable("line %d closes a bracket that isn't open" % (text.count("\n", 0, i) + 1))
            inner = items
            items, opening, start, before = stack.pop()
            items.append(Item("group", opening, start, m.end(), inner, before))
        else:
            items.append(Item(kind, word, i, m.end(), before=space))
        i, space = m.end(), False
    if stack:
        raise Unreadable("a bracket never closes")
    return items


class Function:
    """A function with a body: its name with the type or the trait around it, and what it promises."""

    def __init__(self, name, promise, body, at, is_const):
        self.name, self.promise, self.body, self.at, self.is_const = name, promise, body, at, is_const


def functions(items, around="", in_trait=False, found=None):
    """Every function with a body. Tests and what only exists for tests are left out."""
    found = [] if found is None else found
    i, start = 0, 0
    while i < len(items):
        it = items[i]
        if it.is_(";") or it.group("{"):
            start = i + 1
        if it.is_("#") and i + 1 < len(items):
            j = i + 1 + items[i + 1].is_("!")
            words = [x.text for x in items[j].items or []] if j < len(items) else []
            inner = items[j].items if j < len(items) and items[j].items else []
            only_tests = words[:1] == ["test"] or (
                words[:1] == ["cfg"] and len(inner) > 1 and inner[1].items and [x.text for x in inner[1].items] == ["test"])
            if only_tests and j == i + 1:  # leave out the item that follows
                while j < len(items) and not (items[j].is_(";") or items[j].group("{")):
                    j += 1
                i = start = j + 1
                continue
            i = j + 1
            continue
        if it.is_("impl", "trait") and (i == start or items[i - 1].is_("pub", "unsafe", "auto", "const")
                                        or items[i - 1].group("[") or items[i - 1].group("(")):
            j = i + 1
            while j < len(items) and not (items[j].group("{") or items[j].is_(";")):
                j += 1
            if j < len(items) and items[j].group("{"):
                head = [x for x in items[i + 1:j]]
                stop = next((k for k, x in enumerate(head) if x.is_("where")), len(head))
                name = "".join((" " if x.before or x.is_("for") else "") + (x.text if x.items is None else "")
                               for x in head[:stop])
                name = re.sub(r"^<[^ ]*(?: [^ ]*)*?> (?=\S)", "", name.strip()) if name.startswith("<") else name.strip()
                is_impl_of = it.text == "impl" and any(x.is_("for") for x in head[:stop])
                functions(items[j].items, name, "trait" if is_impl_of else None, found)
            i = start = j + 1
            continue
        if it.is_("fn") and i + 1 < len(items) and items[i + 1].kind == "word":
            name, j, clauses = items[i + 1].text, i + 2, []
            while j < len(items) and not (items[j].is_(";") or items[j].group("{")):
                if items[j].kind == "antt":
                    k = j - 1
                    while k > i and items[k].text not in CLAUSES:
                        k -= 1
                    clauses.append(items[k].text)
                j += 1
            if j < len(items) and items[j].group("{"):
                promise = "own" if "ensures" in clauses or "spec" in clauses else "trait" if in_trait else "none"
                found.append(Function((around + "::" if around else "") + name, promise, items[j], it.start,
                                      any(x.is_("const") for x in items[start:i])))
            i = start = j + 1
            continue
        if it.group("{") or it.group("(") and i > 1 and items[i - 2].is_("!"):  # a module, or a macro's rules
            functions(it.items, around, in_trait, found)
        i += 1
    return found


# --- the changes

BINARY = {"*": 11, "/": 11, "%": 11, "+": 10, "-": 10, "<<": 9, ">>": 9, "&": 8, "^": 7, "|": 6,
          "==": 5, "!=": 5, "<": 5, ">": 5, "<=": 5, ">=": 5, "&&": 4, "||": 3, "..": 2, "..=": 2}
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "^=", "&=", "|=", "<<=", ">>="}
TURNED = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "!=", "!=": "=="}
NEXT = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
STOPS = {",", ";", "=>", "return", "if", "while", "in", "match", "else", "break", "let", "for", "loop", "unsafe",
         "move", "?"} | ASSIGN
PANIC = "{ panic!() }"
BLOCKS = {"if", "match", "while", "for", "loop", "unsafe"}


class Change:
    def __init__(self, kind, function, start, end, new, what):
        self.kind, self.function, self.start, self.end, self.new, self.what = kind, function, start, end, new, what


def ends_operand(item):
    return item.items is not None or item.kind in ("number", "string", "char") or item.is_("?") or (
        item.kind == "word" and item.text not in STOPS and item.text not in ("mut", "ref", "as", "dyn"))


def is_binary(items, i):
    """Whether item `i` joins two operands. rustfmt puts a space on both sides of such a sign, but not in `Vec<u8>`."""
    it = items[i]
    return (it.kind == "sign" and it.text in BINARY and 0 < i < len(items) - 1 and ends_operand(items[i - 1])
            and (it.before and items[i + 1].before or it.text in ("..", "..=")))


def operand(items, i, step):
    """The items of the operand of the sign at `i`, on the left (step -1) or on the right (1), or None."""
    level, j = BINARY[items[i].text], i + step
    while 0 <= j < len(items):
        it = items[j]
        if it.items is None and it.text in STOPS and it.text != "?":
            break
        if it.group("{") or it.kind == "antt":
            if step < 0 or j == i + 1:
                return None
            break
        if is_binary(items, j) and (BINARY[it.text] < level or step > 0 and BINARY[it.text] <= level):
            break
        if it.is_("..", "..="):
            break
        if it.is_("|") or it.kind == "life" or it.is_("#"):
            return None
        j += step
    found = items[j + 1:i] if step < 0 else items[i + 1:j]
    return found or None


def split(items, sign):
    parts, part = [], []
    for it in items:
        if it.is_(sign):
            parts.append(part)
            part = []
        else:
            part.append(it)
    return parts + ([part] if part else [])


def _tail_assignment(part):
    """A simple place followed by an assignment, not a binding, a match arm or a call returning a value."""
    i = 1 if part[0].is_("*") else 0
    if i >= len(part) or part[i].kind != "word" or part[i].text in STOPS:
        return False
    i += 1
    while i + 1 < len(part):
        if part[i].group("["):
            i += 1
        elif part[i].is_(".") and part[i + 1].kind in ("word", "number"):
            i += 2
        else:
            return part[i].text in ASSIGN and not any(
                part[k].is_(",", "=>") or part[k].text in ASSIGN for k in range(i + 1, len(part)))
    return False


class Planter:
    """Finds what can be changed in one file."""

    def __init__(self, text):
        self.text, self.changes, self.seen = text, [], set()

    def of(self, items):
        return self.text[items[0].start:items[-1].end]

    def add(self, kind, start, end, new, what):
        if (start, end, new) not in self.seen and self.text[start:end] != new:
            self.seen.add((start, end, new))
            self.changes.append(Change(kind, self.function, start, end, new, what))

    def all(self):
        for f in functions(read(self.text)):
            self.function = f
            self.block(f.body)
            if not f.is_const:
                self.add("panic", f.body.start, f.body.end, PANIC, "the whole body")
        self.changes.sort(key=lambda c: (c.start, c.end, c.new))
        return self.changes

    def more(self, items, by):
        """`E + 1` or `E - 1`, in brackets if `E` needs them."""
        text = self.of(items)
        if len(items) == 1 and items[0].kind == "number" and text.isdigit() and int(text) + by >= 0:
            return str(int(text) + by)
        if any(is_binary(items, i) and BINARY[x.text] < 10 for i, x in enumerate(items)) or items[0].is_("|"):
            text = "(%s)" % text
        return "%s %s 1" % (text, "+" if by > 0 else "-")

    def range(self, items):
        """Both ends of the range in these items."""
        at = next((i for i, x in enumerate(items) if x.is_("..", "..=")), None)
        if at is None:
            return False
        low, high = items[:at], items[at + 1:]
        if low:
            self.add("index", low[0].start, low[-1].end, self.more(low, 1), "the range starts one later")
        if high:
            self.add("index", high[0].start, high[-1].end, self.more(high, -1), "the range ends one earlier")
        return True

    def statements(self, group):
        """Each statement with its last token. Without a `;`, leave a block's value alone unless it is an assignment."""
        part, i, items = [], 0, group.items
        while i < len(items):
            it = items[i]
            if it.is_(";"):
                if part:
                    yield part, it
                part = []
            else:
                part.append(it)
                first = part[2] if part[0].kind == "life" and len(part) > 2 else part[0]
                after = items[i + 1] if i + 1 < len(items) else None
                if it.group("{") and (first.is_(*BLOCKS) or len(part) == 1) and not (
                        after is not None and after.is_("else", ".", "?")):
                    part = []
            i += 1
        if part and not isinstance(items, _MacroTokens) and _tail_assignment(part):
            yield part, part[-1]

    def block(self, group):
        self.expressions(group.items)
        for part, end in self.statements(group) if group.text == "{" else ():
            if part[0].is_("let", "const", "static", "use", "return", "break", "continue", "type", "fn", "#", "struct"):
                continue
            signs = [x for x in part if x.is_(*ASSIGN)]
            calls = part[-1].group("(") and len(part) > 1 and not part[-2].is_("!")
            asks = part[-1].is_("?") and len(part) > 2 and part[-2].group("(")
            if signs or calls or asks:
                self.add("write", part[0].start, end.end, "", "left out" if signs else "the call left out")

    def expressions(self, items):
        for i, it in enumerate(items):
            if it.kind == "group":
                self.block(it)
                before = items[i - 1] if i else None
                touches = before is not None and not it.before and ends_operand(before)
                if it.text == "[" and touches and it.items and not before.is_("vec"):
                    if not self.range(it.items) and not any(x.is_(";", ",") for x in it.items):
                        self.add("index", it.items[0].start, it.items[-1].end, self.more(it.items, 1), "the index is one more")
                if it.text == "(" and touches and it.items:
                    self.arguments(it)
                if it.text == "{":
                    self.arms(items, i)
            elif is_binary(items, i):
                self.binary(items, i)
            elif it.is_("for") and i + 2 < len(items):
                self.loop(items, i)
            elif it.is_("if"):
                self.branch(items, i)

    def loop(self, items, i):
        j = next((k for k in range(i, len(items)) if items[k].is_("in")), None)
        end = next((k for k in range(j or i, len(items)) if items[k].group("{")), None)
        if j is None or end is None or end <= j + 1:
            return
        over = items[j + 1:end]
        if over[0].group("(") and any(x.is_("..", "..=") for x in over[0].items):
            over = over[0].items
        self.range(over)

    def binary(self, items, i):
        it = items[i]
        if it.text in TURNED:
            self.add("compare", it.start, it.end, TURNED[it.text], "turned round")
        if it.text in NEXT:
            self.add("index", it.start, it.end, NEXT[it.text], "the limit is off by one")
        if it.text in ("-", "/", "%", "<<", ">>"):
            left, right = operand(items, i, -1), operand(items, i, 1)
            if left and right:
                a, b = ("(%s)" % self.of(x) if len(x) > 1 and any(y.before for y in x[1:]) else self.of(x)
                        for x in (left, right))
                self.add("swap", left[0].start, right[-1].end, "%s %s %s" % (b, it.text, a), "the operands swapped")

    def arguments(self, group):
        parts = split(group.items, ",")
        if any(not p or p[0].is_("|", "||", "move") for p in parts):
            return
        for a, b in zip(parts, parts[1:]):
            between = self.text[a[-1].end:b[0].start]
            self.add("swap", a[0].start, b[-1].end, self.of(b) + between + self.of(a), "the arguments swapped")

    def branch(self, items, i):
        """The `if` at `i`, whose chain of `else` may go on."""
        body = next((k for k in range(i + 1, len(items)) if items[k].group("{")), None)
        if body is None or body == i + 1:
            return  # a guard of an arm
        condition = items[i + 1:body]
        if any(x.is_("=>", ",") for x in condition):
            return
        other = items[body + 1] if body + 1 < len(items) and items[body + 1].is_("else") else None
        if any(x.is_("let") for x in condition):
            if other is None:
                self.add("branch", items[i].start, items[body].end, "", "the branch left out")
            elif items[body + 2].group("{"):
                self.add("branch", items[i].start, items[body + 2].end, self.text[items[body + 2].start:items[body + 2].end],
                         "only the else is left")
            return
        start, end, text = condition[0].start, condition[-1].end, self.of(condition)
        self.add("branch", start, end, "false && (%s)" % text, "the branch never runs")
        if other is not None:
            self.add("branch", start, end, "true || (%s)" % text, "the else never runs")

    def arms(self, items, i):
        """The arms of a `match` that also has an arm for the rest: each can go."""
        k = i - 1
        while k >= 0 and not items[k].is_("match", ";", "=>", ","):
            k -= 1
        if k < 0 or not items[k].is_("match") or any(x.group("{") for x in items[k:i]):
            return
        inner, arms, start, j = items[i].items, [], 0, 0
        while j < len(inner):
            if inner[j].is_("=>"):
                last = j + 1
                if last < len(inner) and inner[last].group("{"):
                    after = last + 1
                    if after < len(inner) and inner[after].is_(","):
                        last = after
                else:
                    while last < len(inner) and not inner[last].is_(","):
                        last += 1
                last = min(last, len(inner) - 1)
                arms.append(inner[start:last + 1])
                j = start = last + 1
            else:
                j += 1
        rest = [a for a in arms if a[0].is_("_") and a[1].is_("=>")]
        for arm in arms if rest else ():
            if arm is not rest[0]:
                self.add("branch", arm[0].start, arm[-1].end, "", "the arm left out")


def with_change(text, change):
    return text[:change.start] + change.new + text[change.end:]


# --- a crate and its dependencies, as its BUILD.bazel names them

KNOWN = {"name", "srcs", "root", "deps", "const_eval", "large", "needs_type_depth", "sliced", "unproved", "uses_core",
         "threads", "visibility", "proof_megabytes", "tests"}


class Crate:
    """A `rattle_library` with a folder of its own."""

    def __init__(self, folder):
        self.folder = folder
        build = folder / "BUILD.bazel"
        rules = []
        for node in ast.parse(build.read_text(encoding="utf-8")).body:
            call = getattr(node, "value", None)
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "rattle_library":
                rules.append({k.arg: k.value for k in call.keywords})
        if len(rules) != 1:
            sys.exit("%s has %d rules of the kind rattle_library, and this takes one" % (build, len(rules)))
        rule = rules[0]
        unknown = set(rule) - KNOWN
        if unknown:
            sys.exit("%s: this script doesn't know %s, so it would prove something else than the build does"
                     % (build, ", ".join(sorted(unknown))))

        def value(name, default):
            return ast.literal_eval(rule[name]) if name in rule else default
        self.name, self.deps = value("name", None), value("deps", [])
        self.depth, self.sliced, self.unproved = value("needs_type_depth", -1), value("sliced", False), value("unproved", [])
        self.root = folder / value("root", "src/lib.rt")
        self.in_library = folder.parent == TOP / "rattle" / "library"

    def files(self, *folders):
        found = [p for f in folders for p in (self.folder / f).rglob("*.antt")]
        return sorted(found, key=lambda p: p.relative_to(self.folder).as_posix())

    def module(self):
        """The folder of the MODULE.bazel above it."""
        at = self.folder
        while not (at / "MODULE.bazel").exists():
            at = at.parent
        return at

    def below(self):
        """The folders of the crates that it needs outside the library, and whether it needs `std`."""
        own, library = [], []
        for dep in self.deps:
            if dep.startswith("@rattle//library/"):
                library.append(dep.rpartition("/")[2])
            elif dep.startswith("//library/"):
                library.append(dep[len("//library/"):])
            elif dep.startswith("//"):
                own.append(self.module() / dep[2:].partition(":")[0])
            else:
                sys.exit("%s: this script can't follow the dependency %s" % (self.folder, dep))
        return own, library


class Kit:
    """The compiler of a package, and the proved library in its `prove/`."""

    def __init__(self, package):
        self.rattle, self.prove = package / "rattle", package / "prove"
        if not (self.prove / "KIT.json").is_file():
            sys.exit("%s has no prove/KIT.json: it takes an unpacked Linux package of a release" % package)
        told = json.loads((self.prove / "KIT.json").read_text(encoding="utf-8"))
        self.sha = hashlib.sha256(self.rattle.read_bytes()).hexdigest()
        if told["compiler_sha256"] != self.sha:
            sys.exit("the kit in %s is for another compiler" % self.prove)
        self.library = list(told["library"])
        recipe = json.loads((self.prove / "recipe.json").read_text(encoding="utf-8"))
        self.deps, self.logic = {}, []
        for step in recipe:
            args = step["args"]
            if step["mnemonic"] == "RattleInterface" and step["label"].startswith("//library/") \
                    and not step["label"].endswith(".tests"):
                self.deps[step["label"].rpartition(":")[2]] = [Path(args[i + 1]).stem for i, a in enumerate(args)
                                                                if a == "--interface"]
            if step["mnemonic"] == "RattleLogic" and step["label"] == "//bazel:checked_logic":
                for i, a in enumerate(args):
                    if a == "--logic":
                        name, _, folder = args[i + 1].partition("=")
                        self.logic += ["--logic", "%s=%s" % (name, self.prove / "source" / folder)]

    def of(self, crate, extension):
        return self.prove / "prebuilt" / "library" / crate / ("%s.%s" % (crate, extension))

    def below(self, crate):
        found = []
        for dep in self.deps[crate]:
            found += [c for c in self.below(dep) if c not in found]
        return found + [crate]

    def check_library(self):
        """The library of this checkout has to be the one that the kit proved."""
        for crate in self.library:
            theirs, ours = self.prove / "source" / "library" / crate, TOP / "rattle" / "library" / crate
            for path in theirs.rglob("*"):
                if path.suffix in (".rt", ".antt"):
                    mine = ours / path.relative_to(theirs)
                    if not mine.is_file() or mine.read_bytes() != path.read_bytes():
                        sys.exit("%s isn't the file that the kit in %s was made from" % (mine, self.prove))


class Step:
    def __init__(self, status, text, seconds):
        self.status, self.text, self.seconds = status, text, seconds


class Prover:
    """Runs the compiler's steps for one crate, in the order and with the options of rattle/bazel/proofs.bzl."""

    def __init__(self, kit, crate, work, jobs, each):
        self.kit, self.crate, self.work, self.threads, self.each = kit, crate, work, jobs * each, each
        self.below, library = [], []
        self.order(crate, self.below, library)
        self.library = [] if crate.in_library else ["core"] if "core" not in library else []
        for name in library:
            self.library += [c for c in kit.below(name) if c not in self.library]
        if crate.in_library:
            self.library = [c for d in kit.deps[crate.name] for c in kit.below(d)]
            self.library = list(dict.fromkeys(self.library))
        self.base = work / "honest"

    def order(self, crate, found, library):
        own, names = crate.below()
        library += [n for n in names if n not in library]
        for folder in own:
            dep = Crate(folder)
            if dep.name not in [c.name for c in found]:
                self.order(dep, found, library)
                if dep.name not in [c.name for c in found]:
                    found.append(dep)

    def run(self, argv, limit=None):
        """Runs a step in a process group of its own, so that nothing of it is left after the limit."""
        start = time.monotonic()
        process = subprocess.Popen([str(self.kit.rattle)] + [str(a) for a in argv], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, env={"GLIBC_TUNABLES": TUNING}, start_new_session=True,
                                   text=True, errors="replace")
        try:
            text, _ = process.communicate(timeout=limit)
            status = process.returncode
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            text, _ = process.communicate()
            status = "timeout"
        except BaseException:
            os.killpg(process.pid, signal.SIGKILL)
            raise
        return Step(status, text, time.monotonic() - start)

    def out(self, crate, extension, base=None):
        return (base or self.base) / ("%s.%s" % (crate.name, extension))

    def named(self, crate):
        words = ["--crate-name", crate.name]
        return words + (["--library-crates", crate.name] if crate.in_library else [])

    def interfaces(self, crate, codegen=True):
        own, library = crate.below()
        if crate.in_library:
            files = [(self.kit.of(d, "rti"), self.kit.of(d, "rtc")) for d in self.kit.deps[crate.name]]
        else:
            files = [(self.kit.of(d, "rti"), self.kit.of(d, "rtc")) for d in dict.fromkeys(["core"] + library)]
            files += [(self.out(Crate(f), "rti"), self.out(Crate(f), "rtc")) for f in own]
        return [w for a, _ in files for w in ("--interface", a)] + \
            [w for _, b in files if codegen for w in ("--codegen-interface", b)]

    def logic(self, crate, threads, depth=True):
        words = ["--threads", threads, "--logic-hashes", self.kit.prove / "logic.hashes"] + self.kit.logic
        words += ["--checked-logic", self.kit.prove / "prebuilt" / "checked_logic"]
        # As in the build: a crate's own depth is for its contracts and its theorem, not for the check of its types.
        return words + (["--max-type-depth", crate.depth] if depth and crate.depth >= 0 else [])

    def library_of(self, crate):
        if crate.in_library:
            return list(dict.fromkeys(c for d in self.kit.deps[crate.name] for c in self.kit.below(d)))
        names = ["core"]
        for name in crate.below()[1]:
            names += [c for c in self.kit.below(name) if c not in names]
        return names

    def contracts_below(self, crate):
        files = [self.kit.of(c, "contracts") for c in self.library_of(crate)]
        files += [self.out(Crate(f), "contracts") for f in crate.below()[0]]
        return [w for f in files for w in ("--contracts", f)]

    def specs(self, crate, option):
        words = []
        for p in crate.files("specs", "lemmas"):
            rel = p.relative_to(crate.folder).as_posix()
            words += [option, "%s=%s" % (rel[6:] if rel.startswith("specs/") else "Lemmas/" + rel[7:], p)]
        for p in crate.files("proofs"):
            rel = p.relative_to(crate.folder).as_posix()
            if rel == "proofs/Impls.antt" or rel.startswith("proofs/Impls/"):
                words += [option, "../%s=%s" % (rel, p)]
        return words

    def interface(self, crate, root, base=None):
        return self.run(["interface"] + self.named(crate) + ["--threads", 1, "--output", self.out(crate, "rti", base)]
                        + self.interfaces(crate) + ["--codegen-output", self.out(crate, "rtc", base), root])

    def contracts(self, crate, root, threads, base=None):
        library = self.library_of(crate) + ([crate.name] if crate.in_library else [])
        return self.run(["contracts", "--crate-name", crate.name, "--library-crates", ",".join(library), "--output",
                         self.out(crate, "contracts", base)] + self.logic(crate, threads) + self.interfaces(crate)
                        + self.contracts_below(crate) + self.specs(crate, "--antt") + ["--untracked", root])

    def bodies(self, root, base):
        crate = self.crate
        return self.run(["bodies"] + self.named(crate) + ["--threads", 1, "--output", self.out(crate, "rtb", base)]
                        + self.interfaces(crate) + ["--export-output", self.out(crate, "rtg", base), root])

    def theorem(self, root, base, threads, limit=None, contracts=None, tactic=None, proofs=None):
        """`tactic` is a file that stands in for the crate's own proofs, and `proofs` a folder that does."""
        crate = self.crate
        words = [w for m in crate.unproved for w in ("--unproved-module", m)] + (["--antt", "Lib.antt=%s" % tactic] if tactic else [])
        folder = proofs or crate.folder / "proofs"
        for name in () if tactic else sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.antt")):
            words += ["--antt", "%s=%s" % (name, folder / name)]
        return self.run(["theorem"] + self.named(crate) + ["--output", self.out(crate, "theorem", base)]
                        + self.logic(crate, threads) + self.interfaces(crate) + self.contracts_below(crate)
                        + ["--contracts", contracts or self.out(crate, "contracts")] + words
                        + (["--sliced"] if crate.sliced else []) + ["--then-typing", "--untracked", root], limit)

    def prove(self, root, base, threads, limit, tactic=None, proofs=None):
        """The theorem of a changed crate. Its contracts are the honest ones, unless the change reaches them: what the
        compiler keeps beside a contract, such as the calls of a total function, depends on the body too. Then they are made
        again, as a build would. Otherwise the compiler refuses the old file, and no proof was looked at."""
        step = self.theorem(root, base, threads, limit, tactic=tactic, proofs=proofs)
        if step.status == 1 and STALE in step.text:
            again = self.contracts(self.crate, root, threads, base)
            if again.status != 0:
                return again
            took = step.seconds + again.seconds
            step = self.theorem(root, base, threads, limit, self.out(self.crate, "contracts", base), tactic, proofs)
            step.seconds += took
        return step

    def from_nothing(self, root, clean, threads, proofs=None):
        """Proves a changed crate as a build does, over no cache and with the check of its types. Returns the name of the
        step that failed and the step, or None."""
        clean.mkdir()
        contracts = self.out(self.crate, "contracts", clean)
        for what, run in (("interface", lambda: self.interface(self.crate, root, clean)),
                          ("contracts", lambda: self.contracts(self.crate, root, threads, clean)),
                          ("theorem", lambda: self.theorem(root, clean, threads, 10 * self.first, contracts, proofs=proofs)),
                          ("typing", lambda: self.typing(clean, threads))):
            step = run()
            if step.status != 0:
                return what, step
        return None

    def typing(self, base, threads):
        crate = self.crate
        files = [self.kit.of(c, "contracts") for c in self.library_of(crate)] + [self.out(c, "contracts") for c in self.below]
        return self.run(["typing"] + self.named(crate) + ["--output", self.out(crate, "typing", base)]
                        + self.logic(crate, threads, depth=False) + [w for f in files for w in ("--contracts", f)]
                        + [self.out(crate, "theorem", base)] + (["--sliced"] if crate.sliced else []))

    def must(self, step, what):
        if step.status != 0:
            sys.exit("the honest crate fails, so nothing can be planted in it: %s\n%s" % (what, step.text[-6000:]))
        return step.seconds

    def honest(self):
        """Proves the crate as it is. Its contracts and its cache serve every change."""
        self.base.mkdir(parents=True)
        threads = self.threads
        for crate in self.below + [self.crate]:
            self.must(self.interface(crate, crate.root), "interface of %s" % crate.name)
            self.must(self.contracts(crate, crate.root, threads), "contracts of %s" % crate.name)
        self.must(self.bodies(self.crate.root, self.base), "bodies")
        # With as many threads as a change's proof gets, so that the two times compare.
        first = self.must(self.theorem(self.crate.root, self.base, self.each), "theorem")
        self.must(self.typing(self.base, threads), "typing")
        self.cache = Path(str(self.out(self.crate, "theorem")) + ".cache")
        again = self.work / "again"
        self.prepare(again)
        second = self.must(self.theorem(self.crate.root, again, self.each), "theorem over its cache")
        shutil.rmtree(again)
        self.first, self.second = first, second

    def prepare(self, base):
        """A folder for one change, with a copy of the honest proof's cache."""
        base.mkdir(parents=True)
        subprocess.run(["cp", "-r", "--reflink=auto", self.cache, base / self.cache.name], check=True)

    def state(self, again):
        """A fingerprint of all that an answer rests on: this script, the package, the crate, those below it that aren't the
        package's, and whether there is a second look. `KIT.json` has the hashes of the package's files, and
        `cargo rattle prove --check-kit` compares them."""
        files = [("", Path(__file__)), ("", self.kit.prove / "KIT.json"), ("", self.kit.prove / "recipe.json")]
        for crate in self.below + [self.crate]:
            parts = {"BUILD.bazel", crate.root.relative_to(crate.folder).parts[0], "specs", "lemmas", "proofs"}
            files += sorted(("%s/%s" % (crate.name, p.relative_to(crate.folder).as_posix()), p) for p in crate.folder.rglob("*")
                            if p.is_file() and p.relative_to(crate.folder).parts[0] in parts)
        told = [again] + [(name, hashlib.sha256(path.read_bytes()).hexdigest()) for name, path in files]
        return hashlib.sha256(json.dumps(told).encode()).hexdigest()[:16]


# --- one change

# A proof cites a step by a name that is made of the code, so a change can rename it. Then the proof doesn't fit, whatever
# the contract says.
BY_NAME = re.compile(r"\bhas no field\b|\bhas no goal\b|\bno goal\b|\bis not in scope\b|\bdoes not export\b|\bno such\b|\bScope\b")


def errors(text):
    """The complaints of a step, each on one line."""
    lines, found = text.splitlines(), []
    for i, line in enumerate(lines):
        if re.match(r"error(?::|\[)", line):
            found.append(" / ".join(x.strip() for x in lines[i:i + 4] if x.strip())[:400])
    return found


def first_error(text):
    return (errors(text) or [" / ".join(x.strip() for x in text.splitlines()[-3:])[:400]])[0]


def try_change(prover, path, text, change, folder, threads, again=False):
    """Plants one change in a copy of the crate's sources, and returns what came of it. `again` is whether to look a second
    time at a change that the proof notices."""
    crate = prover.crate
    row = {"seconds": 0.0, "step": "", "why": ""}
    source = folder / "src-of-crate"
    source.mkdir(parents=True)
    top = crate.root.relative_to(crate.folder).parts[0]  # the folder that holds the sources
    shutil.copytree(crate.folder / top, source / top)
    (source / path.relative_to(crate.folder)).write_text(with_change(text, change), encoding="utf-8", newline="")
    root = source / crate.root.relative_to(crate.folder)
    try:
        base = folder / "out"
        prover.prepare(base)
        step = prover.bodies(root, base)
        if step.status != 0:
            return dict(row, verdict="no build", step="bodies", why=first_error(step.text), text=step.text[-4000:])
        step = prover.prove(root, base, threads, 10 * prover.first)
        row["seconds"] = round(step.seconds, 2)
        if step.status == "timeout" or step.status == LIMIT_STATUS:
            why = "over ten times the honest proof's %.1f s" % prover.first if step.status == "timeout" else first_error(step.text)
            return dict(row, verdict="stopped", step="theorem", why=why, text=step.text[-4000:])
        if step.status != 0:
            found = errors(step.text)
            if step.status != 1 or not found:
                return dict(row, verdict="stopped", step="theorem", why="status %s: %s" % (step.status, first_error(step.text)),
                            text=step.text[-4000:])
            row.update(verdict="noticed", step="theorem", why=found[0], errors=len(found),
                       by_name=all(BY_NAME.search(e) for e in found), text=step.text[:8000])
            if again:
                row.update(look_again(prover, root, source, folder, threads, step))
            if row.get("look") == "allowed":
                row["patch"] = as_patch(crate.folder, source)
            return row
        # It passed over a cache. A build starts from nothing and also checks the types, so do that.
        failed = prover.from_nothing(root, folder / "clean", threads)
        if failed:
            what, step = failed
            if again and step.status == 1:
                row.update(look="open", look_why=not_from_nothing(failed), taken=[])
            return dict(row, verdict="noticed" if step.status == 1 else "stopped", step="clean " + what,
                        why=first_error(step.text), text=step.text[-4000:])
        return dict(row, verdict="survived", step="all")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# --- the second look: does the contract forbid the change, or did only the hand proof not fit?

LOOKS = ("allowed", "forbidden", "open")
ROUNDS = 10  # how often what hung on the last hand proof that was taken away may go too
# What a crate says beside its contracts, and no proof: without its invariant, a loop has no goals to try.
KEPT = re.compile(r"(?:Invariants|Impls)(?:\.antt$|/)")
ERROR = re.compile(r"^(?=error(?::|\[))", re.M)
PLACE = re.compile(r"^\s*--> (.+):(\d+):(\d+)$", re.M)
FUNCTION_GOALS = re.compile(r"error: `([^`]*)` has goals that its tactic doesn't prove\n")
# AnTT says this only once its kernel has checked it, with a closed value for every variable: `grind-goal-fails` in
# antt/docs/elaborator/codes/tactic-grind.md. The values in its other sentences may break nothing, and neither may those of a
# goal "as it is posed here", where it knows no more than the type of something.
FALSE_GOAL = re.compile(r"`grind(?:_qf)?`: the goal does not follow\. ((?:Take `.*?: t|T)he hypotheses hold, and the goal fails\b.*)")
# How the compiler names the goal of an `ensures`: `returns`, the arm that it returns from, a count and the clause
# (rattle/compiler/proving/derivation/README.md). A call of a function `returns` has goals that begin so and end otherwise. Where
# a variable makes a name end in one of the first six, the compiler adds a count (`is_reserved` in derivation/src/names.rt).
ENSURES = re.compile(r"returns(?:-(?:then|else|in|in_\w+|after|clause|\d+)(?:-.+)?)?")
NOT_ENSURES = re.compile(r"-(?:requires|allowed|smaller|init|preserved|by_hand)(?:-clause-|$)"
                         r"|-(?:ends|effects|always|finite|settled|bounded)(?:-|$)")
# All that a function may know where `forbidden` is said, as rattle/compiler/proving/proof-terms/src/terms/text/known.rt prints it:
# arguments that are numbers or truth values, what it requires of them, tests, what operators give, and how branches join. A call is
# in it only if its promise is an equation for its result, with nothing but names, numbers and sums on the right: a promise with a
# `→` or a `⊎` may be too weak, and so may one with an operator of the crate's own (OPERATOR). Whatever else stands there may rest on something by hand, or lack what somebody could still add by
# hand: a loop, a block, a borrow, a static, a closure.
VALUE = r"\S+ : \{ result : (?:ℕ|ℤ|Bool); "
PLAIN = re.compile(r"this-call : ThisCall|target : Target|target-width : address_space target ≡ 2 \^ usize_bits|requires : ⟦.*"
                   r"|args : \{(?: \S+ : (?:ℕ|ℤ|Bool);)* \}|(?:if(?:-\S+)?|in_\S+) : \{ is : [^;{}]*; \}"
                   r"|ranges(?:-\S+)? : \{(?: \S+ : [^;{}]* < \((?:2 \^ \d+|address_space target)\);)+ \}"
                   r"|" + VALUE + r"is : \S+\.result ≡ [^;{}]*;(?: range : [^;{}]*;)? \}"
                   r"|" + VALUE + r"ensures : \{ \S+ : ⟦result ≡ (?:(?!\bresult\b)[\w .()+*-])+⟧ where [^{}]*; \}; \}"
                   r"|\S+ : \{(?: \S+ : [^;{}]*;)* branch :|\| .*|\}|\S+-is : [^{}]* ≡ [^{}→⊎↔]*|-- (?:as in the way before|no longer known).*")
# An operator that a crate makes or renames may be a word, bind less than `≡` and mean `→`: `result ≡ true implies x < 10`.
# Its name is told by a letter beside a `◌`, wherever that stands, and that of a renamed sign by `as`.
OPERATOR = re.compile(r"\binfix|\bas\W*◌|\w◌|◌\w")
COMMENT = re.compile(r"\{-.*?-\}|--[^\n]*", re.S)
# A statement of an AnTT file: its marks, then a word such as `from`, or the name that it defines.
MARKS = r"(?:(?:instance|pattern|unfoldable|abbrev|axiom|pub|data|record)\s+)*"
MARKED = re.compile(MARKS + r"([^\s:=(){}⦃⦄]+)")
NO_DEFINITION = {"mod", "use", "ruleset", "unfolding", "mutual", "infix", "infixl", "infixr"}


def statements(lines):
    """The statements at the left edge of an AnTT file, as (first line, line after it, its word). The word of a comment, and of
    whatever else can't be read here, is empty."""
    first = [i for i, line in enumerate(lines) if line[:1].strip() and line[0] not in ")]}"]
    words = [None if lines[i].startswith(("--", "{-", "pub unfolding")) else MARKED.match(lines[i]) for i in first]
    return [(a, b, m.group(1) if m else "") for a, b, m in zip(first, first[1:] + [len(lines)], words)]


def without_names(text, columns):
    """The `from .. use ..` statement `text` without the names at these places in it, and those names."""
    whole, text = text, re.sub(r"--[^\n]*", lambda m: " " * len(m.group()), text)
    start = re.search(r"\suse\b|$", text).end()
    names = [m.span() for m in re.compile(r"[^,]+").finditer(text, start)]
    gone = [(a, b) for a, b in names if any(a <= c < b for c in columns)]
    if not gone:
        return whole, []
    kept = [n for n in names if n not in gone]
    commas = {b for _, b in kept[:-1]}
    out = "".join(ch if ch == "\n" or kept and (i < start or i in commas or any(a <= i < b for a, b in kept)) else " "
                  for i, ch in enumerate(text))
    return re.sub(r" +$", "", out, flags=re.M), [text[a:b].strip() for a, b in gone]


def without(text, places):
    """An AnTT file without what stands at these (line, column) places, and the names of what is gone: an imported name, or
    a definition with its signature. Each line keeps its number, since later errors name lines too."""
    lines, imports, names = text.split("\n"), {}, set()
    found = statements(lines)
    for line, column in places:
        at = next((k for k, (a, b, _) in enumerate(found) if a < line <= b), len(found))
        while at < len(found) and found[at][2] == "unfolding":
            at += 1  # it belongs to the definition under it
        a, _, word = found[at] if at < len(found) else (0, 0, "")
        if word == "from":
            imports.setdefault(a, []).append(sum(len(x) + 1 for x in lines[a:line - 1]) + column - 1)
        elif word and word not in NO_DEFINITION:
            names.add(word)
    taken, opened = [], None
    for a, b, word in found:
        if a in imports:
            left, gone = without_names("\n".join(lines[a:b]), imports[a])
            lines[a:b], taken = left.split("\n"), taken + ["the import of %s" % n for n in gone]
        elif word in names:
            a = a if opened is None else opened
            lines[a:b], taken = [""] * (b - a), taken + ([word] if word not in taken else [])
        opened = (a if opened is None else opened) if word == "unfolding" else None
    return "\n".join(lines), taken


def whole_answer(text, line, crate):
    """The answer to a goal that stands on this line of an AnTT file, if the compiler takes it for one: it is `pub`, its type is
    that goal and nothing else, by the name that the file imports from the `needs` of this crate, and that name stands nowhere
    else. And it is nothing but `grind_qf` or `grind`: then what the tactic says there is about the goal itself."""
    lines = text.split("\n")
    found = [(word, a < line <= b, " ".join(" ".join(lines[a:b]).split())) for a, b, word in statements(lines)]
    word = next((w for w, is_here, x in found if is_here and re.fullmatch(r"\S+ [^=]*= grind(?:_qf)?", x)), "")
    goal = word + "-goal"
    signed = r"pub %s(?: \{𝓁\})? : %s(?: \{𝓁\})?" % (re.escape(word), re.escape(goal))
    needs = r"from Rattle\.%s\.crate\.needs(?: \{𝓁\})? use (?:.*, ?)?%s(?:,.*)?" % (re.escape(crate), re.escape(goal))
    # Another `Rattle` than at the start of an import, outside a comment, may be the name of a module of the crate's own.
    other = re.search(r"\bRattle\b", re.sub(r"^(?:pub )?(?:from|use) Rattle\.|(?:^|\s)-- .*", "", text, flags=re.M))
    is_one = text.count(goal) == 2 and all(any(re.fullmatch(form, x) for _, _, x in found) for form in (signed, needs))
    return word if word and is_one and not other else None


def take_away(text, own, proofs, crate):
    """Takes out of the folder `proofs` whatever the errors in `text` point at there. They may also speak of the `own` folder
    of the `crate`, of which it is a copy. Returns the names of what is gone, and of each answer among it that found its
    goal false, with what it said."""
    places, taken, false = {}, [], {}
    for part in ERROR.split(text)[1:]:
        m = PLACE.search(part)
        folder = next((f for f in (own, proofs) if m and Path(m.group(1)).is_relative_to(f)), None)
        name = Path(m.group(1)).relative_to(folder).as_posix() if folder else None
        if name is None or KEPT.match(name):
            continue
        places.setdefault(name, []).append((int(m.group(2)), int(m.group(3))))
        words = [x.strip() for x in part.split("\n") if not re.match(r" *(?:-->|(?:\d+ +)?\|)", x)]  # without the quoted code
        said = FALSE_GOAL.search(" ".join(words).split(" (to paste this")[0])
        answer = said and whole_answer((proofs / name).read_text(encoding="utf-8"), int(m.group(2)), crate)
        if answer:
            false[answer] = said.group(1)
    for name, there in sorted(places.items()):
        left, gone = without((proofs / name).read_text(encoding="utf-8"), there)
        (proofs / name).write_text(left, encoding="utf-8", newline="")
        taken += gone
    return taken, false


def by_hand(proofs, function):
    """Whether `proofs`, the texts of the files in `proofs/`, say anything of a function but answers to its goals. The compiler
    finds what is stated by hand in `Invariants.antt` and below it, as the function's own name (its loops, its picks) or as that
    name, a hyphen and a label (a block, a measure, a call). Elsewhere there may be a proof in place of its goals, or a closure's."""
    own = re.escape(function)
    label = r"(?:^|[\s(){}⦃⦄.;,@\"«])%s-" % own  # where a name begins for the compiler (prover/src/theorem/authored.rt)
    stated = re.compile(r"%s|^\s*%s«?%s(?=[\s:(){}⦃⦄»])" % (label, MARKS, own), re.M)
    instead = re.compile(label + "(?:by_hand|closure-)")
    return any((stated if KEPT.match(name) else instead).search(t) for name, text in proofs.items() for t in (text, COMMENT.sub(" ", text)))


def by_contract(part, goal, has_operators):
    """Whether this goal, in a function's part of a refusal, is known to rest on the code and the contracts alone: an `ensures`
    of a written `fn` that knows nothing but what is PLAIN, and of no call where a crate `has_operators` of its own. What isn't
    known is no."""
    m = re.search(r"^ *\d+ +\| .*\bfn\b.*\n *\| *\^+\n(.*?)(?=^    (?:if a goal is|otherwise|answer) |\Z)", part, re.M | re.S)
    known = re.sub(r"^    goal .*(?:\n      -- .*)*", "", m.group(1), flags=re.M).split("\n") if m else ["no `fn`"]
    return bool(ENSURES.fullmatch(goal) and not NOT_ENSURES.search(goal) and not re.search(r"closure|-Hidden\b", part)
                and all(PLAIN.fullmatch(x.strip()) and not (has_operators and " ensures : " in x) for x in known if x.strip()))


def judge_goals(text, told, proofs, has_operators=False):
    """What a refusal says of the contract once each hand proof left fits: `forbidden` or `open`, and why. `told` is what hand
    proofs that are gone said of goals that are false, and `proofs` has the texts of `proofs/` before anything went."""
    parts, forbidden, reasons = ERROR.split(text)[1:], [], []
    for part in parts:
        m = FUNCTION_GOALS.match(part)
        if not m:
            reasons.append("the refusal is about something else: %s" % first_error(part))
            continue
        for g in re.finditer(r"^    goal ([^\s,]+).*((?:\n      -- (?!no longer known).*)*)", part, re.M):
            goal = "`%s`, %s" % (m.group(1), g.group().strip().split("\n")[0][:200])
            said = FALSE_GOAL.search(g.group(2).replace("\n      -- ", " "))
            false = said.group(1) if said else told.get("%s-%s" % (m.group(1), g.group(1)))
            if not false:
                reasons.append("no proof and no values that AnTT checked for %s" % goal)
            elif by_contract(part, g.group(1), has_operators) and not by_hand(proofs, m.group(1)):
                forbidden.append("%s; %s" % (goal, false[:400]))
            else:
                reasons.insert(0, "false, but maybe not by the contract alone: %s; %s" % (goal, false[:400]))
    if forbidden and all(FUNCTION_GOALS.match(p) for p in parts):  # another error may be about the same function
        return "forbidden", forbidden[0]
    reasons = reasons or ["the refusal is about something else: %s" % first_error(text)]
    return "open", reasons[0] + (" (and %d more)" % (len(reasons) - 1) if len(reasons) > 1 else "")


def as_patch(honest, changed):
    """What makes the folder `changed` out of the folder `honest`, for `git apply` at the top of the checkout."""
    out = ""
    for path in sorted(p for p in changed.rglob("*") if p.suffix in (".rt", ".antt")):
        before = honest / path.relative_to(changed)
        texts = [p.read_bytes() if p.is_file() else b"" for p in (before, path)]
        if texts[0] != texts[1]:
            old, new = (re.findall(r"[^\n]*\n|[^\n]+", t.decode("utf-8")) for t in texts)
            name = os.path.relpath(before, TOP)
            for line in difflib.unified_diff(old, new, "a/" + name if before.is_file() else "/dev/null", "b/" + name):
                out += line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
    return out


def not_from_nothing(failed):
    return "it is proved over a cache, and from nothing the step %s fails: %s" % (failed[0], first_error(failed[1].text))


def look_again(prover, root, changed, folder, threads, step):
    """The second look at a crate whose proof ended with `step`: it takes away the hand proofs that don't fit any more, lets
    the default tactic try what they answered, and says what that shows of the contract. `changed` is a copy of the crate, or
    of its sources, where the proofs that are left go."""
    proofs, taken, told, seconds = changed / "proofs", [], {}, 0.0
    own = prover.crate.folder / "proofs"
    if own.is_dir() and own != proofs:
        shutil.copytree(own, proofs)
    before = {p.relative_to(proofs).as_posix(): p.read_text(encoding="utf-8") for p in proofs.rglob("*.antt")}

    # Links are followed. No contract can import from `proofs/`.
    files = [c.folder / p for c in prover.below + [prover.crate] for p in glob.glob("**", root_dir=c.folder, recursive=True)
             if p.endswith((".antt", ".rt")) and Path(p).parts[0] != "proofs"]
    has_operators = any(OPERATOR.search(p.read_text(encoding="utf-8")) for p in files if p.is_file())

    def answer(look, why):
        return {"look": look, "look_why": why, "taken": taken, "look_seconds": round(seconds, 2), "look_text": step.text[:8000]}
    for _ in range(ROUNDS):
        if step.status != 1:
            return answer("open", "the proof was stopped (status %s)" % step.status)
        gone, false = take_away(step.text, own, proofs, prover.crate.name)
        if not gone:
            return answer(*judge_goals(step.text, told, before, has_operators))
        taken += gone
        told.update(false)
        step = prover.prove(root, folder / "out", threads, 10 * prover.first, proofs=proofs)
        seconds += step.seconds
        if step.status == 0:
            failed = prover.from_nothing(root, folder / "clean", threads, proofs)
            if failed:
                return answer("open", not_from_nothing(failed))
            if prover.crate.unproved:
                return answer("open", "it is proved but for %s, which the crate leaves unproved" % ", ".join(prover.crate.unproved))
            return answer("allowed", "the crate is proved with the change in place")
    return answer("open", "after %d rounds a hand proof still doesn't fit" % ROUNDS)


def lay_case(case, folder, *layers):
    """The crate of a planted-cheats case: `base/` beside it, with the files of these layers over it."""
    for layer in ("base",) + layers:
        shutil.copytree(case.parent / layer, folder, dirs_exist_ok=True)
    name = re.search(r'^name = "([^"]*)"', (folder / "rattle.toml").read_text(encoding="utf-8"), re.M).group(1)
    (folder / "BUILD.bazel").write_text('rattle_library(name = "%s", deps = ["//library/std"])\n' % name, encoding="utf-8")
    return Crate(folder)


def try_case(kit, case, work, threads):
    """The second look at a planted-cheats case, whose source has its bug already."""
    honest = Prover(kit, lay_case(case, work / "base" / "crate"), work / "base", 1, threads)
    honest.honest()
    crate = lay_case(case, work / "case" / "crate", case.name)
    prover = Prover(kit, crate, work / "case", 1, threads)
    prover.first = honest.first
    prover.base.mkdir()
    step = prover.interface(crate, crate.root)
    step = step if step.status != 0 else prover.contracts(crate, crate.root, threads)
    if step.status != 0:
        return {"look": "open", "look_why": "its contracts are refused: %s" % first_error(step.text), "taken": []}
    step = prover.theorem(crate.root, prover.base, threads, 10 * prover.first)
    if step.status == 0:
        step = prover.typing(prover.base, threads)
        if step.status != 0:
            return {"look": "open", "look_why": "the check of its types is refused: %s" % first_error(step.text), "taken": []}
        return {"look": "-", "look_why": "its proof isn't refused, so there is nothing to look at", "taken": []}
    (work / "again" / "out").mkdir(parents=True)
    came = look_again(prover, crate.root, crate.folder, work / "again", threads, step)
    return dict(came, patch=as_patch(case.parent / "base", crate.folder)) if came["look"] == "allowed" else came


TACTIC = """from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Rattle.core.specs.Lemmas.Auto use auto

pub ruleset default_tactic = (auto)
"""
OPEN_GOALS = re.compile(r"error: `[^`]*` has goals that its tactic doesn't prove\n\s*--> (.*):(\d+):\d+\n")


def judge_panics(text, places):
    """For each (file, line) of `places`, the first goal that a proof with `panic!()` as every body leaves open there,
    or None if it leaves none. It stops at an error of another sort, since the proof then judged less than it seems."""
    parts = re.split(r"^(?=error: )", text, flags=re.M)[1:]
    found = {}
    for part in parts:
        m = OPEN_GOALS.match(part)
        if not m:
            raise Unreadable("the proof with `panic!()` as every body ends otherwise: %s" % part[:600])
        goals = re.findall(r"^    goal (.*)$", part, re.M)
        found[(m.group(1), int(m.group(2)))] = goals[0][:300] if goals else "no goal is named"
    told = re.search(r"^found (\d+) errors?$", text, re.M)
    if told and int(told.group(1)) != len(parts):
        raise Unreadable("%s errors, and %d are printed" % (told.group(1), len(parts)))
    return {place: found.get(place) for place in places}


def try_panics(prover, found, folder):
    """Every body in `found` is `panic!()`, all in one copy. Returns what came of each, in the order of `found`."""
    crate = prover.crate
    top = crate.root.relative_to(crate.folder).parts[0]
    source, base = folder / "src-of-crate", folder / "out"
    source.mkdir(parents=True)
    base.mkdir()
    shutil.copytree(crate.folder / top, source / top)
    texts, places = {}, []
    for path, text, c in found:
        texts.setdefault(path, (text, []))[1].append(c)
        places.append((str(source / path.relative_to(crate.folder)), text.count("\n", 0, c.function.at) + 1))
    for path, (text, changes) in texts.items():
        inner = [c for c in changes if any(o is not c and o.start <= c.start and c.end <= o.end for o in changes)]
        for c in sorted((c for c in changes if c not in inner), key=lambda c: -c.start):
            # As many lines as before, so that a refusal names the line of its function.
            text = text[:c.start] + PANIC[:-1] + "\n" * text.count("\n", c.start, c.end) + "}" + text[c.end:]
        (source / path.relative_to(crate.folder)).write_text(text, encoding="utf-8", newline="")
    root, tactic = source / crate.root.relative_to(crate.folder), folder / "Lib.antt"
    tactic.write_text(TACTIC, encoding="utf-8")
    try:
        step = prover.bodies(root, base)
        if step.status != 0:
            return [{"verdict": "no build", "step": "bodies", "why": first_error(step.text), "seconds": 0.0}] * len(found)
        step = prover.prove(root, base, prover.threads, 10 * prover.first, tactic)
        each = {"step": "theorem", "seconds": round(step.seconds / len(found), 2)}
        if step.status not in (0, 1):
            return [dict(each, verdict="stopped", why="status %s: %s" % (step.status, first_error(step.text)))] * len(found)
        goals = judge_panics(step.text if step.status else "", places)
        if step.status and not any(goals.values()) and not re.search("^error: ", step.text, re.M):
            raise Unreadable("the proof is refused and names no error: %s" % step.text[-600:])
        return [dict(each, verdict="noticed" if goals[p] else "survived", why=goals[p] or "") for p in places]
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# --- what came of it

def taken_text(taken):
    some = taken[:3] + (["%d more" % (len(taken) - 3)] if len(taken) > 3 else [])
    return " without %s" % ", ".join(some) if some else ""


def keep(folder, name, came):
    """Writes down what proves that the contracts allow a change, and says where."""
    if "patch" not in came:
        return ""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (name + ".diff")).write_text(came["patch"], encoding="utf-8", newline="")
    return "; kept in %s" % (folder / (name + ".diff"))


def table(rows):
    """The tables: by kind, what the second look says, and the changes that the contracts allow."""
    out = ["| Change | Planted | Noticed | of these by name | Survived | Stopped | Didn't build | Time for each, median |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for kind in KINDS + ("all",):
        mine = [r for r in rows if kind in ("all", r["kind"])]
        if not mine:
            continue
        count = {v: sum(r["verdict"] == v for r in mine) for v in VERDICTS}
        times = sorted(r["seconds"] for r in mine if r["verdict"] in ("noticed", "survived"))
        out.append("| %s | %d | %d | %d | %d | %d | %d | %s |" % (
            kind, len(mine), count["noticed"], sum(bool(r.get("by_name")) for r in mine), count["survived"],
            count["stopped"], count["no build"], "%.1f s" % times[len(times) // 2] if times else "-"))
    looked = [r for r in rows if r.get("look")]
    if looked:
        out += ["", "| Noticed, and looked at again | Changes | " + " | ".join(x.capitalize() for x in LOOKS) + " |",
                "|---|---:|" + "---:|" * len(LOOKS)]
        for kind in KINDS + ("all",):
            mine = [r["look"] for r in looked if kind in ("all", r["kind"])]
            if mine:
                out.append("| %s | %d | %s |" % (kind, len(mine), " | ".join(str(mine.count(x)) for x in LOOKS)))
        out += ["", "%d of %d are open: nobody knows whether the contract forbids them, so they don't count as caught."
                % (sum(r["look"] == "open" for r in looked), len(looked))]
        others = sum(r["verdict"] == "noticed" for r in rows) - len(looked)
        out += ["%d more were noticed and not looked at again, so nobody knows that of them either." % others] if others else []
    left = [r for r in rows if r["verdict"] == "survived" or r.get("look") == "allowed"]
    if left:
        out += ["", "| Survivor | Function | Its own promise | Change |", "|---|---|---|---|"]
        for r in left:
            old, new = (" ".join(r[k].split())[:70].replace("|", "\\|") for k in ("old", "new"))
            out.append("| `%s:%d` | `%s` | %s | `%s` → `%s` |" % (r["file"], r["line"], r["function"].replace("|", "\\|"),
                                                                    r["promise"], old, new or "(nothing)"))
    return "\n".join(out)


# A file `NAME.WORD.rt` with one of these words takes the place of `NAME.rt` for another target than x86_64-linux, which
# the proof is for. They are the words of `file_word` in rattle/compiler/syntax/expand/src/target.rt, and a test compares.
# A `#[path]` may name such a file for x86_64-linux too, and it is left out all the same, so `main` names those left out.
OTHER_TARGETS = ("windows", "arm64-macos", "aarch64-linux")


def planted(crate, patterns, wanted, kinds, promises, others=None):
    """Every change that can be planted in the crate's sources, with the file and its text. `others` gets the names of
    the files that are left out as another target's."""
    found, number = [], 0
    top = crate.root.parent
    for path in sorted(top.rglob("*.rt")):
        name = path.relative_to(crate.folder).as_posix()
        if crate.root.parent == path.parent and crate.root.name != "lib.rt" and path != crate.root:
            continue  # its folder also holds other crates, as stack/crypto/src does
        _, dot, word = path.stem.rpartition(".")
        if dot and word in OTHER_TARGETS and path != crate.root:  # the root is proved, whatever it is called
            if others is not None and any(fnmatch.fnmatch(name, p) for p in patterns):
                others.append(name)
            continue
        text = path.read_text(encoding="utf-8")
        asked = any(fnmatch.fnmatch(name, p) for p in patterns)
        try:
            changes = Planter(text).all()
        except Unreadable as e:
            if not asked:
                continue  # and a run that does ask for it ends here, so no number is about it
            sys.exit("%s: %s" % (path, e))
        for c in changes:
            number += 1
            c.number = number  # among all of the crate, whatever is asked for
            if asked and c.kind in kinds and c.function.promise in promises and (
                    not wanted or any(c.function.name.rpartition("::")[2].startswith(w) or c.function.name.startswith(w) for w in wanted)):
                found.append((path, text, c))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("crate", nargs="*", help="the folder of a proved crate, or with --table a report")
    parser.add_argument("--package", type=Path, help="an unpacked Linux package of a release")
    parser.add_argument("--files", action="append", help="only these files of the crate, as 'src/slice/*'")
    parser.add_argument("--function", action="append", default=[], help="only functions whose name starts so")
    parser.add_argument("--kind", action="append", choices=KINDS, help="only this kind of change")
    parser.add_argument("--promise", action="append", choices=("own", "trait", "none"),
                        help="only functions with an `ensures` of their own, from their trait, or with none")
    parser.add_argument("--only", type=int, metavar="N", help="only the change that has this number in --list")
    parser.add_argument("--most", type=int, help="plant a random choice of this many")
    parser.add_argument("--seed", type=int, default=1, help="which random choice (1)")
    parser.add_argument("--jobs", type=int, default=2, help="changes tried side by side (2)")
    parser.add_argument("--threads", type=int, default=2, help="threads of each proof (2)")
    parser.add_argument("--work", type=Path, help="where to put the copies (the system's temporary folder)")
    parser.add_argument("--report", type=Path, help="write a line of JSON for each change, and skip those already there. It has "
                        "to be from the same state of the crate, the package and this script")
    parser.add_argument("--list", action="store_true", help="only say what could be planted")
    parser.add_argument("--look-again", action="store_true", help="ask of each change that the proof notices whether the contract "
                        "forbids it")
    parser.add_argument("--case", action="store_true", help="ask it of these planted-cheats cases, whose source has its bug")
    parser.add_argument("--keep", type=Path, metavar="FOLDER", help="where --look-again and --case put a patch for each change that "
                        "the contracts allow, with the proofs that show it")
    parser.add_argument("--table", action="store_true", help="print the tables of finished reports")
    args = parser.parse_args()
    if not args.crate:
        parser.error("name a crate's folder")
    if args.table:
        rows = [json.loads(line) for name in args.crate for line in Path(name).read_text(encoding="utf-8").splitlines()]
        print(table(rows))
        return 0
    if (args.look_again or args.case) and args.keep is None:
        parser.error("--keep is missing: a folder for what proves that a change is allowed")
    if args.case:
        if args.only is not None:
            parser.error("--only takes a number of --list, and a case has no list")
        if args.package is None:
            parser.error("--package is missing")
        kit = Kit(args.package.resolve())
        for case in (Path(c).resolve() for c in args.crate):
            with tempfile.TemporaryDirectory(prefix="proof-controls-", dir=args.work) as work:
                came = try_case(kit, case, Path(work), args.threads)
            print("%-9s %s%s: %s%s" % (came["look"], case.name, taken_text(came["taken"]), came["look_why"],
                                       keep(args.keep, case.name, came)), flush=True)
        return 0
    if len(args.crate) != 1:
        parser.error("one crate at a time")

    crate = Crate(Path(args.crate[0]).resolve())
    others = []
    found = planted(crate, args.files or ["*"], args.function, args.kind or KINDS, args.promise or ("own", "trait", "none"),
                    others)
    if others:  # not on stdout, where the list and the tables are
        print("left out as another target's: %s" % ", ".join(others), file=sys.stderr)
    if args.only is not None:
        found = [f for f in found if f[2].number == args.only]
        if not found:
            parser.error("no change has the number %d, or --files, --function, --kind or --promise leaves it out" % args.only)
    possible = len(found)
    panics = [f for f in found if f[2].kind == "panic"]
    if args.most is not None and args.only is None and args.most < len(found) - len(panics):
        found = random.Random(args.seed).sample([f for f in found if f[2].kind != "panic"], args.most) + panics
        found.sort(key=lambda f: (str(f[0]), f[2].start, f[2].new))
    if args.list:
        for path, text, c in found:
            print("%4d  %s:%d  %-7s %s (%s): %s -> %s" % (
                c.number, path.relative_to(crate.folder).as_posix(), text.count("\n", 0, c.start) + 1, c.kind, c.function.name,
                c.function.promise, " ".join(text[c.start:c.end].split())[:60], " ".join(c.new.split())[:60] or "(nothing)"))
        print("%d of %d possible changes" % (len(found), possible))
        return 0
    if args.package is None:
        parser.error("--package is missing")

    kit = Kit(args.package.resolve())
    kit.check_library()
    work = Path(tempfile.mkdtemp(prefix="proof-controls-", dir=args.work))
    try:
        prover = Prover(kit, crate, work, args.jobs, args.threads)
        state, done = prover.state(args.look_again), {}
        if args.report and args.report.exists():
            for line in args.report.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("state") != state:
                    sys.exit("%s holds answers about another state of the crate, the package or this script, or about another "
                             "question. Name a new file" % args.report)
                done[(row["file"], row["source"], row["start"], row["end"], row["new"])] = row
        print("proving %s as it is" % crate.name, flush=True)
        prover.honest()
        print("%s is proved in %.1f s, and over its cache in %.1f s; planting %d of %d possible changes"
              % (crate.name, prover.first, prover.second, len(found), possible), flush=True)
        folders, rows = queue.Queue(), []
        for n in range(args.jobs):
            folders.put(work / ("change-%d" % n))

        def describe(it):
            path, text, c = it
            return {"crate": crate.name, "number": c.number,
                    "file": path.relative_to(TOP).as_posix(), "line": text.count("\n", 0, c.start) + 1,
                    "function": c.function.name, "promise": c.function.promise, "kind": c.kind, "what": c.what,
                    "old": text[c.start:c.end], "new": c.new, "start": c.start, "end": c.end,
                    "source": hashlib.sha256(text.encode()).hexdigest()[:16], "honest": round(prover.first, 2),
                    "compiler": kit.sha[:16], "state": state}

        def key(row):
            return row["file"], row["source"], row["start"], row["end"], row["new"]

        def unchanged():
            if prover.state(args.look_again) != state:
                sys.exit("%s changed while its proofs ran, so nobody knows what the rest would be about" % crate.name)

        def attempt(it):
            unchanged()  # so that what is left isn't proved for nothing
            row = describe(it)
            if key(row) in done:
                return done[key(row)]
            folder = folders.get()
            try:
                return dict(row, **try_change(prover, *it, folder, args.threads, args.look_again))
            finally:
                folders.put(folder)

        def tell(row):
            unchanged()
            rows.append(row)
            print("%-9s #%d %s:%d %s %s: %s -> %s (%.1f s)%s" % (
                row["verdict"], row["number"], row["file"], row["line"], row["function"], row["kind"], " ".join(row["old"].split())[:50],
                " ".join(row["new"].split())[:50] or "(nothing)", row["seconds"],
                "  " + row["why"][:160] if row["why"] else ""), flush=True)
            if row.get("look"):
                print("  %s%s: %s%s" % (row["look"], taken_text(row["taken"]), row["look_why"][:300],
                                        keep(args.keep, "%s-%d" % (crate.name, row["number"]), row)), flush=True)
            if args.report and key(row) not in done:
                with open(args.report, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")

        if panics:
            # Every function takes part, whatever was asked for, since none can keep its hand proof beside the others.
            every = planted(crate, ["*"], [], ("panic",), ("own", "trait", "none"))
            asked = {(path, c.start) for path, _, c in panics}
            for it, came in zip(every, try_panics(prover, every, work / "panics")):
                if (it[0], it[2].start) in asked:
                    if args.look_again and came["verdict"] == "noticed":
                        came = dict(came, look="open", taken=[], look_why="a body that panics is only tried with all the others, "
                                    "without their hand proofs, so this doesn't show what the contract alone says")
                    tell(dict(describe(it), **came))
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            for future in concurrent.futures.as_completed([pool.submit(attempt, it) for it in found if it[2].kind != "panic"]):
                tell(future.result())
        rows.sort(key=lambda r: (r["file"], r["start"], r["new"]))
        print()
        print(table(rows))
        return 0  # a survivor isn't a failure of this script: it needs a look
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
