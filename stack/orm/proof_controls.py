#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Plants bugs in a copy of src/sql.rt, and looks that the proof refuses each: a proof that takes anything says nothing.

stack/controls.py does the same for the tests. This needs Bazel and a compiler in rattle/build/rattle, as the proof does.
It first proves the copy without a bug, so that a refusal has no other cause.

Usage: proof_controls.py [OPTION OF BAZEL...]
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = "src/sql.rt"
# What stands in the file once, the bug in its place, and the function whose proof has to fail.
BUGS = [
    ("(None, Some(_)) => false,", "(None, Some(_)) => true,", "is_window"),
    ("name.len() <= 63", "name.len() <= 64", "is_name"),
    ("&& !is_own(name.as_bytes())", "", "is_name"),
    (' || starts_with(name, b"sqlite_")', "", "is_own"),
    ("*first == *b && starts_with", "*first != *b && starts_with", "starts_with"),
    ("*b == b'(' && is_size(later)", "*b == b'(' || is_size(later)", "ends_type"),
    ("if has_column(later, cell.column) {", "if has_column(rest, cell.column) {", "are_different"),
    ("are_cells(cells) && are_different(cells) && filter_fits", "are_cells(cells) && filter_fits", "can_ask"),
    ('Places::Colon => out.push_str(":")', 'Places::Colon => out.push_str("$")', "mark"),
    ('Op::Lt => out.push_str(" < ")', 'Op::Lt => out.push_str(" > ")', "comparison"),
    ('out.push_str(" NULLS LAST")', 'out.push_str(" NULLS FIRST")', "direction"),
    ("filter.is_none() && dialect.needs_where", "dialect.needs_where", "where_changed"),
    ("where_filter(dialect, filter, out, values);\n    order_by(dialect, order, out);", "order_by(dialect, order, out);", "select_rows"),
    ("mark(dialect, values.len(), out);", "mark(dialect, 1, out);", "value"),
    ("!more.is_empty()\n                && are_long(more, cells.len())", "are_long(more, cells.len())", "can_ask"),
    ("if row.len() != length {", "if row.len() > length {", "are_long"),
    ('out.push_str(", (");', 'out.push_str(",(");', "more_rows"),
    ("insert(dialect, table, cells, out, values);\n    more_rows(", "more_rows(", "insert_many"),
    ("&& !same(other.as_bytes(), table.as_bytes())", "", "can_ask"),
    ('out.push_str(" LEFT JOIN ");', 'out.push_str(" JOIN ");', "join_on"),
    ("qualified(dialect, table, left, out);", "qualified(dialect, other, left, out);", "join_on"),
    ('name(dialect, table, out);\n    out.push_str(".");', 'name(dialect, table, out);\n    out.push_str(",");', "qualified"),
    ("qualified_names(dialect, other, others, true, out);", "qualified_names(dialect, other, others, false, out);", "join_rows"),
    ("qualified_filter(dialect, table, filter, out, values);\n    qualified_order", "where_filter(dialect, filter, out, values);\n    qualified_order", "join_rows"),
    ('Aggregate::Min => out.push_str("SELECT MIN(")', 'Aggregate::Min => out.push_str("SELECT MAX(")', "fold_start"),
    ("is_name(table) && is_name(column) && filter_fits(filter)", "is_name(table) && filter_fits(filter)", "can_ask"),
    ("name(dialect, table, out);\n    where_filter(dialect, filter, out, values);\n}\n\n#[never_panics]\nfn fold_start",
     "name(dialect, table, out);\n}\n\n#[never_panics]\nfn fold_start", "count"),
    ('out.push_str(") FROM ");', 'out.push_str(") FROM  ");', "folded"),
    ('"TRUE", "SUM", "MIN", "MAX",', '"TRUE", "MIN", "MAX",', "is_keyword"),
    ("Type::Int => dialect.int_type,", "Type::Int => dialect.bool_type,", "sql_type"),
    ("if same_type(*ty, T::ty()) { Some(None) } else { None }", "Some(None)", "impl-Field-for-Option-T-read"),
]


def prove(folder, options):
    command = ["bazel", "build", *options, "//:sql"]
    done = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return done.returncode, done.stdout


def main(options):
    text = (HERE / SOURCE).read_text()
    # Beside orm, since MODULE.bazel finds rattle/ from there.
    folder = Path(tempfile.mkdtemp(prefix=".orm-proof-", dir=HERE.parent))
    missed = 0
    try:
        shutil.copytree(HERE, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("bazel-*"))
        status, output = prove(folder, options)
        if status:
            print(output)
            sys.exit("the proof fails without any bug, so nothing can be said of the bugs")
        for right, wrong, function in BUGS:
            if text.count(right) != 1:
                sys.exit(f"{SOURCE} has {text.count(right)} times: {right}")
            (folder / SOURCE).write_text(text.replace(right, wrong))
            status, output = prove(folder, options)
            refused = [name for name in re.findall(r"error: `([\w-]+)` has goals that its tactic doesn't prove", output)]
            if status == 1 and function in refused:
                print(f"ok   {function}: {wrong}")
            else:
                missed += 1
                print(f"FAIL {function}: {wrong}\n     Bazel ended with {status}, and refused {refused or 'nothing'}\n{output[-3000:]}")
    finally:
        subprocess.run(["bazel", "shutdown"], cwd=folder, capture_output=True)
        shutil.rmtree(folder)
    print(f"proof controls: {len(BUGS) - missed} of {len(BUGS)} refused")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
