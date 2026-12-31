//! Notes with accounts: sign up, sign in, sign out, and notes that only their owner sees. Read it from top
//! to bottom. The README says what it does not do.
use auth::password;
use db::store::Database;
use db::value::Value;
use files::Files;
use http::{form, response::Response, router::Router};
use middleware::{csrf, Stack};
use server::{Call, Handler, Server};
use session::cookie::{Cookies, SetCookie};
use session::store::{Memory, Store};
use std::net::TcpListener;
use std::path::Path;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use ui::element::{Element, Node};
use ui::render::render_to_string;

/// How long a sign in lasts, in seconds.
const SESSION: u64 = 24 * 60 * 60;
/// `true` once TLS is in front: the browser then sends the cookie over HTTPS only.
const SECURE_COOKIE: bool = false;

struct App {
    db: Mutex<Database>,
    /// Who is signed in. In memory: a restart signs everybody out.
    sessions: Memory,
    iterations: u32,
    /// Checked for a name that is not there, so that both answers take as long.
    nobody: String,
}

impl App {
    fn db(&self) -> MutexGuard<'_, Database> {
        self.db.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |since| since.as_secs())
}

// ---- pages ----

/// An element. Every text in it is escaped by `ui`, so what a person typed stays text.
fn tag(name: &str, attributes: &[(&str, &str)], children: Vec<Element>) -> Element {
    let mut node = Node::new(name).expect("a constant tag");
    for (key, value) in attributes {
        node = node.attr(key, value).expect("a constant attribute");
    }
    Element::node(node.with_children(children).expect("children with no keys"))
}

fn text(name: &str, words: &str) -> Element {
    tag(name, &[], vec![Element::text(words)])
}

/// A field with its label. `fill` tells a password manager what belongs in it.
fn input(label: &str, name: &str, kind: &str, fill: &str) -> Element {
    let attributes = [
        ("name", name),
        ("type", kind),
        ("autocomplete", fill),
        ("required", ""),
    ];
    tag(
        "label",
        &[],
        vec![Element::text(label), tag("input", &attributes, Vec::new())],
    )
}

fn button_form(action: &str, button: &str, mut fields: Vec<Element>) -> Element {
    fields.push(tag("button", &[("type", "submit")], vec![Element::text(button)]));
    tag("form", &[("method", "post"), ("action", action)], fields)
}

fn page(status: u16, body: Vec<Element>) -> Response {
    let style = tag(
        "link",
        &[("rel", "stylesheet"), ("href", "/static/style.css")],
        Vec::new(),
    );
    let charset = tag("meta", &[("charset", "utf-8")], Vec::new());
    let narrow = [
        ("name", "viewport"),
        ("content", "width=device-width, initial-scale=1"),
    ];
    let narrow = tag("meta", &narrow, Vec::new());
    let head = tag(
        "head",
        &[],
        vec![charset, narrow, text("title", "Notes"), style],
    );
    let main = tag("main", &[], body);
    let body = tag("body", &[], vec![text("h1", "Notes"), main]);
    let html = tag("html", &[("lang", "en")], vec![head, body]);
    Response::html(
        status,
        &format!("<!DOCTYPE html>{}", render_to_string(&html)),
    )
}

/// A short answer with a way back.
fn said(status: u16, words: &str) -> Response {
    page(
        status,
        vec![text("p", words), tag("a", &[("href", "/")], vec![Element::text("Back to the start")])],
    )
}

fn failed() -> Response {
    said(500, "Unable to do that. Try again.")
}

fn go_home() -> Response {
    Response::redirect(303, "/").unwrap_or_else(|_| failed())
}

// ---- who is asking ----

fn session_id(call: &Call) -> Option<String> {
    Cookies::from_request(call.request)
        .get("sid")
        .map(str::to_string)
}

/// The account that is signed in, from the session that the cookie names.
fn account(app: &App, call: &Call) -> Option<i64> {
    app.sessions
        .get(&session_id(call)?, now())?
        .user
        .parse()
        .ok()
}

fn field(call: &Call, name: &str) -> Option<String> {
    let fields = form::parse(call.body, &form::Limits::default()).ok()?;
    form::get(&fields, name).map(str::to_string)
}

// ---- handlers ----

fn home(app: &App, call: &Call) -> Response {
    let Some(owner) = account(app, call) else {
        let sign_in = vec![
            input("Name", "name", "text", "username"),
            input("Password", "password", "password", "current-password"),
        ];
        let sign_up = vec![
            input("Name (a–z, 0–9, _ or -)", "name", "text", "username"),
            input("Password (8 or more characters)", "password", "password", "new-password"),
        ];
        let forms =
            vec![button_form("/login", "Sign in", sign_in), button_form("/signup", "Sign up", sign_up)];
        return page(200, forms);
    };
    let query = "SELECT id, text FROM note WHERE owner = ? ORDER BY id";
    let Ok(found) = app.db().execute(query, &[Value::Int(owner)]) else {
        return failed();
    };
    let notes = found.rows.iter().filter_map(|row| match row.as_slice() {
        [Value::Int(id), Value::Text(words)] => {
            let link = tag(
                "a",
                &[("href", &format!("/notes/{id}"))],
                vec![Element::text(words)],
            );
            Some(tag("li", &[], vec![link]))
        }
        _ => None,
    });
    let add = button_form(
        "/notes",
        "Add note",
        vec![input("Note", "text", "text", "off")],
    );
    let out = button_form("/logout", "Sign out", Vec::new());
    let notes: Vec<Element> = notes.collect();
    let list = if notes.is_empty() {
        text("p", "No notes yet.")
    } else {
        tag("ul", &[], notes)
    };
    page(200, vec![list, add, out])
}

fn sign_up(app: &App, call: &Call) -> Response {
    let (Some(name), Some(password)) = (field(call, "name"), field(call, "password")) else {
        return said(400, "Enter a name and a password.");
    };
    let plain = name
        .bytes()
        .all(|b| matches!(b, b'a'..=b'z' | b'0'..=b'9' | b'_' | b'-'));
    if !(3..=32).contains(&name.len()) || !plain {
        return said(
            400,
            "Choose a name of 3 to 32 characters: a–z, 0–9, _ or -.",
        );
    }
    if password.len() < 8 {
        return said(400, "Choose a password with at least 8 characters.");
    }
    let Ok(salt) = crypto::random::array::<16>() else {
        return failed()
    };
    let Ok(stored) = password::hash(password.as_bytes(), &salt, app.iterations) else {
        return said(400, "Choose a shorter password.");
    };
    let row = [Value::Text(name), Value::Text(stored)];
    let insert = "INSERT INTO account (name, password) VALUES (?, ?)";
    match app.db().execute(insert, &row) {
        Ok(_) => said(201, "Account created. Sign in to continue."),
        Err(db::Error::KeyTaken { .. }) => said(409, "That name is taken. Choose another one."),
        Err(_) => failed(),
    }
}

fn sign_in(app: &App, call: &Call) -> Response {
    let (Some(name), Some(password)) = (field(call, "name"), field(call, "password")) else {
        return said(400, "Enter a name and a password.");
    };
    let query = "SELECT id, password FROM account WHERE name = ?";
    let Ok(found) = app.db().execute(query, &[Value::Text(name)]) else {
        return failed()
    };
    let (id, stored) = match found.rows.first().map(Vec::as_slice) {
        Some([Value::Int(id), Value::Text(stored)]) => (Some(*id), stored.clone()),
        _ => (None, app.nobody.clone()),
    };
    let right = matches!(password::verify(password.as_bytes(), &stored, app.iterations), Ok(true));
    let (Some(id), true) = (id, right) else {
        return said(401, "Wrong name or password.")
    };
    let Ok(session) = app.sessions.create(&id.to_string(), now(), SESSION) else {
        return failed()
    };
    let cookie = SetCookie::new("sid", &session)
        .max_age(SESSION)
        .secure(SECURE_COOKIE);
    cookie.add_to(go_home()).unwrap_or_else(|_| failed())
}

fn sign_out(app: &App, call: &Call) -> Response {
    if let Some(session) = session_id(call) {
        app.sessions.delete(&session);
    }
    let cookie = SetCookie::delete("sid").secure(SECURE_COOKIE);
    cookie.add_to(go_home()).unwrap_or_else(|_| failed())
}

fn add_note(app: &App, call: &Call) -> Response {
    let Some(owner) = account(app, call) else {
        return said(401, "Sign in to see your notes.")
    };
    let Some(words) = field(call, "text").filter(|words| (1..=500).contains(&words.chars().count()))
    else {
        return said(400, "Write a note of 1 to 500 characters.");
    };
    let row = [Value::Int(owner), Value::Text(words)];
    match app
        .db()
        .execute("INSERT INTO note (owner, text) VALUES (?, ?)", &row)
    {
        Ok(_) => go_home(),
        Err(_) => failed(),
    }
}

/// One note. Another account's note is answered like one that is not there.
fn show_note(app: &App, call: &Call) -> Response {
    let Some(owner) = account(app, call) else {
        return said(401, "Sign in to see your notes.")
    };
    let Some(Ok(id)) = call.param("id").map(str::parse::<i64>) else {
        return said(404, "Note not found.")
    };
    let keys = [Value::Int(id), Value::Int(owner)];
    let query = "SELECT text FROM note WHERE id = ? AND owner = ?";
    let Ok(found) = app.db().execute(query, &keys) else {
        return failed();
    };
    match found.rows.first().map(Vec::as_slice) {
        Some([Value::Text(words)]) => said(200, words),
        _ => said(404, "Note not found."),
    }
}

// ---- the program ----

fn app(database: &Path, iterations: u32) -> Result<Arc<App>, String> {
    let mut db = Database::open(database).map_err(|e| e.to_string())?;
    let account = "CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, \
                   password TEXT NOT NULL)";
    let note =
        "CREATE TABLE IF NOT EXISTS note (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, text TEXT NOT NULL)";
    for table in [account, note] {
        db.execute(table, &[]).map_err(|e| e.to_string())?;
    }
    let salt = crypto::random::array::<16>().map_err(|e| e.to_string())?;
    let nobody = password::hash(b"nobody has this password", &salt, iterations).map_err(
        |e| format!("{e:?}"),
    )?;
    Ok(Arc::new(App {
        db: Mutex::new(db),
        sessions: Memory::new(10_000),
        iterations,
        nobody,
    }))
}

fn router(app: Arc<App>, assets: &Path) -> Result<Router<Handler>, String> {
    let files = Files::new(assets, "/static").map_err(|e| format!("{e:?}"))?;
    let routes = files
        .mount(Router::new())
        .route("GET", "/", server::with(&app, home))
        .route("POST", "/signup", server::with(&app, sign_up))
        .route("POST", "/login", server::with(&app, sign_in))
        .route("POST", "/logout", server::with(&app, sign_out))
        .route("POST", "/notes", server::with(&app, add_note))
        .route("GET", "/notes/:id", server::with(&app, show_note));
    // Refuses a form that another site's page posts, by the headers that the browser sets.
    let same_site = csrf::Config::new().build().map_err(|e| format!("{e:?}"))?;
    Ok(Stack::new().layer(same_site).router(routes))
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // Before any thread is started: see `server::hold_stop`.
    let stop = server::hold_stop()?;
    let router = router(
        app(Path::new("notes.db"), password::RECOMMENDED_ITERATIONS)?,
        Path::new("static"),
    )?;
    let server = Server::new(TcpListener::bind("127.0.0.1:8080")?)?;
    let stopper = server.stopper();
    // On Ctrl+C or SIGTERM: no new connection, and 10 seconds for the requests that run.
    let stopping = std::thread::spawn(move || {
        stopper.stop_after(
            move || stop.wait(),
            Duration::ZERO,
            Duration::from_secs(10),
            || (),
        )
    });
    server.serve(router)?;
    let _ = stopping.join();
    Ok(())
}

#[cfg(test)]
mod tests;
