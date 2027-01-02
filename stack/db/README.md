# db

An embedded SQL database in one file, written in Rattle with no C library. The whole database is held in memory and each commit writes the whole file, so it fits an app's own data, not a data warehouse. One process at a time opens a file.

```rust
use db::store::Database;
use db::value::Value;

let mut db = Database::open(Path::new("shop.db"))?;
db.execute("CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT NOT NULL)", &[])?;
db.execute("INSERT INTO item VALUES (?, ?)", &[Value::Int(1), Value::Text("tea".into())])?;
let found = db.execute("SELECT name FROM item WHERE id = ?", &[Value::Int(1)])?;
```

| Part | What it does |
|---|---|
| `value` | `Value` (`Null`, `Int(i64)`, `Text`) and the two column types; strict, nothing is converted |
| `parse` | SQL text to one `Statement`: CREATE TABLE, DROP TABLE, ALTER TABLE ADD COLUMN, INSERT, SELECT (`[INNER] JOIN ... ON`, table aliases and `t.col`, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT, OFFSET, `count(*)`, `count(expr)` and the aggregates `sum`, `avg`, `min`, `max` in the SELECT list, HAVING and ORDER BY), UPDATE, DELETE, BEGIN, COMMIT, ROLLBACK. Anything else, and anything after the statement, is an error. Depth and size are bounded. `group` and `having` are reserved; the aggregate names are read as functions only when `(` follows |
| `order` | What `ORDER BY` names: a name alone is first a column of the answer (`SELECT 0 - n AS n ... ORDER BY n` sorts what is shown), then one of the table; a number alone is the column of the answer at that place, from 1. A name that two different columns of the answer have is an error, as in PostgreSQL. Inside an expression both are what they are elsewhere |
| `engine` | Runs a statement on the tables in memory, all or nothing. NULL is unknown and aggregates skip it, giving NULL over an empty group; overflow and division by zero are errors |
| `join` | `[INNER] JOIN ... ON` and qualified names, in SELECT only (`UPDATE` and `DELETE` take plain names). A plain name that two tables have is an error, even when no row is read, except a name of the answer in `ORDER BY`. `LEFT`, `RIGHT`, `FULL`, `CROSS` and `NATURAL` joins are refused. One equality between two columns of the same type is looked up by value; any other `ON` is checked pair by pair, so for a large key join put the other conditions in `WHERE`, which gives the same rows. A SELECT joins 64 tables at most, into rows of 10,000 columns and 1,000,000 rows, reads 30,000,000 values at most doing it, and builds rows that hold 256 MiB of text at most. `inner`, `join` and `on` are reserved words |
| `aggregate` | The aggregates `sum`, `avg`, `min` and `max` over a group's values (added in `i128`, so row order does not matter), `count(*)` over its rows, `count(expr)` over the rows where it is not NULL, and which columns a grouped query may name |
| `file` | The file's bytes: a header, the tables and an FNV-1a sum. A file cut short, damaged or crafted is refused whole |
| `store` | `Database`: opens a file, runs statements with `?` parameters (exactly as many as the statement has), commits by writing a new file, flushing it and renaming it over the old one |
| `db FILE SQL` | A command that runs one statement and prints the rows, split by tabs (`print`). A reader that has gone, as in `db FILE SQL \| head -1`, is no error |

What it keeps, each tested in `src/tests.rs`, `src/aggregate_tests.rs`, `src/analysis_tests.rs`, `src/having_tests.rs`, `src/order_tests.rs`, `src/expr_tests.rs` and `src/review_tests.rs`:

- values from the program go in only as `?` parameters and are data however they read;
- `ALTER TABLE t ADD COLUMN name type` appends a column with `NULL` in existing rows; `PRIMARY KEY` is refused, `NOT NULL` is refused unless the table is empty, and a duplicate column name is refused;
- a value that does not fit its column, a NULL in a NOT NULL column and a repeated primary key are refused;
- a column that the table does not have is an error whatever rows the table holds, in SELECT, UPDATE and DELETE, and so is one that INSERT or SET names twice;
- `sum`, `avg`, `min` and `max` skip NULLs and give NULL over an empty group; `sum` and `avg` need INTEGER — a TEXT column, a text literal, a `||` concatenation, a negation of one or arithmetic with a known text operand is refused before any row is read — add up in `i128` so the row order does not matter, and report an overflow only when the final result does not fit i64; `avg` gives an INTEGER too, truncated toward zero (the mean of 1 and 2 is 1); `count(expr)` counts the rows where it is not NULL; `group` and `having` are reserved words while the aggregate names stay usable as names; GROUP BY splits the rows into groups, HAVING keeps the groups whose condition is true, a column named outside an aggregate must be a grouping column unless the whole expression is one of the GROUP BY expressions, and every column a SELECT names must exist in the table;
- a failed statement changes nothing, and ROLLBACK forgets every change since BEGIN;
- what committed is in the file when `execute` returns; a commit that fails before its rename leaves the old file. If the folder can't be flushed, the commit is an error that says that the change may not be durable: the new file is in place, and after a power cut it is that one or the old one, whole. Either way the transaction stays open to try again. After such an error the handle remembers that the file may hold other tables than it does, and until a write has gone through whole, every COMMIT, every statement outside BEGIN that changes something and every ROLLBACK writes its tables, even when nothing changed in memory; if that write fails too, it is an error, and a failed ROLLBACK still ends the transaction. SELECT shows what the handle holds, not the file. A handle that is dropped takes this memory with it: the change stays in the file, and whoever opens it next sees it, durable or not. Windows can't flush a folder, so there `Ok` doesn't cover a power cut.

On Unix a new database file is for its owner alone (mode 0600), and a commit keeps the permissions and the group the file has, so `chmod` and `chgrp` once are enough to share it or to close it. Whoever commits becomes the owner of the new file, except root, which keeps the old one: run programs that write as the database's user, or give the group read and write. A commit fails where the group may read the file and the new one can't be given to it. A path that is a link stands for the file behind it: commits write that file and leave the link.

The sum finds damage, not tampering: whoever can write the file can write a good sum, so every table is checked against its own columns as it is read.

Run its tests with `stack/test.sh db`.
