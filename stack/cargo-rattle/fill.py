#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Guess the loop invariants of a package that has none, and keep only what the checker accepts.

This is `cargo rattle prove --fill`; cargo-rattle loads it and calls `fill`, which writes nothing in the package.

A guess is text: a record in proofs/Invariants.antt and a few lemmas in proofs/Lib.antt. It is checked by the same
`cargo rattle prove` that checks a text written by hand, so a wrong guess can only fail. Nothing here is trusted, and
nothing here reads the answer of the prover except to choose which text to try next. The contracts in src/ and specs/
are never written.

The search is Houdini's: each candidate clause is tried alone beside the clauses that hold at any loop over a list;
those that hold at entry and after a turn are kept, and then all of them together have to prove the function.
"""
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# The line that `cargo rattle new` writes. A package whose proofs/ says more is its author's, and is left alone.
DEFAULT = "pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic"
# What `new` wrote before.
BEFORE = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic"
# The one comment that may stand above it: the one that `new` writes. Any other line is somebody's, and is kept.
TEMPLATE = "-- Turns on the default tactic, which tries to prove every goal that your contracts leave open."
SECONDS = 300  # for one whole search. The slowest of 50 packages of one function took under 90.
MOST_CANDIDATES = 24  # for one loop: each is a run of the prover

# Facts about what a loop over a list has left: `drop k list` is the list from its k-th element on.
LEMMAS = """from RattleGenerated.Prelude use ThisTarget
mod proofs ⦃this_target : ThisTarget⦄ where

from Prim.Native.Nat use suc, zero, ℕ, ◌+◌, ◌-◌, ◌<◌, ◌≤◌
from Rattle.alloc.specs.Lemmas.Collecting use with_iterators
from Rattle.core.specs.Lemmas.Unsafe.Elements use at_bound, drop_at
from native.List use drop, get_elem?, length, length-drop
from std.List use List, [], append-nil, append_assoc, ◌∷◌
from std.Option use some
from std.Path use refl, ◌≡◌

mod _ {A : Type 0} where
  pub fill_head : (list : List A) (k : ℕ) {x : A} {rest : List A}
      → drop k list ≡ x ∷ rest → get_elem? list k ≡ some x
  fill_head [] zero e = absurd (grind only e)
  fill_head [] (suc _) e = absurd (grind only e)
  fill_head (_ ∷ _) zero e = grind only e
  fill_head (_ ∷ ys) (suc i) e = fill_head ys i e

  pub fill_tail : (list : List A) (k : ℕ) {x : A} {rest : List A}
      → drop k list ≡ x ∷ rest → drop (suc k) list ≡ rest
  fill_tail [] zero e = absurd (grind only e)
  fill_tail [] (suc _) e = absurd (grind only e)
  fill_tail (_ ∷ _) zero e = grind only e
  fill_tail (_ ∷ ys) (suc i) e = fill_tail ys i e

pub ruleset default_tactic = (with_iterators, at_bound, fill_head, fill_tail, drop_at, length-drop, append-nil, append_assoc)
"""
# For a package with the line of before, which may have no `alloc`.
CORE_LEMMAS = LEMMAS.replace("alloc.specs.Lemmas.Collecting use with_iterators", "core.specs.Lemmas.Auto use auto") \
    .replace("(with_iterators, ", "(auto, ")

PRELUDE = ("Bool Err List None Ok Option Result Some [] bit_and bit_or bit_xor cond drop eqb false inl inr leb length "
           "ltb max min not pos refl take true ℕ ℤ ⊤ ◌%◌ ◌&&◌ ◌*◌ ◌*ℤ◌ ◌++◌ ◌+◌ ◌+ℤ◌ ◌-◌ ◌-ℤ◌ ◌/◌ ◌<◌ ◌<ℤ◌ ◌>◌ "
           "◌^◌ ◌||◌ ◌↔◌ ◌∷◌ ◌≡◌ ◌≢◌ ◌≤◌ ◌≤ℤ◌ ◌≥◌ ◌⊎◌").split()
SIGNED = re.compile(r"^i(8|16|32|64|128|size)$")


class Loop:
    def __init__(self, name, kind, header, at, end):
        self.name, self.kind, self.header, self.at, self.end = name, kind, header, at, end
        self.bounds = []  # what a `while` test bounds, as clauses
        self.list = None  # the whole list, as the invariant names it
        self.index = None  # how far the loop has come, as the invariant says it
        self.left = None  # what is left of the list
        self.measure = None


class Function:
    def __init__(self, name, params, result, clauses, body):
        self.name, self.params, self.result, self.clauses, self.body = name, params, result, clauses, body


# A comment, or a literal: a raw string, a string, a character. `'a` with no quote after it is a lifetime or a label.
# A block comment is matched by its start only: they nest.
_COMMENT_OR_LITERAL = re.compile(
    r"""//[^\n]*|/\*|\b[bc]?r(?P<hashes>\#*)".*?"(?P=hashes)|"(?:\\.|[^"\\])*"|'(?:\\u\{[^}]*\}|\\x..|\\.|[^'\\])'""", re.S)
_BLOCK = re.compile(r"/\*|\*/")
_READ_AS_CODE = str.maketrans({c: "_" for c in "()[]{}<>;,|&=:"})


def strip_comments(text):
    """TEXT without its comments. A literal stays as it is: `"// x"` is no comment."""
    out, kept, at = [], 0, 0
    while True:
        m = _COMMENT_OR_LITERAL.search(text, at)
        if not m:
            return "".join(out) + text[kept:]
        at = m.end()
        if m.group() == "/*":
            depth = 1
            for mark in _BLOCK.finditer(text, at):
                depth += 1 if mark.group() == "/*" else -1
                if not depth:
                    out.append(text[kept:m.start()])
                    kept = at = mark.end()
                    break
        elif m.group().startswith("//"):
            out.append(text[kept:m.start()])
            kept = at


@functools.lru_cache(maxsize=64)
def mask(text):
    """TEXT, as long as it was, with what its literals hold blanked where it would read as code: `b'['` or `"("`
    opens nothing. To search in; what is found is cut out of TEXT itself, so that a clause keeps its `':'`."""
    return _COMMENT_OR_LITERAL.sub(
        lambda m: m.group() if m.group().startswith("/") else m.group().translate(_READ_AS_CODE), text)


def closing(text, at):
    """The index of the bracket that closes the one at `at`."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = []
    code = mask(text)
    for i in range(at, len(code)):
        c = code[i]
        if c in pairs:
            stack.append(pairs[c])
        elif stack and c == stack[-1]:
            stack.pop()
            if not stack:
                return i
    raise ValueError("unbalanced brackets")


def split_top(text, sep=","):
    parts, depth, last = [], 0, 0
    code = mask(text)
    for i, c in enumerate(code):
        depth += (c in "([{<") - (c in ")]}>" and code[i - 1:i + 1] not in ("->", "=>"))
        if c == sep and depth == 0:
            parts.append(text[last:i])
            last = i + 1
    parts.append(text[last:])
    return [p.strip() for p in parts if p.strip()]


def functions(source):
    """The functions of a .rt file that have a body: their parameters, clauses and body."""
    text = strip_comments(source)
    code = mask(text)  # to search in: a `fn` or a `{` in a string is none
    for m in re.finditer(r"\bfn\s+(\w+)\s*(<[^(]*>)?\s*\(", code):
        opening = m.end() - 1
        close = closing(text, opening)
        params = {}
        for p in split_top(text[opening + 1:close]):
            if ":" in p:
                name, ty = p.split(":", 1)
                params[name.replace("mut ", "").strip()] = ty.strip()
        rest, clauses, result = close + 1, [], ""
        arrow = re.compile(r"\s*->\s*").match(code, rest)
        word = re.compile(r"\s*(requires|ensures|always|canceled|panics_only_if|total_if|spec|where)\b\s*(\w+)?\s*")
        if arrow:
            end = arrow.end()
            while end < len(code) and not word.match(code, end) and code[end] not in "{;":
                end = closing(text, end) + 1 if code[end] in "([" else end + 1
            result, rest = text[arrow.end():end].strip(), end
        while True:
            clause = word.match(code, rest)
            if not clause:
                break
            brace = code.find("{", clause.end())
            if brace < 0:
                break
            end = closing(text, brace)
            if clause.group(1) == "ensures":
                clauses.append(" ".join(text[brace + 1:end].split()))
            rest = end + 1
        brace = code.find("{", rest)
        if brace < 0 or code[rest:brace].strip():
            continue
        yield Function(m.group(1), params, result, clauses, text[brace + 1:closing(text, brace)])


def loops(f):
    """The loops of a function, each with the list that it walks, if this can tell. A second loop of one name is
    `NAME-2`, as the compiler calls it."""
    seen = {}

    def named(loop):
        seen[loop.name] = count = seen.get(loop.name, 0) + 1
        if count > 1:
            loop.name = "%s-%d" % (loop.name, count)
        return loop

    for m in re.finditer(r"(?:'(\w+)\s*:\s*)?\b(for|while|loop)\b([^{]*)\{", mask(f.body)):
        label, word, header = m.group(1), m.group(2), f.body[m.start(3):m.end(3)].strip()
        end = closing(f.body, m.end() - 1)
        if word == "for":
            h = re.match(r"(?:&?\s*)(?:mut\s+)?(\w+)\s+in\s+(.+)$", header, re.S)
            if not h:
                continue
            var, source = h.group(1), h.group(2).strip()
            loop = Loop(label or var, "for", header, m.start(), end)
            s = re.match(r"^&?\s*(\w+)\s*(\.\s*(iter|bytes|as_bytes)\s*\(\s*\))?$", source)
            if s and s.group(1) in f.params:
                loop.list = "now.args.%s.now" % s.group(1)
                loop.source = s.group(1)
                loop.left = "now.%s-iterator" % var
                loop.index = "(length %s - length %s)" % (loop.list, loop.left)
            elif ".." in source:
                loop.kind = "range"
                loop.index = "now.%s" % var
                whole = re.match(r"^0\s*\.\.\s*(\w+)\s*\.\s*len\s*\(\s*\)$", source)
                if whole and whole.group(1) in f.params:
                    loop.source = whole.group(1)
                    loop.list = "now.args.%s.now" % loop.source
                    loop.left = "(drop %s %s)" % (loop.index, loop.list)
            yield named(loop)
        elif word == "while":
            found = [re.match(r"^(\w+)\s*<\s*(\w+)\s*(\.\s*len\s*\(\s*\))?$", part.strip()) for part in header.split("&&")]
            if not found[0]:
                continue
            var = found[0].group(1)
            loop = Loop(label or var, "while", header, m.start(), end)
            loop.index = "now.%s" % var
            measures = []
            for i, h in enumerate(found):
                if not h or h.group(2) not in f.params:
                    continue
                counter, over = h.group(1), h.group(2)
                if h.group(3):
                    whole = "now.args.%s.now" % over
                    measures.append("(length now.args.%s - now.%s)" % (over, counter))
                    loop.bounds.append("now.%s ≤ length %s" % (counter, whole))
                    if i == 0:
                        loop.list, loop.source = whole, over
                        loop.left = "(drop now.%s %s)" % (var, whole)
                else:
                    measures.append("(now.args.%s - now.%s)" % (over, counter))
                    loop.bounds.append("now.%s ≤ now.args.%s" % (counter, over))
            loop.measure = " + ".join(measures) or None
            yield named(loop)


def local_variables(f, loop):
    """The variables that live around the loop and that its body may change."""
    code = mask(f.body)
    before, inside = code[:loop.at], code[loop.at:loop.end]
    names = [m.group(1) for m in re.finditer(r"\blet\s+mut\s+(\w+)", before)]
    return [n for n in names if re.search(r"\b%s\b\s*([-+*/|&^]?=(?!=)|\.push)|&mut\s+%s\b" % (n, n), inside)]


def kind_of(ty):
    """What sort of value a Rust type holds, as far as the search cares. None: it can't tell."""
    ty = ty.strip().lstrip("&").strip()
    if re.match(r"^(Option)\b", ty):
        return "option"
    if re.match(r"^(Vec\b|String\b|\[|str$)", ty):
        return "list"
    if ty == "bool":
        return "bool"
    if re.match(r"^[iu](8|16|32|64|128|size)$", ty):
        return "number"
    return None


def kinds(f, local):
    """variable -> its sort, from how it is declared."""
    found = {}
    for v in local:
        m = re.search(r"\blet\s+mut\s+%s\s*(?::\s*([^=;]+?))?\s*=\s*([^;]+);" % v, mask(f.body))
        ty, start = (m.group(1), m.group(2).strip()) if m else (None, "")
        if ty:
            found[v] = kind_of(ty)
        elif start in ("true", "false"):
            found[v] = "bool"
        elif re.match(r"^\d", start):
            found[v] = "number"
        elif re.match(r"^(Vec|String)\s*::|^vec!", start):
            found[v] = "list"
        else:
            found[v] = None
    return found


def fits(a, b):
    return a is None or b is None or a == b


def tail(body):
    """The last expression of a body: what the function returns after its loops."""
    depth, last = 0, 0
    for i, c in enumerate(mask(body)):
        depth += (c in "([{") - (c in ")]}")
        if depth == 0 and c in ";}":
            last = i + 1
    return body[last:].strip()


def term(expression, f, local):
    """A Rust expression as a term of an invariant, or None if this can't write it."""
    e = expression.strip()
    if e in ("true", "false", "None"):
        return e
    if re.fullmatch(r"\d+", e):
        return "(pos %s)" % e if SIGNED.match(f.result) else e
    if re.fullmatch(r"\w+", e):
        if e in local:
            return "now.%s" % e
        if e in f.params:
            return "now.args.%s" % e
        return None
    some = re.fullmatch(r"(Some|Ok)\s*\((.+)\)", e, re.S)
    if some:
        inner = term(some.group(2), f, local)
        return inner and "(%s %s)" % (some.group(1), inner)
    return None


def with_arguments(clause, f):
    """A clause's text with each parameter named as an invariant names the value on entry."""
    for p in sorted(f.params, key=len, reverse=True):
        clause = re.sub(r"(?<![\w.\-])%s(?![\w\-])" % re.escape(p), "now.args.%s" % p, clause)
    return clause


def restricted(clause, index):
    """The clause said only of the indices that the loop has passed: after the binders, `i < index →`."""
    m = re.search(r"get_elem\?\s+\S+\s+(\w+)\s*[≡≢]", clause)
    if not m or not index:
        return None
    var = m.group(1)
    binder = re.search(r"\((?:[^()]*\s)?%s(?:\s[^()]*)?:[^()]*\)" % var, clause)
    if not binder:
        return None
    # The premise goes after the whole run of binders that this one is in: `(i : ℕ) (x : ℤ) →`.
    arrow = re.compile(r"(?:\s*\([^():]*:[^()]*\))*\s*→").match(clause, binder.end())
    if not arrow:
        return None
    return clause[:arrow.end()] + " %s < %s →" % (var, index) + clause[arrow.end():]


def decided(clause):
    """A clause after `result` was replaced: `(x : T) → (Some v) ≡ Some x → P x` is `P v`. None if a premise or a
    side can no longer hold, so that the clause says nothing."""
    if re.search(r"false ≡ true →|true ≡ false →|\(Some [^()]*\) ≡ None|None ≡ \(?Some", clause):
        return None
    while True:
        m = re.search(r"\(Some (now\.[\w.]+)\) ≡ Some (\w+) → ", clause)
        if not m:
            return clause
        value, name = m.group(1), m.group(2)
        binder = re.search(r"\(([^():]*?)\b%s\b([^():]*?):([^()]*)\)\s*(→\s*)?" % name, clause[:m.start()])
        if not binder:
            return clause
        others = " ".join((binder.group(1) + binder.group(2)).split())
        head, arrow = clause[:binder.start()], binder.group(4) or ""
        if others:
            head += "(%s :%s) %s" % (others, binder.group(3), arrow)
        elif arrow and head.rstrip().endswith(")"):
            head = head.rstrip() + " → "
        clause = head + clause[binder.end():m.start()] + clause[m.end():]
        clause = re.sub(r"(?<![\w.\-])%s(?![\w\-])" % name, value, clause)


def spec_bodies(specs):
    """name -> (argument patterns, right side) of each one-clause definition of specs/Lib.antt."""
    found = {}
    for m in re.finditer(r"^(\w+)((?:[ \t]+\w+)+)[ \t]*=\s*(.+?)(?=\n\S|\n\s*\n|\Z)", specs, re.M | re.S):
        found[m.group(1)] = (m.group(2).split(), " ".join(m.group(3).split()))
    return found


def candidates(f, loop, specs):
    """The clauses to try for one loop, most likely first."""
    local = local_variables(f, loop)
    out = []

    def add(text):
        if text and text not in out:
            out.append(text)

    kind, result = kinds(f, local), kind_of(f.result)
    values = []
    wrapped = ["Some(%s)" % v for v in local] if result in ("option", None) else []
    plain = [v for v in local if result != "option" and fits(kind[v], result)]
    for expression in [tail(f.body)] + wrapped + plain:
        value = term(expression, f, local)
        if value and value not in values:
            values.append(value)

    # What is left: the contract's right side, said of the rest of the list, beside what is done.
    for clause in f.clauses:
        m = re.fullmatch(r"result\s*≡\s*([^→↔]+)", clause)
        if not (m and loop.list):
            continue
        whole = with_arguments(m.group(1), f)
        if loop.list not in whole:
            continue
        rests = [whole.replace(loop.list, loop.left)]
        # One step into a spec that only calls another one with a start value: the start value becomes a variable.
        head = re.match(r"specs\.(\w+)\s+(.*)", m.group(1))
        if head and head.group(1) in specs:
            params, body = specs[head.group(1)]
            call = re.match(r"(\w+)\s+(.*)", body)
            if call and call.group(1) != head.group(1):
                words = call.group(2).split()
                for i, word in enumerate(words):
                    if word in params:
                        continue
                    for v in local:
                        args = ["now.%s" % v if j == i else (loop.left if w in params else w) for j, w in enumerate(words)]
                        rests.append("specs.%s %s" % (call.group(1), " ".join(args)))
        for rest in rests:
            for v in local:
                if fits(kind[v], "number") and result in ("number", None):
                    add("now.%s + %s ≡ %s" % (v, rest, whole))
                if fits(kind[v], "list") and result in ("list", None):
                    add("now.%s ++ %s ≡ %s" % (v, rest, whole))
            add("%s ≡ %s" % (rest, whole))
        if len(rests) > 1:  # the helper's forms are the likelier ones: try them before the cap
            out.sort(key=lambda c: rests[0] in c)

    # The contract, clause by clause, with `result` replaced, and said of what is passed.
    for clause in f.clauses:
        if not re.search(r"\bresult\b", clause):
            continue
        for value in values:
            said = decided(re.sub(r"(?<![\w.\-])result(?![\w\-])", value, with_arguments(clause, f)))
            if said is None:
                continue
            add(restricted(said, loop.index))
            if "(i " not in said and "(i:" not in said or "×" in said:
                add(said)

    # Bounds of what counts.
    if loop.list:
        for v in [v for v in local if fits(kind[v], "number")]:
            add("now.%s + length %s ≤ length %s" % (v, loop.left, loop.list))
            add("now.%s ≤ %s" % (v, loop.index))
    return out[:MOST_CANDIDATES]


def base(loop):
    """What holds in every loop that walks a list, or counts up to a bound."""
    if loop.kind == "for" and loop.list:
        return ["drop (length %s - length %s) %s ≡ %s" % (loop.list, loop.left, loop.list, loop.left),
                "length %s ≤ length %s" % (loop.left, loop.list)]
    if loop.kind == "while":
        return list(loop.bounds)
    if loop.kind == "range" and loop.list:
        return ["%s ≤ length %s" % (loop.index, loop.list)]
    return []


def record(crate, source, ghosts, chosen):
    """The text of proofs/Invariants.antt. CHOSEN: function -> [(loop, clauses)]."""
    taken = {w for line in ghosts for w in re.split(r"[,\s]+", line.split(" use ", 1)[-1]) if w}
    text = ["from RattleGenerated.Prelude use ThisTarget", "mod invariants ⦃this_target : ThisTarget⦄ where", ""]
    for name in chosen:
        text.append("from Rattle.%s.crate.given use %s-given" % (crate, name))
    text.append("from RattleGenerated.Prelude use %s" % ", ".join(n for n in PRELUDE if n not in taken))
    if "get_elem?" not in taken:
        text.append("from native.List use get_elem?")
    text += ghosts
    if source:
        text.append("use Rattle.%s.specs as specs" % crate)
    for name, parts in chosen.items():
        text += ["", "abbrev pub %s {𝓁} : %s-given {𝓁, _}" % (name, name), "%s = record {" % name]
        for loop, clauses in parts:
            said = " × ".join("(%s)" % c for c in clauses) or "⊤"
            text.append("  loop-%s = λ now. %s;" % (loop.name, said))
            if loop.measure:
                text.append("  loop-%s-measure = λ now. %s;" % (loop.name, loop.measure))
        text.append("}")
    return "\n".join(text) + "\n"


class OutOfTime(Exception):
    pass


class NoAnswer(Exception):
    """A trial run of `prove` that ended with no verdict on its guess."""


def point_out(package, copy, options):
    """A `path` of `packages` that leads out of PACKAGE leads nowhere from the COPY of a trial, so the copy's
    Rattle.json says where it does lead. Returns the options of `prove` for that copy."""
    file = copy / "Rattle.json"
    manifest = json.loads(file.read_text(encoding="utf-8-sig"))
    whole = Path(package).resolve()
    packages = manifest.get("packages")
    moved = False
    for entry in packages.values() if type(packages) is dict else ():
        if type(entry) is dict and type(entry.get("path")) is str:
            to = (whole / entry["path"]).resolve()
            if to != whole and whole not in to.parents:
                entry["path"], moved = to.as_posix(), True
    if not moved:
        return options
    file.unlink()  # the user's may be read-only, and the copy takes that over
    file.write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
    # Rattle.lock.json says each `path` as the user wrote it, and the `prove` before the trials has held it to that.
    return [option for option in options if option != "--locked"]


class Prover:
    def __init__(self, package, cargo_rattle, work, threads, compiler=None, options=(), seconds=SECONDS,
                 preexec=None):
        self.package, self.cargo_rattle, self.work, self.threads = package, cargo_rattle, work, threads
        self.preexec = preexec  # run in each trial before `prove` starts
        # A trial's folder is new each time, so antt's cache of it would never be read again, only fill the disk.
        self.env = dict(os.environ, CARGO_RATTLE_PROVE_CACHE="0")
        if compiler:
            self.env["RATTLE_COMPILER"] = compiler
        self.options = list(options)
        self.deadline = time.monotonic() + seconds
        self.runs = 0

    def left(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise OutOfTime
        return left

    def copy(self, source, to):
        self.left()
        return shutil.copy2(source, to)

    def prove(self, files):
        """(proved, names of the open goals as (function, goal), whether it stopped at an error) with FILES in proofs/."""
        self.runs += 1
        folder = Path(tempfile.mkdtemp(dir=self.work))
        shutil.copytree(self.package, folder / "p", ignore=shutil.ignore_patterns("target", ".git"),
                        copy_function=self.copy)
        options = point_out(self.package, folder / "p", self.options)
        for name, text in files.items():
            (folder / "p/proofs" / name).write_text(text, encoding="utf-8", newline="\n")
        try:
            ran = subprocess.run([sys.executable, "-B", str(self.cargo_rattle), "prove", "--message-format", "json",
                                  "--no-values", "--no-unfold", "--jobs", str(self.threads)] + options,
                                 cwd=folder / "p", env=self.env, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", preexec_fn=self.preexec, timeout=self.left())  # a killed `prove` takes its compiler with it
        except subprocess.TimeoutExpired:
            raise OutOfTime from None
        proved, goals, broken, verdict, message = False, set(), False, None, None
        for line in ran.stdout.splitlines():
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if said.get("reason") == "goal":
                goals.add((said["declaration"], said["name"]))
            elif said.get("reason") == "error" and said.get("severity") == "error":
                broken = True
            elif said.get("reason") == "prove-finished":
                verdict, message = said.get("verdict"), said.get("message")
                proved = verdict == "proved" and ran.returncode == 0
        self.said = ran.stderr
        shutil.rmtree(folder, ignore_errors=True)
        # A trial that crashed, ran out of room or time, or was killed says nothing of its guess.
        # "refused" is an answer about the code. A guess that meets a limit (status 3) is just not enough.
        if verdict == "timed_out" or verdict == "failed" and ran.returncode != 3 or ran.returncode < 0:
            raise NoAnswer(message or ran.stderr.strip()[-1500:] or "`prove` ended with status %d" % ran.returncode)
        return proved, goals, broken or not (proved or goals)


def holds(proofs):
    """name -> bytes of what is in proofs/; None for what is not a plain file."""
    if not proofs.is_dir():
        return {}
    return {p.name: p.read_bytes() if p.is_file() and not p.is_symlink() else None for p in proofs.iterdir()}


def first_link(package):
    for folder, folders, files in os.walk(package):
        folders[:] = [f for f in folders if f not in ("target", ".git")]
        for name in folders + files:
            if os.path.islink(os.path.join(folder, name)):
                return os.path.join(folder, name)
    return None


def fill(package, cargo_rattle, parallel=4, threads=2, log=lambda line: None, compiler=None, options=(),
         seconds=SECONDS, preexec=None, shapes=None):
    """(files to write into proofs/ so that PACKAGE is proved, number of runs), or (None, the reason). Each trial
    runs on a copy, with OPTIONS added to `prove`; the whole search ends after SECONDS."""
    package = Path(package)
    proofs = package / "proofs"
    before = holds(proofs)
    lib = before.get("Lib.antt") if list(before) == ["Lib.antt"] else None
    said = [line.strip() for line in (lib or b"").decode("utf-8-sig", "replace").splitlines() if line.strip()]
    if said not in ([DEFAULT], [TEMPLATE, DEFAULT], [BEFORE], [TEMPLATE, BEFORE]):
        return None, ("--fill writes only where proofs/ is one Lib.antt with the line that `new` writes, "
                      "and nothing of yours is changed")
    lemmas = LEMMAS if DEFAULT in said else CORE_LEMMAS
    # A copy would follow a link, to a folder of any size or to a device without an end.
    link = first_link(package)
    if link:
        return None, "%s is a link, and --fill does not copy a package with one" % link
    prover = Prover(package, cargo_rattle, None, threads, compiler, options, seconds, preexec)
    try:
        files, why = search(package, prover, parallel, log, lemmas, shapes)
    except OutOfTime:
        return None, "no answer within %d seconds (%d runs); --fill-seconds gives it longer" % (seconds, prover.runs)
    except NoAnswer as why:
        return None, "a trial run got no answer, so no guess was judged (run %d):\n%s" % (prover.runs, why)
    if files is not None and holds(proofs) != before:
        return None, "proofs/ changed while --fill ran, so nothing is written over it"
    return files, why


def search(package, prover, parallel, log, lemmas, shapes=None):
    crate = json.loads((package / "Rattle.json").read_text(encoding="utf-8-sig"))["name"].replace("-", "_")
    # The crate's root, in cargo-rattle's order: a `.rs` file is one too.
    roots = [package / "src" / name for name in ("lib.rt", "lib.rs", "main.rt", "main.rs")]
    root = next((p for p in roots if p.is_file()), None)
    if not root:
        return None, "there is no src/lib.rt or src/main.rt, and no .rs one, to read"
    source = root.read_text(encoding="utf-8-sig")
    ghosts = [g.strip() for g in re.findall(r"ghost\s*\{\s*(from [^;}]+?)\s*;?\s*\}\s*;", strip_comments(source))]
    specs_file = package / "specs/Lib.antt"
    specs_text = specs_file.read_text(encoding="utf-8-sig") if specs_file.is_file() else ""
    specs = spec_bodies(specs_text)

    with tempfile.TemporaryDirectory(prefix="fill-") as work:
        prover.work = work
        first = prover.prove({})
        if first[0]:
            return None, "the package is proved as it is"
        if not first[1]:
            return None, "a trial run stopped with no open goal:\n" + prover.said[-1500:]
        refused = {function for function, _ in first[1]}
        # A loop of a plain shape has one invariant that it wants: one run says whether it is enough.
        found = {name: parts for name, parts in (shapes(source) if shapes else {}).items() if name in refused}
        # Without measures first: only a `#[total]` function asks for one.
        for total in (False, True):
            if not found or total and not any(measure for parts in found.values() for _, _, measure in parts):
                break
            guess = {}
            for name, parts in found.items():
                guess[name] = []
                for loop, clause, measure in parts:
                    at = Loop(loop, "", "", 0, 0)
                    at.measure = measure if total else None
                    guess[name].append((at, [clause]))
            files = {"Invariants.antt": record(crate, specs_text, ghosts, guess)}
            if prover.prove(files)[0]:
                return files, prover.runs
        todo = {}
        for f in functions(source):
            if f.name not in refused:
                continue
            found = [(loop, candidates(f, loop, specs)) for loop in loops(f) if loop.index]
            found = [(loop, cs) for loop, cs in found if base(loop) or cs]
            if found:
                todo[f.name] = found
        if not todo:
            return None, "no loop here has a shape that this knows"

        def attempt(chosen):
            return prover.prove({"Lib.antt": lemmas, "Invariants.antt": record(crate, specs_text, ghosts, chosen)})

        def with_one(name, i, clause):
            chosen = {n: [(loop, base(loop)) for loop, _ in parts] for n, parts in todo.items()}
            loop = chosen[name][i][0]
            chosen[name][i] = (loop, base(loop) + ([clause] if clause else []))
            return attempt(chosen)

        plain = with_one(next(iter(todo)), 0, None)
        if plain[0]:
            return {"Lib.antt": lemmas, "Invariants.antt": record(crate, specs_text, ghosts,
                    {n: [(loop, base(loop)) for loop, _ in parts] for n, parts in todo.items()})}, prover.runs
        jobs = [(name, i, c) for name, parts in todo.items() for i, (_, cs) in enumerate(parts) for c in cs]
        with ThreadPoolExecutor(parallel) as pool:
            results = list(pool.map(lambda job: with_one(*job), jobs))
        kept = {n: [(loop, base(loop)) for loop, _ in parts] for n, parts in todo.items()}
        for (name, i, clause), (_, goals, broken) in zip(jobs, results):
            loop = todo[name][i][0]
            bad = broken or any(g[0] == name and g[1] in ("loop-%s-init" % loop.name, "loop-%s-preserved" % loop.name)
                                for g in goals)
            log("%s %s loop-%s: %s" % ("drop" if bad else "keep", name, loop.name, clause))
            if not bad:
                kept[name][i][1].append(clause)
        def files_of(chosen):
            return {"Lib.antt": lemmas, "Invariants.antt": record(crate, specs_text, ghosts, chosen)}

        files = files_of(kept)
        proved, goals, broken = prover.prove(files)
        if not proved:
            # Clauses that hold alone can be too many for one search: try the whole with one of them left out.
            less = []
            for name, parts in kept.items():
                for i, (loop, clauses) in enumerate(parts):
                    for j in range(len(base(loop)), len(clauses)):
                        fewer = {n: list(p) for n, p in kept.items()}
                        fewer[name][i] = (loop, clauses[:j] + clauses[j + 1:])
                        less.append(files_of(fewer))
            with ThreadPoolExecutor(parallel) as pool:
                for tried, said in zip(less, pool.map(prover.prove, less)):
                    if said[0]:
                        files, proved = tried, True
                        break
        log("%d runs; %s" % (prover.runs, "proved" if proved else "open: %s" % sorted(goals)))
        if proved:
            return files, prover.runs
        return None, "no guess is enough; %d runs, and %s" % (prover.runs, ", ".join(sorted(g[1] for g in goals)) or "an error")
