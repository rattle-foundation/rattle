// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The command `db FILE SQL`: runs one statement on the database file FILE
//! and writes what it returns, one row a line, values split by tabs.
//!
//! Nobody has to read it to the end: with `db FILE SQL | head` the pipe is
//! closed early, which ends the command and is no error. Any other failure
//! to write (a full disk behind `>`) is one. Neither is a panic, and neither
//! takes back what the statement changed: that was committed before.

use crate::engine::Output;
use crate::store::Database;
use crate::value::Value;
use std::io::{self, BufWriter, ErrorKind, Write};
use std::path::Path;

/// Runs the command with its WORDS (without the program's name), writes to
/// OUT and complains to ERR, and gives the status to exit with: 0 when the
/// statement ran and nothing was lost, 1 when it failed or when its result
/// could not be written, 2 for the wrong words.
pub fn run(words: &[String], out: &mut dyn Write, err: &mut dyn Write) -> i32 {
    // (a complaint that nobody takes is lost: there is no other place for it)
    let [file, sql] = words else {
        let _ = writeln!(err, "usage: db FILE SQL");
        return 2;
    };
    let output = match Database::open(Path::new(file)).and_then(|mut db| db.execute(sql, &[])) {
        Ok(output) => output,
        Err(e) => {
            let _ = writeln!(err, "db: {}", shown(&e.to_string()));
            return 1;
        }
    };
    match write_output(&output, out) {
        Err(e) if e.kind() != ErrorKind::BrokenPipe => {
            let _ = writeln!(err, "db: the statement ran, but its result can't be written: {e}");
            1
        }
        _ => 0,
    }
}

/// The names of the columns, the rows, and how many rows were changed.
fn write_output(output: &Output, out: &mut dyn Write) -> io::Result<()> {
    let mut out = BufWriter::new(out);
    if !output.columns.is_empty() {
        writeln!(out, "{}", output.columns.iter().map(|name| shown(name)).collect::<Vec<_>>().join("\t"))?;
    }
    let mut line = Vec::new();
    for row in &output.rows {
        line.clear();
        for (i, cell) in row.iter().enumerate() {
            if i != 0 {
                line.push(b'\t');
            }
            match cell {
                Value::Null => line.extend_from_slice(b"NULL"),
                Value::Int(n) => write!(line, "{n}")?,
                Value::Text(t) => line.extend_from_slice(shown(t).as_bytes()),
            }
        }
        line.push(b'\n');
        out.write_all(&line)?;
    }
    if output.changed > 0 {
        writeln!(out, "{} rows changed", output.changed)?;
    }
    out.flush()
}

/// Text as it may go to a terminal: a tab or a new line is a space, and every other control character, which
/// could move the cursor or write over what is there, is written out.
fn shown(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.chars() {
        match c {
            '\t' | '\n' => out.push(' '),
            c if c.is_control() => out.extend(c.escape_default()),
            c => out.push(c),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    /// Takes ROOM bytes and then fails as KIND says.
    struct Narrow {
        room: usize,
        kind: ErrorKind,
        got: Vec<u8>,
    }

    impl Narrow {
        fn new(room: usize, kind: ErrorKind) -> Narrow {
            Narrow { room, kind, got: Vec::new() }
        }
    }

    impl Write for Narrow {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
            let n = bytes.len().min(self.room - self.got.len());
            if n == 0 && !bytes.is_empty() {
                return Err(io::Error::from(self.kind));
            }
            self.got.extend_from_slice(&bytes[..n]);
            Ok(n)
        }

        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }

    /// A database file of its own for each test, with 5000 rows.
    fn file(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!("db-run-{name}-{}.db", std::process::id()));
        let _ = std::fs::remove_file(&path);
        let mut db = Database::open(&path).unwrap();
        db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)", &[]).unwrap();
        let rows: Vec<String> = (0..5000).map(|n| format!("({n}, 'name {n}')")).collect();
        db.execute(&format!("INSERT INTO t VALUES {}", rows.join(", ")), &[]).unwrap();
        path
    }

    fn words(path: &Path, sql: &str) -> Vec<String> {
        vec![path.to_str().unwrap().to_string(), sql.to_string()]
    }

    #[test]
    fn a_reader_that_ends_early_ends_the_command_without_an_error() {
        let path = file("pipe");
        // It leaves before the first line, inside the rows, and before the last bytes.
        let whole = {
            let mut all = Vec::new();
            assert_eq!(run(&words(&path, "SELECT id, name FROM t"), &mut all, &mut io::sink()), 0);
            all
        };
        assert!(whole.starts_with(b"id\tname\n0\tname 0\n") && whole.ends_with(b"\n4999\tname 4999\n"));
        for room in [0, 20_000, whole.len() - 1] {
            let (mut out, mut err) = (Narrow::new(room, ErrorKind::BrokenPipe), Vec::new());
            assert_eq!(run(&words(&path, "SELECT id, name FROM t"), &mut out, &mut err), 0, "room for {room} bytes");
            assert_eq!((out.got.as_slice(), err.as_slice()), (&whole[..room], b"".as_slice()));
        }
        std::fs::remove_file(&path).unwrap();
    }

    #[test]
    fn a_result_that_cannot_be_written_is_an_error_and_the_change_stays() {
        let path = file("full");
        let (mut out, mut err) = (Narrow::new(5, ErrorKind::StorageFull), Vec::new());
        assert_eq!(run(&words(&path, "DELETE FROM t WHERE id < 4990"), &mut out, &mut err), 1);
        let said = String::from_utf8(err).unwrap();
        assert!(said.starts_with("db: the statement ran, but its result can't be written: ") && said.ends_with('\n'), "{said:?}");
        // A complaint that nobody takes changes nothing.
        let (mut out, mut err) = (Narrow::new(5, ErrorKind::StorageFull), Narrow::new(0, ErrorKind::StorageFull));
        assert_eq!(run(&words(&path, "SELECT id, name FROM t"), &mut out, &mut err), 1);
        assert_eq!(run(&words(&path, "SELECT nothing FROM t"), &mut out, &mut err), 1);
        assert_eq!(run(&[], &mut out, &mut err), 2);
        let mut all = Vec::new();
        assert_eq!(run(&words(&path, "SELECT id FROM t"), &mut all, &mut io::sink()), 0);
        assert_eq!(all, b"id\n4990\n4991\n4992\n4993\n4994\n4995\n4996\n4997\n4998\n4999\n");
        std::fs::remove_file(&path).unwrap();
    }

    #[test]
    fn a_short_row_after_a_long_one_keeps_empty_cells_and_no_tail() {
        let text = |t: &str| Value::Text(t.to_string());
        let output = Output {
            columns: vec!["name".into(), "count".into(), "note".into()],
            rows: vec![vec![text("café\t東京"), Value::Int(i64::MIN), text("first\nline")], vec![text(""), Value::Int(0), text("")]],
            changed: 0,
            id: None,
        };
        let mut out = Vec::new();
        write_output(&output, &mut out).unwrap();
        assert_eq!(out, "name\tcount\tnote\ncafé 東京\t-9223372036854775808\tfirst line\n\t0\t\n".as_bytes());
    }

    #[test]
    fn what_is_written_is_one_line_a_row_and_holds_no_control_character() {
        let path = file("shown");
        let say = |sql: &str| {
            let (mut out, mut err) = (Vec::new(), Vec::new());
            let status = run(&words(&path, sql), &mut out, &mut err);
            (status, String::from_utf8(out).unwrap(), String::from_utf8(err).unwrap())
        };
        assert_eq!(say("UPDATE t SET name = 'a\tb\nc\u{1b}[2Jd' WHERE id = 1"), (0, "1 rows changed\n".into(), "".into()));
        assert_eq!(say("UPDATE t SET name = NULL WHERE id = 2"), (0, "1 rows changed\n".into(), "".into()));
        assert_eq!(say("DELETE FROM t WHERE id = 90000"), (0, "".into(), "".into()));
        assert_eq!(say("SELECT id, name FROM t WHERE id > 0 LIMIT 2"), (0, "id\tname\n1\ta b c\\u{1b}[2Jd\n2\tNULL\n".into(), "".into()));
        let (status, out, err) = say("SELECT '\u{1b}");
        assert!(status == 1 && out.is_empty() && err.starts_with("db: ") && !err.contains('\u{1b}'), "{err:?}");
        std::fs::remove_file(&path).unwrap();
    }
}
