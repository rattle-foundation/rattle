// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Tests for `JOIN ... ON`, aliases and qualified column names.

use crate::engine::{self, Output, Tables};
use crate::join::{MAX_JOINS, MAX_JOIN_COLUMNS, MAX_JOIN_ROWS, MAX_JOIN_WORK};
use crate::parse;
use crate::value::Value;

fn int(n: i64) -> Value {
    Value::Int(n)
}

fn text(t: &str) -> Value {
    Value::Text(t.into())
}

fn run_with(tables: &mut Tables, sql: &str, params: &[Value]) -> Result<Output, String> {
    let (statement, wanted) = parse::parse(sql)?;
    assert_eq!(wanted, params.len(), "{sql}");
    engine::run(tables, &statement, params).map_err(|e| e.to_string())
}

fn run(tables: &mut Tables, sql: &str) -> Result<Output, String> {
    run_with(tables, sql, &[])
}

fn rows(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    run(tables, sql).unwrap().rows
}

fn refused(tables: &mut Tables, sql: &str, why: &str) {
    let error = run(tables, sql).unwrap_err();
    assert!(error.contains(why), "{sql}: {error}");
}

/// Tea has two sales, bread one, cake none and no price.
fn shop() -> Tables {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price INTEGER)").unwrap();
    run(&mut t, "INSERT INTO item VALUES (1, 'tea', 3), (2, 'cake', NULL), (3, 'bread', 2)").unwrap();
    run(&mut t, "CREATE TABLE sale (id INTEGER PRIMARY KEY, item_id INTEGER, total INTEGER)").unwrap();
    run(&mut t, "INSERT INTO sale VALUES (1, 1, 3), (2, 1, 5), (3, 3, 2)").unwrap();
    t
}

#[test]
fn a_join_keeps_the_pairs_the_condition_holds_for() {
    let mut t = shop();
    let expected = vec![vec![text("tea"), int(3)], vec![text("tea"), int(5)], vec![text("bread"), int(2)]];
    // The lookup by key and the pair by pair loop give the same rows in the
    // same order.
    for on in ["item.id = sale.item_id", "sale.item_id = item.id", "item.id = sale.item_id AND 1"] {
        assert_eq!(rows(&mut t, &format!("SELECT item.name, sale.total FROM item JOIN sale ON {on}")), expected, "{on}");
        assert_eq!(rows(&mut t, &format!("SELECT name, total FROM item INNER JOIN sale ON {on}")), expected, "{on}");
    }
}

#[test]
fn null_never_matches() {
    let mut t = shop();
    run(&mut t, "INSERT INTO sale VALUES (4, NULL, NULL)").unwrap();
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item JOIN sale ON item.id = sale.item_id"), vec![vec![int(3)]]);
    // Cake's price and the fourth total are both NULL.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item JOIN sale ON item.price = sale.total"), vec![vec![int(2)]]);
}

#[test]
fn aliases_qualify_and_star_names_the_columns_plainly() {
    let mut t = shop();
    let out = run(&mut t, "SELECT i.name, s.total AS paid FROM item AS i JOIN sale s ON i.id = s.item_id WHERE s.total > 2 ORDER BY s.total DESC").unwrap();
    assert_eq!(out.columns, vec!["name", "paid"]);
    assert_eq!(out.rows, vec![vec![text("tea"), int(5)], vec![text("tea"), int(3)]]);
    let out = run(&mut t, "SELECT * FROM item JOIN sale ON item.id = sale.item_id LIMIT 1").unwrap();
    assert_eq!(out.columns, vec!["id", "name", "price", "id", "item_id", "total"]);
    assert_eq!(out.rows, vec![vec![int(1), text("tea"), int(3), int(1), int(1), int(3)]]);
    // A table joined to itself needs an alias.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item a JOIN item b ON a.id < b.id"), vec![vec![int(3)]]);
    refused(&mut t, "SELECT * FROM item JOIN item ON 1", "named twice");
}

#[test]
fn aggregates_and_groups_work_over_a_join() {
    let mut t = shop();
    let out = run(&mut t, "SELECT i.name, sum(s.total), count(*) FROM item i JOIN sale s ON i.id = s.item_id GROUP BY name HAVING count(s.id) > 0 ORDER BY sum(total) DESC").unwrap();
    assert_eq!(out.columns, vec!["name", "column2", "count"]);
    assert_eq!(out.rows, vec![vec![text("tea"), int(8), int(2)], vec![text("bread"), int(2), int(1)]]);
    refused(&mut t, "SELECT i.name, sum(s.total) FROM item i JOIN sale s ON i.id = s.item_id", "must be in GROUP BY");
    refused(&mut t, "SELECT sum(i.name) FROM item i JOIN sale s ON i.id = s.item_id", "can't take text");
}

#[test]
fn a_third_table_joins_on_either_of_the_first_two() {
    let mut t = shop();
    run(&mut t, "CREATE TABLE tag (item_id INTEGER, label TEXT)").unwrap();
    run(&mut t, "INSERT INTO tag VALUES (1, 'hot'), (3, 'fresh')").unwrap();
    assert_eq!(
        rows(&mut t, "SELECT s.id, g.label FROM item i JOIN sale s ON i.id = s.item_id JOIN tag g ON g.item_id = i.id ORDER BY s.id"),
        vec![vec![int(1), text("hot")], vec![int(2), text("hot")], vec![int(3), text("fresh")]]
    );
}

/// An equality that does not name the new table is no key to look up: it is checked pair by pair.
#[test]
fn an_equality_of_two_columns_of_one_table_is_an_ordinary_condition() {
    let mut t = shop();
    // Item 3 has no price of 3; no item has a price that is its id.
    assert_eq!(rows(&mut t, "SELECT sale.id FROM item JOIN sale ON item.id = item.price"), Vec::<Vec<Value>>::new());
    run(&mut t, "UPDATE item SET price = 3 WHERE id = 3").unwrap();
    let every = vec![vec![int(3), int(1)], vec![int(3), int(2)], vec![int(3), int(3)]];
    for on in ["item.id = item.price", "item.price = item.id"] {
        assert_eq!(rows(&mut t, &format!("SELECT item.id, sale.id FROM item JOIN sale ON {on}")), every, "{on}");
    }
    // Both of the new table: sale 1 is of item 1.
    assert_eq!(rows(&mut t, "SELECT item.id FROM item JOIN sale ON sale.id = sale.item_id AND item.id = 1"), vec![vec![int(1)], vec![int(1)]]);
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item JOIN sale ON sale.id = sale.item_id"), vec![vec![int(6)]]);
}

#[test]
fn an_on_between_two_left_columns_does_not_look_up_by_key() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER, y INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE b (x INTEGER, y INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE c (z INTEGER)").unwrap();
    run(&mut t, "INSERT INTO a VALUES (1, 1), (2, 3)").unwrap();
    run(&mut t, "INSERT INTO b VALUES (1, 1), (1, 2), (2, 3)").unwrap();
    run(&mut t, "INSERT INTO c VALUES (10), (20)").unwrap();
    // Both columns of ON are on the left side, so the condition is checked
    // pair by pair and no key lookup is made.
    assert_eq!(
        rows(&mut t, "SELECT a.x, a.y, b.x, b.y FROM a JOIN b ON a.x = a.y ORDER BY a.x, a.y, b.x, b.y"),
        vec![
            vec![int(1), int(1), int(1), int(1)],
            vec![int(1), int(1), int(1), int(2)],
            vec![int(1), int(1), int(2), int(3)],
        ]
    );
    // The third table's ON names a column of each of the first two tables.
    assert_eq!(
        rows(
            &mut t,
            "SELECT a.x, a.y, b.x, b.y, c.z FROM a JOIN b ON a.x = b.x JOIN c ON a.y = b.y ORDER BY c.z, a.x, a.y, b.x, b.y"
        ),
        vec![
            vec![int(1), int(1), int(1), int(1), int(10)],
            vec![int(2), int(3), int(2), int(3), int(10)],
            vec![int(1), int(1), int(1), int(1), int(20)],
            vec![int(2), int(3), int(2), int(3), int(20)],
        ]
    );
}

#[test]
fn names_are_checked_even_when_no_row_is_read() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE b (x INTEGER)").unwrap();
    refused(&mut t, "SELECT x FROM a JOIN b ON a.x = b.x", "column x is ambiguous");
    refused(&mut t, "SELECT a.x FROM a JOIN b ON x = 1", "column x is ambiguous");
    refused(&mut t, "SELECT a.x FROM a JOIN b ON a.x = b.x WHERE x = 1", "column x is ambiguous");
    refused(&mut t, "SELECT c.x FROM a JOIN b ON 1", "no table or alias c");
    refused(&mut t, "SELECT a.y FROM a JOIN b ON 1", "no column a.y");
    refused(&mut t, "SELECT a.x FROM a AS z JOIN b ON 1", "no table or alias a");
    refused(&mut t, "SELECT a.x FROM a JOIN nope ON 1", "no table nope");
    // ON sees only the tables joined so far.
    refused(&mut t, "SELECT a.x FROM a JOIN b ON c.x = 1 JOIN a c ON 1", "no table or alias c");
}

#[test]
fn one_table_takes_an_alias_and_qualified_names() {
    let mut t = shop();
    assert_eq!(rows(&mut t, "SELECT i.name FROM item i WHERE i.id = 2"), vec![vec![text("cake")]]);
    assert_eq!(rows(&mut t, "SELECT item.name FROM item WHERE item.id = 1"), vec![vec![text("tea")]]);
    refused(&mut t, "SELECT i.name FROM item", "no table or alias i");
}

#[test]
fn the_on_condition_takes_parameters_and_reports_its_errors() {
    let mut t = shop();
    let out = run_with(&mut t, "SELECT s.id FROM item i JOIN sale s ON i.id = s.item_id AND s.total > ?", &[int(4)]).unwrap();
    assert_eq!(out.rows, vec![vec![int(2)]]);
    // Two columns of different types are compared pair by pair, and refused.
    refused(&mut t, "SELECT s.id FROM item i JOIN sale s ON i.name = s.id", "can't take");
}

#[test]
fn only_inner_and_left_joins_are_read() {
    for sql in [
        "SELECT * FROM a LEFT b ON 1",
        "SELECT * FROM a LEFT OUTER b ON 1",
        "SELECT * FROM a OUTER JOIN b ON 1",
        "SELECT * FROM a INNER LEFT JOIN b ON 1",
        "SELECT * FROM a RIGHT JOIN b ON 1",
        "SELECT * FROM a CROSS JOIN b",
        "SELECT * FROM a x NATURAL JOIN b",
        "SELECT * FROM a JOIN b",
        "SELECT * FROM a INNER b ON 1",
        "SELECT * FROM a, b",
        "SELECT a.* FROM a",
        "SELECT sum(x) FROM a JOIN b ON sum(x) = 1",
    ] {
        assert!(parse::parse(sql).is_err(), "{sql}");
    }
}

#[test]
fn a_join_is_bounded_in_work_width_and_number() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER)").unwrap();
    let values: Vec<String> = (0..6000).map(|i| format!("({i})")).collect();
    run(&mut t, &format!("INSERT INTO a VALUES {}", values.join(","))).unwrap();
    // 36 million pairs: refused before any is built.
    refused(&mut t, "SELECT count(*) FROM a p JOIN a q ON p.x < q.x", &MAX_JOIN_WORK.to_string());
    // The same tables matched by key look at 6000 pairs.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM a p JOIN a q ON p.x = q.x"), vec![vec![int(6000)]]);
    let many: Vec<String> = (0..=MAX_JOINS).map(|i| format!("JOIN a t{i} ON 1")).collect();
    refused(&mut t, &format!("SELECT count(*) FROM a {}", many.join(" ")), "tables at most");
    let wide: Vec<String> = (0..MAX_JOIN_COLUMNS / 2 + 1).map(|i| format!("c{i} INTEGER")).collect();
    run(&mut t, &format!("CREATE TABLE w ({})", wide.join(","))).unwrap();
    refused(&mut t, "SELECT count(*) FROM w p JOIN w q ON 1", "columns at most");
}

#[test]
fn a_join_copies_a_bounded_amount_of_text() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE big (k INTEGER, body TEXT)").unwrap();
    run_with(&mut t, "INSERT INTO big VALUES (1, ?)", &[text(&"x".repeat(1 << 20))]).unwrap();
    run(&mut t, "CREATE TABLE many (k INTEGER)").unwrap();
    run(&mut t, &format!("INSERT INTO many VALUES {}", vec!["(1)"; 300].join(", "))).unwrap();
    // By key and pair by pair, the text on either side.
    for sql in [
        "SELECT count(*) FROM big JOIN many ON big.k = many.k",
        "SELECT count(*) FROM many JOIN big ON big.k = many.k",
        "SELECT count(*) FROM big JOIN many ON big.k = many.k AND 1",
    ] {
        refused(&mut t, sql, "bytes of text at most");
    }
    // Under the bound it is as before.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM big JOIN many ON big.k = many.k AND many.k = 0"), vec![vec![int(0)]]);
}

#[test]
fn a_left_join_keeps_each_row_of_the_tables_before() {
    let mut t = shop();
    let expected = vec![vec![text("tea"), int(3)], vec![text("tea"), int(5)], vec![text("cake"), Value::Null], vec![text("bread"), int(2)]];
    // By value and pair by pair, and with the word OUTER.
    for join in ["LEFT JOIN", "LEFT OUTER JOIN"] {
        for on in ["item.id = sale.item_id", "sale.item_id = item.id", "item.id = sale.item_id AND 1"] {
            assert_eq!(rows(&mut t, &format!("SELECT name, total FROM item {join} sale ON {on}")), expected, "{join} {on}");
        }
    }
    let out = run(&mut t, "SELECT * FROM item LEFT JOIN sale ON item.id = sale.item_id WHERE sale.id IS NULL").unwrap();
    assert_eq!(out.columns, vec!["id", "name", "price", "id", "item_id", "total"]);
    assert_eq!(out.rows, vec![vec![int(2), text("cake"), Value::Null, Value::Null, Value::Null, Value::Null]]);
    // A column that is NOT NULL or a key in its table is NULL here, and a WHERE on it sees that.
    assert_eq!(rows(&mut t, "SELECT name FROM item LEFT JOIN sale ON item.id = sale.item_id WHERE sale.id = 1 OR sale.id IS NULL ORDER BY name"), vec![vec![text("cake")], vec![text("tea")]]);
    // The same columns are a key for the next join, and a NULL there has no partner.
    assert_eq!(
        rows(&mut t, "SELECT i.name, again.name FROM item i LEFT JOIN sale s ON i.id = s.item_id LEFT JOIN item again ON again.id = s.item_id WHERE i.id = 2"),
        vec![vec![text("cake"), Value::Null]]
    );
    assert_eq!(rows(&mut t, "SELECT count(*) FROM item i LEFT JOIN sale s ON i.id = s.item_id JOIN sale u ON u.id = s.id"), vec![vec![int(3)]]);
    let out = rows(&mut t, "SELECT name, count(sale.id), sum(total) FROM item LEFT JOIN sale ON item.id = sale.item_id GROUP BY name ORDER BY name");
    assert_eq!(out, vec![vec![text("bread"), int(1), int(2)], vec![text("cake"), int(0), Value::Null], vec![text("tea"), int(2), int(8)]]);
}

#[test]
fn a_left_join_with_no_partner_anywhere_keeps_every_row_once() {
    let mut t = shop();
    run(&mut t, "CREATE TABLE none (x INTEGER)").unwrap();
    for on in ["0", "none.x = item.id", "item.price > none.x"] {
        assert_eq!(rows(&mut t, &format!("SELECT id, x FROM item LEFT JOIN none ON {on}")), vec![vec![int(1), Value::Null], vec![int(2), Value::Null], vec![int(3), Value::Null]], "{on}");
    }
    // The first table may be the empty one.
    assert_eq!(rows(&mut t, "SELECT count(*) FROM none LEFT JOIN item ON 1"), vec![vec![int(0)]]);
    assert!(run(&mut t, "SELECT * FROM item LEFT JOIN sale ON item.name = sale.id").unwrap_err().contains("can't take"));
}

#[test]
fn a_left_join_that_finds_nothing_is_bounded_too() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER)").unwrap();
    let values: Vec<String> = (0..6000).map(|i| format!("({i})")).collect();
    run(&mut t, &format!("INSERT INTO a VALUES {}", values.join(","))).unwrap();
    let columns: Vec<String> = (0..100).map(|i| format!("c{i} INTEGER")).collect();
    run(&mut t, &format!("CREATE TABLE wide ({})", columns.join(", "))).unwrap();
    // No pair is looked at, and each row grows by 100 columns with each join.
    let joins: Vec<String> = (0..20).map(|i| format!("LEFT JOIN wide w{i} ON 0")).collect();
    refused(&mut t, &format!("SELECT count(*) FROM a {}", joins.join(" ")), &MAX_JOIN_WORK.to_string());
    assert_eq!(rows(&mut t, "SELECT count(*) FROM a LEFT JOIN wide ON 0"), vec![vec![int(6000)]]);
}

#[test]
fn a_left_join_builds_no_more_rows_than_a_join_may() {
    let mut t = Tables::new();
    for (table, count) in [("a", 1001), ("b", 1000)] {
        run(&mut t, &format!("CREATE TABLE {table} ({table}x INTEGER)")).unwrap();
        let values: Vec<String> = (0..count).map(|i| format!("({i})")).collect();
        run(&mut t, &format!("INSERT INTO {table} VALUES {}", values.join(","))).unwrap();
    }
    // A million pairs hold, and the last row of `a` has no partner: one row too many.
    refused(&mut t, "SELECT count(*) FROM a LEFT JOIN b ON ax < 1000", &MAX_JOIN_ROWS.to_string());
    assert_eq!(rows(&mut t, "SELECT count(*) FROM a LEFT JOIN b ON ax < 999 AND bx >= 0"), vec![vec![int(999_002)]]);
}
