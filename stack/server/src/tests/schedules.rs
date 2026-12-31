//! Random schedules against the async mode, with `serve` over an in-memory stream as what is right: the same bytes,
//! cut at random places and sent with pauses, get the same answers. Some clients leave in the middle, and some send
//! bytes that were changed on the way; of those only the end is looked at, and that no connection is left behind.
//! Not part of the tests, since it runs at random: `--ignored` runs it for a minute, `SCHEDULE_SECONDS=1200` for
//! longer, and `SCHEDULE_SEED=n` runs one seed again.

use super::*;
use crate::handle;
use crate::tests::Pipe;
use std::io::Cursor;

/// xorshift64*, so that a seed says the whole run.
struct Random(u64);

impl Random {
    fn new(seed: u64) -> Random {
        Random(seed.wrapping_mul(0x9e37_79b9_7f4a_7c15) | 1)
    }

    fn below(&mut self, n: u64) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        (self.0.wrapping_mul(0x2545_f491_4f6c_dd1d) >> 33) % n
    }

    fn one_in(&mut self, n: u64) -> bool {
        self.below(n) == 0
    }

    fn of<'a, T>(&mut self, from: &'a [T]) -> &'a T {
        &from[self.below(from.len() as u64) as usize]
    }
}

const PATHS: [&str; 19] = [
    "/hi", "/who", "/nocontent", "/unchanged", "/plain", "/big", "/sized", "/chunks", "/cut", "/short", "/long", "/firstfail",
    "/up", "/nope", "/bigstream", "/echo/a", "/echo/b?q=1", "/ignore", "/hi?x=%20",
];

/// What one client sends, the streams it opened with their paths, and those it reset.
struct Script {
    client: Client,
    streams: Vec<(u32, &'static str)>,
    reset: Vec<u32>,
}

/// A request in the making: the frames of it that are still to go.
fn script(random: &mut Random) -> Script {
    let mut client = Client::new();
    let window = *random.of(&[0, 1, 7, 100, 4000, 65_535, 1 << 20]);
    client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, window)] });
    let mut streams = Vec::new();
    let mut reset = Vec::new();
    // (stream, pieces of body still to send, trailers at the end)
    let mut open: Vec<(u32, Vec<Vec<u8>>, bool)> = Vec::new();
    let most = 1 + random.below(u64::from(MAX_STREAMS)) as usize;
    let mut next = 1;
    while streams.len() < most || !open.is_empty() {
        match random.below(9) {
            0..=2 if streams.len() < most => {
                let path: &'static str = *random.of(&PATHS);
                let method = *random.of(&["GET", "GET", "POST", "HEAD", "DELETE"]);
                let pieces: Vec<Vec<u8>> = if method == "POST" || random.one_in(5) {
                    (0..random.below(5)).map(|i| vec![b'a' + i as u8; random.of(&[0, 1, 5, 500, 4000, 16_000]).to_owned()]).collect()
                } else {
                    Vec::new()
                };
                let length: usize = pieces.iter().map(Vec::len).sum();
                let declared = match random.below(8) {
                    0 => Some(length + 1),
                    1 => Some(length.saturating_sub(1)),
                    2 => Some(2 << 20),
                    3 | 4 => Some(length),
                    _ => None,
                }
                .map(|n| n.to_string());
                let mut fields = vec![(":method", method), (":scheme", "http"), (":path", path), (":authority", "a")];
                if let Some(declared) = &declared {
                    fields.push(("content-length", declared));
                }
                match random.below(20) {
                    0 => fields.push(("connection", "close")),
                    1 => fields.push(("X-Upper", "1")),
                    2 => fields.push(("cookie", "a=1")),
                    3 => fields.push((":late", "1")),
                    4 => fields.push(("host", "b")),
                    _ => {}
                }
                let trailers = random.one_in(6);
                let ends = pieces.is_empty() && !trailers;
                let list: Vec<Header> = fields.iter().map(|(n, v)| Header::new(n.as_bytes(), v.as_bytes())).collect();
                let mut block = Vec::new();
                client.enc.encode(&list, &mut block);
                // The head in one frame, or cut into CONTINUATIONs.
                let cut = if random.one_in(3) { 1 + random.below(block.len() as u64) as usize } else { block.len() };
                let mut parts = block.chunks(cut).map(<[u8]>::to_vec).collect::<Vec<_>>().into_iter().peekable();
                let block = parts.next().unwrap_or_default();
                client.frame(Frame::Headers { stream: next, end_stream: ends, end_headers: parts.peek().is_none(), priority: None, block });
                while let Some(block) = parts.next() {
                    client.frame(Frame::Continuation { stream: next, end_headers: parts.peek().is_none(), block });
                }
                streams.push((next, path));
                if !ends {
                    open.push((next, pieces, trailers));
                }
                next += 2;
            }
            3..=5 if !open.is_empty() => {
                let at = random.below(open.len() as u64) as usize;
                let (stream, pieces, trailers) = &mut open[at];
                let stream = *stream;
                if pieces.is_empty() {
                    if *trailers {
                        client.headers(stream, &[("x-sum", "1")], true);
                    } else {
                        client.data(stream, b"", true);
                    }
                    open.remove(at);
                } else {
                    let piece = pieces.remove(0);
                    let last = pieces.is_empty() && !*trailers;
                    client.data(stream, &piece, last);
                    if last {
                        open.remove(at);
                    }
                }
            }
            6 => {
                client.frame(Frame::Ping { ack: false, data: [random.below(256) as u8; 8] });
            }
            7 if !streams.is_empty() => {
                let (stream, _) = *random.of(&streams);
                if random.one_in(3) {
                    client.frame(Frame::RstStream { stream, code: ErrorCode::CANCEL });
                    reset.push(stream);
                    open.retain(|(id, ..)| *id != stream);
                } else {
                    client.frame(Frame::WindowUpdate { stream, increment: 1 + random.below(70_000) as u32 });
                }
            }
            8 => {
                if random.one_in(3) {
                    let window = *random.of(&[0, 1, 100, 65_535, 1 << 20]);
                    client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, window)] });
                } else {
                    client.frame(Frame::WindowUpdate { stream: 0, increment: 1 + random.below(70_000) as u32 });
                }
            }
            _ => {}
        }
    }
    // Room for all that is left.
    client.frame(Frame::Settings { ack: false, params: vec![(setting::INITIAL_WINDOW_SIZE, 1 << 29)] });
    client.frame(Frame::WindowUpdate { stream: 0, increment: 1 << 29 });
    Script { client, streams, reset }
}

/// Writes `bytes` in pieces of random sizes, now and then with a pause. A server that has closed ends it.
fn trickle(mut stream: &TcpStream, bytes: &[u8], random: &mut Random) {
    let most = *random.of(&[1, 10, 100, 2000, 100_000]);
    let mut at = 0;
    let mut pauses = 0;
    while at < bytes.len() {
        let n = (1 + random.below(most) as usize).min(bytes.len() - at);
        if stream.write_all(&bytes[at..at + n]).is_err() {
            return;
        }
        at += n;
        if pauses < 30 && random.one_in(8) {
            pauses += 1;
            std::thread::sleep(Duration::from_micros(random.below(2000)));
        }
    }
}

/// `text` with the time of each `date` field taken out: the answers that are compared are made at
/// different moments, and a second may end between them.
fn no_time(text: &str) -> String {
    let mut out = text.to_owned();
    for key in ["\r\nDate: ", "(\"date\", \""] {
        let mut from = 0;
        while let Some(at) = out[from..].find(key) {
            from += at + key.len();
            // (a date of HTTP is 29 bytes long, always)
            if let Some(rest) = out.get(from + 29..) {
                out = format!("{}(a time){rest}", &out[..from]);
            }
        }
    }
    out
}

/// What a client sees of one stream that both modes must agree on.
fn seen(out: &Out, stream: u32, path: &str) -> String {
    if !out.has(stream) {
        return "nothing".to_owned();
    }
    let reply = out.on(stream);
    // (`/who` says whether there is a peer, which an in-memory stream has not)
    let fields: Vec<_> = reply.fields.iter().filter(|(name, _)| path != "/who" || name != "content-length").collect();
    // (a `RST_STREAM(NO_ERROR)` only stops a body that is still on its way, so it depends on when that arrives)
    let reset = reply.reset.filter(|code| *code != ErrorCode::NO_ERROR);
    let body = String::from_utf8_lossy(&reply.body).replace("peer=true", "peer=false");
    let body = if reset.is_some() { "cut" } else { &body };
    format!("{} {fields:?} ended={} reset={reset:?} {} bytes, {}", reply.status, reply.ended, body.len(), &body[..body.len().min(60)])
}

fn one_client(seed: u64, address: SocketAddr) {
    let mut random = Random::new(seed);
    let mut script = script(&mut random);
    let kind = random.below(10);
    let stream = TcpStream::connect(address).unwrap();
    stream.set_read_timeout(Some(LONG)).unwrap();
    stream.set_write_timeout(Some(LONG)).unwrap();
    if kind == 0 {
        // Leaves in the middle, with or without reading.
        let upto = random.below(script.client.sent.len() as u64 + 1) as usize;
        trickle(&stream, &script.client.sent[..upto], &mut random);
        if random.one_in(2) {
            let mut some = [0u8; 100];
            let _ = (&stream).read(&mut some);
        }
        return;
    }
    if kind <= 2 {
        // Changed on the way. The end of our side says that no more comes.
        for _ in 0..1 + random.below(4) {
            let at = random.below(script.client.sent.len() as u64) as usize;
            script.client.sent[at] ^= 1 << random.below(8);
        }
        std::thread::scope(|scope| {
            let mut ours = Random::new(seed + 1);
            let (stream, sent) = (&stream, &script.client.sent);
            scope.spawn(move || {
                trickle(stream, sent, &mut ours);
                let _ = stream.shutdown(std::net::Shutdown::Write);
            });
            let mut all = Vec::new();
            if let Err(e) = (&mut &*stream).read_to_end(&mut all) {
                assert!(!matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut), "seed {seed}: the connection does not end");
            }
        });
        return;
    }
    let (_, router) = counted();
    let wanted = script.client.run(&router, 1 + random.below(3000) as usize);
    let mut wire = Wire { stream, client: Client::new(), dec: Decoder::new(4096, 1 << 20) };
    let ids: Vec<u32> = script.streams.iter().map(|(id, _)| *id).filter(|id| !script.reset.contains(id)).collect();
    let reader = wire.stream.try_clone().unwrap();
    let got = std::thread::scope(|scope| {
        let mut ours = Random::new(seed + 1);
        let sent = &script.client.sent;
        scope.spawn(move || trickle(&reader, sent, &mut ours));
        out_of(&answers_of(&mut wire, &ids))
    });
    for &(id, path) in script.streams.iter().filter(|(id, _)| ids.contains(id)) {
        assert_eq!(no_time(&seen(&got, id, path)), no_time(&seen(&wanted, id, path)), "seed {seed}, stream {id} {path}");
    }
}

/// `Clear`, but it agrees on HTTP/1.1.
struct Older(Clear);

impl Session for Older {
    fn receive(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.0.receive(bytes)
    }

    fn output(&mut self) -> Vec<u8> {
        self.0.output()
    }

    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        self.0.read(buffer)
    }

    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        self.0.write(data)
    }

    fn into_wire(self: Box<Self>, socket: TcpStream, _unread: Vec<u8>) -> Box<dyn Stream> {
        Box::new(socket)
    }
}

struct SpokenOlder;

impl Transport for SpokenOlder {
    type Stream = TcpStream;
    const RAW: bool = false;

    fn accept(&self, _socket: &Arc<TcpStream>, _deadline: Instant) -> io::Result<TcpStream> {
        Err(ErrorKind::Unsupported.into())
    }

    fn is_secure(&self) -> bool {
        false
    }

    fn session(&self) -> Option<Box<dyn Session>> {
        Some(Box::new(Older(Clear::default())))
    }
}

/// Some HTTP/1.1 requests one after the other, many of them with a fault. With `whole`, each request has all of its
/// body and the last one closes, so that the server ends without being told that nothing more comes.
fn requests(random: &mut Random, whole: bool) -> Vec<u8> {
    let mut sent = Vec::new();
    for _ in 0..1 + random.below(5) {
        let path: &str = *random.of(&PATHS);
        // (no switch over an in-memory stream, and `/who` says whether there is a peer, which changes its length)
        let path = if path == "/up" || path == "/who" { "/hi" } else { path };
        let method = *random.of(&["GET", "GET", "POST", "HEAD", "DELETE"]);
        let version = if random.one_in(8) { "1.0" } else { "1.1" };
        sent.extend(format!("{method} {path} HTTP/{version}\r\nHost: a\r\n").bytes());
        let body = vec![b'b'; *random.of(&[0, 1, 5, 500, 9000])];
        if random.one_in(10) {
            sent.extend_from_slice(b"Expect: 100-continue\r\n");
        }
        match random.below(if whole { 6 } else { 14 }) {
            0 | 1 => {
                sent.extend(format!("Content-Length: {}\r\n\r\n", body.len()).bytes());
                sent.extend(&body);
            }
            2 => {
                sent.extend_from_slice(b"Transfer-Encoding: chunked\r\n\r\n");
                let mut at = 0;
                while at < body.len() {
                    let n = (1 + random.below(4000) as usize).min(body.len() - at);
                    sent.extend(format!("{n:x}\r\n").bytes());
                    sent.extend(&body[at..at + n]);
                    sent.extend_from_slice(b"\r\n");
                    at += n;
                }
                sent.extend_from_slice(b"0\r\nX-Sum: 1\r\n\r\n");
            }
            3..=5 => sent.extend_from_slice(b"\r\n"),
            6 => sent.extend(format!("Content-Length: {}\r\n\r\n", body.len() + 7).bytes()),
            7 => {
                sent.extend(format!("Content-Length: {}\r\n\r\n", body.len().saturating_sub(3)).bytes());
                sent.extend(&body);
            }
            8 => sent.extend_from_slice(b"Content-Length: 3\r\nContent-Length: 4\r\n\r\nabcd"),
            9 => sent.extend_from_slice(b"Content-Length: 4\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"),
            10 => sent.extend_from_slice(b"Transfer-Encoding: chunked\r\n\r\nzz\r\n"),
            11 => sent.extend_from_slice(b"Content-Length : 1\r\n\r\nx"),
            12 => sent.extend_from_slice(b"Content-Length: 2000000\r\n\r\nabc"),
            _ => sent.extend_from_slice(b"X: a\n b\r\n\r\n"),
        }
    }
    if whole {
        sent.extend_from_slice(b"GET /hi HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n");
    } else if random.one_in(2) {
        for _ in 0..1 + random.below(3) {
            let at = random.below(sent.len() as u64) as usize;
            sent[at] ^= 1 << random.below(8);
        }
    }
    sent
}

/// One HTTP/1.1 client, over plain TCP or (`session`) through `Older`: byte for byte what `serve` answers.
fn one_older_client(seed: u64, address: SocketAddr, session: bool) {
    let mut random = Random::new(seed);
    let sent = requests(&mut random, session);
    let (_, router) = counted();
    let mut pipe = Pipe { step: 1 + random.below(3000) as usize, input: Cursor::new(sent.clone()), output: Vec::new() };
    let _ = handle(&mut pipe, &router);
    let stream = TcpStream::connect(address).unwrap();
    stream.set_read_timeout(Some(LONG)).unwrap();
    stream.set_write_timeout(Some(LONG)).unwrap();
    let mut got = Vec::new();
    std::thread::scope(|scope| {
        let mut ours = Random::new(seed + 1);
        let (stream, sent) = (&stream, &sent);
        scope.spawn(move || {
            trickle(stream, sent, &mut ours);
            if !session {
                let _ = stream.shutdown(std::net::Shutdown::Write);
            }
        });
        if let Err(e) = (&mut &*stream).read_to_end(&mut got) {
            assert!(!matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut), "seed {seed}: the connection does not end");
        }
    });
    let (got, wanted) = (String::from_utf8_lossy(&got), String::from_utf8_lossy(&pipe.output));
    // (a `100 Continue` is sent only when the body is not there yet, which depends on how the bytes arrive)
    let (got, wanted) = (got.replace("HTTP/1.1 100 Continue\r\n\r\n", ""), wanted.replace("HTTP/1.1 100 Continue\r\n\r\n", ""));
    let (got, wanted) = (no_time(&got), no_time(&wanted));
    let at = got.bytes().zip(wanted.bytes()).take_while(|(a, b)| a == b).count();
    assert!(got == wanted, "seed {seed} session={session}: {} and {} bytes, differ at {at}: {:?} / {:?}\nsent {:?}", got.len(), wanted.len(),
        got.get(at.saturating_sub(100)..(at + 100).min(got.len())), wanted.get(at.saturating_sub(100)..(at + 100).min(wanted.len())),
        String::from_utf8_lossy(&sent[..sent.len().min(600)]));
}

/// The server of `up_with` for a transport of its own.
fn up_as<T: Transport>(transport: Option<T>, router: Router<Handler>) -> Up {
    let listener = own_listener();
    let address = listener.local_addr().unwrap();
    let config = AsyncConfig { loops: 2, workers: 3, max_connections: 100, timeout: LONG, name: "older".to_owned() };
    match transport {
        Some(transport) => {
            let server = Server::with_transport(listener, transport).unwrap();
            let stopper = server.stopper();
            std::thread::spawn(move || server.serve_async(router, config));
            Up { address, stopper }
        }
        None => {
            let server = Server::new(listener).unwrap();
            let stopper = server.stopper();
            std::thread::spawn(move || server.serve_async(router, config));
            Up { address, stopper }
        }
    }
}

#[test]
#[ignore = "runs at random; run with --ignored, SCHEDULE_SECONDS and SCHEDULE_SEED say how long and which"]
fn random_schedules_get_the_answers_of_serve() {
    let _turn = heavy();
    let number = |name: &str| std::env::var(name).ok().and_then(|value| value.parse::<u64>().ok());
    let time = Duration::from_secs(number("SCHEDULE_SECONDS").unwrap_or(60));
    let from = number("SCHEDULE_SEED").unwrap_or(1);
    let (_, router) = counted();
    let up = up_with(router, LONG, 3, 100);
    let plain = up_as(None::<SpokenOlder>, counted().1);
    let older = up_as(Some(SpokenOlder), counted().1);
    let started = Instant::now();
    // (one seed again runs alone)
    let clients = if number("SCHEDULE_SEED").is_some() { 1 } else { 4 };
    let done: Vec<u64> = std::thread::scope(|scope| {
        let clients: Vec<_> = (0..clients)
            .map(|client| {
                let (address, plain, older) = (up.address, plain.address, older.address);
                scope.spawn(move || {
                    let mut seed = from + client;
                    let mut done = 0u64;
                    loop {
                        let ran = std::panic::catch_unwind(|| match seed / 4 % 4 {
                            0 => one_older_client(seed, plain, false),
                            1 => one_older_client(seed, older, true),
                            _ => one_client(seed, address),
                        });
                        if let Err(panic) = ran {
                            eprintln!("random schedules: SCHEDULE_SEED={seed} fails");
                            std::panic::resume_unwind(panic);
                        }
                        done += 1;
                        seed += 4;
                        if started.elapsed() >= time || number("SCHEDULE_SEED").is_some() {
                            return done;
                        }
                    }
                })
            })
            .collect();
        clients.into_iter().map(|client| client.join().unwrap()).collect()
    });
    eprintln!("random schedules: {} connections from seed {from} in {:?}", done.iter().sum::<u64>(), started.elapsed());
    // No connection is left behind.
    for up in [&up, &plain, &older] {
        assert_eq!(up.stopper.stop(LONG).cut_off, 0);
    }
}
