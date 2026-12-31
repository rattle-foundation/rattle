# db

An embedded SQL database in one file, written in Rattle with no C library. The whole database is held in memory and each commit writes the whole file, so it fits an app's own data, not a data warehouse.

**One `Database` at a time has a file open.** `open` makes the path absolute, so a later change of the working folder does not move the database, and takes a lock on a file beside it, `NAME.lock`, and a second one, in the same program or in another, `db FILE SQL` included, is refused with an error that says so, however the path is spelled (on Windows too: other capitals, a dot or a space at the end, the short name). The system gives the lock up when the process ends, however it ends, so there is nothing to clean up after a crash; the empty `NAME.lock` stays, and must not be removed while a program has the database open. So a new instance of a service starts when the old one has ended, and not beside it. Where `NAME.lock` can't be made or written (a folder or a file that is read-only for this user), the database opens and reads, and every commit is refused; a program that shares the file through `chmod` and `chgrp` gives `NAME.lock` the same. A commit also looks whether the file is still what this `Database` read or wrote, and writes nothing if not: if it was removed, restored from a backup, written by another, or its folder renamed and another put in its place. The error says so; open it again. It looks just before it renames the new file into place, so a change between the two goes unseen: this is a guard against accidents, not a second lock. On a file system that has no locks that guard is all there is, and on a network drive don't count on either. A hard link is a second name that the lock does not know: the two names give two handles, so don't give a database one. In a container, mount the folder that holds the file and not the file alone: a commit renames a new file over it, which the system refuses for a mount point (`Device or resource busy`).

## A first database

With `cargo rattle` installed, take the source of `db`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/db
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use db::store::Database;
use db::value::Value;
use std::path::Path;

#[unconfined]
fn main() -> Result<(), db::Error> {
    let mut db = Database::open(Path::new("shop.db"))?;
    db.execute("CREATE TABLE IF NOT EXISTS item (id INTEGER PRIMARY KEY, name TEXT NOT NULL)", &[])?;
    db.execute("INSERT INTO item (name) VALUES (?)", &[Value::Text("tea".into())])?;
    let found = db.execute("SELECT id, name FROM item", &[])?;
    println!("{:?}", found.rows);
    Ok(())
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines. The database is the file `shop.db`, so each run adds a row:

```text
[[Int(1), Text("tea")]]
```

## What a program often needs

- `CREATE TABLE IF NOT EXISTS` and `DROP TABLE IF EXISTS` are read, so a program can make its tables at each start.
- A later version of a program adds a field with `ALTER TABLE t ADD COLUMN name TEXT` (in a [`migrate`](../migrate/README.md) step). The rows that are there have `NULL` in it, so it can be `NOT NULL` only while the table has no row; it can be `UNIQUE` and not `PRIMARY KEY`. There is no `DEFAULT`, and no column is dropped, renamed or changed: [make the table again](#change-a-table) for that.
- A column may be `UNIQUE`: no two rows have the same value there, except that any number may have `NULL`, as in SQL. It is written after the type (`name TEXT NOT NULL UNIQUE`); `UNIQUE (a, b)` over two columns is not read. A file with such a column is not opened by 0.1 preview programs, which refuse it (`unknown flags`) instead of writing rows that break the rule; a file without one is what it was.
- An `INSERT` that names its columns and leaves out an `INTEGER PRIMARY KEY` gets an id: the largest one in the table plus one, 1 in a table without rows, and an error past `i64::MAX`. `execute` says which in `Output::id` (of the last row, when there are several; they count up by one). It is not a counter that is kept: **once the rows with the largest ids are deleted, their ids are given out again**, so don't let an id that left the program, in a link for example, stand for one row for good. An `INSERT` without column names has a value for every column, and `NULL` is not one for the key.
- `execute` and `open` give a `db::Error`, which says in words what went wrong. To answer "that name is taken", match `Error::KeyTaken`; `Null`, `WrongType`, `Syntax`, `Locked`, `File` and `Refused` (any other statement that can't run) are the other cases, and more may come, so a `match` needs a `_` arm. It is a `std::error::Error`, so `?` puts it into a `Box<dyn Error>` (in a `.rt` file write `Box<dyn std::error::Error + Drop>`: Rattle drops a boxed value only where its type says `Drop`); where a function returns a `String`, write `.map_err(|e| e.to_string())`.

## Change a table

To drop, rename or change a column, or to add a rule that the rows must keep, the program reads the rows, drops the table and makes it again, all in one transaction. A kill or an error before the `COMMIT` leaves the old table in the file.

```rust
db.execute("BEGIN", &[])?;
let rows = db.execute("SELECT id, name FROM users", &[])?.rows; // the columns that stay
db.execute("DROP TABLE users", &[])?;
db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)", &[])?;
for row in &rows {
    db.execute("INSERT INTO users VALUES (?, ?)", row)?; // a row that breaks a new rule is an error here
}
db.execute("COMMIT", &[])?;
```

After an error, `ROLLBACK` (or drop the `Database`). This is not a [`migrate`](../migrate/README.md) step, which is SQL alone, so run it from the program and only while it is needed: `SELECT name_of_the_old_column FROM users LIMIT 0` is an error once the column is gone. A column that the program no longer writes but that is `NOT NULL` makes every `INSERT` fail (`column note may not be NULL`) until the table is made again.

| Part | What it does |
|---|---|
| `value` | `Value` (`Null`, `Int(i64)`, `Text`) and the two column types; strict, nothing is converted |
| `parse` | SQL text to one `Statement`: CREATE TABLE, ALTER TABLE (ADD COLUMN only), DROP TABLE, INSERT, SELECT (`[INNER]` and `LEFT` `JOIN ... ON`, table aliases and `t.col`, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT, OFFSET, `count(*)`, `count(expr)` and the aggregates `sum`, `avg`, `min`, `max` in the SELECT list, HAVING and ORDER BY), UPDATE, DELETE, BEGIN, COMMIT, ROLLBACK. Anything else, and anything after the statement, is an error. Depth and size are bounded. `group` and `having` are reserved; the aggregate names are read as functions only when `(` follows |
| `order` | What `ORDER BY` names: a name alone is first a column of the answer (`SELECT 0 - n AS n ... ORDER BY n` sorts what is shown), then one of the table; a number alone is the column of the answer at that place, from 1. A name that two different columns of the answer have is an error, as in PostgreSQL. Inside an expression both are what they are elsewhere |
| `index` | Where each value of a `PRIMARY KEY` or `UNIQUE` column is, in memory only: the file has no index, and `open` builds it |
| `engine` | Runs a statement on the tables in memory, all or nothing. NULL is unknown and aggregates skip it, giving NULL over an empty group; overflow and division by zero are errors |
| `join` | `[INNER] JOIN ... ON`, `LEFT [OUTER] JOIN ... ON` and qualified names, in SELECT only (`UPDATE` and `DELETE` take plain names). A plain name that two tables have is an error, even when no row is read, except a name of the answer in `ORDER BY`. A `LEFT JOIN` keeps a row without a partner once, with NULL in each column of the joined table. `RIGHT`, `FULL`, `CROSS` and `NATURAL` joins are refused. One equality between two columns of the same type is looked up by value; any other `ON` is checked pair by pair, so for a large key join put the other conditions in `WHERE`, which gives the same rows. A SELECT joins 64 tables at most, into rows of 10,000 columns and 1,000,000 rows, reads 30,000,000 values at most doing it, and builds rows that hold 256 MiB of text at most. `inner`, `join` and `on` are reserved words |
| `aggregate` | The aggregates `sum`, `avg`, `min` and `max` over a group's values (added in `i128`, so row order does not matter), `count(*)` over its rows, `count(expr)` over the rows where it is not NULL, and which columns a grouped query may name |
| `file` | The file's bytes: a header, the tables and an FNV-1a sum. A file cut short, damaged or crafted is refused whole |
| `store` | `Database`: opens a file, runs statements with `?` parameters (exactly as many as the statement has), commits by writing a new file (`NAME.rattle-partial`, which no database may be called), flushing it and renaming it over the old one |
| `run` | The command `db FILE SQL`: runs one statement and prints the rows, split by tabs. A reader that stops early, as `head` does, is no error; a result that can't be written, to a full disk for example, is one, and the statement has run |

What it keeps, each tested in `src/tests.rs`, `src/aggregate_tests.rs`, `src/analysis_tests.rs`, `src/having_tests.rs`, `src/order_tests.rs`, `src/expr_tests.rs`, `src/review_tests.rs` and `src/lock_tests.rs`:

- values from the program go in only as `?` parameters and are data however they read;
- a value that does not fit its column, a NULL in a NOT NULL column and a repeated value in a `PRIMARY KEY` or `UNIQUE` column are refused;
- `sum`, `avg`, `min` and `max` skip NULLs and give NULL over an empty group; `sum` and `avg` need INTEGER — a TEXT column, a text literal, a `||` concatenation, a negation of one or arithmetic with a known text operand is refused before any row is read — add up in `i128` so the row order does not matter, and report an overflow only when the final result does not fit i64; `avg` gives an INTEGER too, truncated toward zero (the mean of 1 and 2 is 1); `count(expr)` counts the rows where it is not NULL; `group` and `having` are reserved words while the aggregate names stay usable as names; GROUP BY splits the rows into groups, HAVING keeps the groups whose condition is true, a column named outside an aggregate must be a grouping column or stand in a part that is one of the GROUP BY expressions, and every column that a SELECT, an UPDATE or a DELETE names must exist in the table, whatever rows it holds;
- `ORDER BY` takes a name or a number of a column of the answer as PostgreSQL does (`order`): a name that two different columns of the answer have, and a number outside the answer, are errors. A constant in `GROUP BY` is refused, since to SQL a number there is a column of the answer. `NULL` comes first, as in SQLite, and not last as in PostgreSQL;
- a failed statement changes nothing, and ROLLBACK forgets every change since BEGIN;
- what committed is in the file when `execute` returns; a commit that fails before its rename leaves the old file, and nothing beside it (on a full disk a part of the new file would keep it full); so does one whose rename fails, unless the old file is gone then, which a network drive may do: the new file, whole, stays beside its place, and the error names it. If the folder can't be flushed, the commit is an error that says that the change may not be durable: the new file is in place, and after a power cut it is that one or the old one, whole. Either way the transaction stays open to try again. After such an error the handle remembers that the file may hold other tables than it does, and until a write has gone through whole, every COMMIT, every statement outside BEGIN that changes something and every ROLLBACK writes its tables, even when nothing changed in memory; if that write fails too, it is an error, and a failed ROLLBACK still ends the transaction. SELECT shows what the handle holds, not the file. A handle that is dropped takes this memory with it: the change stays in the file, and whoever opens it next sees it, durable or not. Windows can't flush a folder, so there `Ok` doesn't cover a power cut. Windows also refuses the rename while another program has the file open: a commit tries for a second, then is an error that says so.

On Unix a new database file is for its owner alone (mode 0600), and a commit keeps the permissions and the group the file has, so `chmod` and `chgrp` once are enough to share it or to close it. Whoever commits becomes the owner of the new file, except root, which keeps the old one: run programs that write as the database's user, or give the group read and write. A commit fails where the group may read the file and the new one can't be given to it. A path that is a link stands for the file behind it: commits write that file and leave the link.

## How to back up and restore

Don't copy the file of a running program with `cp` and call it a backup: ask the `Database`, which knows what is committed.

```rust
db.backup_to(Path::new("backups/app.db"))?;
```

The copy is a database file of its own with every committed row; what an open transaction has changed is not in it. It is written beside its place and renamed there, as a commit is, so an error or a crash leaves what was there before or the whole copy. It replaces an earlier database file and nothing else: the database's own file, a link, a file that is no database, a database that a program has open and a name that ends in `.lock` are refused. On Unix a new copy is for its owner alone, and an empty `NAME.lock` stays beside it.

`db` runs on one thread, so a backup takes as long as a commit of the whole database, and statements wait that long. Take several names, such as one for each day: a copy made after a mistake holds the mistake. A copy on the same disk does not survive the disk.

To restore:

1. Stop the program that has the database open. While it runs, its commits are refused after you swap the file, but it still answers from the old rows.
2. Keep the broken file: `mv app.db app.db.broken`.
3. Copy the backup in its place: `cp backups/app.db app.db`, then `chmod` and `chgrp` it as the old one was.
4. Start the program. `db app.db "SELECT count(*) FROM ..."` shows before that whether the file opens.

## How large

The whole database is in memory, and every commit writes the whole file. It suits an app's own data up to about 100,000 rows with a few writes a second, or 10,000 with tens of them. Measured on a Linux server, with `u (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT, score INTEGER)`:

| Rows | File | Memory | `open` | A row by `id` or `email` | A commit |
|---|---|---|---|---|---|
| 1,000 | 0.1 MB | 1 MB | 0.5 ms | 2 µs | 10 ms |
| 10,000 | 0.7 MB | 4 MB | 5 ms | 3 µs | 10 ms |
| 100,000 | 7 MB | 31 MB, 60 MB while committing | 55 ms | 5 µs | 70 ms |

A commit is mostly the disk (`fsync`), so yours differs. Put many changes between `BEGIN` and `COMMIT`: they are one commit.

A statement finds a row without reading the others when its `WHERE` asks a `PRIMARY KEY` or `UNIQUE` column for one value (`id = ?`), alone or as the first of conditions joined by `AND` (for a `UNIQUE` column that may be `NULL`: alone). Every other `WHERE` reads all rows, about 40 ns each.

## Where it differs from SQLite

For the SQL that both read, on tables that SQLite calls `STRICT`, the answers are meant to be the same; a random comparison of a few hundred thousand statements found these differences and no other, and each is wanted:

| | `db` | SQLite |
|---|---|---|
| Types in an expression (`1 = '1'`, `'a' \|\| 1`, `WHERE name`) | an error: nothing is converted | converts or compares anyway |
| Division by zero, integer overflow | an error | `NULL`, or a floating-point number |
| `avg` | an INTEGER, truncated toward zero | a floating-point number |
| `UPDATE` of a key or a `UNIQUE` column (`SET id = id + 1`) | refused only if two rows have one value when the statement is done, as the SQL standard says | asks row by row, and can refuse what ends well |
| `NULL` for an `INTEGER PRIMARY KEY` | an error: leave the column out to get an id | gives an id |
| A name given with `AS`, used in `GROUP BY`, `HAVING`, `WHERE` or inside an expression of `ORDER BY` | not known there: write the expression | stands for the expression |
| A column outside `GROUP BY` and outside an aggregate | an error | takes it from some row of the group |
| A constant in `GROUP BY` | an error | a column of the SELECT list, by its place |
| `LIMIT -1`; one column set or named twice in `UPDATE` or `INSERT` | an error | no limit; the statement runs |
| `ALTER TABLE ... ADD COLUMN ... UNIQUE` | works | refused |

On both, rows that `ORDER BY` does not tell apart come in no promised order, and theirs may differ: before a `LIMIT`, order by something that does, such as the key.

The sum finds damage, not tampering: whoever can write the file can write a good sum, so every table is checked against its own columns as it is read.

Run its tests with `stack/test.sh db`.
