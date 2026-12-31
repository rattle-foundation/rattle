// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Where a value of a column is that may not have one twice (a primary key or UNIQUE): for each such column the
//! numbers of the rows, in the order of their values, NULL left out. So a row is found by bisection, and not by
//! walking the table. It is only in memory: the file has none, and it is built when a table is read.
//!
//! Who changes the rows of a table keeps this right: `entered` after rows are added, `left` and `entered` around a
//! change of values, `removed` after rows are taken out.

use std::collections::BTreeMap;

use crate::engine::Table;
use crate::parse::{Expr, Op};
use crate::value::Value;

/// By column: the numbers of the rows that have a value there, in the order of the values.
pub(crate) type Index = BTreeMap<usize, Vec<u32>>;

/// From this many rows on, a change sorts an index anew, and does not move its numbers one at a time.
const MANY: usize = 32;

impl Table {
    /// Makes the index from the rows: for a table that was just read, or got a new column.
    pub(crate) fn build_index(&mut self) {
        self.index.clear();
        for (at, column) in self.columns.iter().enumerate() {
            if column.primary_key || column.unique {
                self.index.insert(at, Vec::new());
            }
        }
        self.entered(0, self.rows.len());
    }

    /// The rows from `from` to before `to`, which the index does not have yet, now have their places in it.
    pub(crate) fn entered(&mut self, from: usize, to: usize) {
        let rows = &self.rows;
        for (&column, order) in &mut self.index {
            let new = (from..to).filter(|&at| rows[at][column] != Value::Null);
            if to - from > MANY {
                order.extend(new.map(|at| at as u32));
                // (the sort finds what is in order already, so this costs little where new keys are the largest)
                order.sort_by(|&a, &b| rows[a as usize][column].sort_cmp(&rows[b as usize][column]));
            } else {
                for at in new {
                    let value = &rows[at][column];
                    match order.binary_search_by(|&other| rows[other as usize][column].sort_cmp(value)) {
                        Ok(place) | Err(place) => order.insert(place, at as u32),
                    }
                }
            }
        }
    }

    /// Takes the rows `at` out of the index, before their values change.
    pub(crate) fn left(&mut self, at: &[usize]) {
        let rows = &self.rows;
        for (&column, order) in &mut self.index {
            if at.len() > MANY {
                let mut gone = vec![false; rows.len()];
                at.iter().for_each(|&at| gone[at] = true);
                order.retain(|&other| !gone[other as usize]);
            } else {
                for &at in at {
                    let value = &rows[at][column];
                    if let Ok(place) = order.binary_search_by(|&other| rows[other as usize][column].sort_cmp(value)) {
                        order.remove(place);
                    }
                }
            }
        }
    }

    /// The index after the rows that `gone` marks were taken out of the table: the others have new numbers.
    pub(crate) fn removed(&mut self, gone: &[bool]) {
        let mut before = 0u32;
        let new: Vec<Option<u32>> = gone
            .iter()
            .enumerate()
            .map(|(at, &gone)| {
                if gone {
                    before += 1;
                    None
                } else {
                    Some(at as u32 - before)
                }
            })
            .collect();
        for order in self.index.values_mut() {
            *order = order.iter().filter_map(|&at| new[at as usize]).collect();
        }
    }

    /// The number of the row that has `value`, which is not NULL, in `column`.
    pub(crate) fn row_with(&self, column: usize, value: &Value) -> Option<usize> {
        match self.index.get(&column) {
            Some(order) => {
                let place = order.binary_search_by(|&at| self.rows[at as usize][column].sort_cmp(value)).ok()?;
                Some(order[place] as usize)
            }
            None => self.rows.iter().position(|row| row[column] == *value),
        }
    }

    /// The number of the row with the largest value in `column`.
    pub(crate) fn last_row(&self, column: usize) -> Option<usize> {
        match self.index.get(&column) {
            Some(order) => order.last().map(|&at| at as usize),
            None => (0..self.rows.len()).max_by(|&a, &b| self.rows[a][column].sort_cmp(&self.rows[b][column])),
        }
    }

    /// The rows that `filter` can be true for, when the index says so without reading the others: it asks for one value
    /// of an indexed column, as `key = ?`, alone or as the first of conditions joined by AND. `None` for every other
    /// filter. The filter is still asked of the rows that are given.
    pub(crate) fn candidates(&self, filter: &Option<Expr>, params: &[Value]) -> Option<Vec<usize>> {
        let mut first = filter.as_ref()?;
        let mut alone = true;
        while let Expr::Binary(Op::And, a, _) = first {
            first = a;
            alone = false;
        }
        let Expr::Binary(Op::Eq, a, b) = first else { return None };
        let (name, given) = match (&**a, &**b) {
            (Expr::Column(name), given) | (given, Expr::Column(name)) => (name, given),
            _ => return None,
        };
        let value = match given {
            Expr::Value(value) => value,
            Expr::Param(i) => params.get(*i)?,
            _ => return None,
        };
        let column = self.columns.iter().position(|c| &c.name == name)?;
        // A value of another type is an error on every row, and so is left to the walk over them. With AND, the other
        // conditions are not asked of a row for which the first is false, and it is not false where the column is NULL.
        let known = self.index.contains_key(&column) && *value != Value::Null && value.fits(self.columns[column].ty);
        if !known || !(alone || self.columns[column].not_null) {
            return None;
        }
        Some(self.row_with(column, value).into_iter().collect())
    }
}
