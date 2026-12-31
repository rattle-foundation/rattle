//! The sessions and the socket loop.
//!
//! Owns: `Live`, the map from session id to a running app, and what one
//! connection does with it, from the hello to the close.
//! Never absorbs: the frame format (`ui_web`) and the WebSocket protocol
//! (`ws`).

use crate::id;
use http::origin::{is_this_site, needs_https};
use http::request::Request;
use http::response::{Response, Wire};
use json::{quote, Value};
use server::{Call, Handler};
use std::cell::Cell;
use std::collections::HashMap;
use std::io::{self, ErrorKind, Read, Write};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};
use ui_state::events::Event;
use ui_state::runtime::{App, Runtime};
use ws::blocking::Socket;
use ws::close::CloseCode;
use ws::connection::Connection;
use ws::decode::{Limits, Message};
use ws::handshake::{accept, Refusal};

/// The most sessions kept at once, connected or waiting to come back.
pub const MAX_SESSIONS: usize = 10_000;
/// How long a session whose connection dropped waits for it to come back.
pub const KEEP: Duration = Duration::from_secs(5 * 60);
/// The largest message a browser may send: an event, with an input's value.
pub const MAX_MESSAGE: usize = 64 * 1024;

/// What a connection is told whose session another one holds now. `live.js` then asks for that session again.
const MOVED: &str = "the session moved";

/// A server-driven app: its sessions and how to start a new one.
pub struct Live<A: App> {
    start: Box<dyn Fn() -> A::State + Send + Sync>,
    keep: Duration,
    max: usize,
    /// Browsers reach the app over TLS.
    over_tls: bool,
    /// Browsers reach the app over plain HTTP.
    plain_http: bool,
    /// Locked for a look-up alone, never while an app's code runs or while
    /// waiting for a session: one visitor's slow handler holds up nobody else.
    sessions: Mutex<HashMap<String, Kept<A>>>,
    /// Numbers the connections, so a session knows which one holds it.
    connections: AtomicU64,
}

/// A running app.
struct Session<A: App> {
    runtime: Runtime<A>,
    /// How many frames the session has sent: an event names the one it saw.
    seq: u32,
}

/// A session as the map keeps it.
struct Kept<A: App> {
    session: Arc<Mutex<Session<A>>>,
    /// The connection that holds the session.
    owner: u64,
    /// When that connection dropped, if it did.
    left: Option<Instant>,
}

/// What the hello of a connection comes to.
enum Opened {
    /// The session's id and the first frame.
    Session(String, String),
    /// Another connection took the session over while this one waited for it.
    Moved,
    Full,
    /// The system gave no random bytes to make an id from.
    NoId,
}

/// What one message from the browser comes to.
enum Step {
    Send(String),
    Ignore,
    /// The session is gone, or another connection holds it now.
    Gone,
}

impl<A> Live<A>
where
    A: App + 'static,
    A::State: Send,
{
    /// An app whose sessions each start with `start()`.
    pub fn new(start: impl Fn() -> A::State + Send + Sync + 'static) -> Live<A> {
        Live { start: Box::new(start), keep: KEEP, max: MAX_SESSIONS, over_tls: false, plain_http: false, sessions: Mutex::new(HashMap::new()), connections: AtomicU64::new(0) }
    }

    /// Keep a dropped session for `keep`, and hold at most `max` at once.
    pub fn limits(mut self, keep: Duration, max: usize) -> Live<A> {
        self.keep = keep;
        self.max = max;
        self
    }

    /// Say that browsers reach the app over TLS (served with `https`, or
    /// behind a proxy that ends it): a socket then takes no `http://`
    /// origin. Without this and without [`Live::plain_http`], an `http://`
    /// origin is taken only for a loopback host (`localhost`, `127.0.0.1`,
    /// `[::1]`) or with a `Sec-Fetch-Site` of `same-origin` or `none`.
    pub fn over_tls(mut self) -> Live<A> {
        self.over_tls = true;
        self
    }

    /// Say that browsers reach the app over plain HTTP under another name
    /// than a loopback one: a socket then takes its `http://` origin.
    /// [`Live::over_tls`] wins over it.
    pub fn plain_http(mut self) -> Live<A> {
        self.plain_http = true;
        self
    }

    /// How many sessions are kept now.
    pub fn sessions(&self) -> usize {
        lock(&self.sessions).len()
    }

    /// The handler for the socket's route: `.route("GET", "/live", live.handler())`.
    pub fn handler(self: &Arc<Self>) -> Handler {
        let live = Arc::clone(self);
        Box::new(move |call: &Call| live.answer(call))
    }

    fn answer(self: &Arc<Self>, call: &Call) -> Response {
        // A page of another site could open the socket in a visitor's
        // browser, with the visitor's cookies.
        if from_elsewhere(call.request, self.over_tls, self.plain_http) {
            // (refused only for the default about plain HTTP: say what to do)
            let why = if from_elsewhere(call.request, false, true) || self.over_tls {
                "a socket from a page of another site"
            } else {
                "a socket over plain HTTP: if this app is meant to be reached that way, see Live::plain_http"
            };
            return Response::text(403, why);
        }
        let handshake = match accept(call.request, &[]) {
            Ok(handshake) => handshake,
            Err(Refusal::Version) => return Response::text(426, "this server speaks WebSocket version 13"),
            Err(_) => return Response::text(400, "not a WebSocket handshake"),
        };
        let live = Arc::clone(self);
        handshake.response().switching(move |stream, early| {
            let stream = Awaited { stream, until: Cell::new(Some(Instant::now() + server::TIMEOUT)) };
            let mut socket = Socket::new(stream, Connection::server(Limits::new(MAX_MESSAGE)), early);
            let Some(hello) = greet(&mut socket) else { return };
            socket.get_ref().arrived();
            live.run(&mut socket, &hello, crypto::random::array::<16>);
        })
    }

    /// Runs one connection: the hello, then events until it closes. It waits for the hello as long as the stream
    /// does; [`Live::handler`] gives it `server::TIMEOUT`.
    pub fn drive<S: Read + Write>(&self, socket: &mut Socket<S>) {
        self.drive_with(socket, crypto::random::array::<16>)
    }

    /// The steps of `drive`, so that a test can pass a random source that fails.
    pub(crate) fn drive_with<S: Read + Write>(&self, socket: &mut Socket<S>, random: id::Random) {
        if let Some(hello) = greet(socket) {
            self.run(socket, &hello, random);
        }
    }

    /// The connection from its hello on.
    fn run<S: Read + Write>(&self, socket: &mut Socket<S>, hello: &str, random: id::Random) {
        let owner = self.connections.fetch_add(1, Ordering::Relaxed);
        let asked = json::decode(hello).ok().and_then(|v| v.get("session").and_then(Value::as_str).map(str::to_owned));
        let (id, first) = match self.open(asked.as_deref(), owner, random) {
            Opened::Session(id, first) => (id, first),
            Opened::Moved => {
                let _ = socket.close(CloseCode::NORMAL, MOVED);
                return;
            }
            Opened::Full => {
                let _ = socket.close(CloseCode::new(1013).unwrap_or(CloseCode::INTERNAL_ERROR), "too many sessions");
                return;
            }
            Opened::NoId => {
                let _ = socket.close(CloseCode::INTERNAL_ERROR, "no session can be made");
                return;
            }
        };
        if socket.send_text(&first).is_ok() {
            loop {
                let data = match socket.recv() {
                    Ok(Some(Message::Binary(data))) => data,
                    Ok(Some(Message::Text(_))) => continue,
                    Ok(None) | Err(_) => break,
                };
                match self.event(&id, owner, &data) {
                    Step::Send(frame) => {
                        if socket.send_text(&frame).is_err() {
                            break;
                        }
                    }
                    Step::Ignore => {}
                    Step::Gone => {
                        let _ = socket.close(CloseCode::NORMAL, MOVED);
                        return;
                    }
                }
            }
        }
        self.leave(&id, owner);
    }

    /// The session `asked` for if it is still kept, now held by `owner`, or
    /// a new one if there is room.
    fn open(&self, asked: Option<&str>, owner: u64, random: id::Random) -> Opened {
        if let Some(id) = asked.filter(|id| id::is_id(id))
            && let Some(session) = self.take_over(id, owner)
        {
            // An event of the connection before may still be running.
            let session = lock(&session);
            match self.owner(id) {
                Some(now) if now == owner => return Opened::Session(id.to_owned(), tree_frame(Some(id), &session)),
                // A new session here would lose the visitor's state, and stay behind unused.
                Some(_) => return Opened::Moved,
                // That event's handler panicked, which ended the session.
                None => {}
            }
        }
        if !self.with_sessions(|sessions| self.has_room(sessions)) {
            return Opened::Full;
        }
        let Ok(id) = id::new(random) else { return Opened::NoId };
        let session = Session { runtime: Runtime::new((self.start)()), seq: 0 };
        let frame = tree_frame(Some(&id), &session);
        let mut new = Some(Kept { session: Arc::new(Mutex::new(session)), owner, left: None });
        // Others may have come while this one started.
        let (has_room, gone) = self.with_sessions(|sessions| {
            let has_room = self.has_room(sessions);
            let mut gone = None;
            if has_room && let Some(new) = new.take() {
                // Full, so the one that has waited longest for its connection makes way.
                if sessions.len() >= self.max {
                    let longest = sessions.iter().filter_map(|(id, s)| Some((s.left?, id))).min().map(|(_, id)| id.clone());
                    gone = longest.and_then(|id| sessions.remove(&id));
                }
                sessions.insert(id.clone(), new);
            }
            (has_room, gone)
        });
        discard(gone);
        if has_room { Opened::Session(id, frame) } else { Opened::Full }
    }

    /// Whether one more fits. A session that nobody is connected to is no reason to turn a
    /// visitor away: else whoever connects and drops `max` times would hold every place.
    fn has_room(&self, sessions: &HashMap<String, Kept<A>>) -> bool {
        sessions.len() < self.max || sessions.values().any(|s| s.left.is_some())
    }

    /// Runs `with` on the sessions, once those kept too long are out of the map.
    fn with_sessions<T>(&self, with: impl FnOnce(&mut HashMap<String, Kept<A>>) -> T) -> T {
        let now = Instant::now();
        let is_old = |s: &Kept<A>| s.left.is_some_and(|left| now.duration_since(left) >= self.keep);
        let mut sessions = lock(&self.sessions);
        let old: Vec<Kept<A>> = sessions.extract_if(|_, s| is_old(s)).map(|(_, s)| s).collect();
        let result = with(&mut sessions);
        drop(sessions);
        for kept in old {
            discard(Some(kept));
        }
        result
    }

    /// The session `id`, if it is still kept, now held by `owner`.
    fn take_over(&self, id: &str, owner: u64) -> Option<Arc<Mutex<Session<A>>>> {
        self.with_sessions(|sessions| {
            let kept = sessions.get_mut(id)?;
            kept.owner = owner;
            kept.left = None;
            Some(Arc::clone(&kept.session))
        })
    }

    /// Which connection holds the session, if it is still there.
    fn owner(&self, id: &str) -> Option<u64> {
        lock(&self.sessions).get(id).map(|s| s.owner)
    }

    fn event(&self, id: &str, owner: u64, data: &[u8]) -> Step {
        let held = lock(&self.sessions).get(id).map(|s| Arc::clone(&s.session));
        let Some(session) = held else { return Step::Gone };
        let mut session = lock(&session);
        // Asked only now: it may have moved, or ended, while this waited for its turn.
        if self.owner(id) != Some(owner) {
            return Step::Gone;
        }
        let Some((seen, frame)) = data.split_first_chunk::<4>() else { return Step::Ignore };
        let Some((path, event)) = ui_web::event(frame) else { return Step::Ignore };
        // `live.js` sends none of these: somebody made it up.
        if matches!(event, Event::Custom { .. }) {
            return Step::Ignore;
        }
        // The path was found in a tree older than the server's: send the
        // whole tree rather than run the event on the wrong element.
        if u32::from_le_bytes(*seen) != session.seq {
            return Step::Send(tree_frame(None, &session));
        }
        let Ok(result) = catch_unwind(AssertUnwindSafe(|| session.runtime.event_at(&path, event))) else {
            // A handler panicked: the state may be half changed, so the
            // session ends rather than go on from it.
            lock(&self.sessions).remove(id);
            return Step::Gone;
        };
        session.seq = session.seq.wrapping_add(1);
        match result.patches {
            Ok(patches) => {
                let (stop, prevent) = (result.control.propagation_stopped(), result.control.default_prevented());
                let mut frame =
                    format!(r#"{{"seq":{},"stop":{stop},"prevent":{prevent},"patches":"#, session.seq);
                ui_web::list(&patches, &mut frame, ui_web::patch);
                frame.push('}');
                Step::Send(frame)
            }
            // The tree shown did not change, but the browser's view of it
            // is the one that counts: send it whole.
            Err(_) => Step::Send(tree_frame(None, &session)),
        }
    }

    /// The connection `owner` dropped: keep its session for `keep`.
    fn leave(&self, id: &str, owner: u64) {
        if let Some(session) = lock(&self.sessions).get_mut(id).filter(|s| s.owner == owner) {
            session.left = Some(Instant::now());
        }
    }
}

/// The first message of a connection, if it is a text.
fn greet<S: Read + Write>(socket: &mut Socket<S>) -> Option<String> {
    match socket.recv() {
        Ok(Some(Message::Text(hello))) => Some(hello),
        _ => None,
    }
}

/// The stream of a socket. Until the hello is there, `until` bounds the whole wait for it, and not each read
/// alone: a peer that sends nothing, or a byte now and then, would else hold one of the server's `MAX_UPGRADED`
/// places for as long as it likes.
struct Awaited {
    stream: Box<dyn Wire>,
    until: Cell<Option<Instant>>,
}

impl Awaited {
    /// The hello came: from here on the peer may be quiet as long as it likes.
    fn arrived(&self) {
        self.until.set(None);
        let _ = self.stream.set_read_timeout(None);
    }
}

impl Read for Awaited {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if let Some(until) = self.until.get() {
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err(io::Error::new(ErrorKind::TimedOut, "no hello came in time"));
            }
            self.stream.set_read_timeout(Some(left))?;
        }
        self.stream.read(buf)
    }
}

impl Write for Awaited {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.stream.write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.stream.flush()
    }
}

/// Drops a session that is out of the map. That runs the app's code, so call this with the map not
/// locked; a panic there is no reason to end the connection that came by, which may hold a session by now.
fn discard<A: App>(kept: Option<Kept<A>>) {
    let _ = catch_unwind(AssertUnwindSafe(|| drop(kept)));
}

fn tree_frame<A: App>(id: Option<&str>, session: &Session<A>) -> String {
    let mut frame = String::from("{");
    if let Some(id) = id {
        frame.push_str("\"session\":");
        quote(id, &mut frame);
        frame.push(',');
    }
    frame.push_str(&format!(r#""seq":{},"tree":"#, session.seq));
    ui_web::tree(session.runtime.shown(), &mut frame);
    frame.push('}');
    frame
}

/// Whether the browser says the page that opened the socket is of
/// another site: a `Sec-Fetch-Site` that is neither `same-origin` nor
/// `none`, or an `Origin` whose host and port are not this `Host`, or,
/// where only `https://` is taken (see [`Live::over_tls`]), that is not.
fn from_elsewhere(request: &Request, over_tls: bool, plain_http: bool) -> bool {
    let site = request.header("sec-fetch-site");
    if site.is_some_and(|site| !matches!(site.trim(), "same-origin" | "none")) {
        return true;
    }
    let Some(origin) = request.header("origin") else { return false };
    let by_default = !plain_http && needs_https(request.header("host"), site);
    !request.header("host").is_some_and(|host| is_this_site(origin, host, over_tls || by_default))
}

/// The sessions, even after a panic elsewhere: a session a panic could
/// have left half changed is removed under `catch_unwind`, not here.
fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}
