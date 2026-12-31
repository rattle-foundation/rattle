// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

// The program of RUNNING.md: `app [ADDRESS [CHAIN KEY]]`.
use http::{response::Response, router::Router};
use server::{AsyncConfig, Call, Handler, Server, Stop, Transport};
use std::{net::TcpListener, path::Path, sync::Arc, time::Duration};
use std::sync::atomic::{AtomicBool, Ordering::SeqCst};
type Failed = Box<dyn std::error::Error>;

fn text(status: u16, body: &str) -> Response {
    Response::text(status, &format!("{body}\n"))
}

fn main() -> Result<(), Failed> {
    let stop = server::hold_stop()?; // first, before any thread starts
    let args: Vec<String> = std::env::args().skip(1).collect();
    let address = args.first().map_or("127.0.0.1:8080", String::as_str);
    let proxied = std::env::var("BEHIND_PROXY").is_ok_and(|v| v == "1");
    let leaving = Arc::new(AtomicBool::new(false));
    let seen = Arc::clone(&leaving);
    let router = Router::new()
        .route("GET", "/", Box::new(|_: &Call| text(200, "hello")) as Handler)
        .route("GET", "/ready", Box::new(move |_: &Call| match seen.load(SeqCst) {
            false => text(200, "ready"),
            true => text(503, "stopping"),
        }))
        .route("GET", "/slow", Box::new(|_: &Call| {
            std::thread::sleep(Duration::from_secs(6));
            text(200, "done")
        }))
        .route("GET", "/whoami", Box::new(move |call: &Call| {
            let host = call.request.header("Host").unwrap_or("-");
            let client = match call.request.header("X-Real-IP") {
                Some(ip) if proxied => ip.to_string(), // believed only behind your proxy
                _ => call.peer.map_or("-".to_string(), |peer| peer.ip().to_string()),
            };
            text(200, &format!("host {host}, client {client}"))
        }))
        .route("POST", "/size", Box::new(|call: &Call| text(200, &call.body.len().to_string())));
    let listener = TcpListener::bind(address)?;
    if let Some([chain, key]) = args.get(1..) {
        let tls = https::Tls::from_pem_files(Path::new(chain), Path::new(key))?;
        run(https::server(listener, tls)?, router, stop, leaving)
    } else {
        run(Server::new(listener)?, router, stop, leaving)
    }
}

fn run<T: Transport>(server: Server<T>, router: Router<Handler>, stop: Stop, leaving: Arc<AtomicBool>)
    -> Result<(), Failed> {
    let timeout = Duration::from_secs(10);
    let config = AsyncConfig { loops: 2, workers: 8, max_connections: 10_000, timeout, ..Default::default() };
    let stopper = server.stopper();
    let watch = stopper.clone();
    let end = std::thread::spawn(move || {
        let (drain, deadline) = (Duration::from_secs(3), Duration::from_secs(5));
        stopper.stop_after(|| stop.wait(), drain, deadline, || leaving.store(true, SeqCst))
    });
    server.serve_async(router, config)?;
    let cut = end.join().map_err(|_| "the stop thread failed")??.cut_off;
    let tls = watch.handshakes();
    eprintln!("stopped: {cut} cut off, TLS handshakes {} failed, {} refused", tls.failed, tls.refused);
    Ok(())
}
