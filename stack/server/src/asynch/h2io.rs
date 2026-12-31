//! HTTP/2 in the async mode: one task for the connection, which owns the state (`h2::H2`) and the socket, and the
//! workers for what may block.
//!
//! Owns: handing each complete request to a worker while it goes on reading, sending the answers that are ready
//! side by side, a frame of each in turn, and the bounds that this needs. Never absorbs: what HTTP/2 says
//! (`h2.rs`, the `http2` crate), which is the same in both modes.
//!
//! The bounds. At most `MAX_ASYNC_HANDLERS` handlers and pieces of one connection run or wait for a worker at once,
//! also those whose stream the client has reset, so that resets buy no more work; a connection that has ended
//! keeps its place until they are done. One that resets `MAX_ASYNC_RESETS` more streams than it lets be answered
//! is ended with ENHANCE_YOUR_CALM. Request bodies of all connections together are at most `MAX_ASYNC_BODIES`,
//! shared out by address. Nothing is read while
//! what is to be written waits, so a client that does not read cannot make answers to its PINGs pile up.
//!
//! An answer whose client gives no window is paced as in `serve` (`MIN_RATE`), but it is reset alone and the
//! others go on. The connection has a time of its own for when every answer waits for a window, twice the
//! timeout, which only data that goes out gives back: a client that asks again for each answer that is given up is
//! ended with ENHANCE_YOUR_CALM.

use super::{blocking_job, guarded, session_read, Io, Stop, SESSION_READ};
use crate::h2::{call, sendable, Charge, H2, Outgoing, Pushed, Task, MIN_RATE};
use crate::{pull, End};
use http::response::Response;
use http2::frame::ErrorCode;
use std::collections::{BTreeMap, VecDeque};
use std::future::Future;
use std::io::{self, ErrorKind};
use std::pin::Pin;
use std::sync::{Arc, Mutex};
use std::task::{Poll, Waker};
use std::time::{Duration, Instant};

/// How many handlers and pieces of one HTTP/2 connection are at the workers at once.
pub const MAX_ASYNC_HANDLERS: usize = 4;

/// The most bytes of request bodies that the HTTP/2 connections of one server hold together, in both modes, of which one address
/// (an IPv6 one: its first 64 bits) may hold at most as much as is still free: half of it when no other holds any.
/// A request that would pass that is reset with REFUSED_STREAM, which tells the client that it may send it again.
pub const MAX_ASYNC_BODIES: usize = 64 * 1024 * 1024;

/// A client may reset this many streams more than the answers it has taken.
pub const MAX_ASYNC_RESETS: usize = 100;

/// The most of one DATA frame: then it is the next stream's turn.
const FRAME: usize = 16 * 1024;

/// About how many bytes of bodies are queued before they are written.
const BATCH: usize = 64 * 1024;

type Piece = Option<io::Result<Vec<u8>>>;

/// What a worker hands back.
enum Done {
    Answer { stream: u32, response: Response, head: bool, first: Option<Piece> },
    Piece { stream: u32, piece: Piece },
}

#[derive(Default)]
struct Inbox(Mutex<(VecDeque<Done>, Option<Waker>)>);

impl Inbox {
    fn push(&self, done: Done) {
        let waker = {
            let mut inbox = self.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
            inbox.0.push_back(done);
            inbox.1.take()
        };
        if let Some(waker) = waker {
            waker.wake();
        }
    }

    fn pop(&self) -> Option<Done> {
        self.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).0.pop_front()
    }

    /// Ready when something is in it; else `waker` is woken when something comes.
    fn poll(&self, waker: &Waker) -> bool {
        let mut inbox = self.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        if inbox.0.is_empty() {
            inbox.1 = Some(waker.clone());
        }
        !inbox.0.is_empty()
    }
}

/// An answer on its way.
struct Sending {
    response: Response,
    out: Outgoing,
    /// Its next piece is at a worker.
    pulling: bool,
    stop_body: bool,
    /// How much longer the client may leave its window shut, and since when it has.
    patience: Duration,
    blocked: Option<Instant>,
}

struct Connection<'a> {
    io: &'a Io,
    h2: H2,
    inbox: Arc<Inbox>,
    /// Jobs at the workers.
    running: usize,
    sending: BTreeMap<u32, Sending>,
    /// The order of turns.
    turns: VecDeque<u32>,
    answered: usize,
    /// The last time an answer ended.
    active: Instant,
    /// How much longer every answer may wait for a window, and since when they all do.
    grace: Duration,
    shut: Option<Instant>,
}

/// Why the wait ended.
enum Woke {
    Read(Vec<u8>),
    Ended(io::Result<()>),
    /// Something else is to be looked at.
    Look,
}

pub(super) async fn serve(io: &Io) -> io::Result<End<Response>> {
    let mut h2 = H2::new();
    h2.max_body = io.ctx.shared.max_body();
    h2.bound_bodies(Arc::clone(&io.ctx.bodies), io.peer, crate::h2::most_bodies(h2.max_body));
    let inbox = Arc::new(Inbox::default());
    let mut connection = Connection { io, h2, inbox, running: 0, sending: BTreeMap::new(), turns: VecDeque::new(), answered: 0, active: Instant::now(), grace: io.ctx.config.timeout.saturating_mul(2), shut: None };
    let ran = connection.run().await;
    // The jobs still at the workers keep this connection's place, so that their queue has a bound.
    while connection.running > 0 {
        let inbox = &connection.inbox;
        guarded(&io.gate, None, None, std::future::poll_fn(|cx| if inbox.poll(cx.waker()) { Poll::Ready(()) } else { Poll::Pending }))
            .await
            .map_err(|_| io::Error::from(ErrorKind::ConnectionAborted))?;
        while connection.inbox.pop().is_some() {
            connection.running -= 1;
        }
    }
    ran
}

impl Connection<'_> {
    async fn run(&mut self) -> io::Result<End<Response>> {
        let io = self.io;
        let Some(seam) = &io.session else { return Err(ErrorKind::Unsupported.into()) };
        let timeout = io.ctx.config.timeout;
        let mut chunk = vec![0u8; 4096];
        let (mut draining, mut ended) = (false, false);
        loop {
            // What has arrived.
            while !ended && !self.h2.is_closed() {
                match session_read(seam, &mut chunk) {
                    Some(Ok(0)) => ended = true,
                    Some(Ok(n)) => self.h2.receive(&chunk[..n])?,
                    Some(Err(e)) => return Err(e),
                    None => break,
                }
            }
            while let Some(done) = self.inbox.pop() {
                self.take(done)?;
            }
            self.h2.expire(timeout);
            self.expire();
            if self.shut.is_some_and(|since| since.elapsed() >= self.grace) {
                self.h2.calm();
                self.put().await?;
                return Ok(End::Answered);
            }
            while !self.h2.is_closed() {
                let Some(task) = self.h2.next_within(self.running < MAX_ASYNC_HANDLERS) else { break };
                self.begin(task)?;
            }
            if self.h2.resets() > self.answered + MAX_ASYNC_RESETS {
                self.h2.calm();
                self.put().await?;
                return Ok(End::Answered);
            }
            if !draining && io.ctx.shared.stopping() {
                draining = true;
                self.h2.drain();
            }
            let busy = self.send()?;
            if let Some(since) = self.shut.take() {
                self.grace = self.grace.saturating_sub(since.elapsed());
            }
            if !self.sending.is_empty() && self.sending.values().all(|sending| sending.blocked.is_some()) {
                self.shut = Some(Instant::now());
            }
            self.put().await?;
            if self.h2.is_closed() {
                return Ok(End::Answered);
            }
            // Whether there is nothing left to answer, but what waits for a window or a request's end.
            let idle = self.running == 0 && self.sending.is_empty() && !busy;
            if idle && self.h2.quiet() && (draining || self.h2.peer_gone()) {
                self.h2.drain();
                self.put().await?;
                return Ok(End::Answered);
            }
            // (nothing more can come from a client that has closed, so no window either)
            if ended && self.running == 0 && !busy {
                return Ok(End::Answered);
            }
            let patience = if self.h2.quiet() { timeout } else { timeout * 2 };
            let idle_until = if self.running == 0 && self.sending.is_empty() { self.active.checked_add(patience) } else { None };
            if idle_until.is_some_and(|until| Instant::now() >= until) {
                self.h2.drain();
                self.put().await?;
                return Ok(End::Answered);
            }
            let shut_until = self.shut.and_then(|since| since.checked_add(self.grace));
            let until = [idle_until, self.h2.next_expiry(timeout), self.next_shut(), shut_until].into_iter().flatten().min();
            if !seam.borrow().unread.is_empty() {
                let bytes = std::mem::take(&mut seam.borrow_mut().unread);
                io.take_in(seam, bytes, true, Instant::now().checked_add(timeout)).await?;
                continue;
            }
            // Nothing is in hand: one byte first, so that an idle connection holds no buffer.
            let most = if idle && self.h2.quiet() { 1 } else { SESSION_READ };
            if most == 1 {
                chunk = Vec::new();
            }
            let woke = self.wait(most, until, !draining, busy, ended).await?;
            if chunk.is_empty() {
                chunk = vec![0u8; 4096];
            }
            match woke {
                Woke::Read(bytes) => {
                    io.take_in(seam, bytes, false, Instant::now().checked_add(timeout)).await?;
                    if most == 1 {
                        // (the rest of what begins here)
                        let more = self.wait(SESSION_READ, None, false, true, false).await?;
                        if let Woke::Read(bytes) = more {
                            io.take_in(seam, bytes, false, Instant::now().checked_add(timeout)).await?;
                        }
                    }
                }
                // The socket just ends: not the client's word, but nothing more will come.
                Woke::Ended(read) => {
                    read?;
                    return Err(ErrorKind::UnexpectedEof.into());
                }
                Woke::Look => {}
            }
        }
    }

    /// Waits for the client, a worker, a time or a stop; with `busy`, only looks whether the client has said
    /// something. Dropping the read loses nothing: a wait for a socket has taken no byte.
    async fn wait(&self, most: usize, until: Option<Instant>, watch_stop: bool, busy: bool, ended: bool) -> io::Result<Woke> {
        let io = self.io;
        let inbox = &self.inbox;
        let mut bytes = vec![0u8; if ended { 0 } else { most }];
        let stopping = watch_stop.then_some(&io.ctx.shared.stopping);
        let woke = {
            let mut read = std::pin::pin!(io.stream.read(&mut bytes));
            let wait = std::future::poll_fn(|cx| {
                if !ended {
                    if let Poll::Ready(read) = Pin::new(&mut read).poll(cx) {
                        return Poll::Ready(Some(read));
                    }
                }
                if busy || inbox.poll(cx.waker()) {
                    return Poll::Ready(None);
                }
                Poll::Pending
            });
            guarded(&io.gate, stopping, until, wait).await
        };
        Ok(match woke {
            Ok(Some(Ok(0))) => Woke::Ended(Ok(())),
            Ok(Some(Ok(n))) => {
                bytes.truncate(n);
                Woke::Read(bytes)
            }
            Ok(Some(Err(e))) => Woke::Ended(Err(e)),
            Ok(None) | Err(Stop::Timeout | Stop::Stopping) => Woke::Look,
            Err(Stop::Cut) => return Err(ErrorKind::ConnectionAborted.into()),
        })
    }

    /// Writes what is queued, within the timeout.
    async fn put(&mut self) -> io::Result<()> {
        let out = self.h2.output();
        if out.is_empty() {
            return Ok(());
        }
        self.io.put(&out).await
    }

    fn begin(&mut self, task: Task) -> io::Result<()> {
        match task {
            Task::Run { stream, request, body, charge } => {
                let router = Arc::clone(&self.io.ctx.router);
                let peer = self.io.peer;
                self.job(stream, move || {
                    let head = request.method == "HEAD";
                    let mut response = sendable(call(&router, &request, &body, peer));
                    drop::<Option<Charge>>(charge);
                    // As in `serve`, the first piece is read before the head is sent, so that its failure is a 500.
                    let mut first = (response.is_streamed() && !head && response.has_body()).then(|| pull(&response));
                    if matches!(first, Some(Some(Err(_)))) {
                        (response, first) = (Response::text(500, "internal server error"), None);
                    }
                    Done::Answer { stream, response, head, first }
                });
                Ok(())
            }
            Task::Send { stream, response, head, stop_body } => self.start(stream, response, head, None, stop_body),
        }
    }

    fn job(&mut self, stream: u32, job: impl FnOnce() -> Done + Send + 'static) {
        self.running += 1;
        let inbox = Arc::clone(&self.inbox);
        let panicked = move || Done::Answer { stream, response: Response::text(500, "internal server error"), head: false, first: None };
        self.io.ctx.workers.submit(Box::new(move || inbox.push(blocking_job(job).unwrap_or_else(panicked))));
    }

    fn take(&mut self, done: Done) -> io::Result<()> {
        self.running -= 1;
        match done {
            // (a stream that was reset meanwhile has no one to answer)
            Done::Answer { stream, response, head, first } => {
                if self.h2.live(stream) && !self.sending.contains_key(&stream) {
                    self.start(stream, response, head, first, false)?;
                }
            }
            Done::Piece { stream, piece } => {
                if let Some(sending) = self.sending.get_mut(&stream) {
                    sending.pulling = false;
                    if !sending.out.give(piece) {
                        self.h2.cut(stream);
                        self.sending.remove(&stream);
                    }
                }
            }
        }
        Ok(())
    }

    /// Sends the head of `response`, and takes on its body.
    fn start(&mut self, stream: u32, mut response: Response, head: bool, first: Option<Piece>, stop_body: bool) -> io::Result<()> {
        let Some(mut out) = self.h2.start(stream, &mut response, head)? else {
            self.finished(stream, stop_body);
            return Ok(());
        };
        if let Some(first) = first {
            if !out.give(first) {
                self.h2.cut(stream);
                return Ok(());
            }
        }
        self.sending.insert(stream, Sending { response, out, pulling: false, stop_body, patience: self.io.ctx.config.timeout, blocked: None });
        self.turns.push_back(stream);
        Ok(())
    }

    fn finished(&mut self, stream: u32, stop_body: bool) {
        if stop_body {
            self.h2.stop_body(stream);
        }
        self.sending.remove(&stream);
        self.answered += 1;
        self.active = Instant::now();
    }

    /// Queues a frame of each answer in turn, until about `BATCH` bytes are queued or none can go on. True when it
    /// stopped for the batch.
    fn send(&mut self) -> io::Result<bool> {
        let timeout = self.io.ctx.config.timeout;
        let mut queued = 0;
        // How many turns went by since one of them queued something.
        let mut passed = 0;
        while passed < self.turns.len() && queued < BATCH {
            let Some(stream) = self.turns.pop_front() else { break };
            let Some(sending) = self.sending.get_mut(&stream) else { continue };
            // (one that is gone leaves the turns, and is none of those that went by)
            if !self.h2.live(stream) {
                self.sending.remove(&stream);
                continue;
            }
            passed += 1;
            self.turns.push_back(stream);
            if sending.out.needs_piece() {
                if !sending.pulling && self.running < MAX_ASYNC_HANDLERS {
                    sending.pulling = true;
                    let response = sending.response.clone();
                    let failed = || Some(Err(io::Error::other("a piece panicked")));
                    self.running += 1;
                    let inbox = Arc::clone(&self.inbox);
                    self.io.ctx.workers.submit(Box::new(move || {
                        let piece = blocking_job(move || pull(&response)).unwrap_or_else(failed);
                        inbox.push(Done::Piece { stream, piece });
                    }));
                }
                continue;
            }
            match self.h2.push(&mut sending.out, FRAME)? {
                Pushed::Gone => {
                    self.sending.remove(&stream);
                }
                Pushed::Sent { bytes, blocked, done } => {
                    if bytes > 0 {
                        passed = 0;
                        queued += bytes;
                        if let Some(since) = sending.blocked.take() {
                            sending.patience = sending.patience.saturating_sub(since.elapsed());
                        }
                        let bought = Duration::from_secs_f64(bytes as f64 / MIN_RATE);
                        sending.patience = timeout.min(sending.patience + bought);
                        self.grace = timeout.saturating_mul(2).min(self.grace.saturating_add(bought));
                    }
                    if blocked && sending.blocked.is_none() {
                        sending.blocked = Some(Instant::now());
                    }
                    if done {
                        let stop_body = sending.stop_body;
                        self.finished(stream, stop_body);
                    }
                }
            }
        }
        Ok(queued >= BATCH)
    }

    /// Resets the answers whose client left its window shut for too long.
    fn expire(&mut self) {
        let shut = |sending: &Sending| sending.blocked.is_some_and(|since| since.elapsed() >= sending.patience);
        let late: Vec<u32> = self.sending.iter().filter(|(_, sending)| shut(sending)).map(|(id, _)| *id).collect();
        for stream in late {
            self.sending.remove(&stream);
            self.h2.cancel(stream, ErrorCode::CANCEL);
            self.active = Instant::now();
        }
    }

    /// When the first of the shut windows has had its time.
    fn next_shut(&self) -> Option<Instant> {
        self.sending.values().filter_map(|sending| sending.blocked?.checked_add(sending.patience)).min()
    }
}
