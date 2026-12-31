// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Tests for each property named in the docs of `lib.rs`.

use crate::engine::{self, Output, Tables};
use crate::file::{self, MAGIC};
use crate::lock_tests::reopened;
use crate::parse::{self, MAX_DEPTH};
use crate::store::Database;
use crate::value::Value;
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

fn int(n: i64) -> Value {
    Value::Int(n)
}

fn text(t: &str) -> Value {
    Value::Text(t.into())
}

/// A fresh path in the temp folder, with no file there yet.
fn scratch(name: &str) -> PathBuf {
    static N: AtomicUsize = AtomicUsize::new(0);
    let dir = std::env::temp_dir().join(format!("db-{}-{}-{name}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir.join("test.db")
}

/// Runs `sql` with no parameters on tables in memory.
fn run(tables: &mut Tables, sql: &str) -> Result<Output, String> {
    run_with(tables, sql, &[])
}

fn run_with(tables: &mut Tables, sql: &str, params: &[Value]) -> Result<Output, String> {
    let (statement, wanted) = parse::parse(sql)?;
    assert_eq!(wanted, params.len(), "{sql}");
    engine::run(tables, &statement, params).map_err(|e| e.to_string())
}

fn rows(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    run(tables, sql).unwrap().rows
}

/// A table `item (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price INTEGER)`
/// with three rows.
fn shop() -> Tables {
    let mut tables = Tables::new();
    run(&mut tables, "CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price INTEGER)").unwrap();
    run(&mut tables, "INSERT INTO item VALUES (1, 'tea', 3), (2, 'cake', NULL), (3, 'bread', 2)").unwrap();
    tables
}

/// FNV-1a 64, as the file's sum, so a test can craft a file whose sum is good.
fn sum(bytes: &[u8]) -> u64 {
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for &b in bytes {
        hash ^= u64::from(b);
        hash = hash.wrapping_mul(0x0100_0000_01b3);
    }
    hash
}

fn resum(mut body: Vec<u8>) -> Vec<u8> {
    let check = sum(&body);
    body.extend_from_slice(&check.to_le_bytes());
    body
}

// ---- the SQL subset ---------------------------------------------------

#[test]
fn every_statement_of_the_subset_runs() {
    let mut t = shop();
    assert_eq!(rows(&mut t, "SELECT name FROM item WHERE id = 2"), vec![vec![text("cake")]]);
    assert_eq!(run(&mut t, "UPDATE item SET price = 5 WHERE name = 'cake'").unwrap().changed, 1);
    assert_eq!(rows(&mut t, "SELECT price FROM item WHERE id = 2"), vec![vec![int(5)]]);
    assert_eq!(run(&mut t, "DELETE FROM item WHERE price > 2").unwrap().changed, 2);
    assert_eq!(rows(&mut t, "SELECT id FROM item"), vec![vec![int(3)]]);
    run(&mut t, "DROP TABLE item").unwrap();
    assert!(run(&mut t, "SELECT * FROM item").unwrap_err().contains("no table item"));
    run(&mut t, "DROP TABLE IF EXISTS item").unwrap();
    run(&mut t, "CREATE TABLE IF NOT EXISTS a (x INT)").unwrap();
    run(&mut t, "CREATE TABLE IF NOT EXISTS a (x INT)").unwrap();
    assert!(run(&mut t, "CREATE TABLE a (x INT)").unwrap_err().contains("there already"));
}

#[test]
fn keywords_and_names_are_case_insensitive_and_a_semicolon_may_end_it() {
    let mut t = shop();
    assert_eq!(rows(&mut t, "select NAME from ITEM where Id = 1;"), vec![vec![text("tea")]]);
}

/// Where PostgreSQL's lexer ends it (`comment` in its `scan.l`), so that one text means the same to both.
#[test]
fn a_comment_ends_at_a_line_feed_or_a_carriage_return() {
    let mut t = shop();
    for end in ["\n", "\r", "\r\n"] {
        let sql = format!("SELECT id FROM item --the dear ones{end}WHERE price > 2");
        assert_eq!(rows(&mut t, &sql), vec![vec![int(1)]], "{end:?}");
    }
    // Nothing else ends it.
    for other in [" ", "\t", "\u{b}", "\u{c}", "\u{85}", "\u{2028}"] {
        let sql = format!("SELECT id FROM item --all of them{other}WHERE price > 2");
        assert_eq!(rows(&mut t, &sql).len(), 3, "{other:?}");
    }
}

#[test]
fn select_orders_limits_offsets_and_counts() {
    let mut t = shop();
    assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY name"), vec![vec![int(3)], vec![int(2)], vec![int(1)]]);
    assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY id DESC LIMIT 2"), vec![vec![int(3)], vec![int(2)]]);
    assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY id LIMIT 1 OFFSET 1"), vec![vec![int(2)]]);
    // NULL sorts first.
    assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY price"), vec![vec![int(2)], vec![int(3)], vec![int(1)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE price IS NOT NULL"), vec![vec![int(2)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item LIMIT 2 OFFSET 0"), vec![vec![int(3)]]);
    let out = run(&mut t, "SELECT id, price * 2 AS double, name || '!' FROM item WHERE id = 1").unwrap();
    assert_eq!(out.columns, vec!["id", "double", "column3"]);
    assert_eq!(out.rows, vec![vec![int(1), int(6), text("tea!")]]);
    assert!(run(&mut t, "SELECT id FROM item LIMIT -1").unwrap_err().contains("LIMIT"));
    assert!(run(&mut t, "SELECT count(*), id FROM item").is_err());
}

#[test]
fn anything_outside_the_subset_is_an_error() {
    for sql in [
        "SELECT * FROM item JOIN other",
        "ALTER TABLE item ADD x INT",
        "CREATE TABLE f (x REAL)",
        "SELECT * FROM item; DROP TABLE item",
        "SELECT * FROM item WHERE",
        "INSERT INTO item VALUES (1, 'a', 2",
        "SELECT 'unclosed FROM item",
        "SELECT * FROM item WHERE id = 99999999999999999999",
        "CREATE TABLE select (x INT)",
        "SELECT * FROM item #",
        "",
    ] {
        assert!(parse::parse(sql).is_err(), "{sql:?} was taken");
    }
}

#[test]
fn an_expression_too_deep_is_refused_not_overflowed() {
    let deep = format!("SELECT id FROM item WHERE {}1{}", "(".repeat(MAX_DEPTH + 1), ")".repeat(MAX_DEPTH + 1));
    assert!(parse::parse(&deep).unwrap_err().contains("nests deeper"));
    let nots = format!("SELECT id FROM item WHERE {}1", "NOT ".repeat(MAX_DEPTH + 1));
    assert!(parse::parse(&nots).unwrap_err().contains("nests deeper"));
    let ok = format!("SELECT id FROM item WHERE {}1{}", "(".repeat(8), ")".repeat(8));
    assert!(parse::parse(&ok).is_ok());
}

// ---- parameters -------------------------------------------------------

#[test]
fn parameters_are_data_however_they_read() {
    let mut t = shop();
    let evil = text("x'); DROP TABLE item; --");
    run_with(&mut t, "INSERT INTO item VALUES (?, ?, ?)", &[int(9), evil.clone(), Value::Null]).unwrap();
    assert_eq!(run_with(&mut t, "SELECT name FROM item WHERE id = ?", &[int(9)]).unwrap().rows, vec![vec![evil.clone()]]);
    assert_eq!(run_with(&mut t, "SELECT id FROM item WHERE name = ?", &[evil]).unwrap().rows, vec![vec![int(9)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item"), vec![vec![int(4)]]);
}

#[test]
fn a_statement_needs_exactly_as_many_parameters_as_it_has() {
    let path = scratch("params");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    assert_eq!(parse::parse("SELECT x FROM a WHERE x = ? OR x = ?").unwrap().1, 2);
    assert!(db.execute("INSERT INTO a VALUES (?)", &[]).unwrap_err().to_string().contains("1 parameters, 0 were given"));
    assert!(db.execute("INSERT INTO a VALUES (?)", &[int(1), int(2)]).unwrap_err().to_string().contains("1 parameters, 2 were given"));
    assert!(db.execute("INSERT INTO a VALUES (1)", &[int(1)]).is_err());
    assert_eq!(db.execute("SELECT count(*) FROM a", &[]).unwrap().rows, vec![vec![int(0)]]);
    db.execute("INSERT INTO a VALUES (?)", &[int(7)]).unwrap();
    assert_eq!(db.execute("SELECT x FROM a", &[]).unwrap().rows, vec![vec![int(7)]]);
}

// ---- strict typing ----------------------------------------------------

#[test]
fn a_value_that_does_not_fit_its_column_is_refused() {
    let mut t = shop();
    assert!(run(&mut t, "INSERT INTO item VALUES ('4', 'jam', 1)").is_err());
    assert!(run(&mut t, "INSERT INTO item VALUES (4, 5, 1)").is_err());
    assert!(run(&mut t, "UPDATE item SET price = 'cheap' WHERE id = 1").is_err());
    assert_eq!(rows(&mut t, "SELECT price FROM item WHERE id = 1"), vec![vec![int(3)]]);
}

#[test]
fn null_in_a_not_null_column_is_refused() {
    let mut t = shop();
    assert!(run(&mut t, "INSERT INTO item VALUES (4, NULL, 1)").is_err());
    // A column left out is NULL.
    assert!(run(&mut t, "INSERT INTO item (id, price) VALUES (4, 1)").is_err());
    assert!(run(&mut t, "UPDATE item SET name = NULL").is_err());
    run(&mut t, "INSERT INTO item (id, name) VALUES (4, 'jam')").unwrap();
    assert_eq!(rows(&mut t, "SELECT price FROM item WHERE id = 4"), vec![vec![Value::Null]]);
}

#[test]
fn a_repeated_primary_key_is_refused() {
    let mut t = shop();
    assert!(run(&mut t, "INSERT INTO item VALUES (1, 'jam', 1)").is_err());
    assert!(run(&mut t, "INSERT INTO item VALUES (4, 'jam', 1), (4, 'ham', 1)").is_err());
    assert!(run(&mut t, "UPDATE item SET id = 1 WHERE id = 2").is_err());
    // Moving every key by one leaves no two alike, and is taken.
    run(&mut t, "UPDATE item SET id = id + 10").unwrap();
    assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY id"), vec![vec![int(11)], vec![int(12)], vec![int(13)]]);
    // A primary key is never NULL.
    // (leaving it out of the columns gives an id, so the NULL is written here)
    assert!(run(&mut t, "INSERT INTO item (id, name) VALUES (NULL, 'jam')").is_err());
    // The keys that a statement adds are looked for among the table's rows: with more than one of them the search is a
    // bisection over the sorted keys, and a single one is compared with each row instead. Both must find a key that is
    // taken, whether the table holds it or another row of the same statement does, and must take new keys that are not.
    {
        let mut t = shop();
        let before = t.clone();
        // Two new keys, one of which the table holds: the list of them is searched by bisection.
        assert!(run(&mut t, "INSERT INTO item VALUES (9, 'jam', 1), (2, 'ham', 1)").unwrap_err().contains("column id: 2 is there already"));
        // Two new keys that are the same, and the table holds neither.
        assert!(run(&mut t, "INSERT INTO item VALUES (9, 'jam', 1), (9, 'ham', 1)").unwrap_err().contains("column id: 9 is there already"));
        // The same new key three times: it is counted once, and is still refused.
        assert!(run(&mut t, "INSERT INTO item VALUES (9, 'jam', 1), (9, 'ham', 1), (9, 'spam', 1)").unwrap_err().contains("column id: 9 is there already"));
        assert_eq!(t, before, "a refused INSERT changed the table");
        // Keys that are all new go in, in the order of the statement.
        assert_eq!(run(&mut t, "INSERT INTO item VALUES (8, 'jam', 1), (9, 'ham', 1), (7, 'spam', 1)").unwrap().changed, 3);
        let keys = vec![vec![int(1)], vec![int(2)], vec![int(3)], vec![int(7)], vec![int(8)], vec![int(9)]];
        assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY id"), keys);
        // Then one of those is there, and the statement goes in whole or not at all.
        assert!(run(&mut t, "INSERT INTO item VALUES (6, 'a', 1), (7, 'b', 1)").unwrap_err().contains("column id: 7 is there already"));
        assert_eq!(rows(&mut t, "SELECT id FROM item ORDER BY id"), keys);
    }
    // A primary key of text is found by its bytes too: the keys are sorted in the one order the whole crate uses.
    {
        let mut t = Tables::new();
        run(&mut t, "CREATE TABLE w (k TEXT PRIMARY KEY, n INTEGER)").unwrap();
        run(&mut t, "INSERT INTO w VALUES ('b', 1), ('d', 2)").unwrap();
        let before = t.clone();
        // New keys on either side of the ones that are there, and one of them is there.
        assert!(run(&mut t, "INSERT INTO w VALUES ('a', 0), ('z', 0), ('d', 3)").unwrap_err().contains("column k: 'd' is there already"));
        assert_eq!(t, before);
        // 'B' comes before 'a' by its bytes, so it is another key.
        assert_eq!(run(&mut t, "INSERT INTO w VALUES ('B', 3), ('c', 4)").unwrap().changed, 2);
        assert_eq!(rows(&mut t, "SELECT k FROM w ORDER BY k"), vec![vec![text("B")], vec![text("b")], vec![text("c")], vec![text("d")]]);
        // And one of those that just went in is refused now.
        assert!(run(&mut t, "INSERT INTO w VALUES ('c', 5), ('e', 6)").unwrap_err().contains("column k: 'c' is there already"));
    }
}

#[test]
fn a_unique_column_takes_a_value_once_and_null_often() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE u (id INTEGER PRIMARY KEY, name TEXT UNIQUE, tag TEXT NOT NULL UNIQUE, unique INT)").unwrap();
    run(&mut t, "INSERT INTO u VALUES (1, 'a', 'x', 0), (2, NULL, 'y', 0), (3, NULL, 'z', 0)").unwrap();
    let before = t.clone();
    for (sql, why) in [
        ("INSERT INTO u VALUES (4, 'a', 'w', 0)", "column name: 'a' is there already"),
        ("INSERT INTO u VALUES (4, 'b', 'x', 0)", "column tag: 'x' is there already"),
        ("INSERT INTO u VALUES (4, 'b', 'w', 0), (5, 'b', 'v', 0)", "column name: 'b' is there already"),
        ("UPDATE u SET name = 'a' WHERE id = 2", "column name: 'a' is there already"),
        ("UPDATE u SET name = 'c'", "column name: 'c' is there already"),
    ] {
        assert_eq!(run(&mut t, sql).unwrap_err(), why, "{sql}");
        assert_eq!(t, before);
    }
    // A value given up is free, and two rows may swap theirs.
    run(&mut t, "UPDATE u SET name = NULL WHERE id = 1").unwrap();
    run(&mut t, "UPDATE u SET name = 'a' WHERE id = 3").unwrap();
    run(&mut t, "UPDATE u SET tag = tag || 'q'").unwrap();
    run(&mut t, "UPDATE u SET id = 3 - id WHERE id < 3").unwrap();
    assert_eq!(rows(&mut t, "SELECT count(*) FROM u"), vec![vec![int(3)]]);
}

#[test]
fn a_unique_column_is_in_the_file_and_one_without_is_as_before() {
    let flags = |sql: &str| {
        let mut t = Tables::new();
        run(&mut t, sql).unwrap();
        let bytes = file::encode(&t);
        assert_eq!(file::decode(&bytes).unwrap(), t);
        assert!(bytes.starts_with(b"rattle-db 1\n"));
        // One table, one column, no row: the flags are before the count of rows and the sum.
        bytes[bytes.len() - 17]
    };
    assert_eq!(flags("CREATE TABLE a (x INTEGER)"), 0);
    assert_eq!(flags("CREATE TABLE a (x INTEGER NOT NULL)"), 2);
    assert_eq!(flags("CREATE TABLE a (x INTEGER PRIMARY KEY UNIQUE)"), 3);
    assert_eq!(flags("CREATE TABLE a (x INTEGER UNIQUE)"), 4);
    assert_eq!(flags("CREATE TABLE a (x TEXT UNIQUE NOT NULL)"), 6);
    // A crafted file with a repeated value in such a column is refused.
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER)").unwrap();
    run(&mut t, "INSERT INTO a VALUES (1), (1)").unwrap();
    let mut body = file::encode(&t);
    body.truncate(body.len() - 8);
    let at = body.len() - 8 - 2 * 9 - 1;
    assert_eq!(body[at], 0);
    body[at] = 4;
    assert!(file::decode(&resum(body.clone())).unwrap_err().contains("is there already"));
    body[at] = 8;
    assert!(file::decode(&resum(body)).unwrap_err().contains("unknown flags"));
}

#[test]
fn an_insert_that_leaves_the_integer_key_out_gets_the_largest_id_plus_one() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (name TEXT, id INTEGER PRIMARY KEY)").unwrap();
    let insert = |t: &mut Tables, sql: &str| run(t, sql).map(|out| (out.id, out.changed));
    assert_eq!(insert(&mut t, "INSERT INTO a (name) VALUES ('a')"), Ok((Some(1), 1)));
    assert_eq!(insert(&mut t, "INSERT INTO a (name) VALUES ('b'), ('c')"), Ok((Some(3), 2)));
    assert_eq!(rows(&mut t, "SELECT id, name FROM a"), vec![vec![int(1), text("a")], vec![int(2), text("b")], vec![int(3), text("c")]]);
    // Given by the program: no id is given by the database, and the next one follows it.
    assert_eq!(insert(&mut t, "INSERT INTO a (id, name) VALUES (10, 'd')"), Ok((None, 1)));
    assert_eq!(insert(&mut t, "INSERT INTO a VALUES ('e', 7)"), Ok((None, 1)));
    assert_eq!(insert(&mut t, "INSERT INTO a (name) VALUES ('f')"), Ok((Some(11), 1)));
    // The ids of deleted last rows are used again.
    run(&mut t, "DELETE FROM a WHERE id > 7").unwrap();
    assert_eq!(insert(&mut t, "INSERT INTO a (name) VALUES ('g')"), Ok((Some(8), 1)));
    // NULL is not the same as leaving it out.
    assert_eq!(insert(&mut t, "INSERT INTO a (id, name) VALUES (NULL, 'h')").unwrap_err(), "column id may not be NULL");
    assert_eq!(insert(&mut t, "INSERT INTO a VALUES ('h', NULL)").unwrap_err(), "column id may not be NULL");
    // Past the last integer there is no id, and the statement changes nothing.
    run(&mut t, "UPDATE a SET id = 9223372036854775806 WHERE id = 8").unwrap();
    let before = t.clone();
    let error = insert(&mut t, "INSERT INTO a (name) VALUES ('i'), ('j')").unwrap_err();
    assert!(error.contains("no next id"), "{error}");
    assert_eq!(t, before);
    assert_eq!(insert(&mut t, "INSERT INTO a (name) VALUES ('i')"), Ok((Some(i64::MAX), 1)));
}

#[test]
fn only_an_integer_primary_key_gets_an_id_and_no_id_is_below_the_others() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE k (k TEXT PRIMARY KEY, v INTEGER)").unwrap();
    assert_eq!(run(&mut t, "INSERT INTO k (v) VALUES (1)").unwrap_err(), "column k may not be NULL");
    run(&mut t, "CREATE TABLE u (x INTEGER UNIQUE, v INTEGER)").unwrap();
    assert_eq!(run(&mut t, "INSERT INTO u (v) VALUES (1)").unwrap().id, None);
    assert_eq!(rows(&mut t, "SELECT x FROM u"), vec![vec![Value::Null]]);
    run(&mut t, "CREATE TABLE n (id INTEGER PRIMARY KEY, v INTEGER)").unwrap();
    run(&mut t, "INSERT INTO n VALUES (-5, 0)").unwrap();
    assert_eq!(run(&mut t, "INSERT INTO n (v) VALUES (1)").unwrap().id, Some(-4));
}

#[test]
fn a_bad_table_definition_is_refused() {
    let mut t = Tables::new();
    assert!(run(&mut t, "CREATE TABLE a (x INT, x TEXT)").unwrap_err().contains("named twice"));
    assert!(run(&mut t, "CREATE TABLE a (x INT PRIMARY KEY, y INT PRIMARY KEY)").is_err());
    assert!(run(&mut t, "INSERT INTO nope VALUES (1)").is_err());
    run(&mut t, "CREATE TABLE a (x INT, y INT)").unwrap();
    assert!(run(&mut t, "INSERT INTO a (x, x) VALUES (1, 2)").is_err());
    assert!(run(&mut t, "INSERT INTO a VALUES (1)").is_err());
    assert!(run(&mut t, "INSERT INTO a (z) VALUES (1)").is_err());
}

// ---- NULL, overflow, division -----------------------------------------

#[test]
fn null_is_unknown_and_where_keeps_only_true() {
    let mut t = shop();
    // cake's price is NULL: neither = nor != keeps it.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE price = 3"), vec![vec![int(1)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE price != 3"), vec![vec![int(1)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE NOT (price = 3)"), vec![vec![int(1)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE price = NULL"), vec![vec![int(0)]]);
    assert_eq!(rows(&mut t, "SELECT id FROM item WHERE price IS NULL"), vec![vec![int(2)]]);
    // Unknown OR true is true; unknown AND false is false.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE price > 0 OR id = 2"), vec![vec![int(3)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item WHERE NOT (price > 0 AND id = 9)"), vec![vec![int(3)]]);
    assert_eq!(rows(&mut t, "SELECT price + 1 FROM item WHERE id = 2"), vec![vec![Value::Null]]);
    // UPDATE and DELETE skip unknown rows too.
    assert_eq!(run(&mut t, "DELETE FROM item WHERE price < 100").unwrap().changed, 2);
    assert_eq!(rows(&mut t, "SELECT id FROM item"), vec![vec![int(2)]]);
}

#[test]
fn overflow_and_division_by_zero_are_errors_not_numbers() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE n (x INTEGER)").unwrap();
    run_with(&mut t, "INSERT INTO n VALUES (?)", &[int(i64::MAX)]).unwrap();
    for sql in [
        "SELECT x + 1 FROM n",
        "SELECT x * 2 FROM n",
        "SELECT -x - 2 FROM n",
        "SELECT x / 0 FROM n",
        "UPDATE n SET x = x + 1",
    ] {
        assert!(run(&mut t, sql).is_err(), "{sql}");
    }
    run(&mut t, "UPDATE n SET x = -x - 1").unwrap();
    assert_eq!(rows(&mut t, "SELECT x FROM n"), vec![vec![int(i64::MIN)]]);
    assert!(run(&mut t, "SELECT -x FROM n").unwrap_err().contains("overflowed"));
    assert!(run(&mut t, "SELECT x / -1 FROM n").unwrap_err().contains("overflowed"));
    assert_eq!(rows(&mut t, "SELECT 7 / 2 FROM n"), vec![vec![int(3)]]);
    assert!(run(&mut t, "SELECT x + 'a' FROM n").is_err());
    assert!(run(&mut t, "SELECT x FROM n WHERE 'yes'").is_err());
}

#[test]
fn integer_literals_take_their_sign_and_the_boundaries_are_checked() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE n (x INTEGER)").unwrap();
    run(&mut t, "INSERT INTO n VALUES (-9223372036854775808), (-1), (0), (9223372036854775807)").unwrap();
    assert_eq!(
        rows(&mut t, "SELECT x FROM n ORDER BY x"),
        vec![vec![int(i64::MIN)], vec![int(-1)], vec![int(0)], vec![int(i64::MAX)]]
    );
    assert_eq!(rows(&mut t, "SELECT -9223372036854775808 FROM n LIMIT 1"), vec![vec![int(i64::MIN)]]);
    assert_eq!(rows(&mut t, "SELECT 9223372036854775807 FROM n LIMIT 1"), vec![vec![int(i64::MAX)]]);
    assert_eq!(rows(&mut t, "SELECT -9223372036854775807 - 1 FROM n LIMIT 1"), vec![vec![int(i64::MIN)]]);
    for sql in [
        "SELECT 9223372036854775808 FROM n",
        "SELECT -9223372036854775809 FROM n",
        "INSERT INTO n VALUES (9223372036854775808)",
        "INSERT INTO n VALUES (-9223372036854775809)",
    ] {
        assert!(run(&mut t, sql).unwrap_err().contains("too large"), "{sql}");
    }
}

// ---- atomic statements and transactions --------------------------------

#[test]
fn a_failed_statement_changes_nothing() {
    let mut t = shop();
    let before = t.clone();
    // The third row breaks the key: the first two do not go in.
    assert!(run(&mut t, "INSERT INTO item VALUES (4, 'a', 1), (5, 'b', 1), (1, 'c', 1)").is_err());
    // The last row overflows: the first ones are not changed.
    run_with(&mut t, "UPDATE item SET price = ? WHERE id = 3", &[int(i64::MAX)]).unwrap();
    let after_update = t.clone();
    assert!(run(&mut t, "UPDATE item SET price = price + 1").is_err());
    assert_eq!(t, after_update);
    assert!(run(&mut t, "DELETE FROM item WHERE id = 1 OR name + 1 = 1").is_err());
    assert_eq!(t, after_update);
    run_with(&mut t, "UPDATE item SET price = 2 WHERE id = 3", &[]).unwrap();
    assert_eq!(t, before);
}

#[test]
fn rollback_forgets_everything_since_begin() {
    let path = scratch("rollback");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER PRIMARY KEY)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    let committed = fs::read(&path).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    assert!(db.in_transaction());
    db.execute("INSERT INTO a VALUES (2)", &[]).unwrap();
    db.execute("CREATE TABLE b (y TEXT)", &[]).unwrap();
    db.execute("DELETE FROM a WHERE x = 1", &[]).unwrap();
    assert_eq!(db.execute("SELECT x FROM a", &[]).unwrap().rows, vec![vec![int(2)]]);
    // Nothing reaches the file before COMMIT.
    assert_eq!(fs::read(&path).unwrap(), committed);
    db.execute("ROLLBACK", &[]).unwrap();
    assert!(!db.in_transaction());
    assert_eq!(db.execute("SELECT x FROM a", &[]).unwrap().rows, vec![vec![int(1)]]);
    assert!(db.execute("SELECT * FROM b", &[]).is_err());
    assert!(db.execute("ROLLBACK", &[]).is_err());
    assert!(db.execute("COMMIT", &[]).is_err());
}

#[test]
fn a_failed_statement_inside_a_transaction_keeps_the_earlier_ones() {
    let path = scratch("inside");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER PRIMARY KEY)", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    assert!(db.execute("BEGIN", &[]).is_err());
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    assert!(db.execute("INSERT INTO a VALUES (2), (1)", &[]).is_err());
    db.execute("COMMIT", &[]).unwrap();
    let mut again = reopened(&path);
    assert_eq!(again.execute("SELECT x FROM a", &[]).unwrap().rows, vec![vec![int(1)]]);
}

#[test]
fn dropping_the_database_in_a_transaction_forgets_it() {
    let path = scratch("drop");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    drop(db);
    let mut again = Database::open(&path).unwrap();
    assert_eq!(again.execute("SELECT count(*) FROM a", &[]).unwrap().rows, vec![vec![int(0)]]);
}

// ---- durability and the file -------------------------------------------

#[test]
fn what_committed_is_there_when_it_opens_again() {
    let path = scratch("durable");
    let mut db = Database::open(&path).unwrap();
    assert!(!path.exists(), "nothing is written before the first commit");
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, s TEXT NOT NULL, n INTEGER)", &[]).unwrap();
    db.execute("INSERT INTO t VALUES (?, ?, ?)", &[int(-5), text("héllo 'x'\n"), Value::Null]).unwrap();
    db.execute("INSERT INTO t VALUES (?, ?, ?)", &[int(i64::MIN), text(""), int(i64::MAX)]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    db.execute("UPDATE t SET n = 1 WHERE id = -5", &[]).unwrap();
    db.execute("COMMIT", &[]).unwrap();
    drop(db);
    let mut again = Database::open(&path).unwrap();
    let out = again.execute("SELECT * FROM t ORDER BY id", &[]).unwrap();
    assert_eq!(out.columns, vec!["id", "s", "n"]);
    assert_eq!(out.rows, vec![vec![int(i64::MIN), text(""), int(i64::MAX)], vec![int(-5), text("héllo 'x'\n"), int(1)]]);
    // The definition came back too: the key and NOT NULL still hold.
    assert!(again.execute("INSERT INTO t VALUES (-5, 'a', 1)", &[]).is_err());
    assert!(again.execute("INSERT INTO t VALUES (6, NULL, 1)", &[]).is_err());
}

/// The permissions of a file, without its type.
#[cfg(unix)]
fn mode(path: &std::path::Path) -> u32 {
    use std::os::unix::fs::PermissionsExt;
    fs::metadata(path).unwrap().permissions().mode() & 0o777
}

/// Each commit puts a new file in the place of the old one, so the permissions have to be carried over: a file
/// that its owner closed to others must not be open again after the next statement.
#[cfg(unix)]
#[test]
fn a_new_file_is_for_its_owner_alone_and_a_commit_keeps_the_permissions() {
    use std::os::unix::fs::PermissionsExt;
    let path = scratch("mode");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    assert_eq!(mode(&path) & 0o077, 0, "a new file is open to others: {:o}", mode(&path));
    for chosen in [0o600, 0o640, 0o644] {
        fs::set_permissions(&path, fs::Permissions::from_mode(chosen)).unwrap();
        db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
        assert_eq!(mode(&path), chosen, "a commit changed the permissions from {chosen:o} to {:o}", mode(&path));
    }
}

/// The name of the new file is known beforehand, so somebody who can write in the folder can put a link there.
#[cfg(unix)]
#[test]
fn a_commit_does_not_write_through_a_link_at_the_partial_file() {
    let path = scratch("link");
    let other = path.with_file_name("other");
    let partial = path.with_file_name("test.db.rattle-partial");
    fs::write(&other, b"not a database").unwrap();
    std::os::unix::fs::symlink(&other, &partial).unwrap();
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    assert_eq!(fs::read(&other).unwrap(), b"not a database", "the file behind the link was overwritten");
    // The same for a second name of the file.
    fs::hard_link(&other, &partial).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    assert_eq!(fs::read(&other).unwrap(), b"not a database", "the file with two names was overwritten");
    assert!(fs::symlink_metadata(&path).unwrap().is_file() && !partial.exists());
}

/// What a crash left of a new file is no obstacle to the next commit.
#[test]
fn a_leftover_partial_file_is_replaced() {
    let path = scratch("leftover");
    fs::write(path.with_file_name("test.db.rattle-partial"), b"half of it").unwrap();
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    #[cfg(unix)]
    assert_eq!(mode(&path) & 0o077, 0, "the permissions of the leftover stayed: {:o}", mode(&path));
    assert!(!path.with_file_name("test.db.rattle-partial").exists());
    assert_eq!(reopened(&path).execute("SELECT count(*) FROM a", &[]).unwrap().rows, vec![vec![int(0)]]);
}

#[test]
fn the_bytes_round_trip() {
    let t = shop();
    assert_eq!(file::decode(&file::encode(&t)).unwrap(), t);
    assert_eq!(file::decode(&file::encode(&Tables::new())).unwrap(), Tables::new());
}

#[test]
fn a_file_cut_short_anywhere_is_refused_whole() {
    let bytes = file::encode(&shop());
    for end in 0..bytes.len() {
        assert!(file::decode(&bytes[..end]).is_err(), "cut at {end} was read");
    }
}

#[test]
fn a_file_damaged_anywhere_is_refused_whole() {
    let bytes = file::encode(&shop());
    for at in 0..bytes.len() {
        for bit in [0x01u8, 0x80] {
            let mut bad = bytes.clone();
            bad[at] ^= bit;
            assert!(file::decode(&bad).is_err(), "flip {bit:#x} at {at} was read");
        }
    }
    let mut longer = bytes.clone();
    longer.push(0);
    assert!(file::decode(&longer).is_err());
}

#[test]
fn a_crafted_file_with_a_good_sum_is_still_checked() {
    let body = |b: &[u8]| b[..b.len() - 8].to_vec();
    // Two rows with one primary key.
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER PRIMARY KEY)").unwrap();
    run(&mut t, "INSERT INTO a VALUES (1), (2)").unwrap();
    let mut bytes = body(&file::encode(&t));
    let at = bytes.len() - 8;
    bytes[at..].copy_from_slice(&1i64.to_le_bytes());
    assert!(file::decode(&resum(bytes)).unwrap_err().contains("table a"));
    // A huge length is refused before anything is allocated.
    let mut huge = MAGIC.to_vec();
    huge.extend_from_slice(&u64::MAX.to_le_bytes());
    assert!(file::decode(&resum(huge)).unwrap_err().contains("longer than the file"));
    // Text that is not UTF-8.
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (s TEXT)").unwrap();
    run(&mut t, "INSERT INTO a VALUES ('é')").unwrap();
    let mut bytes = body(&file::encode(&t));
    let at = bytes.len() - 1;
    bytes[at] = 0xff;
    assert!(file::decode(&resum(bytes)).unwrap_err().contains("UTF-8"));
    // Something that is not a database file at all.
    assert!(file::decode(b"SQLite format 3\0").is_err());
}

/// `CREATE TABLE` refuses these definitions, so no file that was written holds one, and the engine relies on it: a
/// primary key is never NULL and there is one at most, and a name stands for one column.
#[test]
fn a_crafted_definition_that_create_table_refuses_is_refused_in_a_file_too() {
    // One table `a` with the columns given as a name and flags (1 a primary key, 2 NOT NULL), and one row of NULLs or 1s.
    let file = |columns: &[(u8, u8)], null: bool| {
        let mut body = MAGIC.to_vec();
        body.extend_from_slice(&1u64.to_le_bytes());
        body.extend_from_slice(&1u64.to_le_bytes());
        body.push(b'a');
        body.extend_from_slice(&(columns.len() as u64).to_le_bytes());
        for &(name, flags) in columns {
            body.extend_from_slice(&1u64.to_le_bytes());
            body.extend_from_slice(&[name, 0, flags]);
        }
        body.extend_from_slice(&1u64.to_le_bytes());
        for _ in columns {
            if null {
                body.push(0);
            } else {
                body.push(1);
                body.extend_from_slice(&1i64.to_le_bytes());
            }
        }
        resum(body)
    };
    assert_eq!(file::decode(&file(&[(b'x', 3), (b'y', 0)], false)).unwrap()["a"].rows, vec![vec![int(1), int(1)]]);
    for (columns, null, why) in [
        (&[(b'x', 1), (b'y', 0)][..], true, "may not be NULL"),
        (&[(b'x', 1), (b'y', 0)], false, "may not be NULL"),
        (&[(b'x', 3), (b'y', 3)], false, "one primary key"),
        (&[(b'x', 3), (b'x', 0)], false, "named twice"),
    ] {
        let read = file::decode(&file(columns, null));
        assert!(read.as_ref().is_err_and(|e| e.contains("table a") && e.contains(why)), "{columns:?}: {read:?}");
    }
}

/// A row of no columns takes no bytes, so the bytes that are left would not
/// bound the count of rows, and the same tables written again could not be read.
#[test]
fn a_crafted_table_without_columns_is_refused() {
    let mut body = file::MAGIC.to_vec();
    body.extend_from_slice(&1u64.to_le_bytes());
    body.extend_from_slice(&1u64.to_le_bytes());
    body.push(b'a');
    body.extend_from_slice(&0u64.to_le_bytes());
    body.extend_from_slice(&1u64.to_le_bytes());
    body.extend_from_slice(&0u64.to_le_bytes());
    let why = file::decode(&resum(body)).unwrap_err();
    assert!(why.contains("table a has no columns"), "{why}");
}

#[test]
fn a_file_with_the_old_first_bytes_is_refused_with_its_reason_and_left_alone() {
    let mut old = file::encode(&shop());
    old.truncate(old.len() - 8);
    old.splice(..MAGIC.len(), b"openrattle-db 1\n".iter().copied());
    let old = resum(old);
    let reason = file::decode(&old).unwrap_err();
    assert!(reason.contains("openrattle-db 1") && reason.contains("renamed"), "{reason}");
    // On the disk: opening fails, names the file and the reason, and writes nothing.
    let path = scratch("old-bytes");
    fs::write(&path, &old).unwrap();
    let refused = Database::open(&path).unwrap_err().to_string();
    assert!(refused.contains("test.db") && refused.contains("renamed"), "{refused}");
    assert_eq!(fs::read(&path).unwrap(), old, "the old file was changed");
    assert!(!path.with_extension("db.rattle-partial").exists());
}

#[test]
fn a_damaged_file_on_the_disk_is_refused_on_open() {
    let path = scratch("damaged");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    drop(db);
    let mut bytes = fs::read(&path).unwrap();
    let at = bytes.len() / 2;
    bytes[at] ^= 1;
    fs::write(&path, &bytes).unwrap();
    assert!(Database::open(&path).unwrap_err().to_string().contains("damaged"));
}

#[test]
fn a_failed_commit_leaves_the_old_file_and_the_old_tables() {
    let path = scratch("failed");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    let old = fs::read(&path).unwrap();
    // A folder where the new file must be written makes the write fail.
    let mut partial = path.clone().into_os_string();
    partial.push(".rattle-partial");
    fs::create_dir(&partial).unwrap();
    assert!(db.execute("INSERT INTO a VALUES (2)", &[]).is_err());
    assert_eq!(fs::read(&path).unwrap(), old);
    assert_eq!(db.execute("SELECT x FROM a", &[]).unwrap().rows, vec![vec![int(1)]]);
    // A failed COMMIT keeps the transaction open, so it can be tried again.
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (3)", &[]).unwrap();
    assert!(db.execute("COMMIT", &[]).is_err());
    assert!(db.in_transaction());
    assert_eq!(fs::read(&path).unwrap(), old);
    fs::remove_dir(&partial).unwrap();
    db.execute("COMMIT", &[]).unwrap();
    let mut again = reopened(&path);
    assert_eq!(again.execute("SELECT x FROM a ORDER BY x", &[]).unwrap().rows, vec![vec![int(1)], vec![int(3)]]);
}

#[test]
fn a_read_or_a_no_op_writes_nothing() {
    let path = scratch("noop");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    fs::remove_file(&path).unwrap();
    db.execute("SELECT * FROM a", &[]).unwrap();
    db.execute("DELETE FROM a WHERE x = 1", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    db.execute("COMMIT", &[]).unwrap();
    assert!(!path.exists(), "a statement that changed nothing wrote the file");
}

/// What the engine says about a statement is what the store acts on: a statement it says changed nothing must not
/// have changed a table, and one it says changed something must have. Every statement of the subset is here.
#[test]
fn the_engine_says_whether_a_statement_left_the_tables_as_they_were() {
    let mut t = shop();
    // The statement, the answer it must give, and the rows it must report.
    let said = |t: &mut Tables, sql: &str| {
        let (statement, wanted) = parse::parse(sql).unwrap();
        assert_eq!(wanted, 0, "{sql}");
        let (output, changed) = engine::run_changed(t, &statement, &[]).unwrap();
        (changed, output.changed)
    };
    // A statement that found nothing, or that put back what was there, says that nothing changed.
    assert_eq!(said(&mut t, "DELETE FROM item WHERE id = 99"), (false, 0));
    assert_eq!(said(&mut t, "UPDATE item SET price = price WHERE id = 1"), (false, 1));
    assert_eq!(said(&mut t, "UPDATE item SET price = 4 WHERE id = 99"), (false, 0));
    assert_eq!(said(&mut t, "CREATE TABLE IF NOT EXISTS item (id INTEGER)"), (false, 0));
    assert_eq!(said(&mut t, "DROP TABLE IF EXISTS nothing"), (false, 0));
    assert_eq!(said(&mut t, "SELECT count(*) FROM item"), (false, 0));
    // And one that changed something says so.
    assert_eq!(said(&mut t, "INSERT INTO item VALUES (9, 'jam', 1)"), (true, 1));
    assert_eq!(said(&mut t, "UPDATE item SET price = 4 WHERE id = 1"), (true, 1));
    assert_eq!(said(&mut t, "DELETE FROM item WHERE id = 9"), (true, 1));
    assert_eq!(said(&mut t, "CREATE TABLE made (x INTEGER)"), (true, 0));
    assert_eq!(said(&mut t, "DROP TABLE IF EXISTS made"), (true, 0));
    assert_eq!(said(&mut t, "DROP TABLE IF EXISTS item"), (true, 0));
}

/// An INSERT that the caller built with no rows adds none: it changes nothing, copies no table, and refuses a column
/// the table does not have all the same.
#[test]
fn an_insert_of_no_rows_changes_nothing() {
    use crate::parse::Statement;
    let mut t = shop();
    let before = t.clone();
    let empty = Statement::Insert { table: "item".into(), columns: None, rows: Vec::new() };
    let out = engine::run(&mut t, &empty, &[]).unwrap();
    assert_eq!(out.changed, 0);
    assert_eq!(t, before, "an INSERT of no rows changed the table");
    // A list of the columns it writes is checked as ever, and still no row goes in.
    let named = Statement::Insert { table: "item".into(), columns: Some(vec!["name".into(), "id".into()]), rows: Vec::new() };
    assert_eq!(engine::run(&mut t, &named, &[]).unwrap().changed, 0);
    assert_eq!(t, before);
    let same = Statement::Insert { table: "item".into(), columns: Some(vec!["id".into(), "id".into()]), rows: Vec::new() };
    assert!(engine::run(&mut t, &same, &[]).unwrap_err().to_string().contains("a column is named twice"));
    let missing = Statement::Insert { table: "item".into(), columns: Some(vec!["nope".into()]), rows: Vec::new() };
    assert!(engine::run(&mut t, &missing, &[]).unwrap_err().to_string().contains("no column nope"));
    assert!(engine::run(&mut t, &Statement::Insert { table: "nope".into(), columns: None, rows: Vec::new() }, &[]).unwrap_err().to_string().contains("no table nope"));
    assert_eq!(t, before);
}

/// The store leans on the engine's answer, so a statement that left every value as it was must leave the file alone:
/// an UPDATE that reads a row and writes it back, a DELETE that matches nothing, a table that is there already, and a
/// DROP that finds nothing. A statement that does change a value is written.
#[test]
fn a_statement_that_leaves_every_value_as_it_was_writes_nothing() {
    let path = scratch("same-values");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY, x INTEGER)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1, 1), (2, 2)", &[]).unwrap();
    let before = fs::read(&path).unwrap();
    assert_eq!(db.execute("UPDATE a SET x = x WHERE id = 1", &[]).unwrap().changed, 1);
    assert_eq!(fs::read(&path).unwrap(), before, "an UPDATE that left the values as they were wrote the file");
    assert_eq!(db.execute("UPDATE a SET x = ? WHERE id = 2", &[int(2)]).unwrap().changed, 1);
    assert_eq!(fs::read(&path).unwrap(), before);
    assert_eq!(db.execute("DELETE FROM a WHERE id = 3", &[]).unwrap().changed, 0);
    assert_eq!(fs::read(&path).unwrap(), before);
    db.execute("DROP TABLE IF EXISTS nothing", &[]).unwrap();
    assert_eq!(fs::read(&path).unwrap(), before);
    db.execute("CREATE TABLE IF NOT EXISTS a (id INTEGER PRIMARY KEY, x INTEGER)", &[]).unwrap();
    assert_eq!(fs::read(&path).unwrap(), before);
    // The same file is there after they all ran, and it still holds what it held.
    assert_eq!(reopened(&path).execute("SELECT sum(x) FROM a", &[]).unwrap().rows, vec![vec![int(3)]]);
    // A statement that does change a value is written.
    // More than one row, so that this is about a change and not about how many there are.
    assert_eq!(db.execute("UPDATE a SET x = 5", &[]).unwrap().changed, 2);
    assert_ne!(fs::read(&path).unwrap(), before, "an UPDATE that changed a value wrote nothing");
    assert_eq!(reopened(&path).execute("SELECT sum(x) FROM a", &[]).unwrap().rows, vec![vec![int(10)]]);
}

/// A leftover that somebody else made and still holds open: what a commit writes must not reach it.
#[cfg(unix)]
#[test]
fn a_commit_never_writes_into_a_leftover_that_is_held_open() {
    use std::io::Read;
    let path = scratch("held");
    let partial = path.with_file_name("test.db.rattle-partial");
    fs::write(&partial, b"planted").unwrap();
    let mut held = fs::File::open(&partial).unwrap();
    Database::open(&path).unwrap().execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    let mut seen = Vec::new();
    held.read_to_end(&mut seen).unwrap();
    assert_eq!(seen, b"planted");
}

/// The group's permissions open the file to the group it had, not to the one a new file gets. Needs a second group
/// to give the file to (root, or a supplementary group): it says nothing without one.
#[cfg(unix)]
#[test]
fn a_commit_keeps_the_group_that_may_read_the_database() {
    use std::os::unix::fs::{MetadataExt, PermissionsExt};
    let path = scratch("group");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    let group = fs::metadata(&path).unwrap().gid() + 4321;
    if std::os::unix::fs::chown(&path, None, Some(group)).is_err() {
        return;
    }
    fs::set_permissions(&path, fs::Permissions::from_mode(0o640)).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    let now = fs::metadata(&path).unwrap();
    assert_eq!((now.gid(), now.mode() & 0o777), (group, 0o640));
}

/// A database reached by a link (to another disk, say) stays behind the link.
#[cfg(unix)]
#[test]
fn a_commit_through_a_link_writes_the_file_behind_it() {
    let path = scratch("through");
    let folder = path.parent().unwrap().to_path_buf();
    fs::create_dir(folder.join("volume")).unwrap();
    let target = folder.join("volume/real.db");
    // The link is made before the file is there, and relative to its own folder.
    std::os::unix::fs::symlink("volume/real.db", &path).unwrap();
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    assert!(fs::symlink_metadata(&path).unwrap().file_type().is_symlink(), "the link was replaced");
    let rows = reopened(&target).execute("SELECT x FROM a", &[]).unwrap().rows;
    assert_eq!(rows, vec![vec![int(1)]]);
}

/// A commit by root must not take the file from the user it serves. Says nothing unless it runs as root.
#[cfg(unix)]
#[test]
fn a_commit_by_root_keeps_the_owner() {
    use std::os::unix::fs::MetadataExt;
    let path = scratch("owner");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    if std::os::unix::fs::chown(&path, Some(4321), None).is_err() {
        return;
    }
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    assert_eq!(fs::metadata(&path).unwrap().uid(), 4321);
}

/// Another user's link in a shared folder is not followed where the system would refuse to (Linux's
/// `protected_symlinks`). Says nothing unless it runs as root on such a system.
#[cfg(unix)]
#[test]
fn a_link_that_the_system_refuses_to_follow_is_refused() {
    use std::os::unix::fs::PermissionsExt;
    let path = scratch("planted");
    let shared = path.parent().unwrap().join("shared");
    fs::create_dir(&shared).unwrap();
    fs::set_permissions(&shared, fs::Permissions::from_mode(0o1777)).unwrap();
    let (link, target) = (shared.join("app.db"), path.parent().unwrap().join("own.db"));
    std::os::unix::fs::symlink(&target, &link).unwrap();
    let planted = std::os::unix::fs::lchown(&link, Some(4321), None).is_ok();
    let guarded = fs::read_to_string("/proc/sys/fs/protected_symlinks").is_ok_and(|on| on.trim() == "1");
    if planted && guarded {
        assert!(Database::open(&link).is_err(), "another user's link was followed");
    }
}

#[test]
fn a_column_is_added_to_a_table_and_the_rows_there_have_null_in_it() {
    let path = scratch("alter");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY)", &[]).unwrap();
    db.execute("ALTER TABLE a ADD COLUMN must TEXT NOT NULL", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1, 'x'), (2, 'y')", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    db.execute("ALTER TABLE a ADD COLUMN gone INT", &[]).unwrap();
    db.execute("ROLLBACK", &[]).unwrap();
    db.execute("ALTER TABLE a ADD COLUMN mail TEXT UNIQUE", &[]).unwrap();
    drop(db);
    let mut db = Database::open(&path).unwrap();
    let all = db.execute("SELECT * FROM a ORDER BY id", &[]).unwrap();
    assert_eq!(all.columns, ["id", "must", "mail"]);
    assert_eq!(all.rows, vec![vec![int(1), text("x"), Value::Null], vec![int(2), text("y"), Value::Null]]);
    db.execute("UPDATE a SET mail = 'm' WHERE id = 1", &[]).unwrap();
    for (sql, why) in [
        ("UPDATE a SET mail = 'm' WHERE id = 2", "column mail: 'm' is there already"),
        ("ALTER TABLE a ADD COLUMN n INTEGER NOT NULL", "column n can't be NOT NULL: the rows that are there have no value for it (add it without NOT NULL and fill it with UPDATE)"),
        ("ALTER TABLE a ADD COLUMN n INTEGER PRIMARY KEY", "column n: a primary key can't be added to a table"),
        ("ALTER TABLE a ADD COLUMN mail INTEGER", "column mail is named twice"),
        ("ALTER TABLE b ADD COLUMN n INTEGER", "no table b"),
        ("ALTER TABLE a ADD n INTEGER", "expected COLUMN"),
    ] {
        assert_eq!(db.execute(sql, &[]).unwrap_err().to_string(), why, "{sql}");
    }
    assert_eq!(db.execute("SELECT * FROM a", &[]).unwrap().columns, ["id", "must", "mail"]);
}

/// What a program may try on a table that has data, coming from another database: each refusal says what to do.
#[test]
fn a_change_of_a_table_that_is_not_read_says_what_to_do() {
    let path = scratch("change");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY, name TEXT)", &[]).unwrap();
    let only = "ALTER TABLE only adds a column: none is dropped, renamed or changed (db's README says how to do without)";
    let written = "a constraint is written on a column: ADD COLUMN c TEXT UNIQUE adds one that has it";
    let index = "there are no indexes to create or drop: a PRIMARY KEY or UNIQUE column, as CREATE TABLE or ADD COLUMN makes it, is looked up without one";
    let default = "there is no DEFAULT: an UPDATE fills the rows that are there";
    for (sql, why) in [
        ("ALTER TABLE a DROP COLUMN name", only),
        ("ALTER TABLE a RENAME COLUMN name TO n", only),
        ("ALTER TABLE a RENAME TO b", only),
        ("ALTER TABLE a ALTER COLUMN name TYPE INTEGER", only),
        ("ALTER TABLE a ADD UNIQUE (name)", written),
        ("ALTER TABLE a ADD CONSTRAINT u UNIQUE (name)", written),
        ("CREATE INDEX i ON a (name)", index),
        ("CREATE UNIQUE INDEX i ON a (name)", index),
        ("DROP INDEX i", index),
        ("ALTER TABLE a ADD COLUMN x TEXT DEFAULT 'y'", default),
        ("CREATE TABLE b (x TEXT NOT NULL DEFAULT 'y')", default),
    ] {
        assert_eq!(db.execute(sql, &[]).unwrap_err().to_string(), why, "{sql}");
    }
}

/// The way the README gives to drop or change a column, over a table with rows: all of it in one transaction.
#[test]
fn a_column_is_dropped_by_making_the_table_again_in_one_transaction() {
    let path = scratch("remake");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT NOT NULL)", &[]).unwrap();
    db.execute("INSERT INTO users VALUES (1, 'a', 'n'), (7, 'b', 'm')", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    let rows = db.execute("SELECT id, name FROM users", &[]).unwrap().rows;
    db.execute("DROP TABLE users", &[]).unwrap();
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)", &[]).unwrap();
    for row in &rows {
        db.execute("INSERT INTO users VALUES (?, ?)", row).unwrap();
    }
    db.execute("COMMIT", &[]).unwrap();
    drop(db);
    let mut db = Database::open(&path).unwrap();
    let all = db.execute("SELECT * FROM users", &[]).unwrap();
    assert_eq!(all.columns, ["id", "name"]);
    assert_eq!(all.rows, vec![vec![int(1), text("a")], vec![int(7), text("b")]]);
    assert!(db.execute("SELECT note FROM users LIMIT 0", &[]).is_err());
}

/// As SQLite has it (`SELECT 1 WHERE -1` gives a row): every number but zero is true. NULL sorts first, then
/// numbers, then text by its bytes, as SQLite's BINARY order.
#[test]
fn every_number_but_zero_is_true_and_sorting_orders_every_value() {
    for (value, truth) in [(Value::Null, None), (int(0), Some(false)), (int(1), Some(true)), (int(-1), Some(true)), (int(i64::MIN), Some(true))] {
        assert_eq!(value.truth(), Ok(truth), "{value:?}");
    }
    assert!(text("1").truth().is_err());
    // In ascending order: each is below all that follow.
    let order = [Value::Null, int(i64::MIN), int(-1), int(10), int(i64::MAX), text(""), text("10"), text("2"), text("Z"), text("a"), text("\u{e9}")];
    for (i, a) in order.iter().enumerate() {
        for (j, b) in order.iter().enumerate() {
            assert_eq!(a.sort_cmp(b), i.cmp(&j), "{a:?} {b:?}");
        }
    }
}
