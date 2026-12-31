//! The same server with `serve_async`, where a `server::Session` (`TlsSession`) stands for the `TlsStream`:
//! handshakes, records that come in parts, the flight of the `Finished`, and how a connection ends.

use super::*;
use server::{AsyncConfig, Handler};

pub(super) fn config(timeout: Duration) -> AsyncConfig {
    AsyncConfig { loops: 2, workers: 4, max_connections: 500, timeout, name: "tls-async".to_owned() }
}

pub(super) fn up_with(pki: &Pki, router: Router<Handler>, config: AsyncConfig) -> Up {
    let tls = Tls::from_pem_files(&pki.chain, &pki.key).unwrap();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let running = server(listener, tls).unwrap();
    let stopper = running.stopper();
    Up { address, stopper, served: std::thread::spawn(move || running.serve_async(router, config)), calls: Arc::new(AtomicUsize::new(0)) }
}

fn up_timeout(pki: &Pki, timeout: Duration) -> Up {
    let calls = Arc::new(AtomicUsize::new(0));
    let up = up_with(pki, routes(Arc::clone(&calls)), config(timeout));
    Up { calls, ..up }
}

fn up(pki: &Pki) -> Up {
    up_timeout(pki, LIMIT)
}

const HI: &[u8] = b"GET /hi HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n";
const SHORT: Duration = Duration::from_millis(1500);

#[test]
fn curl_gets_answers_over_one_connection_and_large_bodies_go_both_ways_in_the_async_mode() {
    if !installed("curl") {
        return;
    }
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let port = running.address.port();
    let url = |path: &str| format!("https://localhost:{port}{path}");
    let (ok, body) = curl(&pki, port, &[&url("/who"), &url("/who")]);
    let text = String::from_utf8(body).unwrap();
    let (first, second) = text.split_at(text.len() / 2);
    assert!(ok && first == second, "two connections, not one: {text}");
    let (ok, body) = curl(&pki, port, &[&url("/big")]);
    assert!(ok && body == big(), "{} bytes", body.len());
    let sent = pki.dir.join("sent");
    std::fs::write(&sent, &big()[..900_000]).unwrap();
    let (ok, body) = curl(&pki, port, &["--data-binary", &format!("@{}", sent.display()), &url("/echo")]);
    assert!(ok && body == big()[..900_000], "{} bytes", body.len());
    let (ok, body) = curl(&pki, port, &[&url("/stream")]);
    assert!(ok && body.len() == 15_000);
    assert_eq!(running.stop(), Report { cut_off: 0, woken: true });
}

#[test]
fn openssl_verifies_the_chain_and_alpn_chooses_as_for_serve_in_the_async_mode() {
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let port = running.address.port();
    for list in ["h2,http/1.1", "http/1.1,h2", "h2"] {
        let (_, out) = s_client(&pki, port, &["-alpn", list], HI);
        // (HTTP/1.1 text is no preface of HTTP/2, so no answer comes)
        assert!(out.contains("ALPN protocol: h2") && !out.contains("HTTP/1.1 "), "{list}: {out}");
    }
    for alpn in [&["-alpn", "http/1.1"][..], &[]] {
        let (_, out) = s_client(&pki, port, alpn, HI);
        assert!(out.contains("Verify return code: 0 (ok)") && out.contains("\r\n\r\nhi"), "{alpn:?}: {out}");
        assert!(alpn.is_empty() || out.contains("ALPN protocol: http/1.1"), "{alpn:?}: {out}");
        assert!(out.contains("closed") && !out.contains("errno"), "no close_notify: {out}");
    }
    assert_eq!(running.stopper.handshakes().failed, 0);
    let (ok, out) = s_client(&pki, port, &["-alpn", "spdy/3"], HI);
    assert!(!ok && out.to_lowercase().contains("no application protocol"), "{out}");
    let (ok, out) = s_client(&pki, port, &["-tls1_2"], HI);
    assert!(!ok && !out.contains("HTTP/1.1 "), "{out}");
    // plain HTTP on the port: no plain answer
    let mut plain = TcpStream::connect(running.address).unwrap();
    plain.set_read_timeout(Some(LIMIT)).unwrap();
    plain.write_all(HI).unwrap();
    assert!(!until_closed(&mut plain).starts_with(b"HTTP"));
    wait_for("the failed handshakes counted", || running.stopper.handshakes().failed == 3);
    running.stop();
}

#[test]
fn stalled_handshakes_of_the_async_mode_keep_no_one_out_and_a_stop_cuts_them() {
    if !installed("curl") {
        return;
    }
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let port = running.address.port();
    // More than `serve` would hold at once (`MAX_HANDSHAKES`).
    let mut stuck: Vec<TcpStream> = (0..server::MAX_HANDSHAKES + 6).map(|_| stalled(running.address)).collect();
    let (ok, body) = curl(&pki, port, &[&format!("https://localhost:{port}/hi")]);
    assert!(ok && body == b"hi");
    assert_eq!(running.stopper.handshakes().refused, 0);
    let begun = Instant::now();
    let report = running.stop();
    assert!(begun.elapsed() < Duration::from_secs(5), "{:?}", begun.elapsed());
    assert_eq!(report, Report { cut_off: 0, woken: true });
    for stream in &mut stuck {
        assert_eq!(until_closed(stream), b"");
    }
}

#[test]
fn a_handshake_of_the_async_mode_that_is_not_done_in_time_is_cut_and_counted() {
    let Some(pki) = pki() else { return };
    let running = up_timeout(&pki, SHORT);
    let mut client = stalled(running.address);
    let begun = Instant::now();
    assert_eq!(until_closed(&mut client), b"");
    assert!(begun.elapsed() >= SHORT / 2 && begun.elapsed() < LIMIT / 2, "{:?}", begun.elapsed());
    wait_for("counted", || running.stopper.handshakes().failed == 1);
    running.stop();
}

#[test]
fn records_in_parts_are_read_in_the_async_mode_and_one_that_trickles_is_cut() {
    let Some(pki) = pki() else { return };
    let running = up_timeout(&pki, SHORT);
    // Each protected record of the client in two parts.
    let (relayed, thread) = relay(running.address, Duration::from_millis(30));
    let (_, out) = s_client(&pki, relayed.port(), &[], HI);
    assert!(out.contains("\r\n\r\nhi"), "{out}");
    thread.join().unwrap();
    // A byte at a time, far slower than the timeout allows for the record.
    let (relayed, thread) = relay_dribbling(running.address, SHORT / 8);
    let begun = Instant::now();
    let (_, out) = s_client(&pki, relayed.port(), &[], HI);
    assert!(!out.contains("HTTP/1.1 "), "{out}");
    assert!(begun.elapsed() < LIMIT / 2, "{:?}", begun.elapsed());
    thread.join().unwrap();
    running.stop();
}

#[test]
fn a_request_in_the_flight_of_the_finished_is_answered_in_the_async_mode() {
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let (relayed, thread) = relay_holding(running.address);
    // (`s_client` without `-ign_eof`: the request, then its `close_notify`, all held with the `Finished`)
    let mut client = Command::new("openssl")
        .args(["s_client", "-connect", &relayed.to_string(), "-CAfile"])
        .arg(&pki.ca)
        .args(["-servername", "localhost"])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let body = b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 5\r\n\r\nhello";
    client.stdin.take().unwrap().write_all(body).unwrap();
    wait_for("the handler", || running.calls.load(Ordering::SeqCst) == 1);
    let _ = client.wait();
    thread.join().unwrap();
    assert_eq!(running.stopper.handshakes().failed, 0);
    running.stop();
}

#[test]
fn a_client_that_says_close_notify_with_its_finished_is_counted_as_no_connection_in_the_async_mode() {
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let (relayed, thread) = relay_joining(running.address);
    let mut client = Command::new("openssl")
        .args(["s_client", "-connect", &relayed.to_string(), "-CAfile"])
        .arg(&pki.ca)
        .args(["-servername", "localhost"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    wait_for("counted", || running.stopper.handshakes().failed == 1);
    let _ = client.kill();
    let _ = client.wait();
    thread.join().unwrap();
    running.stop();
}

#[test]
fn how_the_async_mode_ends_a_body_is_told_by_close_notify_or_by_an_error_alert() {
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let port = running.address.port();
    let (ok, out) = s_client(&pki, port, &[], b"GET /stream HTTP/1.0\r\nHost: localhost\r\n\r\n");
    assert!(ok && out.contains(&"c".repeat(5000)), "{out}");
    let (ok, out) = s_client(&pki, port, &[], b"GET /half HTTP/1.0\r\nHost: localhost\r\n\r\n");
    assert!(out.contains(&"b".repeat(5000)), "{out}");
    assert!(!ok && out.contains("alert internal error"), "{out}");
    running.stop();
}

#[test]
fn a_client_of_the_async_mode_that_stops_reading_is_cut_and_gets_no_close_notify() {
    let Some(pki) = pki() else { return };
    let big = |_: &Call| {
        let mut response = Response::new(200);
        response.body = vec![b'x'; 32 << 20];
        response
    };
    let running = up_with(&pki, Router::new().route("GET", "/big", Box::new(big) as Handler), config(SHORT));
    let mut client = Command::new("openssl")
        .args(["s_client", "-quiet", "-ign_eof", "-connect", &format!("127.0.0.1:{}", running.address.port()), "-CAfile"])
        .arg(&pki.ca)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let mut stdin = client.stdin.take().unwrap();
    stdin.write_all(b"GET /big HTTP/1.1\r\nHost: localhost\r\n\r\n").unwrap();
    stdin.flush().unwrap();
    // Its output is not read beyond the first byte, so it stops reading the socket, until the server has let the
    // connection go: a stop returns when no connection is left. (A sleep does not do: a busy machine can begin the
    // answer after it.)
    let mut stdout = client.stdout.take().unwrap();
    let mut out = vec![0];
    stdout.read_exact(&mut out).unwrap();
    let report = running.stopper.stop(Duration::from_secs(20));
    assert_eq!(report, Report { cut_off: 0, woken: true }, "it was the stop that cut the answer, not its timeout");
    stdout.read_to_end(&mut out).unwrap();
    assert!(out.len() < 32 << 20, "the whole body arrived");
    assert!(!client.wait().unwrap().success(), "the client took a body that was cut for a whole one");
    drop(stdin);
    running.served.join().unwrap().unwrap();
}

#[test]
fn a_request_cut_off_in_its_body_never_reaches_the_handler_of_the_async_mode() {
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let mut client = Command::new("openssl")
        .args(["s_client", "-quiet", "-ign_eof", "-connect", &format!("127.0.0.1:{}", running.address.port()), "-CAfile"])
        .arg(&pki.ca)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let mut stdin = client.stdin.take().unwrap();
    stdin.write_all(b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 100000\r\n\r\n0123456789").unwrap();
    stdin.flush().unwrap();
    std::thread::sleep(Duration::from_millis(300));
    client.kill().unwrap();
    let _ = client.wait();
    drop(stdin);
    let begun = Instant::now();
    let report = running.stopper.stop(Duration::from_secs(20));
    running.served.join().unwrap().unwrap();
    assert_eq!(report, Report { cut_off: 0, woken: true }, "the cut connection was still open at the deadline");
    assert!(begun.elapsed() < Duration::from_secs(10), "{:?}", begun.elapsed());
    assert_eq!(running.calls.load(Ordering::SeqCst), 0, "a body that was cut reached the handler");
}

#[test]
fn a_key_update_from_the_client_is_answered_in_the_async_mode() {
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    // Without `-quiet`, `s_client` takes a line `K` as the order to update its key and to ask ours to do so.
    let mut client = Command::new("openssl")
        .args(["s_client", "-msg", "-connect", &format!("127.0.0.1:{}", running.address.port()), "-CAfile"])
        .arg(&pki.ca)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = client.stdin.take().unwrap();
    let sender = std::thread::spawn(move || {
        for piece in [&b"K\n"[..], HI] {
            std::thread::sleep(Duration::from_millis(500));
            let _ = stdin.write_all(piece).and_then(|()| stdin.flush());
        }
        std::thread::sleep(Duration::from_secs(2));
    });
    let (_, out) = finish(client);
    sender.join().unwrap();
    let out = String::from_utf8_lossy(&out);
    assert_eq!(out.matches("KeyUpdate").count(), 2, "{out}");
    assert!(out.contains("\r\n\r\nhi"), "{out}");
    running.stop();
}

#[test]
fn curl_gets_http_2_over_tls_from_the_async_mode_with_streams_side_by_side() {
    if !installed("curl") || !curl_has_http2() {
        return;
    }
    let Some(pki) = pki() else { return };
    let running = up(&pki);
    let port = running.address.port();
    let url = |path: &str| format!("https://localhost:{port}{path}");
    let (ok, body) = curl_as(&pki, port, "--http2", &["-w", "%{http_version}", &url("/hi")]);
    assert!(ok && body == b"hi2", "{}", String::from_utf8_lossy(&body));
    let (ok, body) = curl_as(&pki, port, "--http2", &[&url("/big")]);
    assert!(ok && body == big(), "{} bytes", body.len());
    let sent = pki.dir.join("sent");
    std::fs::write(&sent, &big()[..900_000]).unwrap();
    let (ok, body) = curl_as(&pki, port, "--http2", &["--data-binary", &format!("@{}", sent.display()), &url("/echo")]);
    assert!(ok && body == big()[..900_000], "{} bytes", body.len());
    let (ok, body) = curl_as(&pki, port, "--http2", &[&url("/stream")]);
    assert!(ok && body.len() == 15_000);
    let (ok, _) = curl_as(&pki, port, "--http2", &[&url("/half")]);
    assert!(!ok, "curl took half of the body for all of it");
    // several at once over one connection
    let many: Vec<String> = (0..8).map(|_| url("/stream")).collect();
    let mut args = vec!["--parallel", "--parallel-max", "8"];
    args.extend(many.iter().map(String::as_str));
    let (ok, body) = curl_as(&pki, port, "--http2", &args);
    assert!(ok && body.len() == 8 * 15_000, "{} bytes", body.len());
    assert_eq!(running.stop(), Report { cut_off: 0, woken: true });
}
