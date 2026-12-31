//! Runs the notes example: `notes [ADDRESS] [--tls CHAIN KEY]`, by default 127.0.0.1:8080, and
//! 0.0.0.0 with `--tls`, `NOTES_SECURE=1` or a `PORT` (which container platforms set, and which
//! also gives the port). With `--tls` it speaks
//! HTTPS, with the certificate chain and the key read from those PEM files.
//!
//! `NOTES_DB` is the database file (default `notes.db` in the current
//! folder). `NOTES_KEY` is the key that signs cookies, 32 bytes or more; without
//! it a new key is made at each start, and everyone signs in again after a
//! restart. `NOTES_SECURE=1` says that a proxy ends TLS in front of the app
//! (with `--tls` the app knows it is secure).
//! `NOTES_CLIENT_HEADER` names the header in which that proxy puts the client's
//! address (for example `X-Real-IP`), for the limit on sign in attempts; leave it
//! out unless the proxy always replaces that header.

use notes::store::Store;
use notes::Config;
use session::signed::Keys;
use std::net::TcpListener;
use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // Before any thread is started: see `server::hold_stop`.
    let stop = server::hold_stop()?;
    let args: Vec<String> = std::env::args().skip(1).collect();
    let behind_tls = std::env::var("NOTES_SECURE").is_ok_and(|v| v == "1");
    let options = match notes::parse_args(&args, std::env::var("PORT").ok().as_deref(), behind_tls) {
        Ok(options) => options,
        Err(message) => {
            notes::log_line(&message);
            std::process::exit(2);
        }
    };
    let tls = match &options.tls {
        Some((chain, key)) => match https::Tls::from_pem_files(chain, key) {
            Ok(tls) => Some(tls),
            Err(error) => {
                notes::log_line(&error.to_string());
                std::process::exit(1);
            }
        },
        None => None,
    };
    let path = PathBuf::from(std::env::var("NOTES_DB").unwrap_or_else(|_| "notes.db".into()));
    let key = match std::env::var("NOTES_KEY") {
        Ok(key) => key.into_bytes(),
        Err(_) => {
            notes::log_line("no NOTES_KEY, so sessions end when the program does");
            crypto::random::array::<32>().map_err(|e| e.to_string())?.to_vec()
        }
    };
    let keys = Keys::new(&[&key]).map_err(|e| format!("NOTES_KEY: {e:?}"))?;
    let store = Store::open(&path, notes::MAX_USERS, notes::MAX_NOTES)?;
    let listener = match TcpListener::bind(&options.address) {
        Ok(listener) => listener,
        Err(error) => {
            notes::log_line(&format!("cannot listen on {}: {error}", options.address));
            std::process::exit(1);
        }
    };
    let mut config = Config::new(keys, behind_tls);
    config.client_header = std::env::var("NOTES_CLIENT_HEADER").ok().filter(|name| !name.is_empty());
    let scheme = if tls.is_some() { "https" } else { "http" };
    notes::log_line(&format!("listening on {scheme}://{}, database {}", options.address, path.display()));
    notes::serve_until(listener, tls, config, store, move || stop.wait().map(drop))
}
