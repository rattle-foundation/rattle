//! The errors of the client, and what each one means for the connection.

use std::fmt;
use std::io;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    /// No address was found for the host (`NotFound`), or nothing accepted the connection.
    Connect(io::ErrorKind),
    /// The deadline passed. The connection is unusable afterwards.
    Timeout,
    /// The connection failed after it was made (including: the server closed it).
    Io(io::ErrorKind),
    /// The secure channel failed: the certificate was refused (the name, the
    /// chain, the time, the signature), the server answered with something
    /// that is not TLS or asked for a client certificate, it sent an alert, or
    /// it was gone before the handshake was done.
    Tls(tls::stream::Error),
    /// The server sent something that is not the protocol. The connection is
    /// unusable afterwards.
    Protocol(&'static str),
    /// A reply is over a limit (depth, element count, bulk size, line
    /// length, reply size). The connection is unusable afterwards.
    TooLarge(&'static str),
    /// The server replied with an error (`-ERR ...` or a RESP3 blob error).
    /// The connection stays usable: the error reply is a whole reply, and the
    /// next command can be sent on this connection. (But not after an error
    /// that the server sent before it was asked anything: it turned the
    /// connection away, and the connection is unusable.)
    Server(String),
    /// Our own check refused the call before anything was sent.
    BadRequest(&'static str),
    /// An earlier error left the connection in a state nobody can know.
    Unusable,
}

impl Error {
    /// Whether the connection can carry on after this error. A server error
    /// reply and our own refusals leave it usable; everything else leaves it
    /// unusable.
    pub fn leaves_connection_usable(&self) -> bool {
        match self {
            Error::Server(_) | Error::BadRequest(_) => true,
            _ => false,
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Connect(io::ErrorKind::NotFound) => f.write_str("cannot connect: no address was found for the host"),
            // std has no kind for some errors of the system, and Rattle's std has none for too many open files.
            Error::Connect(k) if k.to_string() == "uncategorized error" => {
                f.write_str("cannot connect: an error of the system without a name here, perhaps too many open files")
            }
            Error::Connect(k) => write!(f, "cannot connect: {k}"),
            Error::Timeout => f.write_str("timed out"),
            Error::Io(k) => write!(f, "connection failed: {k}"),
            Error::Tls(e) => e.fmt(f),
            Error::Protocol(w) => write!(f, "protocol error: {w}"),
            Error::TooLarge(w) => write!(f, "too large: {w}"),
            Error::Server(m) => write!(f, "server error: {m}"),
            Error::BadRequest(w) => write!(f, "bad request: {w}"),
            Error::Unusable => f.write_str("the connection is unusable after an earlier error"),
        }
    }
}

impl std::error::Error for Error {}
