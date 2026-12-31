# orm

Typed queries for Rattle. You describe a table as a struct, and then read and write its rows with typed queries instead of SQL strings. It works with the embedded [`db`](../db/README.md) and with [`postgres`](../postgres/README.md), and you can [add another database](#add-a-database) from your own crate. If you have used [Diesel](https://diesel.rs/) in Rust, the queries will look familiar. Csaba Apagyi wrote the crate.

## A first table

A table in the file `app.db`, without SQL. With `cargo rattle` installed, take the source of `orm`, make a program beside it, and add the crates from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/orm
cargo rattle add --path ../rattle/stack/db
rm src/main.rt
```

Save this as `src/main.rs` (a `.rt` file does not take the macro):

```rust
use orm::{Find, QueryDsl};

orm::table! {
    #[derive(Debug)]
    pub struct Note in notes {
        key id: i64,
        body: String,
    }
}

fn main() {
    let Ok(mut db) = db::store::Database::open(std::path::Path::new("app.db")) else { return println!("cannot open app.db") };
    let _ = orm::create_table(notes::table).execute(&mut db); // an error when the table is there already
    let tea = Note { id: 0, body: "buy tea".into() };
    let Ok(id) = orm::insert_into(notes::table).values_without_key(&tea).execute(&mut db) else { return println!("not stored") };
    let found: Result<Option<Note>, _> = notes::table.find(id).first(&mut db);
    match found {
        Ok(Some(note)) => println!("{} {}", note.id, note.body),
        _ => println!("not found"),
    }
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
1 buy tea
```

A second run prints `2 buy tea`.

## More

```rust
use orm::{Condition, Count, Find, QueryDsl};

orm::table! {
    #[derive(Clone, Debug, PartialEq)]
    pub struct Note in notes {
        key id: i64,
        owner_id: i64,
        body: String,
        folder: Option<String>,
    }
}

let mut db = db::store::Database::open(Path::new("app.db"))?;       // or a postgres::Connection
orm::create_table(notes::table).execute(&mut db)?;

let tea = Note { id: 1, owner_id: 7, body: "buy tea".into(), folder: None };
orm::insert_into(notes::table).values(&tea).execute(&mut db)?;
// `db` gives a new row the next id: the `id` of the struct is not used.
let coffee = Note { id: 0, owner_id: 7, body: "buy coffee".into(), folder: None };
let id = orm::insert_into(notes::table).values_without_key(&coffee).execute(&mut db)?; // 2

let one: Option<Note> = notes::table.find(1).first(&mut db)?;
let mine: Vec<Note> = notes::table
    .filter(notes::owner_id.eq(7).and(notes::body.ne("")))
    .order(notes::id.desc())
    .limit(20)
    .load(&mut db)?;

// A page of them, and how many there are. `limit` and `offset` take a `u32`; an offset needs a limit.
let second: Vec<Note> = notes::table.filter(notes::owner_id.eq(7)).order(notes::id.desc()).limit(20).offset(20).load(&mut db)?;
let total: u64 = notes::table.filter(notes::owner_id.eq(7)).count(&mut db)?;   // needs `use orm::Count;`

orm::update(notes::table.find(1)).set((notes::body.eq("coffee"), notes::folder.set_null())).execute(&mut db)?;
orm::delete(notes::table.find(1)).execute(&mut db)?;
```

The compiler catches common mistakes: comparing a column with a value of the wrong type, using a column of another table, or calling `update` or `delete` without a filter. Values are sent apart from the SQL. The code that writes the SQL is proved; [what that says, and what it does not](#what-is-proved-and-what-is-not).

| Part | What it does |
|---|---|
| `table!` | Declares a table. It makes the struct for a row, and a module with the table and its columns (`notes::table`, `notes::body`). The key comes first. A column is an `i64`, a `bool` or a `String`, or an `Option` of one if it can be NULL |
| `query` | The queries. On a table: `find`, `filter`, `order`, `limit`, `offset`, `load`, `first`, `count` (which needs `use orm::Count;`) and [`sum`, `min` and `max`](#sums-and-extremes). To make changes: `create_table`, `insert_into`, `update`, `delete`, and `update_all` and `delete_all` for a whole table |
| `transaction` | Runs a closure in a transaction. If the closure returns an error or panics, everything it did is rolled back. Transactions can't be nested |
| `Backend` | The trait that connects `orm` to a database. `db` and `postgres` have it already |
| `Error` | `Refused` if the query can't be written as SQL, `Row` if a row doesn't fit its struct, and `Database` for an error from the database. That one is passed on unchanged, so `error.downcast_ref::<postgres::Error>()` (or `::<db::Error>()`) gives you the original |
| `statement` | The layer below the queries: a statement as plain data, and `write`, which turns it into SQL |

## Databases

The same queries work on both databases, with a few differences:

| | `db` | PostgreSQL |
|---|---|---|
| Types for `i64`, `bool` and `String` | `INTEGER`, `INTEGER` (0 or 1), `TEXT` | `BIGINT`, `BOOLEAN`, `TEXT` |
| Sorting and comparing text | By bytes | By the database's collation, so the order can differ |
| When a statement in a transaction fails | You can carry on and still commit the rest | The whole transaction is lost, and `transaction` returns an error |
| A NUL byte in a `String` | Kept | Refused: `Error::Database` (SQLSTATE 22021) |
| A column named `tableoid`, `ctid`, `xmin`, `xmax`, `cmin` or `cmax` | Taken | `create_table` is an error: every PostgreSQL table has a column of this name |

A connection that a [`postgres::Pool`](../postgres/README.md#a-pool-of-connections) lends is passed as `&mut *conn`.

NULL sorts first on both, or last with `desc()`. The tests run random queries on both and compare the answers (below).

## Two tables

```rust
let on = || notes::owner_id.eq_column(users::id);
let pairs: Vec<(Note, User)> = notes::table.inner_join(users::table, on()).filter(notes::pinned.eq(true)).load(&mut db)?;
let all: Vec<(Note, Option<User>)> = notes::table.left_join(users::table, on()).order(notes::id.asc()).load(&mut db)?;
```

`eq_column` takes two columns of the same type, one of each table. `inner_join` gives the pairs that agree. `left_join` gives those and each row of the first table that agrees with none, with `None` beside it. A column that is NULL agrees with nothing.

`filter`, `order`, `limit` and `offset` are those of a query, and the condition and the order are on columns of the first table. To ask about the second one, join the other way round. Two tables, not more; a table can't be joined with itself (`Error::Refused`); no `count` or `sum` over a join.

## Several rows at once

```rust
let added: u64 = orm::insert_into(notes::table).values_all(&[first, second]).execute(&mut db)?;
```

It is one statement: the database keeps every row or, on an error such as a key that is taken, none. No rows send nothing. One statement takes only so many rows:

| | Rows of a table with 5 columns |
|---|---|
| `db`, which reads 100,000 tokens of a statement | 8,331 |
| PostgreSQL, whose client takes 32,767 values | 6,553 |

More are `Error::TooMany`, which says the most, and nothing is sent. Insert those in parts inside a `transaction`. There is no `values_without_key` for several rows: `db` gives back the id of one row only. Loop over it in a transaction.

## Sums and extremes

With `use orm::Aggregates;`, a table and the rows that a filter picks give one value of a column:

```rust
let total: Option<i64> = sales::table.filter(sales::buyer.eq(7)).sum(sales::cents, &mut db)?;
let first: Option<String> = notes::table.min(notes::body, &mut db)?;
```

| Method | Column | Over no rows, or only NULLs |
|---|---|---|
| `sum` | `i64` or `Option<i64>` | `None` |
| `min`, `max` | `i64` or `String`, or an `Option` of one | `None` |

A sum that does not fit in an `i64` is an error on both databases, `Error::Database` on `db` and `Error::Row` on PostgreSQL (which adds up `bigint`s as `numeric`). Text is compared by bytes on `db` and by the collation on PostgreSQL, so `min` and `max` of text can differ. There is no average: SQL databases round it differently.

## New ids

`values` puts in the key that the struct has. `values_without_key` leaves it out, and the database chooses:

| | `db` | PostgreSQL |
|---|---|---|
| Who counts | The largest id in the table plus one | A sequence: `create_table` makes an integer key `GENERATED BY DEFAULT AS IDENTITY` |
| Ids of deleted rows | Those of the last rows are used again | Never used again; a failed or rolled back insert leaves a gap |
| Rows that you put in with a key of your own | The next id is above them | The sequence does not move, so it can give an id that is taken (a unique violation) |

On PostgreSQL, either leave the keys of a table to the database or choose them all yourself. After an import with keys, move the sequence once: `SELECT setval(pg_get_serial_sequence('notes', 'id'), max(id) + 1, false) FROM notes`.

A table that an earlier version of `orm` made has no sequence, and `create_table` does not change it. The insert is then an error that says what to run, once; in a [`migrate`](../migrate/README.md) step:

```sql
ALTER TABLE notes ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY;
SELECT setval(pg_get_serial_sequence('notes', 'id'), coalesce(max(id), 0) + 1, false) FROM notes;
```

If you write the table yourself, give its key `BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` (or `BIGSERIAL`) on PostgreSQL, and `INTEGER PRIMARY KEY` on `db`.

## Add a database

Implement `Backend` for your database's connection. You can do this in your own crate, without changing `orm`:

```rust
use orm::statement::{Dialect, Names, Places, Type, Value};
use orm::{Answer, Backend, Error};

impl Backend for Spanner {
    fn dialect(&self) -> Dialect {
        Dialect {
            names: Names::Backticks,
            places: Places::At,
            needs_where: true,
            bool_type: "BOOL",
            int_type: "INT64",
            text_type: "STRING(MAX)",
            ..Dialect::STANDARD
        }
    }

    fn run(&mut self, sql: &str, values: &[&Value], columns: &[Type]) -> Result<Answer, Error> {
        // Send `sql` with `values` beside it, and give the rows back.
        todo!()
    }
}
```

Most databases need only these two methods. `Dialect` describes how the database writes SQL: how it quotes names, what its placeholders look like, what its types are called, whether NULL needs an explicit place in the sort order, and whether changing a whole table needs a `WHERE`.

If that isn't enough, you can override more:

- **`most_rows`**, if one statement of your database takes another number of values than 32,767.
- **`insert_new`**, for `values_without_key`: it runs an insert that leaves out the key and gives the id. Without it such an insert is an error.
- **`ask`**, when one kind of statement needs different SQL. BigQuery, for example, wants `PRIMARY KEY NOT ENFORCED` in `CREATE TABLE`. Handle that statement yourself and pass the others to `write_and_run`. The proof doesn't cover SQL you write there.
- **`begin`, `commit` and `rollback`**, when transactions work differently. Their doc comments say what each one must guarantee.

`orm` will get more types and statements over time. To keep your adapter compiling when it does, start your dialect from `Dialect::STANDARD`, and end each `match` on a `Type`, `Value` or `Statement` with a `_` arm that returns an error.

There are no adapters for other databases yet.

## What is proved, and what is not

**With Bazel only.** `cargo rattle prove` of a program that uses `orm` does not check any contract below: the program builds `src/statement.rs`, which has none, and the specs here are about the crate `sql`, which only Bazel builds. It proves of this package's code only that it has no undefined behavior, and says so beside `Proved`. In this folder itself `cargo rattle prove` refuses, since it checks all of your own package or says no: the specs here are about `sql`, which `Rattle.json` does not list.

The contract of `write` in [`src/sql.rt`](src/sql.rt) is the theorem. For every statement and every dialect:

| Proved | What it says |
|---|---|
| The values do not shape the text (`shape`) | The text of the SQL is a function of the statement's shape alone: the table, the columns, the comparisons, how the conditions nest, the order, and whether there is a limit and an offset. Two statements that differ only in their values give the same text. This needs no grammar |
| The values go beside it (`values`) | They are the statement's own values, each once, in the order of the request |
| The text reads back (`asks`) | [`specs/Grammar.antt`](specs/Grammar.antt), our own strict account of how SQL is read, reads the text as the table, columns, conditions and order that were given, and each placeholder stands for its own value |
| One text asks one thing | Two statements that give the same text have the same shape ([`unambiguous`](proofs/Theorem.antt)) |
| What is refused (`none`) | `write` gives nothing exactly when `can_ask` says no: a name that isn't allowed, an empty list of columns, a column set twice, a filter nested more than 30 levels deep, an offset without a limit, or a column type in the dialect that isn't a plain type name |
| Rows | Turning a row's fields into values and back gives the same fields |
| No panic | `write` never panics |

A name is small letters, digits and `_`, at most 63 bytes, not first a digit, no reserved word, and it does not begin `pg_` or `sqlite_`. PostgreSQL keeps names that begin with `pg_` for its own tables and views.

What is **not** proved:

| Not proved | What holds it instead |
|---|---|
| What a real database does with the text. The grammar is ours, and no database is modelled | Tests give 20,000 random statements to the parser of `db`, and run random typed queries on `db` and on a PostgreSQL server against a few lines of Rust that say what they ask (NULL, `and`, `or`, `not`, order, limit, offset, update, delete) |
| The adapters for `db` and `postgres`, with the two things that the PostgreSQL one adds to the SQL: `GENERATED BY DEFAULT AS IDENTITY` in a new table and `RETURNING` on an insert without its key | Tests, and planted bugs in `stack/controls.py` |
| The typed queries and `table!`: that `.filter(..).order(..)` builds the statement you mean | Tests, and the compiler's type checks |
| That `write` ends | Nothing |
| That a dialect is right about its database. `Names::Plain` on a database with more reserved words than these reads some names otherwise | Nothing |
| The databases and the compilers | Nothing |

rustc can't read contracts, so [`src/statement.rs`](src/statement.rs) holds the same code without them, as in [`http`](../http/README.md). A test fails if the two differ, so change both together. To check the proof, with a compiler in `rattle/build/rattle`:

```sh
cd stack/orm && bazel build //:sql
```

[`proof_controls.py`](proof_controls.py) plants bugs in the SQL writer and makes sure that the proof rejects each one. No CI job runs the proof or these bugs yet.

## Limits

- A query reads one table. A join is of two tables on one column each. There are no groups yet.
- A filter can chain about 30 conditions with `.and(..)`, because each one adds a level of nesting. One `set` takes up to eight changes.
- `values_without_key` leaves the key of a new row to the database, for a table whose key is an `i64`, and `execute` gives it back. See [New ids](#new-ids).
- A column can't be named after a Rust keyword, such as `type`, because it is also a field of the struct.
- On PostgreSQL a column can't be named like one of its system columns (`ctid`, `xmin`, `xmax`, `cmin`, `cmax`, `tableoid`): `CREATE TABLE` refuses it.
- `#[cfg(..)]` doesn't work inside `table!`. To leave out a whole table, put it in a module that has the `#[cfg(..)]`.
- `create_table` does nothing if the table exists, even if its columns are different. To change a table, use [`migrate`](../migrate/README.md).

## Tests

`stack/test.sh orm`. The same suite, `src/tests/suite.rs`, runs on both databases, and `src/tests/model.rs` compares random queries with what they are meant to answer. The PostgreSQL part needs a server: set `ORM_POSTGRES=host:port:user:password:database` to a scratch database (the tests create and drop the schemas `orm_suite`, `orm_unfinished`, `orm_dies`, `orm_only_db` and `orm_model` there). Without it those tests do nothing. CI sets no server, so there `src/tests/server.rs` plays one, giving the answers a real server would, and some wrong ones.
