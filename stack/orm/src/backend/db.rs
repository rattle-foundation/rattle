// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The adapter for the embedded `db`. It has no type for a `bool`, so one is kept
//! as the INTEGER 0 or 1.

use db::store::Database;
use db::value::Value as Cell;

use super::{Answer, Backend, Error};
use crate::statement::{self, Dialect, Names, Places, Statement, Type, Value};

const DIALECT: Dialect = Dialect {
    names: Names::Plain,
    places: Places::Question,
    orders_nulls: false,
    needs_where: false,
    bool_type: "INTEGER",
    int_type: "INTEGER",
    text_type: "TEXT",
};

fn to_cell(value: &Value) -> Cell {
    match value {
        Value::Null(_) => Cell::Null,
        Value::Bool(b) => Cell::Int(i64::from(*b)),
        Value::Int(n) => Cell::Int(*n),
        Value::Text(text) => Cell::Text(text.clone()),
    }
}

fn from_cell(cell: Cell, ty: Type, column: Option<&String>) -> Result<Value, Error> {
    match (cell, ty) {
        (Cell::Null, ty) => Ok(Value::Null(ty)),
        (Cell::Int(0), Type::Bool) => Ok(Value::Bool(false)),
        (Cell::Int(1), Type::Bool) => Ok(Value::Bool(true)),
        (Cell::Int(n), Type::Int) => Ok(Value::Int(n)),
        (Cell::Text(text), Type::Text) => Ok(Value::Text(text)),
        (cell, ty) => {
            let shown = match cell {
                Cell::Int(n) => n.to_string(),
                Cell::Text(text) => format!("{text:?}"),
                Cell::Null => "NULL".into(),
            };
            let name = column.map_or(String::new(), |name| format!("column {name}: "));
            Err(Error::Row(format!("{name}{shown} is no {ty:?}")))
        }
    }
}

impl Backend for Database {
    fn dialect(&self) -> Dialect {
        DIALECT
    }

    /// `db` reads `parse::MAX_TOKENS` tokens of a statement at most. A row takes a `?` or comma for each column, and
    /// its brackets; what stands before the rows takes less than ten and two for each column.
    fn most_rows(&self, columns: usize) -> usize {
        (db::parse::MAX_TOKENS - 2 * columns - 10) / (2 * columns + 2)
    }

    fn insert_new(&mut self, statement: &Statement, _key: &str) -> Result<i64, Error> {
        let Statement::Insert { .. } = statement else { return Err(Error::Refused) };
        let sql = statement::write(DIALECT, statement).ok_or(Error::Refused)?;
        let cells: Vec<Cell> = sql.values.iter().map(|value| to_cell(value)).collect();
        let output = self.execute(&sql.text, &cells).map_err(|error| Error::Database(error.into()))?;
        output.id.ok_or_else(|| Error::Row("the row is in the table and has no id: the key of this table is no INTEGER PRIMARY KEY".into()))
    }

    fn run(&mut self, sql: &str, values: &[&Value], columns: &[Type]) -> Result<Answer, Error> {
        let cells: Vec<Cell> = values.iter().map(|value| to_cell(value)).collect();
        let output = self.execute(sql, &cells).map_err(|error| Error::Database(error.into()))?;
        let mut rows = Vec::with_capacity(output.rows.len());
        for row in output.rows {
            if row.len() != columns.len() {
                return Err(Error::Row(format!("{} columns, and not {}", row.len(), columns.len())));
            }
            rows.push(row.into_iter().zip(columns).enumerate().map(|(at, (cell, ty))| from_cell(cell, *ty, output.columns.get(at))).collect::<Result<_, _>>()?);
        }
        Ok(Answer { rows, changed: output.changed as u64 })
    }
}
