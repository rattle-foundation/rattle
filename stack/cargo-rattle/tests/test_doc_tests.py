# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the doc tests of `cargo rattle test`: the examples in `///` and `//!` comments.

Three layers. The reading of the source (which fences count, hidden lines, the wrapper, the
name of each test, nested modules) is pure and runs everywhere. The running (`ignore`,
`no_run`, `should_panic`, `compile_fail`, the summary, the exit status) uses a stand-in for
the compiler, a shell script named by `--compiler`, so it needs a POSIX shell. The last layer
runs the real compiler on a real package, and runs only when $RATTLE_COMPILER names a
compiler package (the folder with `rattle` and `std/`, see stack/rattle.sh).

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import shutil
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, interface_package, no_compiler_to_find, run_cargo_rattle
from test_test_command import FakeBazel, TARGETS, log_text


def examples(source):
    """[(line, flags, code)] of every Rattle example in a source text."""
    found = []
    for block in cargo_rattle.scan_doc_comments(textwrap.dedent(source))[0]:
        found += cargo_rattle.fenced_examples(block)
    return found


class Fences(unittest.TestCase):
    def test_a_bare_fence_and_rust_and_rattle_are_examples(self):
        for info in ("", "rust", "rattle", "rust,edition2021", "{.rust}"):
            self.assertEqual(cargo_rattle.fence_flags(info), set(), info)

    def test_other_languages_are_not_examples(self):
        for info in ("text", "console", "antt", "python", "rust,notrust", "sh"):
            self.assertIsNone(cargo_rattle.fence_flags(info), info)

    def test_the_attributes_are_read_in_any_order_and_with_commas_or_spaces(self):
        self.assertEqual(cargo_rattle.fence_flags("should_panic,no_run"),
                         {"should_panic", "no_run"})
        self.assertEqual(cargo_rattle.fence_flags("rust compile_fail"), {"compile_fail"})
        self.assertEqual(cargo_rattle.fence_flags("ignore-windows"), {"ignore"})

    def test_only_fenced_code_is_an_example_and_its_line_is_the_fence(self):
        found = examples('''\
            /// Text.
            ///
            /// ```
            /// let a = 1;
            /// ```
            ///
            /// ```text
            /// not code
            /// ```
            ///
            /// ~~~rust,ignore
            /// let b = 2;
            /// ~~~
            pub fn f() {}
            ''')
        self.assertEqual([(line, flags) for line, flags, _ in found],
                         [(3, set()), (11, {"ignore"})])
        self.assertEqual(found[0][2], "let a = 1;\n")

    def test_a_longer_fence_holds_a_shorter_one(self):
        found = examples('''\
            /// ````
            /// ```
            /// still the example
            /// ````
            fn f() {}
            ''')
        self.assertEqual(found[0][2], "```\nstill the example\n")

    def test_hidden_lines_stay_in_the_code_and_two_hashes_make_one(self):
        found = examples('''\
            /// ```
            /// # let hidden = 1;
            /// #
            /// ## not hidden
            /// let shown = hidden;
            /// #[allow(unused)]
            /// ```
            fn f() {}
            ''')
        self.assertEqual(found[0][2], "let hidden = 1;\n\n# not hidden\nlet shown = hidden;\n"
                                      "#[allow(unused)]\n")

    def test_the_indent_that_all_lines_share_is_taken_away(self):
        found = examples('''\
            ///    ```
            ///    if true {
            ///        f();
            ///    }
            ///    ```
            fn f() {}
            ''')
        self.assertEqual(found[0][2], "if true {\n    f();\n}\n")


class Wrapper(unittest.TestCase):
    def test_a_body_goes_into_main(self):
        self.assertEqual(cargo_rattle.wrap_example("let a = 1;\n"), "fn main() {\nlet a = 1;\n}\n")

    def test_a_program_with_main_is_kept(self):
        code = "fn main() {\n    let a = 1;\n}\n"
        self.assertEqual(cargo_rattle.wrap_example(code), code)

    def test_inner_attributes_and_extern_crate_go_above_main(self):
        wrapped = cargo_rattle.wrap_example("#![allow(unused)]\nextern crate x;\nlet a = 1;\n")
        self.assertEqual(wrapped, "#![allow(unused)]\nextern crate x;\nfn main() {\nlet a = 1;\n}\n")


    def test_an_example_that_ends_in_a_unit_result_may_use_the_question_mark(self):
        wrapped = cargo_rattle.wrap_example('let n: u8 = "1".parse()?;\nOk::<(), std::num::ParseIntError>(())\n\n')
        self.assertEqual(wrapped, 'fn main() {\nfn _inner() -> Result<(), impl std::fmt::Debug> {\n'
                                  'let n: u8 = "1".parse()?;\nOk::<(), std::num::ParseIntError>(())\n\n'
                                  '}\n_inner().unwrap()\n}\n')


    def test_a_program_with_main_that_ends_in_a_unit_result_is_kept(self):
        code = "fn main() -> Result<(), ()> {\n    Ok::<(), ()>(())\n}\nfn f() -> ((), ()) {\n    ((), ())\n}\nconst A: () = (());\n"
        code += "// Ok(())\n// (())\n"
        self.assertEqual(cargo_rattle.wrap_example(code), code)

    def test_an_example_that_names_the_library_gets_extern_crate(self):
        self.assertEqual(cargo_rattle.wrap_example("use self::tiny::add;\n", "tiny"),
                         "extern crate tiny;\nfn main() {\nuse self::tiny::add;\n}\n")
        self.assertEqual(cargo_rattle.wrap_example("#![allow(unused)]\nfn main() { tiny::add(); }\n", "tiny"),
                         "#![allow(unused)]\nextern crate tiny;\nfn main() { tiny::add(); }\n")
        self.assertEqual(cargo_rattle.wrap_example("let tinyer = 1;\n", "tiny"), "fn main() {\nlet tinyer = 1;\n}\n")


class Names(unittest.TestCase):
    def blocks(self, source):
        blocks, modules = cargo_rattle.scan_doc_comments(textwrap.dedent(source))
        return [(b.line, b.path) for b in blocks], modules

    def test_an_item_is_named_by_its_path(self):
        blocks, _ = self.blocks('''\
            //! The crate.
            /// A function.
            #[inline]
            pub fn add() {}
            /// A struct.
            pub struct Pair { /** x */ pub x: u32 }
            pub mod inner {
                //! The module.
                /// Deep.
                pub const fn twice() {}
                /// An impl.
                impl Pair {
                    /// A method.
                    pub fn new() {}
                }
                impl<T: Into<u8>> Trait for Wrapper<T> where T: Copy {
                    /// A method of a trait impl.
                    fn go() {}
                }
            }
            /// After the block.
            fn last() {}
            ''')
        self.assertEqual(blocks, [
            (1, ()), (2, ("add",)), (5, ("Pair",)), (8, ("inner",)), (9, ("inner", "twice")),
            (11, ("inner", "Pair")), (13, ("inner", "Pair", "new")),
            (17, ("inner", "Wrapper", "go")), (21, ("last",))])

    def test_braces_in_strings_and_comments_do_not_move_the_path(self):
        blocks, _ = self.blocks('''\
            pub mod a {
                fn f() { let s = "}"; let c = '}'; /* } */ } // }
                /// Still in a.
                fn g() {}
            }
            ''')
        self.assertEqual(blocks, [(3, ("a", "g"))])

    def test_a_module_declared_in_a_file_is_found(self):
        _, modules = self.blocks('''\
            mod one;
            pub mod two;
            mod inline {
                mod three;
            }
            ''')
        self.assertEqual(modules, [((), "one"), ((), "two"), (("inline",), "three")])

    def test_a_raw_name_is_read_without_its_mark(self):
        blocks, modules = self.blocks('''\
            mod r#match;
            pub(crate) mod r#plain ;
            mod r#loop {
                mod r#in;
                /// Deep.
                pub fn r#move() {}
            }
            ''')
        self.assertEqual(modules, [((), "match"), ((), "plain"), (("loop",), "in")])
        self.assertEqual(blocks, [(5, ("loop", "move"))])

    def test_a_test_is_named_like_rustdoc_names_it(self):
        test = cargo_rattle.DocTest("c", "src/lib.rt", 5, ("inner", "twice"), set(), "")
        self.assertEqual(test.name, "src/lib.rt - inner::twice (line 5)")
        test = cargo_rattle.DocTest("c", "src/lib.rt", 1, (), set(), "")
        self.assertEqual(test.name, "src/lib.rt - (line 1)")


def write(folder, files):
    for name, text in files.items():
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")


MANIFEST = '{"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": ".", "deps": ["std"]}}}'


class Collect(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.package = Path(self._dir.name).resolve() / "tiny"

    def test_examples_in_a_nested_module_file_are_found_with_their_path(self):
        write(self.package, {"Rattle.json": MANIFEST,
                             "src/lib.rt": "//! ```\n//! let a = 1;\n//! ```\npub mod outer;\n",
                             "src/outer.rt": "pub mod deep;\n/// ```\n/// let b = 2;\n/// ```\npub fn f() {}\n",
                             "src/outer/deep.rt": "/// ```\n/// let c = 3;\n/// ```\npub fn g() {}\n"})
        names = [t.name for t in cargo_rattle.collect_doc_tests(self.package)["tiny"]]
        self.assertEqual(names, ["src/lib.rt - (line 1)", "src/outer.rt - outer::f (line 2)",
                                 "src/outer/deep.rt - outer::deep::g (line 1)"])

    def test_the_examples_of_a_module_with_a_raw_name_are_found_in_its_file(self):
        write(self.package, {"Rattle.json": MANIFEST,
                             "src/lib.rt": "pub mod r#match;\nmod r#type {\n    pub mod r#loop;\n}\n",
                             "src/match.rt": "/// ```\n/// let a = 1;\n/// ```\npub fn r#move() {}\n"
                                             "impl r#box {\n    /// ```\n    /// let c = 3;\n    /// ```\n    fn g() {}\n}\n",
                             "src/type/loop.rt": "/// ```\n/// let b = 2;\n/// ```\npub fn f() {}\n"})
        names = [t.name for t in cargo_rattle.collect_doc_tests(self.package)["tiny"]]
        self.assertEqual(names, ["src/match.rt - match::move (line 1)", "src/match.rt - match::box::g (line 6)",
                                 "src/type/loop.rt - type::loop::f (line 1)"])

    def test_the_children_of_a_module_are_in_the_folder_with_its_name(self):
        """The files are those that `rattle contract-list` names for the same crates."""
        example = "/// ```\n/// let a = 1;\n/// ```\npub fn f() {}\n"
        for name, file, folder in (("r#mod", "mod.rt", "mod"), ("r#mod", "mod.rs", "mod"), ("r#type", "type.rt", "type"),
                                   ("main", "main.rs", "main"), ("a", "a.rt", "a"), ("a", "a/mod.rs", "a")):
            with self.subTest(module=name, file=file), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp).resolve() / "tiny"
                write(package, {"Rattle.json": MANIFEST, "src/lib.rt": "pub mod %s;\n" % name,
                                "src/%s/deep.rt" % folder: example, "src/deep.rt": example, "src/a/mod.rt": example,
                                "src/" + file: "pub mod deep;\n"})
                self.assertEqual([t.name for t in cargo_rattle.collect_doc_tests(package)["tiny"]],
                                 ["src/%s/deep.rt - %s::deep::f (line 1)" % (folder, name.removeprefix("r#"))])

    def test_a_module_line_that_leads_back_to_a_file_does_not_read_it_again(self):
        """The compiler refuses such a crate, but the examples are looked for before it runs."""
        example = "//! ```\n//! let a = 1;\n//! ```\n"
        cases = {"itself": {"src/lib.rt": example + "mod lib;\n"},
                 "a module that names itself": {"src/lib.rt": example + "mod outer;\n",
                                                "src/outer/mod.rs": example + "mod r#mod;\nmod mod;\n"},
                 "in an inline module": {"src/lib.rt": example + "mod lib;\nmod a {\n    mod b;\n}\n",
                                         "src/a/b.rt": example}}
        plain = cargo_rattle.scan_doc_comments
        for name, files in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp).resolve() / "tiny"
                write(package, {"Rattle.json": MANIFEST, **files})
                calls = []

                def scan(text):
                    calls.append(text)
                    self.assertLess(len(calls), 50, "the same files are read again and again")
                    return plain(text)

                with mock.patch.object(cargo_rattle, "scan_doc_comments", scan):
                    found = [t.file for t in cargo_rattle.collect_doc_tests(package)["tiny"]]
                self.assertEqual(sorted(found), sorted(files))

    def test_examples_in_a_module_with_a_raw_name_are_found(self):
        example = "/// ```\n/// let a = 1;\n/// ```\npub fn f() {}\n"
        write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": "pub mod r#loop;\npub mod r#plain;\n",
                             "src/loop.rt": "pub mod r#in;\n" + example, "src/loop/in.rt": example,
                             "src/plain/mod.rs": example})
        names = [t.name for t in cargo_rattle.collect_doc_tests(self.package)["tiny"]]
        self.assertEqual(names, ["src/loop.rt - loop::f (line 2)", "src/loop/in.rt - loop::in::f (line 1)",
                                 "src/plain/mod.rs - plain::f (line 1)"])

    def test_an_example_on_the_first_line_behind_a_byte_order_mark_is_the_one_that_is_run(self):
        """Without its opening fence the closing one opened an example with nothing in it, which passes."""
        write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": "\ufeff//! ```\n//! assert_eq!(1, 2);\n//! ```\n"})
        (test,) = cargo_rattle.collect_doc_tests(self.package)["tiny"]
        self.assertEqual((test.line, test.code), (1, "assert_eq!(1, 2);\n"))

    def test_a_package_without_examples_has_no_tests(self):
        write(self.package, {"Rattle.json": MANIFEST,
                             "src/lib.rt": "/// No example here.\n/// ```text\n/// x\n/// ```\npub fn f() {}\n"})
        self.assertEqual(cargo_rattle.collect_doc_tests(self.package), {"tiny": []})

    def test_a_crate_without_a_library_root_is_left_out(self):
        write(self.package, {"Rattle.json": MANIFEST, "src/main.rt": "/// ```\n/// 1\n/// ```\nfn main() {}\n"})
        self.assertEqual(cargo_rattle.collect_doc_tests(self.package), {})


# The stand-in for `rattle build ... --output OUT ... app=EXAMPLE,...`. The example's text says
# what happens: `COMPILE_ERROR` fails the build, `PANIC` makes a program that ends with the status
# of a panic (132), `FAIL` one that ends with 1, `HANG` one that never ends. It records what it
# built in $FAKE_LOG.
FAKE_COMPILER = """#!/bin/sh
[ "$1" = build ] || exit 2
# A NUL after each argument and one more after each build.
printf '%s\\0' "$@" "" >> "$FAKE_LOG.args"
out=""; example=""
while [ $# -gt 0 ]; do
  case "$1" in
    --output) out="$2"; shift ;;
    app=*) example="${1#app=}"; example="${example%%,*}" ;;
  esac
  shift
done
echo "build $example" >> "$FAKE_LOG"
cat "$example" >> "$FAKE_LOG.src"
if grep -q COMPILE_ERROR "$example"; then echo "error: the stand-in refuses this"; exit 1; fi
if grep -q NO_ROOM "$example"; then echo "error: can't write x: No space left on device (os error 28)"; exit 101; fi
if grep -q COMPILER_CRASH "$example"; then printf 'half a word \\033[2J\\n'; kill -SEGV $$; fi
status=0
grep -q PANIC "$example" && status=132
grep -q FAIL "$example" && status=1
printf '#!/bin/sh\\necho "run %s" >> "$FAKE_LOG"\\npwd >> "$FAKE_LOG.cwd"\\necho "output of the example"\\nexit %s\\n' "$example" "$status" > "$out"
chmod +x "$out"
"""


@unittest.skipIf(sys.platform == "win32", "the stand-in for the compiler is a shell script")
class Running(unittest.TestCase):
    def setUp(self):
        self.enterContext(interface_package())
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        base = Path(self._dir.name).resolve()
        self.package = base / "tiny"
        self.compiler = base / "compiler"
        (self.compiler / "std").mkdir(parents=True)
        for lib in ("core", "alloc", "std"):
            (self.compiler / "std" / (lib + ".rti")).write_text("")
        rattle = self.compiler / "rattle"
        rattle.write_text(FAKE_COMPILER)
        rattle.chmod(rattle.stat().st_mode | stat.S_IXUSR)
        self.log = base / "log"
        self.log.write_text("")
        os.environ["FAKE_LOG"] = str(self.log)
        self.addCleanup(os.environ.pop, "FAKE_LOG", None)

    def lib(self, *examples):
        """A package whose docs hold these examples: (fence info, code) each."""
        text = "".join("/// ```%s\n/// %s\n/// ```\npub fn f%d() {}\n" % (info, code, i)
                       for i, (info, code) in enumerate(examples))
        write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": text})

    def run_doc(self, *argv):
        with _cwd(self.package):
            return run_cargo_rattle("test", "--doc", "--compiler", str(self.compiler), *argv)

    def calls(self):
        return self.log.read_text().splitlines()

    def test_an_example_is_built_and_run_and_reported(self):
        self.lib(("", "assert!(true);"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 0, out)
        self.assertIn("   Doc-tests tiny", out)
        self.assertIn("running 1 doc test\n", out)
        self.assertIn("test src/lib.rt - f0 (line 1) ... ok", out)
        self.assertIn("test result: ok. 1 passed; 0 failed; 0 ignored; 0 filtered out", out)
        self.assertEqual([c.split()[0] for c in self.calls()], ["build", "run"])

    def test_the_example_is_wrapped_in_main(self):
        self.lib(("", "let x = 1;"))
        self.run_doc()
        self.assertEqual(Path(str(self.log) + ".src").read_text(), "fn main() {\nlet x = 1;\n}\n")

    def test_a_failing_example_is_reported_with_its_output_and_exits_101(self):
        self.lib(("", "FAIL"), ("", "assert!(true);"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("test src/lib.rt - f0 (line 1) ... FAILED", out)
        self.assertIn("test src/lib.rt - f1 (line 5) ... ok", out)
        self.assertIn("---- src/lib.rt - f0 (line 1) stdout ----", out)
        self.assertIn("output of the example", out)
        self.assertIn("test result: FAILED. 1 passed; 1 failed; 0 ignored", out)

    def test_an_example_that_does_not_compile_fails_with_the_compiler_output(self):
        self.lib(("", "COMPILE_ERROR"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("the example did not compile", out)
        self.assertIn("error: the stand-in refuses this", out)

    def test_ignore_builds_nothing(self):
        self.lib(("ignore", "COMPILE_ERROR"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 0, out)
        self.assertIn("src/lib.rt - f0 (line 1) ... ignored", out)
        self.assertIn("0 passed; 0 failed; 1 ignored", out)
        self.assertEqual(self.calls(), [])

    def test_no_run_builds_and_never_runs(self):
        self.lib(("no_run", "FAIL"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 0, out)
        self.assertEqual([c.split()[0] for c in self.calls()], ["build"])

    def test_no_run_still_fails_when_the_example_does_not_compile(self):
        self.lib(("no_run", "COMPILE_ERROR"))
        self.assertEqual(self.run_doc()[0], 101)

    def test_should_panic_passes_on_a_panic_and_fails_on_anything_else(self):
        self.lib(("should_panic", "PANIC"), ("should_panic", "FAIL"), ("should_panic", "ok"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("f0 (line 1) ... ok", out)
        self.assertIn("f1 (line 5) ... FAILED", out)
        self.assertIn("f2 (line 9) ... FAILED", out)
        self.assertIn("did not panic as expected (status 1)", out)

    def test_a_panic_fails_an_ordinary_example(self):
        self.lib(("", "PANIC"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("the example panicked (status 132)", out)

    def test_a_compiler_that_crashes_is_no_refusal_and_says_so(self):
        self.lib(("compile_fail", "COMPILER_CRASH"), ("", "COMPILER_CRASH"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("test src/lib.rt - f0 (line 1) ... FAILED", out)  # it refused nothing
        self.assertIn("test src/lib.rt - f1 (line 5) ... FAILED", out)
        self.assertEqual(out.count("the compiler crashed (signal: 11, SIGSEGV)"), 2)
        self.assertNotIn("the example did not compile", out)
        self.assertIn("half a word \ufffd[2J", out)  # what the compiler said, with no escape sequence in it

    def test_compile_fail_needs_a_build_that_fails_and_never_runs(self):
        self.lib(("compile_fail", "COMPILE_ERROR"), ("compile_fail", "fine"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("f0 (line 1) ... ok", out)
        self.assertIn("f1 (line 5) ... FAILED", out)
        self.assertIn("marked `compile_fail`, and it compiled", out)
        self.assertNotIn("run", [c.split()[0] for c in self.calls()])

    def test_compile_fail_does_not_hold_for_a_compiler_that_had_no_room(self):
        self.lib(("compile_fail", "NO_ROOM"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101, out)
        self.assertIn("f0 (line 1) ... FAILED", out)
        self.assertIn("the compiler gave no answer on the example", out)
        self.assertIn("The disk is full", out)

    def test_a_filter_keeps_the_tests_whose_name_has_it(self):
        self.lib(("", "assert!(true);"), ("", "assert!(true);"))
        code, out, _ = self.run_doc("f1")
        self.assertEqual(code, 0, out)
        self.assertIn("running 1 doc test", out)
        self.assertNotIn("f0", out)
        self.assertIn("1 passed; 0 failed; 0 ignored; 1 filtered out", out)

    def test_a_package_with_no_examples_says_so_and_needs_no_compiler(self):
        write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": "/// Plain.\npub fn f() {}\n"})
        with _cwd(self.package):
            code, out, _ = run_cargo_rattle("test", "--doc")
        self.assertEqual(code, 0)
        self.assertIn("no doc tests in", out)
        self.assertNotIn("Doc-tests", out)

    def test_examples_without_a_compiler_are_refused_and_nothing_is_said_to_pass(self):
        self.lib(("", "assert!(true);"))
        self.addCleanup(os.environ.update, dict(os.environ))
        os.environ.pop("RATTLE_COMPILER", None)
        with _cwd(self.package), no_compiler_to_find():
            code, out, err = run_cargo_rattle("test", "--doc")
        self.assertEqual(code, 1)
        self.assertIn("no compiler to run them", err)
        self.assertNotIn("passed", out)

    def test_a_folder_that_is_not_a_compiler_is_refused(self):
        self.lib(("", "assert!(true);"))
        with _cwd(self.package):
            code, _, err = run_cargo_rattle("test", "--doc", "--compiler", str(self.package))
        self.assertEqual(code, 1)
        self.assertIn("has no `rattle` and no `std/std.rti`", err)

    def test_the_compiler_is_found_as_build_finds_it(self):
        """On PATH; and `--compiler` names its folder or its program."""
        self.lib(("", "assert!(true);"))
        on_path = os.pathsep.join([str(self.compiler), os.environ["PATH"]])
        with _cwd(self.package), no_compiler_to_find():
            for path, option in ((on_path, []), (os.environ["PATH"], ["--compiler", str(self.compiler / "rattle")])):
                with self.subTest(option=option), mock.patch.dict(os.environ, {"PATH": path}):
                    code, out, err = run_cargo_rattle("test", "--doc", *option)
                    self.assertEqual(code, 0, out + err)
                    self.assertIn("test result: ok. 1 passed", out)

    def test_outside_a_package_it_refuses(self):
        with tempfile.TemporaryDirectory() as bare:
            with _cwd(Path(bare).resolve()):
                code, _, err = run_cargo_rattle("test", "--doc")
        self.assertEqual(code, 1)
        self.assertIn("no Rattle.json", err)

    def test_manifest_path_names_the_package_whose_examples_run(self):
        """From the folder above it, and from another package that has examples too. They run in its folder."""
        self.lib(("", "FAIL"))
        other = self.package.parent / "other"
        write(other, {"Rattle.json": MANIFEST.replace("tiny", "other"),
                      "src/lib.rt": "/// ```\n/// 1\n/// ```\npub fn g() {}\n"})
        for folder in (self.package.parent, other):
            with self.subTest(folder=folder.name), _cwd(folder):
                code, out, err = run_cargo_rattle("test", "--doc", "--compiler", str(self.compiler),
                                                  "--manifest-path", str(self.package / "Rattle.json"))
                self.assertEqual(code, 101, out + err)
                self.assertIn("test src/lib.rt - f0 (line 1) ... FAILED", out)
                self.assertNotIn("Doc-tests other", out)
        self.assertEqual(set(Path(str(self.log) + ".cwd").read_text().splitlines()), {str(self.package)})

    def test_unchecked_leaves_the_checks_out_of_the_examples_too(self):
        """The note said that they were left out, and the examples kept them."""
        self.lib(("", "assert!(true);"))
        for more, there in (((), 0), (("--unchecked",), 1)):
            with self.subTest(more):
                code, _, err = self.run_doc(*more)
                self.assertEqual(code, 0, err)
                command = Path(str(self.log) + ".args").read_text().split("\0\0")[-2].split("\0")
                self.assertEqual((command.count("--unchecked"), err.count("note: `--unchecked` left the checks")), (there, there))

    def test_the_folder_of_target_dir_holds_what_the_examples_unpack(self):
        """They unpacked each package into the `target` of the project, and were refused with --offline."""
        base = self.package.parent
        write(base / "low", {"Rattle.json": MANIFEST.replace("tiny", "low"), "src/lib.rt": "pub fn g() {}\n"})
        with _cwd(base):
            archive = base / cargo_rattle.pack_folder(base / "low")[0]
        entry = {"version": "0.1.0", "url": archive.as_uri(), "sha256": cargo_rattle.sha256_file(archive)}
        self.lib(("", "assert!(true);"))
        manifest = json.loads(MANIFEST)
        manifest["crates"]["tiny"]["deps"].append("low")
        write(self.package, {"Rattle.json": json.dumps(dict(manifest, packages={"low": entry}))})
        code, out, err = self.run_doc("--target-dir", str(base / "out"))
        self.assertEqual(code, 0, out + err)
        self.assertFalse((self.package / "target").exists())
        self.assertTrue(list((base / "out").rglob("lib.rt")))

    def test_a_source_that_is_not_utf_8_is_named(self):
        """Its examples are looked for before a compiler reads it."""
        for file in ("part.rt", "lib.rt"):
            with self.subTest(file):
                write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": "mod part;\n", "src/part.rt": "pub fn f() {}\n"})
                (self.package / "src" / file).write_bytes("// caf\xe9\n".encode("latin-1"))
                code, out, err = self.run_doc()
                self.assertEqual((code, out), (1, ""), err)
                self.assertIn("cargo rattle: %s is not UTF-8 text" % (self.package / "src" / file), err)
                self.assertIn("save it as UTF-8, then run this again", err)

    def test_a_manifest_path_that_leads_nowhere_is_refused(self):
        self.lib(("", "assert!(true);"))
        with _cwd(self.package):
            code, out, err = run_cargo_rattle("test", "--doc", "--manifest-path", "gone/Rattle.json")
        self.assertEqual(code, 1, out)
        self.assertIn("--manifest-path has to be a Rattle.json that exists, not gone/Rattle.json", err)

    def test_a_crate_that_needs_a_crate_from_elsewhere_is_refused(self):
        write(self.package, {"Rattle.json": '{"name": "tiny", "version": "0.1.0", "crates": '
                             '{"tiny": {"path": ".", "deps": ["std", "ascii"]}}}',
                             "src/lib.rt": "/// ```\n/// 1\n/// ```\nfn f() {}\n"})
        code, _, err = self.run_doc()
        self.assertEqual(code, 1)
        self.assertIn("depends on ascii", err)

    def test_invalid_crates_container_is_refused_before_any_doc_test_runs(self):
        for label, value in (("null", "null"), ("list", "[]"),
                             ("text", '"tiny"'), ("number", "5"), ("bool", "true")):
            with self.subTest(container=label):
                self.lib(("", "assert!(true);"))
                text = '{"name": "tiny", "version": "0.1.0", "crates": %s}' % value
                write(self.package, {"Rattle.json": text})
                self.log.write_text("")
                code, out, err = self.run_doc()
                self.assertEqual((code, out), (1, ""), err)
                self.assertIn("`crates` of", err)
                self.assertIn("has to be an object with at least one crate", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.calls(), [])

    def test_invalid_crate_entries_are_refused_before_any_doc_test_runs(self):
        doc_lib = "/// ```\n/// assert!(true);\n/// ```\npub fn f() {}\n"
        for label, crates, files, where, detail in (
                ("number", '{"tiny": 5}', {"src/lib.rt": doc_lib},
                 "the crate `tiny` of", "has to be an object, named"),
                ("null", '{"tiny": null}', {"src/lib.rt": doc_lib},
                 "the crate `tiny` of", "has to be an object, named"),
                ("list", '{"tiny": []}', {"src/lib.rt": doc_lib},
                 "the crate `tiny` of", "has to be an object, named"),
                ("text", '{"tiny": "tiny"}', {"src/lib.rt": doc_lib},
                 "the crate `tiny` of", "has to be an object, named"),
                ("bad name", '{"Bad": {"path": ".", "deps": ["std"]}}', {"src/lib.rt": doc_lib},
                 "the crate `Bad` of", "has to be an object, named"),
                ("no root", '{"tiny": {"path": ".", "deps": ["std"]}}',
                 {"src/other.rt": "pub fn f() {}\n"},
                 "the crate `tiny` of", "has no src/main.rt and no src/lib.rt in")):
            with self.subTest(entry=label):
                shutil.rmtree(self.package, ignore_errors=True)
                write(self.package, {"Rattle.json": '{"name": "tiny", "version": "0.1.0", '
                                                   '"crates": %s}' % crates, **files})
                self.log.write_text("")
                code, out, err = self.run_doc()
                self.assertEqual((code, out), (1, ""), err)
                self.assertIn(where, err)
                self.assertIn(detail, err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.calls(), [])

    def test_a_list_of_dependencies_that_is_none_is_refused_without_a_traceback(self):
        for value in ("5", '"std"', '["std", 5]', "null"):
            with self.subTest(value=value):
                write(self.package, {"Rattle.json": MANIFEST.replace('"deps": ["std"]', '"deps": %s' % value),
                                     "src/lib.rt": "/// ```\n/// assert!(true);\n/// ```\npub fn f() {}\n",
                                     "benches/fib.rt": "fn main() {}\n"})
                code, out, err = self.run_doc()
                self.assertEqual((code, out), (1, ""), err)
                self.assertIn("`deps` of the crate `tiny`", err)
                self.assertNotIn("Traceback", err)

    def test_the_other_crates_of_the_package_are_built_first(self):
        write(self.package, {
            "Rattle.json": '{"name": "tiny", "version": "0.1.0", "crates": {'
                           '"tiny": {"path": "tiny", "deps": ["std", "tiny_base"]},'
                           '"tiny_base": {"path": "base", "deps": ["std"]}}}',
            "tiny/src/lib.rt": "/// ```\n/// 1\n/// ```\nfn f() {}\n",
            "base/src/lib.rt": "/// ```\n/// 2\n/// ```\nfn g() {}\n"})
        with tempfile.TemporaryDirectory(prefix="doc examples Ω ") as temp, mock.patch.object(tempfile, "tempdir", temp):
            code, out, _ = self.run_doc()
        self.assertEqual(code, 0, out)
        self.assertIn("   Doc-tests tiny\n", out)
        self.assertIn("   Doc-tests tiny_base\n", out)
        builds = [build.split("\0") for build in self.log.with_name("log.args").read_text().split("\0\0")]
        tiny = "tiny=%s,core,alloc,std,tiny_base" % (self.package / "tiny/src/lib.rt")
        base = "tiny_base=%s,core,alloc,std" % (self.package / "base/src/lib.rt")
        matches = [args for args in builds if tiny in args]
        self.assertEqual(len(matches), 1)
        first = matches[0]
        self.assertIn(base, first)
        self.assertLess(first.index(base), first.index(tiny))
        output = Path(first[first.index("--output") + 1])
        self.assertRegex(output.name, r"^example\d+\.bin$")
        self.assertIn("app=%s,core,std,tiny,tiny_base" % output.with_suffix(".rt"), first)


class AfterTheTargets(unittest.TestCase):
    """The doc tests come after the Bazel tests, as in `cargo test`, and only if those passed."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = Path(self._dir.name).resolve() / "tiny"
        write(self.root, {"MODULE.bazel": 'module(name = "tiny")\n', "Rattle.json": MANIFEST,
                          "src/lib.rt": "/// ```\n/// 1\n/// ```\nfn f() {}\n"})
        self._run_bazel = cargo_rattle.run_bazel
        self.addCleanup(setattr, cargo_rattle, "run_bazel", self._run_bazel)
        self.bazel_status = 0

        def fake(args, cwd, capture=False):
            if args[0] == "query":
                return 0, "//:t\n"
            if args[0] == "info":
                return 0, str(Path(self._dir.name) / "logs") + "\n"
            return self.bazel_status, ""
        cargo_rattle.run_bazel = fake
        log = Path(self._dir.name) / "logs" / "t" / "test.log"
        log.parent.mkdir(parents=True)
        log.write_text("1 passed, 0 failed\n")

    def test_without_a_compiler_the_run_is_refused_and_no_doc_leaves_them_out(self):
        self.addCleanup(os.environ.update, dict(os.environ))
        os.environ.pop("RATTLE_COMPILER", None)
        with _cwd(self.root), no_compiler_to_find():
            code, out, err = run_cargo_rattle("test")
            self.assertEqual(code, 1)
            self.assertIn("no compiler to run them", err)
            code, out, _ = run_cargo_rattle("test", "--no-doc")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Doc-tests", out)

    def test_a_failed_target_stops_before_the_doc_tests(self):
        self.bazel_status = 3
        with _cwd(self.root):
            code, out, _ = run_cargo_rattle("test")
        self.assertEqual(code, 101)
        self.assertNotIn("Doc-tests", out)


@unittest.skipIf(sys.platform == "win32", "the stand-in for the compiler is a shell script")
class InABazelModule(unittest.TestCase):
    """`test --doc` in a Bazel module runs the examples of the package that you are in, and needs no Bazel. The module
    here has test targets that pass, and the stand-in for Bazel keeps every call."""

    lib, run_doc, calls = Running.lib, Running.run_doc, Running.calls

    def setUp(self):
        Running.setUp(self)
        self.module = self.package.parent
        write(self.module, {"MODULE.bazel": 'module(name = "demo")\n'})
        self.bazel = FakeBazel(self.module, logs={target: log_text(1, 0) for target in TARGETS})
        patch = mock.patch.object(cargo_rattle, "run_bazel", self.bazel)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_examples_run_and_no_target_does(self):
        self.lib(("", "assert!(true);"), ("", "FAIL"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101, out)
        self.assertIn("test src/lib.rt - f0 (line 1) ... ok", out)
        self.assertIn("test src/lib.rt - f1 (line 5) ... FAILED", out)
        self.assertIn("test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 filtered out", out)
        code, out, _ = self.run_doc("f0")
        self.assertEqual(code, 0, out)
        self.assertIn("test result: ok. 1 passed; 0 failed; 0 ignored; 1 filtered out", out)
        self.assertEqual(self.bazel.calls, [])

    def test_a_list_or_a_refusal_runs_nothing(self):
        self.lib(("", "assert!(true);"), ("", "FAIL"))
        code, out, _ = self.run_doc("--", "--list")
        self.assertEqual((code, out), (0, "src/lib.rt - f0 (line 1): test\nsrc/lib.rt - f1 (line 5): test\n\n"
                                          "2 tests, 0 benchmarks\n"))
        for words, said in ((("--no-run",), "--doc takes no --no-run"),
                            (("--", "--ignored"), "the doc tests take no --ignored"),
                            (("--", "--exact", "f0"), "the doc tests take no --exact"),
                            (("--", "--skip=f1"), "the doc tests take no --skip"),
                            (("--locked",), "--locked needs Rattle.lock.json")):
            with self.subTest(words=words):
                code, _, err = self.run_doc(*words)
                self.assertEqual(code, 1, err)
                self.assertIn(said, err)
        self.assertEqual((self.calls(), self.bazel.calls), ([], []))

    def test_a_folder_of_the_module_that_is_in_no_package_is_refused(self):
        with _cwd(self.module):
            code, _, err = run_cargo_rattle("test", "--doc")
        self.assertEqual(code, 1)
        self.assertIn("doc tests belong to a package", err)
        self.assertEqual(self.bazel.calls, [])

    def test_a_malformed_manifest_is_refused_before_bazel_runs(self):
        write(self.package, {"Rattle.json": MANIFEST.replace('"deps": ["std"]', '"deps": 5')})
        with _cwd(self.package):
            code, _, err = run_cargo_rattle("test")
        self.assertEqual(code, 1, err)
        self.assertIn("`deps` of the crate `tiny`", err)
        self.assertEqual(self.bazel.calls, [])


REAL = os.environ.get("RATTLE_COMPILER")


@unittest.skipUnless(REAL and sys.platform.startswith(("linux", "win32")),
                     "needs $RATTLE_COMPILER, a compiler package for this system (rattle and std/)")
class WithTheRealCompiler(unittest.TestCase):
    """Real builds and runs: every example is compiled by `rattle` and its program is run."""

    LIB = textwrap.dedent('''\
        //! The crate.
        //!
        //! ```
        //! assert_eq!(tiny::add(1, 2), 3);
        //! ```

        /// Adds.
        ///
        /// ```
        /// use tiny::add;
        /// # let hidden = 40;
        /// assert_eq!(add(hidden, 2), 42);
        /// ```
        ///
        /// ```should_panic
        /// assert_eq!(tiny::add(1, 1), 3);
        /// ```
        ///
        /// ```no_run
        /// loop {}
        /// ```
        ///
        /// ```ignore
        /// this is not even Rattle
        /// ```
        ///
        /// ```compile_fail
        /// let x: u32 = "text";
        /// ```
        ///
        /// ```text
        /// not code
        /// ```
        pub fn add(a: u32, b: u32) -> u32 {
            a + b
        }

        pub mod inner {
            /// ```
            /// assert_eq!(tiny::inner::twice(2), 4);
            /// ```
            pub fn twice(a: u32) -> u32 {
                a * 2
            }
        }
        ''')

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.package = Path(self._dir.name).resolve() / "tiny"
        write(self.package, {"Rattle.json": MANIFEST})
        (self.package / "src").mkdir()
        (self.package / "src" / "lib.rt").write_text(self.LIB)

    def run_doc(self):
        with _cwd(self.package):
            return run_cargo_rattle("test", "--doc", "--compiler", REAL, "-j", "4")

    def test_each_example_is_built_and_run(self):
        code, out, err = self.run_doc()
        self.assertEqual(code, 0, out + err)
        self.assertIn("src/lib.rt - (line 3) ... ok", out)
        self.assertIn("src/lib.rt - add (line 9) ... ok", out)
        self.assertIn("src/lib.rt - add (line 15) ... ok", out)
        self.assertIn("src/lib.rt - add (line 19) ... ok", out)
        self.assertIn("src/lib.rt - add (line 23) ... ignored", out)
        self.assertIn("src/lib.rt - add (line 27) ... ok", out)
        self.assertIn("src/lib.rt - inner::twice (line 39) ... ok", out)
        self.assertIn("test result: ok. 6 passed; 0 failed; 1 ignored; 0 filtered out", out)

    def test_a_wrong_example_fails_and_exits_101(self):
        (self.package / "src" / "lib.rt").write_text(
            self.LIB.replace("assert_eq!(tiny::inner::twice(2), 4);",
                             "assert_eq!(tiny::inner::twice(2), 5);"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("src/lib.rt - inner::twice (line 39) ... FAILED", out)
        self.assertIn("test result: FAILED. 5 passed; 1 failed; 1 ignored", out)


if __name__ == "__main__":
    unittest.main()
