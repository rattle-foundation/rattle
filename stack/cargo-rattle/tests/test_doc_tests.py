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
import time
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_vendor import make_archive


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

    def test_a_line_without_a_blank_after_its_slashes_has_part_in_the_shared_indent(self):
        """The lines share no indent then, so four blanks are an indented code block. The examples are those of rustdoc 1.100."""
        for docs, lines in ((("    ```", "~~~", " b();"), [2]), (("  ```", "```", "   ```"), [1, 3]), ((" ```", "a();", " ```"), [1]),
                            ((" # H", "   ```", "```", "   ```"), [2, 4])):
            with self.subTest(docs):
                blocks, _modules = cargo_rattle.scan_doc_comments("".join("///%s\n" % line for line in docs) + "fn f() {}\n")
                self.assertEqual([line for line, _flags, _code in cargo_rattle.fenced_examples(blocks[0])], lines)

    def test_a_long_run_of_backticks_that_opens_no_fence_is_read_once(self):
        start = time.process_time()
        self.assertIsNone(cargo_rattle._FENCE.match("`" * 400000 + " a `"))  # tried at each length of the run, it takes half a minute
        self.assertLess(time.process_time() - start, 4)

    def test_the_lines_of_an_example_in_a_list_item_are_those_of_rustdoc(self):
        for lines, wanted in (
                (["- a", "  ```", "  b();", "", "  c();", "  ```"], [(2, "b();\n\nc();\n")]),  # a blank line ends no item
                (["- a", "  ```", "  b();", "      ```", "  c();", "  ```"], [(2, "b();\n    ```\nc();\n")]),
                (["- a", "", "   ```", "  b();", "     c();", "   ```"], [(3, "b();\n  c();\n")]),
                (["-\ta", "\t```", "\tb();", "\t```"], [(2, "b();\n")]),
                (["- - ```", "    b();", "    ```"], [(1, "b();\n")]),
                (["1234567890. a", "", "            ```", "            b();", "            ```"], []),
                (["- a", "", "      - ```", "        b();"], []),
                (["- a", "", "      b();", "text", "    ```", "    c();", "    ```"], []),
                (["- a", "", "      b();", "```", "c();", "```"], [(4, "c();\n")])):
            with self.subTest(lines=lines):
                found = examples("".join("/// %s\n" % line for line in lines) + "pub fn f() {}\n")
                self.assertEqual([(line, code) for line, _, code in found], wanted)

    def test_a_closing_fence_can_be_longer_than_the_opening_one(self):
        self.assertEqual([(line, code) for line, _, code in examples("/// ```\n/// a();\n/// `````\n/// text\npub fn f() {}\n")], [(1, "a();\n")])

    def test_a_fence_has_three_marks_or_more_and_ends_with_as_many(self):
        for lines, wanted in ((["``", "a();", "``"], []), (["~~", "a();", "~~"], []),
                              (["~~~~", "a();", "~~~", "b();", "~~~~"], [(1, "a();\n~~~\nb();\n")])):
            with self.subTest(lines):
                found = examples("".join("/// %s\n" % line for line in lines) + "pub fn f() {}\n")
                self.assertEqual([(line, code) for line, _, code in found], wanted)

    def test_a_tab_after_a_blank_ends_at_the_next_fourth_column(self):
        found = examples("/// 1.  ```\n///  \ta();\n///     ```\npub fn f() {}\n")
        self.assertEqual([(line, code) for line, _, code in found], [(1, "a();\n")])

    def test_a_tab_is_taken_away_by_its_columns(self):
        """The lines are those of rustdoc 1.100."""
        for lines, wanted in (
                (["- ```", "  let s = r\"", "\tx", "\t\ty", "  \tz", "    \tw", "\t\";", "  ```"],
                 "let s = r\"\n  x\n  \ty\n\tz\n  \tw\n  \";\n"),
                (["1.  ```", "\tb();", "\t\tc();", "      \td();", "    ```"], "b();\n\tc();\n  \td();\n"),
                (["-\t```", "\tb();", "\t  c();", "\t\td();", "\t```"], "b();\n  c();\n\td();\n"),
                (["1.  - ```", "\t\tb();", "      ```"], "  b();\n"),
                (["```", "\tb();", "  \tc();", "```"], "\tb();\n  \tc();\n"),
                (["  ```", "  b();", " c();", "", "d();", "  ```"], "b();\nc();\n\nd();\n")):
            with self.subTest(lines=lines):
                found = cargo_rattle.fenced_examples(cargo_rattle.scan_doc_comments(
                    "".join("/// %s\n" % line for line in lines) + "fn f() {}\n")[0][0])
                self.assertEqual([code for _, _, code in found], [wanted])

    def test_a_fence_in_a_list_item_is_an_example(self):
        found = examples('''\
            /// - A bullet:
            ///   ```
            ///   if a {
            ///       b();
            ///   }
            ///   ```
            ///   - and one below it
            ///
            ///     10) and one more
            ///
            ///         ~~~no_run
            ///         let c = 1;
            ///         ~~~
            /// 10. A number whose text goes
            /// on at the margin:
            ///     ```
            ///     let d = 1;
            ///     ```
            /// + ```
            ///   let e = 1;
            ///   ```
            fn f() {}
            ''')
        self.assertEqual(found, [
            (2, set(), "if a {\n    b();\n}\n"), (11, {"no_run"}, "let c = 1;\n"),
            (16, set(), "let d = 1;\n"), (19, set(), "let e = 1;\n")])

    def test_a_list_item_starts_and_ends_where_markdown_says(self):
        fence = ["```", "b();", "```"]
        for lines, indent, wanted in (
                # five blanks after the mark: the text of the item starts after the first, as an indented code block
                (["-     ```", "      b();", "      ```"], None, []),
                (["-    ```", "     b();", "     ```"], None, [1]),
                (["* a", ""], 4, [3]),
                (["* a", ""], 1, [3]),  # one less than the item's text: the item has ended
                (["*a", ""], 4, []),
                (["-     a", ""], 6, []),
                (["-     a", ""], 2, [3]),
                (["-     a", ""], 5, [3]),
                (["-    a", ""], 8, [3]),  # with four, where it is
                (["a", "-   b", ""], 7, [4]),  # and a bullet may start in the middle of a text
                (["a", "    ---", "10) b", ""], 4, []),  # four more than the text: no line below it, but text
                # a mark with nothing after it, and the text on the next line
                (["-"], 4, [2]),
                (["-"], 5, [2]),  # three from the item's text, which would start two after the margin
                (["10."], 6, [2]),
                (["-"], 6, []),
                (["-", ""], 5, []),  # a blank line right after it ends the item
                (["- a", "  - b", "", "  -", ""], 6, []),
                # in the middle of a text: an item with nothing in it doesn't start there, nor a number but 1
                (["a", "+"], 4, []),
                (["a", "10) b", ""], 4, []),
                (["a", "1) b", ""], 5, [4]),
                (["- a", "  2. b", ""], 5, [4]),
                (["1. a", "2. b", ""], 5, [4]),
                (["a", "", "10) b", ""], 4, [5]),
                (["a", "0. b", ""], 5, []),
                (["123456789. a", ""], 11, [3]),  # a number has nine digits at most, and only those of ASCII
                (["1234567890. a", ""], 12, []),
                (["\u0661. a", ""], 5, []),
                (["\uff11. a", ""], 5, []),
                (["- a", "10) b", ""], 7, [4]),  # no text to interrupt: the first item has ended
                (["- a", "      - b", "  c", ""], 8, []),
                (["- a", "      - b", "c", ""], 5, [5]),
                # a line of marks is a rule or makes a heading, and no list
                (["- - -"], 5, []),
                (["a", "-"], 5, []),
                (["a", "-", "10) b"], 4, [4]),
                (["a", "===", "10) b"], 4, [4]),
                (["a", "---", "10) b"], 4, [4]),
                (["a", "--", "10) b"], 4, [4]),
                (["a", "___", "10) b"], 4, [4]),
                (["a", "__", "10) b"], 4, []),
                (["a", "___x", "10) b"], 4, []),
                (["2. b", "***"], 4, []),
                (["---", "-"], 5, [3]),
                (["-", "==="], 4, []),
                (["- - -", "===", "     ===", "-"], 5, []),
                (["-", "***", "", "2. b"], None, []),
                (["```", "", "```", "2. b"], 6, [1, 5]),  # nor does an example go on with a text
                # a heading or a quote ends the item before it, and is no text that a list would interrupt
                (["# Steps", "10. b"], 4, [3]),
                (["###### a", "10. b"], 4, [3]),
                (["####### a", "10. b"], 4, []),
                (["#", "10. b"], 4, [3]),
                (["#a", "10. b"], 4, []),
                (["- a", "# Steps"], 5, []),
                (["> q", "10. b"], 4, [3]),
                (["- a", "> q"], 5, [])):
            with self.subTest(lines=lines, indent=indent):
                doc = lines + ([] if indent is None else [" " * indent + line for line in fence])
                found = examples("".join("/// %s\n" % line for line in doc) + "pub fn f() {}\n")
                self.assertEqual([line for line, _, _ in found], wanted)

    def test_a_fence_that_is_not_closed_ends_with_its_list_item(self):
        found = examples('''\
            /// - One:
            ///   ```text
            ///   not code
            ///
            /// Two:
            /// ```
            /// let a = 1;
            /// ```
            /// ```
            /// let b = 2;
            fn f() {}
            ''')
        self.assertEqual(found, [(6, set(), "let a = 1;\n"), (9, set(), "let b = 2;\n")])  # or with the docs
        found = examples("/// -    a\n///\n///      ```\n/// \tf();\n/// ```\n/// g();\n/// ```\nfn f() {}\n")
        self.assertEqual([code for _, _, code in found], ["\n", "g();\n"])  # a tab is four columns, and the item's text at five

    def test_four_slashes_are_no_docs(self):
        self.assertEqual(cargo_rattle.scan_doc_comments("//// a\nfn f() {}\n")[0], [])

    def test_what_only_looks_like_a_fence_hides_no_example_after_it(self):
        for shown in ("///     ```text", "/// - a\n///\n///       ~~~~~", "/// ```a ``` b```"):
            source = "/// Text.\n///\n%s\n///\n/// End.\n/// ```\n/// a();\n/// ```\nfn f() {}\n" % shown
            found = [code for _, _, code in examples(source)]
            self.assertEqual(found, ["a();\n"], shown)


class Wrapper(unittest.TestCase):
    def test_a_body_goes_into_main(self):
        self.assertEqual(cargo_rattle.wrap_example("let a = 1;\n"), "fn main() {\nlet a = 1;\n}\n")

    def test_a_program_with_main_is_kept(self):
        code = "fn main() {\n    let a = 1;\n}\n"
        self.assertEqual(cargo_rattle.wrap_example(code), code)

    def test_inner_attributes_and_extern_crate_go_above_main(self):
        wrapped = cargo_rattle.wrap_example("#![allow(unused)]\nextern crate x;\nlet a = 1;\n")
        self.assertEqual(wrapped, "#![allow(unused)]\nextern crate x;\nfn main() {\nlet a = 1;\n}\n")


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
                impl<'a> Trait for &'a pin mut Pair {
                    /// A method for a reference.
                    fn went() {}
                }
            }
            /// After the block.
            fn last() {}
            ''')
        self.assertEqual(blocks, [
            (1, ()), (2, ("add",)), (5, ("Pair",)), (8, ("inner",)), (9, ("inner", "twice")),
            (11, ("inner", "Pair")), (13, ("inner", "Pair", "new")),
            (17, ("inner", "Wrapper", "go")),
            (21, ("inner", "Pair", "went")), (25, ("last",))])

    def test_braces_in_strings_and_comments_do_not_move_the_path(self):
        blocks, _ = self.blocks('''\
            pub mod a {
                fn f() { let s = "}"; let c = '}'; /* } */ } // }
                /// Still in a.
                fn g() {}
            }
            ''')
        self.assertEqual(blocks, [(3, ("a", "g"))])

    def test_a_comment_of_antt_hides_no_docs(self):
        """AnTT's comments are `--` and `{- -}`. A quote or a brace in one is text, and so it is in a name in `« »`."""
        for comment in ('a -- the delimiter is ".', "a -- isn't {", "a --", 'a --" {', "a --' \"", '----- a "', '-- see "src/*.rt', "(a)-- {", "a;-- {", "(-- {\n)", "{-- {\n}", "{a}-- {", "⦃-- {\na⦄",
                        "a,-- {", "a.-- {", "a@-- {", '"a"-- {', "«a»-- {", "⦃a⦄-- {", '{- " { {- " -} -}', '{-" -}', "{-' { -}", '{-- " --}',
                        "{-\n  { -} a -- {", 'a « " { »', "«a» « { »"):
            for before in ("fn f() -> u8\n    ensures {\n    %s\n    }\n{ 0 }", "ghost a = {\n    %s\n};", "fn f() { prove! {\n    %s\n    } }",
                           "struct S { a: &'static b::C, ghost d: {\n    %s\n    } }", 'extern "C" fn f() ensures {\n    %s\n    } { }',
                           "const A: fn(u8) = loop { break |a: u8| ensures {\n    %s\n    } { } };"):
                with self.subTest(comment=comment, before=before):
                    text = "mod m {\n" + before % comment + "\n/// Docs.\nfn g() {}\n}\nconst A: &str = \"a\";\n"
                    self.assertEqual(self.blocks(text)[0], [(text.count("\n") - 3, ("m", "g"))])

    def test_the_place_of_what_is_after_a_comment_of_antt_stays(self):
        self.assertEqual(cargo_rattle._blank("a -- b\nc {- d\ne -} f « g » h", antt=True), "a     \nc     \n     f       h")

    def test_a_minus_sign_in_code_starts_no_comment(self):
        for code in ("a --1", "a --b", "a - -1", "{-1}", "{ -1 }", "{-b}", "{-(1)}", "{-{ 1 }}", "{--1}", "m!(--1)", "a-- - 1", "a---1"):
            with self.subTest(code):
                self.assertEqual(cargo_rattle._blank(code + " } -}", antt=True), code + " } -}")
        for text, wanted in (('"a -- b {- c" -}', '"           " -}'), ('r#"a -- " {- b"# -}', "                 -}"), ("// a -- b\n-}", "         \n-}"),
                             ("/* {- */ -}", "         -}"), ('"« " »', '"  " »'), ("'-'- 1", "   - 1")):
            with self.subTest(text):
                self.assertEqual(cargo_rattle._blank(text, antt=True), wanted)

    def test_a_mark_that_nothing_closes_hides_no_docs(self):
        for mark in ("{- 1}", "« ", '-->"', "a {- {- -}"):
            with self.subTest(mark):
                self.assertEqual(self.blocks(mark + "\n/// Docs.\nfn g() {}\n")[0], [(2, ("g",))])
        self.assertEqual(cargo_rattle._blank("« a\nb »", antt=True), "« a\nb »")  # a name ends with its line
        self.assertEqual(cargo_rattle._blank('{- 1}\na -- "', antt=True), "{- 1}\na     ")  # the other comments are still found
        self.assertEqual(cargo_rattle._blank('« a -- " b', antt=True), "« a       ")
        self.assertEqual(cargo_rattle._blank('a -1 «"» b {-1} «"»', antt=True), "a -1     b {-1}    ")

    def test_a_line_of_names_that_nothing_closes_is_read_once(self):
        """Else a line of 80,000 `«` takes half a minute."""
        asked, real = [], cargo_rattle._ANTT_COMMENT

        class Counting:
            def match(self, text, at):
                asked.append(at)
                return real.match(text, at)
        with mock.patch.object(cargo_rattle, "_ANTT_COMMENT", Counting()):
            self.assertEqual(cargo_rattle._blank("«" * 50 + "\n«a {» «\n«b }»", antt=True), "«" * 50 + "\n      «\n     ")
            self.assertEqual(asked, [0, 51, 57, 59])
            asked.clear()
            self.assertEqual(cargo_rattle._blank("a\n" + "«" * 50, antt=True), "a\n" + "«" * 50)  # the last line, with no end
        self.assertEqual(asked, [2])

    def test_a_first_line_is_an_attribute_if_only_blanks_and_comments_stand_before_its_bracket(self):
        for line in ("#![x]", "#! [x]", "#!/* c */[x]", "#! /* a */ /* b* */\t[x]", "#!/**/[x]", "#!// c\n[x]"):
            with self.subTest(line):
                self.assertIn("[x]", cargo_rattle._blank(line + "\nfn f() {}"))
        for line in ("#!/usr/bin/env -S run \"", "#!/* c */ run [x]", "#!/** docs */[x]", "#!/*! docs */[x]", "#!/* open [x]"):
            with self.subTest(line):
                self.assertEqual(cargo_rattle._blank(line + "\nfn f() {}"), " " * len(line) + "\nfn f() {}")

    def test_a_file_of_rust_has_no_antt(self):
        for code in ("a -- b", "{- a -}", "« a »"):
            self.assertEqual(cargo_rattle._blank(code), code)

    def test_docs_below_unusual_antt_are_found(self):
        docs = "/// ```\n/// f();\n/// ```\nfn g() {}\n"
        for name, text in (("CRLF", "ghost a = {\r\nb -- \"\r\n};\r\n" + docs.replace("\n", "\r\n")), ("BOM", "\ufeffghost a = {\nb -- \"\n};\n" + docs),
                           ("NUL", "ghost a = {\n\0 -- \"\n};\n" + docs),
                           ("comments", "ghost a = {" + "{-" * 4000 + "\"" + "-}" * 4000 + "};\n" + docs)):
            with self.subTest(name):
                blocks, _modules = cargo_rattle.scan_doc_comments(text)
                self.assertEqual([(b.path, [e[2].strip() for e in cargo_rattle.fenced_examples(b)]) for b in blocks], [(("g",), ["f();"])])

    def test_a_blank_line_has_no_part_in_the_indent_that_all_lines_share(self):
        self.assertEqual([(line, code) for line, _, code in examples("///     ```\n///     a();\n///\n///     ```\nfn f() {}\n")], [(1, "a();\n\n")])
        self.assertEqual(examples("///\n///\nfn f() {}\n"), [])

    def test_a_blank_that_is_no_space_is_text(self):
        """Its lines are those of rustdoc 1.100."""
        for text, wanted in (("/// \u00a0```\n/// a();\n/// ```\n/// b();\n/// ```\n", [(3, "b();\n")]),
                             ("/// ```\n/// a();\n/// ```\u00a0\n/// b();\n/// ```\n", [(1, "a();\n```\u00a0\nb();\n")]),
                             ("/// \u00a0```\n/// \u00a0a();\n/// \u00a0```\n", []), ("/// ```\u00a0\n/// a();\n/// ```\n", []),
                             ("/// a\n/// \u00a0\n/// 2. ```\n///    b();\n///    ```\n", [(5, "\n")]),
                             ("///   a\n/// \u00a0\n///   2. ```\n///      b();\n///      ```\n", [(5, "\n")]),
                             ("/// - ```\n///   a();\n/// \u00a0\u00a0b();\n///   ```\n///   c();\n///   ```\n", [(1, "a();\n"), (4, "c();\n")])):
            with self.subTest(text):
                self.assertEqual([(line, code) for line, _, code in examples(text + "fn f() {}\n")], wanted)

    def test_a_mark_that_nothing_closes_is_searched_once(self):
        with mock.patch.object(cargo_rattle, "_ANTT_NESTED", mock.Mock(wraps=cargo_rattle._ANTT_NESTED)) as nested:
            cargo_rattle._blank("{- " * 5, antt=True)
        self.assertEqual(nested.search.call_count, 5)  # the first reads the four others and then the end

    def test_the_end_of_a_quote_that_nothing_closes_is_searched_once(self):
        class Text(str):
            read = 0

            def __getitem__(self, at):
                Text.read += 1
                return str.__getitem__(self, at)
        for quote in ("\"a\\", "'\\"):
            with self.subTest(quote):
                Text.read = 0
                self.assertEqual(cargo_rattle._blank(Text(quote * 1000)).count("\\"), 1000)
                self.assertLess(Text.read, 20 * 1000)  # a search for each reads more than 500000
        self.assertEqual(cargo_rattle._blank("\" '{'"), "     ")  # the other quote is searched on its own

    def test_a_quote_in_the_line_that_starts_a_script_hides_no_docs(self):
        for first in ('#!/usr/bin/env -S run "x', "\ufeff#!/opt/x \"", "#!/x/*", '#![doc = "x"]', '#! [doc = "x"]'):
            with self.subTest(first):
                blocks, modules = cargo_rattle.scan_doc_comments(first + "\n/// D.\nfn f() {}\nmod inner;\n")
                self.assertEqual(([(b.line, b.path) for b in blocks], modules), ([(2, ("f",))], [((), "inner")]))
        for first in ("#![x]", "#! [x]"):
            self.assertIn("extern", cargo_rattle._blank(first + ' extern "C" {}'))  # an attribute is code
        self.assertEqual(cargo_rattle._blank('#!/x "\nfn f'), " " * 6 + "\nfn f")  # each position stays
        self.assertEqual(cargo_rattle._blank('\ufeff#!/x "\nfn f'), " " * 7 + "\nfn f")

    def test_docs_in_the_first_line_count_after_a_byte_order_mark(self):
        text = "//! ```\n//! assert!(true);\n//! ```\n/// D.\nfn f() {}\n"
        for first in ("", "\ufeff"):
            with self.subTest(first):
                blocks, _ = cargo_rattle.scan_doc_comments(first + text)
                self.assertEqual([(b.line, b.path) for b in blocks], [(1, ()), (4, ("f",))])
                self.assertEqual([code for _, _, code in cargo_rattle.fenced_examples(blocks[0])], ["assert!(true);\n"])

    def test_a_string_over_several_lines_hides_no_docs_and_makes_none(self):
        for start, end in (('"', '"'), ('r#"', '"#')):
            blocks, modules = self.blocks('''\
                const HELP: &str = %s
                    list src/*.rt }
                    /// ```
                    mod shown;
                %s;
                /// Docs.
                fn g() {}
                mod real;
                ''' % (start, end))
            self.assertEqual(blocks, [(6, ("g",))], start)
            self.assertEqual(modules, [((), "real")], start)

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

    def test_a_module_line_that_leads_back_to_a_file_does_not_read_it_again(self):
        """The compiler refuses such a crate, but the examples are looked for before it runs."""
        example = "//! ```\n//! let a = 1;\n//! ```\n"
        cases = {"itself": {"src/lib.rt": example + "mod lib;\n"},
                 "a module that names itself": {"src/lib.rt": example + "mod outer;\n",
                                                "src/outer/mod.rt": example + "mod r#mod;\nmod mod;\n"},
                 "in an inline module": {"src/lib.rt": example + "mod lib;\nmod a {\n    mod b;\n}\n",
                                         "src/a/b.rt": example}}
        plain = cargo_rattle.scan_doc_comments
        for name, files in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp).resolve() / "tiny"
                write(package, {"Rattle.json": MANIFEST, **files})
                calls = []

                def scan(text, *more):
                    calls.append(text)
                    self.assertLess(len(calls), 50, "the same files are read again and again")
                    return plain(text, *more)

                with mock.patch.object(cargo_rattle, "scan_doc_comments", scan):
                    found = [t.file for t in cargo_rattle.collect_doc_tests(package)["tiny"]]
                self.assertEqual(sorted(found), sorted(files))

    def test_a_file_of_rust_is_read_without_the_comments_of_antt(self):
        """In Rust a `--` is two minus signs, and here a string starts after it."""
        code = "const A: i8 = 1 -- (b\"\n\"[0] as i8);\nmod checks;\n/// ```\n/// a();\n/// ```\npub fn f() {}\nconst B: &str = \"b\";\n"
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp).resolve() / "tiny"
            write(package, {"Rattle.json": MANIFEST, "src/lib.rt": "mod a;\n", "src/a.rs": code, "src/a/checks.rs": "/// ```\n/// b();\n/// ```\nfn g() {}\n"})
            self.assertEqual([t.name for t in cargo_rattle.collect_doc_tests(package)["tiny"]],
                             ["src/a.rs - a::f (line 4)", "src/a/checks.rs - a::checks::g (line 1)"])

    def test_examples_in_a_module_with_a_raw_name_are_found(self):
        example = "/// ```\n/// let a = 1;\n/// ```\npub fn f() {}\n"
        write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": "pub mod r#loop;\npub mod r#plain;\n",
                             "src/loop.rt": "pub mod r#in;\n" + example, "src/loop/in.rt": example,
                             "src/plain/mod.rt": example})
        names = [t.name for t in cargo_rattle.collect_doc_tests(self.package)["tiny"]]
        self.assertEqual(names, ["src/loop.rt - loop::f (line 2)", "src/loop/in.rt - loop::in::f (line 1)",
                                 "src/plain/mod.rt - plain::f (line 1)"])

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
all="$*"; out=""; example=""
while [ $# -gt 0 ]; do
  case "$1" in
    --output) out="$2"; shift ;;
    app=*) example="${1#app=}"; example="${example%%,*}" ;;
  esac
  shift
done
echo "build $example" >> "$FAKE_LOG"
echo "$all" >> "$FAKE_LOG.args"
cat "$example" >> "$FAKE_LOG.src"
if grep -q COMPILE_ERROR "$example"; then echo "error: the stand-in refuses this"; exit 1; fi
status=0
grep -q PANIC "$example" && status=132
grep -q FAIL "$example" && status=1
printf '#!/bin/sh\\necho "run %s" >> "$FAKE_LOG"\\necho "output of the example"\\nexit %s\\n' "$example" "$status" > "$out"
chmod +x "$out"
"""


@unittest.skipIf(sys.platform == "win32", "the stand-in for the compiler is a shell script")
class Running(unittest.TestCase):
    def setUp(self):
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

    def test_compile_fail_needs_a_build_that_fails_and_never_runs(self):
        self.lib(("compile_fail", "COMPILE_ERROR"), ("compile_fail", "fine"))
        code, out, _ = self.run_doc()
        self.assertEqual(code, 101)
        self.assertIn("f0 (line 1) ... ok", out)
        self.assertIn("f1 (line 5) ... FAILED", out)
        self.assertIn("marked `compile_fail`, and it compiled", out)
        self.assertNotIn("run", [c.split()[0] for c in self.calls()])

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
        with _cwd(self.package):
            code, out, err = run_cargo_rattle("test", "--doc")
        self.assertEqual(code, 1)
        self.assertIn("no compiler to run them", err)
        self.assertNotIn("passed", out)

    def with_an_archive(self, url=None):
        """The package needs `tally`, an archive that has to be fetched, and has a feature `round`."""
        self.lib(("", "assert!(true);"))
        archive, digest = make_archive(self.package.parent, "tally", "0.1.0")
        manifest = json.loads(MANIFEST)
        manifest["crates"]["tiny"]["deps"].append("tally")
        manifest["features"] = {"round": []}
        manifest["packages"] = {"tally": {"version": "0.1.0", "url": url or archive.as_uri(), "sha256": digest}}
        write(self.package, {"Rattle.json": json.dumps(manifest)})

    def test_a_downloaded_package_goes_into_the_target_folder_that_was_named(self):
        self.with_an_archive()
        elsewhere = self.package.parent / "elsewhere"
        elsewhere.mkdir()
        (self.package / "target").symlink_to(elsewhere)
        code, out, err = self.run_doc("--target-dir", "mine")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 passed", out)
        with _cwd(self.package.parent):  # and from another folder
            code, out, err = run_cargo_rattle("test", "--doc", "--compiler", str(self.compiler), "--manifest-path",
                                              "tiny/Rattle.json", "--target-dir", "tiny/mine")
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.package / "mine/packages/tally-0.1.0/Rattle.json").is_file())
        self.assertEqual(list(elsewhere.iterdir()), [])
        code, _, err = self.run_doc()  # a link that nobody named is refused as before
        self.assertEqual(code, 1)
        self.assertIn("target is a link", err)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_other_options_reach_a_package_with_packages_too(self):
        self.with_an_archive()
        for words, told in ((), True), (("--quiet",), False):
            code, out, err = self.run_doc(*words)
            self.assertEqual(code, 0, out + err)
            self.assertEqual("Downloading tally" in err, told, words)
            shutil.rmtree(self.package / "target")
        self.assertNotIn("--feature", Path(str(self.log) + ".args").read_text())
        for words in (("--features", "round"), ("--all-features",)):
            self.assertEqual(self.run_doc(*words)[0], 0)
            self.assertIn("--feature tiny/round", Path(str(self.log) + ".args").read_text().splitlines()[-1], words)
        with _cwd(self.package):
            self.assertEqual(run_cargo_rattle("lock")[0], 0)
        self.assertEqual(self.run_doc("--locked", "--jobs", "1")[0], 0)
        self.with_an_archive("https://example.invalid/tally.zip")
        shutil.rmtree(self.package / "target")
        code, _, err = self.run_doc("--offline")
        self.assertEqual(code, 1)
        self.assertIn("its archive is not here and --offline allows no download", err)

    def test_a_folder_that_is_not_a_compiler_is_refused(self):
        self.lib(("", "assert!(true);"))
        with _cwd(self.package):
            code, _, err = run_cargo_rattle("test", "--doc", "--compiler", str(self.package))
        self.assertEqual(code, 1)
        self.assertIn("has no `rattle` and `std/std.rti`", err)

    def test_outside_a_package_it_refuses(self):
        with tempfile.TemporaryDirectory() as bare:
            with _cwd(Path(bare).resolve()):
                code, _, err = run_cargo_rattle("test", "--doc")
        self.assertEqual(code, 1)
        self.assertIn("no Rattle.json", err)

    def test_a_crate_that_needs_a_crate_from_elsewhere_is_refused(self):
        write(self.package, {"Rattle.json": '{"name": "tiny", "version": "0.1.0", "crates": '
                             '{"tiny": {"path": ".", "deps": ["std", "ascii"]}}}',
                             "src/lib.rt": "/// ```\n/// 1\n/// ```\nfn f() {}\n"})
        code, _, err = self.run_doc()
        self.assertEqual(code, 1)
        self.assertIn("depends on ascii", err)

    def test_the_other_crates_of_the_package_are_built_first(self):
        write(self.package, {
            "Rattle.json": '{"name": "tiny", "version": "0.1.0", "crates": {'
                           '"tiny": {"path": "tiny", "deps": ["std", "tiny_base"]},'
                           '"tiny_base": {"path": "base", "deps": ["std"]}}}',
            "tiny/src/lib.rt": "/// ```\n/// 1\n/// ```\nfn f() {}\n",
            "base/src/lib.rt": "/// ```\n/// 2\n/// ```\nfn g() {}\n"})
        code, out, _ = self.run_doc()
        self.assertEqual(code, 0, out)
        self.assertIn("   Doc-tests tiny\n", out)
        self.assertIn("   Doc-tests tiny_base\n", out)
        args = Path(str(self.log) + ".args").read_text().splitlines()
        first = [a for a in args if "tiny/src/lib.rt" in a][0]
        self.assertLess(first.index("tiny_base=%s" % (self.package / "base" / "src" / "lib.rt")),
                        first.index("tiny=%s" % (self.package / "tiny" / "src" / "lib.rt")))
        self.assertIn("app=", first)
        self.assertRegex(first, r"app=\S+example\d+\.rt,core,std,tiny,tiny_base")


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
        with _cwd(self.root):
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


REAL = os.environ.get("RATTLE_COMPILER")


@unittest.skipUnless(REAL and sys.platform.startswith("linux"),
                     "set RATTLE_COMPILER to a compiler package (rattle and std/) to run these")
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
