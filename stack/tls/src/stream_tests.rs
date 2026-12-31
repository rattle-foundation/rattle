//! `TlsStream` over loopback sockets, against `ServerConnection` in a thread of the test. Each claim of the module
//! doc has a test here: truncation (in the handshake and after it), `close_notify` on `close` and on drop, a
//! deadline for the socket, a failure that stays one, and no byte lost or doubled by a timeout.

#[cfg(test)]
mod tests {
    use std::io::{self, Read, Write};
    use std::net::{SocketAddr, TcpListener, TcpStream};
    use std::sync::{mpsc, Arc, Mutex};
    use std::thread::{self, JoinHandle};
    use std::time::{Duration, Instant};

    use crate::client::harness::{self, Pinned};
    use crate::client::{CertVerifier, ClientConfig};
    use crate::connection::harness::{self as server_harness, Scripted};
    use crate::connection::{EcdsaP256, Failed, Limits, ServerConfig, ServerConnection, Status as ServerStatus};
    use crate::error::AlertDescription;
    use crate::stream::{unless_ended, ConnectError, Error, TlsStream, Timeouts};

    fn pinned() -> Box<dyn CertVerifier> {
        Box::new(Pinned { leaf: server_harness::chain()[0].clone(), key: server_harness::key().verifying_key() })
    }

    fn client_config() -> Arc<ClientConfig> {
        Arc::new(harness::config(pinned()))
    }

    fn server_config(limits: Limits) -> Arc<ServerConfig> {
        Arc::new(ServerConfig {
            chain: server_harness::chain(),
            alpn: vec![b"h2".to_vec()],
            signer: Box::new(EcdsaP256(server_harness::key())),
            limits,
        })
    }

    fn listen() -> (TcpListener, SocketAddr) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        (listener, address)
    }

    fn soon(seconds: u64) -> Option<Instant> {
        Some(Instant::now() + Duration::from_secs(seconds))
    }

    /// The server's side of a connection: the socket and the state machine.
    struct Peer {
        tcp: TcpStream,
        conn: ServerConnection,
        /// How the connection failed, if it did (the client's alert, say).
        failed: Option<Failed>,
    }

    impl Peer {
        fn new(tcp: TcpStream, limits: Limits) -> Peer {
            tcp.set_nodelay(true).unwrap();
            tcp.set_read_timeout(Some(Duration::from_secs(20))).unwrap();
            Peer { tcp, conn: ServerConnection::new(server_config(limits), Box::new(Scripted::new(40))), failed: None }
        }

        /// One read from the socket handed to the state machine; what it has to say goes out. `Ok(0)`: the end.
        fn step(&mut self) -> io::Result<usize> {
            let mut buf = [0u8; 4096];
            let n = self.tcp.read(&mut buf)?;
            let mut at = 0;
            while at < n {
                match self.conn.receive(&buf[at..n]) {
                    Ok(taken) => at += taken,
                    Err(failed) => {
                        self.failed = Some(failed);
                        let _ = self.send();
                        return Err(io::Error::new(io::ErrorKind::InvalidData, format!("{failed:?}")));
                    }
                }
            }
            self.send()?;
            Ok(n)
        }

        fn send(&mut self) -> io::Result<()> {
            let out = self.conn.output();
            self.tcp.write_all(&out)
        }

        fn handshake(&mut self) {
            // (`Closing`: the client's whole answer, its close_notify too, came in one read)
            while !matches!(self.conn.status(), ServerStatus::Connected { .. } | ServerStatus::Closing) {
                assert!(self.step().expect("the server reads") > 0, "the client went away in the handshake");
            }
        }

        fn write(&mut self, data: &[u8]) {
            let mut at = 0;
            while at < data.len() {
                at += self.conn.write(&data[at..]).unwrap();
                self.send().unwrap();
            }
        }

        fn read_all_until_close(&mut self) -> (Vec<u8>, bool) {
            let mut got = Vec::new();
            loop {
                got.extend(self.conn.read(1 << 20));
                if self.conn.end_of_input().is_ok() {
                    return (got, true);
                }
                match self.step() {
                    Ok(0) | Err(_) => {
                        got.extend(self.conn.read(1 << 20));
                        return (got, self.conn.end_of_input().is_ok());
                    }
                    Ok(_) => {}
                }
            }
        }
    }

    /// Runs `script` against the first connection, in a thread; the client's address and the thread.
    fn serve<T: Send + 'static>(script: impl FnOnce(Peer) -> T + Send + 'static) -> (SocketAddr, JoinHandle<T>) {
        serve_with(Limits::default(), script)
    }

    fn serve_with<T: Send + 'static>(
        limits: Limits,
        script: impl FnOnce(Peer) -> T + Send + 'static,
    ) -> (SocketAddr, JoinHandle<T>) {
        let (listener, address) = listen();
        let handle = thread::spawn(move || script(Peer::new(listener.accept().unwrap().0, limits)));
        (address, handle)
    }

    fn connect(address: SocketAddr) -> Result<TlsStream<TcpStream>, ConnectError> {
        let tcp = TcpStream::connect(address).unwrap();
        TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), soon(20))
    }

    /// A socket that refuses every timeout, as macOS does once a reset has ended the connection.
    struct Refusing(TcpStream, io::ErrorKind);

    impl Read for Refusing {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            self.0.read(buf)
        }
    }

    impl Write for Refusing {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            self.0.write(buf)
        }
        fn flush(&mut self) -> io::Result<()> {
            self.0.flush()
        }
    }

    impl Timeouts for Refusing {
        fn set_read_timeout(&self, _: Option<Duration>) -> io::Result<()> {
            Err(self.1.into())
        }
        fn set_write_timeout(&self, _: Option<Duration>) -> io::Result<()> {
            Err(self.1.into())
        }
    }

    fn connect_refusing(address: SocketAddr, kind: io::ErrorKind) -> Result<TlsStream<Refusing>, ConnectError> {
        let tcp = Refusing(TcpStream::connect(address).unwrap(), kind);
        TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), soon(20))
    }

    #[test]
    fn a_socket_that_refuses_its_timeout_still_gives_what_came_and_says_that_it_was_cut() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            peer.write(&[9u8; 3000]);
            // No close_notify: the socket just ends. What the client sends is taken, so that no reset
            // drops what it has not read yet, as one does on Windows.
            peer.tcp.shutdown(std::net::Shutdown::Write).unwrap();
            let _ = io::copy(&mut peer.tcp, &mut io::sink());
        });
        let mut stream = connect_refusing(address, io::ErrorKind::InvalidInput).unwrap();
        stream.write_all(b"unheard").unwrap();
        let mut got = Vec::new();
        let error = stream.read_to_end(&mut got).unwrap_err();
        assert_eq!(got, vec![9u8; 3000]);
        assert_eq!(error.kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(stream.error(), Some(Error::Truncated));
        drop(stream);
        server.join().unwrap();
    }

    #[test]
    fn a_socket_that_refuses_its_timeout_does_not_outlive_the_deadline() {
        let (done, wait) = mpsc::channel::<()>();
        let (address, server) = serve(move |mut peer| {
            peer.handshake();
            let _ = wait.recv_timeout(Duration::from_secs(10));
        });
        let mut stream = connect_refusing(address, io::ErrorKind::InvalidInput).unwrap();
        stream.set_deadline(Some(Instant::now()));
        assert_eq!(stream.read(&mut [0u8; 1]).unwrap_err().kind(), io::ErrorKind::TimedOut);
        assert_eq!(stream.write(b"x").unwrap_err().kind(), io::ErrorKind::TimedOut);
        drop(done);
        server.join().unwrap();
    }

    #[test]
    fn only_the_refusal_of_an_ended_connection_is_left_out() {
        assert!(unless_ended(Ok(())).is_ok());
        assert!(unless_ended(Err(io::ErrorKind::InvalidInput.into())).is_ok());
        let (address, server) = serve(|peer| drop(peer.tcp));
        let refused = connect_refusing(address, io::ErrorKind::PermissionDenied);
        assert!(matches!(refused, Err(ConnectError::Io(e)) if e.kind() == io::ErrorKind::PermissionDenied));
        server.join().unwrap();
    }

    #[test]
    fn a_hundred_thousand_bytes_go_out_and_come_back_and_the_close_is_clean_both_ways() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            let (got, closed) = peer.read_all_until_close();
            peer.write(&got);
            peer.conn.close();
            peer.send().unwrap();
            (got.len(), closed)
        });
        let mut stream = connect(address).unwrap();
        assert_eq!(stream.alpn(), Some(b"h2".to_vec()));
        let data: Vec<u8> = (0..100_000u32).map(|i| (i % 251) as u8).collect();
        stream.write_all(&data).unwrap();
        stream.close().unwrap();
        // The echo ends with the server's close_notify: that is an end of the data and no error.
        let mut back = Vec::new();
        stream.read_to_end(&mut back).unwrap();
        assert_eq!(back, data);
        assert_eq!(server.join().unwrap(), (100_000, true));
    }

    #[test]
    fn the_end_of_the_socket_without_a_close_notify_is_a_truncation_not_an_end_of_the_data() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            peer.write(&[7u8; 5000]);
            // No close_notify: the socket just ends.
            drop(peer.tcp);
        });
        let mut stream = connect(address).unwrap();
        let mut got = Vec::new();
        let error = stream.read_to_end(&mut got).unwrap_err();
        server.join().unwrap();
        assert_eq!(got, vec![7u8; 5000], "what came before the cut is still read");
        assert_eq!(error.kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(stream.error(), Some(Error::Truncated));
        assert!(error.to_string().contains("close_notify"), "{error}");
    }

    #[test]
    fn a_close_notify_ends_the_data_although_the_socket_stays_open() {
        let (done, wait) = mpsc::channel::<()>();
        let (address, server) = serve(move |mut peer| {
            peer.handshake();
            peer.write(&[3u8; 1000]);
            peer.conn.close();
            peer.send().unwrap();
            // The socket stays open until the client has read: one that waits for its end is stuck for ten seconds.
            let _ = wait.recv_timeout(Duration::from_secs(10));
        });
        let mut stream = connect(address).unwrap();
        let started = Instant::now();
        let mut got = Vec::new();
        stream.read_to_end(&mut got).unwrap();
        assert_eq!(got, vec![3u8; 1000]);
        assert!(started.elapsed() < Duration::from_secs(5), "the read waited for the end of the socket: {:?}", started.elapsed());
        drop(done);
        assert_eq!(stream.error(), None);
        drop(stream);
        server.join().unwrap();
    }

    #[test]
    fn a_server_that_ends_its_side_right_behind_its_finished_is_connected_to_and_heard() {
        for said in [&b""[..], b"421 too many connections"] {
            let (done, wait) = mpsc::channel::<()>();
            let (address, server) = serve(move |mut peer| {
                // The flight, the data and the close_notify in one write: a server need not wait for the client's
                // Finished before it says something (RFC 9846 section 4.5.3).
                let mut hello = [0u8; 4096];
                let n = peer.tcp.read(&mut hello).unwrap();
                assert_eq!(peer.conn.receive(&hello[..n]).unwrap(), n);
                peer.conn.layer_mut().write_data(said).unwrap();
                peer.conn.close();
                peer.send().unwrap();
                // The socket stays open: a client that does not see the end of the handshake waits for more.
                let _ = wait.recv_timeout(Duration::from_secs(10));
            });
            let mut stream = connect(address).unwrap();
            assert_eq!(stream.alpn(), Some(b"h2".to_vec()));
            let mut got = Vec::new();
            stream.read_to_end(&mut got).unwrap();
            assert_eq!(got, said);
            drop(done);
            server.join().unwrap();
        }
    }

    #[test]
    fn the_end_of_the_socket_inside_the_handshake_is_a_truncation_too() {
        // Before the first byte of the server's flight, and after a few.
        for bytes_before_the_cut in [0usize, 60] {
            let (address, server) = serve(move |mut peer| {
                // The hello is read in both cases: a socket that is closed with unread bytes sends a reset, not an end.
                let mut buf = [0u8; 4096];
                let n = peer.tcp.read(&mut buf).unwrap();
                if bytes_before_the_cut > 0 {
                    // Send only the first bytes of the answer.
                    peer.conn.receive(&buf[..n]).unwrap();
                    let out = peer.conn.output();
                    peer.tcp.write_all(&out[..bytes_before_the_cut.min(out.len())]).unwrap();
                }
                drop(peer.tcp);
            });
            let error = connect(address).unwrap_err();
            server.join().unwrap();
            assert!(matches!(error, ConnectError::Tls(Error::Truncated)), "cut after {bytes_before_the_cut} bytes: {error}");
        }
    }

    #[test]
    fn a_close_notify_in_the_middle_of_the_handshake_is_not_a_finished_handshake() {
        let (address, server) = serve(|mut peer| {
            // (the hello is read and not answered)
            peer.tcp.read(&mut [0u8; 4096]).unwrap();
            // An unprotected close_notify (level warning, description 0) where the ServerHello should be.
            peer.tcp.write_all(&[0x15, 3, 3, 0, 2, 1, 0]).unwrap();
            let mut rest = Vec::new();
            let _ = peer.tcp.read_to_end(&mut rest);
        });
        let error = connect(address).unwrap_err();
        let ConnectError::Tls(Error::Failed(failed)) = error else { panic!("{error}") };
        assert!(failed.from_peer);
        server.join().unwrap();
    }

    #[test]
    fn a_refused_certificate_sends_the_alert_and_the_error_says_which() {
        let (address, server) = serve(|mut peer| {
            // The handshake cannot finish: the client sends its alert instead of its Finished.
            while let Ok(n) = peer.step() {
                assert!(n > 0, "the client went away without an alert");
            }
            peer.failed
        });
        let wrong = Pinned { leaf: vec![0x30, 0, 0], key: server_harness::key().verifying_key() };
        let config = Arc::new(harness::config(Box::new(wrong)));
        let tcp = TcpStream::connect(address).unwrap();
        let error = TlsStream::connect_with(tcp, config, Box::new(Scripted::new(90)), soon(20)).unwrap_err();
        let ConnectError::Tls(Error::Failed(failed)) = error else { panic!("{error}") };
        assert_eq!((failed.alert.description, failed.from_peer), (AlertDescription::UnknownCa, false));
        assert_eq!(error.kind(), io::ErrorKind::InvalidData);
        assert!(error.to_string().ends_with("no path to a trusted root (alert UnknownCa)"), "{error}");
        // The server got the alert.
        let heard = server.join().unwrap().expect("the server heard an alert");
        assert_eq!((heard.alert.description, heard.from_peer), (AlertDescription::UnknownCa, true));
    }

    #[test]
    fn after_a_failure_every_call_gives_the_same_error() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            // An alert in the clear after the handshake: a fatal `internal_error` (80).
            peer.tcp.write_all(&[0x15, 3, 3, 0, 2, 2, 80]).unwrap();
            let mut rest = Vec::new();
            let _ = peer.tcp.read_to_end(&mut rest);
        });
        let mut stream = connect(address).unwrap();
        let first = stream.read(&mut [0u8; 10]).unwrap_err();
        let Some(Error::Failed(failed)) = stream.error() else { panic!("{first}") };
        // (a plain alert after the handshake has protected the records is not an alert to trust: it is a fault)
        assert_eq!(failed.alert.description, AlertDescription::UnexpectedMessage);
        assert!(first.to_string().contains("UnexpectedMessage"), "{first}");
        let kept = stream.error();
        for second in [stream.read(&mut [0u8; 10]).unwrap_err(), stream.write(b"x").unwrap_err()] {
            assert_eq!(stream.error(), kept);
            assert_eq!(second.to_string(), first.to_string());
            assert_eq!(second.kind(), first.kind());
        }
        drop(stream);
        server.join().unwrap();
    }

    #[test]
    fn what_came_before_a_failure_is_read_and_then_the_failure() {
        let data: Vec<u8> = (0..5000u32).map(|i| (i % 251) as u8).collect();
        let sent = data.clone();
        let (address, server) = serve(move |mut peer| {
            peer.handshake();
            // The data and a record that is a fault, in one write.
            assert_eq!(peer.conn.write(&sent).unwrap(), sent.len());
            let mut out = peer.conn.output();
            out.extend_from_slice(&[0x15, 3, 3, 0, 2, 2, 80]);
            peer.tcp.write_all(&out).unwrap();
            let _ = peer.tcp.read_to_end(&mut Vec::new());
        });
        let mut stream = connect(address).unwrap();
        // All of it waits in the socket, so that one read takes the data and the fault.
        let mut waiting = vec![0u8; 16 * 1024];
        // (a server that failed has closed the socket, and fewer bytes than these then wait for ever)
        let until = Instant::now() + Duration::from_secs(10);
        while stream.get_ref().peek(&mut waiting).unwrap() < data.len() + 7 {
            assert!(Instant::now() < until, "the server's data and its fault never arrived");
            thread::yield_now();
        }
        let mut got = Vec::new();
        let mut buf = [0u8; 300];
        while got.len() < data.len() {
            let n = stream.read(&mut buf).unwrap_or_else(|e| panic!("after {} bytes: {e}", got.len()));
            got.extend_from_slice(&buf[..n]);
            assert_eq!(stream.error(), None, "no call has given an error yet");
        }
        assert_eq!(got, data);
        for _ in 0..2 {
            assert_eq!(stream.read(&mut buf).unwrap_err().kind(), io::ErrorKind::InvalidData);
            assert!(matches!(stream.error(), Some(Error::Failed(_))));
        }
        drop(stream);
        server.join().unwrap();
    }

    #[test]
    fn a_drop_right_after_the_data_still_sends_the_alert_of_the_failure_behind_it() {
        // `refused`: a deadline refused a `write` before the drop, so that no `close_notify` may go out: an alert may.
        // `told`: a call has told the failure, but behind the deadline, so that it could not send the alert.
        for (refused, told) in [(false, false), (true, false), (false, true), (true, true)] {
            let data: Vec<u8> = (0..5000u32).map(|i| (i % 251) as u8).collect();
            let sent = data.clone();
            let (address, server) = serve(move |mut peer| {
                peer.handshake();
                assert_eq!(peer.conn.write(&sent).unwrap(), sent.len());
                let mut out = peer.conn.output();
                out.extend_from_slice(&[0x15, 3, 3, 0, 2, 2, 80]);
                peer.tcp.write_all(&out).unwrap();
                while matches!(peer.step(), Ok(n) if n > 0) {}
                peer.failed
            });
            // A read queue that the data fills, so that the fault behind it waits until a `read` has made room.
            let mut config = harness::config(pinned());
            config.limits.read_queue = 1000;
            let tcp = TcpStream::connect(address).unwrap();
            let mut stream = TlsStream::connect_with(tcp, Arc::new(config), Box::new(Scripted::new(90)), soon(20)).unwrap();
            let mut waiting = vec![0u8; 16 * 1024];
            // (a limit: after a connection that failed, the socket has less than that for ever)
            let limit = Instant::now() + Duration::from_secs(20);
            while stream.get_ref().peek(&mut waiting).unwrap() < data.len() + 7 {
                assert!(Instant::now() < limit, "the data did not come");
                thread::yield_now();
            }
            // All that was sent, and not one call more that would tell the failure.
            let mut got = vec![0u8; data.len()];
            stream.read_exact(&mut got).unwrap();
            assert_eq!(got, data);
            if refused || told {
                stream.set_deadline(Some(Instant::now()));
            }
            if refused {
                assert_eq!(stream.write(b"x").unwrap_err().kind(), io::ErrorKind::TimedOut);
            }
            if told {
                assert_eq!(stream.read(&mut [0u8; 9]).unwrap_err().kind(), io::ErrorKind::InvalidData);
            }
            drop(stream);
            let failed = server.join().unwrap();
            let failed = failed.unwrap_or_else(|| panic!("the server heard no alert (refused: {refused}, told: {told})"));
            assert!(failed.from_peer, "{failed:?}");
        }
    }

    #[test]
    fn a_connect_to_a_server_that_says_nothing_ends_at_the_deadline() {
        // The server takes the connection and says nothing, for longer than the deadline and shorter than a hang.
        let (address, server) = serve(|peer| {
            thread::sleep(Duration::from_secs(4));
            drop(peer);
        });
        let started = Instant::now();
        let tcp = TcpStream::connect(address).unwrap();
        let deadline = Some(Instant::now() + Duration::from_millis(400));
        let error = TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), deadline).unwrap_err();
        assert!(matches!(error.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock), "{error}");
        let took = started.elapsed();
        assert!(took >= Duration::from_millis(350) && took < Duration::from_secs(3), "{took:?}");
        server.join().unwrap();
    }

    #[test]
    fn a_read_that_timed_out_can_be_tried_again_and_loses_nothing() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            thread::sleep(Duration::from_millis(900));
            peer.write(b"late");
            let _ = peer.read_all_until_close();
        });
        let mut stream = connect(address).unwrap();
        stream.set_deadline(Some(Instant::now() + Duration::from_millis(300)));
        let error = stream.read(&mut [0u8; 16]).unwrap_err();
        assert!(matches!(error.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock), "{error}");
        stream.set_deadline(soon(20));
        let mut buf = [0u8; 16];
        let n = stream.read(&mut buf).unwrap();
        assert_eq!(&buf[..n], b"late");
        // A deadline that has passed fails before the socket is touched.
        stream.set_deadline(Some(Instant::now() - Duration::from_secs(1)));
        assert_eq!(stream.read(&mut buf).unwrap_err().kind(), io::ErrorKind::TimedOut);
        assert_eq!(stream.write(b"x").unwrap_err().kind(), io::ErrorKind::TimedOut);
        stream.set_deadline(soon(20));
        stream.close().unwrap();
        server.join().unwrap();
    }

    #[test]
    fn a_write_that_timed_out_leaves_no_hole_and_no_double() {
        let (gave_up, wait) = mpsc::channel::<()>();
        let (address, server) = serve(move |mut peer| {
            peer.handshake();
            // Not reading until the client has given up: its writes fill the buffers and wait.
            let _ = wait.recv_timeout(Duration::from_secs(10));
            let (got, closed) = peer.read_all_until_close();
            (got, closed, peer.failed.is_none())
        });
        let mut stream = connect(address).unwrap();
        let started = Instant::now();
        stream.set_deadline(Some(started + Duration::from_millis(600)));
        let pattern: Vec<u8> = (0..(1 << 20)).map(|i: u32| (i.wrapping_mul(2_654_435_761) >> 24) as u8).collect();
        let mut accepted = 0usize;
        let mut stuck = None;
        // Up to 64 MiB: enough to fill any socket buffer and the queues.
        for round in 0..64 {
            let mut at = 0;
            while at < pattern.len() {
                match stream.write(&pattern[at..]) {
                    Ok(n) => {
                        at += n;
                        accepted += n;
                    }
                    Err(e) => {
                        stuck = Some(e);
                        break;
                    }
                }
            }
            if stuck.is_some() {
                assert!(round > 0 || at > 0, "nothing was accepted at all");
                break;
            }
        }
        let stuck = stuck.expect("the writes never waited, so the test proved nothing");
        // The timeout reached the socket: the write that was stuck gave up at the deadline, not when the server
        // started to read (after 10 s).
        assert!(started.elapsed() < Duration::from_secs(5), "{:?}", started.elapsed());
        drop(gave_up);
        assert!(matches!(stuck.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock), "{stuck}");
        stream.set_deadline(soon(60));
        let expected: Vec<u8> = pattern.iter().cycle().take(accepted).copied().collect();
        if cfg!(windows) {
            // The socket cannot be written to any more: the server gets a beginning of the data, cut, and no record
            // twice.
            assert_eq!(stream.flush().unwrap_err().kind(), io::ErrorKind::TimedOut);
            assert_eq!(stream.write(b"x").unwrap_err().kind(), io::ErrorKind::TimedOut);
            assert_eq!(stream.close().unwrap_err().kind(), io::ErrorKind::TimedOut);
            drop(stream);
            let (got, closed, records_good) = server.join().unwrap();
            assert!(records_good, "the server got a record that does not check out");
            assert!(!closed);
            assert!(expected.starts_with(&got), "the bytes that arrived are not a beginning of those accepted");
            return;
        }
        // The bytes accepted are all of them that the server may get: flush the rest, then close.
        stream.flush().unwrap();
        stream.close().unwrap();
        let (got, closed, _) = server.join().unwrap();
        assert!(closed);
        assert_eq!(got.len(), accepted);
        assert!(got == expected, "the bytes that arrived are not the bytes that were accepted");
    }

    /// A socket of the Windows kind: armed, one write sends all of its bytes and still says that it timed out.
    struct LateSend {
        tcp: TcpStream,
        armed: Arc<std::sync::atomic::AtomicBool>,
    }

    impl Read for LateSend {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            self.tcp.read(buf)
        }
    }

    impl Write for LateSend {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            if self.armed.swap(false, std::sync::atomic::Ordering::SeqCst) {
                self.tcp.write_all(buf)?;
                return Err(io::ErrorKind::TimedOut.into());
            }
            self.tcp.write(buf)
        }

        fn flush(&mut self) -> io::Result<()> {
            self.tcp.flush()
        }
    }

    impl crate::stream::Timeouts for LateSend {
        fn set_read_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.tcp.set_read_timeout(timeout)
        }
        fn set_write_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.tcp.set_write_timeout(timeout)
        }
    }

    #[test]
    fn nothing_is_sent_again_after_a_timeout_that_ends_the_writing() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            let (got, closed) = peer.read_all_until_close();
            (got, closed, peer.failed.is_none())
        });
        let armed = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let tcp = LateSend { tcp: TcpStream::connect(address).unwrap(), armed: armed.clone() };
        let mut stream = TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), soon(20)).unwrap();
        stream.timeout_ends_writing = true;
        armed.store(true, std::sync::atomic::Ordering::SeqCst);
        assert_eq!(stream.write(b"first").unwrap(), 5);
        assert_eq!(stream.flush().unwrap_err().kind(), io::ErrorKind::TimedOut);
        assert_eq!(stream.write(b"second").unwrap_err().kind(), io::ErrorKind::TimedOut);
        assert_eq!(stream.close().unwrap_err().kind(), io::ErrorKind::TimedOut);
        drop(stream);
        let (got, closed, records_good) = server.join().unwrap();
        assert!(records_good, "the server got a record twice");
        assert!(!closed);
        assert_eq!(got, b"first");
    }

    /// A socket whose connection the server has reset: armed, it takes no byte, and as on macOS no timeout either. What
    /// came in before is still there to read.
    struct Reset {
        tcp: TcpStream,
        armed: Arc<std::sync::atomic::AtomicBool>,
        refuses: io::ErrorKind,
        /// The writes that it refused.
        refused: usize,
    }

    impl Reset {
        fn check(&self, refusal: io::ErrorKind) -> io::Result<()> {
            if self.armed.load(std::sync::atomic::Ordering::SeqCst) { Err(refusal.into()) } else { Ok(()) }
        }
    }

    impl Read for Reset {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            self.tcp.read(buf)
        }
    }

    impl Write for Reset {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            self.check(self.refuses).inspect_err(|_| self.refused += 1)?;
            self.tcp.write(buf)
        }

        fn flush(&mut self) -> io::Result<()> {
            self.tcp.flush()
        }
    }

    impl crate::stream::Timeouts for Reset {
        fn set_read_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.check(io::ErrorKind::InvalidInput)?;
            self.tcp.set_read_timeout(timeout)
        }
        fn set_write_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.check(io::ErrorKind::InvalidInput)?;
            self.tcp.set_write_timeout(timeout)
        }
    }

    /// A stream that is connected and whose socket then takes no more; the server has sent `answer`, and a
    /// `close_notify` if `clean`, before it closed.
    fn reset_after(answer: &'static [u8], clean: bool, refuses: io::ErrorKind) -> TlsStream<Reset> {
        let (address, server) = serve(move |mut peer| {
            peer.handshake();
            peer.write(answer);
            if clean {
                peer.conn.close();
                peer.send().unwrap();
            }
        });
        let armed = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let tcp = Reset { tcp: TcpStream::connect(address).unwrap(), armed: armed.clone(), refuses, refused: 0 };
        let stream = TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), soon(20)).unwrap();
        server.join().unwrap();
        armed.store(true, std::sync::atomic::Ordering::SeqCst);
        stream
    }

    #[test]
    fn what_came_before_a_reset_is_read_although_the_socket_takes_no_more() {
        for refuses in [io::ErrorKind::BrokenPipe, io::ErrorKind::ConnectionReset, io::ErrorKind::ConnectionAborted] {
            let mut stream = reset_after(b"too large", true, refuses);
            // The first write is the connection's; from then on every write says why nothing goes out.
            assert_eq!(stream.write(b"the body").unwrap(), 8);
            assert_eq!(stream.write(b"more").unwrap_err().kind(), refuses);
            let mut got = Vec::new();
            stream.read_to_end(&mut got).unwrap();
            assert_eq!(got, b"too large");
            assert_eq!(stream.write(b"more").unwrap_err().kind(), refuses);
            assert_eq!(stream.close().unwrap_err().kind(), refuses);
            assert_eq!(stream.get_ref().refused, 1, "the socket was asked again");
        }
    }

    #[test]
    fn a_reset_does_not_turn_a_cut_answer_into_a_whole_one() {
        let mut stream = reset_after(b"half of", false, io::ErrorKind::BrokenPipe);
        assert_eq!(stream.write(b"the body").unwrap(), 8);
        let mut got = Vec::new();
        assert_eq!(stream.read_to_end(&mut got).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(got, b"half of");
        assert_eq!(stream.error(), Some(Error::Truncated));
    }

    #[test]
    fn only_the_refusal_of_a_connection_that_is_over_is_left_out_of_the_timeouts() {
        assert!(unless_ended(Err(io::ErrorKind::InvalidInput.into())).is_ok());
        let other = unless_ended(Err(io::ErrorKind::PermissionDenied.into()));
        assert_eq!(other.unwrap_err().kind(), io::ErrorKind::PermissionDenied);
    }

    #[test]
    fn a_write_that_fails_for_another_reason_is_still_the_error_of_the_read() {
        let mut stream = reset_after(b"an answer", true, io::ErrorKind::PermissionDenied);
        assert_eq!(stream.write(b"the body").unwrap(), 8);
        assert_eq!(stream.read(&mut [0; 9]).unwrap_err().kind(), io::ErrorKind::PermissionDenied);
    }

    #[test]
    fn data_that_is_here_is_read_although_a_write_hangs() {
        let data: Vec<u8> = (0..5000u32).map(|i| (i % 251) as u8).collect();
        let sent = data.clone();
        let (done, wait) = mpsc::channel::<()>();
        let (address, server) = serve(move |mut peer| {
            peer.handshake();
            peer.write(&sent);
            // It reads nothing more, so the client's writes fill the buffers and wait.
            let _ = wait.recv_timeout(Duration::from_secs(30));
        });
        let mut stream = connect(address).unwrap();
        // The 5,000 bytes are one record: after the first small read the connection holds the rest.
        let mut buf = [0u8; 300];
        let n = stream.read(&mut buf).unwrap();
        let mut got = buf[..n].to_vec();
        stream.set_deadline(Some(Instant::now() + Duration::from_millis(300)));
        let block = vec![7u8; 1 << 20];
        let stuck = (0..256).find_map(|_| stream.write_all(&block).err()).expect("the writes never waited");
        assert!(matches!(stuck.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock), "{stuck}");
        while got.len() < data.len() {
            let n = stream.read(&mut buf).unwrap_or_else(|e| panic!("after {} bytes: {e}", got.len()));
            got.extend_from_slice(&buf[..n]);
        }
        assert_eq!(got, data);
        // Only a read that needs the socket meets the write that hangs.
        assert!(matches!(stream.read(&mut buf).unwrap_err().kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock));
        drop(done);
        server.join().unwrap();
    }

    #[test]
    fn a_server_that_sends_one_byte_at_a_time_is_read_whole() {
        let (address, server) = serve(|mut peer| {
            // The server's flight, one byte per write.
            peer.step().unwrap();
            let out = peer.conn.output();
            for byte in &out {
                peer.tcp.write_all(&[*byte]).unwrap();
            }
            peer.handshake();
            let data: Vec<u8> = (0..3000u32).map(|i| i as u8).collect();
            let sealed = {
                let mut sent = 0;
                let mut bytes = Vec::new();
                while sent < data.len() {
                    sent += peer.conn.write(&data[sent..]).unwrap();
                    bytes.extend(peer.conn.output());
                }
                bytes
            };
            for byte in &sealed {
                peer.tcp.write_all(&[*byte]).unwrap();
            }
            peer.conn.close();
            peer.send().unwrap();
        });
        let mut stream = connect(address).unwrap();
        let mut got = Vec::new();
        stream.read_to_end(&mut got).unwrap();
        assert_eq!(got, (0..3000u32).map(|i| i as u8).collect::<Vec<u8>>());
        server.join().unwrap();
    }

    #[test]
    fn close_sends_one_close_notify_and_so_does_a_stream_that_is_dropped() {
        for explicit in [true, false] {
            let (address, server) = serve(|mut peer| {
                peer.handshake();
                peer.read_all_until_close()
            });
            let mut stream = connect(address).unwrap();
            stream.write_all(b"hello").unwrap();
            if explicit {
                stream.close().unwrap();
                stream.close().unwrap();
                let after = stream.write(b"more").unwrap_err();
                assert_eq!(after.kind(), io::ErrorKind::BrokenPipe);
            }
            drop(stream);
            let (got, closed) = server.join().unwrap();
            assert_eq!((got, closed), (b"hello".to_vec(), true), "explicit close: {explicit}");
        }
    }

    #[test]
    fn a_stream_whose_server_closed_first_still_ends_its_own_side_with_a_close_notify() {
        for explicit in [true, false] {
            let (address, server) = serve(|mut peer| {
                peer.handshake();
                peer.write(b"bye");
                peer.conn.close();
                peer.send().unwrap();
                peer.read_all_until_close().1
            });
            let mut stream = connect(address).unwrap();
            let mut got = Vec::new();
            stream.read_to_end(&mut got).unwrap();
            assert_eq!(got, b"bye");
            if explicit {
                stream.close().unwrap();
            }
            drop(stream);
            assert!(server.join().unwrap(), "to the server this is a truncation (explicit close: {explicit})");
        }
    }

    #[test]
    fn a_stream_whose_deadline_has_passed_still_sends_a_close_notify_when_it_is_dropped() {
        // As a pool drops an idle connection: long after the deadline of its last use.
        for server_closes_first in [false, true] {
            let (address, server) = serve(move |mut peer| {
                peer.handshake();
                if server_closes_first {
                    peer.conn.close();
                    peer.send().unwrap();
                }
                peer.read_all_until_close().1
            });
            let mut stream = connect(address).unwrap();
            if server_closes_first {
                assert_eq!(stream.read(&mut [0u8; 4]).unwrap(), 0);
            }
            stream.set_deadline(Some(Instant::now()));
            drop(stream);
            assert!(server.join().unwrap(), "to the server this is a truncation (it closed first: {server_closes_first})");
        }
    }

    #[test]
    fn a_drop_does_not_end_a_message_that_was_cut_as_if_it_were_whole() {
        // The deadline passes in the middle of a message, and the next `write` is refused. (`renewed`: the caller sets a
        // new one, to read what the server says to the half that it has.) When the rest goes out after all, it is whole.
        for (renewed, goes_on) in [(false, false), (true, false), (true, true)] {
            let (address, server) = serve(|mut peer| {
                peer.handshake();
                peer.read_all_until_close()
            });
            let mut stream = connect(address).unwrap();
            stream.write_all(b"half").unwrap();
            stream.set_deadline(Some(Instant::now()));
            assert_eq!(stream.write_all(b" and half").unwrap_err().kind(), io::ErrorKind::TimedOut);
            if renewed {
                stream.set_deadline(soon(20));
                stream.flush().unwrap();
            }
            if goes_on {
                stream.write_all(b" and half").unwrap();
            }
            drop(stream);
            let (got, closed) = server.join().unwrap();
            assert_eq!(got, if goes_on { &b"half and half"[..] } else { b"half" });
            assert_eq!(closed, goes_on, "a clean end after {:?} (renewed: {renewed})", String::from_utf8_lossy(&got));
        }
    }

    /// A socket that takes nothing while it is shut. One with a buffer takes every `write`, and its `flush` is what
    /// needs the network.
    struct Shut {
        tcp: TcpStream,
        shut: Arc<std::sync::atomic::AtomicBool>,
        buffer: Option<Vec<u8>>,
    }

    impl Shut {
        fn open(&self) -> io::Result<()> {
            if self.shut.load(std::sync::atomic::Ordering::SeqCst) { Err(io::ErrorKind::WouldBlock.into()) } else { Ok(()) }
        }
    }

    impl Read for Shut {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            self.tcp.read(buf)
        }
    }

    impl Write for Shut {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            if let Some(buffer) = &mut self.buffer {
                buffer.extend_from_slice(buf);
                return Ok(buf.len());
            }
            self.open()?;
            self.tcp.write(buf)
        }

        fn flush(&mut self) -> io::Result<()> {
            self.open()?;
            if let Some(buffer) = &mut self.buffer {
                self.tcp.write_all(buffer)?;
                buffer.clear();
            }
            self.tcp.flush()
        }
    }

    impl crate::stream::Timeouts for Shut {
        fn set_read_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.tcp.set_read_timeout(timeout)
        }
        fn set_write_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.tcp.set_write_timeout(timeout)
        }
    }

    #[test]
    fn a_drop_sends_no_data_that_a_deadline_held_back() {
        // The caller was told that the time is over, and may have asked another server since. Before the deadline the
        // drop sends what waits, and then the message is whole. A `close` that was told the same changes nothing.
        for (passed, closed) in [(true, false), (true, true), (false, false)] {
            let (address, server) = serve(|mut peer| {
                peer.handshake();
                peer.read_all_until_close()
            });
            let shut = Arc::new(std::sync::atomic::AtomicBool::new(false));
            let tcp = Shut { tcp: TcpStream::connect(address).unwrap(), shut: Arc::clone(&shut), buffer: None };
            let mut stream = TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), soon(20)).unwrap();
            shut.store(true, std::sync::atomic::Ordering::SeqCst);
            stream.write_all(b"an order").unwrap();
            assert_eq!(stream.flush().unwrap_err().kind(), io::ErrorKind::WouldBlock);
            if passed {
                stream.set_deadline(Some(Instant::now()));
                assert_eq!(stream.flush().unwrap_err().kind(), io::ErrorKind::TimedOut);
            }
            if closed {
                assert_eq!(stream.close().unwrap_err().kind(), io::ErrorKind::TimedOut);
            }
            shut.store(false, std::sync::atomic::Ordering::SeqCst);
            drop(stream);
            let expected = if passed { (Vec::new(), false) } else { (b"an order".to_vec(), true) };
            assert_eq!(server.join().unwrap(), expected, "the deadline had passed: {passed}, closed: {closed}");
        }
    }

    #[test]
    fn a_close_that_came_too_late_is_made_good_by_the_next_one_or_by_the_drop() {
        for again in [false, true] {
            let (address, server) = serve(|mut peer| {
                peer.handshake();
                peer.read_all_until_close()
            });
            let mut stream = connect(address).unwrap();
            stream.write_all(b"all").unwrap();
            // An idle connection, long after the deadline of its last use.
            stream.set_deadline(Some(Instant::now()));
            assert_eq!(stream.close().unwrap_err().kind(), io::ErrorKind::TimedOut);
            if again {
                stream.set_deadline(soon(20));
                stream.close().unwrap();
                // Now it is said, and there is nothing to add, however late it is.
                stream.set_deadline(Some(Instant::now()));
                stream.close().unwrap();
                assert_eq!(server.join().unwrap(), (b"all".to_vec(), true), "after the second close");
            } else {
                drop(stream);
                assert_eq!(server.join().unwrap(), (b"all".to_vec(), true), "after the drop");
            }
        }
    }

    #[test]
    fn a_close_is_done_when_the_socket_has_flushed_it() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            peer.read_all_until_close()
        });
        let shut = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let tcp = Shut { tcp: TcpStream::connect(address).unwrap(), shut: Arc::clone(&shut), buffer: None };
        let mut stream = TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), soon(20)).unwrap();
        stream.get_mut().buffer = Some(Vec::new());
        stream.write_all(b"all").unwrap();
        shut.store(true, std::sync::atomic::Ordering::SeqCst);
        assert_eq!(stream.close().unwrap_err().kind(), io::ErrorKind::WouldBlock);
        shut.store(false, std::sync::atomic::Ordering::SeqCst);
        stream.close().unwrap();
        assert_eq!(stream.get_ref().buffer, Some(Vec::new()), "the close said that it is done");
        assert_eq!(server.join().unwrap(), (b"all".to_vec(), true));
    }

    /// A socket that keeps the last write timeout it was given. (On Windows a clone of a socket does not
    /// show the timeouts of the other.)
    struct Told {
        tcp: TcpStream,
        write: Arc<Mutex<Option<Duration>>>,
    }

    impl Read for Told {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            self.tcp.read(buf)
        }
    }

    impl Write for Told {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            self.tcp.write(buf)
        }
        fn flush(&mut self) -> io::Result<()> {
            self.tcp.flush()
        }
    }

    impl Timeouts for Told {
        fn set_read_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            self.tcp.set_read_timeout(timeout)
        }
        fn set_write_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            *self.write.lock().unwrap() = timeout;
            self.tcp.set_write_timeout(timeout)
        }
    }

    #[test]
    fn dropping_a_stream_never_waits_for_a_peer_that_reads_nothing() {
        // The peer finishes the handshake and reads no more, and the send buffer is filled (through the socket
        // itself, so that the stream has set no timeout on it), so that not even a `close_notify` fits. A drop has
        // to return anyway: with no deadline the write would block for ever, and with a far one until then. One that
        // has passed gets the same short time. (The client runs in a thread, so that a stuck drop fails the test.)
        for (deadline, passed) in [(None, false), (soon(60), false), (soon(60), true)] {
            let (release, wait) = std::sync::mpsc::channel::<()>();
            let (shaken, handshake_done) = std::sync::mpsc::channel::<()>();
            let (address, server) = serve(move |mut peer| {
                peer.handshake();
                shaken.send(()).unwrap();
                let _ = wait.recv_timeout(Duration::from_secs(30));
                drop(peer);
            });
            let (done, finished) = std::sync::mpsc::channel();
            let told = Arc::new(Mutex::new(None));
            let written = told.clone();
            let client = thread::spawn(move || {
                let tcp = TcpStream::connect(address).unwrap();
                // (a handshake deadline would leave its timeouts on the socket: the case of `None` has none)
                let mut stream = TlsStream::connect_with(Told { tcp, write: written.clone() }, client_config(), Box::new(Scripted::new(90)), deadline).unwrap();
                handshake_done.recv_timeout(Duration::from_secs(10)).unwrap(); // the server reads nothing more
                stream.get_mut().tcp.set_nonblocking(true).unwrap();
                let chunk = vec![7u8; 64 * 1024];
                loop {
                    match stream.get_mut().tcp.write(&chunk) {
                        Ok(_) => {}
                        Err(e) if e.kind() == io::ErrorKind::WouldBlock => break,
                        Err(e) => panic!("{e}"),
                    }
                }
                stream.get_mut().tcp.set_nonblocking(false).unwrap();
                if passed {
                    stream.set_deadline(Some(Instant::now()));
                }
                let started = Instant::now();
                drop(stream);
                let _ = done.send((started.elapsed(), *written.lock().unwrap()));
            });
            let waited = finished.recv_timeout(Duration::from_secs(10));
            drop(release); // lets the peer go, so that a client that is stuck ends too
            server.join().unwrap();
            let (waited, given) = waited.unwrap_or_else(|_| panic!("the client was still stuck after 10 s (deadline {deadline:?})"));
            client.join().unwrap();
            assert!(waited < Duration::from_secs(1), "the drop waited {waited:?}");
            // (the clock of a busy machine says little about the 20 ms: what the socket was told says it, in its own steps)
            assert!(given.is_some_and(|given| given <= Duration::from_millis(30)), "the drop gave the socket {given:?}");
        }
    }

    #[test]
    fn a_stream_that_failed_sends_no_close_notify_when_dropped() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            peer.tcp.write_all(&[0x15, 3, 3, 0, 2, 2, 80]).unwrap();
            peer.read_all_until_close()
        });
        let mut stream = connect(address).unwrap();
        assert!(stream.read(&mut [0u8; 4]).is_err());
        drop(stream);
        let (_, closed) = server.join().unwrap();
        assert!(!closed);
    }

    #[test]
    fn key_updates_on_both_sides_do_not_disturb_the_data() {
        // Each side changes its write key after every second record.
        let limits = Limits { rekey_after: 2, ..Limits::default() };
        let (address, server) = serve_with(limits, |mut peer| {
            peer.handshake();
            // Echo each message as it comes, until the client closes.
            let mut echoed = 0;
            loop {
                let data = peer.conn.read(1 << 20);
                if !data.is_empty() {
                    echoed += data.len();
                    peer.write(&data);
                } else if peer.conn.end_of_input().is_ok() || peer.step().map_or(true, |n| n == 0) {
                    break;
                }
            }
            echoed
        });
        let mut config = harness::config(pinned());
        config.limits.rekey_after = 2;
        let tcp = TcpStream::connect(address).unwrap();
        let mut stream = TlsStream::connect_with(tcp, Arc::new(config), Box::new(Scripted::new(90)), soon(20)).unwrap();
        let mut total = 0;
        for i in 0..40u8 {
            let message = vec![i; 100 + usize::from(i)];
            stream.write_all(&message).unwrap();
            let mut back = vec![0u8; message.len()];
            stream.read_exact(&mut back).unwrap();
            assert_eq!(back, message);
            total += message.len();
        }
        stream.close().unwrap();
        assert_eq!(server.join().unwrap(), total);
    }

    #[test]
    fn a_stream_with_no_deadline_leaves_the_timeouts_of_the_socket_alone() {
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            peer.write(b"x");
            let _ = peer.read_all_until_close();
        });
        let tcp = TcpStream::connect(address).unwrap();
        tcp.set_read_timeout(Some(Duration::from_secs(17))).unwrap();
        tcp.set_write_timeout(Some(Duration::from_secs(19))).unwrap();
        let mut stream = TlsStream::connect_with(tcp, client_config(), Box::new(Scripted::new(90)), None).unwrap();
        assert_eq!(stream.read(&mut [0u8; 1]).unwrap(), 1);
        assert_eq!(stream.get_ref().read_timeout().unwrap(), Some(Duration::from_secs(17)));
        assert_eq!(stream.get_ref().write_timeout().unwrap(), Some(Duration::from_secs(19)));
        stream.close().unwrap();
        server.join().unwrap();
    }

    #[test]
    fn a_full_read_queue_holds_the_input_until_it_is_read_and_loses_none() {
        // The connection takes 600 bytes of data at a time from the socket; the server sends 80,000 in one go.
        let (address, server) = serve(|mut peer| {
            peer.handshake();
            let data: Vec<u8> = (0..80_000u32).map(|i| (i % 253) as u8).collect();
            peer.write(&data);
            peer.conn.close();
            peer.send().unwrap();
            data.len()
        });
        let mut config = harness::config(pinned());
        config.limits.read_queue = 600;
        let tcp = TcpStream::connect(address).unwrap();
        let mut stream = TlsStream::connect_with(tcp, Arc::new(config), Box::new(Scripted::new(90)), soon(20)).unwrap();
        let mut got = Vec::new();
        let mut buf = [0u8; 97];
        loop {
            let n = stream.read(&mut buf).unwrap();
            if n == 0 {
                break;
            }
            got.extend_from_slice(&buf[..n]);
        }
        assert_eq!(got, (0..80_000u32).map(|i| (i % 253) as u8).collect::<Vec<u8>>());
        assert_eq!(server.join().unwrap(), 80_000);
    }

    #[test]
    fn a_stream_cannot_be_started_without_random_numbers() {
        let mut random = Scripted::new(1);
        random.fail_on = Some(1);
        let (listener, address) = listen();
        let tcp = TcpStream::connect(address).unwrap();
        let error = TlsStream::connect_with(tcp, client_config(), Box::new(random), soon(5)).unwrap_err();
        // (with a deadline: a start that wrongly worked would wait for a server that is not there)
        assert!(matches!(error, ConnectError::Tls(Error::Start(_))), "{error}");
        drop(listener);
    }
}
