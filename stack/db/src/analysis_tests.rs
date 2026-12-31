// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Tests for the errors that must not depend on the rows a table holds:
//! `sum` and `avg` refuse an argument known not to be a number — a negated
//! or an arithmetic one over TEXT — before any row is read, and a plain
//! SELECT, an UPDATE and a DELETE refuse a column the table does not have,
//! on an empty table as on a full one. The properties named in the docs of
//! `aggregate.rs` and `lib.rs`.

use crate::engine::{self, Output, Tables};
use crate::parse;
use crate::value::Value;

fn int(n: i64) -> Value {
    Value::Int(n)
}

fn text(t: &str) -> Value {
    Value::Text(t.into())
}

/// Runs `sql` with no parameters on tables in memory.
fn run(tables: &mut Tables, sql: &str) -> Result<Output, String> {
    let (statement, wanted) = parse::parse(sql)?;
    assert_eq!(wanted, 0, "{sql}");
    engine::run(tables, &statement, &[]).map_err(|e| e.to_string())
}

fn rows(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    run(tables, sql).unwrap().rows
}

// ---- sum and avg refuse a negated text argument up front -----------------

#[test]
fn sum_and_avg_refuse_a_negated_text_column_whatever_the_rows_hold() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (r TEXT)").unwrap();
    // An empty table: no row is ever read, so the refusal comes before any row.
    for sql in ["SELECT sum(-r) FROM e", "SELECT avg(-r) FROM e"] {
        assert!(run(&mut t, sql).unwrap_err().contains("can't take text"), "{sql}");
    }
    // Once rows hold text the same queries fail the same way.
    run(&mut t, "INSERT INTO e VALUES ('x'), (NULL)").unwrap();
    for sql in ["SELECT sum(-r) FROM e", "SELECT avg(-r) FROM e"] {
        assert!(run(&mut t, sql).unwrap_err().contains("can't take text"), "{sql}");
    }
    // A negated INTEGER column is a number: it sums, and over no rows it is NULL.
    run(&mut t, "CREATE TABLE n (x INTEGER)").unwrap();
    assert_eq!(rows(&mut t, "SELECT sum(-x) FROM n"), vec![vec![Value::Null]]);
    run(&mut t, "INSERT INTO n VALUES (2), (3)").unwrap();
    assert_eq!(rows(&mut t, "SELECT sum(-x) FROM n"), vec![vec![int(-5)]]);
    // -5 over 2, truncating like `/`.
    assert_eq!(rows(&mut t, "SELECT avg(-x) FROM n"), vec![vec![int(-2)]]);
}

#[test]
fn sum_and_avg_refuse_an_arithmetic_text_argument_whatever_the_rows_hold() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (r TEXT)").unwrap();
    // An empty table: an arithmetic operation with a known text operand can
    // never yield a number, so it is refused before any row is read, as
    // `sum(r)` already is.
    for sql in [
        "SELECT sum(r + 0) FROM e",
        "SELECT avg(r * 2) FROM e",
        "SELECT sum(r - 1) FROM e",
        "SELECT sum(r / 2) FROM e",
        "SELECT sum('a' + 1) FROM e",
    ] {
        assert!(run(&mut t, sql).unwrap_err().contains("can't take text"), "{sql}");
    }
    // Once rows hold text the same queries fail the same way.
    run(&mut t, "INSERT INTO e VALUES ('x')").unwrap();
    for sql in ["SELECT sum(r + 0) FROM e", "SELECT avg(r * 2) FROM e"] {
        assert!(run(&mut t, sql).unwrap_err().contains("can't take text"), "{sql}");
    }
    // An arithmetic expression over INTEGER is a number, and a text operand
    // is refused even over an INTEGER column.
    run(&mut t, "CREATE TABLE n (x INTEGER)").unwrap();
    assert_eq!(rows(&mut t, "SELECT sum(x + 1) FROM n"), vec![vec![Value::Null]]);
    run(&mut t, "INSERT INTO n VALUES (2), (3)").unwrap();
    assert_eq!(rows(&mut t, "SELECT sum(x + 1) FROM n"), vec![vec![int(7)]]);
    assert_eq!(rows(&mut t, "SELECT sum(x * 2) FROM n"), vec![vec![int(10)]]);
    assert!(run(&mut t, "SELECT sum(x * 'a') FROM n").unwrap_err().contains("can't take text"));
    // min and max still take text.
    assert_eq!(rows(&mut t, "SELECT min(r) FROM e"), vec![vec![text("x")]]);
}

// ---- a plain SELECT refuses an unknown column whatever the rows hold -----

#[test]
fn a_plain_select_refuses_an_unknown_column_on_an_empty_table() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (x INTEGER)").unwrap();
    // An empty table: no row is ever read, so the name is checked before any row.
    for sql in [
        "SELECT nope FROM e",
        "SELECT x, nope FROM e",
        "SELECT x FROM e WHERE nope = 1",
        "SELECT x FROM e ORDER BY nope",
        "SELECT count(*) FROM e WHERE nope = 1",
    ] {
        assert!(run(&mut t, sql).unwrap_err().contains("no column nope"), "{sql}");
    }
    // Known columns over an empty table still give the SQL result.
    assert!(rows(&mut t, "SELECT x FROM e").is_empty());
    assert_eq!(rows(&mut t, "SELECT count(*) FROM e"), vec![vec![int(0)]]);
    // Once rows exist, the same unknown column fails the same way.
    run(&mut t, "INSERT INTO e VALUES (1), (2)").unwrap();
    for sql in [
        "SELECT nope FROM e",
        "SELECT x, nope FROM e",
        "SELECT x FROM e WHERE nope = 1",
        "SELECT x FROM e ORDER BY nope",
        "SELECT count(*) FROM e WHERE nope = 1",
    ] {
        assert!(run(&mut t, sql).unwrap_err().contains("no column nope"), "{sql}");
    }
    assert_eq!(rows(&mut t, "SELECT x FROM e ORDER BY x DESC"), vec![vec![int(2)], vec![int(1)]]);
}

// ---- an UPDATE or a DELETE refuses a wrong name before any row ------------

#[test]
fn an_update_or_a_delete_refuses_an_unknown_column_whatever_the_rows_hold() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (x INTEGER, y INTEGER)").unwrap();
    for held in [0, 2] {
        for sql in [
            "DELETE FROM e WHERE nope = 1",
            // No row has this `x`, so of none is the right side read.
            "DELETE FROM e WHERE x = 5 AND nope = 1",
            "UPDATE e SET x = 1 WHERE nope = 1",
            "UPDATE e SET x = 1 WHERE x = 5 AND nope = 1",
            "UPDATE e SET x = 1, y = nope WHERE x = 5",
            "UPDATE e SET nope = 1 WHERE x = 5",
        ] {
            assert!(run(&mut t, sql).is_err_and(|why| why.contains("no column nope")), "{sql} of {held} rows");
        }
        if held == 0 {
            run(&mut t, "INSERT INTO e VALUES (1, 1), (2, 2)").unwrap();
        }
    }
    // With the names of the table both do their work.
    assert_eq!(run(&mut t, "UPDATE e SET y = x + 1 WHERE x = 5 OR y > 0").unwrap().changed, 2);
    assert_eq!(run(&mut t, "DELETE FROM e WHERE x = 5 OR y = 3").unwrap().changed, 1);
    assert_eq!(rows(&mut t, "SELECT x, y FROM e"), vec![vec![int(1), int(2)]]);
}

#[test]
fn an_update_sets_a_column_once() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (x INTEGER, y INTEGER)").unwrap();
    run(&mut t, "INSERT INTO e VALUES (1, 3), (2, 4)").unwrap();
    assert!(run(&mut t, "UPDATE e SET x = 2, y = 3, x = 4").is_err_and(|why| why.contains("a column is named twice")));
    assert_eq!(rows(&mut t, "SELECT x, y FROM e"), vec![vec![int(1), int(3)], vec![int(2), int(4)]]);
    // Two columns may change places: both sides read the old row.
    assert_eq!(run(&mut t, "UPDATE e SET x = y, y = x").unwrap().changed, 2);
    assert_eq!(rows(&mut t, "SELECT x, y FROM e"), vec![vec![int(3), int(1)], vec![int(4), int(2)]]);
}

// ---- an ORDER BY by the answer's names and places ------------------------

#[test]
fn an_order_by_takes_the_names_and_the_places_of_the_answer() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (x INTEGER, y INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE f (z INTEGER, count INTEGER)").unwrap();
    run(&mut t, "INSERT INTO e VALUES (2, 20), (3, 10), (1, 30)").unwrap();
    run(&mut t, "INSERT INTO f VALUES (1, 7), (2, 8), (3, 7)").unwrap();
    // A number is a place in the answer and a name is the answer's before the table's, as to SQL.
    for (sql, wanted) in [
        ("SELECT x FROM e ORDER BY 1", [1, 2, 3]),
        ("SELECT x FROM e ORDER BY (1) DESC", [3, 2, 1]),
        ("SELECT x FROM e GROUP BY x ORDER BY 1 DESC", [3, 2, 1]),
        ("SELECT y AS x FROM e ORDER BY x", [10, 20, 30]),
        ("SELECT 0 - x AS x FROM e ORDER BY x", [-3, -2, -1]),
        ("SELECT 0 - a.x AS x FROM e a JOIN f ON a.x = f.z ORDER BY x", [-3, -2, -1]),
    ] {
        assert_eq!(rows(&mut t, sql), wanted.map(|x| vec![int(x)]), "{sql}");
    }
    for sql in ["SELECT x FROM e ORDER BY 0", "SELECT x FROM e ORDER BY y, 2"] {
        assert!(run(&mut t, sql).is_err_and(|why| why.contains("the answer has columns 1 to")), "{sql}");
    }
    for sql in ["SELECT x, y AS x FROM e ORDER BY x", "SELECT *, 0 - x AS x FROM e ORDER BY x", "SELECT count, count(*) FROM f GROUP BY count ORDER BY count"] {
        assert!(run(&mut t, sql).is_err_and(|why| why.contains("ambiguous")), "{sql}");
    }
    // A name that means the same column in both places, a qualified one, one that only the table has, and an expression.
    for (sql, wanted) in [
        ("SELECT x FROM e ORDER BY x", [1, 2, 3]),
        ("SELECT e.x FROM e ORDER BY x", [1, 2, 3]),
        ("SELECT x AS x FROM e ORDER BY e.x DESC", [3, 2, 1]),
        ("SELECT x AS y FROM e ORDER BY e.y", [3, 2, 1]),
        ("SELECT x AS z FROM e ORDER BY y DESC", [1, 2, 3]),
        ("SELECT x AS y FROM e ORDER BY 0 - y", [1, 2, 3]),
        ("SELECT a.x FROM e a JOIN f ON a.x = f.z ORDER BY x DESC", [3, 2, 1]),
        ("SELECT x FROM e GROUP BY x ORDER BY x", [1, 2, 3]),
    ] {
        assert_eq!(rows(&mut t, sql), wanted.map(|x| vec![int(x)]), "{sql}");
    }
}
