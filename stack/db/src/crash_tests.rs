// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A process killed while it commits, and a commit whose folder can't be
//! flushed. The system goes on after a kill, so that tests what each call
//! leaves for the next, and not what a power cut leaves of the disk:
//! `docs/CRASH.md` says what is known of that.

#[cfg(unix)]
use crate::lock_tests::reopened;
use crate::store::Database;
use crate::value::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Adds the rows 1, 2, 3 and so on, each in a commit of its own, and says so
/// after each. It ends when it is killed.
fn insert_until_killed(path: &Path) {
    let mut db = Database::open(path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    for n in 1..100_000 {
        db.execute("INSERT INTO a VALUES (?)", &[Value::Int(n)]).unwrap();
        println!("done {n}");
        std::io::stdout().flush().unwrap();
    }
}

/// The number in a line `done 7`. The harness may have put its own words
/// before it.
fn reported(line: &str) -> Option<u64> {
    line.rsplit_once("done ")?.1.parse().ok()
}

#[test]
fn a_kill_leaves_the_old_or_the_new_tables() {
    // The child is this same test, run again with the path set.
    if let Some(path) = std::env::var_os("DB_KILLED_CHILD") {
        return insert_until_killed(Path::new(&path));
    }
    let dir = std::env::temp_dir().join(format!("db-kill-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    for round in 0..24u64 {
        let path = dir.join(format!("{round}.db"));
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "--nocapture", "crash_tests::a_kill_leaves_the_old_or_the_new_tables"])
            .env("DB_KILLED_CHILD", &path)
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut lines = BufReader::new(child.stdout.take().unwrap()).lines();
        let mut done = 0u64;
        // The kill comes after some commits and then a little later each time,
        // so it lands in different calls of the next one.
        while done < 1 + round % 8 {
            done = reported(&lines.next().unwrap().unwrap()).unwrap_or(done);
        }
        let wait = Instant::now();
        while wait.elapsed() < Duration::from_micros(round * 31 % 400) {}
        child.kill().unwrap();
        child.wait().unwrap();
        // What it said before it died counts too; a last line may be cut.
        for line in lines.map_while(Result::ok) {
            done = reported(&line).unwrap_or(done);
        }
        let mut db = Database::open(&path).unwrap();
        let rows = db.execute("SELECT x FROM a", &[]).unwrap().rows;
        let count = rows.len() as u64;
        assert!(count == done || count == done + 1, "round {round}: {done} were committed, {count} are there");
        let wanted: Vec<Vec<Value>> = (1..=count).map(|n| vec![Value::Int(n as i64)]).collect();
        assert_eq!(rows, wanted, "round {round}");
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

/// Lets the folder's files be made and renamed, but not the folder be opened,
/// and so not flushed. Gives false where that stops nobody, as for root.
#[cfg(unix)]
fn stop_opening(folder: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(folder, std::fs::Permissions::from_mode(0o300)).unwrap();
    std::fs::File::open(folder).is_err()
}

/// `Ok` says that a commit is durable, so a folder that can't be flushed is an
/// error, for a path with a folder part and for one with none.
#[cfg(unix)]
#[test]
fn a_commit_whose_folder_cant_be_flushed_is_an_error() {
    if let Some(path) = std::env::var_os("DB_NO_FLUSH_CHILD") {
        // The folder of the path, or the one that this process runs in.
        let mut db = Database::open(Path::new(&path)).unwrap();
        let error = db.execute("CREATE TABLE b (x INTEGER)", &[]).unwrap_err().to_string();
        assert!(error.contains("may not be durable"), "{error}");
        // This handle has the old tables still.
        assert!(db.execute("SELECT x FROM b", &[]).is_err());
        println!("done 1");
        return;
    }
    let dir = std::env::temp_dir().join(format!("db-flush-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let absolute = dir.join("a.db");
    let paths = [absolute.as_path(), Path::new("bare.db"), Path::new("./dot.db")];
    for path in paths {
        let mut db = Database::open(&dir.join(path)).unwrap();
        db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    }
    let mut said = Vec::new();
    if stop_opening(&dir) {
        for path in paths {
            let out = Command::new(std::env::current_exe().unwrap())
                .args(["--exact", "--nocapture", "crash_tests::a_commit_whose_folder_cant_be_flushed_is_an_error"])
                .env("DB_NO_FLUSH_CHILD", path)
                .current_dir(&dir)
                .output()
                .unwrap();
            said.push((path, out));
        }
    }
    // First, so that a failure leaves no folder that nobody can remove.
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).unwrap();
    for (path, out) in said {
        let said = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
        assert!(out.status.success() && said.contains("done 1"), "{}: {said}", path.display());
    }
    // The new file was in place by then. It is whole: the old tables or the new.
    for path in paths {
        let mut db = Database::open(&dir.join(path)).unwrap();
        assert!(db.execute("SELECT x FROM a", &[]).is_ok());
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

/// A disk that is full: the commit is an error and changes nothing, and what it wrote is taken away, or the disk would
/// stay full, for every program on it. A limit on the size of a file stands in for the full disk.
#[cfg(unix)]
#[test]
fn a_commit_that_finds_no_room_leaves_nothing_behind() {
    if let Some(path) = std::env::var_os("DB_NO_ROOM_CHILD") {
        let path = Path::new(&path);
        let mut db = Database::open(path).unwrap();
        let long = Value::Text("x".repeat(100_000));
        let error = db.execute("INSERT INTO a VALUES (?)", &[long]).unwrap_err().to_string();
        assert!(!path.with_extension("db.rattle-partial").exists(), "after: {error}");
        // Both the handle and the file have the row that was there, and the next commit goes through.
        for db in [&mut db, &mut reopened(path)] {
            assert_eq!(db.execute("SELECT x FROM a", &[]).unwrap().rows, [[Value::Text("old".into())]]);
        }
        db.execute("INSERT INTO a VALUES ('new')", &[]).unwrap();
        println!("done 1");
        return;
    }
    let folder = Folder::new("no-room");
    let mut db = Database::open(&folder.file()).unwrap();
    db.execute("CREATE TABLE a (x TEXT)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES ('old')", &[]).unwrap();
    // The child opens the file.
    drop(db);
    // 32 blocks of 512 or 1,024 bytes. Past them a write is an error once the signal that comes with it is ignored.
    let out = Command::new("sh")
        .args(["-c", "trap '' XFSZ; ulimit -f 32; exec \"$@\"", "sh"])
        .arg(std::env::current_exe().unwrap())
        .args(["--exact", "--nocapture", "crash_tests::a_commit_that_finds_no_room_leaves_nothing_behind"])
        .env("DB_NO_ROOM_CHILD", folder.file())
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(out.status.success() && said.contains("done 1"), "{said}");
}

/// A rename that failed leaves the old file, and the new one is taken away. But where a rename is more than one step,
/// as on some network drives, the old file may be gone by then: the new one is all there is, so it stays and the error
/// names it.
#[cfg(unix)]
#[test]
fn a_rename_that_failed_leaves_the_old_file_or_else_the_new_one() {
    let (folder, _) = with_table("rename-failed");
    let (path, partial, other) = (folder.file(), folder.0.join("a.db.rattle-partial"), folder.0.join("b.db"));
    let mut db = Database::open(&other).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (7)", &[]).unwrap();
    let tables = crate::file::decode(&std::fs::read(&other).unwrap()).unwrap();
    let refused = || Err(std::io::ErrorKind::PermissionDenied.into());

    let error = Database::save_with(&path, &tables, &mut false, &mut held(&path), |_| {}, |_, _| refused()).unwrap_err();
    assert!(!partial.exists() && !error.contains("gone"), "{error}");
    assert_eq!(in_the_file(&folder), []);

    let error = Database::save_with(&path, &tables, &mut false, &mut held(&path), |_| {}, |_, to| {
        std::fs::remove_file(to).unwrap();
        refused()
    });
    let error = error.unwrap_err();
    assert!(!path.exists() && error.ends_with(&format!("the new one is {}", partial.display())), "{error}");
    std::fs::rename(&partial, &path).unwrap();
    assert_eq!(in_the_file(&folder), [7]);

    // The first commit of a database has no old file, so none is gone.
    std::fs::remove_file(&path).unwrap();
    let error = Database::save_with(&path, &tables, &mut false, &mut held(&path), |_| {}, |_, _| refused()).unwrap_err();
    assert!(!partial.exists() && !error.contains("gone"), "{error}");
}

/// Another process that commits at the same moment has a lock on its new file. A commit neither takes that away nor puts
/// it in the place of the database, and doesn't wait for it either: it writes a new file of its own.
#[cfg(unix)]
#[test]
fn two_commits_at_the_same_moment_write_two_new_files() {
    let (folder, mut db) = with_table("two-files");
    let partial = folder.0.join("a.db.rattle-partial");
    let mut other = std::fs::File::create(&partial).unwrap();
    other.write_all(b"half of it").unwrap();
    // As it is for a database that nobody may write to: the new file gets the permissions of the old one.
    other.set_permissions(std::os::unix::fs::PermissionsExt::from_mode(0o444)).unwrap();
    other.lock().unwrap();
    db.execute("INSERT INTO a VALUES (7)", &[]).unwrap();
    assert_eq!((in_the_file(&folder), std::fs::read(&partial).unwrap()), (vec![7], b"half of it".to_vec()));
    assert!(!folder.0.join("a.db.rattle-partial1").exists());
    // The other process dies, and what it has written is a leftover now. The next commit takes it away; here a later one
    // may, since a program that another test starts at this moment has the lock too until it runs.
    drop(other);
    let mut rows = vec![7];
    while partial.exists() {
        rows.push(rows[rows.len() - 1] + 1);
        assert!(rows.len() < 1000, "the leftover stays");
        db.execute("INSERT INTO a VALUES (?)", &[Value::Int(rows[rows.len() - 1])]).unwrap();
    }
    assert_eq!(in_the_file(&folder), rows);
}

/// The new file of another user can't be opened until it has the permissions of the old one. It is no leftover either.
#[cfg(unix)]
#[test]
fn the_new_file_of_another_user_is_left_alone() {
    let (folder, mut db) = with_table("another-user");
    let partial = folder.0.join("a.db.rattle-partial");
    std::fs::write(&partial, b"").unwrap();
    std::fs::set_permissions(&partial, std::os::unix::fs::PermissionsExt::from_mode(0o0)).unwrap();
    // Root can open it.
    if std::fs::File::open(&partial).is_err() {
        db.execute("INSERT INTO a VALUES (7)", &[]).unwrap();
        assert_eq!((in_the_file(&folder), partial.exists()), (vec![7], true));
    }
}

/// Without a free descriptor a commit can't see whose the file there is. It is an error, and takes nothing away.
#[cfg(unix)]
#[test]
fn a_commit_without_a_free_descriptor_takes_nothing_away() {
    if let Some(path) = std::env::var_os("DB_NO_DESCRIPTOR_CHILD") {
        let mut db = Database::open(Path::new(&path)).unwrap();
        let mut held = Vec::new();
        while let Ok(one) = std::fs::File::open(&path) {
            held.push(one);
        }
        let error = db.execute("INSERT INTO a VALUES (7)", &[]).unwrap_err().to_string();
        held.clear();
        println!("done {}: {error}", std::fs::read_to_string(Path::new(&path).with_extension("db.rattle-partial")).unwrap());
        return;
    }
    let (folder, _) = with_table("no-descriptor");
    std::fs::write(folder.0.join("a.db.rattle-partial"), "whose").unwrap();
    let out = Command::new("sh")
        .args(["-c", "ulimit -n 64; exec \"$@\"", "sh"])
        .arg(std::env::current_exe().unwrap())
        .args(["--exact", "--nocapture", "crash_tests::a_commit_without_a_free_descriptor_takes_nothing_away"])
        .env("DB_NO_DESCRIPTOR_CHILD", folder.file())
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(out.status.success() && said.contains("done whose"), "{said}");
}

/// Whoever opens a pipe waits until somebody writes to it, perhaps for good. One in the place of the new file is
/// removed and not opened.
#[cfg(unix)]
#[test]
fn a_pipe_in_the_place_of_the_new_file_is_not_waited_for() {
    let (folder, mut db) = with_table("pipe");
    let partial = folder.0.join("a.db.rattle-partial");
    assert!(Command::new("mkfifo").arg(&partial).status().unwrap().success());
    let (done, result) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = done.send(db.execute("INSERT INTO a VALUES (7)", &[]).map(|_| ()));
    });
    assert_eq!(result.recv_timeout(Duration::from_secs(10)), Ok(Ok(())));
    assert_eq!((in_the_file(&folder), partial.exists()), (vec![7], false));
}

/// While a commit has its new file nobody takes that away, however the steps of several fall together. (So many rounds
/// that also one processor for all four threads finds what could go wrong.)
#[cfg(unix)]
#[test]
fn a_new_file_stays_for_as_long_as_its_commit_has_it() {
    let folder = Folder::new("several");
    let commit = || {
        for round in 0..10_000 {
            let (ours, name) = crate::store::create_private(&folder.file()).unwrap();
            std::thread::yield_now();
            assert!(crate::store::still_ours(&ours, &name).is_ok(), "in round {round}");
            std::fs::remove_file(&name).unwrap();
        }
    };
    std::thread::scope(|threads| (0..4).for_each(|_| drop(threads.spawn(commit))));
}

/// On a file system without locks the other's file may stand in the place of ours, half written. It is not put in the
/// place of the database, but left to the other.
#[cfg(unix)]
#[test]
fn the_unfinished_file_of_another_commit_is_not_put_in_place() {
    let (folder, mut db) = with_table("two-commits");
    db.execute("INSERT INTO a VALUES (7)", &[]).unwrap();
    let tables = crate::file::decode(&std::fs::read(folder.file()).unwrap()).unwrap();
    let partial = folder.0.join("a.db.rattle-partial");
    for half in [Some("half of it"), None] {
        let other = |ours: &Path| {
            std::fs::remove_file(ours).unwrap();
            if let Some(half) = half {
                std::fs::write(ours, half).unwrap();
            }
        };
        let mut unsettled = false;
        let rename = |from: &Path, to: &Path| std::fs::rename(from, to);
        let done = Database::save_with(&folder.file(), &tables, &mut unsettled, &mut held(&folder.file()), other, rename);
        assert_eq!(in_the_file(&folder), [7]);
        assert!(done.unwrap_err().contains("another process") && !unsettled);
        assert_eq!(std::fs::read_to_string(&partial).ok().as_deref(), half);
    }
}

/// The stamp of the file that is there, as a handle that has just opened it holds it.
#[cfg(unix)]
fn held(path: &Path) -> Vec<crate::store::Stamp> {
    vec![crate::store::stamp(path).unwrap()]
}

/// A path with no folder part is in the folder that the process runs in.
#[test]
fn a_bare_path_is_in_the_folder_dot() {
    use crate::store::folder_of;
    assert_eq!(folder_of(Path::new("x.db")), Path::new("."));
    assert_eq!(folder_of(Path::new("a/x.db")), Path::new("a"));
    assert_eq!(folder_of(Path::new("/x.db")), Path::new("/"));
}

/// A folder of its own for one test, which the test may stop from being
/// opened. It is made open again and removed when the test ends, so that a
/// failed test leaves no folder that nobody can remove.
#[cfg(unix)]
struct Folder(std::path::PathBuf);

#[cfg(unix)]
impl Folder {
    fn new(name: &str) -> Folder {
        let dir = std::env::temp_dir().join(format!("db-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        Folder(dir)
    }

    fn file(&self) -> std::path::PathBuf {
        self.0.join("a.db")
    }

    /// Whether the folder is stopped now, as `stop_opening` says.
    fn stop(&self) -> bool {
        stop_opening(&self.0)
    }

    fn heal(&self) {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&self.0, std::fs::Permissions::from_mode(0o700)).unwrap();
    }
}

#[cfg(unix)]
impl Drop for Folder {
    fn drop(&mut self) {
        self.heal();
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// A database with the table `a`, and the folder it is in.
#[cfg(unix)]
fn with_table(name: &str) -> (Folder, Database) {
    let folder = Folder::new(name);
    let mut db = Database::open(&folder.file()).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    (folder, db)
}

/// What a new `Database` reads from the file: the rows of `a`.
#[cfg(unix)]
fn in_the_file(folder: &Folder) -> Vec<i64> {
    let rows = reopened(&folder.file()).execute("SELECT x FROM a", &[]).unwrap().rows;
    rows.into_iter().map(|row| if let Value::Int(n) = row[0] { n } else { panic!("{row:?}") }).collect()
}

#[cfg(unix)]
fn not_durable(result: Result<crate::engine::Output, crate::Error>) {
    let error = result.unwrap_err().to_string();
    assert!(error.contains("may not be durable"), "{error}");
}

/// After "the change may not be durable" the file has the new tables and the
/// handle the old ones. A COMMIT that leaves the tables as the handle has them
/// must not say `Ok` while the file holds something else.
#[cfg(unix)]
#[test]
fn a_commit_after_a_commit_that_may_not_be_durable_writes_the_file() {
    let (folder, mut db) = with_table("commit-again");
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("COMMIT", &[]));
    // The row is gone from the transaction, so its tables are the old ones.
    db.execute("DELETE FROM a WHERE x = 1", &[]).unwrap();
    // The folder still can't be flushed, so the file isn't known to be durable.
    not_durable(db.execute("COMMIT", &[]));
    folder.heal();
    db.execute("COMMIT", &[]).unwrap();
    assert!(!db.in_transaction());
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
}

#[cfg(unix)]
#[test]
fn a_commit_that_changes_nothing_writes_over_the_file_when_the_disk_is_back() {
    let (folder, mut db) = with_table("commit-healed");
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("COMMIT", &[]));
    folder.heal();
    db.execute("DELETE FROM a WHERE x = 1", &[]).unwrap();
    db.execute("COMMIT", &[]).unwrap();
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
}

/// The same for a statement outside BEGIN that leaves the tables as they are.
#[cfg(unix)]
#[test]
fn a_statement_after_one_that_may_not_be_durable_writes_the_file() {
    let (folder, mut db) = with_table("autocommit-again");
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("INSERT INTO a VALUES (1)", &[]));
    // This handle has no row 1, so the DELETE changes nothing in memory.
    not_durable(db.execute("DELETE FROM a WHERE x = 1", &[]));
    folder.heal();
    db.execute("DELETE FROM a WHERE x = 1", &[]).unwrap();
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
    assert!(db.execute("SELECT x FROM a", &[]).unwrap().rows.is_empty());
}

#[cfg(unix)]
#[test]
fn a_statement_that_changes_nothing_writes_over_the_file_when_the_disk_is_back() {
    let (folder, mut db) = with_table("autocommit-healed");
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("INSERT INTO a VALUES (1)", &[]));
    folder.heal();
    db.execute("DELETE FROM a WHERE x = 1", &[]).unwrap();
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
    // A DROP that finds nothing is a statement that writes, too.
    let (folder, mut db) = with_table("drop-healed");
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("INSERT INTO a VALUES (1)", &[]));
    folder.heal();
    db.execute("DROP TABLE IF EXISTS nothing", &[]).unwrap();
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
    // The same for an UPDATE whose SET leaves the row as it was: the engine says that nothing differs in memory, and
    // the file is written all the same while it may hold tables that this handle does not.
    {
        let (folder, mut db) = with_table("update-healed");
        db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
        if !folder.stop() {
            return;
        }
        // The file has the row 2 by now, and this handle has not.
        not_durable(db.execute("INSERT INTO a VALUES (2)", &[]));
        folder.heal();
        // The row is read and put back as it was, so nothing differs here, and the file is put right all the same.
        assert_eq!(db.execute("UPDATE a SET x = x", &[]).unwrap().changed, 1);
        assert_eq!(in_the_file(&folder), vec![1]);
    }
}

/// ROLLBACK forgets every change since BEGIN, also the one that the file has.
#[cfg(unix)]
#[test]
fn a_rollback_after_a_commit_that_may_not_be_durable_undoes_the_file() {
    let (folder, mut db) = with_table("rollback-healed");
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("COMMIT", &[]));
    folder.heal();
    db.execute("ROLLBACK", &[]).unwrap();
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
}

/// A rename that fails may have changed the name all the same, so ROLLBACK writes
/// the file then too. This one fails for there is a folder of that name.
#[cfg(unix)]
#[test]
fn a_rollback_after_a_rename_that_failed_writes_the_file() {
    let (folder, mut db) = with_table("rename");
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    std::fs::remove_file(folder.file()).unwrap();
    std::fs::create_dir(folder.file()).unwrap();
    db.execute("COMMIT", &[]).unwrap_err();
    std::fs::remove_dir(folder.file()).unwrap();
    db.execute("ROLLBACK", &[]).unwrap();
    assert_eq!(in_the_file(&folder), Vec::<i64>::new());
}

/// If the file can't be written back, ROLLBACK says so, and still ends the
/// transaction, so that a caller who ignores the error isn't left in it. The
/// next write puts the file right.
#[cfg(unix)]
#[test]
fn a_rollback_that_cant_undo_the_file_says_so_and_ends_the_transaction() {
    let (folder, mut db) = with_table("rollback");
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", &[]).unwrap();
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("COMMIT", &[]));
    not_durable(db.execute("ROLLBACK", &[]));
    assert!(!db.in_transaction());
    folder.heal();
    db.execute("INSERT INTO a VALUES (2)", &[]).unwrap();
    assert_eq!(in_the_file(&folder), vec![2]);
}

/// Once a write has gone through, a commit that changes nothing writes nothing:
/// the mark is gone, and nothing is written for every call.
#[cfg(unix)]
#[test]
fn a_write_that_goes_through_ends_the_rewriting() {
    let (folder, mut db) = with_table("settled");
    if !folder.stop() {
        return;
    }
    not_durable(db.execute("INSERT INTO a VALUES (1)", &[]));
    folder.heal();
    db.execute("INSERT INTO a VALUES (2)", &[]).unwrap();
    assert_eq!(in_the_file(&folder), vec![2]);
    // Stopped again, a call that has nothing to write is not an error.
    assert!(folder.stop());
    db.execute("BEGIN", &[]).unwrap();
    db.execute("COMMIT", &[]).unwrap();
    db.execute("DELETE FROM a WHERE x = 99", &[]).unwrap();
    db.execute("BEGIN", &[]).unwrap();
    db.execute("ROLLBACK", &[]).unwrap();
}

/// If a power cut keeps the rename and loses the file's bytes (what `save`'s
/// flush of the file rules out, but a disk that lies about a flush does not),
/// the file is cut short or has zeros in it. `open` must refuse such a file and
/// never read other tables from it.
#[test]
fn a_file_that_is_cut_short_or_has_zeros_in_it_is_refused() {
    let dir = std::env::temp_dir().join(format!("db-torn-file-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("a.db");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER, y TEXT)", &[]).unwrap();
    for n in 0..5 {
        db.execute("INSERT INTO a VALUES (?, ?)", &[Value::Int(n), Value::Text(format!("row {n}"))]).unwrap();
    }
    let whole = std::fs::read(&path).unwrap();
    crate::file::decode(&whole).unwrap(); // the whole file reads
    for len in 0..whole.len() {
        let result = crate::file::decode(&whole[..len]);
        assert!(result.is_err(), "cut to {len} bytes was read");
    }
    for from in 0..whole.len() {
        for run in [1, 2, 8, 64] {
            let mut torn = whole.clone();
            let to = (from + run).min(torn.len());
            torn[from..to].fill(0);
            if torn != whole {
                assert!(crate::file::decode(&torn).is_err(), "zeros at {from}..{to} were read");
            }
        }
    }
    let _ = std::fs::remove_dir_all(&dir);
}
