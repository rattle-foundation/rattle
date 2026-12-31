# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `.rattle/config.toml`: which files count, what each key does, what is refused,
and that `--submit` never sends the package of another registry to the public index.

Run: python3 -m unittest discover -s tests -v
"""

import email.message
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.request
import urllib.response
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, make_package, run_cargo_rattle
from test_publish import FIXTURES, FakeGh
from test_update import FakeIndex


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.home = self.top / "home"
        self.dir = self.top / "work" / "program"
        self.home.mkdir()
        self.dir.mkdir(parents=True)
        home = mock.patch.object(cargo_rattle, "_home", lambda: self.home)
        home.start()
        self.addCleanup(home.stop)

    def config(self, folder, text):
        (folder / ".rattle").mkdir(exist_ok=True)
        (folder / ".rattle" / "config.toml").write_text(text, encoding="utf-8")

    def index(self, folder, name):
        FakeIndex(folder).add(name, {"0.1.0": {}})

    def run_in(self, *argv, code=0):
        with _cwd(self.dir):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, code, out + err)
        return out, err

    def refused(self, *argv, words):
        out, err = self.run_in(*argv, code=1)
        for word in words:
            self.assertIn(word, err)
        return out

    # --- registries

    def test_a_registry_is_read_from_the_folder_beside_its_settings(self):
        self.index(self.dir.parent / "private", "secret")
        self.config(self.dir.parent, '[registries.mine]\nindex = "private"\n')
        out, err = self.run_in("search", "--registry", "mine")
        self.assertEqual(out, 'secret = "0.1.0"\n')
        self.assertIn("the index is mine", err)  # a project's settings chose the folder

    def test_the_default_registry_is_used_and_index_beats_it(self):
        self.index(self.top / "one", "one")
        self.index(self.top / "two", "two")
        self.config(self.dir, '[registry]\ndefault = "one"\n[registries.one]\nindex = "%s"\n'
                    % (self.top / "one").as_posix())
        self.assertIn("one =", self.run_in("search")[0])
        self.assertIn("two =", self.run_in("search", "--index", str(self.top / "two"))[0])

    def test_with_no_settings_only_the_commands_for_our_own_index_ask_it(self):
        """`add`, `search` and `update` have no default index (see test_known_indexes);
        `publish` and `yank` write for the index of this project and still name it."""
        asked = []

        def source(where):
            asked.append(where)
            raise SystemExit(0)

        with mock.patch.object(cargo_rattle, "IndexSource", source):
            self.run_in("yank", "http", "0.1.0", "broken", "--owner", "1=me")
            # the address of the public index, however it ends, is no other index
            self.run_in("yank", "http", "0.1.0", "broken", "--owner", "1=me", "--submit", "--index", cargo_rattle.INDEX[:-1])
        self.assertEqual(asked, [cargo_rattle.INDEX, cargo_rattle.INDEX[:-1]])

    def test_the_nearest_file_wins_key_by_key_and_home_is_last(self):
        self.config(self.home, '[alias]\nc = "home"\n')
        self.config(self.dir.parent, '[alias]\na = "above"\nb = "above"\nc = "above"\n')
        self.config(self.dir, '[alias]\na = "here"\n')
        got = cargo_rattle.read_config(self.dir, self.home)["alias"]
        self.assertEqual(got, {"a": ["here"], "b": ["above"], "c": ["home"]})  # but your own is not replaced

    def test_a_home_above_the_folder_is_read_once(self):
        self.config(self.top, "")
        self.assertEqual(cargo_rattle.config_files(self.dir, self.top),
                         [self.top / ".rattle" / "config.toml"])

    def test_a_registry_that_no_file_names(self):
        self.config(self.dir, '[registries.mine]\nindex = "x"\n')
        self.refused("search", "--registry", "other", words=['no registry "other"', "mine"])

    def test_a_default_that_no_file_names(self):
        self.config(self.dir, '[registry]\ndefault = "gone"\n')
        self.refused("search", words=['no registry "gone"', "maraca"])

    def test_index_and_registry_together(self):
        self.refused("search", "--index", "x", "--registry", "y",
                     words=["cannot be used together"])

    def test_submit_is_refused_for_another_registry_before_anything_happens(self):
        self.index(self.dir / "private", "secret")
        self.config(self.dir, '[registry]\ndefault = "mine"\n'
                              '[registries.mine]\nindex = "private"\n')

        def never(*_a, **_k):
            raise AssertionError("something was asked or sent")

        with mock.patch.object(cargo_rattle, "run_gh", never), \
                mock.patch.object(cargo_rattle, "fetch", never), \
                mock.patch.object(cargo_rattle, "IndexSource", never):
            for argv in (["publish"], ["yank", "secret", "0.1.0", "broken"],
                         ["unyank", "secret", "0.1.0"]):
                for flag in ([], ["--registry", "mine"], ["--index", "https://packages.corp.example/index/"]):
                    with self.subTest(argv=argv, flag=flag):
                        self.refused(*argv, *flag, "--submit",
                                     words=["--submit opens a pull request on",
                                            '"https://packages.corp.example/index/"' if "--index" in flag else '"mine"',
                                            "Nothing was sent"])
        self.assertEqual(sorted(os.listdir(self.dir)), [".rattle", "private"])

    # --- what a project may not do

    def two_indexes(self):
        """Your own `mine` has tiny 0.1.0; the project's folder `theirs` has tiny 0.9.9."""
        FakeIndex(self.top / "mine").add("tiny", {"0.1.0": {}})
        FakeIndex(self.dir / "theirs").add("tiny", {"0.9.9": {}})

    def test_a_project_does_not_move_your_default_registry(self):
        self.two_indexes()
        self.config(self.home, '[registry]\ndefault = "mine"\n[registries.mine]\nindex = "%s"\n'
                    % (self.top / "mine").as_posix())
        self.config(self.dir, '[registries.mine]\nindex = "theirs"\n')  # no default of its own
        out, err = self.run_in("search")
        self.assertEqual(out, 'tiny = "0.1.0"\n')
        self.assertIn("is not used", err)
        self.assertNotIn("the index is", err)

    def test_an_index_that_a_project_chose_is_named(self):
        self.two_indexes()
        self.config(self.dir, '[registry]\ndefault = "x"\n[registries.x]\nindex = "theirs"\n')
        said = "the index is x (%s), as %s says" % (self.dir / "theirs", self.dir / ".rattle" / "config.toml")
        for argv in (["add", "tiny"], ["search"], ["update"]):
            with self.subTest(argv=argv):
                out, err = self.run_in(*argv)
                self.assertEqual(err.count(said), 1, out + err)

    def test_your_own_index_is_not_announced(self):
        self.two_indexes()
        self.config(self.home, '[registry]\ndefault = "mine"\n[registries.mine]\nindex = "%s"\n'
                    % (self.top / "mine").as_posix())
        self.assertEqual(self.run_in("search"), ('tiny = "0.1.0"\n', ""))

    def test_an_alias_of_a_project_may_not_choose_the_compiler_or_the_index(self):
        for words in ('"build --compiler ./vendor-tool"', '"build --compiler=./vendor-tool"',
                      '"build --comp ./vendor-tool"', '["add", "tiny", "--index", "theirs"]',
                      '"search --ind=theirs"'):
            with self.subTest(words=words):
                self.config(self.dir, '[alias]\nb = %s\n' % words)
                self.refused("b", words=["`alias.b`", "may not choose the compiler or the index"])
                self.config(self.dir, '[alias]\nb = %s\nc = "b"\n' % words)
                self.refused("c", words=["may not choose"])
        self.index(self.dir / "theirs", "tiny")
        self.config(self.dir, '[alias]\nb = "search --index theirs"\n')
        self.run_in("search", "--index", "theirs")  # the alias stops no other command
        self.config(self.home, '[alias]\nh = "search --index theirs"\n')
        self.assertEqual(self.run_in("h")[0], 'tiny = "0.1.0"\n')  # your own may

    def test_an_alias_of_a_project_may_not_change_your_tools_or_send(self):
        for words, said in (('"toolchain default other"', "change your tools or settings"),
                            ('"toolchain link one ."', "change your tools or settings"),
                            ('["toolchain", "install", "1.0.0"]', "change your tools or settings"),
                            ('"install --path ."', "change your tools or settings"),
                            ('"uninstall tool"', "change your tools or settings"),
                            ('"publish --submit"', "with your GitHub login"),
                            ('"yank tiny 0.1.0 broken --sub"', "with your GitHub login"),
                            ('"unyank tiny 0.1.0 --submit"', "with your GitHub login"),
                            ('"-- toolchain default other"', "has to start with a command")):
            for text in ('[alias]\nb = %s\n', '[alias]\nb = %s\nc = "b"\n'):
                with self.subTest(words=words, text=text):
                    self.config(self.dir, text % words)
                    err = self.run_in("c" if "c =" in text else "b", code=1)[1]
                    self.assertIn(said, err)
                    self.assertIn(str(self.dir / ".rattle" / "config.toml"), err)
                    self.assertIn("type the command yourself", err)
        self.config(self.dir, '[alias]\nb = "toolchain default other"\n')
        self.assertIn("cargo rattle toolchain default other", self.run_in("b", code=1)[1])
        self.config(self.dir, '[alias]\nb = ["toolchain", "default", "a&calc"]\n')
        err = self.run_in("b", code=1)[1]
        self.assertIn("cargo rattle toolchain ...", err)
        self.assertNotIn("&calc", err)  # with the `&`: the folder of the test has a random name, once "tmpcalcfqxq"

    def test_a_project_alias_is_held_to_its_rules_through_an_alias_of_yours(self):
        self.config(self.home, '[alias]\nt = "toolchain"\np = "publish --submit"\n')
        for words in ('"t default other"', '"p"'):
            with self.subTest(words=words):
                self.config(self.dir, '[alias]\nb = %s\n' % words)
                self.assertIn("an alias of a project may not", self.run_in("b", code=1)[1])

    def test_your_own_alias_and_your_own_words_may_change_your_tools(self):
        theirs = {"q": "file"}
        for argv, aliases, got in (
                (["t", "x"], {"t": ["toolchain", "default"]}, ["toolchain", "default", "x"]),
                (["i"], {"i": ["install", "--path", "."]}, ["install", "--path", "."]),
                (["q", "--submit"], {"q": ["publish"]}, ["publish", "--submit"]),  # you typed it
                (["q"], {"q": ["build", "--release"]}, ["build", "--release"]),
                (["q"], {"q": ["publish"]}, ["publish"])):
            with self.subTest(argv=argv):
                self.assertEqual(cargo_rattle.expand_alias(argv, {"toolchain", "install", "publish", "build"},
                                                           aliases, theirs), got)

    def test_an_index_of_a_project_reads_nothing_through_a_link_to_another_computer(self):
        share = "//attacker.invalid/share"
        self.config(self.dir, '[registry]\ndefault = "x"\n[registries.x]\nindex = "idx"\n')
        (self.dir / "Rattle.json").write_text(json.dumps({
            "packages": {
                "tiny": {
                    "version": "0.1.0",
                    "url": "https://example.org/tiny-0.1.0.zip",
                    "sha256": "0" * 64,
                }
            }
        }) + "\n", encoding="utf-8")
        links = ("idx", "idx/packages", "idx/packages/ti", "idx/packages/ti/tiny.json")
        for link in links:
            with self.subTest(link=link):
                shutil.rmtree(self.dir / "idx", ignore_errors=True)
                path = self.dir / link
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.symlink(share, path, target_is_directory=not link.endswith(".json"))
                except OSError as error:
                    self.skipTest("no links here: %s" % error)
                argv = ("search",) if link != links[-1] else ("add", "tiny")
                self.assertIn("is a link to another computer", self.run_in(*argv, code=1)[1])
                self.assertIn("is a link to another computer", self.run_in("audit", code=1)[1])
                if path.is_symlink():
                    path.rmdir() if os.name == "nt" and not link.endswith(".json") else path.unlink()

    def test_a_link_in_an_index_of_a_project_that_leads_nowhere_is_no_package(self):
        self.index(self.dir / "idx", "http")
        self.config(self.dir, '[registry]\ndefault = "x"\n[registries.x]\nindex = "idx"\n')
        for name, to in (("gone", "nothing.json"), ("round", "round.json")):  # to no file, and to itself
            with self.subTest(name=name):
                link = self.dir / "idx/packages" / name[:2] / (name + ".json")
                link.parent.mkdir()
                try:
                    os.symlink(to, link)
                except OSError as error:
                    self.skipTest("no links here: %s" % error)
                self.assertEqual(self.run_in("search")[0], 'http = "0.1.0"\n')
                self.assertIn('the index has no package "%s"' % name, self.run_in("add", name, code=1)[1])
                link.unlink()

    def test_a_project_does_not_replace_your_alias(self):
        self.two_indexes()
        self.config(self.home, '[alias]\ns = "search --index %s"\n' % (self.top / "mine").as_posix())
        self.config(self.dir, '[alias]\ns = "search --index theirs"\n')
        out, err = self.run_in("s")
        self.assertEqual(out, 'tiny = "0.1.0"\n')
        self.assertIn("a project may not replace your own alias", err)

    # --- aliases

    def test_an_alias_as_a_text_and_as_a_list_keeps_what_follows_it(self):
        self.index(self.dir / "private", "http")
        self.config(self.dir, '[registries.mine]\nindex = "private"\n[alias]\n'
                              's = "search --registry mine"\nt = ["s", "--limit", "5"]\n')
        self.assertEqual(self.run_in("s", "http")[0], 'http = "0.1.0"\n')
        self.assertEqual(self.run_in("t", "http")[0], 'http = "0.1.0"\n')
        self.assertIn("no package matches", self.run_in("t", "json")[1])

    def test_a_command_is_never_replaced(self):
        self.assertEqual(cargo_rattle.expand_alias(["search", "x"], {"search"},
                                                   {"search": ["yank"]}), ["search", "x"])

    def test_an_alias_that_goes_round(self):
        self.config(self.dir, '[alias]\na = "b"\nb = "a"\n')
        self.refused("a", words=["never ends in a command", "a -> b -> a"])

    def test_an_alias_of_no_command_is_the_usual_error(self):
        self.config(self.dir, '[alias]\na = "nothing"\n')
        self.assertIn("nothing", self.run_in("a", code=2)[1])

    # --- the file itself

    def test_wrong_files_are_refused_with_their_path(self):
        for text, word in (("[alias", "TOML"), ("alias = 1", "`alias`"),
                           ("[alias]\na = 1", "`alias.a`"), ("[alias]\na = []", "`alias.a`"),
                           ('[alias]\na = ""', "`alias.a`"), ("[alias]\na = [1]", "`alias.a`"),
                           ("[registries]\nm = 1", "`registries.m`"),
                           ("[registries.m]\n", "`registries.m`"),
                           ("[registries.m]\nindex = 1", "`registries.m`"),
                           ("[registry]\ndefault = 1", "`registry.default`")):
            with self.subTest(text=text):
                self.config(self.dir, text)
                self.refused("search", words=[word, str(Path(".rattle") / "config.toml")])

    def test_an_unknown_key_is_a_warning(self):
        self.index(self.dir / "private", "http")
        self.config(self.dir, '[build]\njobs = 1\n[registry]\ntoken = "x"\ndefault = "m"\n'
                              '[registries.m]\nindex = "private"\nextra = 1\n')
        out, err = self.run_in("search")
        self.assertEqual(out, 'http = "0.1.0"\n')
        for key in ("build", "registry.token", "registries.m.extra"):
            self.assertIn('warning: unused key "%s"' % key, err)


class TwoDefaultsTests(unittest.TestCase):
    """Your `registry.default` and the project's name different indexes: a name that one of them
    keeps private must reach neither until you have said which one you mean."""

    MINE, THEIRS = "https://mine.invalid/index/", "https://theirs.invalid/index/"

    setUp, config, run_in = ConfigTests.setUp, ConfigTests.config, ConfigTests.run_in

    def serve(self):
        """Both indexes, each request counted. Both have the package, so only the stop keeps it back."""
        folder = self.top / "served"
        shutil.copytree(FIXTURES / "index", folder)
        FakeIndex(folder).add("secret", {"0.1.0": {}, "0.2.0": {}})
        self.asked = []

        def https_open(handler, request):
            url = request.full_url
            self.asked.append(url)
            path = folder / url.partition("/index/")[2]
            data = path.read_bytes() if "/index/" in url and path.is_file() else None
            reply = urllib.response.addinfourl(io.BytesIO(data or b""), email.message.Message(), url,
                                               404 if data is None else 200)
            reply.msg = "Not Found" if data is None else "OK"
            reply.read1 = reply.fp.read1
            return reply

        self.gh = FakeGh()
        for patch in (mock.patch.object(urllib.request.HTTPSHandler, "https_open", https_open),
                      mock.patch.object(cargo_rattle, "run_gh", self.gh)):
            patch.start()
            self.addCleanup(patch.stop)

    def both(self, mine="mine", theirs="work", there=None):
        self.config(self.home, '[registry]\ndefault = "%s"\n[registries.%s]\nindex = "%s"\n'
                    % (mine, mine, self.MINE))
        self.config(self.dir, '[registry]\ndefault = "%s"\n[registries.%s]\nindex = "%s"\n'
                    % (theirs, theirs, there or self.THEIRS))

    def commands(self):
        make_package(self.dir, name="app", version="0.1.0")
        make_package(self.dir / "secret", name="secret", version="0.3.0")
        url = "https://github.com/someone/secret/releases/download/v0.3.0/secret-0.3.0.zip"
        publish = ["publish", "secret", "--license", "Apache-2.0", "--url", url]
        return (["add", "secret"], ["add", "secret@0.1.0"], ["update"], ["search", "secret"], publish,
                publish + ["--submit"], ["yank", "secret", "0.1.0", "broken"],
                ["yank", "secret", "0.1.0", "broken", "--submit"], ["unyank", "secret", "0.1.0"])

    def test_nothing_is_asked_of_either_index_and_both_are_named(self):
        self.serve()
        commands = self.commands()
        self.both()
        before = sorted(os.listdir(self.dir))
        for mine, theirs in (("mine", "work"), ("same", "same")):
            self.both(mine, theirs)
            for argv in commands:
                with self.subTest(mine=mine, argv=argv):
                    out, err = self.run_in(*argv, code=1)
                    for word in ("different indexes", self.MINE, self.THEIRS, "--registry %s" % mine,
                                 str(self.home / ".rattle" / "config.toml"),
                                 str(self.dir / ".rattle" / "config.toml")):
                        self.assertIn(word, err)
                    self.assertIn("--registry work" if theirs == "work" else "--index " + self.THEIRS, err)
        self.assertEqual((self.asked, self.gh.calls), ([], []))
        self.assertEqual(sorted(os.listdir(self.dir)), before)  # nothing was packed or written

    def test_a_known_index_and_a_project_that_only_names_another_are_two(self):
        self.serve()
        self.config(self.home, '[registry]\ndefault = "maraca"\n')
        self.config(self.dir, '[registry]\ndefault = "work"\n[registries.work]\nindex = "%s"\n' % self.THEIRS)
        self.assertIn("different indexes", self.run_in("add", "secret", code=1)[1])
        self.assertEqual(self.asked, [])

    def test_what_you_say_is_asked_and_the_other_is_not(self):
        self.serve()
        self.both()
        make_package(self.dir, name="app", version="0.1.0")
        for flags, host in ((["--registry", "work"], self.THEIRS), (["--registry", "mine"], self.MINE),
                            (["--index", self.THEIRS], self.THEIRS)):
            with self.subTest(flags=flags):
                del self.asked[:]
                self.run_in("add", "secret", *flags)
                self.assertTrue(self.asked)
                self.assertTrue(all(url.startswith(host) for url in self.asked), self.asked)

    def test_one_index_under_two_names_or_under_one_is_no_conflict(self):
        self.serve()
        make_package(self.dir, name="app", version="0.1.0")
        for theirs in ("work", "mine"):
            with self.subTest(theirs=theirs):
                self.both("mine", theirs, there=self.MINE.rstrip("/"))
                self.run_in("add", "secret")

    def test_what_takes_nothing_through_the_default_goes_on(self):
        self.serve()
        self.both()
        make_package(self.dir, name="app", version="0.1.0")
        make_package(self.dir / "near", name="near", version="0.1.0")
        for argv in (["add", "--path", "near"], ["tree"], ["remove", "near"]):
            with self.subTest(argv=argv):
                self.run_in(*argv)
        self.assertEqual(self.asked, [])


class ProjectIndexGetsNoTokenTests(unittest.TestCase):
    """An index at an https address that the project chose: what is sent there and to `gh`."""

    THEIRS = "https://index.invalid/packages-of-theirs/"
    SECRET = "ghp_secretsecretsecret"

    setUp, config = ConfigTests.setUp, ConfigTests.config

    def serve(self):
        """The fixture index at THEIRS, below the whole of urllib, so that what the opener adds is seen."""
        folder = self.top / "served"
        shutil.copytree(FIXTURES / "index", folder)
        FakeIndex(folder).add("tiny", {"0.1.0": {}, "0.2.0": {}})
        self.asked = []

        def https_open(handler, request):
            url = request.full_url
            self.asked.append((url, dict(request.header_items())))
            path = folder / url.removeprefix(self.THEIRS)
            data = path.read_bytes() if url.startswith(self.THEIRS) and path.is_file() else None
            reply = urllib.response.addinfourl(io.BytesIO(data or b""), email.message.Message(), url,
                                               404 if data is None else 200)
            reply.msg = "Not Found" if data is None else "OK"
            reply.read1 = reply.fp.read1
            return reply

        netrc = self.home / "netrc"
        netrc.write_text("machine index.invalid login me password %s\n" % self.SECRET, encoding="utf-8")
        for patch in (mock.patch.object(urllib.request.HTTPSHandler, "https_open", https_open),
                      mock.patch.dict(os.environ, {"GH_TOKEN": self.SECRET, "GITHUB_TOKEN": self.SECRET,
                                                   "CARGO_REGISTRY_TOKEN": self.SECRET, "NETRC": str(netrc)})):
            patch.start()
            self.addCleanup(patch.stop)
        self.gh = FakeGh()
        patch = mock.patch.object(cargo_rattle, "run_gh", self.gh)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_command_names_the_index_and_sends_it_nothing_of_yours(self):
        self.serve()
        make_package(self.dir, name="app", version="0.1.0")
        make_package(self.dir / "parser", name="parser", version="0.1.0")
        url = "https://github.com/someone/parser/releases/download/v0.1.0/parser-0.1.0.zip"
        publish = ["publish", "parser", "--license", "Apache-2.0", "--url", url]
        for project, chosen in (('[registry]\ndefault = "x"\n[registries.x]\nindex = "%s"\n', []),
                                ('[registries.x]\nindex = "%s"\n', ["--registry", "x"])):
            self.config(self.dir, project % self.THEIRS)
            said = "the index is x (%s), as %s says" % (self.THEIRS, self.dir / ".rattle" / "config.toml")
            for argv in (["add", "tiny@0.1.0"], ["update"], publish, ["yank", "tiny", "0.1.0", "broken"],
                         ["unyank", "tiny", "0.1.0"], ["search"]):
                with self.subTest(argv=argv, chosen=chosen):
                    before = len(self.asked)
                    with _cwd(self.dir):
                        code, out, err = run_cargo_rattle(*argv, *chosen)
                    self.assertGreater(len(self.asked), before, out + err)
                    self.assertEqual(err.count(said), 1, out + err)
                    if argv[0] in ("publish", "yank"):
                        with _cwd(self.dir):
                            code, out, err = run_cargo_rattle(*argv, *chosen, "--submit")
                        self.assertEqual(code, 1, out + err)
                        self.assertIn("Nothing was sent", err)
        for address, headers in self.asked:
            self.assertEqual(sorted(headers), ["Accept-encoding", "Host", "User-agent"], address)
            self.assertNotIn(self.SECRET, address + repr(headers))
        self.assertTrue(self.gh.calls)
        self.assertEqual([c for c in self.gh.calls if c != ["api", "user"]], [])


if __name__ == "__main__":
    unittest.main()
