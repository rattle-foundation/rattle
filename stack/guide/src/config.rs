//! The settings from the environment, all read and checked before the
//! program listens, so that a wrong one stops the start and not a request.
//! The `PG...` variables are `database::config_from`'s.

use std::time::Duration;

/// Every `GUIDE_...` variable that the program reads. Any other one is named in the log, since it is most likely
/// a misspelling. It is no error: a container host can add variables of its own that begin the same way.
pub const NAMES: [&str; 8] = [
    "GUIDE_PRODUCTION",
    "GUIDE_PLAIN_HTTP",
    "GUIDE_SESSION_KEY",
    "GUIDE_DATABASE_CONNECTIONS",
    "GUIDE_DRAIN_SECONDS",
    "GUIDE_METRICS_ADDRESS",
    "GUIDE_CLIENT_HEADER",
    "GUIDE_OTLP_ADDRESS",
];

/// What the environment sets, apart from the database.
#[derive(Debug, PartialEq, Eq)]
pub struct Env {
    /// `GUIDE_PRODUCTION=1`: this is the real service. It refuses to start without a database or a
    /// `GUIDE_SESSION_KEY`, or with `GUIDE_PLAIN_HTTP=1`.
    pub production: bool,
    /// `false` only with `GUIDE_PLAIN_HTTP=1`.
    pub secure: bool,
    /// `GUIDE_SESSION_KEY`: the key that signs session cookies, 32 bytes or more. Without it, which only a
    /// try may do, each start makes its own, so a restart signs everybody out and two copies do not know each other's sessions.
    pub session_key: Option<String>,
    /// `GUIDE_DATABASE_CONNECTIONS` (8): the most connections to PostgreSQL at once.
    pub connections: usize,
    /// `GUIDE_DRAIN_SECONDS` (3): how long `/readyz` says 503 before the program stops taking requests.
    pub drain: Duration,
    /// `GUIDE_METRICS_ADDRESS`: where `/metrics` is served; keep it private. Without it there is none.
    pub metrics_address: Option<String>,
    /// `GUIDE_CLIENT_HEADER`: behind a proxy, the header in which it puts the client's address.
    pub client_header: Option<String>,
    /// `GUIDE_OTLP_ADDRESS`: the OpenTelemetry collector that gets a span for each request, `host:port`.
    pub traces_address: Option<String>,
}

/// A whole number from `name`, within `low..=high`; `default` when it is not set.
fn number(var: &dyn Fn(&str) -> Option<String>, name: &str, default: u64, low: u64, high: u64) -> Result<u64, String> {
    let Some(text) = var(name) else { return Ok(default) };
    match text.parse() {
        Ok(n) if (low..=high).contains(&n) => Ok(n),
        _ => Err(format!("{name} is not a number from {low} to {high}")),
    }
}

/// Reads and checks the settings; `var` gives a variable. A message never
/// holds the value of the key.
pub fn env_from(var: &dyn Fn(&str) -> Option<String>) -> Result<Env, String> {
    let flag = |name: &str| match var(name).as_deref() {
        None | Some("0") => Ok(false),
        Some("1") => Ok(true),
        Some(_) => Err(format!("{name} is 1 or 0")),
    };
    let (production, secure) = (flag("GUIDE_PRODUCTION")?, !flag("GUIDE_PLAIN_HTTP")?);
    if production && !secure {
        return Err("GUIDE_PLAIN_HTTP=1 is not for GUIDE_PRODUCTION=1".into());
    }
    let session_key = var("GUIDE_SESSION_KEY");
    if session_key.as_ref().is_some_and(|key| key.len() < 32) {
        return Err("GUIDE_SESSION_KEY is shorter than 32 bytes".into());
    }
    if production && session_key.is_none() {
        return Err("GUIDE_PRODUCTION=1 needs GUIDE_SESSION_KEY, 32 bytes or more: a key made at each start \
                    signs everybody out at a restart, and two copies do not know each other's sessions"
            .into());
    }
    let header = var("GUIDE_CLIENT_HEADER");
    // The name of a header, not a whole line of one: a name that no request can have would give every client
    // the same bucket.
    let name = |text: &str| !text.is_empty() && text.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    if header.as_deref().is_some_and(|text| !name(text)) {
        return Err("GUIDE_CLIENT_HEADER is not the name of a header, such as X-Real-IP".into());
    }
    Ok(Env {
        production,
        secure,
        session_key,
        connections: number(var, "GUIDE_DATABASE_CONNECTIONS", 8, 1, 100)? as usize,
        drain: Duration::from_secs(number(var, "GUIDE_DRAIN_SECONDS", 3, 0, 60)?),
        metrics_address: var("GUIDE_METRICS_ADDRESS"),
        client_header: header,
        traces_address: var("GUIDE_OTLP_ADDRESS"),
    })
}
