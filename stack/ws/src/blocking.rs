//! A `Connection` run over any blocking stream: send a message, wait for
//! the next one, close.
//!
//! Owns: `Socket`.
//! Never absorbs: opening the stream or the handshake (the `server` and
//! `client` crates), a clock (the stream's own timeouts are the deadline),
//! or what a message means.
//! The properties it keeps, tested in `tests.rs`: `recv` gives the data
//! messages in the order they came and answers what is owed on the way (a
//! pong for each ping, the close that ends the handshake), so the peer
//! never waits for one; it gives `None` once the peer's close has come and
//! been answered, or if the answer can't be written (the peer is gone, say).
//! After that and after our own close nothing more is
//! read; a fault of the peer sends the close frame for it once and is an
//! `InvalidData` error, as is a stream that ends before a close; `close`
//! sends our close and reads until the peer's, dropping messages that come
//! in between (section 7.1.2), so both ends finish the closing handshake. After a write that failed, nothing
//! more is written: part of a frame may be on the way, and on Windows a send that timed out may still arrive.

use crate::close::{CloseCode, Error};
use crate::connection::{Connection, State};
use crate::decode::{Event, Message};
use crate::encode::SendError;
use std::io::{self, ErrorKind, Read, Write};
use std::ops::Range;

/// The most that [`Socket::close`] reads and drops while it waits for the peer's close. What a peer had on the way
/// when our close went out is bounded by the buffers of the two systems, a few MiB, and by the message that it was
/// writing; a peer that sends more than this has not looked for our close, and `close` would never return.
pub const CLOSE_MAX_BYTES: usize = 64 << 20;
/// The same in frames, for a peer that sends frames with little or nothing in them.
pub const CLOSE_MAX_FRAMES: u64 = 1 << 20;

const GAVE_UP: &str = "the peer sent too much after our close, and no close of its own";

/// One end of a WebSocket over `S`, after the handshake.
pub struct Socket<S: Read + Write> {
    stream: S,
    connection: Connection,
    buffer: Vec<u8>,
    /// Bytes in `buffer` not yet given to the connection.
    unread: Range<usize>,
    /// A write failed: the stream may hold part of a frame.
    broken: bool,
    /// `close` stopped waiting: nothing more is read.
    gave_up: bool,
}

impl<S: Read + Write> Socket<S> {
    /// A socket over `stream`, whose handshake is done. `early` are bytes
    /// read past the handshake: the first of the frames.
    pub fn new(stream: S, connection: Connection, early: Vec<u8>) -> Socket<S> {
        Socket { stream, connection, unread: 0..early.len(), buffer: early, broken: false, gave_up: false }
    }

    /// The stream, to set its timeouts, say.
    pub fn get_ref(&self) -> &S {
        &self.stream
    }

    /// The stream, given back.
    pub fn into_inner(self) -> S {
        self.stream
    }

    pub fn state(&self) -> State {
        self.connection.state()
    }

    /// Sends a whole text message.
    pub fn send_text(&mut self, text: &str) -> io::Result<()> {
        let frame = self.connection.text(text, true).map_err(refused)?;
        self.write(&frame)
    }

    /// Sends a whole binary message.
    pub fn send_binary(&mut self, data: &[u8]) -> io::Result<()> {
        let frame = self.connection.binary(data, true).map_err(refused)?;
        self.write(&frame)
    }

    /// Waits for the next data message. `None` when the peer has closed and
    /// our answer is sent or can't be (the peer is gone, say), or when the connection was closed before.
    pub fn recv(&mut self) -> io::Result<Option<Message>> {
        if self.gave_up {
            return Err(io::Error::new(ErrorKind::InvalidData, GAVE_UP));
        }
        loop {
            if matches!(self.connection.state(), State::Closed | State::CloseReceived) {
                return Ok(None);
            }
            let event = match self.receive() {
                Ok(event) => event,
                Err(error) => {
                    if let Some(frame) = self.connection.fail(error) {
                        let _ = self.write(&frame);
                    }
                    return Err(io::Error::new(ErrorKind::InvalidData, error.reason()));
                }
            };
            match event {
                Some(Event::Message(message)) => return Ok(Some(message)),
                Some(event) => {
                    if let Some(frame) = self.connection.answer(&event) {
                        let sent = self.write(&frame);
                        // The peer has said its last, and may be gone: whatever keeps the answer from it loses nothing.
                        if !matches!(event, Event::Close(_)) {
                            sent?;
                        }
                    }
                }
                None => self.fill()?,
            }
        }
    }

    /// Starts the closing handshake with `code` and `reason`, and reads
    /// until the peer's close comes. Nothing more is sent or given after it.
    pub fn close(&mut self, code: CloseCode, reason: &str) -> io::Result<()> {
        if self.connection.state() == State::Open {
            let frame = self.connection.close(code, reason).map_err(refused)?;
            self.write(&frame)?;
        }
        if self.gave_up {
            return Err(io::Error::new(ErrorKind::InvalidData, GAVE_UP));
        }
        let (mut dropped, before) = (0usize, self.connection.frames());
        while self.connection.state() == State::CloseSent {
            let start = self.unread.start;
            let event = self.receive().map_err(|error| io::Error::new(ErrorKind::InvalidData, error.reason()))?;
            dropped = dropped.saturating_add(self.unread.start - start);
            let over = dropped > CLOSE_MAX_BYTES || self.connection.frames() - before > CLOSE_MAX_FRAMES;
            if over && self.connection.state() == State::CloseSent {
                self.gave_up = true;
                self.buffer = Vec::new();
                self.unread = 0..0;
                return Err(io::Error::new(ErrorKind::InvalidData, GAVE_UP));
            }
            if event.is_none() {
                self.fill()?;
            }
        }
        Ok(())
    }

    /// Leave the next frame in place, even when one read brought many.
    fn receive(&mut self) -> Result<Option<Event>, Error> {
        let (used, event) = self.connection.receive(&self.buffer[self.unread.clone()])?;
        self.unread.start += used;
        Ok(event)
    }

    /// Reads more of the stream. Its end before a close is an error.
    fn fill(&mut self) -> io::Result<()> {
        // With no event the decoder took all the input. A failed read must
        // leave nothing to decode, even if it wrote into the buffer.
        self.unread = 0..0;
        self.buffer.resize(8192, 0);
        let n = loop {
            match self.stream.read(&mut self.buffer) {
                Err(e) if e.kind() == ErrorKind::Interrupted => {}
                result => break result?,
            }
        };
        if n == 0 {
            return Err(io::Error::new(ErrorKind::UnexpectedEof, "the connection ended before a close"));
        }
        self.unread.end = n;
        Ok(())
    }

    fn write(&mut self, frame: &[u8]) -> io::Result<()> {
        if self.broken {
            return Err(io::Error::new(ErrorKind::BrokenPipe, "an earlier write failed"));
        }
        let written = self.stream.write_all(frame).and_then(|()| self.stream.flush());
        self.broken = written.is_err();
        written
    }
}

fn refused(error: SendError) -> io::Error {
    io::Error::new(ErrorKind::NotConnected, format!("{error:?}"))
}
