//! Runs the guide app: `guide [ADDRESS]`, by default 0.0.0.0:8080 (the port
//! can also come from `PORT`, as container platforms set it).
//!
//! The data is in PostgreSQL when `PGHOST` is set, with `PGPORT` (5432),
//! `PGUSER`, `PGPASSWORD` and `PGDATABASE` as `psql` reads them, and in
//! memory otherwise. `PGSSLMODE=verify-full` with `PGSSLROOTCERT=FILE` adds
//! TLS (see `database::config_from`). The other settings are in `config`.
//!
//! On `SIGTERM` or Ctrl-C the program stops cleanly: `/readyz` says 503 for
//! `GUIDE_DRAIN_SECONDS`, then it takes no new connection, finishes what it
//! has for at most `STOP_SECONDS`, and ends. A stop that comes before it
//! listens ends it at once.

use std::io::Write;
use guide::config::{env_from, NAMES};
use guide::database::{config_from, Database};
use guide::store::{Memory, Store};
use guide::Settings;
use http::router::Router;
use log::otlp::Exporter;
use log::{field, Level, Logger, Sink};
use metrics::{Registry, Shutdown};
use server::{Handler, Server, Stopper};
use session::signed::Keys;
use std::net::TcpListener;
use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// How long a stop waits for requests in hand before it cuts them off.
const STOP_SECONDS: u64 = 5;

fn var(name: &str) -> Option<String> {
    std::env::var(name).ok()
}

/// Looks at the names before the values are read: a value that is not UTF-8 would be read as not set.
fn check_names(logger: &Logger) -> Result<(), String> {
    for (name, value) in std::env::vars_os() {
        let Some(name) = name.to_str() else { continue };
        let ours = name.starts_with("GUIDE_");
        if (ours || name.starts_with("PG") || name == "PORT") && value.to_str().is_none() {
            return Err(format!("{name} is not UTF-8"));
        }
        if ours && !NAMES.contains(&name) {
            logger.log(Level::Warn, "a setting that this program does not know", || vec![field("name", name)]);
        }
    }
    Ok(())
}

fn listen(address: &str) -> Result<TcpListener, String> {
    TcpListener::bind(address).map_err(|why| format!("cannot listen on {address}: {why}"))
}

fn run() -> Result<(), String> {
    // Before any thread is started: see `server::hold_stop`.
    let stop = server::hold_stop().map_err(|why| why.to_string())?;
    let logger = Logger::new(Sink::stderr(), Level::Info);
    // What a stop has to stop, once the program listens. Until then there is nothing to finish: a stop ends the
    // program at once, also while it waits for the database or for another copy's migrations.
    let serving: Arc<Mutex<Option<(Stopper, Shutdown, Duration)>>> = Arc::new(Mutex::new(None));
    let stopping = {
        let (serving, log) = (serving.clone(), logger.clone());
        std::thread::spawn(move || {
            if let Err(why) = stop.wait() {
                return log.log(Level::Error, "cannot wait for a stop", || vec![field("error", why.to_string())]);
            }
            let Some((stopper, shutdown, drain)) = serving.lock().unwrap_or_else(PoisonError::into_inner).take() else {
                log.log(Level::Info, "stopped before listening", Vec::new);
                std::process::exit(0);
            };
            log.log(Level::Info, "stopping", || vec![field("drain_seconds", drain.as_secs())]);
            match stopper.stop_after(|| Ok(()), drain, Duration::from_secs(STOP_SECONDS), || shutdown.begin()) {
                Ok(report) => log.log(Level::Info, "stopped", || vec![field("cut_off", report.cut_off)]),
                Err(why) => log.log(Level::Error, "cannot stop", || vec![field("error", why.to_string())]),
            }
        })
    };
    check_names(&logger)?;
    let env = env_from(&var)?;
    let read = |path: &str| std::fs::read_to_string(path).map_err(|why| why.to_string());
    let store: Box<dyn Store> = match config_from(&var, &read)? {
        Some(config) => {
            logger.log(Level::Info, "store: PostgreSQL", || {
                ["PGHOST", "PGPORT", "PGDATABASE"].iter().filter_map(|name| Some(field(&name.to_lowercase(), var(name)?))).collect()
            });
            Box::new(Database::connect(config, env.connections).map_err(|why| why.0)?)
        }
        None if env.production => return Err("GUIDE_PRODUCTION=1 needs a database, and PGHOST is not set".into()),
        None => {
            logger.log(Level::Warn, "store: memory (no PGHOST), so the data is gone when the program ends", Vec::new);
            Box::new(Memory::default())
        }
    };
    let key = match env.session_key {
        Some(key) => key.into_bytes(),
        None => {
            let mut key = [0u8; 32];
            crypto::random::fill(&mut key).map_err(|why| why.to_string())?;
            key.to_vec()
        }
    };
    let registry = Registry::new();
    let traces = env.traces_address.map(|address| Exporter::new(&address, "guide")).transpose()?;
    let settings = Settings {
        keys: Keys::new(&[&key]).map_err(|why| format!("{why:?}"))?,
        secure: env.secure,
        iterations: auth::password::RECOMMENDED_ITERATIONS,
        now: Box::new(|| SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |since| since.as_secs())),
        random: Box::new(|buf| crypto::random::fill(buf).is_ok()),
        logger: logger.clone(),
        client_header: env.client_header,
        traces: traces.clone(),
    };
    let (router, shutdown) = guide::app(store, settings, &registry)?;

    if let Some(address) = env.metrics_address {
        let listener = listen(&address)?;
        let private = Router::new().route("GET", "/metrics", registry.handler() as Handler);
        std::thread::spawn(move || server::serve(listener, private));
    }

    let address = std::env::args().nth(1).unwrap_or_else(|| format!("0.0.0.0:{}", var("PORT").unwrap_or_else(|| "8080".into())));
    let listener = listen(&address)?;
    let bound = listener.local_addr().map_err(|why| why.to_string())?.to_string();
    let server = Server::new(listener).map_err(|why| why.to_string())?;
    *serving.lock().unwrap_or_else(PoisonError::into_inner) = Some((server.stopper(), shutdown, env.drain));
    logger.log(Level::Info, "listening", || vec![field("address", bound.as_str())]);
    server.serve(router).map_err(|why| why.to_string())?;
    // `serve` returns without an error only after a stop, so the thread ends.
    let _ = stopping.join();
    // The spans of the last requests.
    if let Some(traces) = traces {
        traces.flush(Duration::from_secs(1));
    }
    Ok(())
}

fn main() {
    if let Err(why) = run() {
        let _ = writeln!(std::io::stderr(), "guide: {why}");
        std::process::exit(1);
    }
}
