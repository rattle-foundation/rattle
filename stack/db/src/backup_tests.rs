// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Tests for `Database::backup_to`.

use crate::store::Database;
use crate::value::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

/// A fresh folder in the temp folder.
fn folder() -> PathBuf {
    static N: AtomicUsize = AtomicUsize::new(0);
    let dir = std::env::temp_dir().join(format!("db-backup-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

fn numbers(db: &mut Database) -> Vec<Value> {
    db.execute("SELECT a FROM t ORDER BY a", &[]).unwrap().rows.into_iter().flatten().collect()
}

/// A database with 1 and 2 in it, and an open transaction that adds 3.
fn filled(path: &Path) -> Database {
    let mut db = Database::open(path).unwrap();
    db.execute("CREATE TABLE t (a INTEGER)", &[]).unwrap();
    db.execute("INSERT INTO t VALUES (1), (2)", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO t VALUES (3)", &[]).unwrap();
    db
}

fn refused(db: &Database, to: &Path, why: &str) {
    let error = db.backup_to(to).unwrap_err().to_string();
    assert!(error.contains(why), "{error}");
}

#[test]
fn a_backup_holds_what_is_committed_and_takes_the_place_of_an_earlier_one() {
    let dir = folder();
    let mut db = filled(&dir.join("a.db"));
    let to = dir.join("copy.db");
    fs::write(&to, "").unwrap();
    db.backup_to(&to).unwrap();
    // The transaction goes on, and the copy is a database of its own.
    assert_eq!(numbers(&mut db), [Value::Int(1), Value::Int(2), Value::Int(3)]);
    let mut copy = Database::open(&to).unwrap();
    assert_eq!(numbers(&mut copy), [Value::Int(1), Value::Int(2)]);
    drop(copy);
    db.execute("COMMIT", &[]).unwrap();
    db.backup_to(&to).unwrap();
    assert_eq!(numbers(&mut Database::open(&to).unwrap()), [Value::Int(1), Value::Int(2), Value::Int(3)]);
    assert!(fs::read_dir(&dir).unwrap().all(|entry| !entry.unwrap().file_name().to_string_lossy().contains("partial")));
}

#[test]
fn a_backup_does_not_write_over_what_is_no_backup() {
    let dir = folder();
    let path = dir.join("a.db");
    let db = filled(&path);
    let before = fs::read(&path).unwrap();
    refused(&db, &path, "the database itself");
    refused(&db, &dir.join(".").join("a.db"), "the database itself");
    refused(&db, &dir.join("a.db.lock"), ".lock");
    refused(&db, &dir.join("OTHER.LOCK"), ".lock");
    refused(&db, &dir.join("a.db.rattle-partial"), ".rattle-partial");
    refused(&db, &dir, "folder");
    for (name, content) in [("notes.txt", "something of mine"), ("short", "rattle")] {
        let other = dir.join(name);
        fs::write(&other, content).unwrap();
        refused(&db, &other, "no database");
        assert_eq!(fs::read_to_string(&other).unwrap(), content);
        assert!(!dir.join(format!("{name}.lock")).exists(), "a refusal leaves nothing");
    }
    let open = dir.join("open.db");
    let mut other = Database::open(&open).unwrap();
    other.execute("CREATE TABLE mine (x INTEGER)", &[]).unwrap();
    let theirs = fs::read(&open).unwrap();
    refused(&db, &open, "open already");
    assert_eq!(fs::read(&open).unwrap(), theirs);
    // One that has not written yet is open too.
    let new = dir.join("new.db");
    let _new = Database::open(&new).unwrap();
    refused(&db, &new, "open already");
    assert!(!new.exists());
    assert_eq!(fs::read(&path).unwrap(), before);
    // The lock of the database is still its own.
    assert!(Database::open(&path).is_err());
}

#[cfg(unix)]
#[test]
fn a_backup_goes_through_no_link_and_is_for_its_owner_alone() {
    use std::os::unix::fs::PermissionsExt;
    let dir = folder();
    let path = dir.join("a.db");
    let db = filled(&path);
    for (name, target) in [("to-itself", &path), ("to-nothing", &dir.join("gone"))] {
        std::os::unix::fs::symlink(target, dir.join(name)).unwrap();
        refused(&db, &dir.join(name), "a link");
    }
    let to = dir.join("copy.db");
    db.backup_to(&to).unwrap();
    assert_eq!(fs::metadata(&to).unwrap().permissions().mode() & 0o777, 0o600);
}
