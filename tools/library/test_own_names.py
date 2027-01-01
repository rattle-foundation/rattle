#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""std's own code doesn't use the names that are for programs (no compiler needed):
    python3 -m unittest discover -s tools/library -p 'test_*.py'

`Error::from_raw_os_error`, `Error::raw_os_error`, `ExitStatus::from_wait`, the methods of `ExitStatusExt`, `custom_flags`, `dev`
and `rdev` take and give the numbers of the system that a program is built for. Inside, std has Linux's numbers on every
system, and uses `from_linux`, `linux_error`, `from_linux_wait`, `linux_devices` and the fields. Where the two systems have the same numbers, nothing else would notice the wrong name.

Every file of std counts, those of other targets and those behind links too. It is a text search, so a macro that puts a name
together would hide from it.
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

STD = Path(__file__).resolve().parents[2] / "rattle/library/std/src"

# Each name, what std uses instead, and the files that may have it: where it is defined, and where a program's number comes in.
NAMES = {
    "from_raw_os_error": ("from_linux", {"io/error"}),
    "raw_os_error": ("linux_error", {"io/error"}),
    "from_wait": ("from_linux_wait", {"process/status", "os/unix/process"}),
    # A call of `from_raw`, `into_raw`, `signal` or `stopped_signal` needs the trait's name in its file, and `from_raw` alone is a
    # method of many types.
    "ExitStatusExt": ("from_linux_wait", {"os/unix/process"}),
    "custom_flags": ("Opening's fields", {"os/unix", "fs/options"}),
    "dev": ("linux_devices", {"os/unix", "fs/status"}),
    "rdev": ("linux_devices", {"os/unix", "fs/status"}),
}


def module(path):
    """`fs/links` for `fs/links.rt` and for `fs/links.windows.rt`."""
    folder, _, file = path.rpartition("/")
    return f"{folder}/{file.partition('.')[0]}".lstrip("/")


def code(line):
    """The line without what is in its strings, and without its comment."""
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', line.replace("'\"'", "")).partition("//")[0]


def problems(std):
    out, seen = [], set()
    for folder, _, files in os.walk(std, followlinks=True):
        for file in files:
            path = (Path(folder) / file).relative_to(std).as_posix()
            if not path.endswith(".rt"):
                continue
            for number, line in enumerate((std / path).read_text(encoding="utf-8").splitlines(), 1):
                for name in re.findall(r"\w+", code(line)):
                    if name in NAMES:
                        instead, allowed = NAMES[name]
                        seen.add((name, module(path)))
                        if module(path) not in allowed:
                            out.append(f"{path}:{number}: use `{instead}`, not `{name}`")
    # A file that no longer has the name leaves the list, so that the list can't go stale.
    out += [f"{file} doesn't have `{name}` any more" for name, (_, files) in NAMES.items() for file in files if (name, file) not in seen]
    return sorted(out)


class OwnNames(unittest.TestCase):
    def test_std_uses_its_own_names(self):
        self.assertEqual(problems(STD), [])

    def test_a_use_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            std = Path(tmp)
            for name, (_, files) in NAMES.items():
                for file in files:
                    (std / file).parent.mkdir(parents=True, exist_ok=True)
                    with open(std / f"{file}.rt", "a", encoding="utf-8") as out:
                        out.write(f"fn {name}() {{}}\n")
            self.assertEqual(problems(std), [])
            (std / "fs").mkdir(exist_ok=True)
            (std / "fs/links.windows.rt").write_text("// raw_os_error\nError::from_raw_os_error(2)\n", encoding="utf-8")
            (std / "fs/links.rt").write_text('open("/dev/null//"); file.custom_flags(1);\n'
                                             "<ExitStatus as ExitStatusExt>::from_raw(9)\n", encoding="utf-8")
            self.assertEqual(problems(std), ["fs/links.rt:1: use `Opening's fields`, not `custom_flags`",
                                             "fs/links.rt:2: use `from_linux_wait`, not `ExitStatusExt`",
                                             "fs/links.windows.rt:2: use `from_linux`, not `from_raw_os_error`"])
            (std / "io/error.rt").write_text("fn from_raw_os_error() {}\n", encoding="utf-8")
            self.assertIn("io/error doesn't have `raw_os_error` any more", problems(std))


if __name__ == "__main__":
    unittest.main()
