//! The seam of the async mode (`Session`), with a small protocol of its own. Its set-up is `HI`, answered `OK`
//! (`NO` to anything else, and `HS` takes two seconds); then each byte is XORed with `KEY`. It says `BYE` when
//! it closes and `ERR` when the end is a fault, and takes the client's byte 0 as its `BYE`. `receive` takes at
//! most `TAKE` bytes at a time and `write` at most `GIVE`, so that every loop over what was not taken is run.
//! TLS is tested in the `https` crate.

use super::asynch::wide;
use super::{answers, heavy, own_listener, router};
use crate::{AsyncConfig, Call, Handler, Server, Session, Stopper, Transport, MAX_ASYNC_HANDSHAKES};
use http::response::{Response, Wire};
use http::router::Router;
use std::collections::VecDeque;
use std::io::{self, ErrorKind, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::mpsc::channel;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const KEY: u8 = 0x5a;
const TAKE: usize = 7;
const GIVE: usize = 5000;

#[derive(Default)]
struct Scrambled {
    hello: Vec<u8>,
    arrived: VecDeque<u8>,
    closed: bool,
    said: bool,
    out: Vec<u8>,
}

impl Session for Scrambled {
    fn receive(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let taken = bytes.len().min(TAKE);
        for &byte in &bytes[..taken] {
            if self.handshaking() {
                self.hello.push(byte);
                if self.hello.len() == 2 {
                    if self.hello != b"HI" && self.hello != b"HS" {
                        self.out.extend_from_slice(b"NO");
                        return Err(ErrorKind::InvalidData.into());
                    }
                    if self.hello == b"HS" {
                        std::thread::sleep(Duration::from_secs(2));
                    }
                    self.out.extend_from_slice(b"OK");
                }
            } else if byte == 0 {
                self.closed = true;
            } else if !self.closed {
                self.arrived.push_back(byte ^ KEY);
            }
        }
        Ok(taken)
    }

    fn output(&mut self) -> Vec<u8> {
        std::mem::take(&mut self.out)
    }

    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        if self.arrived.is_empty() {
            return if self.closed { Ok(0) } else { Err(ErrorKind::WouldBlock.into()) };
        }
        let n = buffer.len().min(self.arrived.len());
        for (to, byte) in buffer.iter_mut().zip(self.arrived.drain(..n)) {
            *to = byte;
        }
        Ok(n)
    }

    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        let taken = data.len().min(GIVE);
        self.out.extend(data[..taken].iter().map(|b| b ^ KEY));
        Ok(taken)
    }

    fn handshaking(&self) -> bool {
        self.hello.len() < 2
    }

    fn close(&mut self) {
        if !std::mem::replace(&mut self.said, true) {
            self.out.extend_from_slice(b"BYE");
        }
    }

    fn abort(&mut self) {
        if !std::mem::replace(&mut self.said, true) {
            self.out.extend_from_slice(b"ERR");
        }
    }

    fn into_wire(self: Box<Self>, socket: TcpStream, unread: Vec<u8>) -> Box<dyn Wire> {
        Box::new(Unscramble { socket, session: self, unread })
    }
}

/// The blocking stream of a switched connection.
struct Unscramble {
    socket: TcpStream,
    session: Box<Scrambled>,
    unread: Vec<u8>,
}

impl Read for Unscramble {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        loop {
            match self.session.read(buffer) {
                Err(e) if e.kind() == ErrorKind::WouldBlock => {}
                read => return read,
            }
            if self.unread.is_empty() {
                let mut chunk = [0u8; 512];
                let n = self.socket.read(&mut chunk)?;
                if n == 0 {
                    return Err(ErrorKind::UnexpectedEof.into());
                }
                self.unread.extend_from_slice(&chunk[..n]);
            }
            let taken = self.session.receive(&self.unread)?;
            self.unread.drain(..taken);
        }
    }
}

impl Write for Unscramble {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        let taken = self.session.write(data)?;
        let out = self.session.output();
        self.socket.write_all(&out)?;
        Ok(taken)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.socket.flush()
    }
}

impl Drop for Unscramble {
    fn drop(&mut self) {
        self.session.close();
        let _ = self.socket.write_all(&self.session.output());
    }
}

impl Wire for Unscramble {
    fn set_read_timeout(&self, wait: Option<Duration>) -> io::Result<()> {
        self.socket.set_read_timeout(wait)
    }

    fn set_write_timeout(&self, wait: Option<Duration>) -> io::Result<()> {
        self.socket.set_write_timeout(wait)
    }
}

struct Scramble {
    with_session: bool,
}

impl Transport for Scramble {
    type Stream = TcpStream;
    const RAW: bool = false;

    fn accept(&self, _socket: &Arc<TcpStream>, _deadline: Instant) -> io::Result<TcpStream> {
        Err(ErrorKind::Unsupported.into())
    }

    fn is_secure(&self) -> bool {
        false
    }

    fn session(&self) -> Option<Box<dyn Session>> {
        self.with_session.then(|| Box::new(Scrambled::default()) as Box<dyn Session>)
    }
}

/// How long a test waits for what the server must send.
const READ: Duration = Duration::from_secs(20);
const SHORT: Duration = Duration::from_millis(800);
const LONG: Duration = Duration::from_secs(60);

struct Up {
    address: SocketAddr,
    stopper: Stopper,
}

impl Drop for Up {
    fn drop(&mut self) {
        self.stopper.stop(Duration::from_secs(2));
    }
}

fn up(router: Router<Handler>, timeout: Duration, workers: usize, max_connections: usize) -> Up {
    up_on(2, router, timeout, workers, max_connections)
}

fn up_on(loops: usize, router: Router<Handler>, timeout: Duration, workers: usize, max_connections: usize) -> Up {
    let listener = own_listener();
    let address = listener.local_addr().unwrap();
    let server = Server::with_transport(listener, Scramble { with_session: true }).unwrap();
    let stopper = server.stopper();
    let config = AsyncConfig { loops, workers, max_connections, timeout, name: "seam".to_owned() };
    std::thread::spawn(move || server.serve_async(router, config));
    Up { address, stopper }
}

fn routes() -> Router<Handler> {
    router(Default::default())
        .route("GET", "/big", Box::new(|_: &Call| Response::text(200, &"z".repeat(16 << 20))) as Handler)
        .route("GET", "/cut", Box::new(|_: &Call| {
            Response::streaming(200, [Ok(b"abc".to_vec()), Err(io::Error::other("disk gone"))].into_iter())
        }) as Handler)
        .route("GET", "/up", Box::new(|_: &Call| {
            Response::new(101).header("Upgrade", "upper").unwrap().switching(|mut wire, early| {
                let _ = wire.write_all(&early.to_ascii_uppercase());
                let mut byte = [0u8; 1];
                while let Ok(1) = wire.read(&mut byte) {
                    if wire.write_all(&byte.to_ascii_uppercase()).is_err() {
                        return;
                    }
                }
            })
        }) as Handler)
}

fn scramble(bytes: &[u8]) -> Vec<u8> {
    bytes.iter().map(|b| b ^ KEY).collect()
}

fn connect(address: SocketAddr) -> TcpStream {
    let stream = TcpStream::connect(address).unwrap();
    stream.set_read_timeout(Some(READ)).unwrap();
    stream
}

/// Connects and sets the protocol up.
fn hello(address: SocketAddr) -> TcpStream {
    let mut stream = connect(address);
    stream.write_all(b"HI").unwrap();
    assert_eq!(read_exactly(&mut stream, 2), b"OK");
    stream
}

fn read_exactly(stream: &mut TcpStream, n: usize) -> Vec<u8> {
    let mut bytes = vec![0; n];
    stream.read_exact(&mut bytes).unwrap();
    bytes
}

/// Everything up to the end of the connection: the text, and the last word after it.
fn rest(stream: &mut TcpStream) -> (String, String) {
    let mut all = Vec::new();
    let _ = stream.read_to_end(&mut all);
    let word = match all.len().checked_sub(3).map(|at| (at, &all[at..])) {
        Some((at, b"BYE" | b"ERR")) => String::from_utf8(all.split_off(at)).unwrap(),
        _ => String::new(),
    };
    (String::from_utf8_lossy(&scramble(&all)).into_owned(), word)
}

fn until(what: &str, mut done: impl FnMut() -> bool) {
    let end = Instant::now() + READ;
    while !done() {
        assert!(Instant::now() < end, "{what}");
        std::thread::sleep(Duration::from_millis(5));
    }
}

#[test]
fn requests_and_answers_go_through_the_session_of_the_transport() {
    let up = up(routes(), LONG, 2, 10);
    let mut stream = connect(up.address);
    // The set-up in two pieces; then two requests on one connection, the second in two parts, with a body that
    // `receive` takes in many steps.
    stream.write_all(b"H").unwrap();
    std::thread::sleep(Duration::from_millis(20));
    stream.write_all(b"I").unwrap();
    assert_eq!(read_exactly(&mut stream, 2), b"OK");
    let requests = "GET /hi HTTP/1.1\r\nHost: t\r\n\r\nPOST /echo/it HTTP/1.1\r\nHost: t\r\nContent-Length: 40000\r\nConnection: close\r\n\r\n".to_owned()
        + &"x".repeat(40_000);
    let (first, second) = requests.as_bytes().split_at(30);
    stream.write_all(&scramble(first)).unwrap();
    std::thread::sleep(Duration::from_millis(20));
    stream.write_all(&scramble(second)).unwrap();
    let (text, word) = rest(&mut stream);
    assert_eq!(answers(&text), 2, "{}", &text[..text.len().min(400)]);
    assert!(text.ends_with(&"x".repeat(40_000)), "the echoed body is short: {}", text.len());
    assert_eq!(word, "BYE");
}

#[test]
fn what_is_sent_with_the_last_bytes_of_the_set_up_is_read() {
    let up = up(routes(), LONG, 2, 10);
    let mut stream = connect(up.address);
    let mut all = b"HI".to_vec();
    all.extend(scramble(b"GET /hi HTTP/1.1\r\nHost: t\r\nConnection: close\r\n\r\n"));
    stream.write_all(&all).unwrap();
    assert_eq!(read_exactly(&mut stream, 2), b"OK");
    let (text, word) = rest(&mut stream);
    assert!(text.starts_with("HTTP/1.1 200") && text.ends_with("hi"), "{text}");
    assert_eq!(word, "BYE");
}

#[test]
fn a_set_up_that_is_refused_gets_the_protocols_word_and_is_counted() {
    let up = up(routes(), LONG, 2, 10);
    let mut stream = connect(up.address);
    stream.write_all(b"GET / HTTP/1.1\r\n\r\n").unwrap();
    let mut all = Vec::new();
    let _ = stream.read_to_end(&mut all);
    assert_eq!(all, b"NO");
    until("counted", || up.stopper.handshakes().failed == 1);
}

#[test]
fn a_set_up_that_is_not_done_in_time_is_cut_and_counted_and_an_idle_connection_is_closed_with_bye() {
    let up = up(routes(), SHORT, 2, 10);
    let mut idle = hello(up.address);
    let mut slow = connect(up.address);
    let started = Instant::now();
    slow.write_all(b"H").unwrap();
    assert_eq!(rest(&mut slow), (String::new(), String::new()));
    assert!(started.elapsed() < READ / 2);
    assert_eq!(rest(&mut idle), (String::new(), "BYE".to_owned()));
    until("counted", || up.stopper.handshakes().failed == 1);
}

#[test]
fn a_stop_cuts_a_set_up_at_once() {
    let up = up(routes(), LONG, 2, 10);
    let mut slow = connect(up.address);
    slow.write_all(b"H").unwrap();
    // (one that is set up shows that the loops have taken both)
    let _other = hello(up.address);
    let started = Instant::now();
    assert_eq!(up.stopper.stop(LONG).cut_off, 0);
    assert!(started.elapsed() < READ / 2);
    let mut all = Vec::new();
    let _ = slow.read_to_end(&mut all);
    assert!(all.is_empty());
}

#[test]
fn three_slow_set_ups_leave_room_for_a_fourth() {
    // (one loop: with two, one may take all three slow ones, and the other would serve the fourth all the same)
    let up = up_on(1, routes(), LONG, 1, 10);
    let slow: Vec<TcpStream> = (0..3).map(|_| {
        let mut stream = connect(up.address);
        stream.write_all(b"HS").unwrap();
        stream
    }).collect();
    std::thread::sleep(Duration::from_millis(50));
    drop(hello(up.address));
    // (none of the slow ones was done first)
    for stream in &slow {
        stream.set_nonblocking(true).unwrap();
        assert_eq!(stream.peek(&mut [0]).map_err(|e| e.kind()).err(), Some(ErrorKind::WouldBlock));
    }
}

#[test]
fn past_the_limit_of_set_ups_a_new_connection_is_closed_and_served_when_they_have_gone() {
    let _turn = heavy();
    // Both ends of MAX_ASYNC_HANDSHAKES connections are in this process, more files than the usual limit of 1024,
    // and the tests beside it would find none left: a process of its own, with the limit raised.
    wide("tests::session::past_the_limit_of_set_ups_a_new_connection_is_closed_and_served_when_they_have_gone", || {
        let up = up(routes(), LONG, 2, 4000);
        let silent: Vec<TcpStream> = (0..MAX_ASYNC_HANDSHAKES).map(|_| connect(up.address)).collect();
        // The next one is closed with no byte, and counted.
        let mut over = connect(up.address);
        let mut all = Vec::new();
        let _ = over.read_to_end(&mut all);
        assert!(all.is_empty());
        until("refused", || up.stopper.handshakes().refused == 1);
        drop(silent);
        until("they have gone", || up.stopper.handshakes().failed == MAX_ASYNC_HANDSHAKES as u64);
        drop(hello(up.address));
    });
}

#[test]
fn a_set_up_waits_neither_for_busy_workers_nor_holds_a_loop() {
    let (began_tx, began) = channel();
    let (release, release_rx) = channel::<()>();
    let (began_tx, release_rx) = (Mutex::new(began_tx), Mutex::new(release_rx));
    let router = routes().route("GET", "/slow", Box::new(move |_: &Call| {
        began_tx.lock().unwrap().send(()).unwrap();
        let _ = release_rx.lock().unwrap().recv();
        Response::text(200, "slow")
    }) as Handler);
    let up = up(router, LONG, 1, 10);
    let mut busy = hello(up.address);
    busy.write_all(&scramble(b"GET /slow HTTP/1.1\r\nHost: t\r\n\r\n")).unwrap();
    began.recv_timeout(READ).unwrap();
    // The only worker is taken; a set-up runs all the same.
    drop(hello(up.address));
    // While one set-up takes its time, another is done (two handshake threads), and the loops go on.
    let mut slow = connect(up.address);
    slow.write_all(b"HS").unwrap();
    std::thread::sleep(Duration::from_millis(50));
    drop(hello(up.address));
    // (the slow one is still at it: it did not come first, and this one did not wait for it)
    slow.set_nonblocking(true).unwrap();
    assert_eq!(slow.peek(&mut [0]).map_err(|e| e.kind()).err(), Some(ErrorKind::WouldBlock));
    slow.set_nonblocking(false).unwrap();
    assert_eq!(read_exactly(&mut slow, 2), b"OK");
    release.send(()).unwrap();
}

#[test]
fn a_cut_answer_ends_with_the_fault_and_a_whole_one_with_bye() {
    let up = up(routes(), LONG, 2, 10);
    let mut stream = hello(up.address);
    stream.write_all(&scramble(b"GET /cut HTTP/1.1\r\nHost: t\r\n\r\n")).unwrap();
    let (text, word) = rest(&mut stream);
    assert!(text.starts_with("HTTP/1.1 200") && text.contains("abc") && !text.contains("0\r\n\r\n"), "{text}");
    assert_eq!(word, "ERR");
}

#[test]
fn a_client_that_takes_no_answer_is_cut_and_never_told_bye() {
    let up = up(routes(), SHORT, 2, 10);
    let mut stream = hello(up.address);
    stream.write_all(&scramble(b"GET /big HTTP/1.1\r\nHost: t\r\n\r\n")).unwrap();
    // Nothing is read until the server has let the connection go (a sleep does not do: a busy machine can begin the
    // answer after it): `peek` waits for the answer to begin, and a stop returns when no connection is left.
    assert_eq!(stream.peek(&mut [0]).unwrap(), 1);
    assert_eq!(up.stopper.stop(READ).cut_off, 0, "it was the stop that cut the answer, not its timeout");
    let (text, word) = rest(&mut stream);
    assert!(text.len() < 16 << 20, "the whole answer arrived");
    assert_ne!(word, "BYE");
}

#[test]
fn a_request_that_the_client_ends_early_gets_400_only_after_its_word() {
    let up = up(routes(), LONG, 2, 10);
    let head = b"POST /echo/it HTTP/1.1\r\nHost: t\r\nContent-Length: 10\r\n\r\nabc";
    // The client's own close: a cut request, answered as such.
    let mut stream = hello(up.address);
    stream.write_all(&scramble(head)).unwrap();
    stream.write_all(&[0]).unwrap();
    let (text, word) = rest(&mut stream);
    assert!(text.starts_with("HTTP/1.1 400"), "{text}");
    assert_eq!(word, "BYE");
    // The socket just ends: not the client's close, so no answer, and no `BYE`.
    let mut stream = hello(up.address);
    stream.write_all(&scramble(head)).unwrap();
    stream.shutdown(std::net::Shutdown::Write).unwrap();
    assert_eq!(rest(&mut stream), (String::new(), "ERR".to_owned()));
}

#[test]
fn a_101_hands_over_the_session_as_a_blocking_stream() {
    let up = up(routes(), LONG, 2, 10);
    let mut stream = hello(up.address);
    stream.write_all(&scramble(b"GET /up HTTP/1.1\r\nHost: t\r\nUpgrade: upper\r\nConnection: Upgrade\r\n\r\nearly")).unwrap();
    let mut text = String::new();
    while !text.ends_with("EARLY") {
        let mut byte = [0u8; 1];
        stream.read_exact(&mut byte).unwrap();
        text.push((byte[0] ^ KEY) as char);
    }
    assert!(text.starts_with("HTTP/1.1 101"), "{text}");
    stream.write_all(&scramble(b"more")).unwrap();
    assert_eq!(scramble(&read_exactly(&mut stream, 4)), b"MORE");
    stream.write_all(&[0]).unwrap();
    assert_eq!(rest(&mut stream), (String::new(), "BYE".to_owned()));
}

#[test]
fn past_the_connection_limit_a_new_connection_of_a_session_is_sent_no_plain_answer() {
    let up = up(routes(), LONG, 2, 1);
    let _held = hello(up.address);
    let mut over = connect(up.address);
    let mut all = Vec::new();
    let _ = over.read_to_end(&mut all);
    assert!(all.is_empty(), "{all:?}");
}

#[test]
fn a_transport_that_is_not_raw_and_has_no_session_is_refused_by_serve_async() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let server = Server::with_transport(listener, Scramble { with_session: false }).unwrap();
    let error = server.serve_async(routes(), AsyncConfig::default()).unwrap_err();
    assert_eq!(error.kind(), ErrorKind::InvalidInput);
}

#[test]
fn after_a_write_that_timed_out_the_session_says_nothing_more() {
    let up = up(routes(), SHORT, 2, 10);
    let mut stream = hello(up.address);
    stream.write_all(&scramble(b"GET /big HTTP/1.1\r\nHost: t\r\n\r\n")).unwrap();
    // The client takes nothing from the first byte of the answer until the server has given the write up, and
    // then reads, within the time that a last word has.
    assert_eq!(stream.peek(&mut [0]).unwrap(), 1);
    std::thread::sleep(SHORT + Duration::from_millis(400));
    let (text, word) = rest(&mut stream);
    assert!(text.starts_with("HTTP/1.1 200") && text.len() < 16 << 20, "not cut: {}", text.len());
    assert_eq!(word, "");
}
