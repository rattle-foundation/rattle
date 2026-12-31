#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# Modified by the Rattle Foundation contributors, 2026.
# SPDX-License-Identifier: Apache-2.0
"""Planted compiler faults, to show that a group of forms can find what it is for.

A fault is a rewrite of a generated program into a program that behaves the way a faulty compiler's build would. `mutate(text, name)`
makes it. A test builds the original and the rewrite with rustc and compares stdout, status and panic reports. Both sides use rustc's
panic status. `PLANTS` says which group each fault belongs to. The tests also check that the base and other groups do not
write the text that the rewrite looks for.
"""
import argparse
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate  # noqa: E402
import run  # noqa: E402

PRIMS = ["i8", "i16", "i32", "i64", "i128", "isize", "u8", "u16", "u32", "u64", "u128", "usize"]
TRAIT = """
trait Planted: Sized { fn m_oshr(self, n: u32) -> (Self, bool); fn m_oshl(self, n: u32) -> (Self, bool); }
macro_rules! planted { ($($t:ty),*) => { $( impl Planted for $t {
    fn m_oshr(self, n: u32) -> ($t, bool) { (self >> (n % <$t>::BITS), n > <$t>::BITS) }
    fn m_oshl(self, n: u32) -> ($t, bool) { (self << (n % <$t>::BITS), n >= <$t>::BITS + 1) }
} )* } }
planted!(@);
""".replace("@", ", ".join(PRIMS))


def shift_at_the_width(text):
    """overflowing_shr says "overflowed" one amount too late (at BITS + 1, not at BITS)."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if re.search(r'println!\("h\d+ ', line):  # only the lines that the group `shifts` writes
            lines[i] = line.replace(".overflowing_shr(", ".m_oshr(").replace(".overflowing_shl(", ".m_oshl(")
    made = "\n".join(lines)
    return made + TRAIT if made != text else text


def cast_that_wraps(text):
    """A float literal cast to a narrow integer wraps through i64 instead of saturating."""
    return re.sub(r"\((-?(?:127\.5|128\.0|255\.5|256\.0|65535\.9|65536\.0|2147483647\.5|2147483648\.0|4294967295\.5|4294967296\.0|"
                  r"2147483649\.0|129\.0|128\.5|1e19|1e30|9\.3e18))(f32|f64)\) as (u8|i8|u16|i16|u32|i32)\b", r"(((\1\2) as i64) as \3)", text)


def question_mark_that_does_not_return(text):
    """`?` on an Option goes on with a default instead of returning None."""
    # A zero after checked_mul would always fail the following checked_sub(7), hiding the fault.
    return text.replace("let y = x.checked_sub(7)?;", "let y = x.checked_sub(7).unwrap_or(0);")


def inclusive_range_at_the_top(text):
    """`lo..=T::MAX` ends one early, like an exclusive range."""
    return re.sub(r"\.\.=((?:u8|i8|u16|i16)::MAX)\)", r"..\1)", text)


def exit_code_cut(text):
    """The status of `process::exit` is cut to its low three bits."""
    return re.sub(r"std::process::exit\(([^;]*)\);", r"std::process::exit((\1) & 7);", text)


def panic_message_of_expect(text):
    """The message that `expect` shows on a None is cut short."""
    return text.replace('.expect("no sum")', '.expect("no")')


def depth_by_min(text):
    """The depth of a recursive tree takes the shallower side instead of the deeper."""
    return text.replace("1 + l.depth().max(r.depth())", "1 + l.depth().min(r.depth())")


def apply_one_short(text):
    """A generic function with a `where F: Fn(T) -> T` applies its function once too few."""
    return text.replace("for _ in 0..n { v = f(v); }", "for _ in 0..n.saturating_sub(1) { v = f(v); }")


def counter_one_behind(text):
    """The `impl FnMut() -> u32` that a function returns hands out the old state, not the new one."""
    return text.replace("move || { c += 1; c }", "move || { c += 1; c - 1 }")


def update_ignores_the_base(text):
    """Struct update syntax takes the fields it does not name from the default, not from the base."""
    return text.replace("..base.clone() }", "..RCfg::default() }")


def atomic_add_without_the_step(text):
    """A thread's atomic add leaves out one term."""
    return text.replace("t.fetch_add(i + j,", "t.fetch_add(i,")


def rounded_twice(text):
    """An f64 initializer passes through single precision."""
    return re.sub(r"(let mut f\d+: f64 = )(.+);$", r"\1(\2) as f32 as f64;", text, flags=re.M)


def late_capture(text):
    """A move closure sees the copy after the next assignment, instead of at creation."""
    return re.sub(r"(let g = move \|z: \w+\| z.wrapping_add\((cap\d+)\).wrapping_mul\(3\);)(\n +)(\2 = \2.wrapping_add\(1\);)",
                  r"\4\3\1", text)


def missing_drop(text):
    """Drop glue skips the user destructor."""
    return text.replace('impl Drop for D { fn drop(&mut self) { println!("drop {}", self.0); } }', '')


def leaked_operand(text):
    """Lose the already constructed operand when the second `?` returns early."""
    return text.replace("parcel(n + 6, stop != 1)?",
                        "{ let p = parcel(n + 6, stop != 1)?; if stop == 2 { std::mem::forget(p); None } else { Some(p) } }")


def reversed_operands(text):
    """Drop two fields in the wrong order without changing which values are dropped."""
    return text.replace("parcel(n + 6, stop != 1)?, moved", "moved, parcel(n + 6, stop != 1)?")


def lost_resume_write(text):
    """On resuming the first await the write through the stored borrow is lost."""
    return text.replace("drop(held);\n    *state += 2;", "drop(held);")


def early_release(text):
    """A capture is released on entry instead of after the first await."""
    return text.replace("    drop(held);\n", "").replace("let _local = Ticket(2);", "drop(held); let _local = Ticket(2);")


def early_place(text):
    """Choose the destination before evaluating the RHS even for two primitive integers."""
    return text.replace("row[at] += { at = end; change };", "row[at] += { at = end; &change };")


def late_generic_place(text):
    """After monomorphization, wrongly use primitive evaluation order for a type parameter."""
    return text.replace("row[at] += { at = to; item };", "at = to; row[at] += item;")


def swapped_scrutinees(text):
    """A match on a pair of enums projects the two tuple slots in reverse order."""
    return text.replace("match (v, w) {", "match (w, v) {")


def right_operand_first(text):
    """Evaluate the right operand first, even though both operands change x."""
    return text.replace("{ x += 1; x } + { x *= 2; x }", "{ x *= 2; x } + { x += 1; x }")


def slice_at_zero(text):
    """Slicing computes the right length but fails to advance the data pointer."""
    return re.sub(r"(let s = &(?:mut )?[aw]\d+)\[lo\.\.hi\];", r"\1[..hi - lo];", text)


def nul_ends_string(text):
    """A string literal stops at the first zero byte."""
    return text.replace(r'"\0\x01\x7f"', '""')


def truncated_constant(text):
    """Only the low byte of a folded integer constant reaches the program."""
    return re.sub(r"^const (K\d+): (\w+) = (.+);$", r"const \1: \2 = (\3) as u8 as \2;", text, flags=re.M)


def lost_reborrow_store(text):
    """The write through a reborrow hits a copy of the referent."""
    return text.replace("let q = &mut *r;", "let q = &mut { *r };")


def lost_outer_tag(text):
    """Writing Some(None) loses the outer discriminant, as if zero denoted both missing values."""
    return text.replace("std::mem::replace(slot, new)", "std::mem::replace(slot, new.flatten().map(Some))")


def captured_macro_argument(text):
    """A passed identifier resolves to the macro's local of the same name instead of the caller's."""
    return text.replace("sum + $base", "sum + base")


def ungrouped_macro_argument(text):
    """Expand the tokens of `a + n` in place of one operand: `b * a + n` instead of `b * (a + n)`."""
    return text.replace("$($term:expr),+", "$($term:ident $op:tt $n:literal),+").replace(
        "base * $term;", "base * $term $op $n;")


PLANTS = {"shift_at_the_width": ("shifts", shift_at_the_width), "cast_that_wraps": ("casts", cast_that_wraps),
          "question_mark_that_does_not_return": ("tryops", question_mark_that_does_not_return),
          "inclusive_range_at_the_top": ("flow", inclusive_range_at_the_top), "exit_code_cut": ("exits", exit_code_cut),
          "panic_message_of_expect": ("exits", panic_message_of_expect),
          "depth_by_min": ("recenums", depth_by_min), "apply_one_short": ("wheres", apply_one_short),
          "counter_one_behind": ("implargs", counter_one_behind), "update_ignores_the_base": ("updates", update_ignores_the_base),
          "atomic_add_without_the_step": ("threads", atomic_add_without_the_step),
          "lost_outer_tag": ("niches", lost_outer_tag),
          "captured_macro_argument": ("macros", captured_macro_argument),
          "ungrouped_macro_argument": ("macros", ungrouped_macro_argument),
          "leaked_operand": ("cleanup", leaked_operand), "reversed_operands": ("cleanup", reversed_operands),
          "lost_resume_write": ("async", lost_resume_write), "early_release": ("async", early_release),
          "early_place": ("places", early_place), "late_generic_place": ("places", late_generic_place),
          "rounded_twice": ("floats", rounded_twice), "late_capture": ("closures", late_capture),
          "missing_drop": ("drop", missing_drop), "swapped_scrutinees": ("patterns", swapped_scrutinees),
          "right_operand_first": ("order", right_operand_first), "slice_at_zero": ("slices", slice_at_zero),
          "nul_ends_string": ("strings", nul_ends_string), "truncated_constant": ("consts", truncated_constant),
          "lost_reborrow_store": ("refs", lost_reborrow_store)}


def mutate(text, name):
    return PLANTS[name][1](text)


def rustc_run(work, source, rustc):
    Path(work, "p.rs").write_text("\n" + source, encoding="utf-8", newline="\n")
    program = "program" + run.EXE
    built = run.limited([rustc, *run.RUSTC_FLAGS, "p.rs", "-o", program], work, 300)
    if built.status != 0:
        raise RuntimeError(f"rustc status {built.status}: " + built.err.decode("utf-8", "replace")[-600:])
    result = run.limited([str(Path(work, program))], work, 30)
    if result.status is None or not 0 <= result.status < 128:
        raise RuntimeError(f"program status {result.status}")
    return result


def observed(result):
    # panic_of discards the column, notes and backtrace from each rustc report.
    return result.status, result.out, run.panic_of(result.err) if result.status == 101 else None


def differs(clean, changed):
    status, out, panic = clean
    other_status, other_out, other_panic = changed
    if status != other_status or out != other_out:
        return True
    if panic is None or other_panic is None:
        return panic != other_panic
    line, message = panic
    other_line, other_message = other_panic
    return message != other_message or (line is not None and other_line is not None and line != other_line)


def measure(seeds, rustc="rustc", plants=PLANTS, features=None):
    """First witness for each fault in this range. Share the clean run across rewrites of one seed."""
    caught = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        for seed in seeds:
            source = generate.generate(seed, features)
            clean = None
            for name, (_, fault) in plants.items():
                if name in caught:
                    continue
                changed = fault(source)
                if changed == source:
                    continue
                try:
                    if clean is None:
                        clean = observed(rustc_run(work, source, rustc))
                    if differs(clean, observed(rustc_run(work, changed, rustc))):
                        caught[name] = seed
                except RuntimeError as error:
                    raise RuntimeError(f"{name}, seed {seed}: {error}") from error
            if len(caught) == len(plants):
                break
    return caught


def main():
    parser = argparse.ArgumentParser(description="Count planted faults caught within a night's range of seeds.")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--seeds", type=int, required=True)
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    if args.seeds <= 0:
        parser.error("--seeds must be positive")
    seeds = range(args.start, args.start + args.seeds)
    try:
        caught = measure(seeds, args.rustc)
    except (OSError, RuntimeError) as error:
        parser.error(str(error))
    for name, (group, _) in PLANTS.items():
        witness = f"seed {caught[name]}" if name in caught else "missed"
        print(f"{group} {name}: {witness}")
    print(f"seeds {seeds.start}..{seeds.stop - 1}: {len(caught)}/{len(PLANTS)} caught")


if __name__ == "__main__":
    main()
