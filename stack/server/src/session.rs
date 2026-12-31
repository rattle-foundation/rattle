//! What stands between a socket and HTTP in the async mode: bytes in, bytes out.
//!
//! Owns: the `Session` trait, which a `Transport` whose protocol can be driven without blocking hands to
//! `Server::serve_async` (`Transport::session`). Never absorbs: sockets, waits, deadlines or limits, which stay
//! with the connection's task in `asynch.rs`; and any protocol (the `https` crate has TLS).

use http::response::Wire;
use std::io;
use std::net::TcpStream;

/// One connection of a protocol under HTTP, as a state machine with no socket and no clock: the server reads the
/// socket and gives the bytes to `receive`, writes what `output` returns, and reads and writes the bytes of HTTP
/// with `read` and `write`. No call of it may wait.
///
/// After any call, `output` may hold bytes (an answer of the protocol itself): the server writes them before it
/// waits for the client again.
pub trait Session: Send + 'static {
    /// Bytes that came from the socket. Says how many it took; the rest is offered again after `read` has given
    /// what waits and `output` was written. An `Err` ends the connection, after what `output` holds (an alert).
    ///
    /// While `handshaking`, this is called on a thread of its own, since a handshake may cost the processor time.
    fn receive(&mut self, bytes: &[u8]) -> io::Result<usize>;

    /// The bytes that have to go to the socket now, and takes them out of the session.
    fn output(&mut self) -> Vec<u8>;

    /// Bytes of HTTP that have arrived, at most `buffer.len()` (which is not 0). `Ok(0)` only when the client has
    /// ended its side as the protocol says (for TLS: `close_notify`), so that a cut request is never taken for a
    /// whole one; `WouldBlock` while nothing has come.
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize>;

    /// Bytes of HTTP to send. Takes what fits under the session's own bound and says how many, 0 when `output`
    /// has to be written first. An `Err` when nothing more can be sent.
    fn write(&mut self, data: &[u8]) -> io::Result<usize>;

    /// Whether the connection is still being set up: no request is read before it is not. A set-up that fails is
    /// an `Err` of `receive`.
    fn handshaking(&self) -> bool {
        false
    }

    /// Whether the set-up agreed on HTTP/2 (for TLS: ALPN `h2`), as `Transport::speaks_http2`. Asked once, after
    /// the set-up.
    fn speaks_http2(&self) -> bool {
        false
    }

    /// Says that our side ends here and nothing is missing (TLS: `close_notify`), in `output`.
    fn close(&mut self) {}

    /// Says that the end which comes now is a fault (TLS: an error alert), in `output`: see `Transport::cut`.
    fn abort(&mut self) {}

    /// The connection as a blocking stream over `socket`, for what a `101` hands over, which runs on a thread of
    /// its own. `unread` are the bytes of the socket that `receive` has not taken. What it still has for `read`
    /// is read first; when the stream is dropped it says `close`.
    fn into_wire(self: Box<Self>, socket: TcpStream, unread: Vec<u8>) -> Box<dyn Wire>;
}
