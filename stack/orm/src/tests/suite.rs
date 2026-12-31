// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! One suite for every adapter: the same calls give the same rows.

use super::{note, notes, Note};
use crate::statement::{Type, Value};
use crate::{Aggregates, create_table, delete, delete_all, insert_into, not, transaction, update, update_all};
use crate::{Backend, Condition, Count, Error, Find, JoinDsl, QueryDsl};

fn ids(rows: Vec<Note>) -> Vec<i64> {
    rows.into_iter().map(|row| row.id).collect()
}

fn suite<B: Backend>(db: &mut B) {
    create_table(notes::table).execute(db).unwrap();
    create_table(notes::table).execute(db).unwrap();
    assert_eq!(notes::table.count(db), Ok(0));

    // Create. Texts that would be SQL, if they ever got into the statement.
    let tea = note(1, 7, "buy tea", false, None);
    let evil = note(2, 7, "'); DROP TABLE notes; -- \" $1 ?", true, Some("x' OR '1'='1"));
    let empty = note(3, i64::MIN, "", false, Some("wörk\n\\"));
    for row in [&tea, &evil, &empty] {
        assert_eq!(insert_into(notes::table).values(row).execute(db), Ok(1));
    }
    assert!(matches!(insert_into(notes::table).values(&tea).execute(db), Err(Error::Database(_))), "the key is there already");

    // Read
    assert_eq!(notes::table.find(1).first(db), Ok(Some(tea.clone())));
    assert_eq!(notes::table.find(2).first(db), Ok(Some(evil.clone())));
    assert_eq!(notes::table.find(3).first(db), Ok(Some(empty.clone())));
    assert_eq!(notes::table.find(99).first(db), Ok(None));
    let mine = notes::table.filter(notes::owner_id.eq(7).and(notes::body.ne(""))).order(notes::id.desc()).limit(20).load(db);
    assert_eq!(mine, Ok(vec![evil.clone(), tea.clone()]));
    assert_eq!(notes::table.filter(notes::folder.eq("x' OR '1'='1")).count(db), Ok(1));
    assert_eq!(notes::table.filter(notes::pinned.eq(true)).load(db), Ok(vec![evil.clone()]));
    let by = |condition: crate::query::Filter<notes::table>, db: &mut B| ids(notes::table.filter(condition).order(notes::id.asc()).load(db).unwrap());
    assert_eq!(by(notes::id.lt(2), db), [1]);
    assert_eq!(by(notes::id.le(2), db), [1, 2]);
    assert_eq!(by(notes::id.gt(2), db), [3]);
    assert_eq!(by(notes::id.ge(2), db), [2, 3]);
    assert_eq!(by(notes::id.ne(2), db), [1, 3]);
    assert_eq!(by(notes::id.eq(1).or(notes::id.eq(3)), db), [1, 3]);
    assert_eq!(by(not(notes::id.eq(1).or(notes::id.eq(3))), db), [2]);
    // NULL is unknown: neither the condition nor its opposite picks it.
    assert_eq!(by(notes::folder.is_null(), db), [1]);
    assert_eq!(by(notes::folder.is_not_null(), db), [2, 3]);
    assert_eq!(by(notes::folder.ne("a"), db), [2, 3]);
    assert_eq!(by(not(notes::folder.eq("a")), db), [2, 3]);
    // A second filter narrows the first, before an order and after it.
    assert_eq!(ids(notes::table.filter(notes::owner_id.eq(7)).filter(notes::id.gt(1)).load(db).unwrap()), [2]);
    assert_eq!(ids(notes::table.order(notes::id.desc()).filter(notes::owner_id.eq(7)).filter(notes::id.gt(1)).load(db).unwrap()), [2]);
    // NULL comes first in ascending order and last in descending order, whatever the database does by itself.
    assert_eq!(ids(notes::table.order(notes::folder.asc()).load(db).unwrap())[0], 1);
    assert_eq!(ids(notes::table.order(notes::folder.desc()).load(db).unwrap())[2], 1);
    assert_eq!(ids(notes::table.order(notes::pinned.desc()).order(notes::id.desc()).load(db).unwrap()), [2, 3, 1]);
    assert_eq!(ids(notes::table.order(notes::id.asc()).limit(1).offset(1).load(db).unwrap()), [2]);
    assert_eq!(ids(notes::table.order(notes::id.asc()).offset(1).load(db).unwrap()), [2, 3]);
    assert_eq!(ids(notes::table.order(notes::id.asc()).limit(0).load(db).unwrap()), []);

    // Update
    let changed = update(notes::table.find(1)).set((notes::body.eq("buy coffee"), notes::folder.eq("home"))).execute(db);
    assert_eq!(changed, Ok(1));
    assert_eq!(notes::table.find(1).first(db), Ok(Some(note(1, 7, "buy coffee", false, Some("home")))));
    assert_eq!(update(notes::table.find(1)).set(notes::folder.set_null()).execute(db), Ok(1));
    assert_eq!(notes::table.find(1).first(db).unwrap().unwrap().folder, None);
    assert_eq!(update(notes::table.find(99)).set(notes::body.eq("x")).execute(db), Ok(0));
    assert_eq!(notes::table.find(2).first(db), Ok(Some(evil)), "an update of another row changed this one");

    // A transaction keeps nothing when its body fails, and the next one works.
    let failed = transaction(db, |db| {
        assert_eq!(delete_all(notes::table).execute(db), Ok(3));
        assert_eq!(notes::table.count(db), Ok(0));
        Err::<(), _>(Error::Refused)
    });
    assert_eq!(failed, Err(Error::Refused));
    assert_eq!(notes::table.count(db), Ok(3));
    let inner = transaction(db, |db| {
        update_all(notes::table).set(notes::pinned.eq(true)).execute(db)?;
        assert!(transaction(db, |_| Ok(())).is_err(), "a transaction started inside another");
        Ok(())
    });
    assert_eq!(inner, Ok(()));
    assert_eq!(notes::table.filter(notes::pinned.eq(true)).count(db), Ok(3), "the outer transaction was lost");
    // A statement fails inside, and the body hides it: a database that gave up then must not claim that all was kept.
    let hidden = transaction(db, |db| {
        update(notes::table.find(1)).set(notes::body.eq("half")).execute(db)?;
        let _ = insert_into(notes::table).values(&empty).execute(db);
        Ok(())
    });
    let kept = notes::table.find(1).first(db).unwrap().unwrap().body == "half";
    assert_eq!(hidden.is_ok(), kept, "{hidden:?}");

    // Delete
    assert_eq!(delete(notes::table.filter(notes::owner_id.eq(7))).execute(db), Ok(2));
    assert_eq!(ids(notes::table.load(db).unwrap()), [3]);
    assert_eq!(delete_all(notes::table).execute(db), Ok(1));
    assert_eq!(notes::table.count(db), Ok(0));
    sums(db);
    many_rows(db);
    two_tables(db);
}

/// `inner_join` and `left_join`, on two tables of its own, which it leaves empty.
fn two_tables<B: Backend>(db: &mut B) {
    crate::table! { #[derive(Clone, Debug, PartialEq)] struct Owner in owners { key id: i64, name: String, boss: Option<i64> } }
    create_table(owners::table).execute(db).unwrap();
    let owner = |id: i64, name: &str| Owner { id, name: name.into(), boss: (id > 1).then_some(1) };
    insert_into(owners::table).values_all(&[owner(1, "ann"), owner(2, "bea")]).execute(db).unwrap();
    let row = |id, owner_id| note(id, owner_id, "x", false, None);
    insert_into(notes::table).values_all(&[row(1, 2), row(2, 1), row(3, 9), row(4, 2)]).execute(db).unwrap();
    let on = || notes::owner_id.eq_column(owners::id);

    let both = notes::table.inner_join(owners::table, on()).order(notes::id.asc()).load(db).unwrap();
    assert_eq!(both, [(row(1, 2), owner(2, "bea")), (row(2, 1), owner(1, "ann")), (row(4, 2), owner(2, "bea"))]);
    let all = notes::table.left_join(owners::table, on()).order(notes::id.desc()).load(db).unwrap();
    assert_eq!(all, [(row(4, 2), Some(owner(2, "bea"))), (row(3, 9), None), (row(2, 1), Some(owner(1, "ann"))), (row(1, 2), Some(owner(2, "bea")))]);

    let picked = notes::table.left_join(owners::table, on()).filter(notes::owner_id.eq(2).or(notes::id.eq(3))).order(notes::id.asc());
    assert_eq!(picked.limit(2).offset(1).load(db).unwrap(), [(row(3, 9), None), (row(4, 2), Some(owner(2, "bea")))]);
    let first = notes::table.inner_join(owners::table, on()).filter(notes::id.ne(1)).filter(notes::id.ne(2)).load(db).unwrap();
    assert_eq!(first, [(row(4, 2), owner(2, "bea"))]);
    // The other way round, and by a column that may be NULL.
    let bosses = owners::table.left_join(notes::table, owners::boss.eq_column(notes::id)).order(owners::id.asc()).load(db).unwrap();
    assert_eq!(bosses, [(owner(1, "ann"), None), (owner(2, "bea"), Some(row(1, 2)))]);
    // A table can't be joined with itself, and nothing is sent.
    assert_eq!(notes::table.inner_join(notes::table, notes::id.eq_column(notes::owner_id)).load(db), Err(Error::Refused));

    delete_all(notes::table).execute(db).unwrap();
}

/// Several rows in one statement, on an empty table, which it leaves empty.
fn many_rows<B: Backend>(db: &mut B) {
    let row = |id| note(id, id * 2, "many ' $1 ?", id % 2 == 0, None);
    assert_eq!(insert_into(notes::table).values_all(&[]).execute(db), Ok(0));
    assert_eq!(insert_into(notes::table).values_all(&[row(1)]).execute(db), Ok(1));
    let rows = [row(2), note(3, -1, "", false, Some("f")), row(4)];
    assert_eq!(insert_into(notes::table).values_all(&rows).execute(db), Ok(3));
    let kept = notes::table.order(notes::id.asc()).load(db).unwrap();
    assert_eq!(kept, [row(1), rows[0].clone(), rows[1].clone(), rows[2].clone()]);
    // One row whose key is taken, and none of the statement is kept.
    assert!(matches!(insert_into(notes::table).values_all(&[row(5), row(2), row(6)]).execute(db), Err(Error::Database(_))));
    assert_eq!(notes::table.count(db), Ok(4));
    assert_eq!(delete_all(notes::table).execute(db), Ok(4));
    // The most that one statement takes goes in, and one more is not sent.
    let most = db.most_rows(5);
    let rows: Vec<Note> = (0..=most as i64).map(row).collect();
    assert_eq!(insert_into(notes::table).values_all(&rows).execute(db), Err(Error::TooMany { rows: most + 1, most }));
    assert_eq!(notes::table.count(db), Ok(0));
    assert_eq!(insert_into(notes::table).values_all(&rows[..most]).execute(db), Ok(most as u64));
    assert_eq!(delete_all(notes::table).execute(db), Ok(most as u64));
}

/// `sum`, `min` and `max`, on an empty table, which they leave empty.
fn sums<B: Backend>(db: &mut B) {
    // Over no rows there is no value, and a NULL is left out.
    assert_eq!(notes::table.sum(notes::owner_id, db), Ok(None));
    assert_eq!(notes::table.min(notes::folder, db), Ok(None));
    for row in [note(1, 5, "b", false, None), note(2, -7, "a", false, Some("z")), note(3, 5, "c", true, Some("y"))] {
        assert_eq!(insert_into(notes::table).values(&row).execute(db), Ok(1));
    }
    assert_eq!(notes::table.sum(notes::owner_id, db), Ok(Some(3)));
    assert_eq!(notes::table.filter(notes::pinned.eq(true)).sum(notes::owner_id, db), Ok(Some(5)));
    assert_eq!(notes::table.filter(notes::id.gt(9)).sum(notes::owner_id, db), Ok(None));
    assert_eq!(notes::table.min(notes::owner_id, db), Ok(Some(-7)));
    assert_eq!(notes::table.max(notes::owner_id, db), Ok(Some(5)));
    assert_eq!(notes::table.min(notes::body, db), Ok(Some("a".to_string())));
    assert_eq!(notes::table.min(notes::folder, db), Ok(Some("y".to_string())));
    assert_eq!(notes::table.max(notes::folder, db), Ok(Some("z".to_string())));
    for id in [4, 5] {
        assert_eq!(insert_into(notes::table).values(&note(id, i64::MAX, "", false, None)).execute(db), Ok(1));
    }
    assert!(notes::table.sum(notes::owner_id, db).is_err(), "a sum that fits no i64");
    assert_eq!(notes::table.max(notes::owner_id, db), Ok(Some(i64::MAX)));
    assert_eq!(delete_all(notes::table).execute(db), Ok(5));
}

/// The table with one row, for the tests of how a transaction ends.
fn one_note<B: Backend>(db: &mut B) {
    create_table(notes::table).execute(db).unwrap();
    delete_all(notes::table).execute(db).unwrap();
    insert_into(notes::table).values(&note(1, 7, "tea", false, None)).execute(db).unwrap();
}

/// No transaction is open, only the row of `one_note` is there, and the next transaction is kept.
fn is_as_before<B: Backend + Idle>(db: &mut B) {
    assert!(db.is_idle(), "a transaction is still open");
    assert_eq!(ids(notes::table.load(db).unwrap()), [1]);
    assert_eq!(transaction(db, |db| insert_into(notes::table).values(&note(2, 7, "x", false, None)).execute(db)), Ok(1));
    assert_eq!(notes::table.count(db), Ok(2));
    assert_eq!(delete(notes::table.find(2)).execute(db), Ok(1));
}

/// Whether the connection is outside any transaction, as the database itself says.
trait Idle {
    fn is_idle(&self) -> bool;
}

impl Idle for db::store::Database {
    fn is_idle(&self) -> bool {
        !self.in_transaction()
    }
}

impl Idle for postgres::Connection {
    fn is_idle(&self) -> bool {
        self.tx_status() == postgres::TxStatus::Idle
    }
}

fn unfinished<B: Backend + Idle>(db: &mut B) {
    one_note(db);
    let spoil = |db: &mut B| {
        assert_eq!(delete_all(notes::table).execute(db), Ok(1));
        assert_eq!(insert_into(notes::table).values(&note(5, 7, "lost", false, None)).execute(db), Ok(1));
    };

    // The body gives an error of its own, and one that the database gave.
    let own = transaction(db, |db| {
        spoil(db);
        Err::<(), _>(Error::Refused)
    });
    assert_eq!(own, Err(Error::Refused));
    is_as_before(db);
    let given = transaction(db, |db| {
        spoil(db);
        insert_into(notes::table).values(&note(5, 7, "twice", false, None)).execute(db)
    });
    assert!(matches!(given, Err(Error::Database(_))), "{given:?}");
    is_as_before(db);

    // One inside another is refused before its body runs. An error that is passed on undoes the outer one too.
    let mut ran = false;
    let both = transaction(db, |db| {
        spoil(db);
        transaction(db, |_| {
            ran = true;
            Ok(())
        })
    });
    assert!(matches!(both, Err(Error::Database(_))), "{both:?}");
    is_as_before(db);
    // An error that is caught leaves the outer one open and whole.
    let outer = transaction(db, |db| {
        insert_into(notes::table).values(&note(3, 7, "before", false, None)).execute(db)?;
        assert!(transaction(db, |_| {
            ran = true;
            Ok(())
        })
        .is_err());
        insert_into(notes::table).values(&note(4, 7, "after", false, None)).execute(db)
    });
    assert_eq!(outer, Ok(1));
    assert_eq!(ids(notes::table.order(notes::id.asc()).load(db).unwrap()), [1, 3, 4]);
    delete(notes::table.filter(notes::id.gt(1))).execute(db).unwrap();
    // The body undoes the transaction itself: that is no success.
    let undone = transaction(db, |db| {
        spoil(db);
        db.rollback()
    });
    assert!(matches!(undone, Err(Error::Database(_))), "{undone:?}");
    is_as_before(db);
    assert!(!ran, "the body of an inner transaction ran");
}

#[test]
fn a_panic_in_a_transaction_of_the_embedded_database_rolls_it_back() {
    let path = std::env::temp_dir().join(format!("orm-panics-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    one_note(&mut db);
    let caught = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        transaction(&mut db, |db| -> Result<(), Error> {
            delete_all(notes::table).execute(db)?;
            panic!("stop")
        })
    }));
    assert!(caught.is_err());
    is_as_before(&mut db);
    drop(db);
    is_as_before(&mut db::store::Database::open(&path).unwrap());
    std::fs::remove_file(&path).unwrap();
}

/// A table that a missing migration left behind: the error names the column, not only the value.
#[test]
fn a_row_of_db_that_does_not_fit_names_the_column() {
    let path = std::env::temp_dir().join(format!("orm-named-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    let said = |db: &mut db::store::Database| match notes::table.load(db) {
        Err(Error::Row(why)) => why,
        other => panic!("{other:?}"),
    };
    db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, owner_id INTEGER, body INTEGER, pinned INTEGER, folder TEXT)", &[]).unwrap();
    db.execute("INSERT INTO notes VALUES (1, 7, 3, 0, NULL)", &[]).unwrap();
    assert_eq!(said(&mut db), "column body: 3 is no Text");
    db.execute("DELETE FROM notes", &[]).unwrap();
    db.execute("INSERT INTO notes (id, owner_id, pinned) VALUES (1, 7, 0)", &[]).unwrap();
    assert_eq!(said(&mut db), "notes.body is NULL in a row, and its field is no Option");
    std::fs::remove_file(&path).unwrap();
}

/// The table in the file is not always the one that the struct declares.
#[test]
fn a_row_of_db_that_does_not_fit_is_an_error() {
    let path = std::env::temp_dir().join(format!("orm-fit-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    one_note(&mut db);
    assert!(matches!(db.run("SELECT id, owner_id FROM notes", &[], &[Type::Int]), Err(Error::Row(_))), "a column too many");
    assert_eq!(db.run("SELECT id FROM notes", &[], &[Type::Int]).unwrap().rows, [[Value::Int(1)]]);
    db.execute("UPDATE notes SET pinned = 2", &[]).unwrap();
    assert!(matches!(notes::table.load(&mut db), Err(Error::Row(_))), "2 was read as a bool");
    std::fs::remove_file(&path).unwrap();
}

#[test]
fn an_unfinished_transaction_in_the_embedded_database_is_rolled_back() {
    let path = std::env::temp_dir().join(format!("orm-unfinished-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    unfinished(&mut db);
    // A commit that can't be written: a folder is where the new file has to go.
    one_note(&mut db);
    let partial = path.with_extension("db.rattle-partial");
    std::fs::create_dir(&partial).unwrap();
    let failed = transaction(&mut db, |db| delete_all(notes::table).execute(db));
    assert!(matches!(failed, Err(Error::Database(_))), "{failed:?}");
    std::fs::remove_dir(&partial).unwrap();
    is_as_before(&mut db);
    drop(db);
    is_as_before(&mut db::store::Database::open(&path).unwrap());
    std::fs::remove_file(&path).unwrap();
}

#[test]
fn the_embedded_database_has_its_dialect() {
    let path = std::env::temp_dir().join(format!("orm-dialect-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    assert_eq!(db::store::Database::open(&path).unwrap().dialect(), super::EMBEDDED);
    let _ = std::fs::remove_file(&path);
}

#[test]
fn the_embedded_database_passes_the_suite() {
    let path = std::env::temp_dir().join(format!("orm-suite-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    suite(&mut db);
    drop(db);
    std::fs::remove_file(&path).unwrap();
}

/// A connection to the scratch database that `ORM_POSTGRES` names as `host:port:user:password:database`, if it is set.
/// Each test drops its own schema, so that two can run at once.
pub(super) fn server(schema: &str) -> Option<postgres::Connection> {
    use postgres::{Config, Connection, Options};
    let spec = std::env::var("ORM_POSTGRES").ok()?;
    let parts: Vec<&str> = spec.split(':').collect();
    let [host, port, user, password, database] = parts[..] else { panic!("ORM_POSTGRES is host:port:user:password:database") };
    let config = Config::new(host, port.parse().unwrap(), user).password(password).database(database);
    let mut db = Connection::connect(&config, &Options::default()).unwrap();
    db.execute(&format!("CREATE SCHEMA IF NOT EXISTS {schema}"), &[]).unwrap();
    db.execute(&format!("SET search_path TO {schema}"), &[]).unwrap();
    Some(db)
}

#[test]
fn a_postgres_server_passes_the_suite() {
    let Some(mut db) = server("orm_suite") else { return };
    db.execute("DROP TABLE IF EXISTS notes", &[]).unwrap();
    suite(&mut db);
    db.execute("DROP SCHEMA orm_suite CASCADE", &[]).unwrap();
}

#[test]
fn an_unfinished_transaction_on_a_postgres_server_is_rolled_back() {
    let Some(mut db) = server("orm_unfinished") else { return };
    unfinished(&mut db);
    // The connection is lost in the middle: it refuses every later statement, and the server keeps nothing.
    one_note(&mut db);
    let mut other = server("orm_unfinished").unwrap();
    let pid = i64::from(db.backend_pid().unwrap());
    let lost = transaction(&mut db, |db| {
        delete_all(notes::table).execute(db)?;
        other.query("SELECT pg_terminate_backend($1::int)", &[&pid]).unwrap();
        notes::table.count(db)
    });
    assert!(matches!(lost, Err(Error::Database(_))), "{lost:?}");
    assert!(!db.is_usable());
    assert!(notes::table.count(&mut db).is_err());
    assert!(transaction(&mut db, |_| Ok(())).is_err());
    is_as_before(&mut other);
    other.execute("DROP SCHEMA orm_unfinished CASCADE", &[]).unwrap();
}

/// A panic ends a program built with Rattle at once, with nothing rolled back by it. This is such an end.
#[test]
fn a_program_that_dies_in_a_transaction_keeps_nothing() {
    const FILE: &str = "ORM_TEST_DIES_WITH";
    if let Some(path) = std::env::var_os(FILE) {
        let mut db = db::store::Database::open(path.as_ref()).unwrap();
        let _ = transaction(&mut db, |db| {
            delete_all(notes::table).execute(db)?;
            let Some(mut server) = server("orm_dies") else { std::process::abort() };
            transaction(&mut server, |server| -> Result<(), Error> {
                delete_all(notes::table).execute(server)?;
                std::process::abort()
            })
        });
        return;
    }
    let path = std::env::temp_dir().join(format!("orm-dies-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    one_note(&mut db::store::Database::open(&path).unwrap());
    let mut server = server("orm_dies");
    if let Some(server) = &mut server {
        one_note(server);
    }
    let ended = std::process::Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "tests::suite::a_program_that_dies_in_a_transaction_keeps_nothing"])
        .env(FILE, &path)
        .output()
        .unwrap();
    // (`abort` ends a process by a signal, and on Windows with the status of a fail-fast)
    let by_abort = if cfg!(windows) { Some(0xC000_0409_u32 as i32) } else { None };
    assert_eq!(ended.status.code(), by_abort, "it ended by itself: {}", String::from_utf8_lossy(&ended.stdout));
    is_as_before(&mut db::store::Database::open(&path).unwrap());
    std::fs::remove_file(&path).unwrap();
    if let Some(server) = &mut server {
        is_as_before(server);
        server.execute("DROP SCHEMA orm_dies CASCADE", &[]).unwrap();
    }
}

/// The README's lines, and what the ids are.
#[test]
fn the_embedded_database_gives_a_new_row_its_id() {
    let path = std::env::temp_dir().join(format!("orm-new-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    create_table(notes::table).execute(&mut db).unwrap();
    assert_eq!(insert_into(notes::table).values(&note(1, 7, "buy tea", false, None)).execute(&mut db), Ok(1));
    // The id of the struct is not used.
    let coffee = note(0, 7, "buy coffee", true, Some("shop"));
    assert_eq!(insert_into(notes::table).values_without_key(&coffee).execute(&mut db), Ok(2));
    assert_eq!(insert_into(notes::table).values_without_key(&coffee).execute(&mut db), Ok(3));
    let found: Option<Note> = notes::table.find(2).first(&mut db).unwrap();
    assert_eq!(found, Some(note(2, 7, "buy coffee", true, Some("shop"))));
    let _ = std::fs::remove_file(&path);
}

/// `db` gives an id only where the key is its own to give.
#[test]
fn a_table_of_db_whose_key_gets_no_id_is_an_error() {
    let path = std::env::temp_dir().join(format!("orm-no-id-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    db.execute("CREATE TABLE notes (id INTEGER, owner_id INTEGER, body TEXT, pinned INTEGER, folder TEXT)", &[]).unwrap();
    let got = insert_into(notes::table).values_without_key(&note(0, 7, "tea", false, None)).execute(&mut db);
    assert!(matches!(&got, Err(Error::Row(why)) if why.contains("has no id")), "{got:?}");
    let _ = std::fs::remove_file(&path);
}

/// README.md, "Databases": `db` keeps a NUL byte in a text, and a PostgreSQL server refuses it (the next test).
#[test]
fn the_embedded_database_keeps_a_nul_in_a_text() {
    let path = std::env::temp_dir().join(format!("orm-nul-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let mut db = db::store::Database::open(&path).unwrap();
    create_table(notes::table).execute(&mut db).unwrap();
    let row = note(1, 7, "a\0b", false, Some("\0"));
    assert_eq!(insert_into(notes::table).values(&row).execute(&mut db), Ok(1));
    assert_eq!(notes::table.find(1).first(&mut db), Ok(Some(row)));
    let _ = std::fs::remove_file(&path);
}

/// The other side of the README's table, and a connection that a pool lends.
#[test]
fn a_postgres_server_refuses_what_only_the_embedded_database_takes() {
    let Some(mut db) = server("orm_only_db") else { return };
    db.execute("DROP TABLE IF EXISTS notes", &[]).unwrap();
    create_table(notes::table).execute(&mut db).unwrap();
    let code = |error: postgres::Error| match error {
        postgres::Error::Server(said) => said.sqlstate,
        other => other.to_string(),
    };
    let got = insert_into(notes::table).values(&note(1, 7, "a\0b", false, None)).execute(&mut db);
    let Err(Error::Database(said)) = got else { panic!("{got:?}") };
    assert_eq!(said.downcast_ref::<postgres::Error>().cloned().map(code), Some("22021".into()));
    assert_eq!(notes::table.count(&mut db), Ok(0));
    for name in ["tableoid", "ctid", "xmin", "xmax", "cmin", "cmax"] {
        let got = db.execute(&format!("CREATE TABLE system_names (\"{name}\" BIGINT)"), &[]);
        assert_eq!(got.map_err(code), Err("42701".into()), "{name}");
    }
    let spec = std::env::var("ORM_POSTGRES").unwrap();
    let parts: Vec<&str> = spec.split(':').collect();
    let config = postgres::Config::new(parts[0], parts[1].parse().unwrap(), parts[2]).password(parts[3]).database(parts[4]);
    let pool = postgres::Pool::new(&config, &postgres::Options::default(), &postgres::PoolOptions::default()).unwrap();
    let mut lent = pool.get().unwrap();
    lent.execute("SET search_path TO orm_only_db", &[]).unwrap();
    assert_eq!(notes::table.count(&mut *lent), Ok(0));
    db.execute("DROP SCHEMA orm_only_db CASCADE", &[]).unwrap();
}

#[test]
fn a_postgres_server_gives_a_new_row_its_id() {
    let Some(mut db) = server("orm_new") else { return };
    db.execute("DROP TABLE IF EXISTS notes", &[]).unwrap();
    create_table(notes::table).execute(&mut db).unwrap();
    let tea = note(0, 7, "tea", false, None);
    let add = |db: &mut postgres::Connection| insert_into(notes::table).values_without_key(&tea).execute(db);
    assert_eq!(add(&mut db), Ok(1));
    assert_eq!(add(&mut db), Ok(2));
    let found: Option<Note> = notes::table.find(2).first(&mut db).unwrap();
    assert_eq!(found, Some(note(2, 7, "tea", false, None)));
    // A key that the insert names goes in, and the sequence does not hear of it.
    assert_eq!(insert_into(notes::table).values(&note(4, 7, "own", false, None)).execute(&mut db), Ok(1));
    assert_eq!(add(&mut db), Ok(3));
    let Err(Error::Database(taken)) = add(&mut db) else { panic!("4 is taken") };
    let Some(postgres::Error::Server(said)) = taken.downcast_ref::<postgres::Error>() else { panic!("{taken:?}") };
    assert_eq!(said.sqlstate, "23505");
    assert_eq!(add(&mut db), Ok(5));
    // An id of a deleted row is not given again, as it is by `db`.
    delete(notes::table.find(5)).execute(&mut db).unwrap();
    assert_eq!(add(&mut db), Ok(6));
    // A table from an earlier version has no sequence: the error says how to give it one, and that works.
    db.execute("DROP TABLE notes", &[]).unwrap();
    db.execute("CREATE TABLE notes (id BIGINT PRIMARY KEY, owner_id BIGINT NOT NULL, body TEXT NOT NULL, pinned BOOLEAN NOT NULL, folder TEXT)", &[]).unwrap();
    assert_eq!(insert_into(notes::table).values(&note(8, 7, "old", false, None)).execute(&mut db), Ok(1));
    let Err(Error::Row(why)) = add(&mut db) else { panic!("there is no default") };
    let advice = why.split_once("changed once: ").unwrap().1;
    for statement in advice.split("; ") {
        db.query(statement, &[]).unwrap();
    }
    assert_eq!(add(&mut db), Ok(9));
    // An empty table gets 1.
    db.execute("DROP TABLE notes", &[]).unwrap();
    db.execute("CREATE TABLE notes (id BIGINT PRIMARY KEY, owner_id BIGINT NOT NULL, body TEXT NOT NULL, pinned BOOLEAN NOT NULL, folder TEXT)", &[]).unwrap();
    let Err(Error::Row(_)) = add(&mut db) else { panic!("there is no default") };
    for statement in advice.split("; ") {
        db.query(statement, &[]).unwrap();
    }
    assert_eq!(add(&mut db), Ok(1));
    // A key that a migration wrote by hand, as `bigserial`, serves too; a plain `INTEGER` identity as well.
    for key in ["BIGSERIAL", "INTEGER GENERATED ALWAYS AS IDENTITY"] {
        db.execute("DROP TABLE notes", &[]).unwrap();
        db.execute(&format!("CREATE TABLE notes (id {key} PRIMARY KEY, owner_id BIGINT NOT NULL, body TEXT NOT NULL, pinned BOOLEAN NOT NULL, folder TEXT)"), &[]).unwrap();
        assert_eq!(add(&mut db), Ok(1), "{key}");
    }
    db.execute("DROP SCHEMA orm_new CASCADE", &[]).unwrap();
}
