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

fn log_out(app: &App, _: &Ctx, call: &Call) -> Response {
    if cross_site(app, call) {
        return Response::text(403, "cross-site request");
    }
    let gone = SetCookie::delete(app.cookie_name()).secure(app.settings.secure).add_to(redirect("/"));
    gone.unwrap_or_else(|_| server_error())
}

#[cfg(test)]
mod tests;
