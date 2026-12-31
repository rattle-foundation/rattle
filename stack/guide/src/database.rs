//! The store on PostgreSQL. Every value goes beside the SQL as a `$1`
//! parameter, never into it. Connections come from a pool with a limit, the
//! tables from numbered migrations.

use crate::store::{Store, StoreError};
use crate::MAX_NOTES;
use postgres::migrate::{migrate, Migration};
use postgres::{Config, Connection, Options, Pool, PoolOptions, PooledConnection};
use std::sync::Arc;
use std::time::Duration;

/// The tables. A change to them is a new entry with the next number, never an
/// edit of one that has run: `migrate` refuses that. `IF NOT EXISTS` takes
/// over the tables of a version of this app from before the migrations.
const MIGRATIONS: [Migration; 2] = [
    Migration { version: 1, name: "users", sql: "CREATE TABLE IF NOT EXISTS users (name text PRIMARY KEY, hash text NOT NULL)" },
    Migration { version: 2, name: "notes", sql: "CREATE TABLE IF NOT EXISTS notes (id bigserial PRIMARY KEY, text text NOT NULL)" },
];

/// The longest a request waits for a connection, a new one included.
const CHECKOUT: Duration = Duration::from_secs(5);

/// A connection that nobody has used for this long is closed, not reused. A
/// hosted database that scales to zero ends idle sessions, and a statement is
/// better not the first thing to find out.
const IDLE: Duration = Duration::from_secs(30);

pub struct Database {
    pool: Pool,
}

fn failed(error: postgres::Error) -> StoreError {
    StoreError(error.to_string())
}

impl Database {
    /// Connects, with at most `connections` at once, and runs the migrations
    /// that have not run. Fails when the database cannot be reached, so a
    /// wrong password stops the program at the start and not at the first
    /// request.
    pub fn connect(config: Config, connections: usize) -> Result<Database, StoreError> {
        let limits = PoolOptions { max_size: connections, checkout_timeout: CHECKOUT, max_idle_age: Some(IDLE), ..PoolOptions::default() };
        let database = Database { pool: Pool::new(&config, &Options::default(), &limits).map_err(failed)? };
        // A connection of its own for this, which may take longer than `CHECKOUT`: another copy of the app
        // can hold the lock of the migrations.
        let mut connection = Connection::connect(&config, &Options::default()).map_err(failed)?;
        migrate(&mut connection, &MIGRATIONS).map_err(failed)?;
        Ok(database)
    }

    fn connection(&self) -> Result<PooledConnection, StoreError> {
        self.pool.get().map_err(|why| StoreError(why.to_string()))
    }
}

impl Store for Database {
    fn ping(&self) -> Result<(), StoreError> {
        self.connection()?.query("SELECT 1", &[]).map_err(failed)?;
        Ok(())
    }

    fn notes(&self) -> Result<Vec<String>, StoreError> {
        let keep = MAX_NOTES as i32;
        let rows = self
            .connection()?
            .query("SELECT text FROM notes ORDER BY id DESC LIMIT $1::int", &[&keep])
            .map_err(failed)?;
        let mut notes = Vec::new();
        for row in &rows {
            notes.push(row.get_text(0).map_err(failed)?.unwrap_or_default().to_string());
        }
        notes.reverse();
        Ok(notes)
    }

    fn add_note(&self, text: &str) -> Result<(), StoreError> {
        let keep = MAX_NOTES as i32;
        let mut connection = self.connection()?;
        let mut transaction = connection.transaction().map_err(failed)?;
        transaction.execute("INSERT INTO notes (text) VALUES ($1)", &[&text]).map_err(failed)?;
        let sql = "DELETE FROM notes WHERE id NOT IN (SELECT id FROM notes ORDER BY id DESC LIMIT $1::int)";
        transaction.execute(sql, &[&keep]).map_err(failed)?;
        transaction.commit().map_err(failed)
    }

    fn add_user(&self, name: &str, hash: &str) -> Result<bool, StoreError> {
        let sql = "INSERT INTO users (name, hash) VALUES ($1, $2) ON CONFLICT DO NOTHING";
        Ok(self.connection()?.execute(sql, &[&name, &hash]).map_err(failed)? == 1)
    }

    fn hash_of(&self, name: &str) -> Result<Option<String>, StoreError> {
        let rows = self.connection()?.query("SELECT hash FROM users WHERE name = $1", &[&name]).map_err(failed)?;
        match rows.get(0) {
            Some(row) => Ok(row.get_text(0).map_err(failed)?.map(str::to_string)),
            None => Ok(None),
        }
    }
}

/// The settings from the variables that `psql` reads: `PGHOST`, `PGPORT`
/// (5432), `PGUSER`, `PGPASSWORD`, `PGDATABASE`, and for TLS `PGSSLMODE` and
/// `PGSSLROOTCERT`. `var` gives a variable, `read` gives the text of a file.
/// `Ok(None)` means no `PGHOST`: keep the data in memory.
///
/// TLS is `verify-full` or nothing: `PGSSLMODE=verify-full` with
/// `PGSSLROOTCERT=FILE` (PEM) checks the server's certificate against the
/// roots in that file and the name in `PGHOST`; with neither variable the
/// connection is plain, as before. Anything else is refused with a sentence
/// that says what to change, so a setting is never quietly weaker than it
/// looks. That includes a `PGSSLMODE` that is set and empty, which `psql`
/// refuses too, and `PGCHANNELBINDING=require` (the word in the connection
/// strings of some hosts): the client does no channel binding, so it says so
/// and does not connect.
pub fn config_from(
    var: &dyn Fn(&str) -> Option<String>,
    read: &dyn Fn(&str) -> Result<String, String>,
) -> Result<Option<Config>, String> {
    let (mode, root) = (var("PGSSLMODE"), var("PGSSLROOTCERT").filter(|file| !file.is_empty()));
    match var("PGCHANNELBINDING").as_deref() {
        None | Some("disable" | "prefer") => {}
        Some("require") => {
            return Err("PGCHANNELBINDING=require is not supported: this client does no channel binding (SCRAM-SHA-256-PLUS). Leave it out: PGSSLMODE=verify-full checks the server's certificate and name".into());
        }
        Some(other) => return Err(format!("PGCHANNELBINDING={other} is not one of disable, prefer, require")),
    }
    let Some(host) = var("PGHOST") else {
        // Any of these says that a database was meant: in memory, the data would be lost without a word.
        for name in ["PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE", "PGSSLMODE", "PGSSLROOTCERT"] {
            if var(name).is_some_and(|value| !value.is_empty()) {
                return Err(format!("{name} is set, but PGHOST is not, so there is no database to connect to"));
            }
        }
        return Ok(None);
    };
    let port = var("PGPORT").map_or(Ok(5432), |port| port.parse()).map_err(|_| "PGPORT is not a port")?;
    let user = var("PGUSER").ok_or("PGHOST is set, so PGUSER has to be")?;
    let mut config = Config::new(&host, port, &user);
    if let Some(password) = var("PGPASSWORD") {
        config = config.password(&password);
    }
    if let Some(database) = var("PGDATABASE") {
        config = config.database(&database);
    }
    match (mode.as_deref(), root) {
        (None, None) => Ok(Some(config)),
        (Some("verify-full"), Some(path)) => {
            if path == "system" {
                return Err("PGSSLROOTCERT=system is not supported: name the file with the root certificate".into());
            }
            let text = read(&path).map_err(|why| format!("PGSSLROOTCERT: cannot read {path}: {why}"))?;
            let roots = postgres::roots::from_pem(&text).map_err(|why| format!("PGSSLROOTCERT: {path}: {why}"))?;
            Ok(Some(config.tls(Arc::new(roots))))
        }
        (Some("verify-full"), None) => Err("PGSSLMODE=verify-full needs PGSSLROOTCERT, the file with the root certificate (PEM): the app has no roots of its own".into()),
        (Some(other), _) => Err(format!("PGSSLMODE={other} is not supported: use verify-full, or leave PGSSLMODE out to connect without TLS")),
        (None, Some(_)) => Err("PGSSLROOTCERT is set, but PGSSLMODE is not: set PGSSLMODE=verify-full to use it".into()),
    }
}
