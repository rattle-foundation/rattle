//! HTTP/2 over cleartext with prior knowledge (RFC 9113 section 3.3), on the
//! same port as HTTP/1.1. `sniff` looks at the first 24 bytes of a
//! connection: the client preface means HTTP/2, anything else is HTTP/1.1
//! and is parsed as before. `serve` then runs one `http2::conn::Connection`
//! over the stream and hands each request to the same router and handler
//! that HTTP/1.1 uses, so a handler cannot tell which version it serves.
//!
//! The model is the simplest correct one. Streams are received side by
//! side (up to `MAX_STREAMS` open at once) but a connection answers them one
//! at a time, on its own thread, in the order they are complete: a slow
//! handler holds up the other streams of its connection, never another
//! connection. While a response waits for the client's flow-control window,
//! the connection keeps reading frames, so a WINDOW_UPDATE, a PING or a
//! reset is seen at once.
//!
//! What a request is made of (sections 8.2 and 8.3): a field name with an
//! upper-case letter, a connection-specific field (`connection`,
//! `keep-alive`, `proxy-connection`, `transfer-encoding`, `upgrade`, or `te`
//! with anything but `trailers`), a pseudo-field after a regular one or
//! twice, a missing `:method`, `:scheme` or `:path`, a `:path` that is not an
//! absolute path, a value that has a NUL, CR or LF or starts or ends with
//! blank, an `:authority` that is not a host, a `host` that differs from it, or a
//! `content-length` that the body does not match makes the request
//! malformed, and it is reset with PROTOCOL_ERROR (the handler never runs).
//! `:authority` becomes `Host`, several `cookie` fields become one joined by
//! `; `, `CONNECT` is answered 501, and more than `MAX_HEADERS` fields 431.
//! A body over `MAX_BODY` is answered 413 and the rest of the request is
//! stopped with RST_STREAM NO_ERROR (section 8.1). Trailers are dropped.
//!
//! What a response is made of: the status and the fields in lower case
//! without the connection-specific ones, `content-length` where the length
//! is known, the body in DATA frames within the client's windows. A status
//! under 200 becomes a 501 (HTTP/2 has no upgrade, and an interim answer can't
//! be the last one). A streamed body that fails,
//! or is not as long as it promised, ends the stream with RST_STREAM
//! INTERNAL_ERROR, never with END_STREAM, so the client sees a cut body, never
//! a wrong one that looks whole. A handler that panics gets 500 and the
//! connection goes on.
//!
//! A connection ends with GOAWAY when the client breaks the protocol, when
//! the server stops, after `life.timeout` with no request in progress, and
//! after twice that with none complete. A request that is not complete within
//! `life.timeout` of its first frame is reset with CANCEL. A client that takes
//! less than `MIN_RATE` bytes a second of an answer on average, once it has
//! kept the server waiting for `life.timeout`, ends the connection, however
//! often it takes a little and however many pieces the answer has. What it took
//! before does not buy it more than that: one that goes silent is waited for as
//! long after a large part of an answer as after none.

use crate::{before_read, pull, put, Call, Handler, Life, IDLE_TICK, MAX_BODY};
use http::request::{Request, MAX_HEADERS};
use http::response::Response;
use http::router::{Found, Router};
use http2::conn::{Config, Connection, Event};
use http2::frame::{ErrorCode, FrameError, PREFACE};
use http2::hpack::Header;
use http2::stream::State;
use std::collections::{BTreeMap, VecDeque};
use std::io::{self, ErrorKind, Read, Write};
use std::net::{IpAddr, Ipv6Addr, SocketAddr};
use std::panic::AssertUnwindSafe;
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// What the request bodies of all HTTP/2 connections may hold together. One address gets about half, so this has
/// to be twice the largest body for a request of that size to get in.
pub(crate) fn most_bodies(max_body: usize) -> usize {
    crate::MAX_ASYNC_BODIES.max(max_body.saturating_mul(2))
}

/// How many streams a client may have open on one connection. Each may hold a
/// body of up to `MAX_BODY`, so this bounds what one connection can make the
/// server keep.
pub const MAX_STREAMS: u32 = 16;

/// The most of a body that is written before the time it took is looked at.
const PART: usize = 64 * 1024;

/// How many bytes are parsed before what they say is looked at.
const PIECE: usize = 1024;

/// What the first bytes of a connection say.
#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Sniff {
    /// The whole client preface is in the buffer.
    Http2,
    /// Something else is: parse it as HTTP/1.1.
    Http1,
    /// The client left, or sat idle, before it sent a byte.
    Idle,
}

/// Reads until the first bytes of the connection show whether it is HTTP/2:
/// it is only when all 24 bytes of the preface are there. A byte that
/// differs ends the wait, so a short HTTP/1.1 request is never held back.
/// What was read stays in `buffer`, for whichever parser comes next. The wait
/// for the first byte is the one `answer` has (a tick to look at a stop,
/// `TIMEOUT` of idling), and a preface that dribbles in is a request that
/// must be complete within `life.timeout` of its first byte.
pub(crate) fn sniff(stream: &mut impl Read, life: &Life, buffer: &mut Vec<u8>) -> io::Result<Sniff> {
    let mut chunk = [0u8; 4096];
    let idle_since = Instant::now();
    let mut deadline = None;
    if buffer.is_empty() {
        if let Some(set) = life.set_timeout {
            set(IDLE_TICK);
        }
    }
    loop {
        let n = buffer.len().min(PREFACE.len());
        if buffer[..n] != PREFACE[..n] {
            return Ok(Sniff::Http1);
        }
        if n == PREFACE.len() {
            return Ok(Sniff::Http2);
        }
        if !buffer.is_empty() {
            before_read(life, deadline)?;
        }
        let n = match stream.read(&mut chunk) {
            Ok(n) => n,
            Err(e) if buffer.is_empty() && matches!(e.kind(), ErrorKind::TimedOut | ErrorKind::WouldBlock | ErrorKind::Interrupted) => {
                let again = life.set_timeout.is_some() || e.kind() == ErrorKind::Interrupted;
                if again && !life.stopping.load(Ordering::SeqCst) && idle_since.elapsed() < life.timeout {
                    continue;
                }
                0
            }
            Err(e) if e.kind() == ErrorKind::Interrupted => continue, // by a signal: `before_read` looks at the deadline
            Err(e) => return Err(e),
        };
        match (n, buffer.is_empty()) {
            (0, true) => return Ok(Sniff::Idle),
            // Cut off inside the preface: `answer` finds what is left to say.
            (0, false) => return Ok(Sniff::Http1),
            (_, true) => deadline = Instant::now().checked_add(life.timeout),
            _ => {}
        }
        buffer.extend_from_slice(&chunk[..n]);
    }
}

/// The bytes of request bodies that many connections hold together, and how many of them each address holds.
#[derive(Default)]
pub(crate) struct Bodies(Mutex<(usize, BTreeMap<IpAddr, usize>)>);

/// Whom `peer` counts as: its address, an IPv4 one also when it comes over IPv6, and of an IPv6 one the first
/// 64 bits, since one host has all the rest to choose from.
pub(crate) fn address_of(peer: Option<SocketAddr>) -> IpAddr {
    match peer.map(|peer| peer.ip().to_canonical()) {
        Some(IpAddr::V6(ip)) => IpAddr::V6(Ipv6Addr::from(u128::from(ip) & !u128::from(u64::MAX))),
        Some(ip) => ip,
        None => IpAddr::V6(Ipv6Addr::UNSPECIFIED),
    }
}

impl Bodies {
    /// A count for the bytes of one request from `peer`.
    pub(crate) fn charge(self: &Arc<Self>, peer: Option<SocketAddr>) -> Charge {
        Charge { bodies: Arc::clone(self), address: address_of(peer), bytes: 0 }
    }
}

/// Bytes of one request's body that count in `Bodies`, given back when dropped.
pub(crate) struct Charge {
    bodies: Arc<Bodies>,
    address: IpAddr,
    bytes: usize,
}

impl Charge {
    /// Counts `more`, unless its address would then hold more than stays free of `most`: so one address gets half
    /// of the bound at most, a second one half of the rest, and none of a few takes what all the others need.
    pub(crate) fn add(&mut self, more: usize, most: usize) -> bool {
        let mut held = self.bodies.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let total = held.0.saturating_add(more);
        let own = held.1.get(&self.address).copied().unwrap_or(0).saturating_add(more);
        if total > most || own > most - total {
            return false;
        }
        held.0 = total;
        held.1.insert(self.address, own);
        self.bytes += more;
        true
    }
}

impl Drop for Charge {
    fn drop(&mut self) {
        let mut held = self.bodies.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        held.0 -= self.bytes;
        let own = held.1.get(&self.address).map_or(0, |own| own - self.bytes);
        if own == 0 {
            held.1.remove(&self.address);
        } else {
            held.1.insert(self.address, own);
        }
    }
}

/// A request whose end has not come yet.
struct Open {
    request: Request,
    /// What `content-length` promised.
    declared: Option<usize>,
    body: Vec<u8>,
    charge: Option<Charge>,
    since: Instant,
}

/// What to do next on the connection.
pub(crate) enum Task {
    /// Call the handler.
    Run { stream: u32, request: Request, body: Vec<u8>, charge: Option<Charge> },
    /// Send this answer. `stop_body` is set while the client may still send
    /// the request's body: it is stopped after the answer (section 8.1).
    Send { stream: u32, response: Response, head: bool, stop_body: bool },
}

impl Task {
    fn stream(&self) -> u32 {
        match self {
            Task::Run { stream, .. } | Task::Send { stream, .. } => *stream,
        }
    }
}

/// Why a request was not taken.
enum Bad {
    /// Malformed (section 8.1.1): reset with PROTOCOL_ERROR.
    Malformed,
    /// Answered with this response.
    Answer(Response),
}

/// The state of one HTTP/2 connection with no socket and no clock of its own: what `serve` drives over a blocking
/// stream. Bytes go in with `receive` and out with `output`; what there is to do comes out of `next`; a response is
/// begun with `start` and its body goes out with `push`, as far as the client's windows allow.
pub(crate) struct H2 {
    conn: Connection,
    open: BTreeMap<u32, Open>,
    todo: VecDeque<Task>,
    /// The client sent GOAWAY: no new request will come.
    peer_gone: bool,
    /// We sent GOAWAY and finish what is in hand: a new request is refused.
    draining: bool,
    /// How many streams were reset, by either side.
    resets: usize,
    /// The largest request body (`Server::max_body`).
    pub(crate) max_body: usize,
    /// The bound that request bodies count against, and what it allows in all.
    bodies: Option<(Arc<Bodies>, Option<SocketAddr>, usize)>,
}

struct Session<'a, S> {
    h2: H2,
    stream: &'a mut S,
    router: &'a Router<Handler>,
    life: &'a Life<'a>,
    eof: bool,
    /// The last time an answer ended. (A request that is malformed or never
    /// complete does not count: sent now and then, it would hold the
    /// connection for ever.)
    active: Instant,
}

/// The part of a response's body that is still to be sent.
pub(crate) struct Outgoing {
    stream: u32,
    /// The piece that is being sent, and how much of it has gone.
    data: Vec<u8>,
    at: usize,
    /// `data` is the last piece: END_STREAM goes with its last byte.
    last: bool,
    /// There is something to send: the rest of `data`, or the end.
    loaded: bool,
    /// How many bytes the pieces so far had, and what was promised.
    produced: u64,
    promised: Option<u64>,
}

/// What `push` did.
pub(crate) enum Pushed {
    /// The stream or the connection has ended: nothing more goes.
    Gone,
    /// `bytes` were queued. `blocked`: the windows had no room for the rest of the piece. `done`: that was the end.
    Sent { bytes: usize, blocked: bool, done: bool },
}

impl Outgoing {
    /// Whether the next piece of the body is needed before `push` can go on.
    pub(crate) fn needs_piece(&self) -> bool {
        !self.loaded
    }

    /// The next piece of a streamed body, as `pull` gives it. False when the body failed, or is not as long as it
    /// promised: the stream is then to be cut.
    pub(crate) fn give(&mut self, piece: Option<io::Result<Vec<u8>>>) -> bool {
        match piece {
            Some(Ok(piece)) => {
                self.produced += piece.len() as u64;
                if self.promised.is_some_and(|promised| self.produced > promised) {
                    return false;
                }
                // (an empty piece is nothing to send)
                self.loaded = !piece.is_empty();
                (self.data, self.at) = (piece, 0);
                true
            }
            None if !self.promised.is_some_and(|promised| self.produced != promised) => {
                (self.data, self.at, self.last, self.loaded) = (Vec::new(), 0, true, true);
                true
            }
            _ => false,
        }
    }
}

/// `response` as HTTP/2 can send it: it has no 101, and no other status under 200 ends an answer (RFC 9113
/// sections 8.1 and 8.6).
pub(crate) fn sendable(response: Response) -> Response {
    if response.status < 200 {
        Response::text(501, "this connection cannot switch protocols")
    } else {
        response
    }
}

impl H2 {
    pub(crate) fn new() -> H2 {
        let config = Config { max_concurrent_streams: MAX_STREAMS, ..Config::default() };
        let conn = Connection::new(config).expect("the config is in range");
        H2 { conn, open: BTreeMap::new(), todo: VecDeque::new(), peer_gone: false, draining: false, resets: 0, max_body: MAX_BODY, bodies: None }
    }

    /// The bodies of this connection's requests count in `bodies`, for the address of `peer`, until their handler
    /// is done, and one that would take more of `most` than is that address's share is refused.
    pub(crate) fn bound_bodies(&mut self, bodies: Arc<Bodies>, peer: Option<SocketAddr>, most: usize) {
        self.bodies = Some((bodies, peer, most));
    }

    /// Sends GOAWAY and refuses the requests that come after it.
    pub(crate) fn drain(&mut self) {
        self.conn.go_away();
        self.draining = true;
    }

    /// Sends GOAWAY to a client that asks too much.
    pub(crate) fn calm(&mut self) {
        self.conn.go_away_for(ErrorCode::ENHANCE_YOUR_CALM);
        self.draining = true;
    }

    /// How many streams were reset since the connection began.
    pub(crate) fn resets(&self) -> usize {
        self.resets
    }

    /// The next thing to do, unless it is a handler to run and there is no `room` for one.
    pub(crate) fn next_within(&mut self, room: bool) -> Option<Task> {
        match self.todo.front() {
            Some(Task::Run { .. }) if !room => None,
            _ => self.todo.pop_front(),
        }
    }

    /// When the first request that is not complete runs out of its `timeout`.
    pub(crate) fn next_expiry(&self, timeout: Duration) -> Option<Instant> {
        self.open.values().map(|open| open.since).min()?.checked_add(timeout)
    }

    fn reset_stream(&mut self, stream: u32, code: ErrorCode) {
        self.resets += 1;
        self.conn.reset(stream, code);
    }

    /// Bytes to write to the client.
    pub(crate) fn output(&mut self) -> Vec<u8> {
        self.conn.take_output()
    }

    /// The connection failed and sent GOAWAY: write what is left and close.
    pub(crate) fn is_closed(&self) -> bool {
        self.conn.is_closed()
    }

    pub(crate) fn go_away(&mut self) {
        self.conn.go_away();
    }

    /// The next request to run, or answer to send.
    pub(crate) fn next(&mut self) -> Option<Task> {
        self.todo.pop_front()
    }

    /// No request is half received.
    pub(crate) fn quiet(&self) -> bool {
        self.open.is_empty()
    }

    pub(crate) fn peer_gone(&self) -> bool {
        self.peer_gone
    }

    /// Takes what the client sent, a piece at a time, and looks at each thing it did at once. Nothing waits in a
    /// queue, not even while a response waits for window: a request of a few bytes can stand for 64 KB of fields
    /// (HPACK), and one that is reset gives its place to the next, so a queue would have no bound.
    pub(crate) fn receive(&mut self, bytes: &[u8]) -> io::Result<()> {
        for piece in bytes.chunks(PIECE) {
            for event in self.conn.recv(piece) {
                self.take(event)?;
            }
        }
        Ok(())
    }

    /// Resets the streams whose request is not complete in `timeout`.
    pub(crate) fn expire(&mut self, timeout: Duration) {
        let late: Vec<u32> = self.open.iter().filter(|(_, open)| open.since.elapsed() >= timeout).map(|(id, _)| *id).collect();
        for id in late {
            self.open.remove(&id);
            self.conn.reset(id, ErrorCode::CANCEL);
        }
    }

    /// The answer was sent while the client may still send the request's body: it is stopped (section 8.1).
    pub(crate) fn stop_body(&mut self, stream: u32) {
        if self.conn.state(stream) == State::HalfClosedLocal {
            self.conn.reset(stream, ErrorCode::NO_ERROR);
        }
    }

    /// Resets a stream that is given up.
    pub(crate) fn cancel(&mut self, stream: u32, code: ErrorCode) {
        self.conn.reset(stream, code);
    }

    /// Cuts an answer whose body failed, so that the client never takes it for a whole one.
    pub(crate) fn cut(&mut self, stream: u32) {
        if self.live(stream) {
            self.conn.reset(stream, ErrorCode::INTERNAL_ERROR);
        }
    }

    /// Whether the server may still send on `stream`.
    pub(crate) fn live(&self, stream: u32) -> bool {
        matches!(self.conn.state(stream), State::Open | State::HalfClosedRemote)
    }

    /// Queues the head of `response` (which is `sendable`, and whose first piece, if it is streamed, did not fail).
    /// Returns what of its body is still to go: none when there is none, or when the client has reset the stream on
    /// the way, which is then dropped without a word.
    pub(crate) fn start(&mut self, stream: u32, response: &mut Response, head: bool) -> io::Result<Option<Outgoing>> {
        // Here for both modes: every answer of HTTP/2 goes this way.
        *response = crate::dated(std::mem::replace(response, Response::new(200)));
        let streamed = response.is_streamed();
        let has_body = !head && response.has_body();
        let mut fields = vec![Header::new(b":status", response.status.to_string().as_bytes())];
        for (name, value) in response.headers() {
            let name = name.to_ascii_lowercase();
            if !CONNECTION_FIELDS.contains(&name.as_str()) {
                fields.push(Header::new(name.as_bytes(), value.as_bytes()));
            }
        }
        let length = if !response.has_body() { None } else if streamed { response.promised_length() } else { Some(response.body.len() as u64) };
        if let Some(length) = length {
            fields.push(Header::new(b"content-length", length.to_string().as_bytes()));
        }
        let bodyless = !has_body || (!streamed && response.body.is_empty());
        match self.conn.send_headers(stream, &fields, bodyless) {
            Ok(()) => {}
            Err(FrameError::Stream(..)) => return Ok(None),
            Err(e) => return Err(broken(e)),
        }
        if bodyless {
            return Ok(None);
        }
        let promised = if streamed { response.promised_length() } else { None };
        let data = if streamed { Vec::new() } else { std::mem::take(&mut response.body) };
        Ok(Some(Outgoing { stream, data, at: 0, last: !streamed, loaded: !streamed, produced: 0, promised }))
    }

    /// Queues at most `most` bytes of the piece in hand, within the client's windows. (Not called while
    /// `needs_piece`.)
    pub(crate) fn push(&mut self, out: &mut Outgoing, most: usize) -> io::Result<Pushed> {
        if !self.live(out.stream) || self.conn.is_closed() {
            return Ok(Pushed::Gone);
        }
        let part = &out.data[out.at..out.data.len().min(out.at + most)];
        let ends = out.at + part.len() == out.data.len();
        let bytes = self.conn.send_data(out.stream, part, out.last && ends).map_err(broken)?;
        let blocked = bytes < part.len();
        out.at += bytes;
        let through = !blocked && ends;
        if through {
            out.loaded = false;
        }
        Ok(Pushed::Sent { bytes, blocked, done: through && out.last })
    }

    /// Looks at one thing the client did.
    fn take(&mut self, event: Event) -> io::Result<()> {
        match event {
            Event::Request { stream, .. } if self.draining => self.reset_stream(stream, ErrorCode::REFUSED_STREAM),
            Event::Request { stream, headers, end_stream } => {
                let head = headers.iter().any(|it| it.name == b":method" && it.value == b"HEAD");
                match request_of(headers) {
                    Err(Bad::Malformed) => self.reset_stream(stream, ErrorCode::PROTOCOL_ERROR),
                    Err(Bad::Answer(response)) => self.todo.push_back(Task::Send { stream, response, head, stop_body: !end_stream }),
                    Ok((_, declared)) if declared.is_some_and(|n| n > self.max_body) => {
                        let response = Response::text(413, "body too large");
                        self.todo.push_back(Task::Send { stream, response, head, stop_body: !end_stream });
                    }
                    Ok((request, declared)) => {
                        let charge = self.bodies.as_ref().map(|(bodies, peer, _)| bodies.charge(*peer));
                        let open = Open { request, declared, body: Vec::new(), charge, since: Instant::now() };
                        if end_stream {
                            self.finish(stream, open);
                        } else {
                            // The client may wait for this before it sends the body (RFC 9110 section 10.1.1).
                            if open.request.expects_continue() {
                                let go_on = [Header::new(b":status", b"100")];
                                self.conn.send_headers(stream, &go_on, false).map_err(broken)?;
                            }
                            self.open.insert(stream, open);
                        }
                    }
                }
            }
            Event::Data { stream, data, end_stream } => {
                // The bytes are taken now, so the client may send more.
                self.conn.release(stream, data.len() as u32).map_err(broken)?;
                let Some(open) = self.open.get_mut(&stream) else { return Ok(()) };
                open.body.extend_from_slice(&data);
                let over = match (open.charge.as_mut(), self.bodies.as_ref()) {
                    (Some(charge), Some(&(.., most))) => !charge.add(data.len(), most),
                    _ => false,
                };
                if over {
                    // (the handler has not run, so the client may send the request again)
                    self.open.remove(&stream);
                    self.reset_stream(stream, ErrorCode::REFUSED_STREAM);
                } else if open.body.len() > self.max_body {
                    let head = open.request.method == "HEAD";
                    self.open.remove(&stream);
                    let response = Response::text(413, "body too large");
                    self.todo.push_back(Task::Send { stream, response, head, stop_body: true });
                } else if open.declared.is_some_and(|n| open.body.len() > n) {
                    self.open.remove(&stream);
                    self.reset_stream(stream, ErrorCode::PROTOCOL_ERROR);
                } else if end_stream {
                    let open = self.open.remove(&stream).expect("found above");
                    self.finish(stream, open);
                }
            }
            // The trailers are dropped, as those of a chunked body are.
            Event::Trailers { stream, headers } => {
                if let Some(open) = self.open.remove(&stream) {
                    if headers.iter().all(is_trailer) {
                        self.finish(stream, open);
                    } else {
                        self.reset_stream(stream, ErrorCode::PROTOCOL_ERROR);
                    }
                }
            }
            Event::Reset { stream, .. } => {
                self.resets += 1;
                self.open.remove(&stream);
                self.todo.retain(|task| task.stream() != stream);
            }
            Event::GoAway { .. } => self.peer_gone = true,
        }
        Ok(())
    }

    /// The request is whole: queue it, if its body is as long as promised.
    fn finish(&mut self, stream: u32, open: Open) {
        if open.declared.is_some_and(|n| n != open.body.len()) {
            self.reset_stream(stream, ErrorCode::PROTOCOL_ERROR);
        } else {
            self.todo.push_back(Task::Run { stream, request: open.request, body: open.body, charge: open.charge });
        }
    }
}

/// Serves the connection to its end. `early` are the bytes already read,
/// which start with the preface (none: the stream gives it). This is the whole
/// of HTTP/2 for a stream that is known to speak it, however that was found
/// out: the sniff of `run`, or `Transport::speaks_http2` (ALPN `h2`).
pub(crate) fn serve(stream: &mut (impl Read + Write), router: &Router<Handler>, life: &Life, early: Vec<u8>) -> io::Result<()> {
    let mut h2 = H2::new();
    h2.max_body = life.max_body;
    if let Some((bodies, most)) = life.bodies {
        h2.bound_bodies(Arc::clone(bodies), life.peer, most);
    }
    let mut session = Session { h2, stream, router, life, eof: false, active: Instant::now() };
    session.run(early)
}

fn broken(e: FrameError) -> io::Error {
    io::Error::other(format!("http2: {e:?}"))
}

/// The router and the handler, as `next_answer` in `lib.rs` has them:
/// `respond` leaves the body out for HEAD whichever handler ran.
pub(crate) fn call(router: &Router<Handler>, request: &Request, body: &[u8], peer: Option<SocketAddr>) -> Response {
    let (found, params) = match router.find_request(request) {
        Found::Route(handler, params) => (handler, params),
        Found::NotFound => return Response::text(404, "not found"),
        Found::NotAllowed(methods) => {
            let allow = methods.join(", ");
            return Response::text(405, "method not allowed").header("Allow", &allow).expect("tokens");
        }
    };
    let call = Call { request, params, body, peer };
    crate::caught(AssertUnwindSafe(|| found(&call))).unwrap_or_else(|_| Response::text(500, "internal server error"))
}

impl<S: Read + Write> Session<'_, S> {
    fn run(&mut self, early: Vec<u8>) -> io::Result<()> {
        self.h2.receive(&early)?;
        loop {
            self.h2.expire(self.life.timeout);
            self.flush()?;
            if self.h2.is_closed() {
                return Ok(());
            }
            if let Some(task) = self.h2.next() {
                self.perform(task)?;
                self.active = Instant::now();
                continue;
            }
            let quiet = self.h2.quiet();
            if self.eof || (self.h2.peer_gone() && quiet) {
                return Ok(());
            }
            let stopping = self.life.stopping.load(Ordering::SeqCst);
            // A client that begins a request before the last one runs out of time, and completes none, is
            // never quiet.
            let patience = if quiet { self.life.timeout } else { self.life.timeout * 2 };
            if (quiet && stopping) || self.active.elapsed() >= patience {
                self.h2.go_away();
                return self.flush();
            }
            if let Some(set) = self.life.set_timeout {
                set(IDLE_TICK);
            }
            self.read()?;
        }
    }

    /// Writes what the connection has queued.
    fn flush(&mut self) -> io::Result<()> {
        let out = self.h2.output();
        if out.is_empty() {
            return Ok(());
        }
        put(self.stream, self.life, &out)?;
        self.stream.flush()
    }

    /// One read from the stream, its frames looked at. A wait that ran out of
    /// time, or that a signal ended, with nothing read is not an error here.
    fn read(&mut self) -> io::Result<()> {
        let mut chunk = [0u8; 16 * 1024];
        match self.stream.read(&mut chunk) {
            Ok(0) => self.eof = true,
            Ok(n) => self.h2.receive(&chunk[..n])?,
            Err(e) if matches!(e.kind(), ErrorKind::TimedOut | ErrorKind::WouldBlock | ErrorKind::Interrupted) => {}
            Err(e) => return Err(e),
        }
        Ok(())
    }

    fn perform(&mut self, task: Task) -> io::Result<()> {
        match task {
            Task::Run { stream, request, body, charge: _ } => {
                let head = request.method == "HEAD";
                let response = call(self.router, &request, &body, self.life.peer);
                self.respond(stream, response, head)
            }
            Task::Send { stream, response, head, stop_body } => {
                self.respond(stream, response, head)?;
                if stop_body {
                    self.h2.stop_body(stream);
                }
                Ok(())
            }
        }
    }

    /// Sends `response` on `stream`. A stream that the client has reset on
    /// the way is dropped without a word.
    fn respond(&mut self, stream: u32, response: Response, head: bool) -> io::Result<()> {
        let mut response = sendable(response);
        // As for HTTP/1.1, the first piece is read before the head is sent,
        // so that its failure is a clean 500.
        let mut next = if response.is_streamed() && !head && response.has_body() { Some(pull(&response)) } else { None };
        if let Some(Some(Err(_))) = next {
            return self.respond(stream, Response::text(500, "internal server error"), head);
        }
        let Some(mut out) = self.h2.start(stream, &mut response, head)? else { return self.flush() };
        let mut pace = Pace::new(self.life);
        loop {
            if out.needs_piece() {
                if !out.give(next.take().unwrap_or_else(|| pull(&response))) {
                    self.h2.cut(stream);
                    return Ok(());
                }
                continue;
            }
            match self.h2.push(&mut out, PART)? {
                Pushed::Gone => return Ok(()),
                Pushed::Sent { bytes, blocked, done } => {
                    pace.sent(bytes, self.life);
                    // (each part has `life.timeout` to go out, as `put` has it)
                    self.flush()?;
                    if done {
                        return Ok(());
                    }
                    if blocked {
                        let since = Instant::now();
                        before_read(self.life, since.checked_add(pace.0))?;
                        self.read()?;
                        pace.waited(since.elapsed())?;
                        // A request that does not get its end is not kept for as long as this answer takes.
                        self.h2.expire(self.life.timeout);
                        if self.eof {
                            return Err(ErrorKind::UnexpectedEof.into());
                        }
                    }
                }
            }
        }
    }
}

/// How much longer the server waits for a client to take one answer. What the
/// handler takes to make it does not count.
struct Pace(Duration);

impl Pace {
    fn new(life: &Life) -> Pace {
        Pace(life.timeout)
    }

    /// The client's windows had room for `bytes`: they give it the time that
    /// they take at `MIN_RATE`, and it never has more than `life.timeout`.
    fn sent(&mut self, bytes: usize, life: &Life) {
        self.0 = life.timeout.min(self.0 + Duration::from_secs_f64(bytes as f64 / MIN_RATE));
    }

    /// The server has waited for `time` more: `TimedOut` if the client had less.
    fn waited(&mut self, time: Duration) -> io::Result<()> {
        self.0 = self.0.checked_sub(time).filter(|left| !left.is_zero()).ok_or(ErrorKind::TimedOut)?;
        Ok(())
    }
}

/// The bytes a second that a client has to take of an answer, on average. A
/// phone on a bad line is faster, and a client that opens its window a byte at
/// a time, to hold a connection, is not.
pub(crate) const MIN_RATE: f64 = 4096.0;

/// Fields that HTTP/2 does not carry (section 8.2.2).
const CONNECTION_FIELDS: [&str; 5] = ["connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade"];

/// Whether a trailer section may hold this field (RFC 9113 sections 8.1 and 8.2). The server drops the trailers,
/// but a request with another field in them is malformed.
fn is_trailer(field: &Header) -> bool {
    let token = |b: &u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b"!#$%&'*+-.^_`|~".contains(b);
    let blank = |b: Option<&u8>| matches!(b, Some(b' ' | b'\t'));
    !field.name.is_empty()
        && field.name.iter().all(token)
        && field.name != b"te"
        && !CONNECTION_FIELDS.iter().any(|name| name.as_bytes() == field.name)
        && !field.value.iter().any(|b| matches!(b, 0 | b'\r' | b'\n'))
        && !blank(field.value.first())
        && !blank(field.value.last())
}

/// Reads a request's header list (sections 8.2 and 8.3): the request, and
/// the length that `content-length` promises.
fn request_of(headers: Vec<Header>) -> Result<(Request, Option<usize>), Bad> {
    let (mut method, mut scheme, mut path, mut authority) = (None, None, None, None);
    let (mut fields, mut cookies, mut hosts) = (Vec::new(), Vec::new(), Vec::new());
    let mut declared: Option<usize> = None;
    let mut regular = false;
    for header in headers {
        let name = String::from_utf8(header.name).map_err(|_| Bad::Malformed)?;
        let value = String::from_utf8(header.value).map_err(|_| Bad::Malformed)?;
        if name.is_empty()
            || name.bytes().any(|b| b.is_ascii_uppercase())
            || value.bytes().any(|b| b == 0 || b == b'\r' || b == b'\n')
            || value.starts_with([' ', '\t'])
            || value.ends_with([' ', '\t'])
        {
            return Err(Bad::Malformed);
        }
        if let Some(pseudo) = name.strip_prefix(':') {
            let slot = match pseudo {
                _ if regular => return Err(Bad::Malformed),
                "method" => &mut method,
                "scheme" => &mut scheme,
                "path" => &mut path,
                "authority" => &mut authority,
                _ => return Err(Bad::Malformed),
            };
            if slot.replace(value).is_some() {
                return Err(Bad::Malformed);
            }
            continue;
        }
        regular = true;
        if !name.bytes().all(|b| b.is_ascii_alphanumeric() || b"!#$%&'*+-.^_`|~".contains(&b)) {
            return Err(Bad::Malformed);
        }
        match name.as_str() {
            _ if CONNECTION_FIELDS.contains(&name.as_str()) => return Err(Bad::Malformed),
            "te" if value != "trailers" => return Err(Bad::Malformed),
            "host" => hosts.push(value),
            "cookie" => cookies.push(value),
            "content-length" => {
                if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
                    return Err(Bad::Malformed);
                }
                // A number too large for `usize` is larger than `MAX_BODY` too.
                let n = value.parse().unwrap_or(usize::MAX);
                if declared.is_some_and(|d| d != n) {
                    return Err(Bad::Malformed);
                }
                declared = Some(n);
                fields.push((name, value));
            }
            _ => fields.push((name, value)),
        }
    }
    // `CONNECT` has no `:scheme` or `:path`, and its `:authority` is the host and port (section 8.5). A malformed
    // one is a stream error, not the answer that a well-formed one gets.
    if method.as_deref() == Some("CONNECT") {
        let Some(authority) = authority.as_deref() else { return Err(Bad::Malformed) };
        if scheme.is_some() || path.is_some() || !http::request::is_host_value(authority.as_bytes()) {
            return Err(Bad::Malformed);
        }
        return Err(Bad::Answer(Response::text(501, "CONNECT is not supported")));
    }
    let (Some(method), Some(_scheme), Some(path)) = (method, scheme, path) else { return Err(Bad::Malformed) };
    if method.is_empty() || !method.bytes().all(|b| b.is_ascii_alphanumeric() || b"!#$%&'*+-.^_`|~".contains(&b)) {
        return Err(Bad::Malformed);
    }
    // As the HTTP/1.1 reader has it: an absolute path of visible ASCII.
    if !path.starts_with('/') || path.bytes().any(|b| b <= b' ' || b >= 0x7f) {
        return Err(Bad::Malformed);
    }
    // `:authority` is the host (section 8.3.1); a `host` field beside it must say the same.
    if hosts.len() > 1 || hosts.first().is_some_and(|host| authority.as_ref().is_some_and(|a| a != host)) {
        return Err(Bad::Malformed);
    }
    let host = authority.or(hosts.pop());
    if host.as_ref().is_some_and(|host| !http::request::is_host_value(host.as_bytes())) {
        return Err(Bad::Malformed);
    }
    if fields.len() + cookies.len() + 1 > MAX_HEADERS {
        return Err(Bad::Answer(Response::text(431, "too many header fields")));
    }
    let mut all = Vec::new();
    all.extend(host.map(|host| ("host".to_string(), host)));
    all.extend(fields);
    // Cookies were split in HTTP/2 for compression, and are one again here (section 8.2.3).
    if !cookies.is_empty() {
        all.push(("cookie".to_string(), cookies.join("; ")));
    }
    let (path, query) = match path.split_once('?') {
        Some((path, query)) => (path.to_string(), Some(query.to_string())),
        None => (path, None),
    };
    Ok((Request { method, path, query, version: (1, 1), headers: all }, declared))
}
