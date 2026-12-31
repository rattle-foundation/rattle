// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! One `Database` at a time on a file: the lock on `NAME.lock`.

use crate::store::{retry, Database};
use crate::Error;
use crate::value::{Type, Value};
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

fn scratch() -> PathBuf {
    static N: AtomicUsize = AtomicUsize::new(0);
    let dir = std::env::temp_dir().join(format!("db-lock-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir.join("test.db")
}

/// What the file at `path` holds, for a test whose handle has the file open: a copy of it, opened.
pub(crate) fn reopened(path: &Path) -> Database {
    let copy = scratch();
    fs::copy(path, &copy).unwrap();
    Database::open(&copy).unwrap()
}

fn refused(path: &Path) {
    let error = Database::open(path).unwrap_err();
    assert!(matches!(error, Error::Locked(_)), "{error:?}");
    let error = error.to_string();
    assert!(error.contains("is open already") && error.contains("test.db.lock"), "{error}");
}

#[test]
fn a_rename_that_windows_refuses_is_tried_again() {
    use std::io::{Error, ErrorKind};
    // Refused `times` in a row: whether it went through in the end, and how long it waited.
    let run = |times: usize, windows: bool, kind: ErrorKind| {
        let (mut left, mut waited) = (times, 0);
        let step = || match left {
            0 => Ok(()),
            _ => {
                left -= 1;
                Err(Error::from(kind))
            }
        };
        let done = retry(step, windows, |pause| waited += pause.as_millis()).is_ok();
        (done, waited)
    };
    assert_eq!(run(3, true, ErrorKind::PermissionDenied), (true, 7));
    assert_eq!(run(100, true, ErrorKind::PermissionDenied), (false, 1023));
    assert_eq!(run(1, false, ErrorKind::PermissionDenied), (false, 0));
    assert_eq!(run(1, true, ErrorKind::NotFound), (false, 0));
}

#[cfg(windows)]
#[test]
fn a_commit_waits_for_a_program_that_has_the_file_open() {
    use std::os::windows::fs::OpenOptionsExt;
    let path = scratch();
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    // Read and write are shared, deletion is not: how a program opens a file unless it asks for more.
    let hold = || fs::OpenOptions::new().read(true).share_mode(3).open(&path).unwrap();
    let held = hold();
    let release = std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(100));
        drop(held);
    });
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    release.join().unwrap();
    let _kept = hold();
    let error = db.execute("INSERT INTO a VALUES (2)", &[]).unwrap_err().to_string();
    assert!(error.contains("another program has the file open"), "{error}");
}

#[test]
fn a_folder_given_as_the_database_is_said_to_be_one() {
    let folder = scratch().with_file_name("data");
    fs::create_dir(&folder).unwrap();
    let error = Database::open(&folder).unwrap_err().to_string();
    assert!(error.ends_with("data: that is a folder, and a database is a file: name one in it"), "{error}");
    assert!(!folder.with_file_name("data.lock").exists(), "a lock file for a folder");
}

#[test]
fn a_second_handle_is_refused_until_the_first_is_dropped() {
    let path = scratch();
    let mut first = Database::open(&path).unwrap();
    // Before there is a file, and after commits, which each put a new file in its place.
    refused(&path);
    first.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    refused(&path);
    first.execute("BEGIN", &[]).unwrap();
    first.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    first.execute("COMMIT", &[]).unwrap();
    refused(&path);
    drop(first);
    let mut second = Database::open(&path).unwrap();
    assert_eq!(second.execute("SELECT x FROM a", &[]).unwrap().rows, [[Value::Int(1)]]);
}

#[test]
fn a_second_process_is_refused_and_a_killed_one_leaves_no_lock() {
    // The child is this same test, run again with the path set.
    if let Some(path) = std::env::var_os("DB_HOLDING_CHILD") {
        let _held = Database::open(Path::new(&path)).unwrap();
        println!("held");
        std::io::Write::flush(&mut std::io::stdout()).unwrap();
        std::thread::sleep(std::time::Duration::from_secs(60));
        return;
    }
    let path = scratch();
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "--nocapture", "lock_tests::a_second_process_is_refused_and_a_killed_one_leaves_no_lock"])
        .env("DB_HOLDING_CHILD", &path)
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut lines = BufReader::new(child.stdout.take().unwrap()).lines();
    while !lines.next().unwrap().unwrap().contains("held") {}
    let while_it_runs = Database::open(&path);
    child.kill().unwrap();
    child.wait().unwrap();
    assert!(matches!(while_it_runs, Err(Error::Locked(_))), "{while_it_runs:?}");
    Database::open(&path).unwrap();
}

#[cfg(unix)]
#[test]
fn a_link_and_the_file_behind_it_have_one_lock() {
    let path = scratch();
    let link = path.with_file_name("link.db");
    std::os::unix::fs::symlink(&path, &link).unwrap();
    let _held = Database::open(&link).unwrap();
    refused(&path);
}

#[cfg(unix)]
#[test]
fn a_lock_file_that_is_a_link_is_refused() {
    let path = scratch();
    let other = path.with_file_name("other");
    std::os::unix::fs::symlink(&other, path.with_file_name("test.db.lock")).unwrap();
    let error = Database::open(&path).unwrap_err().to_string();
    assert!(error.contains("not a file"), "{error}");
    assert!(!other.exists());
}

#[cfg(unix)]
#[test]
fn a_new_lock_file_is_for_the_people_of_the_database() {
    use std::os::unix::fs::PermissionsExt;
    let mode = |path: &Path| fs::metadata(path).unwrap().permissions().mode() & 0o777;
    let path = scratch();
    let lock = path.with_file_name("test.db.lock");
    let mut db = Database::open(&path).unwrap();
    assert_eq!(mode(&lock), 0o600);
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    drop(db);
    fs::remove_file(&lock).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o660)).unwrap();
    Database::open(&path).unwrap();
    assert_eq!(mode(&lock), 0o660);
    // Its owner can always take the lock, whatever the database's permissions.
    fs::remove_file(&lock).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o400)).unwrap();
    Database::open(&path).unwrap();
    assert_eq!(mode(&lock), 0o600);
}

#[cfg(unix)]
#[test]
fn a_database_that_cant_make_its_lock_file_reads_and_does_not_write() {
    use std::os::unix::fs::PermissionsExt;
    let path = scratch();
    let lock = path.with_file_name("test.db.lock");
    Database::open(&path).unwrap().execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    fs::remove_file(&lock).unwrap();
    let folder = path.parent().unwrap();
    fs::set_permissions(folder, fs::Permissions::from_mode(0o500)).unwrap();
    // (root may write in such a folder all the same, and then there is nothing to see)
    let root = fs::write(folder.join("probe"), b"").is_ok();
    let opened = Database::open(&path);
    // The folder is writable again, and another may take the lock: this handle still writes nothing.
    fs::set_permissions(folder, fs::Permissions::from_mode(0o700)).unwrap();
    if root {
        return;
    }
    let mut reader = opened.unwrap();
    let mut writer = Database::open(&path).unwrap();
    writer.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    assert_eq!(reader.execute("SELECT count(*) FROM a", &[]).unwrap().rows, [[Value::Int(0)]]);
    let error = reader.execute("INSERT INTO a VALUES (2)", &[]).unwrap_err().to_string();
    assert!(error.contains("test.db.lock"), "{error}");
    reader.execute("BEGIN", &[]).unwrap();
    reader.execute("INSERT INTO a VALUES (3)", &[]).unwrap();
    assert!(reader.execute("COMMIT", &[]).unwrap_err().to_string().contains("test.db.lock"));
    assert_eq!(writer.execute("SELECT x FROM a", &[]).unwrap().rows, [[Value::Int(1)]]);
}

#[test]
fn an_error_says_which_it_is_and_the_words_stay() {
    let path = scratch();
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY, name TEXT NOT NULL)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1, 'it''s')", &[]).unwrap();
    let mut said = |sql: &str, params: &[Value]| {
        let error = db.execute(sql, params).unwrap_err();
        (error.to_string(), error)
    };
    let (words, error) = said("INSERT INTO a VALUES (1, 'b')", &[]);
    assert_eq!(error, Error::KeyTaken { column: "id".into(), value: Value::Int(1) });
    assert_eq!(words, "column id: 1 is there already");
    let (words, error) = said("INSERT INTO a VALUES (2, NULL)", &[]);
    assert_eq!(error, Error::Null { column: "name".into() });
    assert_eq!(words, "column name may not be NULL");
    let (words, error) = said("UPDATE a SET id = ?", &[Value::Text("it's".into())]);
    assert_eq!(error, Error::WrongType { column: "id".into(), value: Value::Text("it's".into()), expected: Type::Integer });
    assert_eq!(words, "column id: 'it''s' does not fit Integer");
    let (words, error) = said("SELEC * FROM a", &[]);
    assert_eq!(error, Error::Syntax("unknown statement SELEC".into()));
    assert_eq!(words, "unknown statement SELEC");
    assert_eq!(said("COMMIT", &[]).1, Error::Refused("no transaction is open".into()));
    assert_eq!(said("SELECT * FROM b", &[]).1, Error::Refused("no table b".into()));
    fs::create_dir(path.with_file_name("folder")).unwrap();
    let error = Database::open(&path.with_file_name("folder")).unwrap_err();
    assert!(matches!(error, Error::File(_)), "{error:?}");
    let error: Box<dyn std::error::Error> = Box::new(error);
    assert!(error.to_string().contains("folder"), "{error}");
}

#[test]
fn a_relative_path_is_the_same_file_after_a_change_of_folder() {
    // The child is this same test, run again with the folder set: the working folder is the whole process's.
    if let Some(dir) = std::env::var_os("DB_CHDIR_CHILD") {
        let dir = PathBuf::from(dir);
        std::env::set_current_dir(dir.join("one")).unwrap();
        let mut db = Database::open(Path::new("shop.db")).unwrap();
        db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
        let mut other = Database::open(&dir.join("two").join("shop.db")).unwrap();
        other.execute("CREATE TABLE b (y INTEGER)", &[]).unwrap();
        std::env::set_current_dir(dir.join("two")).unwrap();
        db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
        drop((db, other));
        let count = |folder: &str, table: &str| {
            let mut db = Database::open(&dir.join(folder).join("shop.db")).unwrap();
            db.execute(&format!("SELECT count(*) FROM {table}"), &[]).unwrap().rows
        };
        assert_eq!((count("one", "a"), count("two", "b")), (vec![vec![Value::Int(1)]], vec![vec![Value::Int(0)]]));
        println!("moved");
        return;
    }
    let dir = scratch().parent().unwrap().to_path_buf();
    fs::create_dir(dir.join("one")).unwrap();
    fs::create_dir(dir.join("two")).unwrap();
    let out = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "--nocapture", "lock_tests::a_relative_path_is_the_same_file_after_a_change_of_folder"])
        .env("DB_CHDIR_CHILD", &dir)
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(out.status.success() && said.contains("moved"), "{said}");
}

#[test]
fn a_windows_name_loses_the_dots_and_spaces_at_its_end() {
    for (spelled, named) in [("a.db", "a.db"), ("a.db.", "a.db"), ("a.db ", "a.db"), ("a.db...", "a.db"), ("a.db . .", "a.db"), (" a .db", " a .db")] {
        assert_eq!(crate::store::windows_name(spelled), named, "{spelled:?}");
    }
}

#[cfg(windows)]
#[test]
fn other_spellings_of_one_file_meet_one_lock() {
    let path = scratch().with_file_name("a long name.db");
    let folder = path.parent().unwrap();
    let spelled = |name: &str| folder.join(name);
    let others = ["a long name.db.", "a long name.db ", "a long name.db...", "A LONG NAME.DB"];
    // Before the file is there, and once it is.
    let mut held = Database::open(&path).unwrap();
    for round in 0..2 {
        for name in others {
            let again = Database::open(&spelled(name));
            assert!(matches!(again, Err(Error::Locked(_))), "round {round}, {name:?}: {again:?}");
        }
        held.execute("CREATE TABLE IF NOT EXISTS t (x INTEGER)", &[]).unwrap();
    }
    // The short name, where the drive keeps them.
    // (`raw_arg`: `args` would quote the way C does, and cmd reads it otherwise)
    let line = "/c for %I in (\"a long name.db\") do @echo %~snxI";
    let short = std::os::windows::process::CommandExt::raw_arg(&mut Command::new("cmd"), line).current_dir(folder).output().unwrap();
    let short = String::from_utf8_lossy(&short.stdout).trim().to_string();
    if !short.is_empty() && !short.eq_ignore_ascii_case("a long name.db") {
        let again = Database::open(&spelled(&short));
        assert!(matches!(again, Err(Error::Locked(_))), "{short}: {again:?}");
    }
}

#[test]
fn a_commit_leaves_a_database_named_like_a_leftover_alone() {
    let path = scratch();
    let named = path.with_file_name("test.db.partial");
    let mut other = Database::open(&named).unwrap();
    other.execute("CREATE TABLE theirs (x INTEGER)", &[]).unwrap();
    let before = fs::read(&named).unwrap();
    Database::open(&path).unwrap().execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    assert_eq!(fs::read(&named).unwrap(), before);
    // The names that a commit does use are no database's.
    for name in ["test.db.rattle-partial", "test.db.RATTLE-PARTIAL", "test.db.rattle-partial7"] {
        let error = Database::open(&path.with_file_name(name)).unwrap_err();
        assert!(matches!(&error, Error::File(why) if why.contains(".rattle-partial")), "{name}: {error:?}");
        assert!(!path.with_file_name(name).exists());
    }
    Database::open(&path.with_file_name("rattle-partial.db")).unwrap();
}

/// A database at `path` with the table `t` and the rows `ids`.
fn holding(path: &Path, ids: &str) -> Database {
    let mut db = Database::open(path).unwrap();
    db.execute("CREATE TABLE t (id INTEGER)", &[]).unwrap();
    db.execute(&format!("INSERT INTO t VALUES {ids}"), &[]).unwrap();
    db
}

fn ids(db: &mut Database) -> Vec<Value> {
    db.execute("SELECT id FROM t", &[]).unwrap().rows.into_iter().flatten().collect()
}

/// The commit of `db` is refused, on its own and in a transaction, which stays open; the file at `path` stays as it is.
fn not_written(db: &mut Database, path: &Path) {
    let before = fs::read(path).ok();
    let why = db.execute("INSERT INTO t VALUES (100)", &[]).unwrap_err();
    assert!(matches!(why, Error::File(_)) && why.to_string().contains("is not the one"), "{why}");
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO t VALUES (101)", &[]).unwrap();
    assert!(db.execute("COMMIT", &[]).unwrap_err().to_string().contains("is not the one"));
    assert!(db.in_transaction());
    db.execute("ROLLBACK", &[]).unwrap();
    assert_eq!(fs::read(path).ok(), before);
    let beside = fs::read_dir(path.parent().unwrap()).unwrap().flatten();
    assert!(beside.map(|entry| entry.file_name()).all(|name| !name.to_string_lossy().contains("partial")));
}

/// Windows does not rename a folder in which a file is open, as the lock file is.
#[cfg(unix)]
#[test]
fn a_folder_swapped_under_an_open_database_keeps_the_other_rows() {
    let root = scratch().parent().unwrap().to_path_buf();
    let (data, old) = (root.join("data"), root.join("data.old"));
    fs::create_dir(&data).unwrap();
    let path = data.join("app.db");
    let mut a = holding(&path, "(1)");
    fs::rename(&data, &old).unwrap();
    fs::create_dir(&data).unwrap();
    let mut b = holding(&path, "(2)");
    not_written(&mut a, &path);
    b.execute("INSERT INTO t VALUES (3)", &[]).unwrap();
    drop((a, b));
    assert_eq!(ids(&mut Database::open(&path).unwrap()), [Value::Int(2), Value::Int(3)]);
    assert_eq!(ids(&mut Database::open(&old.join("app.db")).unwrap()), [Value::Int(1)]);
}

#[test]
fn a_commit_is_refused_when_the_file_is_not_what_it_was() {
    // Removed while open: no new one is made in its place.
    let path = scratch();
    let mut db = holding(&path, "(1)");
    fs::remove_file(&path).unwrap();
    not_written(&mut db, &path);
    assert!(!path.exists());
    drop(db);
    // A backup of an earlier state put in its place.
    let path = scratch();
    let mut db = holding(&path, "(1)");
    let backup = fs::read(&path).unwrap();
    db.execute("INSERT INTO t VALUES (2)", &[]).unwrap();
    fs::write(&path, &backup).unwrap();
    not_written(&mut db, &path);
    // A file of the same length with other rows.
    let other = scratch();
    drop(holding(&other, "(3), (4)"));
    let path = scratch();
    let mut db = holding(&path, "(1), (2)");
    assert_eq!(fs::metadata(&path).unwrap().len(), fs::metadata(&other).unwrap().len());
    fs::copy(&other, &path).unwrap();
    not_written(&mut db, &path);
    // A file that appears where a new database is to be made.
    let path = scratch();
    let mut db = Database::open(&path).unwrap();
    fs::copy(&other, &path).unwrap();
    assert!(db.execute("CREATE TABLE t (id INTEGER)", &[]).unwrap_err().to_string().contains("is not the one"));
    assert_eq!(fs::read(&path).unwrap(), fs::read(&other).unwrap());
}

#[test]
fn commits_one_after_another_find_their_own_file() {
    let path = scratch();
    let mut db = holding(&path, "(1)");
    // The same bytes written again are the same state: nothing would be lost.
    fs::write(&path, fs::read(&path).unwrap()).unwrap();
    for n in 2..20 {
        db.execute("UPDATE t SET id = ?", &[Value::Int(n)]).unwrap();
        db.execute("BEGIN", &[]).unwrap();
        db.execute("INSERT INTO t VALUES (0)", &[]).unwrap();
        db.execute("COMMIT", &[]).unwrap();
        db.execute("DELETE FROM t WHERE id = 0", &[]).unwrap();
    }
    drop(db);
    let mut db = Database::open(&path).unwrap();
    db.execute("INSERT INTO t VALUES (20)", &[]).unwrap();
    assert_eq!(ids(&mut reopened(&path)), [Value::Int(19), Value::Int(20)]);
}
