//! One server-side HTTP/2 connection (RFC 9113): bytes in, events and bytes
//! out. It checks the client preface, answers SETTINGS and PING, joins
//! HEADERS with their CONTINUATIONs and decodes them with HPACK, keeps the
//! stream states and windows in `stream::Streams`, and turns each error into
//! RST_STREAM or GOAWAY as section 5.4 asks.
//!
//! Pure: the caller reads the socket into `recv`, writes what `take_output`
//! returns, and answers requests with `send_headers` and `send_data`. The
//! server never pushes.

use crate::frame::{self, setting, ErrorCode, Frame, FrameError, DEFAULT_MAX_FRAME_SIZE, LARGEST_MAX_FRAME_SIZE};
use crate::hpack::{Decoder, Encoder, Header, DEFAULT_TABLE_SIZE};
use crate::stream::{State, Streams, DEFAULT_WINDOW};
use std::collections::BTreeSet;

/// The header octets (name, value and 32 for each field, as RFC 9113 section 6.5.2 counts them) that one
/// `recv` hands on before it leaves out the streams that are reset in the same call. The stream limit bounds
/// the requests of live streams only: a reset one makes room for the next, and a few octets of HPACK stand
/// for a list of `max_header_list_size`.
pub const MAX_RESET_HEADERS: usize = 1 << 20;

/// What this server advertises in its first SETTINGS frame.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Config {
    pub max_concurrent_streams: u32,
    /// At least 65,535: the client may fill the default window before it has
    /// seen ours, so a smaller one could not be enforced.
    pub initial_window_size: u32,
    /// From 16,384 to 16,777,215.
    pub max_frame_size: u32,
    pub max_header_list_size: u32,
}

impl Default for Config {
    fn default() -> Config {
        Config {
            max_concurrent_streams: 100,
            initial_window_size: 1 << 20,
            max_frame_size: DEFAULT_MAX_FRAME_SIZE,
            max_header_list_size: 64 << 10,
        }
    }
}

/// What the client did, in the order it did it. A request that is reset before `recv` returns is left out,
/// with its body and its `Reset`, once the call holds more than `MAX_RESET_HEADERS` octets of headers.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Event {
    /// A new request's header list.
    Request { stream: u32, headers: Vec<Header>, end_stream: bool },
    /// Request body bytes. Give them back with `release` once consumed.
    Data { stream: u32, data: Vec<u8>, end_stream: bool },
    /// Trailers, which end the request.
    Trailers { stream: u32, headers: Vec<Header> },
    /// The client reset a stream, or the server did after a stream error.
    Reset { stream: u32, code: ErrorCode },
    /// The client is going away; streams above `last_stream` were not processed.
    GoAway { last_stream: u32, code: ErrorCode },
}

/// A header block still waiting for its CONTINUATION frames.
struct Pending {
    stream: u32,
    end_stream: bool,
    block: Vec<u8>,
}

pub struct Connection {
    config: Config,
    input: Vec<u8>,
    output: Vec<u8>,
    /// How much of the fixed client preface has matched so far.
    preface: usize,
    settings_seen: bool,
    pending: Option<Pending>,
    decoder: Decoder,
    encoder: Encoder,
    streams: Streams,
    peer_max_frame_size: u32,
    /// Set once GOAWAY is sent for a connection error: nothing more is read.
    closed: bool,
    /// The header octets in the events of the `recv` that runs.
    held: usize,
    /// The streams whose request is in those events and that have not been reset. Only for one of them are the
    /// events gone through: a client can draw a stream error on an old stream with every frame.
    fresh: BTreeSet<u32>,
}

impl Connection {
    /// A connection with its SETTINGS frame already queued. `None` when the
    /// config is out of range.
    pub fn new(config: Config) -> Option<Connection> {
        if config.initial_window_size < DEFAULT_WINDOW
            || frame::check_setting(setting::INITIAL_WINDOW_SIZE, config.initial_window_size).is_err()
            || !(DEFAULT_MAX_FRAME_SIZE..=LARGEST_MAX_FRAME_SIZE).contains(&config.max_frame_size)
        {
            return None;
        }
        let mut c = Connection {
            config,
            input: Vec::new(),
            output: Vec::new(),
            preface: 0,
            settings_seen: false,
            pending: None,
            decoder: Decoder::new(DEFAULT_TABLE_SIZE, config.max_header_list_size as usize),
            encoder: Encoder::new(true),
            streams: Streams::new(config.max_concurrent_streams, config.initial_window_size),
            peer_max_frame_size: DEFAULT_MAX_FRAME_SIZE,
            closed: false,
            held: 0,
            fresh: BTreeSet::new(),
        };
        let params = vec![
            (setting::ENABLE_PUSH, 0),
            (setting::MAX_CONCURRENT_STREAMS, config.max_concurrent_streams),
            (setting::INITIAL_WINDOW_SIZE, config.initial_window_size),
            (setting::MAX_FRAME_SIZE, config.max_frame_size),
            (setting::MAX_HEADER_LIST_SIZE, config.max_header_list_size),
        ];
        c.queue(&Frame::Settings { ack: false, params });
        // The connection window is not set by SETTINGS (6.9.2): open it up front.
        let extra = config.initial_window_size - DEFAULT_WINDOW;
        if extra > 0 {
            c.streams.widen_recv(extra);
            c.queue(&Frame::WindowUpdate { stream: 0, increment: extra });
        }
        Some(c)
    }

    /// True once the connection has failed and sent GOAWAY; the caller writes
    /// the remaining output and closes the socket.
    pub fn is_closed(&self) -> bool {
        self.closed
    }

    pub fn state(&self, stream: u32) -> State {
        self.streams.state(stream)
    }

    /// Bytes to write to the socket.
    pub fn take_output(&mut self) -> Vec<u8> {
        std::mem::take(&mut self.output)
    }

    fn queue(&mut self, f: &Frame) {
        frame::encode(f, &mut self.output);
    }

    /// Reads what arrived from the socket and returns what the client did.
    pub fn recv(&mut self, bytes: &[u8]) -> Vec<Event> {
        let mut events = Vec::new();
        self.held = 0;
        self.fresh = BTreeSet::new();
        if self.closed {
            return events;
        }
        let mut bytes = bytes;
        if self.preface < frame::PREFACE.len() {
            let want = &frame::PREFACE[self.preface..];
            let n = want.len().min(bytes.len());
            if bytes[..n] != want[..n] {
                self.fail_connection(ErrorCode::PROTOCOL_ERROR);
                return events;
            }
            self.preface += n;
            bytes = &bytes[n..];
        }

        // A frame split over reads needs contiguous bytes. Otherwise decode
        // straight from the caller's slice and keep only an unfinished tail.
        let buffered = !self.input.is_empty();
        if buffered {
            self.input.extend_from_slice(bytes);
        }
        let len = if buffered { self.input.len() } else { bytes.len() };
        let mut at = 0;
        while !self.closed && at < len {
            let input = if buffered { &self.input[at..] } else { &bytes[at..] };
            let (f, used) = match frame::decode(input, self.config.max_frame_size) {
                Ok(Some(found)) => found,
                Ok(None) => break,
                Err(mut e) => {
                    // A frame that cannot be parsed: a stream error still has its
                    // length, so skip just that frame. A HEADERS frame's block was
                    // not decoded, so the HPACK tables are out of step: end the
                    // connection instead (section 5.4.1 allows it). So does any frame
                    // between a HEADERS and its last CONTINUATION (section 6.10).
                    let length = frame_length(input);
                    if matches!(e, FrameError::Stream(..)) && (input[3] == 0x1 || self.pending.is_some()) {
                        e = FrameError::Connection(ErrorCode::PROTOCOL_ERROR);
                    }
                    self.error(e, &mut events);
                    if self.closed || len - at < frame::HEADER_LEN + length {
                        break;
                    }
                    at += frame::HEADER_LEN + length;
                    continue;
                }
            };
            let flow_len = (used - frame::HEADER_LEN) as u32;
            at += used;
            if let Err(e) = self.handle(f, flow_len, &mut events) {
                self.error(e, &mut events);
            }
        }
        if buffered {
            if at != 0 {
                self.input.drain(..at);
            }
        } else if !self.closed && at < len {
            self.input.extend_from_slice(&bytes[at..]);
        }
        events
    }

    fn error(&mut self, e: FrameError, events: &mut Vec<Event>) {
        match e {
            FrameError::Connection(code) => self.fail_connection(code),
            // RST_STREAM is never sent for an idle stream (RFC 9113 section 6.4),
            // so the whole connection ends instead (section 5.4 allows it).
            FrameError::Stream(stream, code) if self.streams.state(stream) == State::Idle => self.fail_connection(code),
            FrameError::Stream(stream, code) => {
                self.streams.send_reset(stream);
                self.queue(&Frame::RstStream { stream, code });
                if !self.forget(stream, events) {
                    events.push(Event::Reset { stream, code });
                }
            }
        }
    }

    fn fail_connection(&mut self, code: ErrorCode) {
        let last_stream = self.streams.last_peer();
        self.queue(&Frame::GoAway { last_stream, code, debug: Vec::new() });
        self.closed = true;
    }

    fn handle(&mut self, f: Frame, flow_len: u32, events: &mut Vec<Event>) -> Result<(), FrameError> {
        let protocol = FrameError::Connection(ErrorCode::PROTOCOL_ERROR);
        // The client's first frame is SETTINGS (section 3.4).
        if !self.settings_seen && !matches!(f, Frame::Settings { ack: false, .. }) {
            return Err(protocol);
        }
        // A header block's CONTINUATIONs come next, on its stream (6.10).
        if let Some(p) = &mut self.pending {
            let Frame::Continuation { stream, end_headers, block } = f else {
                return Err(protocol);
            };
            if stream != p.stream {
                return Err(protocol);
            }
            p.block.extend_from_slice(&block);
            if p.block.len() > self.config.max_header_list_size as usize + self.config.max_frame_size as usize {
                return Err(FrameError::Connection(ErrorCode::ENHANCE_YOUR_CALM));
            }
            if end_headers {
                let p = self.pending.take().expect("pending checked above");
                return self.headers(p.stream, p.end_stream, &p.block, events);
            }
            return Ok(());
        }
        match f {
            Frame::Headers { stream, end_stream, end_headers, block, .. } => {
                if end_headers {
                    self.headers(stream, end_stream, &block, events)
                } else {
                    self.pending = Some(Pending { stream, end_stream, block });
                    Ok(())
                }
            }
            Frame::Continuation { .. } => Err(protocol),
            Frame::Data { stream, end_stream, data } => {
                // Sent before the client saw our RST_STREAM: dropped, with no second one.
                let late = self.streams.was_reset(stream);
                if let Err(e) = self.streams.recv_data(stream, flow_len, end_stream) {
                    // A refused frame still used the connection window: give it back.
                    if let FrameError::Stream(..) = e {
                        for f in self.streams.release(0, flow_len)? {
                            self.queue(&f);
                        }
                        if late {
                            if end_stream {
                                self.streams.end_reset(stream);
                            }
                            return Ok(());
                        }
                    }
                    return Err(e);
                }
                // Padding is not handed on, so give its share back now.
                let padding = flow_len - data.len() as u32;
                if padding > 0 {
                    for f in self.streams.release(stream, padding)? {
                        self.queue(&f);
                    }
                }
                if !data.is_empty() || end_stream {
                    events.push(Event::Data { stream, data, end_stream });
                }
                Ok(())
            }
            Frame::Priority { .. } => Ok(()),
            Frame::RstStream { stream, code } => {
                let was_live = !matches!(self.streams.state(stream), State::Idle | State::Closed);
                self.streams.recv_reset(stream)?;
                if was_live && !self.forget(stream, events) {
                    events.push(Event::Reset { stream, code });
                }
                Ok(())
            }
            Frame::Settings { ack: true, .. } => Ok(()),
            Frame::Settings { ack: false, params } => {
                self.settings_seen = true;
                for (id, value) in params {
                    match id {
                        // The client says how much it can keep; we never keep more than the default for it.
                        setting::HEADER_TABLE_SIZE => self.encoder.set_max_table_size((value as usize).min(DEFAULT_TABLE_SIZE)),
                        setting::INITIAL_WINDOW_SIZE => self.streams.recv_initial_window(value)?,
                        setting::MAX_FRAME_SIZE => self.peer_max_frame_size = value,
                        _ => {}
                    }
                }
                self.queue(&Frame::Settings { ack: true, params: Vec::new() });
                Ok(())
            }
            // Only a server may push (section 8.4).
            Frame::PushPromise { .. } => Err(protocol),
            Frame::Ping { ack: false, data } => {
                self.queue(&Frame::Ping { ack: true, data });
                Ok(())
            }
            Frame::Ping { ack: true, .. } => Ok(()),
            Frame::GoAway { last_stream, code, .. } => {
                events.push(Event::GoAway { last_stream, code });
                Ok(())
            }
            Frame::WindowUpdate { stream, increment } => self.streams.recv_window_update(stream, increment),
            Frame::Unknown { .. } => Ok(()),
        }
    }

    fn headers(&mut self, stream: u32, end_stream: bool, block: &[u8], events: &mut Vec<Event>) -> Result<(), FrameError> {
        // Decode first, even for a stream about to be refused: the dynamic
        // table must stay in step with the client's.
        let headers = self.decoder.decode(block).map_err(|_| FrameError::Connection(ErrorCode::COMPRESSION_ERROR))?;
        // Trailers that were on their way when the server reset the stream.
        if self.streams.was_reset(stream) {
            if end_stream {
                self.streams.end_reset(stream);
            }
            return Ok(());
        }
        let new = self.streams.state(stream) == State::Idle;
        self.streams.recv_headers(stream, end_stream)?;
        self.held += list_size(&headers);
        if new {
            self.fresh.insert(stream);
        }
        events.push(if new {
            Event::Request { stream, headers, end_stream }
        } else {
            Event::Trailers { stream, headers }
        });
        Ok(())
    }

    /// Called for a stream that was just reset. Once this `recv` holds more than `MAX_RESET_HEADERS`, takes
    /// out the events of a request that the caller has not seen yet, gives its body's room back to the
    /// connection, and says so: the caller then has nothing to be told a reset of.
    fn forget(&mut self, stream: u32, events: &mut Vec<Event>) -> bool {
        // Only the first reset: after a `Reset` that was handed on, its request stays too.
        if !self.fresh.remove(&stream) || self.held <= MAX_RESET_HEADERS {
            return false;
        }
        let Some(at) = events.iter().rposition(|e| matches!(e, Event::Request { stream: s, .. } if *s == stream)) else {
            return false;
        };
        for event in events.split_off(at) {
            match event {
                Event::Request { stream: s, headers, .. } | Event::Trailers { stream: s, headers } if s == stream => {
                    self.held -= list_size(&headers);
                }
                Event::Data { stream: s, data, .. } if s == stream => {
                    // The stream is gone, so this is the connection's window, which was charged for them.
                    // A reset stream's octets are still counted as unreleased, so this cannot fail.
                    let _ = self.release(stream, data.len() as u32);
                }
                other => events.push(other),
            }
        }
        true
    }

    /// Request body bytes the application has consumed: queues the
    /// WINDOW_UPDATE frames that let the client send more.
    pub fn release(&mut self, stream: u32, n: u32) -> Result<(), FrameError> {
        for f in self.streams.release(stream, n)? {
            self.queue(&f);
        }
        Ok(())
    }

    /// Sends a response head or trailers, split into HEADERS and
    /// CONTINUATION frames that fit the client's SETTINGS_MAX_FRAME_SIZE.
    pub fn send_headers(&mut self, stream: u32, headers: &[Header], end_stream: bool) -> Result<(), FrameError> {
        self.streams.send_headers(stream, end_stream)?;
        let mut block = Vec::new();
        self.encoder.encode(headers, &mut block);
        let max = self.peer_max_frame_size as usize;
        let mut chunks = block.chunks(max);
        let first = chunks.next().unwrap_or(&[]).to_vec();
        let rest: Vec<&[u8]> = chunks.collect();
        self.queue(&Frame::Headers { stream, end_stream, end_headers: rest.is_empty(), priority: None, block: first });
        for (i, chunk) in rest.iter().enumerate() {
            let end_headers = i + 1 == rest.len();
            self.queue(&Frame::Continuation { stream, end_headers, block: chunk.to_vec() });
        }
        Ok(())
    }

    /// Sends as much of `data` as the flow-control windows allow, in frames
    /// that fit the client's SETTINGS_MAX_FRAME_SIZE, and returns how much
    /// went. `end_stream` is sent only with the last byte; send the rest once
    /// a WINDOW_UPDATE arrives.
    pub fn send_data(&mut self, stream: u32, data: &[u8], end_stream: bool) -> Result<usize, FrameError> {
        if !matches!(self.streams.state(stream), State::Open | State::HalfClosedRemote) {
            return Err(FrameError::Connection(ErrorCode::INTERNAL_ERROR));
        }
        let n = data.len().min(self.streams.send_capacity(stream) as usize);
        let all = n == data.len();
        let max = self.peer_max_frame_size as usize;
        let mut sent = 0;
        loop {
            let len = (n - sent).min(max);
            let last = sent + len == n;
            let end = all && end_stream && last;
            self.streams.send_data(stream, len as u32, end)?;
            if len > 0 || end {
                self.queue(&Frame::Data { stream, end_stream: end, data: data[sent..sent + len].to_vec() });
            }
            sent += len;
            if last {
                return Ok(n);
            }
        }
    }

    /// Resets one of the client's streams, for example when the handler fails.
    pub fn reset(&mut self, stream: u32, code: ErrorCode) {
        self.streams.send_reset(stream);
        self.queue(&Frame::RstStream { stream, code });
    }

    /// Starts a graceful shutdown: tells the client the last stream that will
    /// be answered.
    pub fn go_away(&mut self) {
        self.go_away_for(ErrorCode::NO_ERROR);
    }

    /// The same with the reason `code`, as `ENHANCE_YOUR_CALM` to a client that asks too much.
    pub fn go_away_for(&mut self, code: ErrorCode) {
        let last_stream = self.streams.last_peer();
        self.queue(&Frame::GoAway { last_stream, code, debug: Vec::new() });
    }
}

fn list_size(headers: &[Header]) -> usize {
    headers.iter().map(|h| h.name.len() + h.value.len() + 32).sum()
}

fn frame_length(input: &[u8]) -> usize {
    u32::from_be_bytes([0, input[0], input[1], input[2]]) as usize
}
