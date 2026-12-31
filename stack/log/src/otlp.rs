//! Traces out: the spans of requests, sent to a collector by OTLP over HTTP
//! with JSON (<https://opentelemetry.io/docs/specs/otlp/>).
//!
//! Owns: `Exporter`, the queue of finished spans, the thread that sends them
//! and the JSON of one export request.
//! Never absorbs: the ids (see `trace`), what a span says about a request (see
//! `requests`), sampling, metrics or logs over OTLP, gRPC, protobuf, or TLS:
//! the collector is on the same machine or a private network, as the usual
//! sidecar is.
//!
//! The properties, tested in `tests.rs`:
//! - Recording never waits for the collector and never fails: it holds a lock
//!   only to push. When `QUEUE` spans wait, a new one is dropped and counted.
//! - The memory is bounded: at most `QUEUE` spans wait and `BATCH` are being
//!   sent.
//! - One export has one deadline, `TIMEOUT`, for connecting, writing and
//!   reading the status together.
//! - An answer of 429, 502, 503 or 504, and a failure to connect, write or
//!   read, is tried again, after 1 s and then twice as long each time, up to
//!   30 s. Any other answer that is not 2xx drops the batch, which is counted.

use crate::requests::hex;
use json::Value;
use std::collections::VecDeque;
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

/// The most spans that wait to be sent.
pub const QUEUE: usize = 2048;
/// The most spans in one request to the collector.
pub const BATCH: usize = 256;
/// How long a span waits for others to fill its batch.
const DELAY: Duration = Duration::from_millis(500);
/// The longest one export may take.
pub const TIMEOUT: Duration = Duration::from_secs(5);
const FIRST_WAIT: Duration = Duration::from_secs(1);
const LONGEST_WAIT: Duration = Duration::from_secs(30);

/// One finished request, as a span of kind server.
pub struct Finished {
    pub trace_id: [u8; 16],
    pub span_id: [u8; 8],
    pub parent_id: Option<[u8; 8]>,
    /// The method and the route's pattern, never the path.
    pub method: String,
    pub route: String,
    pub status: u16,
    /// Nanoseconds since 1970.
    pub start: u128,
    pub end: u128,
}

/// What has happened to the spans so far.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Counts {
    /// Taken by the collector.
    pub sent: u64,
    /// Not queued, since `QUEUE` were waiting.
    pub dropped: u64,
    /// Given up after the collector refused them.
    pub refused: u64,
}

#[derive(Default)]
struct State {
    waiting: VecDeque<Finished>,
    /// The thread holds a batch.
    sending: bool,
    /// Someone waits in `flush`, so a batch is not waited for.
    flushing: bool,
    counts: Counts,
}

struct Shared {
    address: String,
    service: String,
    state: Mutex<State>,
    changed: Condvar,
}

impl Shared {
    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

/// Sends spans to one collector. Clones share the queue.
#[derive(Clone)]
pub struct Exporter(Arc<Shared>);

impl Exporter {
    /// An exporter to the collector at `address` (`host:port`, the HTTP port,
    /// usually 4318) for the service named `service`. Starts its thread.
    pub fn new(address: &str, service: &str) -> Result<Exporter, &'static str> {
        let plain = |c: char| c.is_ascii_graphic() && c != '/' && c != '@';
        if !address.chars().all(plain) || !address.rsplit_once(':').is_some_and(|(host, port)| !host.is_empty() && port.parse::<u16>().is_ok()) {
            return Err("the collector's address is host:port, without a scheme or a path");
        }
        if service.is_empty() {
            return Err("the service has no name");
        }
        let shared = Arc::new(Shared { address: address.to_string(), service: service.to_string(), state: Mutex::new(State::default()), changed: Condvar::new() });
        let worker = shared.clone();
        std::thread::spawn(move || run(&worker));
        Ok(Exporter(shared))
    }

    /// Queues `span`, or drops it when the queue is full.
    pub fn record(&self, span: Finished) {
        let mut state = self.0.state();
        if state.waiting.len() >= QUEUE {
            state.counts.dropped = state.counts.dropped.saturating_add(1);
            return;
        }
        state.waiting.push_back(span);
        drop(state);
        self.0.changed.notify_all();
    }

    pub fn counts(&self) -> Counts {
        self.0.state().counts
    }

    /// Waits at most `limit` until nothing is queued or being sent: call it
    /// when the program ends. `false` when the limit passed first.
    pub fn flush(&self, limit: Duration) -> bool {
        // A limit past what the clock can hold is none.
        let until = Instant::now().checked_add(limit);
        let mut state = self.0.state();
        state.flushing = true;
        self.0.changed.notify_all();
        while !state.waiting.is_empty() || state.sending {
            let left = until.map_or(LONGEST_WAIT, |until| until.saturating_duration_since(Instant::now()));
            if left.is_zero() {
                state.flushing = false;
                return false;
            }
            state = self.0.changed.wait_timeout(state, left).unwrap_or_else(PoisonError::into_inner).0;
        }
        state.flushing = false;
        true
    }
}

/// The thread of an exporter: takes a batch, sends it until it is taken or
/// refused, and begins again.
fn run(shared: &Shared) {
    loop {
        let mut state = shared.state();
        while state.waiting.is_empty() {
            state = shared.changed.wait(state).unwrap_or_else(PoisonError::into_inner);
        }
        let full = Instant::now() + DELAY;
        while state.waiting.len() < BATCH && !state.flushing {
            let left = full.saturating_duration_since(Instant::now());
            if left.is_zero() {
                break;
            }
            state = shared.changed.wait_timeout(state, left).unwrap_or_else(PoisonError::into_inner).0;
        }
        let count = state.waiting.len().min(BATCH);
        let batch: Vec<Finished> = state.waiting.drain(..count).collect();
        state.sending = true;
        drop(state);
        let body = encode(&shared.service, &batch);
        let mut wait = FIRST_WAIT;
        // A flush ends one wait between tries: the collector may be back, and the program is about to end.
        let mut hurried = false;
        let taken = loop {
            match send(&shared.address, body.as_bytes()) {
                Ok(200..=299) => break true,
                Ok(429 | 502..=504) | Err(_) => {
                    let until = Instant::now() + wait;
                    let mut state = shared.state();
                    loop {
                        if state.flushing && !hurried {
                            hurried = true;
                            break;
                        }
                        let left = until.saturating_duration_since(Instant::now());
                        if left.is_zero() {
                            break;
                        }
                        state = shared.changed.wait_timeout(state, left).unwrap_or_else(PoisonError::into_inner).0;
                    }
                }
                Ok(_) => break false,
            }
            wait = (wait * 2).min(LONGEST_WAIT);
        };
        let mut state = shared.state();
        let count = batch.len() as u64;
        if taken {
            state.counts.sent = state.counts.sent.saturating_add(count);
        } else {
            state.counts.refused = state.counts.refused.saturating_add(count);
        }
        state.sending = false;
        drop(state);
        shared.changed.notify_all();
    }
}

/// What is left of the time until `until`; an error when nothing is.
fn left(until: Instant) -> std::io::Result<Duration> {
    let left = until.saturating_duration_since(Instant::now());
    if left.is_zero() {
        return Err(std::io::ErrorKind::TimedOut.into());
    }
    Ok(left)
}

/// Posts `body` and gives the status of the answer.
fn send(address: &str, body: &[u8]) -> std::io::Result<u16> {
    let until = Instant::now() + TIMEOUT;
    let mut failed = std::io::Error::from(std::io::ErrorKind::NotFound);
    let mut stream = None;
    for to in address.to_socket_addrs()? {
        match TcpStream::connect_timeout(&to, left(until)?) {
            Ok(connected) => {
                stream = Some(connected);
                break;
            }
            Err(why) => failed = why,
        }
    }
    let Some(mut stream) = stream else { return Err(failed) };
    let head = format!(
        "POST /v1/traces HTTP/1.1\r\nHost: {address}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        body.len()
    );
    let mut request = head.into_bytes();
    request.extend_from_slice(body);
    let mut rest = &request[..];
    while !rest.is_empty() {
        stream.set_write_timeout(Some(left(until)?))?;
        let written = stream.write(rest)?;
        if written == 0 {
            return Err(std::io::ErrorKind::WriteZero.into());
        }
        rest = &rest[written..];
    }
    // Only the status is read: "HTTP/1.1 200".
    let mut answer = [0u8; 12];
    let mut got = 0;
    while got < answer.len() {
        stream.set_read_timeout(Some(left(until)?))?;
        let read = stream.read(&mut answer[got..])?;
        if read == 0 {
            return Err(std::io::ErrorKind::UnexpectedEof.into());
        }
        got += read;
    }
    let text = std::str::from_utf8(&answer).ok().filter(|text| text.starts_with("HTTP/1."));
    text.and_then(|text| text.get(9..)?.parse().ok()).ok_or_else(|| std::io::ErrorKind::InvalidData.into())
}

fn object(entries: Vec<(&str, Value)>) -> Value {
    Value::Object(entries.into_iter().map(|(key, value)| (key.to_string(), value)).collect())
}

fn text(value: &str) -> Value {
    Value::String(value.to_string())
}

fn attribute(key: &str, kind: &str, value: &str) -> Value {
    object(vec![("key", text(key)), ("value", object(vec![(kind, text(value))]))])
}

/// The JSON of one `ExportTraceServiceRequest`: ids in hex, times as decimal
/// strings and enums as numbers, as the OTLP specification says for JSON.
pub(crate) fn encode(service: &str, batch: &[Finished]) -> String {
    let spans = batch.iter().map(|span| {
        let mut entries = vec![("traceId", text(&hex(&span.trace_id))), ("spanId", text(&hex(&span.span_id)))];
        entries.extend(span.parent_id.map(|parent| ("parentSpanId", text(&hex(&parent)))));
        entries.extend([
            ("name", text(&format!("{} {}", span.method, span.route))),
            ("kind", Value::Number(2.0)),
            ("startTimeUnixNano", text(&span.start.to_string())),
            ("endTimeUnixNano", text(&span.end.to_string())),
            (
                "attributes",
                Value::Array(vec![
                    attribute("http.request.method", "stringValue", &span.method),
                    attribute("http.route", "stringValue", &span.route),
                    attribute("http.response.status_code", "intValue", &span.status.to_string()),
                ]),
            ),
        ]);
        if span.status >= 500 {
            entries.push(("status", object(vec![("code", Value::Number(2.0))])));
        }
        object(entries)
    });
    let scope = object(vec![("scope", object(vec![("name", text("log"))])), ("spans", Value::Array(spans.collect()))]);
    let resource = object(vec![("attributes", Value::Array(vec![attribute("service.name", "stringValue", service)]))]);
    let one = object(vec![("resource", resource), ("scopeSpans", Value::Array(vec![scope]))]);
    json::encode(&object(vec![("resourceSpans", Value::Array(vec![one]))]))
}
