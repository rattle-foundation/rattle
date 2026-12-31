# Build an app with the stack

This guide takes you from an empty folder to a small web app that runs: a page, a JSON API, a form, a login with a session, and data in PostgreSQL. It needs about an hour, most of it reading. Everything is plain Rust with the standard library only, built by `rustc` (part 7 builds it with the Rattle compiler). There is no Cargo, no crates.io and no other dependency.

You need:

- A Unix system (Linux or macOS): the commands of this guide are for its shell. On Windows, build and test the stack with `stack\test.ps1` (see the [stack README](README.md)); this guide has not been tried in WSL 2.
- `rustc` 1.95 or newer (Debian 13's is older: take it from [rustup](https://rustup.rs)), `git`, `curl` and Python 3. Check with `rustc --version`.
- For part 4 only, Docker, or an account with a hosted PostgreSQL 14 or newer (part 4 shows both).
- For part 7 and the container of part 9 only, Linux on x86-64 and the folder of the Rattle compiler: an unpacked Linux package of a [release](https://github.com/rattle-foundation/rattle/releases).

A word on words. A **crate** is one unit of Rust code that compiles on its own. An **rlib** is a compiled crate that other crates link to. **The stack** is the crates in this folder. Each one has a README with the details; the last part of this guide lists them.

## 1. Build the stack, and a first page

Clone the repository, and build the crates that the app uses. The script builds them in order with `rustc` alone, runs their tests, and leaves the rlibs in `STACK_OUT`:

```sh
git clone https://github.com/rattle-foundation/rattle
cd rattle
export REPO="$PWD" STACK_OUT="$PWD/out"
STACK_RUSTFLAGS="-C opt-level=3" stack/test.sh guide
```

This guide matches the code beside it. To build a release instead, check out its tag and read the guide of that tag. `-C opt-level=3` turns the optimizer on. The app hashes passwords with 600,000 rounds of PBKDF2, which is slow without it: about five seconds for one login, instead of under one.

```text
== guide

running 34 tests
..................................
test result: ok. 34 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.08s

== guide/examples/accounts

running 6 tests
......
test result: ok. 6 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.41s
```

Now make an empty folder anywhere, and write the smallest app in it. `Router` maps a method and a path to a **handler**, a function from a request to a response. `serve` takes a socket and the router, and answers requests until the program ends.

```sh
mkdir ~/myapp && cd ~/myapp
```

Write this as `hello.rs` in that folder:

<!-- file: stack/guide/examples/hello.rs -->
```rust
// The smallest app: one route and one answer. `stack/GUIDE.md` builds it first.
use http::response::Response;
use http::router::Router;
use server::{serve, Call, Handler};
use std::net::TcpListener;

fn main() -> std::io::Result<()> {
    let router = Router::new().route("GET", "/", Box::new(|_: &Call| Response::text(200, "hello\n")) as Handler);
    let listener = TcpListener::bind("127.0.0.1:8080")?;
    eprintln!("hello: listening on http://127.0.0.1:8080");
    serve(listener, router)
}
```

Compile it against the rlibs. `--extern NAME=FILE` says which compiled crate a `use` means:

```sh
rustc --edition 2024 -L "$STACK_OUT" \
  --extern http="$STACK_OUT/libhttp.rlib" --extern server="$STACK_OUT/libserver.rlib" hello.rs
./hello
```

In a second terminal:

```text
$ curl -i 127.0.0.1:8080/
HTTP/1.1 200 OK
Content-Type: text/plain; charset=utf-8
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 6

hello
$ curl -i 127.0.0.1:8080/nothing
HTTP/1.1 404 Not Found
Content-Type: text/plain; charset=utf-8
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 9

not found
```

That is a web server. The router answered `404` for a path it does not know and would answer `405` for a known path with another method, and the server refuses a request that is too big, too slow or malformed before your handler sees it. The [`server`](server/README.md) README lists each case. Stop `hello` with Ctrl-C.

## 2. The app

The app is the crate [`guide`](guide/README.md), in `stack/guide`. It is the [`notes`](notes/README.md) example grown up: notes that anyone can read and only a signed-in person can add.

| Route | What it does |
|---|---|
| `GET /` | The page: every note, and a form to add one when you are signed in |
| `GET /login` | The sign-in form and the sign-up form |
| `POST /signup` | Takes `name` and `password` from a form, makes the account, signs you in |
| `POST /login` | Takes `name` and `password`, signs you in |
| `POST /logout` | Signs you out |
| `POST /notes` | The page's form: adds a note, then goes back to `/` |
| `GET /api/notes` | `{"notes": [...]}` |
| `POST /api/notes` | Takes `{"text": "..."}` and adds a note. `401` without a session |
| `GET /health`, `GET /livez` | The program runs |
| `GET /readyz` | It can serve: the database answers, and no stop has begun |

Which stack crate does what:

| Part of the app | Crate |
|---|---|
| The socket, and calling a handler for each request | [`server`](server/README.md) |
| Routes, requests and responses | [`http`](http/README.md) |
| The HTML pages | [`ui`](ui/README.md) |
| The JSON of the API | [`json`](json/README.md) |
| A signed cookie that holds who you are | [`session`](session/README.md) |
| Password hashes | [`auth`](auth/README.md) |
| The database | [`postgres`](postgres/README.md) |
| Random bytes | [`crypto`](crypto/README.md) |
| One JSON log line for each request | [`log`](log/README.md) |
| Metrics, ready and alive | [`metrics`](metrics/README.md) |
| The limit on login tries | [`middleware`](middleware/README.md) |

## 3. Run it

You built the program in part 1: it is `$STACK_OUT/guide`. Start it. With no database set, it keeps its data in memory. `GUIDE_PLAIN_HTTP=1` is for a try on your own machine, and the reason is in part 5.

```text
$ GUIDE_PLAIN_HTTP=1 "$STACK_OUT/guide" 127.0.0.1:8080
{"time":"...","level":"warn","msg":"store: memory (no PGHOST), so the data is gone when the program ends"}
{"time":"...","level":"info","msg":"listening","address":"127.0.0.1:8080"}
```

Open <http://127.0.0.1:8080/> in a browser: you see the notes (none yet) and a link to sign in. Create an account there, add a note, sign out. Or do the same with `curl`, to see what goes over the wire. Reading is open:

```text
$ curl -i 127.0.0.1:8080/api/notes
HTTP/1.1 200 OK
Content-Type: application/json
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 12

{"notes":[]}
```

Writing needs a session:

```text
$ curl -i -d '{"text": "hello"}' 127.0.0.1:8080/api/notes
HTTP/1.1 401 Unauthorized
Content-Type: text/plain; charset=utf-8
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 13

sign in first
```

Sign up. A browser sends a form as `name=ann&password=correct+horse`; `--data-urlencode` does the same for you. The answer is a `303`, which sends the browser to `/`, and a `Set-Cookie` with your session. `-c cookies.txt` keeps the cookie in a file, and `-b cookies.txt` sends it back later, as a browser does:

```text
$ curl -i -c cookies.txt --data-urlencode name=ann --data-urlencode 'password=correct horse' 127.0.0.1:8080/signup
HTTP/1.1 303 See Other
Location: /
Set-Cookie: sid=AAAAAGsoYwVhbm4.2N4CLSJgGYYgk56Q3Y-DKbc0hKgUz9TcIcIbaqqwkIo; Max-Age=3600; Path=/; HttpOnly; SameSite=Lax
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 0

```

Now the same two writes, one through the API and one through the form, each with the cookie:

```text
$ curl -b cookies.txt -d '{"text": "hello from the API"}' 127.0.0.1:8080/api/notes
{"count":1}
$ curl -i -b cookies.txt --data-urlencode 'text=hello from the form' 127.0.0.1:8080/notes
HTTP/1.1 303 See Other
Location: /
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 0

$ curl 127.0.0.1:8080/api/notes
{"notes":["hello from the API","hello from the form"]}
```

The page is rendered on the server. With the cookie, it shows who you are and the form:

```text
$ curl -b cookies.txt 127.0.0.1:8080/
<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Notes</title></head><body><h1>Notes</h1><p>Signed in as ann.</p><form method="post" action="/logout"><button type="submit">Sign out</button></form><form method="post" action="/notes"><p><label for="text">New note</label><input id="text" name="text" maxlength="500" required=""></p><button type="submit">Add note</button></form><ul id="notes"><li>hello from the API</li><li>hello from the form</li></ul></body></html>
```

Two things that should fail, do. A wrong password gets a `401` with the sign-in page again. A POST that a browser sends on behalf of another site gets a `403` (`Origin` is the field a browser fills in with the page that sent the request):

```text
$ curl -i --data-urlencode name=ann --data-urlencode 'password=wrong password' 127.0.0.1:8080/login
HTTP/1.1 401 Unauthorized
Content-Type: text/html; charset=utf-8
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 914

<!DOCTYPE html>... <p role="alert">wrong name or password</p> ...
$ curl -i -b cookies.txt -H 'Origin: http://evil.test' --data-urlencode text=x 127.0.0.1:8080/notes
HTTP/1.1 403 Forbidden
Content-Type: text/plain; charset=utf-8
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 18

cross-site request
```

Sign out sends a cookie that has `Max-Age=0`, which tells the browser to drop it:

```text
$ curl -i -b cookies.txt -X POST 127.0.0.1:8080/logout
HTTP/1.1 303 See Other
Location: /
Set-Cookie: sid=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax
Date: Thu, 31 Dec 2026 09:00:00 GMT
Content-Length: 0

```

Stop the app with Ctrl-C. Everything it knew is gone: the data was in memory.

## 4. Keep the data in PostgreSQL

The app keeps its data in PostgreSQL 14 or newer. Below are two ways to get a server, on your machine with Docker, and hosted without it. Read the one you want. Both give you the variables that `psql` reads, and from there on the steps are the same. A hosted database other than the one in the example works too, as long as it speaks TLS 1.3 and signs you in with SCRAM-SHA-256.

### On your machine with Docker

Start a PostgreSQL server. In Docker, this makes one that only your own machine can reach:

```sh
docker run -d --name guide-pg -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=guide \
  -e POSTGRES_HOST_AUTH_METHOD=scram-sha-256 -e POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 \
  -p 127.0.0.1:5432:5432 postgres
```

`-p 127.0.0.1:5432:5432` gives the port to your machine only. The two `scram` settings make every connection prove that it knows the password, with the method that the `postgres` crate speaks. The image's default lets connections from `127.0.0.1` in with no password at all, and the crate refuses a server that asks for a clear-text or MD5 password.

The app reads the same variables that `psql` does. When `PGHOST` is set, the data goes to PostgreSQL:

```text
$ export PGHOST=127.0.0.1 PGUSER=postgres PGPASSWORD=secret PGDATABASE=guide
$ GUIDE_PLAIN_HTTP=1 "$STACK_OUT/guide" 127.0.0.1:8080
{"time":"...","level":"info","msg":"store: PostgreSQL","pghost":"127.0.0.1","pgdatabase":"guide"}
{"time":"...","level":"info","msg":"listening","address":"127.0.0.1:8080"}
```

The app connects, signs in and runs its migrations (they make its two tables) before it listens, so a wrong password stops it at the start:

```text
$ PGPASSWORD=wrong "$STACK_OUT/guide" 127.0.0.1:8080
{"time":"...","level":"info","msg":"store: PostgreSQL",...}
guide: FATAL 28P01: password authentication failed for user "postgres"
```

The first start takes a few seconds: `docker logs guide-pg` says `ready to accept connections` when the server can be reached. This connection has no TLS: the password proof and the data cross the network readable, so keep the database on the same machine or on a private network. When you are done: `docker rm -f guide-pg`.

### Hosted, without Docker

The example is Neon. On 23 December 2026, on a new project with PostgreSQL 18.7, the app signed up, kept a note over a restart and signed in again. Make a project in its console, press Connect, and read the user, the host and the database off the connection string `postgresql://USER:PASSWORD@HOST/DATABASE?...`. Take the host without `-pooler`: the pooler (PgBouncer in transaction mode) has no `LISTEN`, and drops what a session sets. The password stays out of every command. Leave out `channel_binding=require`: the app does no channel binding and refuses `PGCHANNELBINDING=require`.

The app has no roots of its own. Download the one that Neon's certificates end in, ISRG Root X2, and check its fingerprint in the same command:

```sh
curl -fsS -o isrg-root-x2.pem https://letsencrypt.org/certs/isrg-root-x2.pem && python3 -c 'import hashlib, ssl, sys; pem = open("isrg-root-x2.pem").read(); sys.exit(0 if hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() == "69729b8e15a86efc177a57afb7171dfc64add28c2fca8cf1507e34453ccb1470" else "isrg-root-x2.pem is not ISRG Root X2")'
```

TLS is on with `PGSSLMODE=verify-full` and `PGSSLROOTCERT`. In bash or zsh, `read -rs` takes the password without showing it (paste it, press Enter):

```text
$ export PGHOST=ep-cool-darkness-123456.us-east-2.aws.neon.tech PGUSER=neondb_owner PGDATABASE=neondb
$ read -rs PGPASSWORD && export PGPASSWORD
$ export PGSSLMODE=verify-full PGSSLROOTCERT="$PWD/isrg-root-x2.pem"
$ GUIDE_PLAIN_HTTP=1 "$STACK_OUT/guide" 127.0.0.1:8080
{"time":"...","level":"info","msg":"listening","address":"127.0.0.1:8080"}
```

A root that is not the server's stops the app at the start, before the password is sent:

```text
$ PGSSLROOTCERT=other-root.pem "$STACK_OUT/guide" 127.0.0.1:8080
{"time":"...","level":"info","msg":"store: PostgreSQL",...}
guide: TLS: the certificate has no path to a trusted root (alert UnknownCa)
```

`verify-full` is the only mode the app takes: `require` and `verify-ca` are refused, since they would encrypt without knowing who is at the other end. A free database sleeps after five idle minutes, and wakes at the next connection. `stack/guide/neon-live.sh` repeats the checks against your own project. When you are done, delete the project in the console.

### Use it

Sign up and add a note as in part 3. Then stop the app, start it again, and read the list:

```text
$ curl 127.0.0.1:8080/api/notes
{"notes":["kept in PostgreSQL"]}
```

The account is kept too: signing in with the same name and password works again, and gives a new cookie. Look at the tables with `psql` (with Docker: `docker exec guide-pg psql -U postgres guide`) or in the SQL editor of your host:

```sql
select id, text from notes;
select name, left(hash, 32) as hash from users;
```

```text
 id |        text
----+--------------------
  1 | kept in PostgreSQL
(1 row)

 name |               hash
------+----------------------------------
 ann  | $pbkdf2-sha256$i=600000$sZWVTVfQ
(1 row)
```

The password is not in the table, only its hash: the text `$pbkdf2-sha256$i=600000$SALT$HASH` names the method, the number of rounds, a random salt and the result.

The stack has TLS 1.3 ([`tls`](tls/README.md), used by [`https`](https/README.md), [`client`](client/README.md) and [`postgres`](postgres/README.md)). The app uses it for the database only when you ask with the two variables, and only with the certificate checked. In code, give `Config::tls` the roots that you trust, as the [`postgres`](postgres/README.md#tls) README says.

## 5. How the app works

Six small files. Read them in this order; `config.rs` is in part 9.

### The data: `store.rs`

The routes never mention PostgreSQL. They talk to a `Store`, a **trait** (a list of functions that a type can promise to have). `Memory` is one that keeps everything in a `Vec`. The tests and your first try use it.

<!-- file: stack/guide/src/store.rs -->
```rust
//! Where the app keeps its data. The routes talk to this trait only, so
//! the same app runs on memory (tests, a first try) and on PostgreSQL.
//!
//! A store is used by many requests at once, so it looks after its own
//! sharing: `Memory` with a lock, `Database` with a pool of connections.

use crate::MAX_NOTES;
use std::sync::{Mutex, MutexGuard, PoisonError};

/// A store that failed. The text is for the log, never for the browser.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StoreError(pub String);

pub trait Store: Send + Sync {
    /// Whether the store can be used now, for `/readyz`.
    fn ping(&self) -> Result<(), StoreError>;
    /// The newest `MAX_NOTES` notes, oldest first.
    fn notes(&self) -> Result<Vec<String>, StoreError>;
    /// Adds a note. Past `MAX_NOTES`, the oldest is dropped.
    fn add_note(&self, text: &str) -> Result<(), StoreError>;
    /// Adds a user. `false` when the name is taken.
    fn add_user(&self, name: &str, hash: &str) -> Result<bool, StoreError>;
    /// The stored password hash of a user.
    fn hash_of(&self, name: &str) -> Result<Option<String>, StoreError>;
}

/// Everything in memory, gone when the program ends.
#[derive(Default)]
pub struct Memory {
    kept: Mutex<Kept>,
}

#[derive(Default)]
struct Kept {
    notes: Vec<String>,
    users: Vec<(String, String)>,
}

impl Memory {
    fn kept(&self) -> MutexGuard<'_, Kept> {
        self.kept.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

impl Store for Memory {
    fn ping(&self) -> Result<(), StoreError> {
        Ok(())
    }

    fn notes(&self) -> Result<Vec<String>, StoreError> {
        Ok(self.kept().notes.clone())
    }

    fn add_note(&self, text: &str) -> Result<(), StoreError> {
        let mut kept = self.kept();
        if kept.notes.len() == MAX_NOTES {
            kept.notes.remove(0);
        }
        kept.notes.push(text.to_string());
        Ok(())
    }

    fn add_user(&self, name: &str, hash: &str) -> Result<bool, StoreError> {
        let mut kept = self.kept();
        if kept.users.iter().any(|(taken, _)| taken == name) {
            return Ok(false);
        }
        kept.users.push((name.to_string(), hash.to_string()));
        Ok(true)
    }

    fn hash_of(&self, name: &str) -> Result<Option<String>, StoreError> {
        Ok(self.kept().users.iter().find(|(user, _)| user == name).map(|(_, hash)| hash.clone()))
    }
}
```

### Reading a form

A browser sends a form as `name=ann&text=hello+world%21`. A `+` is a space and `%21` is a byte written in hex. `http::form::parse` reads that into pairs of name and value, and `form::get` gives the first value of a name. It refuses a form with a bad `%`-escape or bytes that are not UTF-8, and one past the limits that you give it: this app takes 20 fields. The same function reads a query (`request.query`).

### The pages: `pages.rs`

A page is a tree of elements, which `ui` renders to text. Every text that you give it is escaped, so a note that says `<script>` shows as those characters and never runs. That is why the app never builds HTML from strings.

<!-- file: stack/guide/src/pages.rs -->
```rust
//! The two pages, built as `ui` element trees and rendered on the server.
//! Every text goes through `ui`, which escapes it, so a note or a name can
//! never add markup or script.

use ui::element::{Element, Node};
use ui::render::render_to_string;

/// A tag with attributes and children. The names are constants of this
/// file, so a bad one is a bug here and stops the program.
fn tag(name: &str, attrs: &[(&str, &str)], children: Vec<Element>) -> Element {
    let mut node = Node::new(name).expect("a constant tag");
    for (key, value) in attrs {
        node = node.attr(key, value).expect("a constant attribute");
    }
    Element::node(node.with_children(children).expect("constant children"))
}

fn text(tag_name: &str, words: &str) -> Element {
    tag(tag_name, &[], vec![Element::text(words)])
}

fn document(title: &str, body: Vec<Element>) -> String {
    let head = tag("head", &[], vec![tag("meta", &[("charset", "utf-8")], vec![]), text("title", title)]);
    let html = tag("html", &[("lang", "en")], vec![head, tag("body", &[], body)]);
    format!("<!DOCTYPE html>{}", render_to_string(&html))
}

/// A form that posts to `action` with one button.
fn button_form(action: &str, label: &str) -> Element {
    tag("form", &[("method", "post"), ("action", action)], vec![tag("button", &[("type", "submit")], vec![Element::text(label)])])
}

/// A labeled input; `id` ties the label to it.
fn field(id: &str, name: &str, kind: &str, label: &str, autocomplete: &str) -> Element {
    tag(
        "p",
        &[],
        vec![
            tag("label", &[("for", id)], vec![Element::text(label)]),
            tag(
                "input",
                &[("id", id), ("name", name), ("type", kind), ("autocomplete", autocomplete), ("required", "")],
                vec![],
            ),
        ],
    )
}

/// The home page: the notes, and a form to add one when `user` is signed in.
pub fn home(notes: &[String], user: Option<&str>) -> String {
    let mut body = vec![text("h1", "Notes")];
    match user {
        Some(name) => {
            body.push(text("p", &format!("Signed in as {name}.")));
            body.push(button_form("/logout", "Sign out"));
            body.push(tag(
                "form",
                &[("method", "post"), ("action", "/notes")],
                vec![
                    tag(
                        "p",
                        &[],
                        vec![
                            tag("label", &[("for", "text")], vec![Element::text("New note")]),
                            tag("input", &[("id", "text"), ("name", "text"), ("maxlength", "500"), ("required", "")], vec![]),
                        ],
                    ),
                    tag("button", &[("type", "submit")], vec![Element::text("Add note")]),
                ],
            ));
        }
        None => body.push(tag(
            "p",
            &[],
            vec![tag("a", &[("href", "/login")], vec![Element::text("Sign in or create an account")]), Element::text(" to add notes.")],
        )),
    }
    let mut list = Node::new("ul").expect("a constant tag").attr("id", "notes").expect("a constant attribute");
    for (i, note) in notes.iter().enumerate() {
        list = list.child(Element::node(Node::new("li").expect("a constant tag").key(&i.to_string()).child(Element::text(note)).expect("a text child"))).expect("keys differ");
    }
    body.push(Element::node(list));
    document("Notes", body)
}

/// The sign-in and sign-up forms, with a message above them when there is one.
pub fn login(message: Option<&str>) -> String {
    let mut body = vec![text("h1", "Sign in")];
    if let Some(message) = message {
        body.push(tag("p", &[("role", "alert")], vec![Element::text(message)]));
    }
    body.push(tag(
        "form",
        &[("method", "post"), ("action", "/login")],
        vec![
            field("login-name", "name", "text", "Name", "username"),
            field("login-password", "password", "password", "Password", "current-password"),
            tag("button", &[("type", "submit")], vec![Element::text("Sign in")]),
        ],
    ));
    body.push(text("h2", "New here?"));
    body.push(tag(
        "form",
        &[("method", "post"), ("action", "/signup")],
        vec![
            field("signup-name", "name", "text", "Name", "username"),
            field("signup-password", "password", "password", "Password", "new-password"),
            tag("button", &[("type", "submit")], vec![Element::text("Create account")]),
        ],
    ));
    document("Sign in", body)
}
```

### The app: `lib.rs`

The top of the file says what the app promises. Each line is a test in `tests.rs`:

<!-- file: stack/guide/src/lib.rs -->
```rust
//! `guide`: the app that `stack/GUIDE.md` builds: a page, a JSON API, a
//! form, a login with a session, and data in PostgreSQL. It is `notes`
//! grown into a small real app. `ui` renders the pages, `json` reads and
//! writes the API, `http` routes, `session` and `auth` log people in, and
//! `postgres` keeps the data.
//!
//! Owns: the routes, the rules for a name, a password and a note, and how a
//! login becomes a session. Never absorbs: the socket (`main.rs`), the
//! clock and the random source (they come in through `Settings`), and the
//! storage (`Store`, with `Memory` and `Database`).
//!
//! The properties it keeps, tested in `tests.rs`:
//!
//! - A note shows on the page exactly as typed, escaped, so it can never add
//!   markup or script. A note has 1 to `MAX_NOTE` characters and no U+0000
//!   (no page can show it); anything else is refused with 400 and changes
//!   nothing. The list keeps the newest `MAX_NOTES`, the oldest goes first.
//! - Reading is open. Adding a note, by the form or by the API, needs a
//!   session: without one the form goes to `/login` and the API answers 401.
//!   A cookie that was changed, or is older than `SESSION_SECONDS`, is no
//!   session.
//! - A name is 3 to 32 letters, digits and `_`; a password is 8 to 200
//!   bytes. A password is stored only as its `auth` hash, never as typed.
//! - A wrong password and an unknown name get the same answer, so the
//!   login does not tell who has an account. A name that is taken gets 409.
//! - The session cookie is `HttpOnly`, `SameSite=Lax` and, unless the
//!   settings turn it off for plain-HTTP development, `Secure` with the
//!   `__Host-` prefix. Signing out deletes it.
//! - A POST that comes from another site (an `Origin` that is not our
//!   `Host`, or `Sec-Fetch-Site` other than `same-origin` and `none`) gets
//!   403 and changes nothing.
//! - A store that fails gives 500 with no detail, and the app goes on.
//! - A client may try to sign in or up `LOGINS_A_MINUTE` times a minute, and
//!   then gets 429: a hash costs the server real time. A form that is refused
//!   before any hash is not counted.
//! - Each request to the app writes one JSON log line with a request id, and
//!   is counted and timed. No log line holds a password, a cookie, a body or a
//!   path.
//! - `/livez` answers while the program runs; `/readyz` says 503 when the
//!   store cannot be used and from the moment a stop begins.
//!
//! Not here: a way to end a session on the server before its time (the cookie
//! is signed, not looked up), and TLS (see `server`).
```

Then what it uses, and its limits:

<!-- file: stack/guide/src/lib.rs -->
```rust
pub mod config;
pub mod database;
pub mod pages;
pub mod store;

use auth::password;
use http::form;
use http::response::Response;
use http::router::Router;
use log::otlp::Exporter;
use log::{field, Ctx, Level, Logger, Requests, Routed};
use metrics::{Health, Instrument, Registry, Shutdown};
use middleware::limit::{self, Limit};
use server::{Call, Handler};
use session::cookie::{Cookies, SetCookie};
use session::signed::{self, Keys, Policy};
use std::sync::Arc;
use std::time::Duration;
use store::Store;

pub const MAX_NOTE: usize = 500;
pub const MAX_NOTES: usize = 100;
/// The tries to sign in or up that one client has in a minute.
pub const LOGINS_A_MINUTE: u32 = 10;
/// A form of this app has two fields at most: more than this is not one of them.
const FORM: form::Limits = form::Limits { max_fields: 20, max_bytes: form::MAX_BYTES };
/// How long a login lasts.
pub const SESSION_SECONDS: u64 = 3600;
/// The most iterations a stored hash may ask of one login check.
const MAX_ITERATIONS: u32 = 1_000_000;
```

A `Settings` holds what the app takes from the outside world: the keys that sign cookies, the clock and the random source. They are arguments, not calls inside the code, so a test can set the time and the "random" bytes. `App` is the store, which many requests use at once, the limit on login tries, and these settings.

<!-- file: stack/guide/src/lib.rs -->
```rust
/// What the app takes from outside: keys, the clock, the random source.
pub struct Settings {
    /// 32 bytes or more each, newest first.
    pub keys: Keys,
    /// `true` for the `Secure` cookie, which browsers send only over HTTPS
    /// (a proxy that ends TLS is enough). `false` only for plain-HTTP
    /// development.
    pub secure: bool,
    /// PBKDF2 iterations for a new password: `password::RECOMMENDED_ITERATIONS`.
    pub iterations: u32,
    /// Seconds since 1970.
    pub now: Box<dyn Fn() -> u64 + Send + Sync>,
    /// Fills the buffer with random bytes; `false` when it cannot.
    pub random: Box<dyn Fn(&mut [u8]) -> bool + Send + Sync>,
    /// Where the log lines go.
    pub logger: Logger,
    /// Behind a proxy: the header in which it puts the client's address, for
    /// the limit on login tries. Without it the peer of the connection is the
    /// client.
    pub client_header: Option<String>,
    /// The collector that gets a span for each request.
    pub traces: Option<Exporter>,
}

struct App {
    store: Box<dyn Store>,
    logins: Limit,
    settings: Settings,
    /// The hash that an unknown name is checked against, so that it costs
    /// the same as a known one.
    decoy: String,
}

const LOGIN_FAILED: &str = "wrong name or password";
```

`app` makes the router. Each route is a function from the app, the call and a `Ctx` to a response. `route` wraps it in a handler that holds the app, writes one log line with a new request id, and counts and times the request. The `Ctx` carries a logger whose lines have that id. `app` also adds `/livez` and `/readyz`, and gives back the switch that turns `/readyz` to 503 when the program stops. The **decoy** is a hash of a password that nobody has. A login for a name that does not exist is checked against it, so that it takes the same time as a login for a name that does:

<!-- file: stack/guide/src/lib.rs -->
```rust
/// The limit on login tries. Behind a proxy every peer is the proxy, so the
/// client is read from the header that the proxy sets; a request without a
/// readable one shares a single bucket with all such requests.
///
/// Only the last entry counts, of the last field of that name: a proxy that
/// appends (as with `X-Forwarded-For`) leaves what the client wrote before
/// its own entry, and the client writes what it likes.
fn login_limit(settings: &Settings) -> Result<Limit, String> {
    let mut limit = limit::Config::new(LOGINS_A_MINUTE, Duration::from_secs(60));
    if let Some(header) = settings.client_header.clone() {
        limit = limit.key(move |call: &Call| {
            let (_, value) = call.request.headers.iter().rev().find(|(name, _)| name.eq_ignore_ascii_case(&header))?;
            Some(limit::client(value.rsplit(',').next()?.trim().parse().ok()?))
        });
    }
    limit.build().map_err(|why| format!("{why:?}"))
}

/// What a route of the app runs.
type Run = fn(&App, &Ctx, &Call) -> Response;

/// Adds the app's routes to a router, each with a log line and a count.
struct Routes {
    app: Arc<App>,
    requests: Requests,
    instrument: Instrument,
    router: Router<Handler>,
}

impl Routes {
    fn route(mut self, method: &str, path: &str, run: Run) -> Routes {
        let app = self.app.clone();
        let logged = self.requests.wrap(path, Box::new(move |call: &Call, ctx: &Ctx| run(&app, ctx, call)) as Routed);
        self.router = self.router.route(method, path, self.instrument.wrap(path, logged));
        self
    }
}

/// The app's routes over a store, and the switch that turns `/readyz` to 503.
/// The metrics of its requests are made in `registry`.
pub fn app(store: Box<dyn Store>, settings: Settings, registry: &Registry) -> Result<(Router<Handler>, Shutdown), String> {
    let decoy = new_hash(&settings, "a password nobody has")?;
    let logins = login_limit(&settings)?;
    let logger = settings.logger.clone();
    let health_log = logger.clone();
    let traces = settings.traces.clone();
    let app = Arc::new(App { store, logins, settings, decoy });
    let ids = app.clone();
    // Ids for log lines: they have to differ, not to be secret, so a failed read leaves zeros.
    let mut requests = Requests::new(logger, move |bytes: &mut [u8]| {
        (ids.settings.random)(bytes);
    });
    if let Some(traces) = traces {
        requests = requests.exporting(traces);
    }
    let routes = Routes {
        app: app.clone(),
        requests,
        instrument: Instrument::new(registry).map_err(|why| format!("{why:?}"))?,
        router: Router::new(),
    };
    let routes = routes
        .route("GET", "/", home)
        .route("GET", "/login", |_, _, _| login_page(200, None))
        .route("POST", "/login", log_in)
        .route("POST", "/signup", sign_up)
        .route("POST", "/logout", log_out)
        .route("POST", "/notes", add_from_form)
        .route("GET", "/api/notes", api_list)
        .route("POST", "/api/notes", api_add);
    // Anyone who can reach the app can read `/readyz`, so what failed goes to the log and not into the answer.
    let log = health_log;
    let health = Health::new().ready_check("store", move || {
        app.store.ping().map_err(|why| {
            log.log(Level::Warn, "the store is not ready", || vec![field("error", why.0.clone())]);
            "unavailable".to_string()
        })
    });
    let shutdown = health.shutdown();
    let router = health.routes(routes.router);
    Ok((router.route("GET", "/health", Box::new(|_: &Call| Response::text(200, "ok")) as Handler), shutdown))
}
```

#### Who is signed in

A session is a cookie called `__Host-sid` (`sid` in the plain-HTTP try of part 3). Its value is the name of the user, a time and a signature that only this server can make. `start_session` makes the cookie. `user` reads it back and checks the signature and the age. A cookie that was changed, or is older than an hour, is no session. The `__Host-` prefix makes a browser keep the cookie only if it is `Secure` (sent over HTTPS only), has no `Domain` (this host only) and has `Path=/`. That is why the plain-HTTP try drops the prefix.

<!-- file: stack/guide/src/lib.rs -->
```rust
impl App {
    fn cookie_name(&self) -> &'static str {
        if self.settings.secure { "__Host-sid" } else { "sid" }
    }

    /// Who is signed in: the name in a valid session cookie.
    fn user(&self, call: &Call) -> Option<String> {
        let cookies = Cookies::from_request(call.request);
        let now = (self.settings.now)();
        let verified = signed::read(&self.settings.keys, self.cookie_name(), &cookies, now, &Policy::new(SESSION_SECONDS)).ok()?;
        String::from_utf8(verified.payload).ok()
    }

    /// `response` with a new session for `name`, going back to the home page.
    fn start_session(&self, name: &str) -> Response {
        let now = (self.settings.now)();
        let issued = signed::issue(&self.settings.keys, self.cookie_name(), name.as_bytes(), now, &Policy::new(SESSION_SECONDS));
        let response = redirect("/");
        match issued.and_then(|cookie| cookie.secure(self.settings.secure).add_to(response)) {
            Ok(response) => response,
            Err(_) => server_error(),
        }
    }
}
```

Small helpers for answers. The one to notice is `store_failed`: the reason goes to the log and the browser gets `something went wrong`, so a database error never shows its SQL or its host to a stranger.

<!-- file: stack/guide/src/lib.rs -->
```rust
fn redirect(to: &str) -> Response {
    Response::new(303).header("Location", to).expect("a constant header")
}

fn server_error() -> Response {
    Response::text(500, "something went wrong")
}

/// Logs what failed, and tells the browser nothing about it.
fn store_failed(ctx: &Ctx, why: store::StoreError) -> Response {
    ctx.logger.log(Level::Error, "the store failed", || vec![field("error", why.0)]);
    server_error()
}

fn with_type(mut response: Response, kind: &str, body: String) -> Response {
    response.body = body.into_bytes();
    response.header("Content-Type", kind).expect("constant header")
}

fn html(status: u16, page: String) -> Response {
    with_type(Response::new(status), "text/html; charset=utf-8", page)
}

fn login_page(status: u16, message: Option<&str>) -> Response {
    html(status, pages::login(message))
}
```

A browser sends a form from any site to any site, with your cookie. `SameSite=Lax` stops the cookie on most of those, and this check is a second layer: a POST whose `Origin` is not our own `Host` (or is `http://` when the app is `Secure`), or that the browser marks as from another site (`Sec-Fetch-Site`), is refused.

<!-- file: stack/guide/src/lib.rs -->
```rust
/// A request that a browser sent for another site. Browsers say so in
/// `Origin` (the page that sent it) and `Sec-Fetch-Site`. `curl` sends
/// neither, and is let through.
fn cross_site(app: &App, call: &Call) -> bool {
    let request = call.request;
    if let Some(site) = request.header("Sec-Fetch-Site") {
        if site != "same-origin" && site != "none" {
            return true;
        }
    }
    // With a `Secure` cookie the app is reached over TLS, and an `http://` page of its name is another site.
    match (request.header("Origin"), request.header("Host")) {
        (Some(origin), Some(host)) => !http::origin::is_this_site(origin, host, app.settings.secure),
        (Some(_), None) => true,
        (None, _) => false,
    }
}
```

#### Notes

The page, the two ways to add a note, and the rule for a note. The API and the form share `check_note`, so they cannot disagree.

<!-- file: stack/guide/src/lib.rs -->
```rust
// The JSON that the API reads and writes: `json::record!` declares each type with its JSON form.
json::record! {
    struct NoteList { notes: Vec<String> }
}
json::record! {
    struct Count { count: usize }
}
json::record! {
    struct NewNote { text: String }
}

fn home(app: &App, ctx: &Ctx, call: &Call) -> Response {
    let notes = match app.store.notes() {
        Ok(notes) => notes,
        Err(why) => return store_failed(ctx, why),
    };
    html(200, pages::home(&notes, app.user(call).as_deref()))
}

fn api_list(app: &App, ctx: &Ctx, _: &Call) -> Response {
    match app.store.notes() {
        Ok(notes) => with_type(Response::new(200), "application/json", json::to_string(&NoteList { notes })),
        Err(why) => store_failed(ctx, why),
    }
}

fn api_add(app: &App, ctx: &Ctx, call: &Call) -> Response {
    if cross_site(app, call) {
        return Response::text(403, "cross-site request");
    }
    if app.user(call).is_none() {
        return Response::text(401, "sign in first");
    }
    let note = match read_note(call.body) {
        Ok(note) => note,
        Err(why) => return Response::text(400, why),
    };
    let counted = app.store.add_note(&note).and_then(|()| app.store.notes());
    match counted {
        Ok(notes) => {
            let count = Count { count: notes.len() };
            with_type(Response::new(201), "application/json", json::to_string(&count))
        }
        Err(why) => store_failed(ctx, why),
    }
}

fn add_from_form(app: &App, ctx: &Ctx, call: &Call) -> Response {
    if cross_site(app, call) {
        return Response::text(403, "cross-site request");
    }
    if app.user(call).is_none() {
        return redirect("/login");
    }
    let fields = match form::parse(call.body, &FORM) {
        Ok(fields) => fields,
        Err(why) => return Response::text(400, &why.to_string()),
    };
    let note = match check_note(form::get(&fields, "text").unwrap_or("")) {
        Ok(note) => note,
        Err(why) => return Response::text(400, why),
    };
    match app.store.add_note(note) {
        Ok(()) => redirect("/"),
        Err(why) => store_failed(ctx, why),
    }
}

/// `{"text": "..."}` and nothing else.
fn read_note(body: &[u8]) -> Result<String, &'static str> {
    let text = std::str::from_utf8(body).map_err(|_| "the body is not UTF-8")?;
    let NewNote { text } = json::from_str(text).map_err(|why| match why {
        json::Unreadable::Text(_) => "the body is not JSON",
        _ => "send {\"text\": \"...\"}",
    })?;
    check_note(&text).map(str::to_string)
}

fn check_note(note: &str) -> Result<&str, &'static str> {
    // No page can show U+0000: a parser drops it (see `ui::render`).
    if note.contains('\0') {
        return Err("the note has a NUL character");
    }
    match note.chars().count() {
        0 => Err("the note is empty"),
        n if n > MAX_NOTE => Err("the note is longer than 500 characters"),
        _ => Ok(note),
    }
}
```

#### Accounts

A name is 3 to 32 letters, digits and `_`; a password is 8 to 200 bytes. Sign-up hashes the password with a salt (random bytes, so two people with the same password have different hashes) and stores the hash. Sign-in finds the hash, and checks the password against it. A wrong password, an unknown name and a name that cannot be a name all give the same answer.

<!-- file: stack/guide/src/lib.rs -->
```rust
fn valid_name(name: &str) -> bool {
    (3..=32).contains(&name.len()) && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

fn valid_password(password: &str) -> bool {
    (8..=200).contains(&password.len())
}

/// The `name` and `password` of a sign-in or sign-up form.
fn credentials(call: &Call) -> Result<(String, String), Response> {
    let fields = form::parse(call.body, &FORM).map_err(|why| login_page(400, Some(&why.to_string())))?;
    let name = form::get(&fields, "name").unwrap_or("").to_string();
    let password = form::get(&fields, "password").unwrap_or("").to_string();
    Ok((name, password))
}

fn new_hash(settings: &Settings, password: &str) -> Result<String, String> {
    let mut salt = [0u8; 16];
    if !(settings.random)(&mut salt) {
        return Err("no random bytes for a salt".to_string());
    }
    password::hash(password.as_bytes(), &salt, settings.iterations).map_err(|why| format!("cannot hash a password: {why:?}"))
}

fn sign_up(app: &App, ctx: &Ctx, call: &Call) -> Response {
    if cross_site(app, call) {
        return Response::text(403, "cross-site request");
    }
    let (name, password) = match credentials(call) {
        Ok(pair) => pair,
        Err(response) => return response,
    };
    if !valid_name(&name) {
        return login_page(400, Some("a name is 3 to 32 letters, digits or _"));
    }
    if !valid_password(&password) {
        return login_page(400, Some("a password is 8 to 200 bytes"));
    }
    // Only a try that costs a hash counts.
    if let Err(refused) = app.logins.check(call) {
        return refused;
    }
    let Ok(hash) = new_hash(&app.settings, &password) else { return server_error() };
    match app.store.add_user(&name, &hash) {
        Ok(true) => app.start_session(&name),
        Ok(false) => login_page(409, Some("that name is taken")),
        Err(why) => store_failed(ctx, why),
    }
}

fn log_in(app: &App, ctx: &Ctx, call: &Call) -> Response {
    if cross_site(app, call) {
        return Response::text(403, "cross-site request");
    }
    let (name, password) = match credentials(call) {
        Ok(pair) => pair,
        Err(response) => return response,
    };
    if !valid_name(&name) || !valid_password(&password) {
        return login_page(401, Some(LOGIN_FAILED));
    }
    // Only a try that costs a hash counts.
    if let Err(refused) = app.logins.check(call) {
        return refused;
    }
    let stored = match app.store.hash_of(&name) {
        Ok(stored) => stored,
        Err(why) => return store_failed(ctx, why),
    };
    // An unknown name is checked against the decoy, so it takes as long.
    let known = stored.is_some();
    let hash = stored.as_deref().unwrap_or(&app.decoy);
    match password::verify(password.as_bytes(), hash, MAX_ITERATIONS) {
        Ok(true) if known => app.start_session(&name),
        Ok(_) => login_page(401, Some(LOGIN_FAILED)),
        Err(why) => {
            ctx.logger.log(Level::Error, "a stored hash is not usable", || vec![field("error", format!("{why:?}"))]);
            server_error()
        }
    }
}
```

<!-- file: stack/guide/src/lib.rs -->
```rust
fn log_out(app: &App, _: &Ctx, call: &Call) -> Response {
    if cross_site(app, call) {
        return Response::text(403, "cross-site request");
    }
    let gone = SetCookie::delete(app.cookie_name()).secure(app.settings.secure).add_to(redirect("/"));
    gone.unwrap_or_else(|_| server_error())
}
```

<!-- file: stack/guide/src/lib.rs -->
```rust
#[cfg(test)]
mod tests;
```

### PostgreSQL: `database.rs`

The same `Store`, on a `postgres::Connection`. Values go beside the SQL as `$1`, `$2`, never inside it, so no input can change what a statement does. Adding a note and trimming the table to the newest 100 happen in one transaction. Connections come from a `Pool`: at most 8 at once, a request waits at most 5 seconds for one, a broken one is thrown away, and one that nobody has used for 30 seconds is closed, so that a request does not have to be the one that finds out. The tables come from `migrate`: numbered steps that each run once.

`config_from` reads the variables that `psql` does. TLS is on only for `PGSSLMODE=verify-full` with `PGSSLROOTCERT=FILE`: the certificate has to lead to a root in that file and be for `PGHOST`. Any other `PGSSLMODE` (an empty one too), a missing or unreadable file, and a file with no certificate in it are refused with a sentence that says what to change, so the app never connects with less checking than the variables ask for. So is `PGCHANNELBINDING=require`, which some connection strings carry: the client does no channel binding, and says so instead of ignoring the word. With neither variable the connection is plain, as in the first way of part 4.

<!-- file: stack/guide/src/database.rs -->
```rust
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
```

### Starting it: `main.rs`

The program holds back the request to stop (first, before any thread), reads the settings, picks the store from the variables (`config_from`), takes the signing key from `GUIDE_SESSION_KEY` or makes one, and serves until it is asked to stop.

<!-- file: stack/guide/src/main.rs -->
```rust
//! Runs the guide app: `guide [ADDRESS]`, by default 0.0.0.0:8080 (the port
//! can also come from `PORT`, as container platforms set it).
//!
//! The data is in PostgreSQL when `PGHOST` is set, with `PGPORT` (5432),
//! `PGUSER`, `PGPASSWORD` and `PGDATABASE` as `psql` reads them, and in
//! memory otherwise. `PGSSLMODE=verify-full` with `PGSSLROOTCERT=FILE` adds
//! TLS (see `database::config_from`). The other settings are in `config`.
//!
//! On `SIGTERM` or Ctrl-C the program stops cleanly: `/readyz` says 503 for
//! `GUIDE_DRAIN_SECONDS`, then it takes no new connection, finishes what it
//! has for at most `STOP_SECONDS`, and ends. A stop that comes before it
//! listens ends it at once.

use guide::config::{env_from, NAMES};
use guide::database::{config_from, Database};
use guide::store::{Memory, Store};
use guide::Settings;
use http::router::Router;
use log::otlp::Exporter;
use log::{field, Level, Logger, Sink};
use metrics::{Registry, Shutdown};
use server::{Handler, Server, Stopper};
use session::signed::Keys;
use std::net::TcpListener;
use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// How long a stop waits for requests in hand before it cuts them off.
const STOP_SECONDS: u64 = 5;

fn var(name: &str) -> Option<String> {
    std::env::var(name).ok()
}

/// Looks at the names before the values are read: a value that is not UTF-8 would be read as not set.
fn check_names(logger: &Logger) -> Result<(), String> {
    for (name, value) in std::env::vars_os() {
        let Some(name) = name.to_str() else { continue };
        let ours = name.starts_with("GUIDE_");
        if (ours || name.starts_with("PG") || name == "PORT") && value.to_str().is_none() {
            return Err(format!("{name} is not UTF-8"));
        }
        if ours && !NAMES.contains(&name) {
            logger.log(Level::Warn, "a setting that this program does not know", || vec![field("name", name)]);
        }
    }
    Ok(())
}

fn listen(address: &str) -> Result<TcpListener, String> {
    TcpListener::bind(address).map_err(|why| format!("cannot listen on {address}: {why}"))
}

fn run() -> Result<(), String> {
    // Before any thread is started: see `server::hold_stop`.
    let stop = server::hold_stop().map_err(|why| why.to_string())?;
    let logger = Logger::new(Sink::stderr(), Level::Info);
    // What a stop has to stop, once the program listens. Until then there is nothing to finish: a stop ends the
    // program at once, also while it waits for the database or for another copy's migrations.
    let serving: Arc<Mutex<Option<(Stopper, Shutdown, Duration)>>> = Arc::new(Mutex::new(None));
    let stopping = {
        let (serving, log) = (serving.clone(), logger.clone());
        std::thread::spawn(move || {
            if let Err(why) = stop.wait() {
                return log.log(Level::Error, "cannot wait for a stop", || vec![field("error", why.to_string())]);
            }
            let Some((stopper, shutdown, drain)) = serving.lock().unwrap_or_else(PoisonError::into_inner).take() else {
                log.log(Level::Info, "stopped before listening", Vec::new);
                std::process::exit(0);
            };
            log.log(Level::Info, "stopping", || vec![field("drain_seconds", drain.as_secs())]);
            match stopper.stop_after(|| Ok(()), drain, Duration::from_secs(STOP_SECONDS), || shutdown.begin()) {
                Ok(report) => log.log(Level::Info, "stopped", || vec![field("cut_off", report.cut_off)]),
                Err(why) => log.log(Level::Error, "cannot stop", || vec![field("error", why.to_string())]),
            }
        })
    };
    check_names(&logger)?;
    let env = env_from(&var)?;
    let read = |path: &str| std::fs::read_to_string(path).map_err(|why| why.to_string());
    let store: Box<dyn Store> = match config_from(&var, &read)? {
        Some(config) => {
            logger.log(Level::Info, "store: PostgreSQL", || {
                ["PGHOST", "PGPORT", "PGDATABASE"].iter().filter_map(|name| Some(field(&name.to_lowercase(), var(name)?))).collect()
            });
            Box::new(Database::connect(config, env.connections).map_err(|why| why.0)?)
        }
        None if env.production => return Err("GUIDE_PRODUCTION=1 needs a database, and PGHOST is not set".into()),
        None => {
            logger.log(Level::Warn, "store: memory (no PGHOST), so the data is gone when the program ends", Vec::new);
            Box::new(Memory::default())
        }
    };
    let key = match env.session_key {
        Some(key) => key.into_bytes(),
        None => {
            let mut key = [0u8; 32];
            crypto::random::fill(&mut key).map_err(|why| why.to_string())?;
            key.to_vec()
        }
    };
    let registry = Registry::new();
    let traces = env.traces_address.map(|address| Exporter::new(&address, "guide")).transpose()?;
    let settings = Settings {
        keys: Keys::new(&[&key]).map_err(|why| format!("{why:?}"))?,
        secure: env.secure,
        iterations: auth::password::RECOMMENDED_ITERATIONS,
        now: Box::new(|| SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |since| since.as_secs())),
        random: Box::new(|buf| crypto::random::fill(buf).is_ok()),
        logger: logger.clone(),
        client_header: env.client_header,
        traces: traces.clone(),
    };
    let (router, shutdown) = guide::app(store, settings, &registry)?;

    if let Some(address) = env.metrics_address {
        let listener = listen(&address)?;
        let private = Router::new().route("GET", "/metrics", registry.handler() as Handler);
        std::thread::spawn(move || server::serve(listener, private));
    }

    let address = std::env::args().nth(1).unwrap_or_else(|| format!("0.0.0.0:{}", var("PORT").unwrap_or_else(|| "8080".into())));
    let listener = listen(&address)?;
    let bound = listener.local_addr().map_err(|why| why.to_string())?.to_string();
    let server = Server::new(listener).map_err(|why| why.to_string())?;
    *serving.lock().unwrap_or_else(PoisonError::into_inner) = Some((server.stopper(), shutdown, env.drain));
    logger.log(Level::Info, "listening", || vec![field("address", bound.as_str())]);
    server.serve(router).map_err(|why| why.to_string())?;
    // `serve` returns without an error only after a stop, so the thread ends.
    let _ = stopping.join();
    // The spans of the last requests.
    if let Some(traces) = traces {
        traces.flush(Duration::from_secs(1));
    }
    Ok(())
}

fn main() {
    if let Err(why) = run() {
        eprintln!("guide: {why}");
        std::process::exit(1);
    }
}
```

## 6. Test it

```sh
stack/test.sh guide                  # the 34 tests, with rustc
python3 -B stack/controls.py guide   # plant one bug at a time; the named test must fail
python3 -B stack/guide/test.py       # this guide, and the real program, end to end
```

A test sends a real request through the real routes and `server::handle`, over an in-memory pipe. Here is one. It signs up, then checks that a wrong password and an unknown name get the same answer:

<!-- file: stack/guide/src/tests.rs -->
```rust
#[test]
fn a_wrong_password_and_an_unknown_name_get_the_same_answer() {
    let site = site();
    assert_eq!(site.sign_up("ann", "correct horse").status, 303);
    let wrong = site.ask("POST", "/login", &[], "name=ann&password=wrong+horse+x");
    let unknown = site.ask("POST", "/login", &[], "name=nobody&password=wrong+horse+x");
    let odd = site.ask("POST", "/login", &[], "name=%3Cb%3E&password=x");
    // The password that an unknown name is checked against is no way in.
    let decoy = site.ask("POST", "/login", &[], "name=nobody&password=a+password+nobody+has");
    for reply in [&wrong, &unknown, &odd, &decoy] {
        assert_eq!(reply.status, 401);
        assert!(reply.header("Set-Cookie").is_none());
        assert!(reply.body.contains("wrong name or password"), "{}", reply.body);
    }
    assert_eq!(wrong.body, unknown.body);
    assert_eq!(wrong.body, odd.body);
    assert_eq!(wrong.body, decoy.body);
}
```

`controls.py` is how the stack checks its tests. For each guard it plants the bug a careless change could make (the limit one too high, the check removed) in a copy, and requires that the one named test fails. A test that passes with the bug planted does not test it.

`guide/test.py` builds this guide's example and the finished program, runs every step of parts 1 and 3 against them, checks that every line of the files above is in this text and in the files, and, when `PGHOST` is set, runs the PostgreSQL steps as well. The `Database` store has no unit test: it needs a server, so this script is its test.

## 7. Run it with Rattle

`rattle.sh` builds crates with Rattle in place of `rustc`, runs their tests, and builds the program. `PACKAGE` is a folder with `rattle` and its built `std/`:

```sh
stack/rattle.sh PACKAGE guide
```

It runs on x86-64 Linux. It needs no C compiler for the guide's app: with Rattle, the event loop of `server` asks Linux itself and links no libc (only a program that calls C needs `cc`). The script builds and tests, and leaves the program in the folder that it names at the end (`STACK_OUT`, or a new temporary one): `$STACK_OUT/programs/guide_main`. Run it as in part 3.

The guide's app builds and its tests pass, and so do `server` and the other crates below it. `lsp` does not build with Rattle yet. The UI crates do: `ui`, `ui-state`, `ui-terminal`, `ui-web`, `ui-desktop`, `ui-server` and `ui-live`, though the tests of `ui-state` and `ui-web` do not build yet. Some tests are listed in `rattle.sh` as not passing, each with its reason; most need a panic to be caught, which Rattle does not do, since a panic ends the process. Nothing is proved by `rattle.sh`: every build is `--unproved`, so do not treat what runs as a theorem.

That panic matters for a server: built with Rattle, one request whose handler panics ends the whole program. Answer such a request with an error status instead ([how](server/README.md#a-first-server)), and let the platform start the program again, as `--restart on-failure` does in [part 9](#a-container).

## 8. Make it your own

Copy the source out of the repository and build it where you like. This is what `stack/test.sh` does for one crate, written out:

```sh
mkdir -p ~/myapp/out && cd ~/myapp
cp -r "$REPO/stack/guide/src" .
EXTERNS=""
for crate in ui http json server crypto session auth postgres log metrics middleware; do
  EXTERNS="$EXTERNS --extern $crate=$STACK_OUT/lib$crate.rlib"
done
rustc --edition 2024 -C opt-level=3 -L "$STACK_OUT" $EXTERNS \
  --crate-type rlib --crate-name guide src/lib.rs -o out/libguide.rlib
rustc --edition 2024 -C opt-level=3 -L "$STACK_OUT" $EXTERNS \
  --extern guide=out/libguide.rlib src/main.rs -o out/guide
```

**The same with `cargo-rattle`.** A program of your own can use the stack's crates as a [`cargo-rattle`](cargo-rattle/README.md) package, which finds what each crate needs by itself. With the compiler package on your `PATH` (part 7):

```sh
cargo-rattle new ~/myprogram && cd ~/myprogram
cargo-rattle add --path "$REPO/stack/http"
cargo-rattle add --path "$REPO/stack/server"
cargo-rattle run
```

`new` writes `src/main.rt`; replace it with your program (plain Rust in `src/main.rs` works too, if you delete `main.rt`). Like the builds of part 7, this proves nothing. On x86-64 Linux, a program that uses `server` needs no C compiler.

Then change it. The usual first changes are a new column (a new entry in `MIGRATIONS`, one method in `Store`, one in `Memory`), a new page (one function in `pages.rs`, one route in `app`) and a new rule for a note (`check_note`, and a test).

To add a crate to the stack itself, put it in `stack/NAME`, list it in `test.sh` after the crates it uses, give each claim in its doc a test, and give each guard a control in `controls.py`. The [stack README](README.md) has the rules.

## 9. Ready for production

A service is run by something else: a container host, systemd, a load balancer. This is what the app does for them. Nothing here needs a change to the code.

### Settings

Everything comes from the environment and is checked before the program listens. A wrong value stops the start with a sentence, and the log says which store is used. A `GUIDE_...` name that the app does not know is logged as a warning. A `PG...` variable without `PGHOST` is refused, so a misspelled `PGHOST` does not quietly keep the data in memory, and `GUIDE_PRODUCTION=1` refuses to start without a database or without a `GUIDE_SESSION_KEY`, whatever the spelling.

<!-- file: stack/guide/src/config.rs -->
```rust
//! The settings from the environment, all read and checked before the
//! program listens, so that a wrong one stops the start and not a request.
//! The `PG...` variables are `database::config_from`'s.

use std::time::Duration;

/// Every `GUIDE_...` variable that the program reads. Any other one is named in the log, since it is most likely
/// a misspelling. It is no error: a container host can add variables of its own that begin the same way.
pub const NAMES: [&str; 8] = [
    "GUIDE_PRODUCTION",
    "GUIDE_PLAIN_HTTP",
    "GUIDE_SESSION_KEY",
    "GUIDE_DATABASE_CONNECTIONS",
    "GUIDE_DRAIN_SECONDS",
    "GUIDE_METRICS_ADDRESS",
    "GUIDE_CLIENT_HEADER",
    "GUIDE_OTLP_ADDRESS",
];

/// What the environment sets, apart from the database.
#[derive(Debug, PartialEq, Eq)]
pub struct Env {
    /// `GUIDE_PRODUCTION=1`: this is the real service. It refuses to start without a database or a
    /// `GUIDE_SESSION_KEY`, or with `GUIDE_PLAIN_HTTP=1`.
    pub production: bool,
    /// `false` only with `GUIDE_PLAIN_HTTP=1`.
    pub secure: bool,
    /// `GUIDE_SESSION_KEY`: the key that signs session cookies, 32 bytes or more. Without it, which only a
    /// try may do, each start makes its own, so a restart signs everybody out and two copies do not know each other's sessions.
    pub session_key: Option<String>,
    /// `GUIDE_DATABASE_CONNECTIONS` (8): the most connections to PostgreSQL at once.
    pub connections: usize,
    /// `GUIDE_DRAIN_SECONDS` (3): how long `/readyz` says 503 before the program stops taking requests.
    pub drain: Duration,
    /// `GUIDE_METRICS_ADDRESS`: where `/metrics` is served; keep it private. Without it there is none.
    pub metrics_address: Option<String>,
    /// `GUIDE_CLIENT_HEADER`: behind a proxy, the header in which it puts the client's address.
    pub client_header: Option<String>,
    /// `GUIDE_OTLP_ADDRESS`: the OpenTelemetry collector that gets a span for each request, `host:port`.
    pub traces_address: Option<String>,
}

/// A whole number from `name`, within `low..=high`; `default` when it is not set.
fn number(var: &dyn Fn(&str) -> Option<String>, name: &str, default: u64, low: u64, high: u64) -> Result<u64, String> {
    let Some(text) = var(name) else { return Ok(default) };
    match text.parse() {
        Ok(n) if (low..=high).contains(&n) => Ok(n),
        _ => Err(format!("{name} is not a number from {low} to {high}")),
    }
}

/// Reads and checks the settings; `var` gives a variable. A message never
/// holds the value of the key.
pub fn env_from(var: &dyn Fn(&str) -> Option<String>) -> Result<Env, String> {
    let flag = |name: &str| match var(name).as_deref() {
        None | Some("0") => Ok(false),
        Some("1") => Ok(true),
        Some(_) => Err(format!("{name} is 1 or 0")),
    };
    let (production, secure) = (flag("GUIDE_PRODUCTION")?, !flag("GUIDE_PLAIN_HTTP")?);
    if production && !secure {
        return Err("GUIDE_PLAIN_HTTP=1 is not for GUIDE_PRODUCTION=1".into());
    }
    let session_key = var("GUIDE_SESSION_KEY");
    if session_key.as_ref().is_some_and(|key| key.len() < 32) {
        return Err("GUIDE_SESSION_KEY is shorter than 32 bytes".into());
    }
    if production && session_key.is_none() {
        return Err("GUIDE_PRODUCTION=1 needs GUIDE_SESSION_KEY, 32 bytes or more: a key made at each start \
                    signs everybody out at a restart, and two copies do not know each other's sessions"
            .into());
    }
    let header = var("GUIDE_CLIENT_HEADER");
    // The name of a header, not a whole line of one: a name that no request can have would give every client
    // the same bucket.
    let name = |text: &str| !text.is_empty() && text.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    if header.as_deref().is_some_and(|text| !name(text)) {
        return Err("GUIDE_CLIENT_HEADER is not the name of a header, such as X-Real-IP".into());
    }
    Ok(Env {
        production,
        secure,
        session_key,
        connections: number(var, "GUIDE_DATABASE_CONNECTIONS", 8, 1, 100)? as usize,
        drain: Duration::from_secs(number(var, "GUIDE_DRAIN_SECONDS", 3, 0, 60)?),
        metrics_address: var("GUIDE_METRICS_ADDRESS"),
        client_header: header,
        traces_address: var("GUIDE_OTLP_ADDRESS"),
    })
}
```

### Stop

On `SIGTERM` (Docker, Kubernetes, systemd) or Ctrl-C, on Windows too, `/readyz` answers 503 while the app goes on serving for `GUIDE_DRAIN_SECONDS` (3), so that a load balancer stops sending. Then it takes no new connection, finishes the requests in hand for at most 5 seconds, and ends with status 0. The two together stay under the 10 seconds that Docker and Cloud Run wait. A stop that comes before the app listens (it still waits for the database) ends it at once. A second request to stop does not hurry it. Windows gives a program about 5 seconds when its console window is closed, which is less than this.

```text
{"time":"...","level":"info","msg":"stopping","drain_seconds":3}
{"time":"...","level":"info","msg":"stopped","cut_off":0}
```

### Health, logs, metrics

- `/livez` answers while the program runs: restart it when this fails. `/readyz` also asks the database (`SELECT 1`): send traffic only when this is 200.
- Each request to the app writes one JSON line with `request_id`, `trace_id`, method, route, status and time. What failed inside a request has the same `request_id`. The health routes are not logged. No line holds a password, a cookie, a body or a path.
- `GUIDE_OTLP_ADDRESS=127.0.0.1:4318` sends a span for each request to an OpenTelemetry collector (OTLP over HTTP, without TLS). A collector that is slow or gone costs no request anything; see [`log`](log/README.md#traces-out).
- `GUIDE_METRICS_ADDRESS=127.0.0.1:9100` serves `/metrics` for Prometheus on an address of its own. Keep it private.

### Limits

| What | Limit |
|---|---|
| A request body / head | 1 MiB / 16 KiB |
| Sending one request, taking one answer, idle | 10 s each |
| Connections open | 256, then 503 |
| Tries to sign in or up, for each client | 10 a minute, then 429 |
| Connections to PostgreSQL | `GUIDE_DATABASE_CONNECTIONS` (8) |
| Waiting for one / one statement | 5 s / 30 s, then 500 |

A client is the peer of the connection. Behind a proxy that is the proxy, so all clients share one count until you set `GUIDE_CLIENT_HEADER` to the header in which your proxy puts the client's address (for example `X-Real-IP`). Set it only behind a proxy that writes that header: a client can write any header itself. Of a list such as `X-Forwarded-For`, the last entry counts, the one your proxy added; with two proxies in a row, use a header that the first one sets and the second one keeps. The app keeps count of 10,000 clients; while all of them have tries that are not paid off, a new client gets 429 too.

### A container

[`guide/Containerfile`](guide/Containerfile) builds the app with the Rattle compiler, runs its tests, and ships the one program on a slim Debian as an unprivileged user. `PACKAGE` is the folder of the compiler, as in part 7, unpacked for Linux. Docker's BuildKit is needed (`docker buildx version` answers).

The app in a container needs a database that it can reach, and `127.0.0.1` inside a container is the container itself. With the PostgreSQL of part 4 (start it again if you removed it), give both a network of their own. A hosted database needs no network: give its variables, the two for TLS included, and mount the root file.

```sh
cd "$REPO"
docker build -f stack/guide/Containerfile --build-context rattle=PACKAGE -t guide .
docker network create guide-net
docker network connect guide-net guide-pg
export PGPASSWORD=secret GUIDE_SESSION_KEY="$(head -c 32 /dev/urandom | base64)"
docker run -d --name guide-app --network guide-net --restart on-failure --read-only --cap-drop ALL \
  -p 127.0.0.1:8080:8080 -e PGHOST=guide-pg -e PGUSER=postgres -e PGPASSWORD -e PGDATABASE=guide \
  -e GUIDE_SESSION_KEY guide
curl --retry 30 --retry-delay 1 --retry-all-errors -fsS 127.0.0.1:8080/readyz
docker stop guide-app
docker logs guide-app
```

`curl` prints `ok` and `ok store`, and the log ends with `stopping` and `stopped`. When you are done: `docker rm -f guide-app guide-pg && docker network rm guide-net`.

The image sets `GUIDE_PRODUCTION=1`. The session cookie is for HTTPS only, so put a proxy that ends TLS in front. Keep `GUIDE_SESSION_KEY` with your other secrets: with the same key, a restart and a second copy know the sessions. The app ends when the database is not there at its start, so let the platform start it again (`--restart on-failure` above). Copies that start together take turns at the migrations.

### What is not here

- **TLS.** Put a reverse proxy in front that ends TLS, and bind the app to `127.0.0.1`. The [`server`](server/README.md) README has the Caddy file.
- **Ending a session on the server.** The cookie is signed, not looked up. Signing out removes it from the browser, but a copy of it works until it expires, in an hour. The [`session`](session/README.md) README says how to keep a list of live sessions.
- **Sharing the login limit.** Each copy of the app counts for itself.
- **A connection that vanished without a word** (a firewall, a pulled cable) is found only by using it, so that one request fails. A database that restarts says so, and the pool replaces those connections before it uses them.
- **Windows.** The stack builds and passes its tests there, but the commands of this guide are for a Unix shell.

## 10. Where to go next

| You want | Read |
|---|---|
| More about logs | [`log`](log/README.md) |
| Counters and checks of your own | [`metrics`](metrics/README.md) |
| Layers around every handler: CORS, gzip | [`middleware`](middleware/README.md) |
| Static files, with ranges and caching | [`files`](files/README.md), [`assets`](assets/README.md) |
| Background jobs and schedules | [`jobs`](jobs/README.md) |
| WebSockets, and calling your own functions from the page | [`ws`](ws/README.md), [`rpc`](rpc/README.md) |
| Pages that update in the browser | [`ui-state`](ui-state/README.md), [`ui-web`](ui-web/README.md), [`ui-live`](ui-live/README.md) |
| A small database in one file, with no server | [`db`](db/README.md) |
| Tokens for an API instead of cookies | [`auth`](auth/README.md) |
| Calling other servers | [`client`](client/README.md) |
| A container, a cloud, a function | [`cloud`](cloud/README.md), [`deploy`](deploy/README.md), [`serverless`](serverless/README.md) |
