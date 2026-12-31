//! HTTP/2 in the async mode (`asynch/h2io.rs`), with a `Session` that changes no byte and says `h2`: the same
//! answers as `serve`, streams answered side by side, and the bounds against a client that floods. TLS with ALPN is
//! tested in the `https` crate.

use super::*;
use crate::tests::{heavy, own_listener};
use crate::{AsyncConfig, Server, Session, Stopper, MAX_ASYNC_BODIES, MAX_ASYNC_HANDLERS, MAX_ASYNC_RESETS};
use http::response::Wire as Stream;
use std::collections::VecDeque;
use std::io::{self, ErrorKind};
use std::net::SocketAddr;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::Mutex;

#[derive(Default)]
struct Clear {
    arrived: VecDeque<u8>,
    out: Vec<u8>,
}

impl Session for Clear {
    fn receive(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.arrived.extend(bytes);
        Ok(bytes.len())
    }

    fn output(&mut self) -> Vec<u8> {
        std::mem::take(&mut self.out)
    }

    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        if self.arrived.is_empty() {
            return Err(ErrorKind::WouldBlock.into());
        }
        let n = buffer.len().min(self.arrived.len());
        for (to, byte) in buffer.iter_mut().zip(self.arrived.drain(..n)) {
            *to = byte;
        }
        Ok(n)
    }

    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        self.out.extend_from_slice(data);
        Ok(data.len())
    }

    fn speaks_http2(&self) -> bool {
        true
    }

    fn into_wire(self: Box<Self>, socket: TcpStream, _unread: Vec<u8>) -> Box<dyn Stream> {
        Box::new(socket)
    }
}

struct Spoken;

impl Transport for Spoken {
    type Stream = TcpStream;
    const RAW: bool = false;

    fn accept(&self, _socket: &Arc<TcpStream>, _deadline: Instant) -> io::Result<TcpStream> {
        Err(ErrorKind::Unsupported.into())
    }

    fn is_secure(&self) -> bool {
        false
    }

    fn session(&self) -> Option<Box<dyn Session>> {
        Some(Box::new(Clear::default()))
    }
}

struct Up {
    address: SocketAddr,
    stopper: Stopper,
}

impl Drop for Up {
    fn drop(&mut self) {
        self.stopper.stop(Duration::from_secs(2));
    }
}

fn up_with(router: Router<Handler>, timeout: Duration, workers: usize, max_connections: usize) -> Up {
    let listener = own_listener();
    let address = listener.local_addr().unwrap();
    let server = Server::with_transport(listener, Spoken).unwrap();
    let stopper = server.stopper();
    let config = AsyncConfig { loops: 2, workers, max_connections, timeout, name: "h2io".to_owned() };
    std::thread::spawn(move || server.serve_async(router, config));
    Up { address, stopper }
}

#[test]
fn the_body_limit_of_the_server_holds_for_a_session() {
    let listener = own_listener();
    let address = listener.local_addr().unwrap();
    let server = Server::with_transport(listener, Spoken).unwrap().max_body(1000);
    let stopper = server.stopper();
    let (_, router) = counted();
    std::thread::spawn(move || server.serve_async(router, AsyncConfig::default()));
    let _up = Up { address, stopper };
    let mut wire = Wire::open(address);
    wire.client.post(1, "/ignore", &[]).data(1, &[b'x'; 1001], false);
    wire.send();
    assert_eq!(wire.status(1), 413);
}

fn up(router: Router<Handler>, timeout: Duration) -> Up {
    up_with(router, timeout, 8, 100)
}

/// The routes of the other tests, and two that wait: `/slow` in its handler, `/drip` in the second piece of its
/// body. Each says that it has begun, and waits for a word.
fn waiting() -> (Router<Handler>, Receiver<()>, Sender<()>) {
    let (began_tx, began) = channel();
    let (release, release_rx) = channel::<()>();
    let (began_tx, release_rx) = (Arc::new(Mutex::new(began_tx)), Arc::new(Mutex::new(release_rx)));
    let (b, r) = (Arc::clone(&began_tx), Arc::clone(&release_rx));
    let slow = move |_: &Call| {
        b.lock().unwrap().send(()).unwrap();
        let _ = r.lock().unwrap().recv_timeout(LONG);
        Response::text(200, "slow")
    };
    let drip = move |_: &Call| {
        let (b, r) = (Arc::clone(&began_tx), Arc::clone(&release_rx));
        let mut n = 0;
        Response::streaming(200, std::iter::from_fn(move || {
            n += 1;
            if n == 2 {
                b.lock().unwrap().send(()).unwrap();
                let _ = r.lock().unwrap().recv_timeout(LONG);
            }
            (n <= 2).then(|| Ok(vec![b'0' + n; 3]))
        }))
    };
    let (_, router) = counted();
    let router = router.route("GET", "/slow", Box::new(slow) as Handler).route("GET", "/drip", Box::new(drip) as Handler);
    (router, began, release)
}

/// Reads frames until each of `streams` has ended or was reset (or a GOAWAY came), and returns all that came.
fn answers_of(wire: &mut Wire, streams: &[u32]) -> Vec<Frame> {
    let mut left: Vec<u32> = streams.to_vec();
    let mut frames = Vec::new();
    while !left.is_empty() {
        let frame = wire.frame();
        match &frame {
            Frame::Headers { stream, end_stream: true, .. } | Frame::Data { stream, end_stream: true, .. } | Frame::RstStream { stream, .. } => {
                left.retain(|id| id != stream)
            }
            Frame::GoAway { .. } => left.clear(),
            _ => {}
        }
        frames.push(frame);
    }
    frames
}

fn out_of(frames: &[Frame]) -> Out {
    let mut bytes = Vec::new();
    for f in frames {
        frame::encode(f, &mut bytes);
    }
    Out::new(&bytes)
}

/// Reads to the end of the connection: the code of the GOAWAY, if one came.
fn to_the_end(wire: &mut Wire) -> Option<ErrorCode> {
    let mut all = Vec::new();
    let _ = wire.stream.read_to_end(&mut all);
    let mut at = 0;
    let mut goaway = None;
    while let Ok(Some((f, used))) = frame::decode(&all[at..], frame::LARGEST_MAX_FRAME_SIZE) {
        if let Frame::GoAway { code, .. } = f {
            goaway = Some(code);
        }
        at += used;
    }
    goaway
}

fn wide(wire: &mut Wire) {
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 1 << 30)] });
    wire.client.frame(Frame::WindowUpdate { stream: 0, increment: 1 << 30 });
}

#[test]
fn each_request_gets_the_answer_of_serve() {
    let (_, router) = counted();
    let (_, again) = counted();
    let up = up(again, LONG);
    let paths = ["/hi", "/who", "/boom", "/nocontent", "/unchanged", "/plain", "/big", "/sized", "/chunks", "/cut", "/short", "/long", "/firstfail", "/up", "/nope", "/bigstream"];
    // (a panic aborts the process under Rattle, so there the handler of `/boom` is left out)
    for path in paths.into_iter().filter(|&path| path != "/boom" || cfg!(panic = "unwind")) {
        for method in ["GET", "HEAD", "DELETE"] {
            let build = |client: &mut Client| {
                client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 1 << 30)] });
                client.frame(Frame::WindowUpdate { stream: 0, increment: 1 << 30 });
                client.headers(1, &[(":method", method), (":scheme", "http"), (":path", path), (":authority", "a")], true);
            };
            let mut client = Client::new();
            build(&mut client);
            let wanted = client.run(&router, usize::MAX);
            let mut wire = Wire::open(up.address);
            build(&mut wire.client);
            wire.send();
            let got = out_of(&answers_of(&mut wire, &[1]));
            let (got, wanted) = (got.on(1), wanted.on(1));
            // (and its length with it)
            // (and a `date` by its name alone: a second may pass between the two answers)
            let fields = |reply: &Reply| {
                let same = |(name, value): &(String, String)| (name.clone(), if name == "date" { String::new() } else { value.clone() });
                reply.fields.iter().filter(|(name, _)| path != "/who" || name != "content-length").map(same).collect::<Vec<_>>()
            };
            // (`/who` says whether there is a peer, which an in-memory stream has not)
            let body = |reply: &Reply| String::from_utf8_lossy(&reply.body).replace("peer=true", "peer=false");
            assert_eq!((got.status, fields(got), got.ended, got.reset), (wanted.status, fields(wanted), wanted.ended, wanted.reset), "{method} {path}");
            assert!(got.reset.is_some() || body(got) == body(wanted), "{method} {path}: {} and {}", got.body.len(), wanted.body.len());
        }
    }
    let mut wire = Wire::open(up.address);
    wire.client.post(1, "/echo/n", &[]).data(1, b"hel", false).data(1, b"lo", true);
    wire.send();
    assert_eq!(out_of(&answers_of(&mut wire, &[1])).on(1).text(), "n hello");
}

#[test]
fn a_slow_handler_and_a_slow_body_do_not_delay_the_other_streams() {
    let (router, began, release) = waiting();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    wire.client.get(1, "/slow").get(3, "/drip").get(5, "/hi");
    wire.send();
    began.recv_timeout(LONG).unwrap();
    began.recv_timeout(LONG).unwrap();
    let first = out_of(&answers_of(&mut wire, &[5]));
    assert_eq!(first.on(5).text(), "hi");
    assert!(!first.has(1), "the slow one answered before it was let go");
    release.send(()).unwrap();
    release.send(()).unwrap();
    let mut all = answers_of(&mut wire, &[1, 3]);
    // (the head of `/drip` and its first piece may have come before `/hi` did)
    let mut before = first.frames.clone();
    before.append(&mut all);
    let out = out_of(&before);
    assert_eq!((out.on(1).text(), out.on(3).text()), ("slow".into(), "111222".into()));
}

#[test]
fn at_most_max_async_handlers_of_one_connection_run_at_once() {
    let (router, began, release) = waiting();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    let streams: Vec<u32> = (0..MAX_ASYNC_HANDLERS as u32 + 2).map(|i| 2 * i + 1).collect();
    for &stream in &streams {
        wire.client.get(stream, "/slow");
    }
    wire.send();
    // All of them while none is let go, so before any can have ended by itself (each gives up after `LONG`): handlers
    // that run one after another would each begin in time for a wait of `LONG`.
    let by = Instant::now() + LONG / 2;
    for _ in 0..MAX_ASYNC_HANDLERS {
        began.recv_timeout(by.saturating_duration_since(Instant::now())).unwrap();
    }
    assert!(began.recv_timeout(Duration::from_millis(400)).is_err(), "one more handler began");
    // another connection has workers left
    let mut other = Wire::open(up.address);
    other.client.get(1, "/hi");
    other.send();
    assert_eq!(out_of(&answers_of(&mut other, &[1])).on(1).text(), "hi");
    for _ in &streams {
        release.send(()).unwrap();
    }
    let out = out_of(&answers_of(&mut wire, &streams));
    assert!(streams.iter().all(|&stream| out.on(stream).text() == "slow"));
}

#[test]
fn the_data_of_the_ready_streams_takes_turns() {
    let (_, router) = counted();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    // (no window at first, so that both answers are there when they may go)
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 0)] });
    wire.client.get(1, "/big").get(3, "/big");
    wire.send();
    let mut frames = Vec::new();
    while frames.iter().filter(|f| matches!(f, Frame::Headers { .. })).count() < 2 {
        frames.push(wire.frame());
    }
    wide(&mut wire);
    wire.send();
    frames.append(&mut answers_of(&mut wire, &[1, 3]));
    let data: Vec<u32> = frames.iter().filter_map(|f| if let Frame::Data { stream, data, .. } = f { Some(*stream).filter(|_| !data.is_empty()) } else { None }).collect();
    let turns = data.windows(2).filter(|two| two[0] != two[1]).count();
    assert!(turns >= 8, "{data:?}");
    let out = out_of(&frames);
    assert!(out.on(1).body.len() == 200_000 && out.on(3).body.len() == 200_000);
}

#[test]
fn a_stream_that_the_client_resets_while_its_handler_runs_is_dropped() {
    let (router, began, release) = waiting();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    wire.client.get(1, "/slow");
    wire.send();
    began.recv_timeout(LONG).unwrap();
    wire.client.frame(Frame::RstStream { stream: 1, code: ErrorCode::CANCEL }).get(3, "/hi");
    wire.send();
    // (the answer of `/hi` says that the server has read the reset; then the handler of stream 1 may end)
    let out = out_of(&answers_of(&mut wire, &[3]));
    assert!(!out.has(1) && out.on(3).text() == "hi");
    release.send(()).unwrap();
    // (the worker has handed back the answer of stream 1 by now, or soon: nothing of it may come)
    assert_eq!(wire.quiet_frame(), None);
}

#[test]
fn a_flood_of_resets_runs_few_handlers_and_ends_the_connection() {
    let (router, began, release) = waiting();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    for i in 0..MAX_ASYNC_RESETS as u32 + 20 {
        wire.client.get(2 * i + 1, "/slow");
        // (at first each request is left alone for a moment, so that its handler begins)
        if i < 10 {
            wire.send();
            std::thread::sleep(Duration::from_millis(20));
        }
        wire.client.frame(Frame::RstStream { stream: 2 * i + 1, code: ErrorCode::CANCEL });
    }
    let _ = wire.stream.write_all(&wire.client.sent);
    let mut ran = 0;
    while began.recv_timeout(Duration::from_millis(400)).is_ok() {
        ran += 1;
    }
    assert!((1..=MAX_ASYNC_HANDLERS).contains(&ran), "{ran} handlers ran");
    for _ in 0..ran {
        release.send(()).unwrap();
    }
    assert_eq!(to_the_end(&mut wire), Some(ErrorCode::ENHANCE_YOUR_CALM));
}

#[test]
fn requests_that_are_reset_as_malformed_count_as_resets_too() {
    let (_, router) = counted();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    for i in 0..MAX_ASYNC_RESETS as u32 + 20 {
        wire.client.headers(2 * i + 1, &[(":method", "GET")], true);
    }
    wire.send();
    assert_eq!(to_the_end(&mut wire), Some(ErrorCode::ENHANCE_YOUR_CALM));
}

/// Writes `frames` over and over to a server that it never reads from, until the server has given the connection up.
/// Returns how many bytes went.
fn flood(up: &Up, frame: Frame) -> usize {
    let mut wire = Wire::open(up.address);
    wire.stream.set_write_timeout(Some(LONG)).unwrap();
    let mut bytes = Vec::new();
    for _ in 0..1000 {
        frame::encode(&frame, &mut bytes);
    }
    let mut sent = 0;
    while wire.stream.write_all(&bytes).is_ok() {
        sent += bytes.len();
        assert!(sent < 256 << 20, "the server takes frames for ever");
    }
    sent
}

#[test]
fn ping_and_settings_floods_of_a_client_that_reads_nothing_end_at_the_write_timeout() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    for frame in [Frame::Ping { ack: false, data: [7; 8] }, Frame::Settings { ack: false, params: vec![] }] {
        let started = Instant::now();
        flood(&up, frame);
        assert!(started.elapsed() < LONG / 2, "{:?}", started.elapsed());
    }
}

#[test]
fn a_header_block_that_never_ends_is_cut() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    // Empty CONTINUATIONs add nothing to the block: the time ends them.
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Headers { stream: 1, end_stream: true, end_headers: false, priority: None, block: vec![0x82] });
    wire.send();
    let mut one = Vec::new();
    frame::encode(&Frame::Continuation { stream: 1, end_headers: false, block: Vec::new() }, &mut one);
    let many = one.repeat(100);
    let started = Instant::now();
    while wire.stream.write_all(&many).is_ok() {
        assert!(started.elapsed() < LONG / 2, "the connection still takes them");
        std::thread::sleep(Duration::from_millis(1));
    }
    // Full ones are ended for their size.
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Headers { stream: 1, end_stream: true, end_headers: false, priority: None, block: vec![0x82] });
    for _ in 0..20 {
        wire.client.frame(Frame::Continuation { stream: 1, end_headers: false, block: vec![0x82; 16_000] });
    }
    let _ = wire.stream.write_all(&wire.client.sent);
    assert_eq!(to_the_end(&mut wire), Some(ErrorCode::ENHANCE_YOUR_CALM));
}

#[test]
fn a_stream_whose_window_stays_shut_is_reset_alone() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 0)] });
    wire.client.get(1, "/hi");
    wire.send();
    let started = Instant::now();
    let mut frames = answers_of(&mut wire, &[1]);
    assert_eq!(out_of(&frames).on(1).reset, Some(ErrorCode::CANCEL));
    assert!(started.elapsed() >= Duration::from_millis(900), "{:?}", started.elapsed());
    wire.client.get(3, "/nocontent");
    wire.send();
    // (one decoder for all the heads of a connection)
    frames.append(&mut answers_of(&mut wire, &[3]));
    assert_eq!(out_of(&frames).on(3).status, 204);
    // then there is nothing left, and the connection ends as any idle one
    assert_eq!(to_the_end(&mut wire), Some(ErrorCode::NO_ERROR));
}

#[test]
fn a_window_opened_a_byte_at_a_time_buys_little_time() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 0)] });
    wire.client.get(1, "/big");
    wire.send();
    let started = Instant::now();
    loop {
        wire.client.frame(Frame::WindowUpdate { stream: 1, increment: 1 });
        wire.send();
        match wire.quiet_frame() {
            Some(Frame::RstStream { stream: 1, code }) => {
                assert_eq!(code, ErrorCode::CANCEL);
                break;
            }
            _ => std::thread::sleep(Duration::from_millis(50)),
        }
        assert!(started.elapsed() < LONG / 2, "the stream is still served");
    }
}

#[test]
fn one_address_holds_at_most_half_of_the_bound_of_the_request_bodies() {
    let _turn = heavy();
    let (_, router) = counted();
    let up = up(router, LONG);
    let chunk = vec![b'x'; 16 * 1024];
    // Bodies of a mebibyte each, none of them ended, up to what one address may hold: half of the bound, so that as much stays free for others.
    let per_connection = MAX_STREAMS as usize;
    let whole = MAX_ASYNC_BODIES / MAX_BODY / 2;
    let mut held = Vec::new();
    for c in 0..whole / per_connection {
        let mut wire = Wire::open(up.address);
        for s in 0..per_connection as u32 {
            wire.client.post(2 * s + 1, "/echo/n", &[]);
            for _ in 0..MAX_BODY / chunk.len() {
                wire.client.data(2 * s + 1, &chunk, false);
            }
            wire.send();
        }
        // (a PING that comes back says that the server has read all before it)
        wire.client.frame(Frame::Ping { ack: false, data: [c as u8; 8] });
        wire.send();
        loop {
            match wire.frame() {
                Frame::Ping { ack: true, .. } => break,
                Frame::RstStream { stream, code } => panic!("stream {stream} of connection {c} reset: {code:?}"),
                _ => {}
            }
        }
        held.push(wire);
    }
    let mut over = Wire::open(up.address);
    over.client.post(1, "/echo/n", &[]).data(1, b"one byte more", false);
    over.send();
    assert_eq!(out_of(&answers_of(&mut over, &[1])).on(1).reset, Some(ErrorCode::REFUSED_STREAM));
    // What a handler was given is free again once it is done.
    let first = &mut held[0];
    first.client.data(1, b"", true);
    first.send();
    wide(first);
    first.send();
    assert_eq!(out_of(&answers_of(first, &[1])).on(1).status, 200);
    over.client.post(3, "/echo/n", &[]).data(3, b"now", true);
    over.send();
    assert_eq!(out_of(&answers_of(&mut over, &[3])).on(3).text(), "n now");
}

#[test]
fn a_client_that_never_opens_its_window_is_not_served_for_ever() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 0)] });
    wire.client.get(1, "/big");
    wire.send();
    let started = Instant::now();
    let mut next = 3;
    // It asks again each time an answer is given up.
    let code = loop {
        match wire.frame() {
            Frame::RstStream { .. } => {
                wire.client.get(next, "/big");
                wire.send();
                next += 2;
            }
            Frame::GoAway { code, .. } => break code,
            _ => {}
        }
        assert!(started.elapsed() < Duration::from_secs(8), "still served after {next} streams");
    };
    assert_eq!(code, ErrorCode::ENHANCE_YOUR_CALM);
    assert!(started.elapsed() >= Duration::from_millis(1800), "{:?}", started.elapsed());
}

#[test]
fn an_answer_that_is_taken_slowly_goes_on() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 0)] });
    wire.client.get(1, "/big");
    wire.send();
    // Longer in all than twice the timeout with the window shut, but never long at once, and faster than `MIN_RATE`.
    for _ in 0..8 {
        std::thread::sleep(Duration::from_millis(500));
        wire.client.frame(Frame::WindowUpdate { stream: 1, increment: 8192 });
        wire.send();
    }
    wide(&mut wire);
    wire.send();
    let frames = answers_of(&mut wire, &[1]);
    assert!(!frames.iter().any(|f| matches!(f, Frame::GoAway { .. })), "ended");
    assert_eq!((out_of(&frames).on(1).body.len(), out_of(&frames).on(1).reset), (200_000, None));
}

#[test]
fn a_reset_of_one_stream_does_not_hold_up_the_next() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(4));
    let mut wire = Wire::open(up.address);
    wire.client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 0)] });
    wire.client.get(1, "/big");
    wire.send();
    let mut frames = Vec::new();
    while !frames.iter().any(|f| matches!(f, Frame::Headers { stream: 1, .. })) {
        frames.push(wire.frame());
    }
    wire.client.get(3, "/hi");
    wire.send();
    while !frames.iter().any(|f| matches!(f, Frame::Headers { stream: 3, .. })) {
        frames.push(wire.frame());
    }
    // In one piece: the first is given up, and there is room for the others.
    wire.client.frame(Frame::RstStream { stream: 1, code: ErrorCode::CANCEL });
    wide(&mut wire);
    wire.send();
    frames.append(&mut answers_of(&mut wire, &[3]));
    let out = out_of(&frames);
    assert_eq!((out.on(3).text(), out.on(3).reset), ("hi".into(), None));
}

#[test]
fn each_address_may_hold_what_stays_free() {
    let bodies = Arc::<crate::h2::Bodies>::default();
    let from = |address: &str| bodies.charge(Some(address.parse().unwrap()));
    let mut first = from("10.0.0.1:1");
    assert!(first.add(400, 1000) && first.add(100, 1000) && !first.add(1, 1000));
    // the same host over another port, and over IPv6 in its mapped form
    assert!(!from("10.0.0.1:2").add(1, 1000));
    assert!(!from("[::ffff:10.0.0.1]:3").add(1, 1000));
    // a second address gets half of the rest, and all of an IPv6 /64 is one
    let mut second = from("[2001:db8::1]:1");
    assert!(second.add(250, 1000) && !second.add(1, 1000));
    assert!(!from("[2001:db8::ffff:2]:1").add(1, 1000));
    assert!(from("[2001:db8:0:1::1]:1").add(125, 1000));
    // what is dropped is free again
    drop((first, second));
    let mut again = from("10.0.0.1:1");
    assert!(again.add(500, 1000) && !again.add(1, 1000));
}

#[test]
fn a_stop_says_goaway_finishes_what_runs_and_refuses_what_comes_after() {
    let (router, began, release) = waiting();
    let up = up(router, LONG);
    let mut wire = Wire::open(up.address);
    wire.client.get(1, "/slow");
    wire.send();
    began.recv_timeout(LONG).unwrap();
    let stopper = up.stopper.clone();
    let stopping = std::thread::spawn(move || stopper.stop(LONG));
    loop {
        if let Frame::GoAway { last_stream, code, .. } = wire.frame() {
            assert_eq!((last_stream, code), (1, ErrorCode::NO_ERROR));
            break;
        }
    }
    wire.client.get(3, "/hi");
    wire.send();
    assert_eq!(out_of(&answers_of(&mut wire, &[3])).on(3).reset, Some(ErrorCode::REFUSED_STREAM));
    release.send(()).unwrap();
    assert_eq!(out_of(&answers_of(&mut wire, &[1])).on(1).text(), "slow");
    let _ = to_the_end(&mut wire);
    assert_eq!(stopping.join().unwrap().cut_off, 0);
}

#[test]
fn an_idle_connection_gets_goaway_after_the_timeout() {
    let (_, router) = counted();
    let up = up(router, Duration::from_secs(1));
    let mut wire = Wire::open(up.address);
    let started = Instant::now();
    assert_eq!(to_the_end(&mut wire), Some(ErrorCode::NO_ERROR));
    assert!(started.elapsed() >= Duration::from_millis(900) && started.elapsed() < LONG / 2, "{:?}", started.elapsed());
}

#[test]
fn a_connection_that_is_gone_keeps_its_place_until_its_handlers_are_done() {
    let (router, began, release) = waiting();
    let up = up_with(router, LONG, 8, 1);
    let mut wire = Wire::open(up.address);
    wire.client.get(1, "/slow");
    wire.send();
    began.recv_timeout(LONG).unwrap();
    drop(wire);
    std::thread::sleep(Duration::from_millis(200));
    // the one place is taken: the next is closed with nothing said
    let mut next = TcpStream::connect(up.address).unwrap();
    next.set_read_timeout(Some(LONG)).unwrap();
    let mut all = Vec::new();
    let _ = next.read_to_end(&mut all);
    assert!(all.is_empty());
    release.send(()).unwrap();
    let end = Instant::now() + LONG;
    loop {
        let mut again = Wire::open(up.address);
        let mut first = [0u8; 1];
        if again.stream.read(&mut first).is_ok_and(|n| n == 1) {
            break;
        }
        assert!(Instant::now() < end, "the place is not given back");
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[path = "schedules.rs"]
mod schedules;
