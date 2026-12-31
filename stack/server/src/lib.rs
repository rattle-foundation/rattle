//! `server`: the I/O half of the Rattle back end.
//!
//! Owns: the socket. It reads a request, routes it with `http::router`,
//! calls the handler and writes the response, and does so again while the
//! connection may be kept (RFC 9112 section 9.3). What HTTP decides is in
//! the pure `http` crate; what stays here is trusted I/O, kept small so it
//! is easy to read.
//!
//! The properties it keeps, tested in `tests.rs`: a refused head gets its
//! status (400, 431, 501, 505) and the handler never runs; a body larger
//! than `MAX_BODY` gets 413 before it is read (a chunked one, as soon as it
//! passes it), and a chunked body is decoded in full, with its trailers
//! dropped, before the handler runs; an unknown path gets 404 and
//! a known path with another method gets 405 with `Allow`; a handler that
//! panics gets 500 and the server keeps serving (under rustc only: a
//! program built with Rattle aborts on a panic, so a handler that can fail
//! returns `Err(Failure)` through `fallible`, which gets the same 500 under
//! both); past `MAX_CONNECTIONS`
//! open at once (not counting the switched ones, which have `MAX_UPGRADED` of
//! their own), a new connection gets 503 at once; an HTTP/1.1 connection
//! serves up to `MAX_REQUESTS` requests, one after the other, and answers
//! pipelined ones in order; it closes, and says `Connection: close`, after
//! `Connection: close` or HTTP/1.0, after a body that ends with the
//! connection (`Response::until_close`), after a refused request, a request
//! whose body was not read in full, a panic, the last allowed request or
//! `TIMEOUT` of silence, so no body is ever parsed as the next request;
//! a request (head and body) that is not read in full within `TIMEOUT` of its
//! first byte, and a response (or one piece of a streamed one) that is not
//! written in full within `TIMEOUT`, close the connection too, however
//! slowly the client keeps sending or reading: the timeout of a socket
//! counts each wait, not the whole operation, so the deadline is kept here;
//! a client that still sends when it has its last answer gets that answer whole
//! and then a clean end: the write side is shut down, and what comes is read
//! and dropped for at most `DRAIN_TIME` and `MAX_DRAIN` bytes (`Drain`,
//! the tests in `tests/drain.rs`);
//! every final answer has one `Date`, the handler's own if it sets one;
//! `HEAD` takes the first matching `HEAD` or `GET` route. The server
//! sends the headers but not the body. An HTTP/1.1 request with
//! `Expect: 100-continue` gets `100 Continue` before its body is read, unless
//! it is answered at once with its final status (413, 404, 405) or some of
//! its body has come already, so a client that waits for the 100 never
//! waits out `TIMEOUT` (RFC 9110 section 10.1.1). A streamed response
//! (`Response::streaming`) is written piece by piece, chunked for HTTP/1.1
//! and until the connection closes for HTTP/1.0, with no body for `HEAD`,
//! 204 and 304; if a piece fails (an error or a panic) no end is written and
//! the connection closes, so the body is cut, never complete. A streamed
//! response of known length (`Response::streaming_sized`) is written as it
//! is, and exactly that long: pieces that end short of the length, or would
//! run past it, cut the body and close the connection, so the client sees
//! a short body (or none) against its `Content-Length`, never a wrong one.
//!
//! A handler must return an error, not panic. What is said here of a panic
//! holds under rustc only: a program built with Rattle aborts on a panic, so
//! one bad request would end the server.
//!
//! A shortage of the system costs the connection that meets it, never the
//! server: an `accept` that fails is tried again after `ACCEPT_WAIT`, and a
//! connection for which no thread can be started is answered 503 and gives its
//! place back. An `accept` that fails for lack of room (no file descriptor, no
//! buffer, no memory: `OUT_OF_ROOM`) is tried again for as long as it lasts,
//! until connections that close have made room; a client that waits meanwhile
//! is served then. Only `ACCEPT_FAILURES` failed accepts in a row for any
//! other reason, a minute, end `serve`, with the last error.
//!
//! The same port speaks HTTP/2 with prior knowledge (RFC 9113 section 3.3),
//! chosen by the first 24 bytes (`h2.rs` has the rules and the tests in
//! `tests/h2.rs`): the client preface means HTTP/2, anything else is
//! HTTP/1.1 as above. A handler is the same for both.
//!
//! `Server` adds a clean stop. `Stopper::stop(deadline)`, from
//! any thread, refuses new connections from then on (the listener is
//! closed), closes a connection that is waiting for a request within
//! `IDLE_TICK`, finishes a request in hand and answers it with
//! `Connection: close` (pipelined requests behind it are not started), and
//! cuts off what is still open at `deadline`, saying how many in its
//! `Report`. `serve` returns after that. How it wakes `accept`: a connection
//! to the listener's own address (loopback for 0.0.0.0 and ::) for each thread
//! that may be in `accept`. That fails
//! only when nothing can connect there, and `Report::woken` says so. A full
//! connection limit does not matter, the stop is checked before the limit.
//!
//! A `Transport` is what `Server<T>` leaves open: how a socket becomes the stream that requests are read from
//! (`Plain` is the socket itself; the `https` crate has TLS). `Transport::accept` runs on the connection's own
//! thread before its first request, with a deadline of `HANDSHAKE_TIMEOUT` in total. For a transport that is not
//! `RAW`, at most `MAX_HANDSHAKES` connections are in `accept` at once (a new one is closed at once, with no
//! answer, since its protocol has not begun), a connection that fails is closed and counted
//! (`Stopper::handshakes`), a `stop` cuts the ones that are still in `accept` at once, and a connection that is
//! turned away for the limit of `MAX_CONNECTIONS` is closed, not answered in HTTP. For `Plain` none of this is
//! there: it behaves as it did before the trait. A `101` works on every transport: the stream (a `Wire`) is
//! what `Response::switching` hands over.
//!
//! One case is lost on purpose: a request still in transit at the very
//! moment of the stop may be dropped, as if it had come a moment later.
//!
//! `Server::serve_async` (`asynch.rs`) serves the same requests with the same answers, limits and
//! timeouts on a fixed number of threads, `loops + workers` of its `AsyncConfig`, however many connections are
//! open: the event loops of `runtime` wait for all of them, and a handler runs on a worker. `serve` stays as it is,
//! one thread per connection. A transport other than `Plain` is served there through its `Session` (`session.rs`):
//! 4 more threads (or `loops`, if that is more) run the handshakes, at most `MAX_ASYNC_HANDSHAKES` connections are in one. A session that agreed on HTTP/2 gets it, with its
//! requests answered side by side (`asynch/h2io.rs`), where `serve` answers them in turn.

#[cfg(any(unix, windows))]
mod asynch;
#[cfg(any(unix, windows))]
pub use asynch::{
    serve_async, AsyncConfig, MAX_ASYNC_BODIES, MAX_ASYNC_CONNECTIONS, MAX_ASYNC_HANDLERS, MAX_ASYNC_HANDSHAKES, MAX_ASYNC_RESETS,
};

mod h2;

pub use h2::MAX_STREAMS;

mod session;
pub use session::Session;

use http::chunked::{self, Decoder};
use http::request::{blank_line_from, parse, Framing, Parsed, Refused, Request, MAX_HEAD};
use http::response::{Response, Takeover, Wire, LAST_CHUNK};
use http::router::{Found, Router};
use std::cell::Cell;
use std::io::{self, ErrorKind, Read, Write};
use std::collections::{BTreeMap, VecDeque};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, Shutdown as How, SocketAddr, TcpListener, TcpStream};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, RwLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

/// How long a thread that has served a connection, and finds `ACCEPTORS` others in `accept`, waits to be needed there
/// before it ends.
const THREAD_IDLE: Duration = Duration::from_secs(1);
/// How many threads of `serve` wait in `accept` at once. A thread that accepts a connection serves it itself: to wake
/// another one for it costs more than a short connection does. With two, the one that is left keeps listening, and
/// under load a thread that is done takes the free place before anyone has to be woken for it. (More than two were not
/// faster: `LOAD.md`.)
const ACCEPTORS: usize = 2;

thread_local! {
    /// Whether what this thread has just done leaves it unfit to serve another connection: a panic was caught on it,
    /// or a `101` handed it to code of the program that runs for as long as it likes. It ends then, as it did
    /// before threads were reused. (Thread locals of a handler stay, as they do in `serve_async`, whose workers
    /// are long lived: a handler may not rely on the death of its thread.)
    static TAINTED: Cell<bool> = const { Cell::new(false) };
}

/// `catch_unwind`, which also marks this thread as unfit to be used again when it catches a panic.
pub(crate) fn caught<F: FnOnce() -> R, R>(f: AssertUnwindSafe<F>) -> Result<R, ()> {
    // Nothing reads the panic's payload, and its type is not named here: Rattle's, where a panic aborts, is another.
    catch_unwind(f).map_err(|_| TAINTED.set(true))
}

/// The largest body a request may carry.
pub const MAX_BODY: usize = 1024 * 1024;
/// How many connections may be open at once.
pub const MAX_CONNECTIONS: usize = 256;
/// How many connections that a `101` handed over may be open at once. They
/// do not count in `MAX_CONNECTIONS`, so that connections that stay open for
/// hours cannot use up the room for plain requests; past this a switch is
/// refused with a 503.
pub const MAX_UPGRADED: usize = 256;
/// How many requests one connection may carry before it is closed.
pub const MAX_REQUESTS: usize = 100;
/// How long the accept loop waits after an `accept` that failed before it
/// tries again. When there was no room for the connection, those that are open
/// give some back as they end.
const ACCEPT_WAIT: Duration = Duration::from_millis(100);
/// How many `accept`s in a row may fail before the loop gives up and `serve`
/// returns the error: a minute, for a listener that is broken for good. A
/// lack of room (`OUT_OF_ROOM`) does not count: clients can make it last.
const ACCEPT_FAILURES: u32 = 600;
/// The system's numbers for "no room for one more connection": ENOMEM, ENFILE,
/// EMFILE and ENOBUFS, and on Windows ERROR_NOT_ENOUGH_MEMORY,
/// ERROR_OUTOFMEMORY, WSAEMFILE and WSAENOBUFS.
#[cfg(windows)]
const OUT_OF_ROOM: [i32; 4] = [8, 14, 10024, 10055];
#[cfg(any(target_os = "linux", target_os = "android"))]
const OUT_OF_ROOM: [i32; 4] = [12, 23, 24, 105];
#[cfg(not(any(windows, target_os = "linux", target_os = "android")))]
const OUT_OF_ROOM: [i32; 4] = [12, 23, 24, 55];
/// How long a slow client may take to send one request or to read one
/// response (one piece of a streamed one), each as a whole, and how long a
/// kept connection may sit idle between requests.
pub const TIMEOUT: Duration = Duration::from_secs(10);

/// How long a connection of a transport that is not [`Transport::RAW`] may take to be set up (for TLS: the
/// handshake), as a total from the start of its thread. The transport is given the time (`accept`'s deadline), and
/// the connection is closed if it is not done.
pub const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(10);
/// How many connections of a transport that is not [`Transport::RAW`] may be between `accept` and the end of
/// `Transport::accept` at once. They count in `MAX_CONNECTIONS` too. A client that is slow to set up a connection
/// can then take only this many of the places, and established connections keep theirs. One more is closed at once.
pub const MAX_HANDSHAKES: usize = 64;

/// How long a connection that is over is still read from after its last answer, in all: see `Drain`.
const DRAIN_TIME: Duration = Duration::from_secs(2);
/// The most bytes that are read, and thrown away, in that time.
const MAX_DRAIN: usize = 8 * MAX_BODY;
/// How many connections that were turned away with a 503 may be drained at once. They have no place among the
/// open ones, so they have this limit of their own; one more is closed after what has already come is read.
const MAX_DRAINS: usize = 64;

/// The default of `Server::max_bodies`.
const MAX_BODIES: usize = 1024 * 1024 * 1024;

/// How long an address that was refused for lack of room counts as one that waits for it.
const WAITS: Duration = Duration::from_secs(5);

/// What the HTTP/1 request bodies of one server hold together: of each body the bytes beyond its first `MAX_BODY`,
/// and at most `most` of them (`Server::max_bodies`).
struct Budget {
    held: Mutex<Held>,
    most: AtomicUsize,
}

/// The bytes that count now: all of them, those of each address that holds some, and who was last refused for lack
/// of room. An address is what `h2::address_of` says: of an IPv6 one the first 64 bits.
#[derive(Default)]
struct Held {
    all: usize,
    by: BTreeMap<IpAddr, usize>,
    /// The last two addresses that were refused for lack of room, the later one first. Two, so that the refusal of
    /// one never hides from it that another one waits.
    refused: [Option<(IpAddr, Instant)>; 2],
}

impl Held {
    fn of(&self, address: IpAddr) -> usize {
        self.by.get(&address).copied().unwrap_or(0)
    }

    /// Whether another address holds something, or waits for room.
    fn others(&self, address: IpAddr) -> bool {
        let waits = |&(who, when): &(IpAddr, Instant)| who != address && when.elapsed() < WAITS;
        self.all > self.of(address) || self.refused.iter().flatten().any(waits)
    }

    fn refuse(&mut self, address: IpAddr) {
        if !matches!(self.refused[0], Some((who, _)) if who == address) {
            self.refused[1] = self.refused[0];
        }
        self.refused[0] = Some((address, Instant::now()));
    }

    fn give_back(&mut self, address: IpAddr, bytes: usize) {
        self.all -= bytes;
        match self.of(address) - bytes {
            0 => self.by.remove(&address),
            left => self.by.insert(address, left),
        };
    }
}

/// What one body holds of a `Budget`, given back when it is dropped. None: nothing is counted (`handle`).
struct Share {
    budget: Option<Arc<Budget>>,
    address: IpAddr,
    bytes: usize,
    /// This body started to count while its address already held something and another address held or waited:
    /// then it is held to the address's share, half of the bound, for as long as that other one does.
    bounded: bool,
}

impl Budget {
    fn held(&self) -> MutexGuard<'_, Held> {
        self.held.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }
}

impl Share {
    fn new(budget: Option<&Arc<Budget>>, peer: Option<SocketAddr>) -> Share {
        Share { budget: budget.cloned(), address: h2::address_of(peer), bytes: 0, bounded: false }
    }

    /// Counts a body that has `len` bytes by now. False when there is no room for what it has grown by: nobody
    /// waits for room, so two bodies that each hold a part never wait for each other.
    fn grow(&mut self, len: usize) -> bool {
        let Some(budget) = &self.budget else { return true };
        let want = len.saturating_sub(MAX_BODY);
        if want <= self.bytes {
            return true;
        }
        let more = want - self.bytes;
        let most = budget.most.load(Ordering::SeqCst);
        let mut held = budget.held();
        let own = held.of(self.address);
        if self.bytes == 0 {
            self.bounded = own > 0 && held.others(self.address);
        }
        let full = more > most.saturating_sub(held.all);
        if full {
            held.refuse(self.address);
        }
        if full || (self.bounded && own.saturating_add(more) > most / 2 && held.others(self.address)) {
            // A refused body gives back what it holds under the same lock: otherwise every other body that grows
            // before this one is dropped would find no room either, and all of them would be refused.
            held.give_back(self.address, self.bytes);
            self.bytes = 0;
            return false;
        }
        held.all += more;
        held.by.insert(self.address, own + more);
        self.bytes = want;
        true
    }
}

impl Drop for Share {
    fn drop(&mut self) {
        if let Some(budget) = &self.budget {
            budget.held().give_back(self.address, self.bytes);
        }
    }
}

/// The answer to a body that `Server::max_bodies` has no room for now.
fn no_room() -> Response {
    Response::text(503, "too many request bodies at once").header("Retry-After", "1").expect("tokens")
}

/// What a handler is given.
pub struct Call<'a> {
    pub request: &'a Request,
    /// The `:name` parts of the route, decoded.
    pub params: Vec<(String, String)>,
    pub body: &'a [u8],
    /// The client's address, when the stream is a socket (`serve`), and
    /// `None` for `handle` on a stream of another kind.
    pub peer: Option<SocketAddr>,
}

impl Call<'_> {
    pub fn param(&self, name: &str) -> Option<&str> {
        self.params.iter().find(|(n, _)| n == name).map(|(_, v)| v.as_str())
    }
}

/// Answers one request. It must return an error (a 500, say), not panic: under
/// Rattle a panic ends the program.
pub type Handler = Box<dyn Fn(&Call) -> Response + Send + Sync>;

mod fallible;
pub use fallible::{fallible, Failure};

/// The system's request to stop, for `Stopper::stop_after`.
#[cfg(any(unix, windows))]
pub use runtime::stop::{hold as hold_stop, Stop};

/// How often a connection that waits for a new request looks at whether the
/// server is stopping. This is the longest an idle connection outlives a stop.
const IDLE_TICK: Duration = Duration::from_millis(50);
/// How long `Stopper::stop` tries to reach the listener, and how long it then
/// waits for the accept loop to end if it could not.
const WAKE_TIMEOUT: Duration = Duration::from_secs(5);

/// What `Stopper::stop` found.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Report {
    /// Connections that were still open at the deadline and were cut off.
    pub cut_off: usize,
    /// No thread is in `accept` any more. False only when `stop` could not connect to
    /// the listener, so each of them (at most `ACCEPTORS`) waits for the next connection from anyone.
    pub woken: bool,
}

struct State {
    /// Connections open now. Those that are not switched are what
    /// `MAX_CONNECTIONS` limits.
    open: usize,
    /// Of `open`, the ones that a `101` handed over (or is about to): what
    /// `MAX_UPGRADED` limits.
    switched: usize,
    /// The listener is open: threads accept connections from it.
    accepting: bool,
    next: u64,
    /// Of `open`, the ones that are being set up by `Transport::accept`: what `MAX_HANDSHAKES` limits.
    handshaking: usize,
    /// Each open connection, shared with its thread, to cut it off at a
    /// deadline. One socket, so no second file descriptor per connection.
    conns: Vec<Conn>,
    /// Set when `stop` is done, which is when `serve` may return.
    report: Option<Report>,
}

/// An open connection, as `stop` sees it.
struct Conn {
    id: u64,
    handle: Handle,
    /// Still in `Transport::accept`: `stop` cuts it at once, since it has no request to finish.
    handshaking: bool,
}

/// How `stop` reaches a connection.
enum Handle {
    /// One thread per connection: the socket, which `stop` shuts down.
    Socket(Arc<TcpStream>),
    /// The async mode: the connection's task, which `stop` wakes and tells to end.
    #[cfg(any(unix, windows))]
    Task(Arc<asynch::Gate>),
}

impl Conn {
    fn cut(&self) {
        match &self.handle {
            Handle::Socket(socket) => {
                let _ = socket.shutdown(How::Both);
            }
            #[cfg(any(unix, windows))]
            Handle::Task(gate) => gate.cut(),
        }
    }
}

struct Shared {
    stopping: AtomicBool,
    /// `Server::max_body`.
    max_body: AtomicUsize,
    /// `Server::max_bodies`, and how much of it is taken.
    budget: Arc<Budget>,
    /// The bytes of request bodies that HTTP/2 connections hold now.
    bodies: Arc<h2::Bodies>,
    /// How many `Transport::accept` calls failed, and how many connections were closed at once for
    /// `MAX_HANDSHAKES`.
    failed: AtomicU64,
    refused: AtomicU64,
    state: Mutex<State>,
    changed: Condvar,
    /// Where `stop` connects to wake `accept`.
    wake: Vec<SocketAddr>,
    /// The accept tasks of the async mode (`serve_async`), which `stop` wakes without a connection.
    #[cfg(any(unix, windows))]
    acceptors: Mutex<Vec<Arc<asynch::Gate>>>,
    /// The threads of `serve`.
    pool: Threads,
    /// Threads that the async mode runs now.
    threads: AtomicUsize,
    /// Connections that were turned away and are being drained: what `MAX_DRAINS` limits.
    drains: AtomicUsize,
    /// Test seam: how many of the next accepts of the async mode fail, and with which number of the system
    /// (0: an error that has none).
    #[cfg(test)]
    fail_accepts: std::sync::atomic::AtomicU32,
    #[cfg(test)]
    fail_code: std::sync::atomic::AtomicI32,
    /// Test seam: each thread of `serve` begins this many milliseconds late.
    #[cfg(test)]
    slow_threads: AtomicU64,
    /// Test seam: the event loops of the async mode start this long after one another.
    #[cfg(test)]
    slow_loops: AtomicBool,
    /// Test seam: no thread can be started for a switched connection of the async mode.
    #[cfg(test)]
    fail_switches: AtomicBool,
}

impl Shared {
    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// What is read and thrown away after a last answer: enough for the rest of a body that was just over the limit,
    /// or its sender gets a broken connection in place of the 413.
    fn max_drain(&self) -> usize {
        MAX_DRAIN.max(self.max_body.load(Ordering::SeqCst).saturating_mul(2))
    }

    fn max_body(&self) -> usize {
        self.max_body.load(Ordering::SeqCst).min(self.budget.most.load(Ordering::SeqCst))
    }

    fn stopping(&self) -> bool {
        self.stopping.load(Ordering::SeqCst)
    }
}

/// What a connection is made of between the socket and the requests: the one thing that differs between plain HTTP
/// and HTTPS. `Server<T>` accepts sockets, counts and limits connections, times requests and stops; a `Transport`
/// turns a socket into the stream that requests are read from and answers are written to.
///
/// What a transport may rely on: `accept` runs on the connection's own thread, once per connection, before its
/// first request. The server sets the socket's timeouts itself afterwards (and at each request), and `stop` cuts
/// the socket at a deadline, so a stream that shares the socket sees `TimedOut`, `WouldBlock` or an end as any
/// stream of a socket does, and must keep what it has read so far when a call is tried again (the server's own
/// ticks of `IDLE_TICK` read with a short timeout and try again).
pub trait Transport: Send + Sync + 'static {
    /// What a connection reads requests from and writes answers to once it is set up. A `Wire` because a `101`
    /// hands it over as it is, with the timeouts of the socket under it (which `stop` cuts).
    type Stream: Wire + 'static;

    /// The stream is the socket itself: nothing is set up before the first request, and its bytes are the socket's.
    /// Then there is no handshake to time or to limit (`HANDSHAKE_TIMEOUT` and `MAX_HANDSHAKES` do not apply, a
    /// connection that is turned away is answered with its 503). A transport that sets something up, or changes the
    /// bytes, is not raw.
    const RAW: bool;

    /// Sets the connection up, on its own thread. It must be done by `deadline`, which is a total (the time left
    /// is what each wait is given), or fail with `TimedOut`. An `Err` closes the connection and is counted in
    /// `Stopper::handshakes`; nothing else is done for it, so the transport sends whatever its protocol says (an
    /// alert) before it returns. A panic is an `Err`. Whatever timeouts it leaves on the socket, the server sets
    /// its own (`TIMEOUT`) when `accept` is done.
    fn accept(&self, socket: &Arc<TcpStream>, deadline: Instant) -> io::Result<Self::Stream>;

    /// Whether what a client sends and reads is protected on the way (`Server::is_secure`). The server does
    /// nothing with it: a program that sets `Secure` on cookies, or redirects to `https://`, asks.
    fn is_secure(&self) -> bool;

    /// Whether `stream`, once set up, was agreed by the transport itself to carry HTTP/2: for TLS, the ALPN name
    /// `h2` (RFC 9113 sections 3.2 and 9.2). Then the server runs HTTP/2 on it at once, with no look for the
    /// client preface (a cleartext port has to look: section 3.3, and only a `RAW` transport does), and a
    /// client that does not send the preface is a connection error (section 3.4). HTTP/1.1 otherwise.
    fn speaks_http2(&self, _stream: &Self::Stream) -> bool {
        false
    }

    /// Says on `stream` that its end, which comes now, is a fault: it is in the middle of an answer (a streamed body
    /// failed, or the client did not take it in time) or of a request. An answer may end only where its connection
    /// does (a stream to an HTTP/1.0 client has neither a length nor chunks), and then nothing else tells the client.
    /// TLS sends an error alert. The default says nothing, as a plain socket has no word for it.
    ///
    /// A stream may say a last word when it is dropped (TLS: its `close_notify`), which would tell the client that
    /// nothing is missing. So after this call the write side of the socket is shut down, and only then is the stream
    /// dropped.
    fn cut(&self, _stream: &mut Self::Stream) {}

    /// A new connection's protocol as bytes in and bytes out, for `Server::serve_async`, which has no thread that
    /// `accept` could block. The default is none: a `RAW` transport then needs none (the stream is the socket), and
    /// any other one is served with `serve` only.
    fn session(&self) -> Option<Box<dyn Session>> {
        None
    }
}

/// Plain HTTP: the socket as it is.
pub struct Plain;

/// The stream of [`Plain`]: the socket, read and written through a shared reference.
pub struct PlainStream(Arc<TcpStream>);

impl Read for PlainStream {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        (&*self.0).read(buf)
    }
}

impl Write for PlainStream {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        (&*self.0).write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        (&*self.0).flush()
    }
}

impl Wire for PlainStream {
    fn set_read_timeout(&self, wait: Option<Duration>) -> io::Result<()> {
        self.0.set_read_timeout(wait)
    }

    fn set_write_timeout(&self, wait: Option<Duration>) -> io::Result<()> {
        self.0.set_write_timeout(wait)
    }
}

impl Transport for Plain {
    type Stream = PlainStream;
    const RAW: bool = true;

    fn accept(&self, socket: &Arc<TcpStream>, _deadline: Instant) -> io::Result<PlainStream> {
        Ok(PlainStream(Arc::clone(socket)))
    }

    fn is_secure(&self) -> bool {
        false
    }
}

/// A listener ready to serve. Take a `Stopper` from it before `serve`, and
/// give that to whatever decides when to stop (a signal thread, a test).
/// `Server` is plain HTTP; `Server::with_transport` serves another transport
/// (the `https` crate has TLS).
pub struct Server<T: Transport = Plain> {
    listener: TcpListener,
    shared: Arc<Shared>,
    transport: Arc<T>,
}

/// Asks a running `Server` to stop. Clone it and use it from any thread.
#[derive(Clone)]
pub struct Stopper(Arc<Shared>);

/// What `Stopper::handshakes` counts, from the start of the server.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Handshakes {
    /// Connections whose `Transport::accept` returned an error or panicked.
    pub failed: u64,
    /// Connections closed at once because `MAX_HANDSHAKES` were being set up already.
    pub refused: u64,
}

impl Server {
    /// A plain HTTP server.
    pub fn new(listener: TcpListener) -> io::Result<Server> {
        Server::with_transport(listener, Plain)
    }
}

impl<T: Transport> Server<T> {
    pub fn with_transport(listener: TcpListener, transport: T) -> io::Result<Server<T>> {
        let local = listener.local_addr()?;
        // A listener on 0.0.0.0 or :: has no address to connect to; its own
        // machine is reached by loopback.
        let wake = match local.ip() {
            ip if !ip.is_unspecified() => vec![local],
            IpAddr::V4(_) => vec![SocketAddr::new(Ipv4Addr::LOCALHOST.into(), local.port())],
            IpAddr::V6(_) => vec![
                SocketAddr::new(Ipv6Addr::LOCALHOST.into(), local.port()),
                SocketAddr::new(Ipv4Addr::LOCALHOST.into(), local.port()),
            ],
        };
        let state = State { open: 0, switched: 0, handshaking: 0, accepting: true, next: 0, conns: Vec::new(), report: None };
        let shared = Shared {
            stopping: AtomicBool::new(false),
            max_body: AtomicUsize::new(MAX_BODY),
            budget: Arc::new(Budget { held: Mutex::default(), most: AtomicUsize::new(MAX_BODIES) }),
            bodies: Arc::default(),
            failed: AtomicU64::new(0),
            refused: AtomicU64::new(0),
            state: Mutex::new(state),
            changed: Condvar::new(),
            wake,
            #[cfg(any(unix, windows))]
            acceptors: Mutex::new(Vec::new()),
            pool: Threads::default(),
            threads: AtomicUsize::new(0),
            drains: AtomicUsize::new(0),
            #[cfg(test)]
            fail_accepts: std::sync::atomic::AtomicU32::new(0),
            #[cfg(test)]
            fail_code: std::sync::atomic::AtomicI32::new(0),
            #[cfg(test)]
            slow_threads: AtomicU64::new(0),
            #[cfg(test)]
            slow_loops: AtomicBool::new(false),
            #[cfg(test)]
            fail_switches: AtomicBool::new(false),
        };
        Ok(Server { listener, shared: Arc::new(shared), transport: Arc::new(transport) })
    }

    /// The largest request body that this server takes, in place of `MAX_BODY`. A longer one is answered 413: from
    /// its `Content-Length` before any of it is read, or as soon as it passes the limit, and no handler runs. A
    /// handler gets the whole body in memory: `max_bodies` bounds what HTTP/1 bodies take together.
    pub fn max_body(self, bytes: usize) -> Server<T> {
        self.shared.max_body.store(bytes, Ordering::SeqCst);
        self
    }

    /// How many bytes all HTTP/1 request bodies of this server may hold together, beyond the first `MAX_BODY` of
    /// each: 1 GiB unless set. A body that there is no room for gets 503 with `Retry-After` and no handler runs; it
    /// does not wait. One address can take all of it while nobody else wants any; while another holds some, or was
    /// just refused, what an address starts beside what it holds already stays within half. One that is longer than
    /// this whole bound gets 413, as one over `max_body` does. The bytes are counted while the body is read and until
    /// its handler returns. So bodies take at most this and `MAX_BODY` for each connection. HTTP/2 does not count
    /// here: it has a bound of its own (`MAX_ASYNC_BODIES`, or twice `max_body` if that is more), in both modes.
    pub fn max_bodies(self, bytes: usize) -> Server<T> {
        self.shared.budget.most.store(bytes, Ordering::SeqCst);
        self
    }

    pub fn stopper(&self) -> Stopper {
        Stopper(Arc::clone(&self.shared))
    }

    /// Whether the transport protects the connection (see `Transport::is_secure`).
    pub fn is_secure(&self) -> bool {
        self.transport.is_secure()
    }

    /// Serves `router` until `Stopper::stop` has finished (then `Ok`), or
    /// until `ACCEPT_FAILURES` accepts in a row have failed for another reason
    /// than a lack of room (then the last error is returned: the listener is
    /// broken, or the system had no thread to begin with). One thread per
    /// connection, and `ACCEPTORS` that wait for one.
    pub fn serve(self, router: Router<Handler>) -> io::Result<()> {
        let Server { listener, shared, transport } = self;
        // This closes the listener before anyone is told: from here on a new
        // connection is refused by the system, not left in its queue.
        let result = accept_loop(listener, router, &shared, transport);
        shared.state().accepting = false;
        shared.changed.notify_all();
        result?;
        let mut state = shared.state();
        while state.report.is_none() {
            state = shared.changed.wait(state).unwrap_or_else(|poisoned| poisoned.into_inner());
        }
        Ok(())
    }
}

/// Serves one connection, on this thread or another: `Err` when the system has no thread to give.
type Spawn<'a> = &'a dyn Fn(Box<dyn FnOnce() + Send>) -> io::Result<Next>;

/// What the accept loop of a thread does after a connection.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Next {
    /// Takes another one.
    Accept,
    /// Ends: other threads accept, and this one is not needed or not fit any more.
    Leave,
}

fn new_thread(job: Box<dyn FnOnce() + Send>) -> io::Result<()> {
    std::thread::Builder::new().spawn(job).map(drop)
}

/// The threads of `serve`. Each runs the accept loop. Up to `ACCEPTORS` have a place in `accept`, and at least one has
/// until the server ends. A thread that gets a connection while another one is in `accept` serves it itself. Else it
/// gives the connection to a thread that waits, or to a new one, and takes the next: `accept` never waits for a thread
/// to be woken, which on a busy machine takes long (on Windows Server, a fifth of a second), with the connections in
/// the system's queue, where no time limit of the server ends them.
/// A thread that has served its connection takes a free place, or waits `THREAD_IDLE` for one.
#[derive(Default)]
struct Threads {
    places: Mutex<Places>,
    /// Threads that are inside `accept` right now.
    ready: AtomicUsize,
    /// Told when a connection was given over, or nobody will need the threads that wait.
    given: Condvar,
    /// Told when `Places::ended` is set.
    ended: Condvar,
}

/// One connection, to be served.
type Job = Box<dyn FnOnce() + Send>;

#[derive(Default)]
struct Places {
    /// Threads that are in `accept`, or on the way there.
    accepting: usize,
    /// Threads that wait, not counting those that a connection in `jobs` is for.
    waiting: usize,
    /// Connections given to threads that wait, and that none has taken yet.
    jobs: VecDeque<Job>,
    /// A thread gave up its place since `accept` kept failing, and none has succeeded since: nobody takes a new one,
    /// so that the failures of the others are not counted from the start again.
    broken: bool,
    /// How the last thread left `accept`. None is there any more, and none comes back.
    ended: Option<io::Result<()>>,
}

impl Threads {
    fn places(&self) -> MutexGuard<'_, Places> {
        self.places.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Serves `job`, a connection that this thread has accepted: here, if another thread is in `accept`, else on a
    /// thread that waits or on a new one that `start` starts with it. `Err` when there is none: the job has not run,
    /// and this thread still has its place.
    fn serve(&self, job: Job, stopping: &AtomicBool, start: &dyn Fn(Job) -> io::Result<()>) -> io::Result<Next> {
        let mut places = self.places();
        places.broken = false;
        if self.ready.load(Ordering::SeqCst) == 0 || places.accepting < 2 {
            if places.waiting > 0 {
                places.waiting -= 1;
                places.jobs.push_back(job);
                drop(places);
                self.given.notify_one();
            } else {
                drop(places);
                start(job)?;
            }
            return Ok(Next::Accept);
        }
        places.accepting -= 1;
        drop(places);
        Ok(self.run(job, stopping))
    }

    /// Serves `job` on this thread, and then what comes next for it.
    fn run(&self, job: Job, stopping: &AtomicBool) -> Next {
        job();
        if TAINTED.replace(false) {
            return Next::Leave;
        }
        self.come_back(stopping)
    }

    /// A place for a thread that has served its connection; it serves those that are given to it meanwhile. `Leave`
    /// when none was free in time, or the server stops: `stop` connects once for each place that is taken when it has
    /// set the flag, so none may be taken after that.
    fn come_back(&self, stopping: &AtomicBool) -> Next {
        let mut until = Instant::now() + THREAD_IDLE;
        let mut places = self.places();
        places.waiting += 1;
        loop {
            // (Counted out of `waiting` already, and in `open`: it is served even when the server stops.)
            if let Some(job) = places.jobs.pop_front() {
                drop(places);
                job();
                if TAINTED.replace(false) {
                    return Next::Leave;
                }
                until = Instant::now() + THREAD_IDLE;
                places = self.places();
                places.waiting += 1;
                continue;
            }
            let left = until.saturating_duration_since(Instant::now());
            if places.ended.is_some() || stopping.load(Ordering::SeqCst) || left.is_zero() {
                places.waiting -= 1;
                return Next::Leave;
            }
            if places.accepting < ACCEPTORS && !places.broken {
                places.waiting -= 1;
                places.accepting += 1;
                return Next::Accept;
            }
            places = self.given.wait_timeout(places, left).unwrap_or_else(|poisoned| poisoned.into_inner()).0;
        }
    }

    /// This thread leaves `accept` for good.
    fn leave(&self, result: io::Result<()>) {
        let mut places = self.places();
        places.accepting -= 1;
        places.broken |= result.is_err();
        if places.accepting == 0 {
            places.ended = Some(result);
            drop(places);
            self.given.notify_all();
            self.ended.notify_all();
        }
    }

    /// Waits until no thread is in `accept`, and says how the last one left. The threads that wait end then.
    fn ended(&self) -> io::Result<()> {
        let mut places = self.places();
        loop {
            if let Some(result) = &mut places.ended {
                return std::mem::replace(result, Ok(()));
            }
            places = self.ended.wait(places).unwrap_or_else(|poisoned| poisoned.into_inner());
        }
    }
}

/// Whether an `accept` failed because the process or the system has no room for
/// one more connection (`OUT_OF_ROOM`). The listener is sound then.
fn out_of_room(error: &io::Error) -> bool {
    error.raw_os_error().is_some_and(|code| OUT_OF_ROOM.contains(&code))
}

/// How the accept loop answers an `accept` that fails.
#[derive(Clone, Copy)]
struct Patience {
    wait: Duration,
    failures: u32,
}

/// The end of a connection after its last answer (RFC 9112 section 9.6). A socket that is closed while bytes of
/// the client are unread sends a reset, and a reset makes the client's system throw away what it has not taken
/// yet: the end of the answer, or all of it. So the write side is shut down first, which tells the client that no
/// more comes, and what still arrives is read and thrown away until the client closes, or `DRAIN_TIME` or
/// `MAX_DRAIN` bytes (or twice the server's body limit, if that is more) are used up, whichever is first. A stop shortens it to one `IDLE_TICK`.
struct Drain {
    until: Instant,
    /// How many bytes may still be read.
    left: usize,
    /// The longest single wait: how soon a stop is seen by one whom nothing wakes for it.
    tick: Duration,
    stopping: bool,
}

impl Drain {
    fn new(time: Duration, bytes: usize) -> Drain {
        Drain { until: Instant::now() + time, left: bytes, tick: IDLE_TICK, stopping: false }
    }

    /// How long the next read may wait, or None: it is over.
    fn wait(&mut self, stopping: bool) -> Option<Duration> {
        let now = Instant::now();
        if stopping && !self.stopping {
            self.stopping = true;
            self.until = self.until.min(now + IDLE_TICK);
        }
        let left = self.until.saturating_duration_since(now);
        (self.left > 0 && !left.is_zero()).then(|| left.min(self.tick))
    }
}

/// Ends `socket` as `Drain` says. The caller closes it afterwards.
fn drain(socket: &TcpStream, stopping: &AtomicBool, most: usize) {
    if socket.shutdown(How::Write).is_ok() {
        let set_timeout = |wait| {
            let _ = socket.set_read_timeout(Some(wait));
        };
        discard(&mut &*socket, &set_timeout, stopping, Drain::new(DRAIN_TIME, most));
    }
}

/// Reads and throws away what comes, as long as `drain` allows.
fn discard(stream: &mut impl Read, set_timeout: &dyn Fn(Duration), stopping: &AtomicBool, mut drain: Drain) {
    let mut chunk = [0u8; 4096];
    while let Some(wait) = drain.wait(stopping.load(Ordering::SeqCst)) {
        set_timeout(wait);
        let most = drain.left.min(chunk.len());
        match stream.read(&mut chunk[..most]) {
            Ok(0) => return,
            Ok(n) => drain.left -= n,
            Err(e) if matches!(e.kind(), ErrorKind::TimedOut | ErrorKind::WouldBlock | ErrorKind::Interrupted) => {}
            Err(_) => return,
        }
    }
}

/// The end of a connection that cannot be waited for: what has already come is read, at most 64 KiB of it.
fn sweep(socket: &TcpStream) {
    if socket.shutdown(How::Write).is_err() || socket.set_nonblocking(true).is_err() {
        return;
    }
    let mut chunk = [0u8; 4096];
    for _ in 0..16 {
        if !matches!((&*socket).read(&mut chunk), Ok(n) if n > 0) {
            return;
        }
    }
}

/// One of the places of `MAX_DRAINS`, given back when it is dropped.
struct DrainPlace(Arc<Shared>);

impl DrainPlace {
    fn take(shared: &Arc<Shared>) -> Option<DrainPlace> {
        // (Counted first, and given back by the drop when it was one too many.)
        let before = shared.drains.fetch_add(1, Ordering::SeqCst);
        let place = DrainPlace(Arc::clone(shared));
        (before < MAX_DRAINS).then_some(place)
    }
}

impl Drop for DrainPlace {
    fn drop(&mut self) {
        self.0.drains.fetch_sub(1, Ordering::SeqCst);
    }
}

/// Turns a connection away. A raw transport answers it in HTTP; any other would only send bytes that its own
/// protocol cannot read, so the socket is closed at once. The accept loop does not wait for the client: the
/// connection is drained on a thread of its own, or only swept when there is no place or no thread for that. At a
/// stop the loop takes no more connections, and `serve` may return and the program end before such a thread is
/// done, so the last one is drained here, for the one `IDLE_TICK` that a stop leaves.
fn turn_away<T: Transport>(socket: &Arc<TcpStream>, response: Response, shared: &Arc<Shared>) {
    if !T::RAW {
        return;
    }
    // (This short answer fits in the empty buffer of a new connection, so it cannot wait for a slow reader.)
    let _ = (&**socket).write_all(&closing(dated(response)).to_bytes());
    if shared.stopping() {
        return drain(socket, &shared.stopping, MAX_DRAIN);
    }
    let drained = DrainPlace::take(shared).is_some_and(|place| {
        let socket = Arc::clone(socket);
        new_thread(Box::new(move || drain(&socket, &place.0.stopping, MAX_DRAIN))).is_ok()
    });
    if !drained {
        sweep(socket);
    }
}

/// What each thread of `serve` works with.
struct Acceptor<T: Transport> {
    /// Read by the threads that are in `accept`. It is taken out, which closes it, when none is there any more: the
    /// threads that still serve a connection must not keep it open.
    listener: RwLock<Option<TcpListener>>,
    router: Arc<Router<Handler>>,
    shared: Arc<Shared>,
    transport: Arc<T>,
}

impl<T: Transport> Acceptor<T> {
    fn accept(&self) -> io::Result<TcpStream> {
        match &*self.listener.read().unwrap_or_else(|poisoned| poisoned.into_inner()) {
            Some(listener) => listener.accept().map(|(stream, _)| stream),
            None => Err(ErrorKind::NotConnected.into()),
        }
    }

    /// A new thread: it serves `first` and then takes a place in `accept` if one is free. With no `first`, its place
    /// is counted already.
    fn start(self: &Arc<Self>, first: Option<Job>) -> io::Result<()> {
        let acceptor = Arc::clone(self);
        new_thread(Box::new(move || {
            let Acceptor { router, shared, transport, .. } = &*acceptor;
            #[cfg(test)]
            std::thread::sleep(Duration::from_millis(shared.slow_threads.load(Ordering::SeqCst)));
            if first.is_some_and(|job| shared.pool.run(job, &shared.stopping) == Next::Leave) {
                return;
            }
            let patience = Patience { wait: ACCEPT_WAIT, failures: ACCEPT_FAILURES };
            let serve = |job| shared.pool.serve(job, &shared.stopping, &|job| acceptor.start(Some(job)));
            let mut accept = || {
                shared.pool.ready.fetch_add(1, Ordering::SeqCst);
                let accepted = acceptor.accept();
                shared.pool.ready.fetch_sub(1, Ordering::SeqCst);
                accepted
            };
            match accept_connections(&mut accept, &serve, patience, router, shared, transport) {
                // (Its place went to another thread before.)
                Ok(Next::Leave) => {}
                Ok(Next::Accept) => shared.pool.leave(Ok(())),
                Err(e) => shared.pool.leave(Err(e)),
            }
        }))
    }
}

/// Runs the threads of `serve` until none accepts any more, and closes the listener.
fn accept_loop<T: Transport>(listener: TcpListener, router: Router<Handler>, shared: &Arc<Shared>, transport: Arc<T>) -> io::Result<()> {
    let acceptor = Arc::new(Acceptor { listener: RwLock::new(Some(listener)), router: Arc::new(router), shared: Arc::clone(shared), transport });
    shared.pool.places().accepting = 1;
    let result = acceptor.start(None).and_then(|()| shared.pool.ended());
    drop(acceptor.listener.write().unwrap_or_else(|poisoned| poisoned.into_inner()).take());
    result
}

/// Takes connections from `accept` and has each served by `spawn`, until `spawn` says that this thread is to leave
/// (then `Next::Leave`) or the server stops (`Next::Accept`: it would have taken another one). A shortage of the
/// system never ends the server: an `accept` that fails is tried again after `patience.wait`, and a connection
/// that gets no thread is answered 503 (turned away, for a transport that is
/// not raw). Only `patience.failures` failed `accept`s in a row that were not
/// for lack of room (`out_of_room`) end the loop, with the last error.
fn accept_connections<T: Transport>(
    accept: &mut dyn FnMut() -> io::Result<TcpStream>,
    spawn: Spawn,
    patience: Patience,
    router: &Arc<Router<Handler>>,
    shared: &Arc<Shared>,
    transport: &Arc<T>,
) -> io::Result<Next> {
    let mut failed = 0;
    loop {
        let stream = match accept() {
            Ok(stream) => stream,
            // The client went away while it waited, or a signal came: nothing was lost.
            Err(e) if matches!(e.kind(), ErrorKind::Interrupted | ErrorKind::ConnectionAborted | ErrorKind::ConnectionReset) => continue,
            Err(e) => {
                if shared.stopping() {
                    return Ok(Next::Accept);
                }
                if !out_of_room(&e) {
                    failed += 1;
                }
                if failed > patience.failures {
                    return Err(e);
                }
                std::thread::sleep(patience.wait);
                // A `stop` that found no descriptor for its wake-up connection is seen here: the next `accept`
                // may find room, and then it would wait for a client.
                if shared.stopping() {
                    return Ok(Next::Accept);
                }
                continue;
            }
        };
        failed = 0;
        // A connection that cannot be set up (its peer may have gone already,
        // which some systems report here) is dropped, and the loop goes on.
        if stream.set_read_timeout(Some(TIMEOUT)).and_then(|()| stream.set_write_timeout(Some(TIMEOUT))).is_err() {
            continue;
        }
        // An answer in small writes (a streamed one, HTTP/2 frames) must not wait for the client's delayed ACK (Nagle).
        let _ = stream.set_nodelay(true);
        let socket = Arc::new(stream);
        // Counted under the lock that `stop` also takes, after it has set the
        // flag: a connection is either refused here or counted before `stop`
        // looks, never missed in between.
        let mut state = shared.state();
        if shared.stopping() {
            drop(state);
            // This is `stop`'s own wake-up, or a client that came too late.
            turn_away::<T>(&socket, Response::text(503, "shutting down"), shared);
            return Ok(Next::Accept);
        }
        if state.open.saturating_sub(state.switched) >= MAX_CONNECTIONS {
            drop(state);
            turn_away::<T>(&socket, Response::text(503, "busy"), shared);
            continue;
        }
        if !T::RAW && state.handshaking >= MAX_HANDSHAKES {
            drop(state);
            shared.refused.fetch_add(1, Ordering::SeqCst);
            continue;
        }
        let cut = Arc::clone(&socket);
        let id = state.next;
        state.next += 1;
        state.open += 1;
        if !T::RAW {
            state.handshaking += 1;
        }
        state.conns.push(Conn { id, handle: Handle::Socket(cut), handshaking: !T::RAW });
        drop(state);
        let (router, shared, transport) = (Arc::clone(router), Arc::clone(shared), Arc::clone(transport));
        let server = Arc::clone(&shared);
        // (The socket goes with the job, which closes it: no other handle to it may live on here, since `spawn` can
        // come back long after the connection has ended.)
        let job = move || {
            let reserved = serve_connection(&socket, &router, &shared, &*transport, id);
            let mut state = shared.state();
            state.open -= 1;
            if reserved {
                state.switched -= 1;
            }
            state.conns.retain(|conn| conn.id != id);
            drop(state);
            shared.changed.notify_all();
        };
        match spawn(Box::new(job)) {
            Ok(Next::Accept) => {}
            Ok(Next::Leave) => return Ok(Next::Leave),
            Err(_) => {
                // No thread to serve it: give its place back (a stop waits for the
                // open ones to end; the handshake was never begun) and tell the
                // client, as for a full house.
                let mut state = server.state();
                state.open -= 1;
                if !T::RAW {
                    state.handshaking -= 1;
                }
                let refused = state.conns.iter().position(|conn| conn.id == id).map(|at| state.conns.remove(at));
                drop(state);
                server.changed.notify_all();
                if let Some(Conn { handle: Handle::Socket(socket), .. }) = refused {
                    turn_away::<T>(&socket, Response::text(503, "busy"), &server);
                }
            }
        }
    }
}

/// One connection, from its thread's start to its end. True if it took one of the places of `MAX_UPGRADED`, which
/// the caller gives back with the connection's own.
fn serve_connection<T: Transport>(socket: &Arc<TcpStream>, router: &Router<Handler>, shared: &Shared, transport: &T, id: u64) -> bool {
    let Some(mut stream) = set_up(socket, shared, transport, id) else { return false };
    let set_timeout = |wait| {
        let _ = socket.set_read_timeout(Some(wait));
    };
    let set_write_timeout = |wait| {
        let _ = socket.set_write_timeout(Some(wait));
    };
    // Whether this connection took one of the places of `MAX_UPGRADED`.
    let reserved = Cell::new(false);
    let reserve = || {
        let mut state = shared.state();
        let free = state.switched < MAX_UPGRADED;
        if free {
            state.switched += 1;
            reserved.set(true);
        }
        free
    };
    // A client that hangs up early is its own problem, not ours.
    let life = Life {
        stopping: &shared.stopping,
        set_timeout: Some(&set_timeout),
        set_write_timeout: Some(&set_write_timeout),
        timeout: TIMEOUT,
        peer: socket.peer_addr().ok(),
        can_switch: true,
        prior_knowledge: T::RAW,
        reserve: Some(&reserve),
        max_body: shared.max_body(),
        budget: Some(&shared.budget),
        bodies: Some((&shared.bodies, h2::most_bodies(shared.max_body()))),
    };
    // (HTTP/2 ends with its last answer or its GOAWAY, as it does when `run` finds the preface.)
    let ran = if transport.speaks_http2(&stream) { h2::serve(&mut stream, router, &life, Vec::new()).map(|()| End::Answered) } else { run(&mut stream, router, &life) };
    match ran {
        Ok(End::Switch(then, early)) => {
            // The new protocol waits as long as it likes for the peer;
            // a write still may not hang. `stop` cuts it at its deadline
            // (the socket under the stream is the one it cuts).
            let _ = stream.set_read_timeout(None);
            let _ = stream.set_write_timeout(Some(TIMEOUT));
            // What runs there is the program's own and may take this thread's locals with it: the thread ends after.
            TAINTED.set(true);
            // A panic there ends this connection, not the count of
            // open ones, which `stop` waits on.
            let _ = caught(AssertUnwindSafe(move || then(Box::new(stream), early)));
        }
        Ok(End::Answered) => {
            // The transport says goodbye first (TLS: its `close_notify`), while the socket can still be written.
            // The connection keeps its place meanwhile, and a stop that cuts it ends the wait.
            drop(stream);
            drain(socket, &shared.stopping, shared.max_drain());
        }
        // (`drain` shuts the write side down first: see `Transport::cut`.)
        Ok(End::Cut) => {
            transport.cut(&mut stream);
            drain(socket, &shared.stopping, shared.max_drain());
            drop(stream);
        }
        // The same, with nobody to wait for.
        Err(_) => {
            transport.cut(&mut stream);
            let _ = socket.shutdown(How::Write);
            drop(stream);
        }
        Ok(End::Quiet) => {}
    }
    reserved.get()
}

/// `Transport::accept` for one connection, within its `HANDSHAKE_TIMEOUT`: the stream, or None when it failed (it
/// is counted, and its place is free again).
fn set_up<T: Transport>(socket: &Arc<TcpStream>, shared: &Shared, transport: &T, id: u64) -> Option<T::Stream> {
    let deadline = Instant::now() + HANDSHAKE_TIMEOUT;
    let accepted = caught(AssertUnwindSafe(|| transport.accept(socket, deadline))).unwrap_or_else(|_| Err(io::Error::other("accept panicked")));
    if !T::RAW {
        let mut state = shared.state();
        state.handshaking -= 1;
        if let Some(conn) = state.conns.iter_mut().find(|conn| conn.id == id) {
            conn.handshaking = false;
        }
    }
    match accepted {
        Ok(stream) => {
            if !T::RAW {
                // A transport waits in short steps and leaves its last one on the socket: a write that a read
                // causes (TLS answering a key update) would time out at once. Back to what the accept loop set.
                let _ = socket.set_read_timeout(Some(TIMEOUT));
                let _ = socket.set_write_timeout(Some(TIMEOUT));
            }
            Some(stream)
        }
        Err(_) => {
            shared.failed.fetch_add(1, Ordering::SeqCst);
            None
        }
    }
}

impl Stopper {
    /// True once `stop` was called. A handler may look at it, for instance to
    /// fail a readiness check.
    pub fn is_stopping(&self) -> bool {
        self.0.stopping()
    }

    /// How many threads the async mode (`serve_async`) runs now: its event loops, its workers, for a transport with a
    /// `Session` its handshake threads (4, or as many as loops if that is more), and one for each
    /// connection that a `101` handed over. Zero for the mode of one thread per connection.
    pub fn async_threads(&self) -> usize {
        self.0.threads.load(Ordering::SeqCst)
    }

    /// How many connections failed to be set up by the transport and how many were turned away for
    /// `MAX_HANDSHAKES`, since the server started. (Always zero for plain HTTP.)
    pub fn handshakes(&self) -> Handshakes {
        Handshakes { failed: self.0.failed.load(Ordering::SeqCst), refused: self.0.refused.load(Ordering::SeqCst) }
    }

    /// The clean end of a service, in order: waits in `wait` (the request to stop: `Stop::wait` of
    /// `hold_stop`), calls `begin` (make the readiness check fail), goes on serving for `drain` so that a load
    /// balancer sees that and sends no more, then does `stop(deadline)`. So the whole end takes at most `drain`
    /// and `deadline` together; give the platform more than that before it kills (Docker: 10 s by default).
    /// Run it on a thread of its own beside `serve`, and join the thread after `serve` returns. When `wait`
    /// fails, nothing is stopped and its error is returned.
    pub fn stop_after<T>(
        &self,
        wait: impl FnOnce() -> io::Result<T>,
        drain: Duration,
        deadline: Duration,
        begin: impl FnOnce(),
    ) -> io::Result<Report> {
        wait()?;
        begin();
        std::thread::sleep(drain);
        Ok(self.stop(deadline))
    }

    /// Stops the server and waits up to `deadline` for it to finish.
    ///
    /// New connections are refused from now on. A connection waiting for its
    /// next request is closed within `IDLE_TICK`: it looks at the flag, since
    /// Windows can't wake a blocked read from another thread. A request being
    /// read or answered is finished, and its answer says `Connection: close`.
    /// A connection handed over by a `101` (a WebSocket) is not looked at:
    /// it is cut at `deadline` like the rest, unless it ends first.
    /// What is still open when `deadline` ends is cut off, and counted. The
    /// handlers of cut-off connections may still run to their end: when the
    /// program must not wait for them, it exits after `serve` returns.
    ///
    /// Calling it again, from any thread, is harmless.
    pub fn stop(&self, deadline: Duration) -> Report {
        let shared = &*self.0;
        // A deadline past what the clock can hold is none.
        let until = Instant::now().checked_add(deadline);
        // The flag first, then the wake-up: the connection that wakes
        // `accept` must find the flag set.
        shared.stopping.store(true, Ordering::SeqCst);
        // A connection that is still being set up has no request to finish: cut it now, not at the deadline.
        // (The accept loop counts a connection under this lock after looking at the flag, so none is missed.)
        let state = shared.state();
        for conn in state.conns.iter().filter(|conn| conn.handshaking) {
            conn.cut();
        }
        // The async mode has no thread that looks at the flag every `IDLE_TICK`: its tasks are woken to look now.
        #[cfg(any(unix, windows))]
        {
            for conn in &state.conns {
                if let Handle::Task(gate) = &conn.handle {
                    gate.nudge();
                }
            }
            for gate in shared.acceptors.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).iter() {
                gate.nudge();
            }
        }
        let accepting = state.accepting;
        drop(state);
        // The loops of the async mode were woken by the nudge above and are closing the listener. A connection made
        // to wake them would then only be refused, and Windows takes two seconds to say so.
        #[cfg(any(unix, windows))]
        let nudged = !shared.acceptors.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).is_empty();
        #[cfg(not(any(unix, windows)))]
        let nudged = false;
        // One connection for each thread that may be in `accept`: with the flag set each takes one and ends, and no
        // other goes there (`Threads::come_back`). (At least one, for a `serve` that has yet to begin.)
        let threads = shared.pool.places().accepting.max(1);
        let wake = || shared.wake.iter().any(|address| TcpStream::connect_timeout(address, WAKE_TIMEOUT).is_ok());
        let reached = accepting && !nudged && (0..threads).all(|_| wake());
        // Not reached can also mean that a client came first: it ended the
        // loop, and the listener is closed. The loop says so in a moment.
        let patience = Instant::now() + WAKE_TIMEOUT;
        let mut state = shared.state();
        while state.accepting || state.open > 0 {
            let now = Instant::now();
            let mut left = until.map_or(Duration::from_secs(3600), |until| until.saturating_duration_since(now));
            if state.open == 0 && !reached {
                left = left.min(patience.saturating_duration_since(now));
            }
            if left.is_zero() {
                break;
            }
            state = shared.changed.wait_timeout(state, left).unwrap_or_else(|poisoned| poisoned.into_inner()).0;
        }
        let woken = reached || !state.accepting;
        let cut_off = state.open;
        for conn in &state.conns {
            conn.cut();
        }
        let report = *state.report.get_or_insert(Report { cut_off, woken });
        drop(state);
        shared.changed.notify_all();
        report
    }
}

/// Serves `router` on `listener` until the listener is broken for good (see
/// `Server::serve`), one thread per connection. A program that wants to stop
/// it cleanly uses `Server`.
pub fn serve(listener: TcpListener, router: Router<Handler>) -> io::Result<()> {
    Server::new(listener)?.serve(router)
}

/// What a connection needs to know about the server around it.
struct Life<'a> {
    stopping: &'a AtomicBool,
    /// Sets the read timeout of the socket. None for a stream that is not
    /// one, or whose owner set its own timeout: then there is no ticking.
    set_timeout: Option<&'a dyn Fn(Duration)>,
    /// The same for writes.
    set_write_timeout: Option<&'a dyn Fn(Duration)>,
    /// How long one request may take to arrive and one response (or piece)
    /// to leave, as a whole. `TIMEOUT` but in tests.
    timeout: Duration,
    /// The client's address, for `Call::peer`.
    peer: Option<SocketAddr>,
    /// The connection is a real one, whose stream a `101` can hand over (not the stream of `handle`).
    can_switch: bool,
    /// The first bytes may be the preface of HTTP/2 (RFC 9113 section 3.3): a cleartext
    /// transport. A transport that knows by other means (ALPN `h2`) says so with `Transport::speaks_http2`.
    prior_knowledge: bool,
    /// Asked before a `101` is written: whether there is a place for one more
    /// switched connection, which this call then holds. None: no limit.
    reserve: Option<&'a dyn Fn() -> bool>,
    /// The largest request body (`Server::max_body`).
    max_body: usize,
    /// What the body of an HTTP/1 request counts in. None: no bound but `max_body`.
    budget: Option<&'a Arc<Budget>>,
    /// What the request bodies of an HTTP/2 connection count in, together with those of the other connections of
    /// the server, and how many bytes all of them may hold. None: no limit beside `max_body` for each stream.
    bodies: Option<(&'a Arc<h2::Bodies>, usize)>,
}

/// The most that one `write` is given. The timeout of a socket is meant for
/// one wait, and on macOS it counts each wait for room in the buffer, not
/// the whole call: one large `write` to a slow reader would never time out.
const WRITE_SLICE: usize = 64 * 1024;

/// The interim answer to a request that says `Expect: 100-continue`.
const CONTINUE: &[u8] = b"HTTP/1.1 100 Continue\r\n\r\n";

/// Makes the next read wait at most until `deadline`: sets the socket's
/// timeout to what is left, or fails with `TimedOut` when nothing is. The
/// socket's own timeout counts each wait, so a client that sends a byte every
/// few seconds would never trip it; this is called before every read of a
/// request.
fn before_read(life: &Life, deadline: Option<Instant>) -> io::Result<()> {
    let Some(deadline) = deadline else { return Ok(()) };
    let left = deadline.saturating_duration_since(Instant::now());
    if left.is_zero() {
        return Err(ErrorKind::TimedOut.into());
    }
    if let Some(set) = life.set_timeout {
        set(left);
    }
    Ok(())
}

/// Writes all of `bytes` within `life.timeout` of now, in slices, setting the
/// socket's timeout to what is left before each. Fails with `TimedOut` when
/// the client has not taken it all by then.
fn put(stream: &mut impl Write, life: &Life, mut bytes: &[u8]) -> io::Result<()> {
    let deadline = Instant::now().checked_add(life.timeout);
    while !bytes.is_empty() {
        if let Some(deadline) = deadline {
            let left = deadline.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err(ErrorKind::TimedOut.into());
            }
            if let Some(set) = life.set_write_timeout {
                set(left);
            }
        }
        match stream.write(&bytes[..bytes.len().min(WRITE_SLICE)]) {
            Ok(0) => return Err(ErrorKind::WriteZero.into()),
            Ok(n) => bytes = &bytes[n..],
            Err(e) if e.kind() == ErrorKind::Interrupted => {} // by a signal: try again
            Err(e) => return Err(e),
        }
    }
    Ok(())
}

/// Answers the requests on `stream`, one after the other, until one of them
/// closes the connection or the client stops. `Err` also when an answer stopped
/// short (its body failed, or was not as long as it said): the caller has the
/// stream, and must not end it as it ends one whose answer is whole (with TLS:
/// no `close_notify`), since an HTTP/1.0 client has only the end to go by.
pub fn handle(stream: &mut (impl Read + Write), router: &Router<Handler>) -> io::Result<()> {
    handle_from(stream, router, None)
}

/// [`handle`] for a caller that knows who the client is: `peer` is what `Call::peer` gives the handlers.
pub fn handle_from(stream: &mut (impl Read + Write), router: &Router<Handler>, peer: Option<SocketAddr>) -> io::Result<()> {
    let never = AtomicBool::new(false);
    let life = Life { stopping: &never, set_timeout: None, set_write_timeout: None, timeout: TIMEOUT, peer, can_switch: false, prior_knowledge: true, reserve: None, max_body: MAX_BODY, budget: None, bodies: None };
    match run(stream, router, &life)? {
        End::Cut => Err(io::Error::other("the answer stopped short")),
        // (`Switch` is not reached: there is no socket to switch)
        End::Quiet | End::Answered | End::Switch(..) => Ok(()),
    }
}

/// What `router` answers to one request, with no socket: for a program's tests. `target` is the path, with `?query`
/// if it has one. A route that is not there answers 404, another method 405, as `serve` does. The request is not
/// parsed and no limit of a server holds for it (use `handle` to test those), and a `HEAD` answer keeps its body.
/// The layers of `middleware` sit in the router, so they all run; `Call::peer` gives `None`.
pub fn answer(router: &Router<Handler>, method: &str, target: &str, headers: &[(&str, &str)], body: &[u8]) -> Response {
    let (path, query) = match target.split_once('?') {
        Some((path, query)) => (path, Some(query.to_string())),
        None => (target, None),
    };
    let headers = headers.iter().map(|(name, value)| (name.to_string(), value.to_string())).collect();
    let request = Request { method: method.to_string(), path: path.to_string(), query, version: (1, 1), headers };
    h2::call(router, &request, body, None)
}

/// A handler that is given `state`, so that the routes that share one struct need no closure of their own:
/// `.route("GET", "/notes", server::with(&app, list))`.
pub fn with<T: Send + Sync + 'static>(state: &Arc<T>, handler: fn(&T, &Call) -> Response) -> Handler {
    let state = Arc::clone(state);
    Box::new(move |call: &Call| handler(&state, call))
}

/// How a connection ended without an error.
enum End<T> {
    /// Between requests: the client left, sat idle, or the server stops. Nothing it sent is unread.
    Quiet,
    /// With an answer that is the last one, whatever the client still sends: it is drained.
    Answered,
    /// In the middle of an answer: its body failed, or was not as long as it said.
    Cut,
    /// Handed over by a `101`: what serves it, and the bytes read past the request.
    Switch(T, Vec<u8>),
}

fn run(stream: &mut (impl Read + Write), router: &Router<Handler>, life: &Life) -> io::Result<End<Takeover>> {
    // Bytes read past the end of the last request: the start of the next.
    let mut buffer = Vec::new();
    // The client preface of HTTP/2 with prior knowledge (RFC 9113 section 3.3),
    // on the same port: whatever else comes first is HTTP/1.1.
    if life.prior_knowledge {
        match h2::sniff(stream, life, &mut buffer)? {
            h2::Sniff::Http2 => return h2::serve(stream, router, life, buffer).map(|()| End::Answered),
            h2::Sniff::Idle => return Ok(End::Quiet),
            h2::Sniff::Http1 => {}
        }
    }
    // The requests on a connection share one read buffer.
    let mut chunk = [0u8; 4096];
    for served in 1..=MAX_REQUESTS {
        let Some(answer) = next_answer(stream, router, &mut buffer, &mut chunk, life)? else { return Ok(End::Quiet) };
        // A stop closes the connection after the request in hand; pipelined
        // requests behind it are not answered (RFC 9112 section 9.3.2: the
        // client may send them again).
        let keep = answer.keep && served < MAX_REQUESTS && !life.stopping.load(Ordering::SeqCst);
        // A body that ends with the connection (`until_close`, HTTP/1.0) has
        // nothing else to tell the client where it ends (RFC 9112 section
        // 6.3), so the connection must close after it.
        let keep = keep && !ends_at_close(&answer.response, answer.head);
        if answer.response.is_switching() {
            // Only a request that ended cleanly, on a socket, while the
            // server runs, is switched: otherwise the bytes that follow are
            // not the new protocol's, or nobody could serve them.
            let refusal = match () {
                _ if !life.can_switch => Response::text(501, "this connection cannot switch protocols"),
                _ if !keep || answer.head => Response::text(503, "cannot switch protocols now"),
                _ if life.reserve.is_some_and(|reserve| !reserve()) => Response::text(503, "too many switched connections"),
                _ => {
                    put(stream, life, &answer.response.to_head_bytes())?;
                    stream.flush()?;
                    return Ok(answer.response.take_over().map_or(End::Answered, |then| End::Switch(then, buffer)));
                }
            };
            let refusal = closing(dated(refusal));
            // A refused switch still answers a `HEAD` with no body.
            put(stream, life, &if answer.head { refusal.to_head_bytes() } else { refusal.to_bytes() })?;
            stream.flush()?;
            return Ok(End::Answered);
        }
        let response = dated(answer.response);
        let response = if keep { response } else { closing(response) };
        if response.is_streamed() {
            match send_streamed(stream, life, &response, answer.head)? {
                Sent::Whole if keep => continue,
                Sent::Whole | Sent::Refused => return Ok(End::Answered),
                // The client has what it has, and no more may follow it.
                Sent::Cut => return Ok(End::Cut),
            }
        }
        put(stream, life, &if answer.head { response.to_head_bytes() } else { response.to_bytes() })?;
        stream.flush()?;
        if !keep {
            break;
        }
    }
    Ok(End::Answered)
}

struct Answer {
    response: Response,
    /// The request was `HEAD`: send the head only.
    head: bool,
    /// The request ended exactly where `buffer` now starts, and nobody asked
    /// to close: the connection may carry another.
    keep: bool,
}

/// `parse` for a head that is still arriving: `seen` is how much of `buffer` the last call looked at, 0 before
/// the first. Until the blank line is there or the head is too long, `parse` can only ask for more, so only the
/// new bytes are searched for that line: a client that sends a head byte by byte costs its length, not the
/// square of it.
fn parse_more(buffer: &[u8], seen: &mut usize) -> Result<Parsed, Refused> {
    // The line may have begun in the last three bytes of the part that was looked at.
    debug_assert!(*seen <= buffer.len());
    let from = seen.saturating_sub(3);
    *seen = buffer.len();
    if buffer.len() < MAX_HEAD && !blank_line_from(buffer, from) {
        return Ok(Parsed::Incomplete);
    }
    parse(buffer)
}

/// Takes one empty line off the front of `buffer`, once for each request: a server should ignore one before a
/// request line (RFC 9112 section 2.2), as some clients send one after a body.
fn skip_empty_line(buffer: &mut Vec<u8>, seen: &mut usize, skipped: &mut bool) {
    if !*skipped && buffer.starts_with(b"\r\n") {
        buffer.drain(..2);
        (*seen, *skipped) = (0, true);
    }
}

/// Keep the bytes after the head in place while they still take up most
/// of the buffer. A short tail should not hold a large allocation, and
/// an idle connection with no bytes left should give it all back.
fn discard_head(buffer: &mut Vec<u8>, used: usize) {
    if buffer.len() - used > buffer.capacity() / 2 {
        buffer.drain(..used);
    } else {
        *buffer = buffer.split_off(used);
    }
}

/// Reads one request, leaving what follows it in `buffer`. None when the
/// client left, or sat idle, between requests.
fn next_answer(stream: &mut (impl Read + Write), router: &Router<Handler>, buffer: &mut Vec<u8>, chunk: &mut [u8], life: &Life) -> io::Result<Option<Answer>> {
    let end = |response| Ok(Some(Answer { response, head: false, keep: false }));
    // Waiting for the first byte of a request: look up every `IDLE_TICK`.
    let idle_since = Instant::now();
    let mut ticking = buffer.is_empty() && life.set_timeout.is_some();
    // When the request must be in: `timeout` after its first byte, or from
    // now when the start of it is in `buffer` already.
    let mut deadline = if buffer.is_empty() { None } else { Instant::now().checked_add(life.timeout) };
    if let (true, Some(set)) = (ticking, life.set_timeout) {
        set(IDLE_TICK);
    }
    let (mut seen, mut skipped) = (0, false);
    let (request, used) = loop {
        skip_empty_line(buffer, &mut seen, &mut skipped);
        if skipped && buffer.is_empty() && deadline.is_some() {
            // Only the empty line has come: the connection still waits for a request, and a stop ends the wait.
            (deadline, ticking) = (None, life.set_timeout.is_some());
            if let Some(set) = life.set_timeout {
                set(IDLE_TICK);
            }
        }
        match parse_more(buffer, &mut seen) {
            Ok(Parsed::Done(request, used)) => break (request, used),
            Ok(Parsed::Incomplete) => {}
            Err(refused) => return end(refusal(refused)),
        }
        before_read(life, deadline)?;
        let n = match stream.read(chunk) {
            Ok(n) => n,
            Err(e) if buffer.is_empty() && matches!(e.kind(), ErrorKind::TimedOut | ErrorKind::WouldBlock | ErrorKind::Interrupted) => {
                let again = ticking || e.kind() == ErrorKind::Interrupted;
                if again && !life.stopping.load(Ordering::SeqCst) && idle_since.elapsed() < TIMEOUT {
                    continue;
                }
                0
            }
            Err(e) if e.kind() == ErrorKind::Interrupted => continue, // by a signal: `before_read` looks at the deadline
            Err(e) => return Err(e),
        };
        if n == 0 && buffer.is_empty() {
            return Ok(None);
        }
        if n == 0 {
            return end(Response::text(400, "the request ended early"));
        }
        if deadline.is_none() {
            // A request has begun: the slow-client timeout applies, and a stop
            // waits for it.
            deadline = Instant::now().checked_add(life.timeout);
        }
        buffer.extend_from_slice(&chunk[..n]);
        ticking = false;
    };
    discard_head(buffer, used);
    let framing = request.framing().expect("parse checked it");
    let length = if let Framing::Length(n) = framing { n } else { 0 };
    // Past this line the body counts as unread, so each early answer below
    // keeps the connection only when there is no body to leave behind.
    let keep = framing == Framing::Length(0) && !request.wants_close();
    let head = request.method == "HEAD";
    let answer = |response| Ok(Some(Answer { response, head, keep }));
    // Past the parsing, an error still answers a `HEAD` with no body; the
    // connection closes, since the body was not read in full or the handler
    // panicked. `end` above is only for errors before the method could be
    // read.
    let failed = |response| Ok(Some(Answer { response, head, keep: false }));
    if length > life.max_body {
        return Ok(Some(Answer { response: Response::text(413, "body too large"), head, keep: false }));
    }
    let (found, params) = match router.find_request(&request) {
        Found::Route(handler, params) => (handler, params),
        Found::NotFound => return answer(Response::text(404, "not found")),
        Found::NotAllowed(methods) => {
            let allow = methods.join(", ");
            return answer(Response::text(405, "method not allowed").header("Allow", &allow).expect("tokens"));
        }
    };
    // A client that waits for `100 Continue` before it sends the body gets
    // it now, once the head is known to be answerable (the early answers
    // above are the final status it may get instead), and only when none of
    // the body is here yet (RFC 9110 section 10.1.1).
    let has_body = framing == Framing::Chunked || length > 0;
    if has_body && buffer.is_empty() && request.expects_continue() {
        put(stream, life, CONTINUE)?;
        stream.flush()?;
    }
    // Held until the handler has returned.
    let mut share = Share::new(life.budget, life.peer);
    let body = if framing == Framing::Chunked {
        match read_chunked(stream, buffer, chunk, &mut share, life, deadline)? {
            Ok(body) => body,
            Err(response) => return failed(response),
        }
    } else if length == 0 {
        // Everything left in the buffer belongs to what follows this request.
        Vec::new()
    } else {
        let mut body = std::mem::take(buffer);
        *buffer = if body.len() > length { body.split_off(length) } else { Vec::new() };
        while body.len() < length {
            before_read(life, deadline)?;
            let want = (length - body.len()).min(chunk.len());
            let n = match stream.read(&mut chunk[..want]) {
                Err(e) if e.kind() == ErrorKind::Interrupted => continue,
                read => read?,
            };
            if n == 0 {
                return failed(Response::text(400, "the body ended early"));
            }
            body.extend_from_slice(&chunk[..n]);
            if !share.grow(body.len()) {
                return failed(no_room());
            }
        }
        body
    };
    let call = Call { request: &request, params, body: &body, peer: life.peer };
    match caught(AssertUnwindSafe(|| found(&call))) {
        Ok(response) => {
            // HTTP/1.0 has no chunks: a streamed body there ends with the connection.
            let response = if request.version == (1, 0) { response.until_close() } else { response };
            Ok(Some(Answer { response, head, keep: !request.wants_close() }))
        }
        Err(_) => failed(Response::text(500, "internal server error")),
    }
}

/// Reads a chunked body, leaving what follows it in `buffer`. The answer to
/// send instead when it is refused, too large or ends early.
fn read_chunked(stream: &mut impl Read, buffer: &mut Vec<u8>, chunk: &mut [u8], share: &mut Share, life: &Life, deadline: Option<Instant>) -> io::Result<Result<Vec<u8>, Response>> {
    let mut decoder = Decoder::new(chunked::Limits::new(life.max_body));
    loop {
        match decoder.feed(buffer) {
            Ok(used) => buffer.drain(..used),
            Err(chunked::Error::Malformed) => return Ok(Err(Response::text(400, "bad chunked body"))),
            Err(chunked::Error::BodyTooLarge) => return Ok(Err(Response::text(413, "body too large"))),
            Err(chunked::Error::LineTooLong) => return Ok(Err(Response::text(431, "chunk line or trailers too large"))),
        };
        if !share.grow(decoder.body().len()) {
            return Ok(Err(no_room()));
        }
        if decoder.is_done() {
            return Ok(Ok(decoder.into_body()));
        }
        before_read(life, deadline)?;
        let n = match stream.read(chunk) {
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            read => read?,
        };
        if n == 0 {
            return Ok(Err(Response::text(400, "the body ended early")));
        }
        buffer.extend_from_slice(&chunk[..n]);
    }
}

/// The next piece of a streamed body; a panic in the producer is an error.
fn pull(response: &Response) -> Option<io::Result<Vec<u8>>> {
    caught(AssertUnwindSafe(|| response.next_piece())).unwrap_or_else(|_| Some(Err(io::Error::other("a piece panicked"))))
}

/// The first piece shares a write with the head. Later, a piece that
/// needs no framing can go out in the buffer the producer gave us.
fn append_piece(out: &mut Vec<u8>, piece: Vec<u8>, chunked: bool) {
    if chunked {
        http::response::append_chunk(out, &piece);
    } else if out.is_empty() {
        *out = piece;
    } else {
        out.extend_from_slice(&piece);
    }
}

/// What became of a streamed response.
enum Sent {
    Whole,
    /// Its first piece failed: the client got a 500 in its place, which closes the connection.
    Refused,
    /// It stopped short of its end.
    Cut,
}

/// Writes a streamed response. The first piece is read before the head is
/// written, so that its failure is a clean 500, not a 200 that stops.
fn send_streamed(stream: &mut impl Write, life: &Life, response: &Response, head: bool) -> io::Result<Sent> {
    let has_body = !head && response.has_body();
    let mut next = if has_body { Some(pull(response)) } else { None };
    if let Some(Some(Err(_))) = next {
        put(stream, life, &closing(dated(Response::text(500, "internal server error"))).to_bytes())?;
        stream.flush()?;
        return Ok(Sent::Refused);
    }
    // The head goes out with the first piece, which is there already.
    let mut out = response.to_head_bytes();
    if !has_body {
        put(stream, life, &out)?;
        stream.flush()?;
        return Ok(Sent::Whole);
    }
    let promised = response.promised_length();
    let chunked = response.is_chunked();
    let mut sent: u64 = 0;
    loop {
        match next.take().unwrap_or_else(|| pull(response)) {
            Some(Ok(piece)) => {
                sent += piece.len() as u64;
                let too_long = promised.is_some_and(|promised| sent > promised);
                if !too_long {
                    append_piece(&mut out, piece, chunked);
                }
                if !out.is_empty() {
                    put(stream, life, &out)?;
                    stream.flush()?;
                }
                // Keep only our own scratch space, not the producer's allocation.
                if chunked {
                    out.clear();
                } else {
                    out = Vec::new();
                }
                if too_long {
                    return Ok(Sent::Cut);
                }
            }
            None => {
                let whole = !promised.is_some_and(|promised| sent < promised);
                if whole && chunked {
                    out.extend_from_slice(LAST_CHUNK);
                }
                if !out.is_empty() {
                    put(stream, life, &out)?;
                    stream.flush()?;
                }
                return Ok(if whole { Sent::Whole } else { Sent::Cut });
            }
            Some(Err(_)) => return Ok(Sent::Cut),
        }
    }
}

fn refusal(refused: Refused) -> Response {
    match refused {
        Refused::Malformed => Response::text(400, "bad request"),
        Refused::TooLarge => Response::text(431, "request head too large"),
        Refused::Unsupported => Response::text(501, "that transfer coding is not supported"),
        Refused::Version => Response::text(505, "use HTTP/1.1"),
    }
}

/// Whether the body of `response`, as sent, ends only where the connection
/// does: streamed with no chunks and no promised length. A `HEAD` answer, a
/// 204 or a 304 sends no body, so nothing ends there.
fn ends_at_close(response: &Response, head: bool) -> bool {
    response.is_streamed() && !response.is_chunked() && response.promised_length().is_none() && !head && response.has_body()
}

fn closing(response: Response) -> Response {
    response.header("Connection", "close").expect("valid header")
}

/// The second that was last written out, and its `Date`.
static DATE: Mutex<(u64, String)> = Mutex::new((u64::MAX, String::new()));

/// The `Date` of the second `now`, from `cache` if it holds that second.
fn date_of(cache: &mut (u64, String), now: u64) -> &str {
    if cache.0 != now {
        *cache = (now, datetime::http::format(i64::try_from(now).unwrap_or(i64::MAX)));
    }
    &cache.1
}

/// `response` with a `Date` (RFC 9110 section 6.6.1), unless the handler set one, or the answer is interim.
fn dated(response: Response) -> Response {
    if response.status < 200 || response.headers().iter().any(|(name, _)| name.eq_ignore_ascii_case("date")) {
        return response;
    }
    let mut cache = DATE.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    // Read under the lock: a thread that read the clock before another must not put an older second back.
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |since| since.as_secs());
    response.header("Date", date_of(&mut cache, now)).expect("a date is a valid header value")
}

#[cfg(test)]
mod tests;
