//! Errors for cloud secret manager clients.
//!
//! Owns: `Error`, which describes input validation, transport, HTTP status,
//! JSON and base64 failures without ever including secret values, and
//! `DetailedError`, which adds the name that the service gives a refusal.

use std::fmt;

/// What went wrong when fetching or validating a secret.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    /// A secret name, version, project, endpoint or token is empty, contains
    /// control characters, quotes or path traversal segments. Refused before
    /// anything is sent.
    BadInput(&'static str),
    /// The signing date given by the caller does not exist.
    BadDate(&'static str),
    /// A name, endpoint or secret payload exceeds its size limit.
    TooLarge(&'static str),
    /// The cloud service returned a non-2xx HTTP status code.
    Http(u16),
    /// The HTTP client could not complete the exchange.
    Client(&'static str),
    /// The JSON response was malformed or missing the expected secret field.
    Json(&'static str),
    /// The base64 payload could not be decoded.
    Base64(&'static str),
    /// The secret does not have the checksum that came with it.
    Checksum,
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::BadInput(w) => write!(f, "bad input: {w}"),
            Error::BadDate(w) => write!(f, "bad date: {w}"),
            Error::TooLarge(w) => write!(f, "too large: {w}"),
            Error::Http(status) => write!(f, "server returned HTTP {status}"),
            Error::Client(w) => write!(f, "client error: {w}"),
            Error::Json(w) => write!(f, "json error: {w}"),
            Error::Base64(w) => write!(f, "base64 error: {w}"),
            Error::Checksum => f.write_str("the secret does not match its checksum"),
        }
    }
}

impl std::error::Error for Error {}

/// An `Error`, and the name that the service gave it if it refused the request.
/// Never the service's message, in which it may repeat what was sent.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DetailedError {
    error: Error,
    name: Option<String>,
}

impl DetailedError {
    /// What went wrong. For a refusal it is `Error::Http` with the status.
    pub fn error(&self) -> &Error {
        &self.error
    }

    /// `error()`, by value: `map_err(DetailedError::into_error)?` in a function that returns
    /// an `Error`. There is no `From` for that in 0.1.x: with a second `From` for `Error`,
    /// `map_err(|e| e.into())?` on an `Error` no longer builds, as its type is then open.
    pub fn into_error(self) -> Error {
        self.error
    }

    /// The name of a refusal, such as `ResourceNotFoundException` (AWS),
    /// `PERMISSION_DENIED` (Google) or `SecretNotFound` (Azure). AWS gives
    /// status 400 for nearly everything, so there only the name tells one
    /// refusal from another. `None` if the answer has none. It is the server's
    /// word: a server that puts the token there has up to 64 characters of it shown.
    pub fn name(&self) -> Option<&str> {
        self.name.as_deref()
    }

    /// The refusal in `response`.
    pub(crate) fn refused(response: &client::Response) -> DetailedError {
        DetailedError { error: Error::Http(response.status), name: refusal_name(&response.body) }
    }
}

impl From<Error> for DetailedError {
    fn from(error: Error) -> DetailedError {
        DetailedError { error, name: None }
    }
}

impl fmt::Display for DetailedError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match &self.name {
            None => self.error.fmt(f),
            Some(name) => write!(f, "{} ({name})", self.error),
        }
    }
}

impl std::error::Error for DetailedError {}

/// The longest name that is kept.
const MAX_ERROR_NAME: usize = 64;

/// All three services answer in JSON: AWS with `{"__type": NAME}`, Azure with
/// `{"error": {"code": NAME}}`, and Google with
/// `{"error": {"code": 404, "status": NAME}}`, whose `code` is a number.
fn refusal_name(body: &[u8]) -> Option<String> {
    let body = json::decode(std::str::from_utf8(body).ok()?).ok()?;
    let said = body.get("error").unwrap_or(&body);
    ["status", "code", "__type"].iter().find_map(|field| {
        // AWS may put a namespace and `#` before the name, and `:` and an address after it.
        let name = said.get(field)?.as_str()?.split(':').next()?.rsplit('#').next()?;
        let name: String = name
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.'))
            .take(MAX_ERROR_NAME)
            .collect();
        (!name.is_empty()).then_some(name)
    })
}
