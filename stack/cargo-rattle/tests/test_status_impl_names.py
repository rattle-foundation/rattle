# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""`status` finds each function of an `impl` under the name that the compiler gives it.

FILES is a package with a header of each kind, and NAMES what the proof of the real compiler named of it (Preview 4 for
Linux x86-64: `main` and each name in an `impl`). MORE is a second one. With $RATTLE_COMPILER naming a compiler package
with a proof kit, the last two tests prove the packages and compare. That takes minutes."""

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
    + "struct Held<level l>(u8);\nstruct RawHeld<level l>(u8);\nstruct RawLogic<T>(T);\n"
    + "trait Tr { fn m(&self) -> u8 ensures { result \u2261 1 }; }\n"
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
    + impl("impl<level r#type> RawHeld<r#type>", "raw_level")
    + impl("impl<level r#type, T> RawLogic<T> logic r#type", "raw_logic")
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
names-impl-RawHeld-raw_level names-impl-RawLogic-T-raw_logic
names-impl-Tag-2-slash names-impl-Tag-3-accent names-impl-Tag-brace names-impl-Tag-n-escaped names-impl-Tag-x-letter
names-impl-Tr-for-Foo-i16-m names-impl-Tr-for-T-3-m names-impl-Tr-for-a-Plain-m names-impl-Two-1-2-u8-2-2-both
names-impl-crate-names-Plain-path names-inner-impl-Same-T-f names-inner-impl-super-Foo-bool-g
names-last-impl-Bar-u8-a
""".split()

NOT_PROVED = {
    "app::Foo::four": "no-contract", "app::Two::a": "no-contract", "app::main": "no-contract",
    "app::Two::on": "not-compiled",  # the compiler has it, but `status` can't number an `impl` under a `#[cfg]`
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
    test.assertEqual(len(proved), 36)
    test.assertTrue(all(f["file"] == "src/names.rt" for f in proved), proved)


# Functions with no body, with `final` and with the name `gen`, and what the proof of that compiler named of them.
MORE = {
    "src/main.rt": "#![total]\nmod old;\nstruct Held { x: Box<u8> }\nimpl Drop for Held { fn drop(&mut self); }\n"
                   "trait Tr {\n    fn m(&self) -> u8 ensures { result \u2261 1 };\n"
                   "    final fn fixed(&self) -> u8 ensures { result \u2261 1 } { 1 }\n}\n"
                   "impl Tr for Held { fn m(&self) -> u8 { 1 } }\n#[partial] #[unconfined]\nfn main() {}\n",
    "src/old.rs": "pub struct Old { pub gen: u8 }\nimpl Old { pub fn r#gen(&self) -> u8 { self.r#gen } }\n"
                  "pub fn r#match() -> u8 { 1 }\npub mod r#gen { pub fn gen() -> u8 { 1 } }\n"
                  "pub struct Gone(pub Box<u8>);\nimpl Drop for Gone { fn drop(&mut self); }\n",
}
MORE_PROVED = {
    "Tr-fixed": "app::Tr::fixed", "impl-Drop-for-Held-drop": "app::Held::drop", "impl-Tr-for-Held-m": "app::Held::m",
    "old-gen-gen": "app::old::gen::gen", "old-impl-Drop-for-Gone-drop": "app::old::Gone::drop",
    "old-impl-Old-gen": "app::old::Old::gen", "old-r#match": "app::old::r#match",
}
MORE_NAMES = [*MORE_PROVED, "main"]


def check_more(test, report):
    states = {f["name"]: f["state"] for f in functions_of(report)}
    test.assertEqual(states, dict(dict.fromkeys(MORE_PROVED.values(), "proved"), **{"app::main": "no-contract"}))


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

    def test_a_function_is_shown_under_its_type(self):
        root = self.dir / "src/names.rt"
        for header, shown, name in (  # NAME is that of `contract-list` of Preview 4
                ("impl Foo<[for<'a> fn(&'a u8); 4]>", "Foo", "impl-Foo-for-a-fn-a-u8-4"),
                ("impl Foo<(for<'a> fn(&'a u8), u8)>", "Foo", "impl-Foo-for-a-fn-a-u8-u8"),
                ("impl<T: Big<{ 1 < 2 }>> Foo<T>", "Foo", "impl-Foo-T"),
                ("impl<T> Foo<T> where for<'a> T: Of<'a>", "Foo", "impl-Foo-T"),
                ("impl<F: Fn(u8) -> u8> Fun<F>", "Fun", "impl-Fun-F"),
                ("impl Tr for for<'a> fn(&'a u8)", "fn", "impl-Tr-for-for-a-fn-a-u8"),
                ("impl<'a> Tr for &'a mut Plain", "Plain", "impl-Tr-for-a-mut-Plain"),
                ("impl Tr for Plain as Second", "Plain", "impl-Tr-for-Plain-as-Second"),
                ("impl Ty<for<'a> fn(&'a u8)> for Plain", "Plain", "impl-Ty-for-a-fn-a-u8-for-Plain"),
                ("impl logic for Plain", "Plain", "impl-logic-for-Plain"),
                ("impl logic where u8: Copy", "logic", "impl-logic"),
                ("impl Tr for logic as Fourth", "logic", "impl-Tr-for-logic-as-Fourth"),
                ("impl Tr for logic", "logic", "impl-Tr-for-logic"), ("impl Tr for logic<u8>", "logic", "impl-Tr-for-logic-u8"),
                ("impl Foo<(Foo<u8>, for<'a> fn(&'a u8))>", "Foo", "impl-Foo-Foo-u8-for-a-fn-a-u8"),
                ("impl Tr for () as Third", "?", "impl-Tr-for-as-Third"),
                # a shift or a comparison in the length of an array
                ("impl Tr for [u8; 8 >> 1] where u8: Copy", "u8", "impl-Tr-for-u8-8-1"),
                ("impl Tr for [u8; (1 < 2) as usize] where u8: Copy", "u8", "impl-Tr-for-u8-1-2-as-usize"),
                ("impl Ty<[u8; 1 << 2]> for Plain", "Plain", "impl-Ty-u8-1-2-for-Plain"),
                ("impl<T: Ty<[u8; 1 << 2]>> Ty<T> for Plain", "Plain", "impl-Ty-T-for-Plain"),
                ("impl<T: Ty<[u8; 8 >> 1]>> Ty<T> for Plain", "Plain", "impl-Ty-T-for-Plain"),
                ("impl Tr for r#match", "r#match", "impl-Tr-for-r-match"), ("trait r#trait", "r#trait", "r#trait")):
            root.write_text(impl(header, "m"), encoding="utf-8")
            scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
            self.assertEqual([(f.path[1:], f.spelling) for f in scan.functions], [([shown, "m"], name + "-m")], header)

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
        self.assertEqual(len(functions), 36)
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
        self.assertEqual(len(set(found)), 36)
        self.assertFalse([f for f in functions_of(self.with_names(["main"])) if f["state"] == "proved"])

    def test_a_function_with_no_body_a_final_one_and_one_called_gen_are_found(self):
        self.dir = self.work / "more"
        test_status.write_package(self.dir, CRATES, MORE)
        check_more(self, self.with_names(MORE_NAMES))
        for name, shown in MORE_PROVED.items():
            functions = functions_of(self.with_names(set(MORE_NAMES) - {name}))
            self.assertEqual([f["name"] for f in functions if f["state"] == "unproved"], [shown])

    def test_what_a_trait_asks_for_is_not_listed(self):
        root = self.dir / "src/names.rt"
        for text, found in (
                ("trait Tr { fn a(&self); final fn b(&self) {} fn drop(&mut self); }", ["Tr-b"]),
                ("impl Tr for Foo { fn drop(&mut self) total_if { \u22a4 }; fn b(&self) {} }",
                 ["impl-Tr-for-Foo-drop", "impl-Tr-for-Foo-b"]),
                ("trait Tr { final const unsafe fn a() {} unsafe final fn b(&self) -> [u8; 4] {} }", ["Tr-a", "Tr-b"]),
                ("fn drop(); fn a() {}", ["a"]), ("fn a() {} pub final", ["a"]), ("impl Foo { fn a(&self); }", []),
                ("mod m { impl Tr for Foo { fn drop(&mut self); } fn a() {} }", ["m-impl-Tr-for-Foo-drop", "m-a"])):
            root.write_text(text, encoding="utf-8")
            scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
            self.assertEqual([f.spelling for f in scan.functions], found, text)

    def test_an_asm_fn_is_listed(self):
        """`asm` and `safe` are no keywords: a function and a macro may have such a name."""
        root = self.dir / "src/names.rt"
        root.write_text("asm fn a(x: u8) -> u8 for \"x86-64-v3\" { specs.a } requires { x \u2261 1 } { x }\nfn b() {}\n",
                        encoding="utf-8")
        scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
        self.assertEqual([(f.spelling, f.contract) for f in scan.functions], [("a", ["requires"]), ("b", [])])
        root.write_text("#[total]\npub asm fn a(x: u8) -> u8 ensures { result \u2261 x } for \"x86-64-v3\" { specs.a } { x }\n"
                        "fn asm() {}\nfn safe() {}\npub unsafe extern \"C\" { safe fn b(); }\n", encoding="utf-8")
        scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
        self.assertEqual([(f.spelling, f.kind, f.contract) for f in scan.functions],
                         [("a", "fn", ["total", "ensures"]), ("asm", "fn", []), ("safe", "fn", []), ("b", "foreign", [])])
        for name in ("asm", "safe"):  # what the macro writes may shift the number of the second `impl`
            root.write_text("impl Foo { fn a() {} }\nimpl Foo { fn b() {} }\n%s! { x }\n" % name, encoding="utf-8")
            scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
            self.assertEqual([len(f.doubts) for f in scan.functions], [1, 1], name)
            self.assertEqual(scan.macros, 1)

    def test_only_a_rs_file_has_gen_as_a_name(self):
        """In a `.rt` file `gen` is a keyword, so its name is `r#gen` for the compiler too."""
        text = "fn r#gen() {}\nfn r#general() {}\nfn r#match() {}\n"
        rest = ["r#general", "r#match"]
        for file, found in (("names.rt", ["r#gen"] + rest), ("names.rs", ["gen"] + rest)):
            root = self.dir / "src" / file
            root.write_text(text, encoding="utf-8")
            scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
            self.assertEqual([f.spelling for f in scan.functions], found, file)

    def test_gen_in_a_string_of_a_rs_file_stays(self):
        text = ('impl Num<{ b"r#gen"[0] as usize }> { fn m() {} }\n'
                'impl Num<{ r#gen() }> { fn m() {} }\n')
        root = self.dir / "src" / "names.rs"
        root.write_text(text, encoding="utf-8")
        scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
        self.assertEqual([f.spelling for f in scan.functions], ["impl-Num-b-r-gen-0-as-usize-m", "impl-Num-gen-m"])

    def test_level_in_a_bound_declares_no_level(self):
        text = ("impl<T, U: Tr<{ choose!(level T) }>> Foo<T, U> { fn m() {} }\n"
                "impl<T: Tr<{ choose!(level T) }>, level l> Foo<T, l> { fn n() {} }\n")
        root = self.dir / "src" / "names.rt"
        root.write_text(text, encoding="utf-8")
        scan = cargo_rattle._scan_crate(mock.Mock(root=root), root.parent)
        self.assertEqual([f.spelling for f in scan.functions], ["impl-Foo-T-U-m", "impl-Foo-T-n"])

    def test_two_functions_of_one_name_are_not_proved_when_one_has_no_body(self):
        two = "impl Drop for Foo {%s fn drop(&mut self); }\n"
        self.dir = self.work / "two"
        for other in ("", "\n    #[cfg(not(feature = \"wide\"))]\n   "):
            main = "#![total]\nstruct Foo { x: u8 }\n" + two % "" + two % other + "fn main() {}\n"
            test_status.write_package(self.dir, CRATES, {"src/main.rt": main})
            states = [f["state"] for f in functions_of(self.with_names(["main", "impl-Drop-for-Foo-drop"]))]
            self.assertEqual(states, ["unproved", "unproved", "proved"], other)


@unittest.skipUnless(REAL and POSIX and (Path(REAL) / "prove").is_dir(),
                     "needs $RATTLE_COMPILER, a compiler package for Linux with a proof kit")
class Real(unittest.TestCase):
    def cargo(self, folder, *argv):
        done = subprocess.run([sys.executable, str(SCRIPT), *argv], cwd=folder, capture_output=True, text=True,
                              encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def named(self, files, checked):
        """The names that the proof of FILES gives, once CHECKED has seen what `status` says of it."""
        with tempfile.TemporaryDirectory() as tmp:
            test_status.write_package(Path(tmp), CRATES, dict(files, **{
                "proofs/Lib.antt": "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"}))
            self.cargo(tmp, "prove")
            checked(self, json.loads(self.cargo(tmp, "status", "--json")))
            [listed] = Path(tmp).rglob("app.theorem.cache/Rattle-app-crate-src.oantt")
            return sorted(cargo_rattle._named_functions(listed.parent.with_suffix("")))

    def test_the_compiler_gives_these_names(self):
        self.assertEqual([n for n in self.named(FILES, check) if "impl-" in n or n == "main"], NAMES)

    def test_the_compiler_gives_these_names_to_the_others(self):
        self.assertLessEqual(set(MORE_NAMES), set(self.named(MORE, check_more)))


if __name__ == "__main__":
    unittest.main()
