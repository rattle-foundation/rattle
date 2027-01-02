//! `secrets`: cloud secret manager clients for GCP Secret Manager, AWS
//! Secrets Manager and Azure Key Vault.
//!
//! Owns: `SecretValue` (whose `Debug` prints `"[redacted]"`), input validation
//! in `secret`, standard Base64 in `base64`, and HTTP/HTTPS clients for all
//! three providers (`gcp`, `aws`, `azure`) built over `client`, `json` and
//! `object_store::sigv4`.
//!
//! Endpoints must carry an explicit scheme: `https://` for any host (using
//! TLS 1.3 with `client::Options.tls` roots), or `http://` for loopback
//! addresses (`localhost`, `127.0.0.1`, `[::1]`) only. Plain `http://` to any
//! non-loopback host is refused before a connection is opened.
//!
//! The properties it keeps, tested in `tests.rs`: secret values, bearer
//! tokens, AWS secret keys and STS session tokens never appear in `Debug`
//! output or in errors (`DetailedError::name` is the server's own word); empty names, control characters, quotes, path
//! traversal segments (`..`) and non-loopback `http://` endpoints are refused
//! before any network request is sent; payloads and names are size-bounded;
//! all three cloud wire protocols and SigV4 signatures are verified against
//! loopback fake servers.

pub mod aws;
pub mod azure;
pub mod base64;
pub mod error;
pub mod gcp;
pub mod secret;

pub use aws::{AwsClient, AwsConfig};
pub use azure::{AzureClient, AzureConfig};
pub use error::{DetailedError, Error};
pub use gcp::{GcpClient, GcpConfig};
pub use secret::{SecretValue, MAX_ENDPOINT, MAX_NAME, MAX_SECRET_SIZE};

use client::request::Request;
use client::{Options, Response};

/// Sends an HTTP request and checks for a 2xx status.
pub(crate) fn send_request(request: &Request, options: &Options) -> Result<Response, DetailedError> {
    let response = client::send(request, options).map_err(|e| {
        Error::Client(match e {
            client::Error::BadUrl(_) => "the URL is not valid",
            client::Error::BadRequest(_) => "the request is not valid",
            client::Error::Connect(_) => "could not connect",
            client::Error::Timeout => "timed out",
            client::Error::Io(_) => "the connection failed",
            client::Error::Malformed(_) => "the answer is malformed",
            client::Error::TooLarge(_) => "the answer is too large",
            #[allow(unreachable_patterns)]
            _ => "the connection could not be secured",
        })
    })?;
    if (200..300).contains(&response.status) {
        Ok(response)
    } else {
        Err(DetailedError::refused(&response))
    }
}

#[cfg(test)]
mod tests;
