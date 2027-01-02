// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Tests for each property named in the docs of `lib.rs`.

use crate::engine::{self, Output, Tables};
use crate::file::{self, MAGIC};
use crate::parse::{self, MAX_DEPTH};
use crate::print::print;
use crate::store::Database;
use crate::value::Value;
use std::fs;
use std::io::{ErrorKind, Write};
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
    engine::run(tables, &statement, params)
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
    assert!(db.execute("INSERT INTO a VALUES (?)", &[]).unwrap_err().contains("1 parameters, 0 were given"));
    assert!(db.execute("INSERT INTO a VALUES (?)", &[int(1), int(2)]).unwrap_err().contains("1 parameters, 2 were given"));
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
    assert!(run(&mut t, "INSERT INTO item (name) VALUES ('jam')").is_err());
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
    let mut again = Database::open(&path).unwrap();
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
    let partial = path.with_file_name("test.db.partial");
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
    fs::write(path.with_file_name("test.db.partial"), b"half of it").unwrap();
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    #[cfg(unix)]
    assert_eq!(mode(&path) & 0o077, 0, "the permissions of the leftover stayed: {:o}", mode(&path));
    assert!(!path.with_file_name("test.db.partial").exists());
    assert_eq!(Database::open(&path).unwrap().execute("SELECT count(*) FROM a", &[]).unwrap().rows, vec![vec![int(0)]]);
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
    let refused = Database::open(&path).unwrap_err();
    assert!(refused.contains("test.db") && refused.contains("renamed"), "{refused}");
    assert_eq!(fs::read(&path).unwrap(), old, "the old file was changed");
    assert!(!path.with_extension("db.partial").exists());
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
    assert!(Database::open(&path).unwrap_err().contains("damaged"));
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
    partial.push(".partial");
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
    let mut again = Database::open(&path).unwrap();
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
    assert!(engine::run(&mut t, &same, &[]).unwrap_err().contains("a column is named twice"));
    let missing = Statement::Insert { table: "item".into(), columns: Some(vec!["nope".into()]), rows: Vec::new() };
    assert!(engine::run(&mut t, &missing, &[]).unwrap_err().contains("no column nope"));
    assert!(engine::run(&mut t, &Statement::Insert { table: "nope".into(), columns: None, rows: Vec::new() }, &[]).unwrap_err().contains("no table nope"));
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
    assert_eq!(Database::open(&path).unwrap().execute("SELECT sum(x) FROM a", &[]).unwrap().rows, vec![vec![int(3)]]);
    // A statement that does change a value is written.
    // More than one row, so that this is about a change and not about how many there are.
    assert_eq!(db.execute("UPDATE a SET x = 5", &[]).unwrap().changed, 2);
    assert_ne!(fs::read(&path).unwrap(), before, "an UPDATE that changed a value wrote nothing");
    assert_eq!(Database::open(&path).unwrap().execute("SELECT sum(x) FROM a", &[]).unwrap().rows, vec![vec![int(10)]]);
}

/// A leftover that somebody else made and still holds open: what a commit writes must not reach it.
#[cfg(unix)]
#[test]
fn a_commit_never_writes_into_a_leftover_that_is_held_open() {
    use std::io::Read;
    let path = scratch("held");
    let partial = path.with_file_name("test.db.partial");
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
    let rows = Database::open(&target).unwrap().execute("SELECT x FROM a", &[]).unwrap().rows;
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
fn a_short_row_after_a_long_one_keeps_empty_cells_and_no_tail() {
    let output = Output {
        columns: vec!["name".into(), "count".into(), "note".into()],
        rows: vec![vec![text("café\t東京"), int(i64::MIN), text("first\nline")], vec![text(""), int(0), text("")]],
        changed: 0,
    };
    let mut out = Vec::new();
    print(&output, &mut out).unwrap();
    assert_eq!(out, "name\tcount\tnote\ncafé 東京\t-9223372036854775808\tfirst line\n\t0\t\n".as_bytes());
}

/// A reader that goes, or a disk that is full, once it has this many bytes. With `late` it only says so at the flush.
struct Ends {
    left: usize,
    kind: ErrorKind,
    late: bool,
    got: Vec<u8>,
    over: bool,
}

impl Write for Ends {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        assert!(!self.over, "written to after it failed");
        let n = buf.len().min(self.left - self.got.len());
        if n == 0 && !self.late {
            self.over = true;
            return Err(self.kind.into());
        }
        self.got.extend_from_slice(&buf[..n]);
        Ok(if self.late { buf.len() } else { n })
    }

    fn flush(&mut self) -> std::io::Result<()> {
        if self.late { Err(self.kind.into()) } else { Ok(()) }
    }
}

#[test]
fn an_answer_is_printed_a_row_a_line_and_only_a_reader_that_has_gone_is_no_error() {
    let output = Output {
        columns: vec!["id".into(), "a\tb\u{7}".into()],
        rows: vec![vec![int(1), text("x\ny\r\u{9b}\u{1b}[2J")], vec![int(2), Value::Null]],
        changed: 3,
    };
    let whole = b"id\ta b\\u{7}\n1\tx y\\r\\u{9b}\\u{1b}[2J\n2\tNULL\n3 rows changed\n";
    let mut out = Vec::new();
    print(&output, &mut out).unwrap();
    assert_eq!(out, whole);
    let mut out = Vec::new();
    print(&Output { columns: vec![], rows: vec![], changed: 2 }, &mut out).unwrap();
    print(&Output { columns: vec!["id".into()], rows: vec![], changed: 0 }, &mut out).unwrap();
    assert_eq!(out, b"2 rows changed\nid\n");
    for left in 0..whole.len() {
        for late in [false, true] {
            let mut gone = Ends { left, kind: ErrorKind::BrokenPipe, late, got: Vec::new(), over: false };
            assert!(print(&output, &mut gone).is_ok(), "gone after {left} bytes");
            assert_eq!(gone.got, whole[..left]);
            let mut full = Ends { left, kind: ErrorKind::StorageFull, late, got: Vec::new(), over: false };
            assert_eq!(print(&output, &mut full).unwrap_err().kind(), ErrorKind::StorageFull, "full after {left} bytes");
        }
    }
}

#[test]
fn alter_table_add_column_works_rolls_back_and_persists() {
    let path = scratch("alter-table");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT NOT NULL)", &[]).unwrap();
    db.execute("INSERT INTO item VALUES (?, ?)", &[int(1), text("tea")]).unwrap();

    // Outside a transaction: existing rows receive NULL.
    db.execute("ALTER TABLE item ADD COLUMN note TEXT;", &[]).unwrap();
    let got = db.execute("SELECT * FROM item ORDER BY id", &[]).unwrap();
    assert_eq!(got.columns, vec!["id", "name", "note"]);
    assert_eq!(got.rows, vec![vec![int(1), text("tea"), Value::Null]]);

    // Inside a transaction: visible before ROLLBACK, removed after it.
    db.execute("BEGIN", &[]).unwrap();
    db.execute("alter table item add column temp integer", &[]).unwrap();
    assert_eq!(db.execute("SELECT * FROM item", &[]).unwrap().columns, vec!["id", "name", "note", "temp"]);
    db.execute("ROLLBACK", &[]).unwrap();
    let after_rollback = db.execute("SELECT * FROM item", &[]).unwrap();
    assert_eq!(after_rollback.columns, vec!["id", "name", "note"]);
    assert_eq!(after_rollback.rows, vec![vec![int(1), text("tea"), Value::Null]]);
    assert!(db.execute("SELECT temp FROM item", &[]).unwrap_err().contains("no column temp"));

    // Inside a transaction: COMMIT persists across closing and reopening.
    db.execute("BEGIN", &[]).unwrap();
    db.execute("ALTER TABLE item ADD COLUMN score INT", &[]).unwrap();
    db.execute("INSERT INTO item VALUES (?, ?, ?, ?)", &[int(2), text("coffee"), text("dark"), int(9)]).unwrap();
    db.execute("COMMIT", &[]).unwrap();
    drop(db);

    let mut reopened = Database::open(&path).unwrap();
    let got = reopened.execute("SELECT * FROM item ORDER BY id", &[]).unwrap();
    assert_eq!(got.columns, vec!["id", "name", "note", "score"]);
    assert_eq!(
        got.rows,
        vec![
            vec![int(1), text("tea"), Value::Null, Value::Null],
            vec![int(2), text("coffee"), text("dark"), int(9)],
        ]
    );
    reopened.execute("UPDATE item SET note = ? WHERE id = ?", &[text("green"), int(1)]).unwrap();
    assert_eq!(
        reopened.execute("SELECT note FROM item WHERE id = 1", &[]).unwrap().rows,
        vec![vec![text("green")]]
    );

    // NOT NULL is allowed on an empty table, and enforced on later inserts.
    reopened.execute("CREATE TABLE empty (id INTEGER PRIMARY KEY)", &[]).unwrap();
    reopened.execute("ALTER TABLE empty ADD COLUMN tag TEXT NOT NULL", &[]).unwrap();
    assert!(reopened.execute("INSERT INTO empty (id) VALUES (1)", &[]).unwrap_err().contains("may not be NULL"));
    reopened.execute("INSERT INTO empty VALUES (1, ?)", &[text("ok")]).unwrap();
    assert_eq!(reopened.execute("SELECT * FROM empty", &[]).unwrap().rows, vec![vec![int(1), text("ok")]]);

    // `alter`, `add` and `column` stay usable as table and column names.
    reopened.execute("CREATE TABLE words (id INTEGER, add INTEGER)", &[]).unwrap();
    reopened.execute("ALTER TABLE words ADD COLUMN column TEXT", &[]).unwrap();
    reopened.execute("INSERT INTO words VALUES (1, 2, 'ok')", &[]).unwrap();
    assert_eq!(reopened.execute("SELECT add, column FROM words", &[]).unwrap().rows, vec![vec![int(2), text("ok")]]);
    let _ = std::fs::remove_file(&path);
}

#[test]
fn alter_table_add_column_refuses_bad_changes_without_altering_table() {
    let path = scratch("alter-refused");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT)", &[]).unwrap();
    db.execute("INSERT INTO item VALUES (1, 'tea')", &[]).unwrap();

    for (sql, want) in [
        ("ALTER TABLE nope ADD COLUMN x INTEGER", "no table nope"),
        ("ALTER TABLE item ADD COLUMN code INTEGER PRIMARY KEY", "PRIMARY KEY"),
        ("ALTER TABLE item ADD COLUMN code INTEGER PRIMARY KEY NOT NULL", "PRIMARY KEY"),
        ("ALTER TABLE item ADD COLUMN note TEXT NOT NULL", "may not be NULL"),
        ("ALTER TABLE item ADD COLUMN NAME TEXT", "named twice"),
        ("ALTER TABLE item ADD COLUMN bad REAL", "INTEGER or TEXT"),
        ("ALTER TABLE item ADD x INTEGER", "expected COLUMN"),
        ("ALTER TABLE item DROP COLUMN name", "expected ADD"),
    ] {
        let err = db.execute(sql, &[]).unwrap_err();
        assert!(err.contains(want), "{sql}: got {err:?}, wanted {want:?}");
    }

    // A failed ALTER TABLE inside a transaction preserves earlier changes.
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO item VALUES (2, 'water')", &[]).unwrap();
    assert!(db.execute("ALTER TABLE item ADD COLUMN note TEXT NOT NULL", &[]).is_err());
    db.execute("COMMIT", &[]).unwrap();

    let got = db.execute("SELECT * FROM item ORDER BY id", &[]).unwrap();
    assert_eq!(got.columns, vec!["id", "name"]);
    assert_eq!(got.rows, vec![vec![int(1), text("tea")], vec![int(2), text("water")]]);
    let _ = std::fs::remove_file(&path);
}
