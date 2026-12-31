# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle doc`: pages of a package's public items with their doc comments and contracts.

The compiler is the stand-in of test_build. Its lines are made here from the source, as the real one
writes them: where each function stands, its header, its clauses and whether it is public outside.
"""

import json
import shutil
import os
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from test_build import Base, Fake, write
from test_cargo_rattle import cargo_rattle
from test_prove import ProveBase

SOURCE = '''//! Counting that cannot go wrong.
//!
//! See [`add`] and [`Tally`]. Never <script>alert(1)</script>.

/// The sum of two counts that fit.
///
/// ```
/// # use tally::add;
/// assert!(add(1, 2) == 3);
/// ```
#[total]
pub fn add(a: u8, b: u8) -> u8
    requires fits { a as int + b as int < 256 }
{
    a + b
}

fn helper() {}

/// A running count.
pub struct Tally {
    /// How many were seen.
    pub seen: u64,
    inner: u8,
}

impl Tally {
    /// Counts one more, like [`Tally::count`] and [`Kind`].
    pub fn count(&mut self)
        requires { self.seen < 100 }
    {
        self.seen += 1;
    }
}

/// What a count can be.
pub enum Kind {
    Empty,
    Some(u8),
}

pub const LIMIT: u64 = 100;

mod hidden {
    /// Nobody outside sees it.
    pub struct Secret;
}

pub mod more {
    //! More of it.
    /// Twice.
    pub fn twice(x: u8) -> u8 { x + x }
}
'''


def function(name, path, header, exported=True, clauses=(), owner=None):
    """The line of one function of SOURCE, at the lines where it stands."""
    lines = SOURCE.split("\n")
    at = next(i for i, text in enumerate(lines) if header.split("(")[0] + "(" in text) + 1
    if lines[at - 2].startswith("#["):
        at -= 1
    end = at
    while not (lines[end - 1].rstrip().endswith("}") and len(lines[end - 1]) - len(lines[end - 1].lstrip())
               == len(lines[at - 1]) - len(lines[at - 1].lstrip())):
        end += 1
    return {"reason": "function", "version": 1, "name": name, "path": path,
            "at": {"file": "src/lib.rt", "line": at, "column": 1, "end_line": end, "end_column": 2},
            "header": header, "from_macro": False, "visibility": None if owner and owner["trait"] else
            "pub" if header.startswith("pub ") else "private", "owner": owner, "exported": exported, "test_only": False,
            "implementation": "written", "marks": ["total"] if name == "add" else [],
            "clauses": [{"kind": kind, "name": label, "starred": False, "text": text, "values": {},
                         "inherited": False} for kind, label, text in clauses],
            "contract_from": None, "clauses_complete": True}


def lines_of(crate="tally"):
    impl = {"kind": "impl", "type": crate + "::Tally", "trait": None}
    return [{"reason": "crate", "version": 1, "crate": crate, "files": []},
            function("add", crate + "::add", "pub fn add(a: u8, b: u8) -> u8",
                     clauses=[("requires", "fits", "a as int + b as int < 256")]),
            function("helper", crate + "::helper", "fn helper()", exported=False),
            function("count", crate + "::impl-Tally::count", "pub fn count(&mut self)",
                     clauses=[("requires", None, "self.seen < 100")], owner=impl),
            function("twice", crate + "::more::twice", "pub fn twice(x: u8) -> u8",
                     clauses=[("requires", None, "x < 128")]),
            {"reason": "contracts-finished", "version": 1}]


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids, self.links, self.tags, self.words = [], [], [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs.get("href"))

    def handle_data(self, data):
        self.words.append(data)


class Lister(Fake):
    """Writes for each crate the list of contracts that `lists` has for it."""

    def __init__(self):
        super().__init__()
        self.lists, self.refusal = {}, ""

    def __call__(self, command, cwd):
        if command[1] != "contract-list":
            return super().__call__(command, cwd)
        self.calls.append((list(command), Path(cwd)))
        if self.refusal:
            return 1, "", self.refusal
        lines = self.lists[command[command.index("--crate-name") + 1]]
        out = Path(cwd) / command[command.index("--output") + 1]
        out.write_bytes("".join(json.dumps(line) + "\n" for line in lines).encode("utf-8"))
        return 0, "", ""


class DocCase(Base):
    def setUp(self):
        super().setUp()
        self.fake = Lister()
        mock.patch.object(cargo_rattle, "run_compiler", self.fake).start()
        self.folder = self.tmp / "tally"
        (self.folder / "src").mkdir(parents=True)
        (self.folder / "Rattle.json").write_text(json.dumps(
            {"name": "tally", "version": "0.1.0", "crates": {"tally": {"path": ".", "deps": ["std"]}}}), encoding="utf-8")
        (self.folder / "src/lib.rt").write_text(SOURCE, encoding="utf-8")
        self.fake.lists["tally"] = lines_of()
        self.opened = []
        mock.patch("webbrowser.open", lambda url, *a, **k: self.opened.append(url) or True).start()

    def doc(self, *argv):
        return self.run_in(self.folder, "doc", "--compiler", str(self.compiler), *argv)

    def page(self, *argv):
        code, _, err = self.doc(*argv)
        self.assertEqual(code, 0, err)
        return (self.folder / "target/doc/tally.html").read_text(encoding="utf-8")


class DocPages(DocCase):
    def test_the_public_items_with_their_words_and_contracts(self):
        text = self.page()
        words = "".join(Page(text).words)
        for expected in ("Counting that cannot go wrong.", "The sum of two counts that fit.",
                         "#[total]", "pub fn add(a: u8, b: u8) -> u8", "requires fits { a as int + b as int < 256 }",
                         "A running count.", "How many were seen.", "pub seen: u64", "Counts one more",
                         "requires { self.seen < 100 }", "What a count can be.", "Some(u8)",
                         "pub const LIMIT: u64 = 100;", "More of it.", "Twice.", "assert!(add(1, 2) == 3);"):
            self.assertIn(expected, words)
        for absent in ("helper", "Secret", "inner: u8", "# use tally::add", "a + b\n"):
            self.assertNotIn(absent, words)

    def test_links_lead_to_items_of_the_page(self):
        page = Page(self.page())
        self.assertEqual(len(page.ids), len(set(page.ids)), page.ids)
        local = {link[1:] for link in page.links if link and link.startswith("#")}
        self.assertLessEqual(local, set(page.ids))
        for anchor in ("fn.add", "struct.Tally", "method.Tally::count", "enum.Kind", "fn.more::twice"):
            self.assertIn(anchor, page.ids)
            self.assertIn(anchor, local)

    def test_nothing_of_a_source_is_markup_and_nothing_is_fetched(self):
        text = self.page()
        page = Page(text)
        self.assertNotIn("script", page.tags)
        self.assertIn("<script>alert(1)</script>", "".join(page.words))
        self.assertEqual([l for l in page.links if not l.startswith(("#", "tally.html", "index.html"))], [])
        self.assertIsNone(re.search(r"(src|href)\s*=\s*\"https?:|@import|url\(", text))

    def test_no_heading_level_is_left_out(self):
        levels = [int(tag[1]) for tag in Page(self.page()).tags if re.fullmatch("h[1-6]", tag)]
        self.assertEqual(levels[0], 1)
        self.assertEqual([b for a, b in zip(levels, levels[1:]) if b > a + 1], [])

    def test_without_a_proof_no_page_says_proved(self):
        words = "".join(Page(self.page()).words)
        self.assertEqual(re.findall(r"(?<!Not )\bProved\b", words), [])
        self.assertIn("Not proved.", words)

    def test_a_contract_is_proved_only_as_status_says(self):
        states = {"add": "proved", "count": "unproved", "twice": "proved-up-to"}

        def report(project, target, *args, **kwargs):
            line = {name: next(f for f in lines_of() if f.get("name") == name)["at"] for name in states}
            return {"crates": [{"name": "tally", "functions": [
                {"name": "tally::" + name, "file": "src/lib.rt", "line": line[name]["line"] + (name == "add"),
                 "state": state, "up_to": ["funext"]} for name, state in states.items()]}]}

        with mock.patch.object(cargo_rattle, "status_report", report):
            words = "".join(Page(self.page()).words)
        sections = dict((name, words[words.index(header):words.index(header) + 250]) for name, header in
                        (("add", "pub fn add("), ("count", "pub fn count("), ("twice", "pub fn twice(")))
        self.assertIn("Proved.", sections["add"])
        self.assertIn("Not proved.", sections["count"])
        self.assertIn("Proved, assuming the axioms funext.", sections["twice"])

    def test_a_source_that_changes_meanwhile_writes_no_page(self):
        real = cargo_rattle.status_report

        def report(*args, **kwargs):
            (self.folder / "src/lib.rt").write_text(SOURCE + "// more\n", encoding="utf-8")
            return real(*args, **kwargs)

        with mock.patch.object(cargo_rattle, "status_report", report):
            code, _, err = self.doc()
        self.assertEqual(code, 1, err)
        self.assertIn("changed while the pages were written", err)
        self.assertFalse((self.folder / "target/doc/tally.html").exists())

    def test_open_only_when_asked(self):
        self.page()
        self.assertEqual(self.opened, [])
        self.page("--open")
        self.assertEqual(self.opened, [(self.folder.resolve() / "target/doc/tally.html").as_uri()])

    def test_the_index_names_each_crate(self):
        self.page()
        page = Page((self.folder / "target/doc/index.html").read_text(encoding="utf-8"))
        self.assertIn("tally.html", page.links)

    def test_a_refused_package_writes_nothing(self):
        self.fake.refusal = "error: no"
        code, _, _ = self.doc()
        self.assertEqual(code, 101)
        self.assertFalse((self.folder / "target/doc").exists())


MORE = '''
mod inner {
    /** Reads a count.
     *
     * Never fails, see [the sum](crate::add) and [the book](https://example.org/book).
     */
    pub fn decode(x: u8) -> u8 { x }
    pub struct Refused;
    /// Stays inside.
    pub fn unused() {}
}

pub use inner::{decode, Refused as Rejected};
pub use more::*;

pub trait Shout {
    fn shout(&self) -> u8;
}
impl Shout for bool { fn shout(&self) -> u8 { 1 } }
impl Shout for u8 { fn shout(&self) -> u8 { 2 } }
impl core::fmt::Display for Tally {
    fn fmt(&self, f: &mut F) -> R { done() }
}
'''


def more_line(name, path, needle, header, clauses=(), owner=None, source=SOURCE + MORE):
    """The line of a function of MORE, at the line that has NEEDLE."""
    at = source.split("\n").index(next(t for t in source.split("\n") if needle in t)) + 1
    return {"reason": "function", "version": 1, "name": name, "path": path,
            "at": {"file": "src/lib.rt", "line": at, "column": 1, "end_line": at, "end_column": 2},
            "header": header, "from_macro": False, "owner": owner, "exported": False, "test_only": False,
            "visibility": None if owner else "pub" if header.startswith("pub ") else "private",
            "implementation": "written", "marks": [], "contract_from": None, "clauses_complete": True,
            "clauses": [{"kind": kind, "name": label, "starred": False, "text": text, "values": {},
                         "inherited": False} for kind, label, text in clauses]}


def of(trait, type_):
    return {"kind": "impl" if type_ else "trait", "type": type_, "trait": trait}


class Reexports(DocCase):
    def setUp(self):
        super().setUp()
        (self.folder / "src/lib.rt").write_text(SOURCE + MORE, encoding="utf-8")
        display = "core::fmt::Display"
        self.fake.lists["tally"] = lines_of()[:-1] + [
            more_line("decode", "tally::inner::decode", "fn decode(", "pub fn decode(x: u8) -> u8",
                      clauses=[("ensures", None, "result == x")]),
            more_line("unused", "tally::inner::unused", "fn unused(", "pub fn unused()"),
            more_line("shout", "tally::Shout::shout", "fn shout(&self) -> u8;", "fn shout(&self) -> u8",
                      owner=of("tally::Shout", None)),
            more_line("shout", "tally::impl-Shout-for-u8::shout", "for u8", "fn shout(&self) -> u8",
                      owner=of("tally::Shout", "u8")),
            more_line("shout", "tally::impl-Shout-for-bool::shout", "for bool", "fn shout(&self) -> u8",
                      owner=of("tally::Shout", "bool")),
            more_line("fmt", "tally::impl-Display-for-Tally::fmt", "fn fmt(", "fn fmt(&self, f: &mut F) -> R",
                      owner=of(display, "tally::Tally")),
            {"reason": "contracts-finished", "version": 1}]

    def test_what_is_reexported_is_shown_where_it_is_reexported(self):
        text = self.page()
        page, words = Page(text), "".join(Page(text).words)
        for anchor in ("fn.decode", "struct.Rejected", "fn.twice", "fn.more::twice"):
            self.assertIn(anchor, page.ids)
        self.assertIn("ensures { result == x }", words)
        self.assertIn("Re-exported from tally::inner::Refused.", words)
        self.assertIn("Never fails, see the sum and the book (https://example.org/book).", words)
        self.assertIn('<a href="#fn.add">the sum</a>', text)
        self.assertEqual([link for link in page.links if "example" in link], [])
        self.assertNotIn("Stays inside.", words)

    def test_the_list_has_each_module_its_types_then_its_functions(self):
        text = self.page()
        nav = text[text.index("<nav"):text.index("</nav>")]
        names = [w for w in Page(nav).words if w.strip()]
        self.assertEqual(names, ["Tally", "Kind", "LIMIT", "Rejected", "Shout", "add", "decode", "twice",
                                 "more", "twice"])
        self.assertIn("Shout</code></a></li></ul><ul>", nav)
        self.assertEqual(self.page(), text)

    def test_the_types_of_a_module_stand_before_its_functions(self):
        ids = Page(self.page()).ids
        self.assertLess(ids.index("struct.Tally"), ids.index("fn.add"))
        self.assertLess(ids.index("trait.Shout"), ids.index("fn.add"))

    def test_what_a_trait_does_for_foreign_types_is_one_line(self):
        words = "".join(Page(self.page()).words)
        self.assertIn("Implemented for bool, u8.", words.replace("u8, bool.", "bool, u8."))
        self.assertEqual(words.count("fn shout(&self) -> u8"), 1)
        self.assertNotIn("fn fmt", words)

    def test_a_clause_is_one_line_that_keeps_its_indentation_when_it_wraps(self):
        self.assertIn('<span class="line" style="--n:4">    ensures { result == x }\n</span>', self.page())


class SeveralCrates(DocCase):
    def test_a_crate_of_the_package_that_is_reexported_and_one_called_index(self):
        (self.folder / "Rattle.json").write_text(json.dumps({"name": "tally", "version": "0.1.0", "crates": {
            "tally": {"path": ".", "deps": ["std", "index"]}, "index": {"path": "index", "deps": ["std"]}}}),
            encoding="utf-8")
        (self.folder / "index/src").mkdir(parents=True)
        (self.folder / "index/src/lib.rt").write_text("/// One part.\npub fn part() {}\n", encoding="utf-8")
        (self.folder / "src/lib.rt").write_text("pub use index::part;\n", encoding="utf-8")
        line = more_line("part", "index::part", "fn part(", "pub fn part()", source="/// One part.\npub fn part() {}\n")
        line["at"]["file"] = "index/src/lib.rt"
        self.fake.lists["index"] = [{"reason": "crate", "version": 1, "crate": "index", "files": []}, line,
                                    {"reason": "contracts-finished", "version": 1}]
        self.fake.lists["tally"] = [{"reason": "crate", "version": 1, "crate": "tally", "files": []},
                                    {"reason": "contracts-finished", "version": 1}]
        self.assertIn("One part.", self.page())
        out = self.folder / "target/doc"
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["index-crate.html", "index.html", "tally.html"])
        self.assertIn("index-crate.html", Page((out / "index.html").read_text(encoding="utf-8")).links)


class CratesThatAreGone(DocCase):
    def empty(self, name):
        self.fake.lists[name] = [{"reason": "crate", "version": 1, "crate": name, "files": []},
                                 {"reason": "contracts-finished", "version": 1}]

    def manifest(self, folder, name, *crates):
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0", "crates": {
            crate: {"path": "." if crate == name else crate, "deps": ["std"]} for crate in crates}}))
        for crate in crates:
            write(folder / ("." if crate == name else crate) / "src/lib.rt", "pub struct S;\n")
            self.empty(crate)

    def test_the_page_of_a_crate_that_is_gone_is_removed_and_no_other_file(self):
        self.manifest(self.folder, "tally", "tally", "part")
        self.page()
        out = self.folder / "target/doc"
        (out / "notes.html").write_text("<html>mine</html>", encoding="utf-8")
        (out / "part.txt").write_text("mine too", encoding="utf-8")
        self.manifest(self.folder, "tally", "tally")
        self.page()
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["index.html", "notes.html", "part.txt", "tally.html"])

    def test_a_folder_that_target_dir_names_keeps_every_page(self):
        """Several projects may share one: the crates of another are not gone."""
        shared = self.tmp / "shared"
        self.manifest(self.folder, "tally", "tally", "part")
        self.assertEqual(self.doc("--target-dir", str(shared))[0], 0)
        self.manifest(self.folder, "tally", "tally")
        self.assertEqual(self.doc("--target-dir", str(shared))[0], 0)
        self.assertTrue((shared / "doc/part.html").is_file())

    def test_a_workspace_keeps_the_pages_of_the_members_that_were_not_asked_for(self):
        ws = self.work / "ws"
        write(ws / "Rattle.json", json.dumps({"workspace": {"members": ["one", "two", "three"]}}))
        for name in ("one", "two", "three"):
            self.manifest(ws / name, name, name)
        doc = lambda *argv: self.run_in(ws, "doc", "--compiler", str(self.compiler), *argv)
        self.assertEqual(doc()[0], 0)
        out = ws.resolve() / "target/doc"
        self.assertEqual(doc("-p", "one", "-p", "two")[0], 0)
        self.assertTrue((out / "three.html").is_file())
        write(ws / "Rattle.json", json.dumps({"workspace": {"members": ["one", "two"]}}))
        shutil.rmtree(ws / "three")
        code, _, err = doc()
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["index.html", "one.html", "two.html"])


    def test_a_member_that_does_not_list_its_crates_keeps_every_page(self):
        """Which pages are its own is not known then, and this run was not asked about them."""
        ws = self.work / "ws"
        write(ws / "Rattle.json", json.dumps({"workspace": {"members": ["one", "two", "three"]}}))
        for name in ("one", "two", "three"):
            self.manifest(ws / name, name, name)
        write(ws / "two" / "rattle.toml", '[package]\nname = "two"\nversion = "0.1.0"\n')
        doc = lambda *argv: self.run_in(ws, "doc", "--compiler", str(self.compiler), *argv)
        self.assertEqual(doc()[0], 0)
        out = ws.resolve() / "target/doc"
        for listed in ({}, {"crates": {}}, {"crates": []}, {"crate": {"two": {"path": "."}}}):
            write(ws / "two" / "Rattle.json", json.dumps(dict({"name": "two", "version": "0.1.0"}, **listed)))
            code, _, err = doc("-p", "one", "-p", "three")
            self.assertEqual(code, 0, err)
            self.assertTrue((out / "two.html").is_file(), listed)
        write(ws / "two" / "Rattle.json", "{")
        self.assertNotEqual(doc("-p", "one", "-p", "three")[0], 0)
        self.assertTrue((out / "two.html").is_file())


class AWorkspace(DocCase):
    def test_the_members_share_one_folder_and_one_list_at_the_root(self):
        ws = self.work / "ws"
        write(ws / "Rattle.json", json.dumps({"workspace": {"members": ["one", "two"]}}))
        for name in ("one", "two"):
            write(ws / name / "src/lib.rt", "pub struct S;\n")
            write(ws / name / "Rattle.json", json.dumps(
                {"name": name, "version": "0.1.0", "crates": {name: {"path": ".", "deps": ["std"]}}}))
            self.fake.lists[name] = [{"reason": "crate", "version": 1, "crate": name, "files": []},
                                     {"reason": "contracts-finished", "version": 1}]
        code, _, err = self.run_in(ws, "doc", "--compiler", str(self.compiler), "--open")
        self.assertEqual(code, 0, err)
        out = ws.resolve() / "target/doc"
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["index.html", "one.html", "two.html"])
        self.assertEqual([l for l in Page((out / "index.html").read_text(encoding="utf-8")).links], ["one.html", "two.html"])
        self.assertEqual(self.opened, [(out / "index.html").as_uri()])


class AfterProveLib(ProveBase):
    """`prove --lib` leaves the programs out, and a page must not say otherwise."""

    def setUp(self):
        super().setUp()
        self.fake = Lister()
        mock.patch.object(cargo_rattle, "run_compiler", self.fake).start()
        # the functions that the compiler names: without a list nothing is proved
        names = mock.patch.object(cargo_rattle, "_named_functions", lambda theorem, pieces=False: ["kept", "main"])
        names.start()
        self.addCleanup(names.stop)  # later test modules read the real names
        self.folder = self.work / "app"
        write(self.folder / "Rattle.json", json.dumps(
            {"name": "app", "version": "0.1.0", "crates": {"app": {"path": ".", "deps": ["std"]}}}))
        for root, crate, name in (("lib.rt", "app", "kept"), ("main.rt", "app_main", "main")):
            write(self.folder / "src" / root, "pub fn %s()\n    requires { true }\n{\n}\n" % name)
            self.fake.lists[crate] = [
                {"reason": "crate", "version": 1, "crate": crate, "files": []},
                {"reason": "function", "version": 1, "name": name, "path": "%s::%s" % (crate, name),
                 "at": {"file": "src/" + root, "line": 1, "column": 1, "end_line": 4, "end_column": 2},
                 "header": "pub fn %s()" % name, "from_macro": False, "owner": None, "exported": True,
                 "visibility": "pub", "test_only": False, "implementation": "written", "marks": [],
                 "clauses": [{"kind": "requires", "name": None, "starred": False, "text": "true", "values": {},
                              "inherited": False}], "contract_from": None, "clauses_complete": True},
                {"reason": "contracts-finished", "version": 1}]

    def words(self, name):
        return "".join(Page((self.folder / "target/doc" / (name + ".html")).read_text(encoding="utf-8")).words)

    def test_a_program_that_the_last_prove_left_out_is_not_said_proved(self):
        for first in ((), ("--lib",)):  # also after a whole proof: the last one counts
            code, _, err = self.prove(self.folder, *first)
            self.assertEqual(code, 0, err)
        code, _, err = self.run_in(self.folder, "doc", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertIn("Proved for this library alone.", self.words("app"))
        self.assertIn("Not proved.", self.words("app_main"))
        self.assertEqual(re.findall(r"(?<!Not )\bProved\b", self.words("app_main")), [])


if __name__ == "__main__":
    unittest.main()
