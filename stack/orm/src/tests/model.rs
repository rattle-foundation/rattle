// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Random typed queries, run by a database and by a few lines of Rust that say what they ask: which rows a filter picks
//! when a column is NULL, how rows are sorted, and what a limit and an offset leave. This is a test on the cases that it
//! draws, not a proof about a database.

use super::suite::server;
use crate::query::{Filter, Query};
use crate::{create_table, delete, insert_into, not, update, Aggregates, Backend, Condition, Count, QueryDsl};

crate::table! {
    #[derive(Clone, Debug, PartialEq)]
    struct Item in items {
        key id: i64,
        owner: i64,
        score: Option<i64>,
        tag: Option<String>,
        done: bool,
    }
}

/// How a column is compared with a value.
#[derive(Clone, Copy, Debug)]
enum How {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
}

#[derive(Debug)]
enum Asked {
    Owner(How, i64),
    Score(How, i64),
    Tag(How, &'static str),
    Done(How, bool),
    NoScore,
    SomeTag,
    Not(Box<Asked>),
    And(Box<Asked>, Box<Asked>),
    Or(Box<Asked>, Box<Asked>),
}

macro_rules! compared {
    ($column:expr, $how:expr, $value:expr) => {
        match $how {
            // `eq` is also a change, so it becomes a condition by itself.
            How::Eq => $column.eq($value).or($column.eq($value)),
            How::Ne => $column.ne($value),
            How::Lt => $column.lt($value),
            How::Le => $column.le($value),
            How::Gt => $column.gt($value),
            How::Ge => $column.ge($value),
        }
    };
}

/// The condition as an app writes it.
fn typed(asked: &Asked) -> Filter<items::table> {
    match asked {
        Asked::Owner(how, n) => compared!(items::owner, how, *n),
        Asked::Score(how, n) => compared!(items::score, how, *n),
        Asked::Tag(how, s) => compared!(items::tag, how, *s),
        Asked::Done(how, b) => compared!(items::done, how, *b),
        Asked::NoScore => items::score.is_null(),
        Asked::SomeTag => items::tag.is_not_null(),
        Asked::Not(a) => not(typed(a)),
        Asked::And(a, b) => typed(a).and(typed(b)),
        Asked::Or(a, b) => typed(a).or(typed(b)),
    }
}

fn holds<T: Ord>(how: How, column: Option<T>, value: T) -> Option<bool> {
    let column = column?;
    Some(match how {
        How::Eq => column == value,
        How::Ne => column != value,
        How::Lt => column < value,
        How::Le => column <= value,
        How::Gt => column > value,
        How::Ge => column >= value,
    })
}

/// True, false, or unknown (`None`), as SQL has it.
fn truth(asked: &Asked, row: &Item) -> Option<bool> {
    match asked {
        Asked::Owner(how, n) => holds(*how, Some(row.owner), *n),
        Asked::Score(how, n) => holds(*how, row.score, *n),
        Asked::Tag(how, s) => holds(*how, row.tag.as_deref(), *s),
        Asked::Done(how, b) => holds(*how, Some(row.done), *b),
        Asked::NoScore => Some(row.score.is_none()),
        Asked::SomeTag => Some(row.tag.is_some()),
        Asked::Not(a) => truth(a, row).map(|t| !t),
        Asked::And(a, b) => match (truth(a, row), truth(b, row)) {
            (Some(false), _) | (_, Some(false)) => Some(false),
            (Some(true), Some(true)) => Some(true),
            _ => None,
        },
        Asked::Or(a, b) => match (truth(a, row), truth(b, row)) {
            (Some(true), _) | (_, Some(true)) => Some(true),
            (Some(false), Some(false)) => Some(false),
            _ => None,
        },
    }
}

struct Random(u64);

impl Random {
    fn below(&mut self, n: u64) -> u64 {
        // xorshift
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0 % n
    }

    fn number(&mut self) -> i64 {
        [i64::MIN, -1, 0, 1, 2, i64::MAX][self.below(6) as usize]
    }

    /// Small letters only, which every collation sorts as their bytes.
    fn word(&mut self) -> &'static str {
        ["", "a", "ab", "b"][self.below(4) as usize]
    }

    fn how(&mut self) -> How {
        [How::Eq, How::Ne, How::Lt, How::Le, How::Gt, How::Ge][self.below(6) as usize]
    }

    fn asked(&mut self, depth: u32) -> Asked {
        match self.below(if depth == 0 { 6 } else { 9 }) {
            0 => Asked::Owner(self.how(), self.number()),
            1 => Asked::Score(self.how(), self.number()),
            2 => Asked::Tag(self.how(), self.word()),
            3 => Asked::Done(self.how(), self.below(2) == 0),
            4 => Asked::NoScore,
            5 => Asked::SomeTag,
            6 => Asked::Not(Box::new(self.asked(depth - 1))),
            7 => Asked::And(Box::new(self.asked(depth - 1)), Box::new(self.asked(depth - 1))),
            _ => Asked::Or(Box::new(self.asked(depth - 1)), Box::new(self.asked(depth - 1))),
        }
    }

    fn item(&mut self, id: i64) -> Item {
        Item {
            id,
            owner: self.number(),
            score: (self.below(3) > 0).then(|| self.number()),
            tag: (self.below(3) > 0).then(|| self.word().to_string()),
            done: self.below(2) == 0,
        }
    }
}

fn all<B: Backend>(db: &mut B) -> Vec<Item> {
    items::table.order(items::id.asc()).load(db).unwrap()
}

fn agree<B: Backend>(db: &mut B, seed: u64, rounds: u32) {
    let random = &mut Random(seed);
    create_table(items::table).execute(db).unwrap();
    let mut picked = [0; 3];
    for round in 0..rounds {
        crate::delete_all(items::table).execute(db).unwrap();
        let mut rows: Vec<Item> = (0..10).map(|id| random.item(id)).collect();
        for row in &rows {
            insert_into(items::table).values(row).execute(db).unwrap();
        }

        let asked = random.asked(3);
        for row in &rows {
            picked[match truth(&asked, row) { Some(false) => 0, Some(true) => 1, None => 2 }] += 1;
        }
        let mut wanted: Vec<Item> = rows.iter().filter(|row| truth(&asked, row) == Some(true)).cloned().collect();
        assert_eq!(items::table.filter(typed(&asked)).count(db).unwrap(), wanted.len() as u64, "round {round}: {asked:?}");

        // What `sum`, `min` and `max` leave of the picked rows. A sum that fits no `i64` is an error.
        let scores: Vec<i64> = wanted.iter().filter_map(|row| row.score).collect();
        let total: i128 = scores.iter().map(|&score| i128::from(score)).sum();
        let summed = if scores.is_empty() { Some(None) } else { i64::try_from(total).ok().map(Some) };
        let picked_rows = || items::table.filter(typed(&asked));
        assert_eq!(picked_rows().sum(items::score, db).ok(), summed, "round {round}: {asked:?}");
        assert_eq!(picked_rows().min(items::score, db).unwrap(), scores.iter().min().copied(), "round {round}: {asked:?}");
        assert_eq!(picked_rows().max(items::score, db).unwrap(), scores.iter().max().copied(), "round {round}: {asked:?}");
        assert_eq!(picked_rows().min(items::tag, db).unwrap(), wanted.iter().filter_map(|row| row.tag.clone()).min(), "round {round}");
        assert_eq!(picked_rows().max(items::tag, db).unwrap(), wanted.iter().filter_map(|row| row.tag.clone()).max(), "round {round}");

        // Sorted by one or two columns, the first first, and then by the key, so that there is one right answer.
        // `None` sorts before `Some`, as NULL does.
        let mut query: Query<items::table> = items::table.filter(typed(&asked)).limit(u32::MAX);
        let orders: Vec<(u64, bool)> = (0..1 + random.below(2)).map(|_| (random.below(4), random.below(2) == 0)).collect();
        for &(column, down) in &orders {
            query = query.order(match (column, down) {
                (0, false) => items::owner.asc(),
                (0, true) => items::owner.desc(),
                (1, false) => items::score.asc(),
                (1, true) => items::score.desc(),
                (2, false) => items::tag.asc(),
                (2, true) => items::tag.desc(),
                (_, false) => items::done.asc(),
                (_, true) => items::done.desc(),
            });
        }
        query = query.order(items::id.asc());
        wanted.sort_by(|a, b| {
            let by = orders.iter().map(|&(column, down)| {
                let order = match column {
                    0 => a.owner.cmp(&b.owner),
                    1 => a.score.cmp(&b.score),
                    2 => a.tag.cmp(&b.tag),
                    _ => a.done.cmp(&b.done),
                };
                if down { order.reverse() } else { order }
            });
            by.fold(std::cmp::Ordering::Equal, std::cmp::Ordering::then).then(a.id.cmp(&b.id))
        });
        let offset = random.below(4) as u32;
        let limit = random.below(8) as u32;
        // With no limit of its own, the query keeps the largest one, which leaves every row.
        let (query, most) = match random.below(3) {
            0 => (query.offset(offset), usize::MAX),
            _ => (query.limit(limit).offset(offset), limit as usize),
        };
        let wanted_window: Vec<Item> = wanted.iter().skip(offset as usize).take(most).cloned().collect();
        assert_eq!(query.load(db).unwrap(), wanted_window, "round {round}: {asked:?} {orders:?} {offset} {limit}");

        // A change and a delete touch the rows that the condition picks, and no others.
        let changed = random.asked(2);
        let number = random.number();
        let count = update(items::table.filter(typed(&changed))).set(items::owner.eq(number)).execute(db).unwrap();
        assert_eq!(count, rows.iter().filter(|row| truth(&changed, row) == Some(true)).count() as u64, "round {round}: {changed:?}");
        for row in rows.iter_mut().filter(|row| truth(&changed, row) == Some(true)) {
            row.owner = number;
        }
        assert_eq!(all(db), rows, "round {round}: after update {changed:?}");
        let gone = random.asked(2);
        delete(items::table.filter(typed(&gone))).execute(db).unwrap();
        rows.retain(|row| truth(&gone, row) != Some(true));
        assert_eq!(all(db), rows, "round {round}: after delete {gone:?}");
    }
    // The cases say something only if all three answers of a condition came up.
    assert!(picked.iter().all(|&n| n > rounds), "{picked:?}");
}

#[test]
fn the_embedded_database_answers_random_queries_as_they_are_meant() {
    let path = std::env::temp_dir().join(format!("orm-model-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    agree(&mut db, 0x9e37_79b9_7f4a_7c15, 1000);
    drop(db);
    let _ = std::fs::remove_file(&path);
}

#[test]
fn a_postgres_server_answers_random_queries_as_they_are_meant() {
    let Some(mut db) = server("orm_model") else { return };
    db.execute("DROP TABLE IF EXISTS items", &[]).unwrap();
    agree(&mut db, 0x2545_f491_4f6c_dd1d, 200);
    db.execute("DROP SCHEMA orm_model CASCADE", &[]).unwrap();
}
