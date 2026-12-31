# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""`status` finds each function of an `impl` under the name that the compiler gives it.

FILES is a package with a header of each kind, and NAMES what the proof of the real compiler named of it (Preview 4 for
Linux x86-64: `main` and each name in an `impl`). With $RATTLE_COMPILER naming a compiler package with a proof
kit, the last test proves the package and compares. That takes minutes.

Adapted from #1383."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_status
from test_build import POSIX
from test_cargo_rattle import SCRIPT, cargo_rattle, run_cargo_rattle
from test_prove import ProveBase

REAL = os.environ.get("RATTLE_COMPILER")  # read here: the tests take it out of the environment
ONE = "    #[total]\n    fn %s(&self) -> u8 ensures { result \u2261 1 } { 1 }\n"


def impl(header, *methods, within=""):
    return header + " {\n" + within + "".join(ONE % name for name in methods) + "}\n"


MACROS = "macro_rules! four { () => { 4 }; (never) => { impl Num<{ 9 }> { fn never(&self) {} } }; }\n"
FOUR = "    const N: u8 = four!();\n"  # the compiler numbers an `impl` with a macro in it after the others

HEADERS = (
    MACROS
    + "struct Plain { x: u8 }\nstruct In_two { x: u8 }\nstruct Foo<T> { x: T }\nstruct Fun<F> { f: F }\n"
    + "struct Num<const N: usize> {}\nstruct Two<const N: usize, T> { x: T }\nstruct Tag<const C: char> {}\n"
    + "struct Neg<const I: i32> {}\nstruct Arr<T, const N: usize> { x: [T; N] }\n"
    + "struct Held<level l>(u8);\ntrait Tr { fn m(&self) -> u8 ensures { result \u2261 1 }; }\n"
    + "trait Of<const N: usize> { fn of(&self) -> u8 ensures { result \u2261 1 }; }\n"
    # a `;` or a `{` in the header
    + impl("impl Foo<[u8; 4]>", "array")
    + impl("impl<T> Foo<T> where T: Copy, [T; { 1 + 1 }]: Copy,", "bound")
    + impl("impl Num<{ 1 + 1 }>", "braces")
    + impl("impl Two<{ 1 + 2 }, [u8; { 2 + 2 }]>", "both")
    + "impl<T: Copy> Tr for [T; 3] { #[total] fn m(&self) -> u8 { 1 } }\n"
    + "impl Of<{ 5 }> for Plain { #[total] fn of(&self) -> u8 { 1 } }\n"
    + impl("impl Num<{ 7 - 4 },>", "comma")
    # comments
    + impl("impl Foo /* note */ <u16>", "block")
    + impl("impl Foo // note\n    <u32>", "line")
    + impl("impl Foo /* one\n    two */ <u64>", "lines")
    + impl("impl /* before */ Foo<i8> /* after */", "outside")
    + "impl Tr /* a */ for /* b */ Foo<i16> { #[total] fn m(&self) -> u8 { 1 } }\n"
    + "impl Of<6 /* c */> for Plain { #[total] fn of(&self) -> u8 { 1 } }\n"
    + impl("impl Num<{ 8 / 2 }>", "division")
    # a level: its name isn't in the spelling, unless a comment stands beside it
    + impl("impl<level l> Held<l>", "level") + impl("impl<level l> Held<l /* note */>", "level_note")
    # characters
    + impl("impl Tag<'x'>", "letter")
    + impl("impl Tag<'{'>", "brace")
    + impl("impl Tag<'/'>", "slash")
    + impl("impl Tag<'\\n'>", "escaped")
    + impl("impl Tag<'\u00e9'>", "accent")
    # other arguments
    + impl("impl<F: Fn(u8) -> u8> Fun<F>", "arrow")
    + impl("impl Foo<fn(u8) -> u8>", "pointer")
    + impl("impl<T, const N: usize> Arr<T, N>", "any")
    + impl("impl Neg<-1>", "minus")
    + impl("impl crate::names::Plain", "path") + impl("impl In_two", "low_line")
    + "impl<'a> Tr for &'a Plain { #[total] fn m(&self) -> u8 { 1 } }\n"
    # one spelling more than once: numbered, and one with a macro in it last
    + impl("impl Plain", "first", within=FOUR) + impl("impl Plain", "second") + impl("impl Plain", "third")
    + "mod inner {\n    pub struct Same<T> { pub x: T }\n"
    + impl("impl<T> Same<T>", "f") + impl("impl super::Foo<bool>", "g") + "}\n"
    + "mod calls {\n    macro_rules! nothing { () => {} }\n    pub struct Bar<T> { x: T }\n    nothing!();\n"
    + impl("impl Bar<u8>", "a") + impl("impl Bar<(u8,)>", "b") + "}\n"
    + "mod last {\n    pub struct Bar<T> { x: T }\n" + impl("impl Bar<u8>", "a")
    + impl("#[cfg(test)]\nimpl Bar<u8>", "tested") + "}\n"
)

FILES = {
    "src/main.rs": "struct Foo<T> { x: T }\nimpl Foo<[u8; 4]> { fn four(&self) -> u8 { 1 } }\n"
                   "struct Two { x: u8 }\nimpl Two { fn a(&self) -> u8 { 1 } }\n"
                   "#[cfg(not(feature = \"wide\"))]\nimpl Two { fn on(&self) -> u8 { 1 } }\n"
                   "#[cfg(feature = \"wide\")]\nimpl Two { fn off(&self) -> u8 { 1 } }\n"
                   "#[cfg(not(feature = \"wide\"))]\nmod held;\n#[cfg(feature = \"wide\")]\nmod gone;\nmod names;\n"
                   "fn main() {}\n",
    "src/names.rt": HEADERS,
    "src/held.rt": MACROS + "pub struct Foo { x: u8 }\n" + impl("impl Foo", "a", within=FOUR) + impl("impl Foo", "b"),
    "src/gone.rt": "pub struct Foo { x: u8 }\n" + impl("impl Foo", "a"),
}

NAMES = """
Foo-impl-Drop-drop Two-impl-Drop-drop held-impl-Foo-2-N held-impl-Foo-2-a held-impl-Foo-b impl-Foo-u8-4-four
impl-Two-2-on impl-Two-a main names-calls-impl-Bar-u8-2-b names-calls-impl-Bar-u8-a names-impl-Arr-T-N-any
names-impl-Foo-T-bound names-impl-Foo-block names-impl-Foo-fn-u8-u8-pointer names-impl-Foo-i8-outside
names-impl-Foo-two-lines names-impl-Foo-u32-line names-impl-Foo-u8-4-array names-impl-Fun-F-arrow
names-impl-Held-l-level_note names-impl-Held-level names-impl-In_two-low_line names-impl-Neg-1-minus
names-impl-Num-1-1-braces names-impl-Num-7-4-comma names-impl-Num-8-division names-impl-Of-5-for-Plain-of
names-impl-Of-6-of names-impl-Plain-2-third names-impl-Plain-3-N names-impl-Plain-3-first names-impl-Plain-second
names-impl-Tag-2-slash names-impl-Tag-3-accent names-impl-Tag-brace names-impl-Tag-n-escaped names-impl-Tag-x-letter
names-impl-Tr-for-Foo-i16-m names-impl-Tr-for-T-3-m names-impl-Tr-for-a-Plain-m names-impl-Two-1-2-u8-2-2-both
names-impl-crate-names-Plain-path names-inner-impl-Same-T-f names-inner-impl-super-Foo-bool-g
names-last-impl-Bar-u8-a
""".split()

NOT_PROVED = {
    "app::Foo::four": "no-contract", "app::Two::a": "no-contract", "app::main": "no-contract",
    "app::Two::on": "no-contract",  # the compiler has it, under a number that `status` can't tell
    "app::Two::off": "not-compiled", "app::gone::Foo::a": "not-compiled",
    "app::held::Foo::a": "unproved", "app::held::Foo::b": "unproved",  # under a `#[cfg]` that holds
    "app::names::calls::Bar::a": "unproved", "app::names::calls::Bar::b": "unproved",  # beside a macro call
}


CRATES = {"app": {"path": ".", "deps": ["std"]}}


def functions_of(report):
    return [f for c in report["crates"] for f in c["functions"]]


def check(test, report):
    functions = functions_of(report)
    test.assertEqual({f["name"]: f["state"] for f in functions if f["state"] != "proved"}, NOT_PROVED, functions)
    proved = [f for f in functions if f["state"] == "proved"]
    test.assertEqual(len(proved), 34)
    test.assertTrue(all(f["file"] == "src/names.rt" for f in proved), proved)


# The methods whose name stands in more than one `impl`, each on the line of its header.
SHARED = {
    "impl-Tr-for-T-3-m": "impl<T: Copy> Tr for [T; 3] {", "impl-Tr-for-a-Plain-m": "impl<'a> Tr for &'a Plain {",
    "impl-Tr-for-Foo-i16-m": "impl Tr /* a */ for /* b */ Foo<i16> {",
    "impl-Of-5-for-Plain-of": "impl Of<{ 5 }> for Plain {", "impl-Of-6-of": "impl Of<6 /* c */> for Plain {",
}


class ImplNames(ProveBase):
    def setUp(self):
        super().setUp()
        self.dir = self.work / "pkg"
        test_status.write_package(self.dir, CRATES, FILES)

    def with_names(self, names):
        """What `status` says when the proof names NAMES."""
        steps = test_status.Writer()
        steps.exports = {"app": names}
        with mock.patch.object(cargo_rattle, "_prove_exec", steps):
            code, _, err = self.prove(self.dir)
        self.assertEqual(code, 0, err)
        code, out, err = run_cargo_rattle("status", "--json", "--manifest-path", str(self.dir / "Rattle.json"),
                                          "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_each_function_of_an_impl_is_found_under_the_name_that_the_compiler_gave_it(self):
        check(self, self.with_names(NAMES))

    def test_one_of_two_functions_under_a_cfg_is_not_said_to_be_out_of_the_program(self):
        """One `a` is compiled and one isn't, and the proof has one name for the two. `status` can't tell which."""
        two = "".join("    #[cfg(%s)]\n    fn a(&self) -> u8 { %d }\n" % (cfg, k) for k, cfg in enumerate(
            ('feature = "wide"', 'not(feature = "wide")')))
        root = self.dir / "src/main.rs"
        root.write_text("struct Foo { x: u8 }\nimpl Foo {\n%s}\nfn main() {}\n" % two, encoding="utf-8")
        for names, state in ((["main", "impl-Foo-a"], "no-contract"), (["main"], "not-compiled")):
            states = [f["state"] for f in functions_of(self.with_names(names)) if f["name"] == "app::Foo::a"]
            self.assertEqual(states, [state] * 2, names)

    def test_a_comparison_or_a_shift_in_braces_is_no_bracket(self):
        root = self.dir / "src/names.rt"
        for header, name in (  # the names are those of `contract-list` of Preview 4
                ("impl<T> Two<{ 1 << 3 }, T> where T: Copy", "impl-Two-1-3-T"),
                ("impl<T: Copy> Ty<T> for Flag<{ 1 < 2 }> where T: Copy", "impl-Ty-T-for-Flag-1-2"),
                ("impl<T: Big<{ 1 < 2 }>> Foo<T>", "impl-Foo-T"), ("impl<T: Big<{ 2 > 1 }>> Foo<T>", "impl-Foo-T"),
                ("impl Num<{ 8 >> 1 }>", "impl-Num-8-1"), ("impl<T> Foo<T> where T: Big<{ 1 < 2 }>", "impl-Foo-T")):
            root.write_text(impl(header, "m"), encoding="utf-8")
            scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
            self.assertEqual([f.spelling for f in scan.functions], [name + "-m"], header)

    def test_a_header_that_has_no_body_ends(self):
        root = self.dir / "src/names.rt"
        for text, found in (("trait Short = Long<[u8; 4]>;\nfn f() {}\n", ["f"]), ("fn f() {}\nimpl Foo<[u8; 4]>", ["f"]),
                            ("fn f() {}\nimpl", ["f"]), ("fn f() {}\nimpl Foo<{ 1", ["f"]), ("fn f() {}\nimpl Foo {", ["f"])):
            root.write_text(text, encoding="utf-8")
            scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
            self.assertEqual([f.spelling for f in scan.functions], found, text)

    def test_a_function_that_the_proof_does_not_name_is_never_proved(self):
        root = self.dir / "src/names.rt"
        scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
        functions = [f for f in scan.functions if f.kind == "fn" and not f.doubts]
        self.assertEqual(len(functions), 34)
        lines = HEADERS.split("\n")
        inside = {n.removeprefix("names-") for n in NAMES if n.startswith("names-")}
        found = []
        for name in sorted(inside):
            lost = [f for f in functions if not cargo_rattle._is_named(f, inside - {name})]
            if name.endswith("-N") or name.startswith("calls-"):  # a constant, and two that have a doubt
                self.assertEqual(lost, [], name)
                continue
            [one] = lost
            found.append(one)
            self.assertEqual(one.name, name.rpartition("-")[2])
            if name in SHARED:
                self.assertTrue(lines[one.line - 1].startswith(SHARED[name]), (name, lines[one.line - 1]))
            else:
                self.assertEqual([f for f in functions if f.name == one.name], [one])
        self.assertEqual(len(set(found)), 34)
        self.assertFalse([f for f in functions_of(self.with_names(["main"])) if f["state"] == "proved"])


@unittest.skipUnless(REAL and POSIX and (Path(REAL) / "prove").is_dir(),
                     "needs $RATTLE_COMPILER, a compiler package for Linux with a proof kit")
class Real(unittest.TestCase):
    def cargo(self, folder, *argv):
        done = subprocess.run([sys.executable, str(SCRIPT), *argv], cwd=folder, capture_output=True, text=True,
                              encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_compiler_gives_these_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            test_status.write_package(Path(tmp), CRATES, dict(FILES, **{
                "proofs/Lib.antt": "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"}))
            self.cargo(tmp, "prove")
            check(self, json.loads(self.cargo(tmp, "status", "--json")))
            [listed] = Path(tmp).rglob("app.theorem.cache/Rattle-app-crate-src.oantt")
            named = cargo_rattle._named_functions(listed.parent.with_suffix(""))
            self.assertEqual(sorted(n for n in named if "impl-" in n or n == "main"), NAMES)


if __name__ == "__main__":
    unittest.main()
