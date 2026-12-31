#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Writes src/os/linux/unproved.rt: for each function of src/os/linux.rt whose contract asks something of a length,
a string's end or an optional buffer, a twin that tests it and panics. A build without proofs calls the twin."""

import pathlib
import re
import sys

here = pathlib.Path(__file__).parent
source = (here / "src/os/linux.rt").read_text(encoding="utf-8")

NUMBER = r"(?:number_\d+|[a-z_]+)"


def test(clause):
    """The Rust condition under which `clause` doesn't hold, or None if nothing at run time shows it."""
    if m := re.fullmatch(r"specs\.linux\.is_string (\w+)\.now ≡ true", clause):
        return f"!is_string({m[1]})"
    if m := re.fullmatch(r"length (\w+)(?:\.old|\.now)? ≡ (\d+)", clause):
        return f"{m[1]}.len() != {m[2]}"
    if m := re.fullmatch(r"length (\w+)(?:\.old|\.now)? ≡ (\w+) \* (\d+)", clause):
        return f"{m[1]}.len() % {m[3]} != 0 || {m[1]}.len() / {m[3]} != {m[2]} as usize"
    if m := re.fullmatch(r"length (\w+)(?:\.old|\.now)? ≡ (\d+) \+ (\w+)", clause):
        return f"{m[1]}.len() < {m[2]} || {m[1]}.len() - {m[2]} != {m[3]} as usize"
    if m := re.fullmatch(r"length (\w+)(?:\.old|\.now)? ≡ (\w+)", clause):
        return f"{m[1]}.len() != {m[2]} as usize"
    if m := re.fullmatch(r"0 < length (\w+)(?:\.old|\.now)?", clause):
        return f"{m[1]}.len() == 0"
    if m := re.fullmatch(r"length (\w+)(?:\.old|\.now)? < 2 \^ 32", clause):
        return f"{m[1]}.len() as u64 >= 1u64 << 32"
    if m := re.fullmatch(r"0 < (\w+)", clause):
        return f"{m[1]} == 0"
    if m := re.fullmatch(r"(\w+)(?:\.old|\.now) ≡ \[ ([\d, ]+) \]", clause):
        items = m[2].split(", ")
        return f"{m[1]}.len() != {len(items)} || " + " || ".join(f"{m[1]}[{i}] != {v}" for i, v in enumerate(items))
    return None


def statement(name, clause):
    """The lines that test `clause`, or None."""
    if m := re.fullmatch(r"elim (\w+) \[ Some (\w+) ↦ (.*) \| None ↦ (.*) \]", clause):
        value, bound, some, none = m.groups()
        yes = test(some) if some != "⊤" else None
        no = None if none == "⊤" else (f"{n[1]} != 0" if (n := re.fullmatch(r"(\w+) ≡ 0", none)) else None)
        if (some != "⊤" and yes is None) or (none != "⊤" and no is None):
            return None
        lines = []
        if yes is not None:
            if bound != "_":
                yes = re.sub(rf"\b{bound}\.len\(\)", "given.len()", yes)
                yes = re.sub(rf"\b{bound}\[", "given[", yes)
                lines += [f"    if let Some(given) = &{value} {{", f"        check({yes});", "    }"]
            else:
                lines += [f"    if {value}.is_some() {{", f"        check({yes});", "    }"]
        if no is not None:
            lines += [f"    if {value}.is_none() {{", f"        check({no});", "    }"]
        return lines
    condition = test(clause)
    return None if condition is None else [f"    check({condition});"]


head = re.compile(r"^pub (unsafe )?fn (\w+)(<[^>]*>)?\((.*)\) -> isize$")
lines = source.split("\n")
twins, untested = [], []
for at, line in enumerate(lines):
    if not (m := head.match(line)):
        continue
    unsafe, name, generics, parameters = m.groups()
    attributes = []
    back = at - 1
    while lines[back].startswith("#["):
        attributes.insert(0, lines[back])
        back -= 1
    checks, on = [], at + 1
    while on < len(lines) and lines[on] != "{":
        if r := re.match(r"\s*requires \w+ \{ (.*) \}$", lines[on]):
            for clause in r[1].split(" && "):
                made = statement(name, clause)
                if made is None:
                    untested.append((name, clause))
                else:
                    checks += made
        on += 1
    if not checks:
        continue
    names = re.findall(r"(?:^|, )(\w+): ", parameters)
    call = f"super::{name}({', '.join(names)})"
    if unsafe:
        call = f"unsafe {{ {call} }}"
    twins.append(
        "\n".join(
            attributes
            + [f"pub {unsafe or ''}fn {name}{generics or ''}({parameters}) -> isize {{"]
            + checks
            + [f"    {call}", "}"]
        )
    )

(here / "src/os/linux/unproved.rt").write_text(
    """// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Written by `generate-linux-checks.py`. What a build without proofs calls in place of a function of `os::linux`:
//! the same, after a test of the lengths, the strings' ends and the optional buffers that the contract asks for.
//! What `may_pass` and `may_start` ask is not tested. A build with proofs never calls these.
//!
//! They have no text of their own: an executable holds each of the library's texts, so a new one would change a
//! proved build's bytes. So each panics as an index out of bounds does.

#[inline]
fn check(is_wrong: bool) {
    if is_wrong {
        core::slice::check_bound(0, 0);
    }
}

/// It ends with its only zero.
#[inline]
fn is_string(text: &[u8]) -> bool {
    let mut index = 0;
    while index < text.len() {
        if text[index] == 0 {
            return index == text.len() - 1;
        }
        index += 1;
    }
    false
}

"""
    + "\n\n".join(twins)
    + "\n",
    encoding="utf-8",
    newline="\n",
)
# a clause has signs that a Windows console or pipe may not have
sys.stdout.reconfigure(errors="backslashreplace")
print(f"{len(twins)} twins; {len(untested)} clauses that nothing tests")
for name, clause in untested:
    print(f"  {name}: {clause}")
