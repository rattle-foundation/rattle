// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Why `Database` or `engine` refused. Pure.

use std::fmt;

use crate::value::{Type, Value};

/// Why a database or a statement was refused. `Display` says it in words for a
/// person; a program tells the cases apart by the variant.
///
/// ```text
/// match db.execute("INSERT INTO user VALUES (?)", &[name]) {
///     Err(Error::KeyTaken { .. }) => // that name is taken
///     other => // ...
/// }
/// ```
#[derive(Clone, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum Error {
    /// Another row has this value in the PRIMARY KEY or UNIQUE column already.
    KeyTaken { column: String, value: Value },
    /// A NULL for a column that may not hold one.
    Null { column: String },
    /// A value of another type than its column's.
    WrongType { column: String, value: Value, expected: Type },
    /// SQL text that isn't read: the statement did not start.
    Syntax(String),
    /// The database is open already, here or in another process.
    Locked(String),
    /// The file could not be read or written, or is no database.
    File(String),
    /// Any other statement that can't run: a table or a column that isn't there,
    /// a division by zero, a transaction that isn't open.
    Refused(String),
}

/// A value as it is written in SQL.
pub(crate) fn shown(value: &Value) -> String {
    match value {
        Value::Null => "NULL".into(),
        Value::Int(n) => n.to_string(),
        Value::Text(t) => format!("'{}'", t.replace('\'', "''")),
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::KeyTaken { column, value } => write!(f, "column {column}: {} is there already", shown(value)),
            Error::Null { column } => write!(f, "column {column} may not be NULL"),
            Error::WrongType { column, value, expected } => write!(f, "column {column}: {} does not fit {expected:?}", shown(value)),
            Error::Syntax(why) | Error::Locked(why) | Error::File(why) | Error::Refused(why) => f.write_str(why),
        }
    }
}

impl std::error::Error for Error {}
