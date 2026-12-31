#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What fill.py reads and writes, with no prover. That a guess is right or wrong is the prover's to say."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fill", HERE / "fill.py" if (HERE / "fill.py").is_file() else HERE.parent / "fill.py")
fill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fill)

LARGEST = """ghost { from native.List use get_elem? };

pub fn largest(numbers: &[i32]) -> Option<i32>
    ensures no_larger { (most n : ℤ) (i : ℕ) → result ≡ Some most → get_elem? numbers.now i ≡ Some n → n ≤ℤ most }
{
    let mut most = numbers[0];
    for &n in numbers {
        if n > most {
            most = n; // not `}` here
        }
    }
    Some(most)
}
"""

COUNT = """pub fn count_words(text: &str) -> usize
    ensures { result ≡ specs.word_count text.now }
{
    let mut count = 0;
    let mut in_word = false;
    for byte in text.bytes() {
        if !in_word { count += 1; }
        in_word = byte != b' ';
    }
    count
}
"""

SPECS = """abbrev pub words_starting : (in_word : Bool) (text : List ℕ) → ℕ
words_starting _ [] = 0
words_starting in_word (byte ∷ rest) = words_starting true rest

abbrev pub word_count : (text : List ℕ) → ℕ
word_count text = words_starting false text
"""


def one(source):
    f = next(fill.functions(source))
    return f, next(fill.loops(f))


class Trials(unittest.TestCase):
    def test_a_trial_with_no_verdict_judges_no_guess(self):
        end = json.dumps({"reason": "prove-finished", "verdict": "failed", "message": "the compiler crashed"})
        ran = subprocess.CompletedProcess([], 101, end + "\n", "")
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "p"
            (package / "proofs").mkdir(parents=True)
            prover = fill.Prover(package, "cargo-rattle", folder, 1)
            with mock.patch.object(fill, "point_out", lambda *a: []), \
                    mock.patch.object(fill.subprocess, "run", lambda *a, **k: ran):
                with self.assertRaisesRegex(fill.NoAnswer, "the compiler crashed"):
                    prover.prove({})


class Fill(unittest.TestCase):
    def test_a_bracket_in_a_literal_opens_nothing(self):
        for literal in ("b'['", "'{'", "')'", "'\\''", "'\\u{7b}'", '"("', '"\\"{"', 'r#"}"{"#', "b'\\\\'", '"// {"', '"/* ("',
                        '"fn x( {"', '"for y in z {"'):
            body = COUNT.replace("b' '", literal) + "\npub fn after<'a>(x: &'a str, y: &'a str) -> u8 { 'top: loop { break 'top; } 0 }\n"
            found = list(fill.functions(body))
            self.assertEqual([f.name for f in found], ["count_words", "after"], literal)
            self.assertEqual([loop.name for loop in fill.loops(found[0])], ["byte"], literal)
            self.assertEqual(fill.tail(found[0].body), "count", literal)

    def test_a_literal_stays_as_it_is_written(self):
        said = "fn f<'a>(x: &'a u8) { g('x', ':', \"a, (b) // c\", b'\\n') }"
        self.assertEqual(fill.strip_comments(said + " // end '"), said + " ")
        # A clause is pasted into proofs/: a blanked literal would make it say something else.
        f = next(fill.functions("fn f(x: u8) -> u8 ensures { result ≡ specs.g ':' \"a,b\" x } { x }"))
        self.assertEqual(f.clauses, ["result ≡ specs.g ':' \"a,b\" x"])

    def test_block_comments_nest(self):
        said = 'fn f() /* a /* b */ 6" { */ { g("x") }'
        self.assertEqual(fill.strip_comments(said), 'fn f()  { g("x") }')
        self.assertEqual([f.body.strip() for f in fill.functions(said)], ['g("x")'])

    def test_the_root_of_a_crate_may_be_a_rs_file(self):
        for root in ("lib.rs", "main.rs", None):
            with tempfile.TemporaryDirectory() as folder:
                package = Path(folder)
                (package / "src").mkdir()
                (package / "proofs").mkdir()
                (package / "Rattle.json").write_text('{"name": "p"}', encoding="utf-8")
                (package / "proofs/Lib.antt").write_text(fill.DEFAULT + "\n", encoding="utf-8")
                if root:
                    (package / "src" / root).write_text("fn f() {}\n", encoding="utf-8")
                # The search reads the root before it runs a prover, and there is none to run here.
                said = fill.fill(package, "no-such-cargo-rattle")
                self.assertEqual(said[0], None)
                self.assertIn("a trial run stopped" if root else "there is no src/", said[1], root)

    def test_the_contract_is_said_of_what_the_loop_has_passed(self):
        f, loop = one(LARGEST)
        self.assertEqual((loop.name, loop.kind, loop.list), ("n", "for", "now.args.numbers.now"))
        said = fill.candidates(f, loop, {})
        self.assertIn("(n : ℤ) (i : ℕ) → i < (length now.args.numbers.now - length now.n-iterator) → "
                      "get_elem? now.args.numbers.now i ≡ Some n → n ≤ℤ now.most", said)

    def test_a_premise_that_the_value_decides_is_gone(self):
        self.assertEqual(fill.decided("(i : ℕ) (most : ℤ) → (Some now.m) ≡ Some most → P most i"), "(i : ℕ) → P now.m i")
        self.assertEqual(fill.decided("(most : ℤ) → (Some now.m) ≡ Some most → P most"), "P now.m")
        self.assertIsNone(fill.decided("false ≡ true → P"))

    def test_many_colons_in_binders_take_no_time(self):
        clause = "(i : ℕ) " + "(::)" * 60 + " get_elem? v i ≡ None"
        start = time.monotonic()
        self.assertIsNone(fill.restricted(clause, "now.k"))
        self.assertLess(time.monotonic() - start, 5)

    def test_the_index_may_be_bound_before_another_name(self):
        said = fill.restricted("(i : ℕ) (x : ℤ) → get_elem? v i ≡ Some x → P x", "now.k")
        self.assertEqual(said, "(i : ℕ) (x : ℤ) → i < now.k → get_elem? v i ≡ Some x → P x")

    def test_what_is_left_of_a_spec_takes_the_variables_of_the_loop(self):
        f, loop = one(COUNT)
        said = fill.candidates(f, loop, fill.spec_bodies(SPECS))
        self.assertIn("now.count + specs.words_starting now.in_word now.byte-iterator ≡ specs.word_count now.args.text.now", said)
        self.assertFalse([c for c in said if "now.in_word +" in c], "a Bool isn't added up")

    def test_the_record_says_what_is_left_of_the_list(self):
        f, loop = one(LARGEST)
        text = fill.record("largest", "", ["from native.List use get_elem?"], {"largest": [(loop, fill.base(loop))]})
        self.assertIn("loop-n = λ now. (drop (length now.args.numbers.now - length now.n-iterator) now.args.numbers.now ≡ "
                      "now.n-iterator) × (length now.n-iterator ≤ length now.args.numbers.now);", text)
        self.assertEqual(text.count("get_elem?"), 1, "what the .rt file brings isn't imported again")

    def test_a_while_over_a_list_gets_its_bound_and_measure(self):
        f, loop = one("pub fn f(xs: &[u32]) { let mut i = 0; while i < xs.len() { i += 1; } }")
        self.assertEqual(fill.base(loop), ["now.i ≤ length now.args.xs.now"])
        self.assertEqual(loop.measure, "(length now.args.xs - now.i)")

    def test_a_range_over_a_list_is_a_walk_over_it(self):
        f, loop = one("pub fn f(xs: &[u32]) { for i in 0..xs.len() { } }")
        self.assertEqual(loop.left, "(drop now.i now.args.xs.now)")

    def test_proofs_that_somebody_wrote_are_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "proofs").mkdir()
            (Path(d) / "proofs/Lib.antt").write_text(fill.DEFAULT + "\nmine = refl\n", encoding="utf-8")
            files, why = fill.fill(d, "no-such-cargo-rattle")
            self.assertIsNone(files)
            self.assertIn("nothing of yours is changed", why)


# A stand-in for `prove`: what it says depends only on the trial's files, as FAKE_* tell it.
FAKE = """import json, os, sys, time
from pathlib import Path
record = Path("proofs/Invariants.antt")
text = record.read_text(encoding="utf-8") if record.is_file() else ""
mode = os.environ.get("FAKE_MODE", "")
def goal(name):
    print(json.dumps({"reason": "goal", "declaration": "f", "name": name}))
if os.environ.get("FAKE_EDIT"):
    Path(os.environ["FAKE_EDIT"]).write_text("mine\\n", encoding="utf-8")
if mode == "hang" and text:
    time.sleep(30)
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    entries = json.loads(Path("Rattle.json").read_text(encoding="utf-8")).get("packages", {})
    paths = {name: [e["path"], Path(e["path"]).is_dir()] for name, e in entries.items()}
    log.write(json.dumps({"argv": sys.argv[1:], "cache": os.environ.get("CARGO_RATTLE_PROVE_CACHE"), "paths": paths}) + "\\n")
good = "now.args.xs.now ≡" in text or "≤ length" in text
proved = bool(text) and good and mode in ("", "exit")
if not proved:
    goal("loop-x-init" if mode == "init" and text else "returns")
    if mode == "error" and text:
        print(json.dumps({"reason": "error", "severity": "error"}))
print(json.dumps({"reason": "prove-finished", "verdict": "proved" if proved else "refused"}))
sys.exit(1 if mode == "exit" or not proved else 0)
"""

LOOPING = """pub fn f(xs: &[u32]) -> u32
    ensures { result ≡ specs.total xs.now }
{
    let mut sum = 0;
    for x in xs { sum += x; }
    sum
}
"""


class Bytes(unittest.TestCase):
    def test_a_loop_over_the_bytes_of_a_string(self):
        _, loop = one("pub fn f(s: &str) -> usize\n{\n    let mut n = 0;\n    for &c in s.as_bytes() {\n        n += 1;\n    }\n    n\n}\n")
        self.assertEqual(loop.list, "now.args.s.now")


class Search(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        d = Path(folder.name)
        self.p, self.fake, self.log = d / "p", d / "fake.py", d / "log"
        (self.p / "src").mkdir(parents=True)
        (self.p / "proofs").mkdir()
        (self.p / "src/lib.rt").write_text(LOOPING, encoding="utf-8")
        (self.p / "Rattle.json").write_text('{"name": "f"}', encoding="utf-8")
        (self.p / "proofs/Lib.antt").write_text(fill.TEMPLATE + "\n" + fill.DEFAULT + "\n", encoding="utf-8")
        self.fake.write_text(FAKE, encoding="utf-8")
        self.tree = self.bytes()
        for name in ("FAKE_MODE", "FAKE_EDIT"):
            os.environ.pop(name, None)
            self.addCleanup(os.environ.pop, name, None)
        os.environ["FAKE_LOG"] = str(self.log)

    def bytes(self):
        return {str(f.relative_to(self.p)): f.read_bytes() for f in self.p.rglob("*") if f.is_file()}

    def run_fill(self, mode="", **kw):
        os.environ["FAKE_MODE"] = mode
        return fill.fill(self.p, self.fake, **kw)

    def test_a_guess_that_the_prover_takes_is_returned_and_nothing_is_written(self):
        files, runs = self.run_fill(options=["--step-limit", "7"])
        self.assertEqual(sorted(files), ["Invariants.antt", "Lib.antt"])
        self.assertGreater(runs, 1)
        self.assertEqual(self.bytes(), self.tree)
        said = self.log.read_text(encoding="utf-8").splitlines()
        self.assertTrue(all('"--step-limit", "7"' in line and '"cache": "0"' in line for line in said))

    def test_a_dependency_by_a_path_that_leads_out_is_found_from_the_copy(self):
        outside, inside = self.p.parent / "x", self.p / "vendor/y"
        outside.mkdir()
        inside.mkdir(parents=True)
        (inside / "kept").write_text("", encoding="utf-8")  # `bytes` below reads files only
        manifest = self.p / "Rattle.json"
        manifest.write_text('{"name": "f", "packages": {"x": {"version": "0.1.0", "path": "../x"}, '
                            '"y": {"version": "0.1.0", "path": "vendor/y"}}}\n', encoding="utf-8")
        manifest.chmod(0o444)
        self.addCleanup(manifest.chmod, 0o644)
        tree = self.bytes()
        self.assertIsNotNone(self.run_fill(options=["--locked", "--offline"])[0])
        self.assertEqual(self.bytes(), tree)
        for line in self.log.read_text(encoding="utf-8").splitlines():
            said = json.loads(line)
            self.assertEqual(said["paths"], {"x": [outside.resolve().as_posix(), True], "y": ["vendor/y", True]})
            self.assertNotIn("--locked", said["argv"])
            self.assertIn("--offline", said["argv"])

    def test_a_lock_is_held_to_where_no_path_is_rewritten(self):
        self.run_fill(options=["--locked"])
        self.assertIn('"--locked"', self.log.read_text(encoding="utf-8"))

    def test_the_invariant_of_a_plain_shape_is_tried_first(self):
        said = {"f": [("x", "now.sum \u2264 length now.args.xs.now", None)]}
        files, runs = self.run_fill(shapes=lambda source: said)
        self.assertEqual(sorted(files), ["Invariants.antt"])
        self.assertEqual(runs, 2)
        self.assertIn("loop-x = \u03bb now. (now.sum \u2264 length now.args.xs.now);", files["Invariants.antt"])
        self.assertEqual(self.bytes(), self.tree)

    def test_a_shape_that_the_prover_does_not_take_is_dropped(self):
        files, runs = self.run_fill(shapes=lambda source: {"f": [("x", "now.sum \u2264 1", None)]})
        self.assertEqual(sorted(files), ["Invariants.antt", "Lib.antt"])
        self.assertNotIn("now.sum \u2264 1", files["Invariants.antt"])

    def test_a_measure_is_tried_only_after_the_invariant_alone(self):
        said = {"f": [("x", "now.sum \u2264 1", "now.sum")]}
        log = []
        real = fill.Prover.prove

        def seen(prover, files):
            log.append(files.get("Invariants.antt", ""))
            return real(prover, files)

        fill.Prover.prove = seen
        self.addCleanup(setattr, fill.Prover, "prove", real)
        self.run_fill(shapes=lambda source: said)
        self.assertNotIn("loop-x-measure", log[1])
        self.assertIn("loop-x-measure = \u03bb now. now.sum;", log[2])

    def test_a_shape_of_a_function_with_no_open_goal_is_not_tried(self):
        files, runs = self.run_fill(shapes=lambda source: {"g": [("x", "now.sum \u2264 length now.args.xs.now", None)]})
        self.assertEqual(sorted(files), ["Invariants.antt", "Lib.antt"])

    def test_what_the_prover_does_not_take_is_not_returned(self):
        for mode in ("refused", "exit", "init", "error"):
            with self.subTest(mode):
                self.assertIsNone(self.run_fill(mode)[0])
                self.assertEqual(self.bytes(), self.tree)

    def test_a_clause_whose_run_broke_or_whose_loop_goal_is_open_is_dropped(self):
        for mode in ("init", "error"):
            said = []
            self.run_fill(mode, log=said.append)
            tried = [line for line in said if line.startswith(("keep ", "drop "))]
            self.assertTrue(tried)
            self.assertTrue(all(line.startswith("drop ") for line in tried), tried)

    def test_somebody_s_files_are_left_alone(self):
        lib = self.p / "proofs/Lib.antt"
        for extra in ("-- why: mine\n", "{- mine -}\n"):
            lib.write_text(extra + fill.DEFAULT + "\n", encoding="utf-8")
            self.assertIn("nothing of yours", self.run_fill()[1])
        lib.write_text(fill.DEFAULT + "\n", encoding="utf-8")
        (self.p / "proofs/Mine.antt").write_text("", encoding="utf-8")
        self.assertIn("nothing of yours", self.run_fill()[1])

    def test_the_line_that_new_wrote_before_is_filled_too(self):
        (self.p / "proofs/Lib.antt").write_text(fill.TEMPLATE + "\n" + fill.BEFORE + "\n", encoding="utf-8")
        files = self.run_fill()[0]
        self.assertEqual(sorted(files), ["Invariants.antt", "Lib.antt"])
        # That package may have no `alloc`.
        self.assertNotIn("Rattle.alloc", files["Lib.antt"])

    def test_a_file_that_changes_while_it_runs_is_not_written_over(self):
        os.environ["FAKE_EDIT"] = str(self.p / "proofs/Lib.antt")
        files, why = self.run_fill()
        self.assertIsNone(files)
        self.assertIn("changed while", why)

    def test_the_search_ends_in_time(self):
        start = time.monotonic()
        files, why = self.run_fill("hang", seconds=4)
        self.assertLess(time.monotonic() - start, 20)
        self.assertIsNone(files)
        self.assertIn("within 4 seconds", why)

    def test_a_package_with_a_link_is_not_copied(self):
        try:
            os.symlink(self.p, self.p / "src/round", target_is_directory=True)
        except OSError:
            self.skipTest("no right to make a link")
        self.assertIn("is a link", self.run_fill()[1])


def load_cargo_rattle():
    from importlib.machinery import SourceFileLoader
    path = HERE / "cargo-rattle" if (HERE / "cargo-rattle").is_file() else HERE.parent / "cargo-rattle"
    loader = SourceFileLoader("cargo_rattle", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("cargo_rattle", loader))
    loader.exec_module(module)
    return module


class Writing(unittest.TestCase):
    """What cargo-rattle does with the files that a search found."""

    def setUp(self):
        self.cr = load_cargo_rattle()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.proofs = Path(folder.name) / "proofs"
        self.proofs.mkdir()
        (self.proofs / "Lib.antt").write_bytes(b"old\r\n")

    def write(self, prove):
        self.cr.cmd_prove = prove
        self.cr._prove_filled(None, self.proofs, {"Invariants.antt": "i\n", "Lib.antt": "new\n"},
                              {"Invariants.antt": None, "Lib.antt": b"old\r\n"})

    def now(self):
        return {p.name: p.read_bytes() for p in self.proofs.iterdir()}

    def test_a_proof_that_holds_keeps_them(self):
        self.write(lambda args: None)
        self.assertEqual(self.now(), {"Invariants.antt": b"i\n", "Lib.antt": b"new\n"})

    def test_a_refusal_or_an_interrupt_puts_every_byte_back(self):
        for stop in (SystemExit(101), KeyboardInterrupt()):
            def prove(args, stop=stop):
                raise stop
            with self.assertRaises(type(stop)):
                self.write(prove)
            self.assertEqual(self.now(), {"Lib.antt": b"old\r\n"})

    def test_an_edit_during_the_last_run_stays(self):
        def prove(args):
            (self.proofs / "Lib.antt").write_bytes(b"mine\n")
            raise SystemExit(101)
        with self.assertRaises(SystemExit):
            self.write(prove)
        self.assertEqual(self.now(), {"Lib.antt": b"mine\n"})


# A `prove --fill` of its own process, to be stopped: in the search, or in the proof that follows it.
HELPER = """import importlib.util, os, signal, sys, time, types
from importlib.machinery import SourceFileLoader
from pathlib import Path
signal.signal(signal.SIGINT, signal.default_int_handler)  # `&` in a script sets this one to be ignored
if hasattr(signal, "SIGHUP"):  # Windows has none
    signal.signal(signal.SIGHUP, signal.SIG_DFL)  # and `nohup` this one
original, where, stage, folder = sys.argv[1], Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
loader = SourceFileLoader("cargo_rattle", original)
cr = importlib.util.module_from_spec(importlib.util.spec_from_loader("cargo_rattle", loader))
loader.exec_module(cr)
if stage == "search":
    cr.__file__ = str(where / "cargo-rattle")
    job = types.SimpleNamespace(project=types.SimpleNamespace(folder=folder), threads=2,
                                compiler=types.SimpleNamespace(exe=folder / "rattle"))
    cr._prove_fill(types.SimpleNamespace(), job)
else:
    def prove(args):
        (where / "ready").write_text("", encoding="utf-8")
        time.sleep(60)
    cr.cmd_prove = prove
    cr._prove_filled(None, folder / "proofs", {"Invariants.antt": "i\\n", "Lib.antt": "new\\n"},
                     {"Invariants.antt": None, "Lib.antt": b"old\\r\\n"})
"""

# The `prove` of a trial that does not end: it says who it is.
SLOW = """import os, time
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write("%d\\n" % os.getpid())
time.sleep(60)
"""


@unittest.skipUnless(sys.platform.startswith(("linux", "win32")), "nobody has tried this elsewhere")
class Stopped(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.where = Path(folder.name)
        self.p = self.where / "p"
        for part in ("src", "proofs"):
            (self.p / part).mkdir(parents=True)
        self.lib = self.p / "proofs/Lib.antt"
        self.cr_path = HERE / "cargo-rattle" if (HERE / "cargo-rattle").is_file() else HERE.parent / "cargo-rattle"
        (self.where / "helper.py").write_text(HELPER, encoding="utf-8")

    def start(self, stage):
        env = dict(os.environ, FAKE_LOG=str(self.where / "log"), TMPDIR=str(self.where))
        run = subprocess.Popen([sys.executable, "-B", str(self.where / "helper.py"), str(self.cr_path), str(self.where),
                                stage, str(self.p)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        return run

    def wait_for(self, is_so):
        end = time.monotonic() + 30
        while not is_so():
            self.assertLess(time.monotonic(), end, "it did not come to pass")
            time.sleep(0.05)

    def wait_for_trial(self, run, log):
        """Until a trial of RUN has said who it is in LOG. How long the start takes is the machine's: this compiles
        cargo-rattle and copies the package, which on a busy machine took over 30 seconds. So it has no time limit
        of its own; a search that ends, or ten minutes without a trial, fail."""
        end = time.monotonic() + 600
        while not (log.is_file() and log.read_text().endswith("\n")):
            self.assertIsNone(run.poll(), "the search ended before it started a trial")
            self.assertLess(time.monotonic(), end, "no trial after ten minutes")
            time.sleep(0.05)

    def proofs(self):
        return {p.name: p.read_bytes() for p in (self.p / "proofs").iterdir()}

    def start_the_final_run(self):
        self.lib.write_bytes(b"old\r\n")
        run = self.start("final")
        self.wait_for((self.where / "ready").is_file)
        return run

    def stop_the_final_run(self, how=None):
        run = self.start_the_final_run()
        run.kill() if how is None else run.send_signal(how)
        run.wait(30)

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs signals and /proc")
    def test_a_signal_in_the_proof_after_the_search_puts_every_byte_back(self):
        for how in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(how.name):
                (self.where / "ready").unlink(missing_ok=True)
                self.stop_the_final_run(how)
                self.assertEqual(self.proofs(), {"Lib.antt": b"old\r\n"})
                self.assertFalse((self.p / "target/fill-pending").exists())

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs signals and /proc")
    def test_a_stopped_search_leaves_no_trial_running(self):
        self.a_stopped_search_leaves_no_trial_running(signal.SIGTERM, signal.SIGKILL)

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_a_stopped_search_leaves_no_trial_running(self):
        self.a_stopped_search_leaves_no_trial_running(signal.SIGTERM)  # which ends a process at once there

    @unittest.skipUnless(os.name == "nt", "the process 4 is the system itself on Windows only")
    def test_on_windows_a_process_that_may_not_be_opened_runs(self):
        """The next `--fill` would take the files of a search that somebody else runs for left over."""
        self.assertTrue(load_cargo_rattle()._process_runs(4))

    def a_stopped_search_leaves_no_trial_running(self, *ways):
        (self.p / "src/lib.rt").write_text(LOOPING, encoding="utf-8")
        (self.p / "Rattle.json").write_text('{"name": "f"}', encoding="utf-8")
        self.lib.write_text(fill.DEFAULT + "\n", encoding="utf-8")
        shutil.copy(HERE / "fill.py" if (HERE / "fill.py").is_file() else HERE.parent / "fill.py", self.where)
        (self.where / "cargo-rattle").write_text(SLOW, encoding="utf-8")
        log = self.where / "log"

        def running(pid):
            if os.name == "nt":
                return load_cargo_rattle()._process_runs(pid)
            try:
                return "State:\tZ" not in Path("/proc/%d/status" % pid).read_text()
            except OSError:
                return False

        for how in ways:
            with self.subTest(how.name):
                log.unlink(missing_ok=True)
                run = self.start("search")
                try:
                    self.wait_for_trial(run, log)
                    trials = [int(line) for line in log.read_text().split()]
                    run.send_signal(how)
                    run.wait(30)
                    try:
                        self.wait_for(lambda: not any(map(running, trials)))
                    finally:
                        for pid in filter(running, trials):
                            os.kill(pid, how)
                finally:
                    # A round that failed leaves no search behind, whose trial would write into the next one's log.
                    run.kill()
                    run.wait()

    def note(self):
        """What the next `prove` says, up to where it would start to prove."""
        cr = load_cargo_rattle()

        class Job:
            project = types.SimpleNamespace(folder=self.p, crates={})
            lock = outer_lock = None

            def __init__(self, args):
                pass

            def run(self):
                raise KeyboardInterrupt

        cr.Prove = Job
        said = io.StringIO()
        with contextlib.redirect_stderr(said), self.assertRaises(SystemExit):
            cr.cmd_prove(types.SimpleNamespace())
        return said.getvalue()

    def test_the_next_run_names_what_a_killed_one_left(self):
        self.stop_the_final_run()
        self.assertEqual(sorted(self.proofs()), ["Invariants.antt", "Lib.antt"])
        said = self.note()
        self.assertIn("proofs/Invariants.antt and proofs/Lib.antt: unproved guesses", said)
        self.assertEqual(sorted(self.proofs()), ["Invariants.antt", "Lib.antt"], "it is only told of")
        self.assertNotIn("unproved guesses", self.note(), "once is enough")

    def test_a_run_that_still_goes_is_no_killed_one(self):
        run = self.start_the_final_run()
        self.assertNotIn("unproved guesses", self.note())
        self.assertIsNone(run.poll(), "to ask whether it runs must not end it")

    def test_a_number_that_no_process_can_have_stops_nothing(self):
        self.stop_the_final_run()
        record = self.p / "target/fill-pending"
        _, rest = record.read_text().split("\n", 1)
        record.write_text("%d\n%s" % (1 << 70, rest))
        self.note()

    def test_what_the_user_has_changed_is_not_called_a_guess(self):
        self.stop_the_final_run()
        self.lib.write_bytes(b"mine\n")
        (self.p / "proofs/Invariants.antt").write_bytes(b"mine too\n")
        self.assertNotIn("unproved guesses", self.note())


if __name__ == "__main__":
    unittest.main()
