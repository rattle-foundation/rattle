// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! The index of the keys (`index.rs`): it answers as the walk over all rows does, errors included, and stays what a new
//! one would be through every kind of change.

use std::sync::Arc;

use crate::engine::{self, Table, Tables};
use crate::parse;
use crate::value::Value;

/// Runs `sql`, with the words of a refusal for an error.
fn run(tables: &mut Tables, sql: &str) -> Result<(Vec<Vec<Value>>, usize), String> {
    let (statement, _) = parse::parse(sql)?;
    let output = engine::run(tables, &statement, &[]).map_err(|e| e.to_string())?;
    Ok((output.rows, output.changed))
}

/// The same tables, each without its index: every statement walks all rows.
fn without(tables: &Tables) -> Tables {
    tables
        .iter()
        .map(|(name, table)| {
            let mut table = Table::clone(table);
            table.index.clear();
            (name.clone(), Arc::new(table))
        })
        .collect()
}

fn index_is_new(tables: &Tables, after: &str) {
    for table in tables.values() {
        let mut new = Table::clone(table);
        new.build_index();
        assert_eq!(table.index, new.index, "after {after}");
    }
}

#[test]
fn a_statement_answers_with_the_index_as_without_it() {
    let mut tables = Tables::new();
    run(&mut tables, "CREATE TABLE t (id INTEGER PRIMARY KEY, mail TEXT NOT NULL UNIQUE, tag INTEGER UNIQUE, note TEXT)").unwrap();
    let mut seed = 7u64;
    let mut next = move |below: u64| {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        (seed >> 33) % below
    };
    for _ in 0..600 {
        let id = next(90);
        let mail = format!("'m{}'", next(120));
        let tag = if next(3) == 0 { "NULL".to_string() } else { next(100).to_string() };
        let key = match next(6) {
            0 => format!("id = {id}"),
            1 => format!("{mail} = mail"),
            2 => format!("tag = {tag}"),
            3 => format!("id = {id} AND note IS NULL"),
            4 => format!("mail = {mail} AND note + 1 = 0"),
            _ => format!("tag = {tag} AND note || 'x' = 'ax'"),
        };
        let sql = match next(12) {
            0 | 1 => format!("INSERT INTO t VALUES ({id}, {mail}, {tag}, NULL)"),
            2 => format!("INSERT INTO t (mail, note) VALUES ({mail}, 'a')"),
            // Many rows in one statement, which sorts the index anew.
            3 => {
                let from = 1000 * (1 + next(50));
                let rows: Vec<String> = (from..from + 40).map(|i| format!("({i}, 'n{}', {i}, NULL)", (i * 37) % 1000 + 1000 * from)).collect();
                format!("INSERT INTO t VALUES {}", rows.join(", "))
            }
            4 => format!("UPDATE t SET mail = {mail} WHERE {key}"),
            5 => format!("UPDATE t SET id = id + 100000, tag = {tag} WHERE {key}"),
            6 => "UPDATE t SET id = id + 1".to_string(),
            7 => format!("DELETE FROM t WHERE {key}"),
            8 => format!("DELETE FROM t WHERE id > {}", 500 + next(100_000)),
            _ => format!("SELECT * FROM t WHERE {key}"),
        };
        let mut walked = without(&tables);
        assert_eq!(run(&mut tables, &sql), run(&mut walked, &sql), "{sql}");
        for (name, table) in &tables {
            assert_eq!(table.rows, walked[name].rows, "{sql}");
        }
        index_is_new(&tables, &sql);
    }
    assert!(tables["t"].rows.len() > 32, "the run has to meet tables of some size");
}

#[test]
fn a_column_added_as_unique_gets_an_index() {
    let mut tables = Tables::new();
    run(&mut tables, "CREATE TABLE t (id INTEGER PRIMARY KEY)").unwrap();
    run(&mut tables, "INSERT INTO t VALUES (2), (1)").unwrap();
    run(&mut tables, "ALTER TABLE t ADD COLUMN u TEXT UNIQUE").unwrap();
    index_is_new(&tables, "ADD COLUMN");
    assert_eq!(tables["t"].index.len(), 2);
    run(&mut tables, "UPDATE t SET u = 'b' WHERE id = 1").unwrap();
    assert_eq!(run(&mut tables, "SELECT id FROM t WHERE u = 'b'").unwrap().0, vec![vec![Value::Int(1)]]);
}

#[test]
fn a_null_in_a_unique_column_still_asks_the_rest_of_an_and() {
    let mut tables = Tables::new();
    run(&mut tables, "CREATE TABLE t (u INTEGER UNIQUE, s TEXT)").unwrap();
    run(&mut tables, "INSERT INTO t VALUES (1, 'a'), (NULL, 'b')").unwrap();
    // For the row with NULL, `u = 2` is unknown, so the other side is read, and it can't be.
    assert!(run(&mut tables, "SELECT s FROM t WHERE u = 2 AND s + 1 = 0").unwrap_err().contains("can't take"));
    assert_eq!(run(&mut tables, "SELECT s FROM t WHERE u = 1").unwrap().0, vec![vec![Value::Text("a".into())]]);
}
