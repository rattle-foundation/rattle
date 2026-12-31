#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# Modified by the Rattle Foundation contributors, 2026.
# SPDX-License-Identifier: Apache-2.0
"""Tests of tools/fuzz/generate.py and run.py (no Rattle compiler required):
    python3 -m unittest discover -s tools/fuzz -p 'test_*.py'
"""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate  # noqa: E402
import mir  # noqa: E402
import night  # noqa: E402
import plant  # noqa: E402
import reduce  # noqa: E402
import run  # noqa: E402


def ran(status=0, out=b"1\n", err=b""):
    return run.Result(status, out, err)


RUSTC_PANIC = b"\nthread 'main' (7) panicked at p.rs:3:48:\nattempt to add with overflow\nnote: run with `RUST_BACKTRACE=1`\n"
RATTLE_PANIC = b"panicked at p.rt:3:47:\nattempt to add with overflow\n"


class Generate(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(HERE / "generate.py"), *args],
            cwd=HERE.parents[1],
            capture_output=True,
            text=True,
        )

    def test_help_options_print_usage_and_exit_successfully(self):
        for option in ("--help", "-h"):
            with self.subTest(option=option):
                result = self.run_script(option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage: generate.py SEED", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_a_non_integer_seed_is_a_one_line_usage_error(self):
        result = self.run_script("not-a-seed")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1)

    def test_the_groups_are_named_in_the_usage_and_by_the_help(self):
        result = self.run_script("--help")
        self.assertIn("usage: generate.py SEED [GROUP,GROUP,...|none]", result.stdout)
        for group in generate.FEATURES:
            self.assertIn(group, result.stdout)

    def test_a_seed_and_groups_give_the_same_program_as_the_function(self):
        for seed, groups in ((3, "ints,floats"), (5, "none")):
            result = self.run_script(str(seed), groups)
            self.assertEqual(result.returncode, 0, result.stderr)
            only = [g for g in groups.split(",") if g != "none"]
            self.assertEqual(result.stdout.replace("\r\n", "\n"), generate.generate(seed, only))

    def test_an_unknown_group_or_too_many_arguments_is_a_one_line_error(self):
        for args in (("3", "ints,nope"), ("3", "ints", "floats")):
            result = self.run_script(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1, args)

    def test_a_seed_gives_the_same_program_in_another_process(self):
        for seed in (0, 17):
            texts = {subprocess.run([sys.executable, "-B", str(HERE / "generate.py"), str(seed)], capture_output=True,
                                    env={**os.environ, "PYTHONHASHSEED": hashes}, check=True).stdout for hashes in ("1", "2")}
            self.assertEqual(len(texts), 1)
            self.assertEqual(texts.pop().decode().replace("\r\n", "\n"), generate.generate(seed))

    def test_seeds_differ(self):
        self.assertEqual(len({generate.generate(seed) for seed in range(20)}), 20)

    def test_the_programs_together_use_each_construct(self):
        text = "".join(generate.generate(seed) for seed in range(100))
        for part in ("struct S0", "enum E0", "Vec<", "match ", "loop {", "while ", "for ", ".wrapping_", ".checked_",
                     ".push(", ".iter_mut()", "return ", "break 'l", "continue 'l", ".unwrap()"):
            self.assertIn(part, text)

    GROUPS = {"ints": ("u128", "i128", "usize", "isize"), "intops": (".leading_zeros()", ".abs_diff(", ".rem_euclid(", "from_be_bytes"),
              "floats": ("f64", ".sqrt()", "fb64(", ".mul_add("), "refs": ("let r = &mut", "std::mem::swap(", ".split_at_mut("),
              "slices": ("@ ..", ".partition_point(", "let [d", ".windows(2)"), "strings": ("String::from(", ".parse::<", ".char_indices()"),
              "fmt": ("{:#?}", "{:x}", "derive(Clone, Copy, Debug)"), "closures": ("|z: ", ".inspect(|x|", "move |z"),
              "traits": ("trait Acc0", "impl Iterator for Count0", "partial_cmp"), "dyn": ("Box<dyn Animal>", "Rc::downgrade", "make("),
              "drop": ("impl Drop for D", "drop(", "mem::forget"), "order": ("fn tv<X>", "tv(", "let mut x"),
              "consts": ("const K0", "static TABLE", "const fn cf0"), "atomics": ("compare_exchange(", "fetch_update", "Ordering::SeqCst"),
              "collections": ("BinaryHeap", "BTreeMap", "HashMap"), "unsafe": ("write_unaligned", "as_mut_ptr()", "unsafe {"),
              "layout": ("offset_of!", "size_of::<", "#[repr(C)]"), "patterns": ("enum Pm0", " @ ", "Pm0::V"),
              "abi": ("fn af0(", "fn(", "arec("), "kernels": ('println!("k',),
              "counted": (".map_while(", "|acc: &mut", ".inspect(|&x", ".step_by("),
              "captures": ("move || {", "= |x", "move |x"),
              "shifts": ("println!(\"h", "overflowing_shr(", "rotate_right("), "casts": ("as f32).to_bits()", " as char", "f64::NAN) as"),
              "tryops": ("fn te_parse", "collect::<Result<Vec<_>, _>>()", "sum::<Option<u32>>()"),
              "flow": ("let Some(q)", "while let Some(top)", "'a"), "exits": ("assert_eq!(v, v.wrapping_add(0))", "assert!(v == v,", "std::process::exit("),
              "recenums": ("enum RTree<T>", "RLst::Cons", "ex_eval("), "wheres": ("trait RShape", "wh_total(", "wh_apply("),
              "implargs": ("fn ia_adder", "impl FnMut", "&impl RDescribe"), "updates": ("struct RCfg", "..Default::default()", "..base.clone()"),
              "threads": ("std::thread::spawn", "thread::scope", "mpsc::channel"),
              "niches": ("type Slot = Option<Option<std::num::NonZero", "Some(None) =>", "show_slot(slot.take())"),
              "macros": ("macro_rules! weighted_sum", "$($term:expr),+", "weighted_sum!(base; base "),
              "cleanup": ("struct Parcel", "let moved = parts.", "parcel(n + 7, stop != 2)?"),
              "async": ("async fn advance", "std::future::poll_fn", ".as_mut().poll(&mut cx)"),
              "places": ("struct Slots", "std::ops::IndexMut<usize>", "add_at<T: std::ops::AddAssign<T>>")}

    def test_every_group_is_tested_and_a_group_alone_makes_its_constructs(self):
        self.assertEqual(sorted(self.GROUPS), sorted(generate.FEATURES))
        for group, parts in self.GROUPS.items():
            text = "".join(generate.generate(seed, [group]) for seed in range(60))
            for part in parts:
                self.assertIn(part, text, group)
            self.assertNotIn(parts[0], "".join(generate.generate(seed, []) for seed in range(60)), group)

    def test_zip_comes_before_any_closure_with_an_effect_in_the_counted_chains(self):
        for seed in range(150):
            for line in generate.generate(seed, ["counted"]).splitlines():
                if ".zip(" in line:
                    before = line[:line.index(".zip(")]
                    self.assertNotRegex(before, r"\.(map|inspect)\(")

    def test_leaving_a_group_out_changes_no_other_choice_of_the_seed(self):
        for seed in range(20):
            self.assertEqual(generate.Generator(seed).risky, generate.Generator(seed, []).risky)
            self.assertEqual(generate.generate(seed, []), generate.generate(seed, []))

    @unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
    def test_a_partial_tuple_drops_only_the_live_values_in_cleanup_order(self):
        def trace(source):
            with tempfile.TemporaryDirectory() as work:
                output = plant.rustc_run(work, source, "rustc").out
            releases, pending = [], []
            for line in output.splitlines():
                if line.startswith(b"parcel "):
                    pending.append(int(line.split()[1]))
                if line.startswith(b"packed "):
                    releases.append(pending)
                    pending = []
            return releases

        seed = next(s for s in range(100) if "cleanup" in generate.Generator(s).features)
        source = generate.generate(seed, ["cleanup"])
        full, early, late = trace(source)
        first, middle, moved, last, *rest = full
        self.assertEqual(len(set(full)), len(full))
        self.assertEqual(early, [first, moved, *rest])
        self.assertEqual(late, [moved, middle, first, *rest])
        self.assertEqual(last, middle + 1)
        self.assertEqual(trace(plant.leaked_operand(source)), [full, early, [moved, first, *rest]])
        wrong = trace(plant.reversed_operands(source))
        self.assertNotEqual(wrong[2], late)
        for actual, expected in zip(wrong, [full, early, late], strict=True):
            self.assertCountEqual(actual, expected)

    @unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
    def test_cancellation_releases_only_live_values_and_keeps_writes_before_the_await(self):
        seed = next(s for s in range(100) if "async" in generate.Generator(s).features)
        with tempfile.TemporaryDirectory() as work:
            lines = plant.rustc_run(work, generate.generate(seed, ["async"]), "rustc").out.decode().splitlines()
        initial, first, second = map(int, next(line for line in lines if line.startswith("waits ")).split()[1:])
        expected = []
        for n in range(first + second + 2):
            ready = n > first + second
            value = initial + (7 if ready else 3 if n > first else 1 if n else 0)
            order = [1] if not n else [2, 1] if n <= first else [1, 2]
            expected.extend(f"release {ticket}" for ticket in order)
            answer = f"Some({value})" if ready else "None"
            expected.append(f"stopped {n} {value} {answer}")
        self.assertEqual([line for line in lines if line.startswith(("release ", "stopped "))], expected)

    @unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
    def test_compound_assignment_selects_the_place_once_in_the_right_order(self):
        seed = next(s for s in range(100) if "places" in generate.Generator(s).features)
        source = generate.generate(seed, ["places"])
        with tempfile.TemporaryDirectory() as work:
            lines = plant.rustc_run(work, source, "rustc").out.decode().splitlines()
        start, end, amount = map(int, next(line for line in lines if line.startswith("places ")).split()[1:])
        self.assertNotEqual(start, end)
        self.assertEqual([int(line.split()[1]) for line in lines if line.startswith("selected ")], [end, end, start])
        expected = [0] * 4
        expected[start], expected[end] = amount, 2 * amount
        self.assertIn(f"slots {expected}", lines)

    def test_the_arguments_of_a_call_hide_no_name_of_the_state(self):
        # Seed 1760 passed a struct as `a4`, which hid the array `a4` that the next statement indexed (rustc: E0608).
        for seed in list(range(300)) + [1760]:
            text = generate.generate(seed)
            state = set(re.findall(r"\blet mut ([a-z]+\d+)\b", text))
            for name in re.findall(r"\blet ([a-z]+\d+) =", text):
                self.assertNotIn(name, state, f"seed {seed}")

    @unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
    def test_rustc_accepts_the_programs_and_they_end(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
            for seed, only in [(1760, None)] + [(s, None) for s in range(6)] + [(s, [g]) for g in generate.FEATURES for s in range(2)]:
                Path(work, "p.rs").write_text(generate.generate(seed, only), encoding="utf-8")
                built = run.limited(["rustc", *run.RUSTC_FLAGS, "p.rs", "-o", "p" + run.EXE], work, 300)
                self.assertEqual(built.status, 0, f"seed {seed} {only}: " + built.err.decode())
                got = run.limited([str(Path(work, "p" + run.EXE))], work, 30)
                self.assertTrue(got.status == 101 or 0 <= got.status < 128)
                self.assertTrue(got.out or got.status == 101)


# Seeds 0 to 9 before the edge groups were added (sha256 of the text, first 16 hex digits).
BEFORE_THE_EDGE_GROUPS = {0: 'c012f5e5cce10c41', 1: '94a9bd2966295672', 2: 'b94328380baf3a74', 3: 'c1d80d6f566f7caf', 4: '5fdd910166b740bf', 5: 'c2e98fe309463aca', 6: 'db70d4435dc1ecc0', 7: 'c4395d656d4b7927', 8: 'f0989f5cc6be23f8', 9: '38a83b49bba2e556'}


class EdgeGroups(unittest.TestCase):
    def test_a_seed_that_leaves_the_later_groups_out_makes_the_program_it_made_before(self):
        import hashlib
        old_groups = generate.BASE_FEATURES
        for seed, digest in BEFORE_THE_EDGE_GROUPS.items():
            self.assertEqual(hashlib.sha256(generate.generate(seed, old_groups).encode()).hexdigest()[:16], digest, seed)

    def test_the_later_groups_are_drawn_apart(self):
        self.assertEqual(generate.EDGE_FEATURES, ["shifts", "casts", "tryops", "flow", "exits"])
        self.assertEqual(generate.MORE_FEATURES, ["recenums", "wheres", "implargs", "updates", "threads"])
        for seed in range(30):
            chosen = generate.Generator(seed).features
            self.assertEqual(generate.generate(seed, chosen), generate.generate(seed), seed)

    def test_an_exit_code_comes_once_and_only_in_a_program_that_does_not_panic(self):
        for seed in range(120):
            text = generate.generate(seed, ["exits"])
            self.assertLessEqual(text.count("std::process::exit("), 2)
            if generate.Generator(seed).risky:
                self.assertNotIn("std::process::exit(", text)

    def test_run_py_takes_an_exit_code_of_the_program_as_the_reference(self):
        self.assertIsNone(run.difference(ran(37), ran(37)))
        self.assertIn("exit status", run.difference(ran(37), ran(5)))


class Planted(unittest.TestCase):
    """A fault that only one group of forms can find (plant.py): the group's programs differ from the faulty build's, and
    no other group, and not the base, writes the text that the fault looks for."""

    def test_no_other_group_writes_what_a_fault_looks_for(self):
        later = set(generate.FEATURES) - set(generate.BASE_FEATURES)
        self.assertLessEqual(later, {group for group, _ in plant.PLANTS.values()})
        for other in [[]] + [[g] for g in generate.FEATURES]:
            for seed in range(25):
                text = generate.generate(seed, other)
                for name, (group, fault) in plant.PLANTS.items():
                    if group not in other:
                        self.assertEqual(fault(text), text, f"{name} {other} seed {seed}")

    @unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
    def test_each_fault_is_found_by_the_group_it_belongs_to(self):
        for name, (group, fault) in plant.PLANTS.items():
            with self.subTest(name=name):
                caught = plant.measure(range(1000), plants={name: (group, fault)}, features=[group])
                self.assertIn(name, caught)

    def test_a_match_in_the_source_is_not_a_catch(self):
        panic = ran(101, err=RUSTC_PANIC)
        changed = ran(101, err=RUSTC_PANIC.replace(b"add", b"subtract"))
        plants = {"message": ("exits", lambda text: text + " ")}
        with mock.patch.object(plant, "rustc_run", side_effect=[panic, panic, panic, changed]):
            self.assertEqual(plant.measure(range(9, 12), plants=plants), {"message": 10})
        with mock.patch.object(plant, "rustc_run", return_value=panic):
            self.assertEqual(plant.measure(range(9, 10), plants=plants), {})

    def test_backtraces_do_not_count_as_a_catch(self):
        report = RUSTC_PANIC.partition(b"note:")[0] + b"stack backtrace:\n"
        clean = ran(101, err=report + b"   0: main::h1234\n")
        changed = ran(101, err=report + b"   0: main::h5678\n")
        plants = {"trace": ("exits", lambda text: text + " ")}
        with mock.patch.object(plant, "rustc_run", side_effect=[clean, changed]):
            self.assertEqual(plant.measure([9], plants=plants), {})

    def test_panic_lines_must_agree_when_both_are_known(self):
        clean = plant.observed(ran(101, err=RUSTC_PANIC))
        missing = plant.observed(ran(101, err=b"panicked: attempt to add with overflow\n"))
        moved = plant.observed(ran(101, err=RUSTC_PANIC.replace(b":3:", b":4:")))
        self.assertFalse(plant.differs(clean, missing))
        self.assertTrue(plant.differs(clean, moved))

    def test_a_failed_build_or_timeout_cannot_catch_a_fault(self):
        for results in ([ran(1)], [ran(), ran(None)], [ran(), ran(-1)]):
            with mock.patch.object(run, "limited", side_effect=results), self.assertRaises(RuntimeError):
                with tempfile.TemporaryDirectory() as work:
                    plant.rustc_run(work, "fn main() {}", "rustc")


class Reduce(unittest.TestCase):
    PROGRAM = "\n".join(["fn helper() -> u8 {", "    let a = 1;", "    a + 2", "}", "struct S { x: u8 }", "fn main() {",
                         "    let mut v = 0u8;", "    for i in 0..3 {", "        v += i;", "        println!(\"{}\", v);", "    }",
                         "    if v > 1 {", "        println!(\"big\");", "        let boom = v / 0;", "        println!(\"{}\", boom);", "    }",
                         "    let s = S { x: 3 };", "    println!(\"{}\", s.x);", "}", ""])

    def test_it_keeps_the_lines_that_show_the_fault_and_drops_the_rest(self):
        small = reduce.reduce(self.PROGRAM, lambda text: "let boom = v / 0;" in text and text.count("{") == text.count("}"))
        self.assertIn("let boom = v / 0;", small)
        self.assertLessEqual(len(small.splitlines()), 5)
        self.assertNotIn("helper", small)
        self.assertNotIn("struct S", small)

    def test_a_text_without_its_blank_lines_is_returned_only_if_it_still_shows_the_fault(self):
        program = "fn main() {\n    let a = 1;\n\n    println!(\"{}\", a);\n}\n"
        small = reduce.reduce(program, lambda text: "\n\n" in text and "println!" in text)
        self.assertIn("\n\n", small)  # the blank line is part of what shows the fault: it stays
        small = reduce.reduce(program, lambda text: "println!" in text)
        self.assertNotIn("\n\n", small)

    def test_the_text_that_does_not_show_the_fault_is_refused(self):
        with self.assertRaises(ValueError):
            reduce.reduce(self.PROGRAM, lambda text: False)

    def test_it_stops_at_the_budget(self):
        calls = []
        small = reduce.reduce(self.PROGRAM, lambda text: calls.append(1) or True, calls=5)
        self.assertLessEqual(len(calls), 5)
        self.assertTrue(small)

    def test_a_hung_executable_can_shrink_but_not_into_an_output_difference(self):
        def limited(cmd, cwd, seconds):
            if cmd[0] == str(build):
                Path(cwd, cmd[2]).touch()
            elif Path(cmd[0]).name == "rattle" + run.EXE:
                source = Path(cwd, "p.rt").read_text(encoding="utf-8")
                return ran(None) if "wait();" in source else ran(out=b"another answer")
            return ran()

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(run, "limited", limited):
            build = Path(folder, "build.sh").resolve()
            build.touch()
            src, out = Path(folder, "p.rs"), Path(folder, "small")
            src.write_text("fn main() {\n    extra();\n    wait();\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                status = reduce.main(["--rattle", str(build), "--level=-O3", "--file", str(src), "--out", str(out)])
            self.assertEqual(status, 0)
            self.assertEqual((out / "p.rs").read_text(), "\nfn main() {\n    wait();\n}\n")

    def test_a_generated_program_gets_small_with_a_fake_compiler(self):
        text = generate.generate(6, ["tryops"])
        fault = plant.PLANTS["question_mark_that_does_not_return"][1]
        self.assertNotEqual(fault(text), text)
        small = reduce.reduce(text, lambda t: "te_chain(" in t and t.count("{") == t.count("}") and fault(t) != t)
        self.assertLess(len(small.splitlines()), len(text.splitlines()) // 3)


class ReduceInterpreter(unittest.TestCase):
    PROGRAM = 'fn main() {\n    println!("1");\n    let spare = 7;\n}\n'
    OTHER_OUTPUT = ("returned 0", ran(out=b"2\n"))

    @mock.patch.dict(os.environ, RATTLE_STD="")
    def attempt(self, present, absent=None, reference=ran(), seed=False):
        """The interpreter gives different (outcome, result) pairs with and without the print statement."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            build, library, out = root / "build.sh", root / "library MIR", root / "small"
            build.touch()
            mir.compiler(build).touch()
            (root / "std").mkdir()
            library.mkdir()
            for name in mir.LIBRARIES:
                (library / f"{name}.rtm").touch()
            for name in ("std", "core"):
                for suffix in ("rti", "rtc"):
                    (root / "std" / f"{name}.{suffix}").touch()
            source = root / "input.rt"
            source.write_text(run.DIALECT + self.PROGRAM, encoding="utf-8")
            builds = 0

            def limited(command, cwd, seconds):
                nonlocal builds
                work = Path(cwd)
                if command[0] == "rustc":
                    builds += 1
                    self.assertEqual(seconds, 11)
                    text = (work / "p.rs").read_text(encoding="utf-8")
                    self.assertEqual((work / "p.rt").read_text(encoding="utf-8"), run.DIALECT + text[1:])
                    return ran() if "fn main()" in text else ran(1)
                if Path(command[0]).name == "reference" + run.EXE:
                    self.assertEqual(seconds, 2.5)
                    return reference
                self.assertEqual(command[0], str(mir.compiler(build)))
                if command[1] == "mir":
                    self.assertEqual(seconds, 11)
                    text = (work / "p.rt").read_text(encoding="utf-8")
                    if "println!" in text or absent is not None:
                        (work / "p.rtm").write_text(text, encoding="utf-8")
                    return ran()
                self.assertEqual((command[1], seconds), ("interpret", 2.5))
                self.assertIn(str(library / "std.rtm"), command)
                text = (work / "p.rtm").read_text(encoding="utf-8")
                outcome, result = present if "println!" in text else absent
                if outcome is not None:
                    (work / "outcome").write_text(outcome, encoding="utf-8")
                return result

            args = ["--seed", "6", "--features", "none", "--max-builds", "1"] if seed else ["--file", str(source)]
            with mock.patch.object(run, "limited", limited), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                status = reduce.main(["--rattle", str(build), "--level=interp", "--std-mir", str(library), "--out", str(out),
                                      "--build-timeout", "11", "--run-timeout", "2.5", *args])
            if seed:
                self.assertEqual(builds, 1)
            if not out.exists():
                return status, None
            small = (out / "p.rs").read_text(encoding="utf-8")
            self.assertEqual((out / "p.rt").read_text(encoding="utf-8"), run.DIALECT + small[1:])
            return status, small

    def test_output_difference_does_not_shrink_to_an_exit_or_reuse_a_previous_file(self):
        for absent in (("exited with status 37", ran()), None, (None, ran(out=b"2\n"))):
            with self.subTest(absent=absent):
                self.assertEqual(self.attempt(self.OTHER_OUTPUT, absent), (0, '\nfn main() {\n    println!("1");\n}\n'))

    def test_a_panic_difference_and_an_explicit_exit_cannot_replace_each_other(self):
        reference = ran(101, err=RUSTC_PANIC)
        panic = ("aborted: UserAbort", ran(err=RATTLE_PANIC.replace(b":3:", b":4:")))
        exited = ("exited with status 132", ran(err=RATTLE_PANIC))
        for present, absent in ((panic, exited), (exited, panic)):
            self.assertEqual(self.attempt(present, absent, reference), (0, '\nfn main() {\n    println!("1");\n}\n'))

    def test_only_a_real_difference_can_start_or_continue_reduction(self):
        for result in (("returned 0", ran()), ("returned 0", ran(None)), ("returned 0", ran(1)),
                       ("ran out of steps", ran()), ("needs a system call that the interpreter doesn't have", ran()),
                       ("faulted: Overflow", ran())):
            with self.subTest(result=result):
                self.assertEqual(self.attempt(result, self.OTHER_OUTPUT), (2, None))
                self.assertEqual(self.attempt(self.OTHER_OUTPUT, result), (0, '\nfn main() {\n    println!("1");\n}\n'))

    def test_the_first_build_checks_the_requested_seed_and_counts_towards_the_budget(self):
        self.assertEqual(self.attempt(self.OTHER_OUTPUT, seed=True), (0, "\n" + generate.generate(6, [])))


class Night(unittest.TestCase):
    FIRST = 2000000000

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out, self.script = folder / "out", folder / "build.sh"
        self.script.touch()

    def night(self, outcomes=None, chunks=1, extra=(), last_text=None, last_status=None, reduce_status=0):
        """Use run.py's real arguments, output and status, with outcomes by offset and level. Each chunk takes one second."""
        calls, now = [], 0

        def run_seed(seed, options, levels):
            offset = seed - self.FIRST
            changes = (outcomes or {}).get(offset, {})
            if "rustc" in changes:
                levels = ["rustc"]
            elif options.interp_every and (seed - options.start + options.interp_offset) % options.interp_every == 0:
                levels.append("interp")
            results = []
            for level in levels:
                kind, _, detail = changes.get(level, "same").partition(" ")
                results.append((kind, level, detail))
            if changes:
                run.keep(options.out, seed, "private original source", ["private report"])
            return results, False

        def runner(command, **kwargs):
            nonlocal now
            calls.append(command)
            if command[2].endswith("run.py"):
                now += 1
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    status = run.main(command[3:])
                text = stdout.getvalue()
                if now == chunks:
                    if last_text:
                        text = last_text(text)
                    if last_status is not None:
                        status = last_status
                return subprocess.CompletedProcess(command, status, text, "private diagnostic")
            if not reduce_status:
                folder = Path(command[command.index("--out") + 1])
                folder.mkdir()
                for name in ("p.rs", "p.rt"):
                    (folder / name).write_text("private reduced source")
            return subprocess.CompletedProcess(command, reduce_status, "private reduced source", "")

        args = ["--rattle", str(self.script), "--out", str(self.out), "--first-seed", str(self.FIRST),
                "--minutes", str((chunks + 1) / 60), *extra]
        with mock.patch.object(run, "run_seed", run_seed), mock.patch.object(run, "check_package"), contextlib.redirect_stdout(io.StringIO()) as said:
            status = night.main(args, runner=runner, clock=lambda: now)
        self.result = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        summary = (self.out / "summary.md").read_text(encoding="utf-8")
        self.assertEqual(status, self.result["status"])
        for text in ("private original", "private reduced", "private report", "private diagnostic", "private default", "private same"):
            self.assertNotIn(text, said.getvalue() + summary + json.dumps(self.result))
        return status, said.getvalue(), calls, summary

    def test_the_first_seed_is_printed_and_the_new_seed_follows_from_the_date(self):
        import datetime
        status, said, _, _ = self.night()
        self.assertIn("seeds from 2000000000 on", said)
        self.assertEqual(night.first_seed(datetime.date(2026, 1, 2)) - night.first_seed(datetime.date(2026, 1, 1)), night.DAY)
        self.assertGreater(night.first_seed(datetime.date(2026, 1, 1)), 100_000 * 15 * 366 * 10)

    def test_negative_first_seed_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as error:
            self.night(extra=["--first-seed", "-1"])
        self.assertEqual(error.exception.code, 2)
        self.assertIn("--first-seed must be nonnegative", err.getvalue())

    def test_no_time_for_a_chunk_is_not_a_green_night(self):
        status, _, calls, summary = self.night(extra=["--minutes", "0"])
        self.assertEqual((status, calls, self.result["seeds"]), (2, [], 0))
        self.assertIn("Nothing was compared", summary)

    def test_a_night_without_a_difference_is_green_and_counts(self):
        status, _, calls, summary = self.night()
        self.assertEqual(status, 0)
        self.assertIn("14 builds compared", summary)
        self.assertTrue(all("reduce.py" not in " ".join(c) for c in calls))

    def test_an_incomplete_chunk_after_a_good_one_is_not_counted_or_green(self):
        def without(level):
            return lambda t: re.sub(rf"^  {re.escape(level)} +same +\d+\n", "", t.replace(f"; {level} same", ""), flags=re.M)

        for damage in (lambda t: "", lambda t: t.split("\n\n")[0], lambda t: t.rsplit("\n", 2)[0] + "\n",
                       lambda t: t + t.splitlines()[-1] + "\n", lambda t: t + "  private same 1\n",
                       lambda t: t.replace("2000000009:", "2000000008:"), lambda t: t.replace("2000000008..", "2000000000.."),
                       lambda t: t.replace("default same", "default crashed", 1),
                       lambda t: re.sub(r"default +same +8", "default same 7", t),
                       lambda t: t.replace("; interp same", "; interp same; interp same", 1),
                       without("-O3"), without("-O3 --whole-program"), without("interp")):
            with self.subTest(damage=damage):
                status, _, _, summary = self.night(chunks=2, extra=["--interp-every", "3"], last_text=damage)
                self.assertEqual((status, self.result["seeds"], self.result["counts"]["interp same"]), (2, 8, 3))
                self.assertIn("Missing or inconsistent results from seed 2000000008", summary)

    def test_an_unexplained_command_failure_is_not_green(self):
        for code in (1, 2, -9):
            self.assertEqual(self.night(chunks=2, last_status=code)[0], 2)

    def test_rustc_failures_skip_only_the_levels_due_on_those_seeds(self):
        outcomes = {i: {"rustc": "generator error: private"} for i in (8, 9, 12)}
        status, _, _, summary = self.night(outcomes, chunks=2, extra=["--interp-every", "3"])
        self.assertEqual(status, 0)
        self.assertEqual(self.result["counts"], {"default same": 13, "-O3 same": 6, "-O3 --whole-program same": 2,
                                                 "interp same": 4, "rustc generator": 3})
        self.assertIn("21 builds compared", summary)
        self.assertIn("4 interpreter comparisons", summary)

    def test_a_reference_timeout_is_not_an_ordinary_rustc_refusal(self):
        outcomes = {0: {"rustc": "slow"}, 1: {"rustc": "generator"}}
        status, _, _, _ = self.night(outcomes, extra=["--interp-every", "3"])
        self.assertEqual(status, 2)
        self.assertEqual(self.result["counts"], {"rustc slow": 1, "rustc generator": 1, "default same": 6,
                                                 "-O3 same": 3, "-O3 --whole-program same": 1, "interp same": 2})
        self.assertIn("too long", self.result["problems"][0])

    def test_a_chunk_without_a_compiled_comparison_cannot_borrow_an_earlier_one(self):
        for changes in ({"rustc": "generator"}, {"default": "refused", "-O3": "refused", "-O3 --whole-program": "refused"}):
            status, _, _, summary = self.night({i: changes for i in range(8, 16)}, chunks=2, extra=["--interp-every", "3"])
            self.assertEqual(status, 2)
            self.assertIn("No compiled comparison in seeds 2000000008..2000000015", summary)

    def test_interpreter_refusals_are_counted_but_not_comparisons(self):
        refused = {0: {"interp": "refused private"}}
        extra = ["--interp-every", "17"]
        status, _, _, summary = self.night(refused, chunks=2, extra=extra)
        self.assertEqual(status, 2)
        self.assertIn("No interpreter comparison", summary)
        self.assertEqual(self.night(refused, chunks=3, extra=extra)[0], 0)
        self.assertEqual((self.result["counts"]["interp refused"], self.result["counts"]["interp same"]), (1, 1))

    def test_diagnostics_cannot_supply_outcomes_or_reductions(self):
        message = "refused error: private default crashed; interp differs\nseed 42: default differs\r  default same 77"
        status, _, calls, _ = self.night({0: {"default": message}})
        self.assertEqual((status, self.result["differing"], self.result["counts"]["default refused"]), (0, [], 1))
        self.assertTrue(all(call[2].endswith("run.py") for call in calls))
        self.assertIn("private default crashed", (self.out / "log.txt").read_text())

    def test_a_build_that_was_too_slow_makes_the_night_untrusted_not_green(self):
        status, _, _, summary = self.night({0: {"-O3": "slow"}}, chunks=2)
        self.assertEqual(status, 2)
        self.assertIn("slow", summary)

    def test_a_later_broken_command_does_not_hide_a_difference_or_crash(self):
        for kind in ("differs", "crashed"):
            status, _, _, summary = self.night({0: {"-O3 --whole-program": kind}}, chunks=2, last_text=lambda t: "", last_status=2)
            self.assertEqual((status, self.result["differing"]), (1, [[self.FIRST, "-O3 --whole-program", kind]]))
            self.assertIn("--whole-program-every", summary)
            self.assertIn("Incomplete night", summary)

    def test_a_compiled_difference_uses_the_build_level_and_not_the_library_mir(self):
        status, _, calls, summary = self.night({2: {"-O3": "differs"}}, extra=["--interp-every", "3", "--std-mir", "lib"])
        self.assertEqual(status, 1)
        self.assertIn("2000000002 (-O3, differs)", summary)
        reductions = [call for call in calls if call[2].endswith("reduce.py")]
        self.assertIn("--level=-O3", reductions[0])
        self.assertNotIn("--std-mir", reductions[0])

    def test_windows_replay_keeps_paths_literal(self):
        path = r"C:\library&MIR\%TEMP%\Pat's kit"
        with mock.patch.object(sys, "platform", "win32"):
            _, said, _, summary = self.night({0: {"interp": "differs"}}, extra=["--interp-every", "1", "--std-mir", path])
        for text in (said, summary):
            self.assertIn("in PowerShell:", text)
            self.assertIn(r"'C:\library&MIR\%TEMP%\Pat''s kit'", text)

    def test_interpreter_differences_are_reduced_privately_with_replay_commands(self):
        extra = ["--interp-every", "3", "--std-mir", "library MIR", "--build-timeout", "11", "--run-timeout", "2.5",
                 "--reduce-minutes", "1.5"]
        offsets = [0, 9, 18, 24]
        outcomes = {i: {"default": "crashed", "interp": "differs"} for i in offsets}
        status, said, calls, summary = self.night(outcomes, chunks=4, extra=extra)
        self.assertEqual(status, 1)
        self.assertIn("2000000000 (interp, differs)", summary)
        self.assertIn("'--interp-every' '1' '--std-mir'" if os.name == "nt" else "--interp-every 1 --std-mir", summary)
        self.assertNotIn("private reduced source", said + summary)
        runs = [call for call in calls if call[2].endswith("run.py")]
        reductions = [call for call in calls if call[2].endswith("reduce.py")]
        self.assertGreater(len(runs), 3)
        self.assertEqual(len(reductions), 3)
        for call in calls:
            for arg, expected in (("--std-mir", "library MIR"), ("--build-timeout", 11), ("--run-timeout", 2.5)):
                value = call[call.index(arg) + 1]
                self.assertEqual(value if arg == "--std-mir" else float(value), expected)
        for i, call in enumerate(runs):
            for arg, expected in (("--o3-every", "2"), ("--whole-program-every", "4"), ("--interp-every", "3"),
                                  ("--interp-offset", str(i * night.CHUNK))):
                self.assertEqual(call[call.index(arg) + 1], expected)
        for i, call in enumerate(reductions):
            seed = self.FIRST + offsets[i]
            folder = Path(runs[i][runs[i].index("--out") + 1], f"seed-{seed}")
            self.assertEqual(Path(call[call.index("--file") + 1]), folder / "p.rs")
            self.assertEqual(Path(call[call.index("--out") + 1]), folder / "reduced")
            self.assertIn("--level=interp", call)
            self.assertEqual(call[call.index("--max-minutes") + 1], "1.5")
        if os.name != "nt":
            self.assertEqual([shlex.split(line) for line in re.findall(r"^- `(.+)`$", summary, re.M)], reductions)

    def test_interpreter_crashes_are_red_but_not_reduced(self):
        status, _, calls, summary = self.night({1: {"interp": "crashed"}}, extra=["--interp-every", "1"])
        self.assertEqual(status, 1)
        self.assertIn("2000000001 (interp, crashed)", summary)
        self.assertTrue(all(call[2].endswith("run.py") for call in calls))

    def test_retry_keeps_the_log_of_an_incomplete_night(self):
        status, _, _, _ = self.night(last_text=lambda _: "earlier failure\n", last_status=2)
        self.assertEqual(status, 2)
        self.assertEqual(self.night()[0], 0)
        log = (self.out / "log.txt").read_text(encoding="utf-8")
        self.assertLess(log.index("earlier failure"), log.index(f"seed {self.FIRST}: default same"))

    def test_repeating_a_seed_cannot_report_or_replay_an_old_reduction(self):
        outcomes = {0: {"default": "differs"}}
        self.night(outcomes)
        self.assertEqual(self.result["reduced"], [self.FIRST])
        old = self.out / self.result["found"] / f"seed-{self.FIRST}"
        status, said, calls, summary = self.night(outcomes, reduce_status=2)
        self.assertEqual((status, self.result["reduced"]), (1, []))
        current = self.out / self.result["found"] / f"seed-{self.FIRST}"
        self.assertTrue((old / "reduced" / "p.rt").is_file())
        self.assertFalse((current / "reduced").exists())
        self.assertTrue((current / "reduce.txt").is_file())
        self.assertIn("Reduced seeds: none", summary)
        self.assertIn(str(current), summary)
        self.assertNotIn(str(old), said + summary)
        self.assertEqual(Path(calls[-1][calls[-1].index("--file") + 1]), current / "p.rs")


# A small stand-in for the Rattle compiler: it takes the arguments that a build script takes (`p.rt OUT [flags]`), builds the program
# with rustc, and when a flag is -O3 it makes the program print one line more. So a program differs at -O3 and at no other level.
STAND_IN = """import subprocess, sys
src, out, flags = sys.argv[1], sys.argv[2], sys.argv[3:]
text = open(src, encoding="utf-8").read().replace("#![dialect(Rust)]\\n", "", 1)
if "-O3" in flags:
    text = text.replace("fn main() {", 'fn main() { println!("planted");', 1)
open("stand_in.rs", "w", encoding="utf-8", newline="\\n").write("\\n" + text)
sys.exit(subprocess.run(["rustc", "--edition", "2021", "-A", "warnings", "-A", "arithmetic_overflow", "-A", "unconditional_panic",
                         "stand_in.rs", "-o", out]).returncode)
"""


def stand_in_compiler(folder):
    """The path of a build script (build.sh, or build.cmd on Windows) that runs STAND_IN."""
    script = Path(folder, "stand_in.py")
    script.write_text(STAND_IN, encoding="utf-8")
    if os.name == "nt":
        build = Path(folder, "build.cmd")
        build.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8", newline="")
    else:
        build = Path(folder, "build.sh")
        build.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        build.chmod(0o755)
    return build


@unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
class RealProcesses(unittest.TestCase):
    """The commands that night.py and the documentation give, really started, with the stand-in for the compiler. A fake runner
    had hidden that `--level -O3` ends with "expected one argument", and that a relative `--rattle` is not found from the
    temporary folder that the builds run in."""

    def test_reduce_py_takes_level_with_equals_and_a_relative_rattle(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            build = stand_in_compiler(folder)
            Path(folder, "p.rs").write_text("\nfn extra() -> u8 { 3 }\nfn main() {\n    let a = extra();\n    println!(\"{}\", a);\n}\n")
            done = subprocess.run([sys.executable, "-B", str(HERE / "reduce.py"), "--rattle", build.name, "--file", "p.rs",
                                   "--level=-O3", "--out", "small", "--max-minutes", "3"], cwd=folder, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            small = Path(folder, "small", "p.rt").read_text()
            self.assertNotIn("extra", small)
            self.assertIn("fn main", small)
            bare = subprocess.run([sys.executable, "-B", str(HERE / "reduce.py"), "--rattle", build.name, "--file", "p.rs",
                                   "--level", "-O3"], cwd=folder, capture_output=True, text=True)
            self.assertNotEqual(bare.returncode, 0)  # the bare form is what the documentation no longer says

    def test_night_py_really_runs_run_py_and_reduce_py_and_keeps_the_small_program(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            build = stand_in_compiler(folder)
            out = Path(folder, "night")
            done = subprocess.run([sys.executable, "-B", str(HERE / "night.py"), "--rattle", str(build), "--out", str(out), "--first-seed", "7",
                                   "--minutes", "0.05", "--reduce-minutes", "2"], cwd=folder, capture_output=True, text=True)
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)  # a difference at -O3
            seeds = sorted(p for p in Path(out, "found").glob("seed-*"))
            self.assertTrue(seeds, done.stdout)
            kept = [p for p in seeds if Path(p, "reduced", "p.rt").exists()]
            self.assertTrue(kept, "no reduced program: " + "".join(Path(p, "reduce.txt").read_text() for p in seeds if Path(p, "reduce.txt").exists()))
            original = Path(kept[0], "p.rs").read_text().count("\n")
            self.assertLess(Path(kept[0], "reduced", "p.rt").read_text().count("\n"), original)


class Difference(unittest.TestCase):
    def test_equal_runs(self):
        self.assertIsNone(run.difference(ran(), ran()))

    def test_another_output(self):
        self.assertIn("line 2", run.difference(ran(out=b"1\n2\n"), ran(out=b"1\n3\n")))
        self.assertIn("(ended)", run.difference(ran(out=b"1\n2\n"), ran(out=b"1\n")))

    def test_a_difference_only_in_the_line_endings_names_a_byte_and_not_an_absent_line(self):
        for reference, got, byte in ((b"1\n2\n", b"1\n2", 4), (b"1\r\n2\r\n", b"1\n2\n", 2)):
            with self.subTest(reference=reference, got=got):
                found = run.difference(ran(out=reference), ran(out=got))
                self.assertIsNotNone(found, "a differing output is a difference")
                self.assertNotIn("(ended)", found)
                self.assertIn("line endings differ", found)
                self.assertIn(f"differ at byte {byte}:", found)
                self.assertEqual(reduce.kind_of(found), "output")

    def test_another_exit_status(self):
        self.assertIn("exit status", run.difference(ran(), ran(run.RATTLE_PANIC[0])))

    def test_the_documented_status_of_a_panic_is_no_difference(self):
        self.assertIsNone(run.difference(ran(101, err=RUSTC_PANIC), ran(run.RATTLE_PANIC[0], err=RATTLE_PANIC)))

    def test_a_panic_in_128_bit_arithmetic_has_no_place_but_the_message(self):
        reference = ran(101, err=RUSTC_PANIC)
        self.assertIsNone(run.difference(reference, ran(run.RATTLE_PANIC[0], err=b"panicked: attempt to add with overflow\n")))
        self.assertIn("panic", run.difference(reference, ran(run.RATTLE_PANIC[0], err=b"panicked: attempt to subtract with overflow\n")))

    def test_a_signed_128_bit_division_says_zero_and_overflow_in_one_message(self):
        divide = RUSTC_PANIC.replace(b"attempt to add with overflow", b"attempt to divide with overflow")
        merged = b"panicked: attempt to divide by zero, or with overflow\n"
        self.assertIsNone(run.difference(ran(101, err=divide), ran(run.RATTLE_PANIC[0], err=merged)))
        self.assertIsNone(run.difference(ran(101, err=divide.replace(b"with overflow", b"by zero")), ran(run.RATTLE_PANIC[0], err=merged)))
        self.assertIn("panic", run.difference(ran(101, err=RUSTC_PANIC), ran(run.RATTLE_PANIC[0], err=merged)))

    def test_rattle_says_a_range_out_of_bounds_in_fewer_words(self):
        short = b"panicked at p.rt:3:47:\nrange out of bounds, or not on a char boundary\n"
        for message in (b"slice index starts at 2 but ends at 1", b"range end index 9 out of range for slice of length 4",
                        b"byte index 3 is not a char boundary; it is inside 'x' (bytes 2..4) of `abc`", b"begin <= end (4 <= 2) when slicing `ab`"):
            err = RUSTC_PANIC.replace(b"attempt to add with overflow", message)
            self.assertIsNone(run.difference(ran(101, err=err), ran(run.RATTLE_PANIC[0], err=short)), message)
        self.assertIn("panic", run.difference(ran(101, err=RUSTC_PANIC), ran(run.RATTLE_PANIC[0], err=short)))

    def test_the_messages_of_rustc_1_100_for_a_cut_string_and_a_bad_range(self):
        short = b"panicked at p.rt:3:47:\nrange out of bounds, or not on a char boundary\n"
        for message in (b"end byte index 2 is not a char boundary; it is inside '\xc3\xa9' (bytes 1..3 of string)",
                        b"start byte index 2 is not a char boundary; it is inside '\xc3\xa9' (bytes 1..3 of string)",
                        b"end byte index 20 is out of bounds for string of length 6",
                        b"start byte index 20 is out of bounds for string of length 6", b"byte range starts at 4 but ends at 2",
                        b"range start index 4 out of range for slice of length 3"):
            err = RUSTC_PANIC.replace(b"attempt to add with overflow", message)
            self.assertIsNone(run.difference(ran(101, err=err), ran(run.RATTLE_PANIC[0], err=short)), message)

    def test_a_panic_must_be_the_same_one(self):
        reference = ran(101, err=RUSTC_PANIC)
        for err in (RATTLE_PANIC.replace(b"add", b"subtract"), RATTLE_PANIC.replace(b":3:", b":4:"), b""):
            self.assertIn("panic", run.difference(reference, ran(run.RATTLE_PANIC[0], err=err)))
        self.assertIn("panicked", run.difference(reference, ran(0)))

    def test_a_program_that_does_not_end(self):
        self.assertIn("in time", run.difference(ran(), ran(None)))

    def test_refusal_and_crash(self):
        self.assertTrue(run.refusal(ran(1, b"", b"error[E0599]: no method named `x`\n")))
        self.assertFalse(run.refusal(ran(1, b"", b"panicked at a.rt:1:1:\nerror")))
        self.assertFalse(run.refusal(ran(0xC000001D, b"", b"error")))


class Interpreter(unittest.TestCase):
    def test_library_mir_shares_one_deadline_across_compiler_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ["mir.py", "--rattle", "build.sh", "--sources", folder, "--out", str(Path(folder, "mir")), "--timeout", "10"]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(mir.time, "monotonic", side_effect=[0, 1, 8]), \
                    mock.patch.object(subprocess, "run", side_effect=[None, subprocess.TimeoutExpired("rattle", 2)]) as compiler:
                with self.assertRaises(SystemExit) as stopped:
                    mir.main()
                self.assertEqual(stopped.exception.code, 124)
                self.assertEqual([call.kwargs["timeout"] for call in compiler.call_args_list], [9, 2])

    def check(self, outcome, expected, reference=ran(), interpreted=ran(), lowered=ran()):
        with tempfile.TemporaryDirectory() as work:
            options = mock.Mock(rattle=Path(work, "build.sh"), std_mir=Path(work), build_timeout=60, run_timeout=5)
            Path(work, "p.rtm").write_bytes(b"")
            if outcome is not None:
                Path(work, "outcome").write_text(outcome, encoding="utf-8")
            with mock.patch.object(run, "limited", side_effect=[lowered, interpreted]) as limited:
                kind, detail = run.interpret(work, options, reference, [])
            self.assertEqual(kind, expected, detail)
            command, _, timeout = limited.call_args_list[0].args
            self.assertEqual((command[1], command[-1], timeout), ("mir", "p.rt", 60))
            self.assertIn("--checks", command)
            self.assertIn("--lossy-casts", command)
            if lowered.status == 0:
                command, _, timeout = limited.call_args_list[1].args
                self.assertEqual((command[1], command[-1], timeout), ("interpret", "p.rtm", 5))
                for name in mir.LIBRARIES:
                    self.assertIn(str(Path(work, f"{name}.rtm")), command)

    def test_program_status_comes_from_the_file(self):
        self.check("returned 0\n", "same")
        self.check("exited with status 37\n", "same", ran(37))
        self.check("exited with status 1\n", "differs")
        self.check("returned 0\n", "differs", interpreted=ran(out=b"2\n"))

    def test_only_a_matching_panic_agrees(self):
        reference = ran(101, err=RUSTC_PANIC)
        self.check("aborted: UserAbort\n  thread 1, in main", "same", reference, ran(err=RATTLE_PANIC))
        self.check("aborted: UserAbort", "differs", reference, ran(err=RATTLE_PANIC.replace(b":3:", b":4:")))
        self.check("aborted: UserAbort", "differs", reference)
        self.check("exited with status 132", "differs", reference, ran(err=RATTLE_PANIC))
        self.check("aborted: StackOverflow", "crashed", reference, ran(err=RATTLE_PANIC))

    def test_preview_4_reports_the_program_stopping_twice(self):
        reference = ran(101, err=RUSTC_PANIC)
        stopped = b"error: the program was stopped, since it "
        panic = RATTLE_PANIC + stopped + b"aborted: UserAbort\n"
        self.check("aborted: UserAbort\n  thread 0, in main", "same", reference, ran(1, err=panic))
        self.check("aborted: UserAbort", "differs", reference, ran(1, err=panic.replace(b":3:", b":4:")))
        for outcome, kind in (("ran out of steps", "slow"), ("needs a system call that the interpreter doesn't have", "refused")):
            self.check(outcome, kind, interpreted=ran(1, err=stopped + outcome.encode() + b"\n"))
        for outcome in (None, "returned 0", "ran out of steps", "aborted: OutOfMemory"):
            self.check(outcome, "crashed", reference, ran(1, err=panic))
        self.check("aborted: UserAbort", "crashed", reference, ran(1, err=RATTLE_PANIC))
        self.check("aborted: UserAbort", "crashed", reference, ran(2, err=panic))

    def test_refusals_failures_and_limits(self):
        self.check(None, "refused", lowered=ran(1, err=b"error: not supported"))
        self.check(None, "crashed", lowered=ran(1, err=b"internal compiler error"))
        self.check("returned 0", "crashed", interpreted=ran(1, err=b"error: incompatible MIR"))
        self.check(None, "slow", lowered=ran(None))
        self.check(None, "slow", interpreted=ran(None))
        self.check("ran out of steps", "slow")
        self.check("needs a system call that the interpreter doesn't have", "refused")
        for outcome in (None, "", "returned 256", "returned 0 garbage", "deadlocked", "faulted: Overflow"):
            self.check(outcome, "crashed")

    def test_a_missing_library_cannot_silently_disable_comparisons(self):
        # A package with all that interpretation needs except one library's MIR, so that nothing else can be missing.
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ):
            os.environ.pop("RATTLE_STD", None)
            build = Path(tmp) / "build.sh"
            std = mir.standard_library(build)
            std.mkdir()
            files = [std / f"{name}.{ext}" for name in ("core", "std") for ext in ("rti", "rtc")]
            files += [std / f"{name}.rtm" for name in mir.LIBRARIES if name != "alloc"]
            for path in (build, mir.compiler(build), *files):
                path.touch()
            for entry, args in ((run.parse, ["--interp-every", "1"]), (reduce.main, ["--level=interp", "--seed", "6"])):
                with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as error:
                    entry(["--rattle", str(build), *args])
                self.assertEqual(error.exception.code, 2)
                self.assertIn("alloc.rtm", err.getvalue())


class Run(unittest.TestCase):
    """main(), with a fake in place of both compilers and of the programs."""

    def campaign(self, rattle_build=ran(), rattle_run=ran(), rustc_build=ran(), extra=(), reference=ran()):
        def limited(command, cwd, seconds):
            name = Path(command[0]).name
            if name == "rustc":
                return rustc_build
            if name == "build.sh":
                if rattle_build.status == 0:
                    Path(cwd, command[2]).write_bytes(b"")
                return rattle_build
            return reference if name.startswith("reference") else rattle_run

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(run, "limited", limited):
            script = Path(folder, "build.sh")
            script.write_text("")
            if "--interp-every" in extra:
                mir.compiler(script).touch()
                std = Path(folder, "std")
                std.mkdir()
                for name in mir.LIBRARIES:
                    for suffix in ("rtm", "rti", "rtc"):
                        (std / f"{name}.{suffix}").touch()
            out, said = Path(folder, "out"), io.StringIO()
            with contextlib.redirect_stdout(said):
                status = run.main(["--rattle", str(script), "--seeds", "2", "--out", str(out), *extra])
            kept = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            return status, said.getvalue(), kept

    @mock.patch.dict(os.environ, RATTLE_STD="")
    def test_interpretation_follows_the_cadence_and_keeps_a_difference(self):
        with mock.patch.object(
                run, "interpret", return_value=("differs", "output")) as interpret:
            status, said, kept = self.campaign(extra=["--start", "17", "--interp-every", "3", "--interp-offset", "8"])
        self.assertEqual(status, 1)
        interpret.assert_called_once()
        self.assertIn("seed 18: default same; interp differs", said)
        self.assertIn("seed-18/report.txt", kept)

    def test_no_difference(self):
        status, said, kept = self.campaign(extra=["--o3-every", "2", "--baseline-every", "2", "--whole-program-every", "1"])
        self.assertEqual((status, kept), (0, []))
        self.assertRegex(said, r"-O3 +same +1\b")
        self.assertRegex(said, r"--baseline +same +1\b")
        self.assertRegex(said, r"-O3 --whole-program +same +2\b")
        self.assertRegex(said, r"default +same +2\b")

    def test_a_difference_keeps_the_seed_and_the_file(self):
        status, said, kept = self.campaign(rattle_run=ran(out=b"2\n"))
        self.assertEqual(status, 1)
        self.assertIn("seed 1: default differs", said)
        self.assertEqual(kept[:3], ["seed-0/p.rs", "seed-0/p.rt", "seed-0/report.txt"])

    def test_a_refused_program_is_no_miscompilation(self):
        status, said, kept = self.campaign(rattle_build=ran(1, b"", b"error: no such thing\n"))
        self.assertEqual(status, 2)  # nothing was compared
        self.assertIn("refused 2 times: error: no such thing", said)
        self.assertNotIn("differs", said)
        self.assertEqual(len(kept), 6)

    def test_a_build_timeout_is_slow_but_a_hung_native_program_differs(self):
        status, said, _ = self.campaign(rattle_build=ran(None))
        self.assertEqual(status, 2)
        self.assertIn("default slow", said)
        status, said, _ = self.campaign(rattle_run=ran(None))
        self.assertEqual(status, 1)
        self.assertIn("default differs", said)

    def test_a_compiler_crash(self):
        status, said, _ = self.campaign(rattle_build=ran(139, b"", b""))
        self.assertEqual(status, 1)
        self.assertIn("crashed", said)

    def test_rustc_and_reference_timeouts_count_as_slow(self):
        for side in ("rustc_build", "reference"):
            with self.subTest(side=side):
                status, said, kept = self.campaign(**{side: ran(None)})
                self.assertEqual(status, 2)
                self.assertRegex(said, r"rustc +slow +2\b")
                self.assertNotIn("generator", said)
                self.assertIn("seed-0/report.txt", kept)

    def test_rustc_refusing_is_a_fault_of_the_generator(self):
        status, said, _ = self.campaign(rustc_build=ran(1, b"", b"error: bad\n"))
        self.assertEqual(status, 2)
        self.assertIn("generator", said)


if __name__ == "__main__":
    unittest.main()
