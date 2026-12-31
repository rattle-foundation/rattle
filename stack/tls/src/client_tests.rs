//! Tests of `client.rs`. The happy paths run against `ServerConnection`; every fault runs against a server
//! written here from the RFC (`Fake`), which can send each message wrong in one way, and which checks what the
//! client sends back (its `Finished`, its answer to a `KeyUpdate`). The traces of RFC 8448 run the client
//! machine on the messages of section 3, and the key that signs is pinned: no test accepts every certificate.

#[cfg(test)]
mod tests {
    use std::sync::{Arc, Mutex};

    use crate::builder::unhex;
    use crate::client::harness::{self, Pinned};
    use crate::client::*;
    use crate::client_hello::ClientHello;
    use crate::connection::harness::{self as server_harness, Scripted};
    use crate::connection::{EcdsaP256, Limits, ServerConfig, ServerConnection, Status as ServerStatus};
    use crate::error::{Alert, AlertDescription as A};
    use crate::extension::{self, Extension, KeyShareEntry, types};
    use crate::handshake::{self, MessageReader, types as ht};
    use crate::recordlayer::{Event, RecordLayer};
    use crate::schedule::{EarlySecret, TrafficSecret, Transcript};
    use crate::server::{self, CertificateEntryOut};
    use crate::stream::{ConnectError, Error, Timeouts, TlsStream};
    use crypto::mlkem768;

    const CHUNKS: [usize; 3] = [1, 100, 1_048_576];

    /// A `NewSessionTicket` (section 4.6.1): lifetime, age_add, a nonce, a ticket and no extension.
    const TICKET: [u8; 15] = [0, 0, 14, 16, 1, 2, 3, 4, 1, 0, 0, 1, 0xaa, 0, 0];

    fn key() -> crypto::p256::SigningKey {
        server_harness::key()
    }

    fn leaf() -> Vec<u8> {
        server_harness::chain()[0].clone()
    }

    fn pinned() -> Box<dyn CertVerifier> {
        Box::new(Pinned { leaf: leaf(), key: key().verifying_key() })
    }

    fn client_with(config: ClientConfig) -> ClientConnection {
        ClientConnection::new(Arc::new(config), Box::new(Scripted::new(90))).unwrap()
    }

    fn client() -> ClientConnection {
        client_with(harness::config(pinned()))
    }

    /// Offers `bytes` until all of it has been taken, in pieces of `chunk`.
    fn feed(client: &mut ClientConnection, bytes: &[u8], chunk: usize) -> Result<(), Failed> {
        for piece in bytes.chunks(chunk) {
            let mut at = 0;
            while at < piece.len() {
                let taken = client.receive(&piece[at..])?;
                assert!(taken > 0, "a client that takes nothing");
                at += taken;
            }
        }
        Ok(())
    }

    fn failed(client: &ClientConnection) -> Failed {
        match client.status() {
            Status::Failed(f) => f,
            other => panic!("expected a failure, got {other:?}"),
        }
    }

    // ---------------------------------------------------------------------------
    // A server written for the tests

    #[derive(Clone)]
    struct Opts {
        suite: u16,
        group: u16,
        /// The version that `supported_versions` of the ServerHello selects.
        version: u16,
        /// Some: a ServerHello as TLS 1.2 has it, with no `supported_versions`, and these at the end of its `random`.
        older: Option<[u8; 8]>,
        /// None: the session id of the hello. Some: this.
        echo: Option<Vec<u8>>,
        /// How many HelloRetryRequests to send, one for each hello that comes.
        retries: u32,
        retry_group: Option<u16>,
        retry_cookie: Option<Vec<u8>>,
        /// The key share of the ServerHello: None is the honest one.
        share: Option<Vec<u8>>,
        no_share: bool,
        psk: bool,
        /// The messages after the ServerHello, in order. `Fin` is the `Finished`.
        order: Vec<Msg>,
        ee_extra: Option<(u16, Vec<u8>)>,
        alpn: Option<Vec<u8>>,
        context: Vec<u8>,
        /// The type of an extension in each entry of the `Certificate`.
        cert_extension: Option<u16>,
        /// The context of a `CertificateRequest`, and whether it names signature algorithms.
        request_context: Vec<u8>,
        request_algorithms: bool,
        /// One more extension in the `CertificateRequest`.
        request_extra: Option<(u16, Vec<u8>)>,
        empty_chain: bool,
        scheme: u16,
        bad_signature: bool,
        bad_finished: bool,
        short_finished: bool,
        /// After so many messages of the flight: this, and nothing more of the flight.
        stop_with: Option<(usize, Stop)>,
    }

    #[derive(Clone, Copy, PartialEq, Eq, Debug)]
    enum Stop {
        Alert(A),
        Data,
    }

    #[derive(Clone, Copy, PartialEq, Eq, Debug)]
    enum Msg {
        Ee,
        Request,
        Cert,
        Cv,
        Fin,
        /// A `KeyUpdate` and a `NewSessionTicket`, which are not for this place.
        Update,
        Ticket,
    }

    impl Opts {
        fn honest() -> Opts {
            Opts {
                suite: CIPHER_SUITE,
                group: GROUP,
                version: 0x0304,
                older: None,
                echo: None,
                retries: 0,
                retry_group: Some(GROUP),
                retry_cookie: None,
                share: None,
                no_share: false,
                psk: false,
                order: vec![Msg::Ee, Msg::Cert, Msg::Cv, Msg::Fin],
                ee_extra: None,
                alpn: Some(b"h2".to_vec()),
                context: Vec::new(),
                cert_extension: None,
                request_context: Vec::new(),
                request_algorithms: true,
                request_extra: None,
                empty_chain: false,
                scheme: 0x0403,
                bad_signature: false,
                bad_finished: false,
                short_finished: false,
                stop_with: None,
            }
        }
    }

    #[derive(PartialEq, Eq)]
    enum Phase {
        Hello,
        WaitFinished,
        Done,
    }

    struct Fake {
        layer: RecordLayer,
        o: Opts,
        transcript: Transcript,
        retries_left: u32,
        first_hello: Vec<u8>,
        phase: Phase,
        /// Every handshake message in the order sent or received, for the independent hash of the tests.
        log: Vec<Vec<u8>>,
        client_hs: Option<TrafficSecret>,
        application_client: Option<TrafficSecret>,
        application_server: Option<TrafficSecret>,
        read_secret: Option<TrafficSecret>,
        write_secret: Option<TrafficSecret>,
        /// What the client's `Finished` was: Some(true) if right.
        client_finished: Option<bool>,
        /// The types of the handshake messages that the client sent (after its first hello).
        client_messages: Vec<u8>,
        data: Vec<u8>,
        alerts: Vec<Alert>,
        /// How many of the client's alerts came in the clear.
        plain_alerts: usize,
        ccs_seen: usize,
    }

    impl Fake {
        fn new(o: Opts) -> Fake {
            let mut layer = RecordLayer::new(1 << 16);
            layer.set_ccs_window(true);
            Fake {
                layer,
                retries_left: o.retries,
                o,
                transcript: Transcript::new(),
                first_hello: Vec::new(),
                phase: Phase::Hello,
                log: Vec::new(),
                client_hs: None,
                application_client: None,
                application_server: None,
                read_secret: None,
                write_secret: None,
                client_finished: None,
                client_messages: Vec::new(),
                data: Vec::new(),
                alerts: Vec::new(),
                plain_alerts: 0,
                ccs_seen: 0,
            }
        }

        /// Takes the client's bytes and returns what the server answers.
        fn on_bytes(&mut self, bytes: &[u8]) -> Vec<u8> {
            let mut at = 0;
            while at < bytes.len() {
                at += self.layer.push(&bytes[at..]);
                while let Some(event) = self.layer.next().expect("the client's records are good") {
                    self.on_event(event);
                }
            }
            self.layer.take_output()
        }

        fn on_event(&mut self, event: Event) {
            match event {
                Event::Ignored => self.ccs_seen += 1,
                Event::Data(data) => self.data.extend(data),
                Event::Alert(alert) => self.alerts.push(alert),
                Event::UnprotectedAlert(alert) => {
                    self.plain_alerts += 1;
                    self.alerts.push(alert);
                }
                Event::Message(message) => match self.phase {
                    Phase::Hello => self.on_hello(message.as_bytes()),
                    Phase::WaitFinished if message.msg_type() == ht::CERTIFICATE => {
                        assert!(self.o.order.contains(&Msg::Request), "a certificate that nobody asked for");
                        assert_eq!(message.body(), [0, 0, 0, 0], "no context and no certificate");
                        self.client_messages.push(message.msg_type());
                        self.transcript.add(message.as_bytes()).unwrap();
                    }
                    Phase::WaitFinished => {
                        self.client_messages.push(message.msg_type());
                        assert_eq!(message.msg_type(), ht::FINISHED);
                        let hash = self.transcript.hash();
                        let ok = self.client_hs.as_ref().unwrap().finished_key().verify(&hash, message.body());
                        self.client_finished = Some(ok);
                        self.layer.set_read_keys(self.application_client.as_ref().unwrap()).unwrap();
                        self.read_secret = self.application_client.take();
                        self.phase = Phase::Done;
                    }
                    Phase::Done => {
                        self.client_messages.push(message.msg_type());
                        if message.msg_type() == ht::KEY_UPDATE {
                            let next = self.read_secret.as_ref().unwrap().next();
                            self.layer.set_read_keys(&next).unwrap();
                            self.read_secret = Some(next);
                        }
                    }
                },
            }
        }

        fn on_hello(&mut self, hello_bytes: &[u8]) {
            let hello = ClientHello::parse_message(hello_bytes).unwrap();
            self.layer.set_ccs_window(true);
            let echo = self.o.echo.clone().unwrap_or_else(|| hello.legacy_session_id.to_vec());
            if self.retries_left > 0 {
                self.retries_left -= 1;
                if self.first_hello.is_empty() {
                    self.first_hello = hello_bytes.to_vec();
                    self.transcript = Transcript::after_retry_of(hello_bytes).unwrap();
                } else {
                    self.transcript.add(hello_bytes).unwrap();
                }
                let request = server::write_hello_retry_request(
                    &echo,
                    self.o.suite,
                    self.o.retry_group,
                    self.o.retry_cookie.as_deref(),
                )
                .unwrap();
                self.transcript.add(&request).unwrap();
                self.layer.write_handshake(&request).unwrap();
                return;
            }
            self.transcript.add(hello_bytes).unwrap();
            let secret = [0x42u8; 32];
            let shares = hello.key_shares.unwrap();
            // (a client that sent no share is answered with a share anyway: the test is about its refusal)
            let (public, shared): (Vec<u8>, Vec<u8>) = if self.o.group == HYBRID {
                match shares.find(HYBRID) {
                    Some(entry) => {
                        let (key, peer) = entry.key_exchange.split_first_chunk().unwrap();
                        let (ciphertext, first) = mlkem768::encapsulate(key, &[0x43; 32]).unwrap();
                        let second = crypto::x25519::shared_secret(&secret, peer.try_into().unwrap()).unwrap();
                        let public = [&ciphertext[..], &crypto::x25519::public_key(&secret)].concat();
                        (public, [first, second].concat())
                    }
                    None => (vec![1; 1120], vec![1; 64]),
                }
            } else if self.o.group == SECP256R1 {
                let key = crypto::ecdh_p256::SecretKey::from_bytes(&secret).unwrap();
                let shared = match shares.find(SECP256R1) {
                    Some(entry) => key.shared_secret(entry.key_exchange).unwrap(),
                    None => [1; 32],
                };
                (key.public_key().to_vec(), shared.to_vec())
            } else {
                let shared = match shares.find(GROUP) {
                    Some(entry) => {
                        crypto::x25519::shared_secret(&secret, entry.key_exchange.try_into().unwrap()).unwrap()
                    }
                    None => [1; 32],
                };
                (crypto::x25519::public_key(&secret).to_vec(), shared.to_vec())
            };
            let share = self.o.share.clone().unwrap_or(public);
            let key_share =
                extension::write_key_share_server(&KeyShareEntry { group: self.o.group, key_exchange: &share })
                    .unwrap();
            let versions = self.o.version.to_be_bytes();
            let psk = 0u16.to_be_bytes();
            let mut list = vec![Extension { kind: types::SUPPORTED_VERSIONS, data: &versions }];
            if !self.o.no_share {
                list.push(Extension { kind: types::KEY_SHARE, data: &key_share });
            }
            if self.o.psk {
                list.push(Extension { kind: types::PRE_SHARED_KEY, data: &psk });
            }
            let mut random = [0x33; 32];
            if let Some(end) = self.o.older {
                // (`renegotiation_info`, which TLS 1.3 does not have)
                list = vec![Extension { kind: 0xff01, data: &[0] }];
                random[24..].copy_from_slice(&end);
            }
            let mut body = crate::reader::Writer::new();
            body.u16(0x0303);
            body.bytes(&random);
            body.vec(1, 0, |w| {
                w.bytes(&echo);
                Ok(())
            })
            .unwrap();
            body.u16(self.o.suite);
            body.u8(0);
            extension::write_extensions(&mut body, &list).unwrap();
            let server_hello = handshake::write_message(ht::SERVER_HELLO, &body.finish()).unwrap();
            self.transcript.add(&server_hello).unwrap();
            self.log.push(server_hello.clone());
            let handshake = EarlySecret::without_psk().into_handshake(&shared);
            let hash = self.transcript.hash();
            let (client_hs, server_hs) = (handshake.client_traffic(&hash), handshake.server_traffic(&hash));
            self.layer.write_handshake(&server_hello).unwrap();
            self.layer.write_compatibility_ccs().unwrap();
            if let Some(suite) = crate::schedule::Suite::from_code(self.o.suite) {
                self.layer.set_suite(suite);
            }
            self.layer.set_write_keys(&server_hs);
            self.layer.set_read_keys(&client_hs).unwrap();
            let mut finished_hash = None;
            for (sent, msg) in self.o.order.clone().into_iter().enumerate() {
                match self.o.stop_with {
                    Some((after, Stop::Alert(alert))) if after == sent => {
                        return self.layer.write_alert(Alert::fatal(alert)).unwrap();
                    }
                    Some((after, Stop::Data)) if after == sent => return self.layer.write_data(b"too early").unwrap(),
                    _ => {}
                }
                let message = match msg {
                    Msg::Ee => {
                        let alpn = self.o.alpn.as_ref().map(|n| extension::write_alpn_selected(n).unwrap());
                        let mut list: Vec<Extension<'_>> =
                            alpn.iter().map(|d| Extension { kind: types::ALPN, data: d }).collect();
                        if let Some((kind, data)) = &self.o.ee_extra {
                            list.push(Extension { kind: *kind, data });
                        }
                        server::write_encrypted_extensions(&list).unwrap()
                    }
                    Msg::Request => {
                        let algorithms = [0, 2, 4, 3];
                        // (an extension that the client does not know is passed over)
                        let mut list = vec![Extension { kind: 0xfafa, data: &[1] }];
                        if self.o.request_algorithms {
                            list.push(Extension { kind: types::SIGNATURE_ALGORITHMS, data: &algorithms });
                        }
                        if let Some((kind, data)) = &self.o.request_extra {
                            list.push(Extension { kind: *kind, data });
                        }
                        let mut w = crate::reader::Writer::new();
                        w.vec(1, 0, |w| {
                            w.bytes(&self.o.request_context);
                            Ok(())
                        })
                        .unwrap();
                        extension::write_extensions(&mut w, &list).unwrap();
                        handshake::write_message(ht::CERTIFICATE_REQUEST, &w.finish()).unwrap()
                    }
                    Msg::Cert => {
                        let chain = server_harness::chain();
                        let extra: Vec<Extension<'_>> =
                            self.o.cert_extension.iter().map(|&kind| Extension { kind, data: &[0] }).collect();
                        let entries: Vec<CertificateEntryOut<'_>> = chain
                            .iter()
                            .map(|c| CertificateEntryOut {
                                cert_data: c,
                                extensions: &extra,
                            })
                            .collect();
                        if self.o.empty_chain {
                            let mut w = crate::reader::Writer::new();
                            w.u8(0);
                            w.vec(3, 0, |_| Ok(())).unwrap();
                            handshake::write_message(ht::CERTIFICATE, &w.finish()).unwrap()
                        } else {
                            server::write_certificate(&self.o.context, &entries).unwrap()
                        }
                    }
                    Msg::Cv => {
                        let signed = server::certificate_verify_input(true, &self.transcript.hash());
                        let signer = if self.o.bad_signature {
                            crypto::p256::SigningKey::from_bytes(&[9u8; 32]).unwrap()
                        } else {
                            key()
                        };
                        server::write_certificate_verify(self.o.scheme, &signer.sign(&signed).to_der()).unwrap()
                    }
                    Msg::Update => handshake::write_message(ht::KEY_UPDATE, &[0]).unwrap(),
                    Msg::Ticket => handshake::write_message(ht::NEW_SESSION_TICKET, &TICKET).unwrap(),
                    Msg::Fin => {
                        let mut data = server_hs.finished_key().verify_data(&self.transcript.hash());
                        if self.o.bad_finished {
                            data[0] ^= 1;
                        }
                        let data = if self.o.short_finished { &data[..31] } else { &data[..] };
                        handshake::write_message(ht::FINISHED, data).unwrap()
                    }
                };
                self.transcript.add(&message).unwrap();
                self.log.push(message.clone());
                if msg == Msg::Fin {
                    finished_hash = Some(self.transcript.hash());
                }
                self.layer.write_handshake(&message).unwrap();
            }
            let hash = finished_hash.unwrap_or_else(|| self.transcript.hash());
            let main = handshake.into_main();
            let (application_client, application_server) = (main.client_traffic(&hash), main.server_traffic(&hash));
            self.layer.set_write_keys(&application_server);
            self.write_secret = Some(application_server);
            self.application_server = None;
            self.application_client = Some(application_client);
            self.client_hs = Some(client_hs);
            self.phase = Phase::WaitFinished;
        }

        fn send_message(&mut self, message_type: u8, body: &[u8]) {
            let message = handshake::write_message(message_type, body).unwrap();
            self.layer.write_handshake(&message).unwrap();
        }

        fn send_data(&mut self, data: &[u8]) {
            self.layer.write_data(data).unwrap();
        }

        /// A `KeyUpdate` from the server with this value, and then the new write keys.
        fn send_update(&mut self, request: u8) {
            self.send_message(ht::KEY_UPDATE, &[request]);
            let next = self.write_secret.as_ref().unwrap().next();
            self.layer.set_write_keys(&next);
            self.write_secret = Some(next);
        }

        fn take(&mut self) -> Vec<u8> {
            self.layer.take_output()
        }
    }

    /// Runs the hello and the flight between a client and a fake server, in pieces of `chunk`. Returns the client's
    /// result: Ok if it took everything the server wrote.
    fn handshake_with(client: &mut ClientConnection, fake: &mut Fake, chunk: usize) -> Result<(), Failed> {
        for _ in 0..8 {
            let out = client.output();
            if out.is_empty() {
                return Ok(());
            }
            let answer = fake.on_bytes(&out);
            feed(client, &answer, chunk)?;
        }
        Ok(())
    }

    /// A client that has finished its handshake with a fake server, and the server.
    fn connected() -> (ClientConnection, Fake) {
        let mut c = client();
        let mut f = Fake::new(Opts::honest());
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert_eq!(f.client_finished, Some(true));
        (c, f)
    }

    /// Runs a handshake with this server and returns the client's failure.
    fn refusal(o: Opts) -> Failed {
        let mut c = client();
        let mut f = Fake::new(o);
        let result = handshake_with(&mut c, &mut f, 1 << 20);
        let failed = result.expect_err("the client must refuse");
        assert_eq!(failed, self::failed(&c));
        // The alert went out, and the connection takes nothing more.
        f.on_bytes(&c.output());
        assert_eq!(f.alerts, [failed.alert], "{failed:?}");
        assert_eq!(c.receive(b"more"), Err(failed));
        failed
    }

    fn alert_of(o: Opts) -> A {
        refusal(o).alert.description
    }

    // ---------------------------------------------------------------------------
    // The hello

    #[test]
    fn the_first_hello_has_the_extensions_and_nothing_else() {
        let mut c = client();
        // Nothing can be written before the handshake is done.
        assert_eq!(c.write(b"x"), Ok(0));
        let out = c.output();
        let hello = ClientHello::parse_message(&out[5..]).expect("the strict reader takes it");
        assert_eq!((out[0], out[1..3].to_vec()), (22, vec![3, 3]));
        assert_eq!(hello.cipher_suites.iter().collect::<Vec<_>>(), [0x1303, 0x1301]);
        assert_eq!(hello.supported_versions.unwrap().iter().collect::<Vec<_>>(), [0x0304]);
        assert_eq!(hello.supported_groups.unwrap().iter().collect::<Vec<_>>(), [HYBRID, GROUP, SECP256R1]);
        assert_eq!(hello.signature_algorithms.unwrap().iter().collect::<Vec<_>>(), [ECDSA_SECP256R1_SHA256]);
        assert_eq!(hello.server_name, Some("example.test"));
        let alpn = hello.alpn.unwrap();
        assert_eq!(alpn.iter().collect::<Vec<_>>(), [&b"h2"[..], &b"http/1.1"[..]]);
        let shares: Vec<(u16, usize)> =
            hello.key_shares.unwrap().iter().map(|e| (e.group, e.key_exchange.len())).collect();
        assert_eq!(shares, [(HYBRID, 1216), (GROUP, 32), (SECP256R1, 65)]);
        // The hybrid has the ML-KEM key first (of the fifth draw of `Scripted::new(90)`), then the X25519 value of the
        // share beside it (RFC 10024 section 4.1, RFC 9954 section 3.2).
        let shares = hello.key_shares.unwrap();
        let hybrid = shares.find(HYBRID).unwrap().key_exchange;
        let seed: [u8; 64] = std::array::from_fn(|i| 95u8.wrapping_add(i as u8));
        assert_eq!(hybrid[..1184], mlkem768::key_pair(&seed).1);
        assert_eq!(hybrid[1184..], *shares.find(GROUP).unwrap().key_exchange);
        assert_eq!(hello.legacy_session_id.len(), 32);
        assert_eq!(hello.cookie, None);
        assert!(!hello.pre_shared_key);
        // The record is the whole output.
        assert_eq!(out.len(), 5 + u16::from_be_bytes([out[3], out[4]]) as usize);
    }

    #[test]
    fn an_address_is_not_sent_as_a_server_name_and_a_name_is_checked() {
        let config = ClientConfig::new(ServerName::parse("192.0.2.7").unwrap(), pinned());
        assert_eq!(config.server_name, ServerName::Ip("192.0.2.7".parse().unwrap()));
        let out = client_with(config).output();
        let hello = ClientHello::parse_message(&out[5..]).unwrap();
        assert_eq!(hello.server_name, None);
        assert_eq!(ServerName::parse("::1").unwrap(), ServerName::Ip("::1".parse().unwrap()));
        assert_eq!(ServerName::parse("a.b-c_d.example").unwrap(), ServerName::Dns("a.b-c_d.example".into()));
        for bad in ["", "a b", "exa\0mple.test", "a..b", ".a", "a.", "münchen.test"] {
            assert_eq!(ServerName::parse(bad), Err(NameError), "{bad:?}");
        }
    }

    #[test]
    fn a_failing_random_source_or_a_bad_protocol_name_starts_no_connection() {
        for fail_on in 1..=5 {
            let mut random = Scripted::new(1);
            random.fail_on = Some(fail_on);
            let config = Arc::new(harness::config(pinned()));
            assert_eq!(ClientConnection::new(config, Box::new(random)).unwrap_err(), StartError::NoRandom, "{fail_on}");
        }
        let mut config = harness::config(pinned());
        config.alpn = vec![Vec::new()];
        let error = ClientConnection::new(Arc::new(config), Box::new(Scripted::new(1))).unwrap_err();
        assert!(matches!(error, StartError::BadConfig(_)), "{error:?}");
    }

    #[test]
    fn the_hello_that_asks_for_a_retry_has_no_share() {
        let mut config = harness::config(pinned());
        config.ask_for_retry = true;
        let out = client_with(config).output();
        let hello = ClientHello::parse_message(&out[5..]).unwrap();
        assert!(hello.key_shares.unwrap().is_empty());
        assert_eq!(hello.supported_groups.unwrap().iter().collect::<Vec<_>>(), [HYBRID, GROUP, SECP256R1]);
    }

    // ---------------------------------------------------------------------------
    // Against the server of this crate

    fn server_config() -> Arc<ServerConfig> {
        Arc::new(ServerConfig {
            chain: server_harness::chain(),
            alpn: vec![b"h2".to_vec()],
            signer: Box::new(EcdsaP256(key())),
            limits: Limits::default(),
        })
    }

    /// Carries bytes between the two until neither has more to say.
    fn pump(client: &mut ClientConnection, server: &mut ServerConnection, chunk: usize) {
        for _ in 0..16 {
            let out = client.output();
            let back = server.output();
            if out.is_empty() && back.is_empty() {
                return;
            }
            for piece in out.chunks(chunk) {
                let mut at = 0;
                while at < piece.len() {
                    at += server.receive(&piece[at..]).expect("the server takes it");
                }
            }
            feed(client, &back, chunk).expect("the client takes it");
        }
    }

    #[test]
    fn a_client_and_a_server_connection_finish_the_handshake_in_any_piece_size_and_send_data_both_ways() {
        for chunk in CHUNKS {
            let mut c = client();
            let mut s = ServerConnection::new(server_config(), Box::new(Scripted::new(40)));
            pump(&mut c, &mut s, chunk);
            assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) }, "chunk {chunk}");
            assert!(matches!(s.status(), ServerStatus::Connected { .. }));
            let up: Vec<u8> = (0..20_000u32).map(|i| i as u8).collect();
            let down: Vec<u8> = (0..30_000u32).map(|i| (i * 7) as u8).collect();
            let (mut sent_up, mut sent_down, mut got_up, mut got_down) = (0, 0, Vec::new(), Vec::new());
            while got_up.len() < up.len() || got_down.len() < down.len() {
                sent_up += c.write(&up[sent_up..]).unwrap();
                sent_down += s.write(&down[sent_down..]).unwrap();
                pump(&mut c, &mut s, chunk);
                got_up.extend(s.read(1 << 20));
                got_down.extend(c.read(1 << 20));
            }
            assert_eq!((got_up, got_down), (up, down), "chunk {chunk}");
        }
    }

    #[test]
    fn our_client_and_our_server_talk_in_each_of_the_two_suites() {
        for suite in [0x1303, 0x1301] {
            let mut c = harness::offering_only(harness::config(pinned()), Box::new(Scripted::new(77)), suite);
            let mut s = ServerConnection::new(server_config(), Box::new(Scripted::new(40)));
            pump(&mut c, &mut s, 7);
            assert!(matches!(c.status(), Status::Connected { .. }), "{suite:#x}: {:?}", c.status());
            let data = vec![5u8; 40_000];
            assert_eq!(c.write(&data), Ok(data.len()));
            assert_eq!(s.write(&data), Ok(data.len()));
            pump(&mut c, &mut s, 1 << 20);
            assert_eq!((s.read(1 << 20), c.read(1 << 20)), (data.clone(), data), "{suite:#x}");
        }
    }

    #[test]
    fn data_read_in_pieces_while_more_comes_is_given_in_order_on_both_ends() {
        let mut c = client();
        let mut s = ServerConnection::new(server_config(), Box::new(Scripted::new(40)));
        pump(&mut c, &mut s, 1 << 20);
        let (mut sent, mut got_up, mut got_down) = (Vec::new(), Vec::new(), Vec::new());
        // Most rounds take less than they bring, every fiftieth takes all, and the queue wraps its buffer many times.
        for round in 0..200u32 {
            let data: Vec<u8> = (0..1000 + round % 7).map(|i| (round * 31 + i) as u8).collect();
            assert_eq!(c.write(&data), Ok(data.len()));
            assert_eq!(s.write(&data), Ok(data.len()));
            sent.extend(data);
            pump(&mut c, &mut s, 1 << 20);
            let max = if round % 50 == 49 { 1 << 20 } else { 900 };
            got_up.extend(s.read(max));
            got_down.extend(c.read(max));
        }
        assert_eq!((&got_up, &got_down), (&sent, &sent));
    }

    #[test]
    fn reading_into_a_slice_and_taking_a_vec_share_one_queue_on_each_end() {
        let mut c = client();
        let mut s = ServerConnection::new(server_config(), Box::new(Scripted::new(40)));
        pump(&mut c, &mut s, 7);
        assert_eq!(c.write(b"request"), Ok(7));
        assert_eq!(s.write(b"response"), Ok(8));
        pump(&mut c, &mut s, 7);
        assert_eq!(c.read_into(&mut []), 0);
        assert_eq!(s.read_into(&mut []), 0);
        let mut buf = [b'.'; 8];
        assert_eq!(s.read_into(&mut buf[..3]), 3);
        assert_eq!(s.read(99), b"uest");
        assert_eq!(c.read(3), b"res");
        assert_eq!(c.read_into(&mut buf[1..]), 5);
        assert_eq!(c.read_into(&mut buf), 0);
        assert_eq!(s.read_into(&mut buf), 0);
        assert_eq!(&buf, b"rponse..");
    }

    #[test]
    fn reading_into_a_slice_takes_both_sides_of_a_wrapped_queue() {
        let mut queue = std::collections::VecDeque::with_capacity(16);
        let len = queue.capacity();
        queue.extend(vec![1u8; len]);
        queue.drain(..len - 2);
        queue.extend([2, 3, 4, 5]);
        let mut buf = [0; 5];
        assert_eq!(crate::connection::copy_queued(&mut queue, &mut buf), 5);
        assert_eq!(buf, [1, 1, 2, 3, 4]);
        assert_eq!(queue.pop_front(), Some(5));
        assert!(queue.is_empty());
    }

    #[test]
    fn a_hello_without_a_share_gets_a_retry_request_from_the_server_and_the_second_hello_finishes() {
        let mut config = harness::config(pinned());
        config.ask_for_retry = true;
        let mut c = client_with(config);
        let mut s = ServerConnection::new(server_config(), Box::new(Scripted::new(40)));
        pump(&mut c, &mut s, 1 << 20);
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert!(matches!(s.status(), ServerStatus::Connected { .. }));
        c.write(b"after the retry").unwrap();
        pump(&mut c, &mut s, 7);
        assert_eq!(s.read(100), b"after the retry");
    }

    #[test]
    fn the_key_updates_of_the_server_connection_and_our_own_go_through() {
        let mut config = harness::config(pinned());
        config.limits.rekey_after = 2;
        let mut c = client_with(config);
        let mut limits = Limits::default();
        limits.rekey_after = 2;
        let config = Arc::new(ServerConfig { limits, ..Arc::try_unwrap(server_config()).ok().unwrap() });
        let mut s = ServerConnection::new(config, Box::new(Scripted::new(40)));
        pump(&mut c, &mut s, 1 << 20);
        for round in 0..7u8 {
            c.write(&[round; 10]).unwrap();
            s.write(&[round; 20]).unwrap();
            pump(&mut c, &mut s, 1 << 20);
            assert_eq!(s.read(100), vec![round; 10], "round {round}");
            assert_eq!(c.read(100), vec![round; 20], "round {round}");
        }
        assert!(matches!(c.status(), Status::Connected { .. }), "{:?}", c.status());
    }

    #[test]
    fn a_close_notify_ends_both_sides_cleanly_and_a_cut_is_a_truncation() {
        let mut c = client();
        let mut s = ServerConnection::new(server_config(), Box::new(Scripted::new(40)));
        pump(&mut c, &mut s, 1 << 20);
        c.write(b"bye").unwrap();
        pump(&mut c, &mut s, 1 << 20);
        assert_eq!(c.end_of_input(), Err(crate::connection::Truncated));
        s.close();
        pump(&mut c, &mut s, 1 << 20);
        assert_eq!(c.status(), Status::Closing);
        assert_eq!(c.end_of_input(), Ok(()));
        // Our side is still open (a half close) until we close it.
        assert_eq!(c.write(b"more"), Ok(4));
        c.close();
        assert_eq!(c.write(b"more"), Ok(0));
        // The same, cut before the close_notify.
        let (mut c, mut f) = connected();
        f.send_data(b"x");
        let wire = f.take();
        feed(&mut c, &wire[..wire.len() - 3], 1 << 20).unwrap();
        assert_eq!(c.read(10), Vec::<u8>::new());
        assert_eq!(c.end_of_input(), Err(crate::connection::Truncated));
    }

    // ---------------------------------------------------------------------------
    // What the verifier is given, and what its answer does

    #[derive(Default)]
    struct Seen {
        chain: Vec<Vec<u8>>,
        name: Option<ServerName>,
        scheme: u16,
        signature: Vec<u8>,
        signed: Vec<u8>,
    }

    struct Recording {
        seen: Arc<Mutex<Seen>>,
        answer: Result<(), CertError>,
    }

    impl CertVerifier for Recording {
        fn schemes(&self) -> &[u16] {
            &[0x0403, 0x0804]
        }

        fn verify(&self, p: &Presented<'_>) -> Result<(), CertError> {
            let mut seen = self.seen.lock().unwrap();
            seen.chain = p.chain.iter().map(|c| c.to_vec()).collect();
            seen.name = Some(p.name.clone());
            seen.scheme = p.scheme;
            seen.signature = p.signature.to_vec();
            seen.signed = p.signed.to_vec();
            self.answer
        }
    }

    /// A verifier that names other schemes for the certificates than for the handshake.
    struct TwoLists;

    impl CertVerifier for TwoLists {
        fn schemes(&self) -> &[u16] {
            &[0x0403, 0x0804]
        }

        fn certificate_schemes(&self) -> &[u16] {
            &[0x0403, 0x0401]
        }

        fn verify(&self, _: &Presented<'_>) -> Result<(), CertError> {
            Err(CertError::Unknown)
        }
    }

    /// The body of each extension of this type in a hello.
    fn bodies(hello: &[u8], kind: u16) -> Vec<Vec<u8>> {
        let hello = ClientHello::parse_message(hello).unwrap();
        hello.extensions.unwrap().iter().filter(|e| e.kind == kind).map(|e| e.data.to_vec()).collect()
    }

    #[test]
    fn the_schemes_for_certificates_go_into_an_extension_of_their_own_in_both_hellos() {
        let mut config = harness::config(Box::new(TwoLists));
        config.ask_for_retry = true;
        let mut c = client_with(config);
        let first = c.output();
        let mut o = Opts::honest();
        o.retries = 1;
        let answer = Fake::new(o).on_bytes(&first);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let second = c.output();
        for hello in [&first[5..], &second[5..]] {
            assert_eq!(bodies(hello, types::SIGNATURE_ALGORITHMS), [[0, 4, 4, 3, 8, 4]]);
            assert_eq!(bodies(hello, types::SIGNATURE_ALGORITHMS_CERT), [[0, 4, 4, 3, 4, 1]]);
        }
        // A verifier that names none sends none: an empty list is not allowed.
        let out = client().output();
        assert!(bodies(&out[5..], types::SIGNATURE_ALGORITHMS_CERT).is_empty());
    }

    fn recording(answer: Result<(), CertError>) -> (ClientConfig, Arc<Mutex<Seen>>) {
        let seen = Arc::new(Mutex::new(Seen::default()));
        (harness::config(Box::new(Recording { seen: Arc::clone(&seen), answer })), seen)
    }

    #[test]
    fn the_verifier_is_given_the_chain_the_name_the_scheme_the_signature_and_the_bytes_that_were_signed() {
        let (config, seen) = recording(Ok(()));
        let mut c = client_with(config);
        let mut f = Fake::new(Opts::honest());
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        let seen = seen.lock().unwrap();
        assert_eq!(seen.chain, server_harness::chain());
        assert_eq!(seen.name, Some(ServerName::Dns("example.test".into())));
        assert_eq!(seen.scheme, 0x0403);
        // The signature is over 64 spaces, the context, a zero, and the hash of the hello, the ServerHello,
        // EncryptedExtensions and Certificate: made here with the hash function and no `Transcript`.
        let mut messages = harness::first_hello(&c);
        for m in &f.log[..3] {
            messages.extend_from_slice(m);
        }
        let mut expected = vec![0x20; 64];
        expected.extend_from_slice(b"TLS 1.3, server CertificateVerify\0");
        expected.extend_from_slice(&crypto::sha2::sha256(&messages));
        assert_eq!(seen.signed, expected);
        assert!(crypto::p256::Signature::from_der(&seen.signature).is_ok());
    }

    #[test]
    fn each_refusal_of_the_verifier_is_its_alert_and_a_yes_is_needed_to_go_on() {
        let table = [
            (CertError::Bad, A::BadCertificate),
            (CertError::NotForName, A::BadCertificate),
            (CertError::Unsupported, A::UnsupportedCertificate),
            (CertError::Expired, A::CertificateExpired),
            (CertError::UnknownIssuer, A::UnknownCa),
            (CertError::BadSignature, A::DecryptError),
            (CertError::Unknown, A::CertificateUnknown),
        ];
        for (error, alert) in table {
            let (config, _) = recording(Err(error));
            let mut c = client_with(config);
            let mut f = Fake::new(Opts::honest());
            let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
            assert_eq!((failed.alert.description, failed.from_peer), (alert, false), "{error:?}");
            assert_eq!(c.write(b"x"), Err(failed));
            // The alert was sent, and no `Finished` was.
            assert!(f.client_finished.is_none());
        }
    }

    #[test]
    fn the_pinned_verifier_refuses_another_certificate_and_a_wrong_signature() {
        let other = Pinned { leaf: vec![0x30, 0, 0], key: key().verifying_key() };
        let mut c = client_with(harness::config(Box::new(other)));
        let mut f = Fake::new(Opts::honest());
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::UnknownCa);
        let mut o = Opts::honest();
        o.bad_signature = true;
        assert_eq!(refusal(o).alert.description, A::DecryptError);
    }

    // ---------------------------------------------------------------------------
    // Faults of the server's messages

    #[test]
    fn a_finished_with_a_wrong_value_is_decrypt_error_and_a_short_one_is_decode_error() {
        let mut o = Opts::honest();
        o.bad_finished = true;
        assert_eq!(alert_of(o), A::DecryptError);
        let mut o = Opts::honest();
        o.short_finished = true;
        assert_eq!(alert_of(o), A::DecodeError);
    }

    #[test]
    fn messages_in_the_wrong_order_or_missing_are_unexpected_message() {
        use Msg::*;
        for order in [
            vec![Cert, Ee, Cv, Fin],
            vec![Ee, Cv, Cert, Fin],
            vec![Ee, Cert, Fin],
            vec![Fin],
            vec![Ee, Ee, Cert, Cv, Fin],
            vec![Ee, Cert, Cv, Cv, Fin],
            vec![Ee, Cert, Cert, Cv, Fin],
            vec![Ee, Update, Cert, Cv, Fin],
            vec![Ee, Ticket, Cert, Cv, Fin],
            vec![Update, Ee, Cert, Cv, Fin],
        ] {
            let mut o = Opts::honest();
            o.order = order.clone();
            assert_eq!(alert_of(o), A::UnexpectedMessage, "{order:?}");
        }
    }

    #[test]
    fn a_flight_that_stops_leaves_the_client_waiting_and_a_cut_is_a_truncation() {
        let mut c = client();
        let mut f = Fake::new(Opts::honest());
        let answer = f.on_bytes(&c.output());
        feed(&mut c, &answer[..answer.len() - 5], 1 << 20).unwrap();
        assert_eq!(c.status(), Status::Handshaking);
        assert_eq!(c.end_of_input(), Err(crate::connection::Truncated));
        assert!(c.output().len() > 0 || c.write(b"x") == Ok(0));
    }

    #[test]
    fn a_server_hello_with_a_bad_field_is_refused_with_the_alert_of_that_field() {
        let cases: [(&str, Box<dyn Fn(&mut Opts)>, A); 9] = [
            ("a suite that was not offered", Box::new(|o| o.suite = 0x1302), A::IllegalParameter),
            ("a group that was not sent", Box::new(|o| o.group = 0x0018), A::IllegalParameter),
            ("a short share", Box::new(|o| o.share = Some(vec![5; 31])), A::IllegalParameter),
            ("an all-zero share", Box::new(|o| o.share = Some(vec![0; 32])), A::IllegalParameter),
            ("another session id", Box::new(|o| o.echo = Some(vec![1; 32])), A::IllegalParameter),
            ("no session id", Box::new(|o| o.echo = Some(Vec::new())), A::IllegalParameter),
            ("TLS 1.2 selected", Box::new(|o| o.version = 0x0303), A::IllegalParameter),
            ("no share", Box::new(|o| o.no_share = true), A::MissingExtension),
            ("a pre_shared_key", Box::new(|o| o.psk = true), A::UnsupportedExtension),
        ];
        for (what, change, alert) in cases {
            let mut o = Opts::honest();
            change(&mut o);
            assert_eq!(alert_of(o), alert, "{what}");
        }
        // A retry request with such a suite is refused by itself: no second hello answers it.
        let mut o = Opts::honest();
        (o.suite, o.retries, o.retry_group, o.retry_cookie) = (0x1302, 1, None, Some(vec![7]));
        let (mut c, mut f) = (client(), Fake::new(o));
        let request = f.on_bytes(&c.output());
        assert!(feed(&mut c, &request, 1 << 20).is_err(), "the retry request was taken");
    }

    #[test]
    fn a_server_hello_of_an_older_version_is_protocol_version_and_illegal_parameter_if_the_server_speaks_tls_1_3() {
        for (end, alert) in [
            ([0x33; 8], A::ProtocolVersion),
            (*b"DOWNGRD\x01", A::IllegalParameter),
            (*b"DOWNGRD\x00", A::IllegalParameter),
        ] {
            let mut o = Opts::honest();
            o.older = Some(end);
            assert_eq!(alert_of(o), alert, "{end:?}");
        }
    }

    #[test]
    fn the_encrypted_extensions_that_were_not_asked_for_are_refused() {
        let mut o = Opts::honest();
        o.ee_extra = Some((types::EARLY_DATA, vec![]));
        assert_eq!(alert_of(o), A::UnsupportedExtension);
        // (the answer to a server_name is empty: RFC 6066 section 3)
        let mut o = Opts::honest();
        o.ee_extra = Some((types::SERVER_NAME, vec![1]));
        assert_eq!(alert_of(o), A::DecodeError);
        let mut o = Opts::honest();
        o.alpn = Some(b"spdy/3".to_vec());
        assert_eq!(alert_of(o), A::IllegalParameter);
        // Allowed: the empty server_name answer, the server's own groups, and no protocol at all.
        for extra in [Some((types::SERVER_NAME, vec![])), Some((types::SUPPORTED_GROUPS, vec![0, 2, 0, 0x1d])), None] {
            let mut o = Opts::honest();
            o.ee_extra = extra;
            o.alpn = None;
            let mut c = client();
            let mut f = Fake::new(o);
            handshake_with(&mut c, &mut f, 1 << 20).unwrap();
            assert_eq!(c.status(), Status::Connected { alpn: None });
        }
        // An ALPN answer when none was offered.
        let mut config = harness::config(pinned());
        config.alpn.clear();
        let mut c = client_with(config);
        let mut f = Fake::new(Opts::honest());
        assert_eq!(handshake_with(&mut c, &mut f, 1 << 20).unwrap_err().alert.description, A::UnsupportedExtension);
    }

    #[test]
    fn an_extension_of_another_message_is_illegal_parameter_and_one_that_nobody_knows_is_not() {
        // Table 1 of RFC 9846 has none of these in the message that they come in here.
        let of_hellos = [types::PRE_SHARED_KEY, types::SUPPORTED_VERSIONS, types::COOKIE, types::PSK_KEY_EXCHANGE_MODES, types::KEY_SHARE];
        for kind in of_hellos.into_iter().chain([types::SIGNATURE_ALGORITHMS, types::SIGNATURE_ALGORITHMS_CERT]) {
            let mut o = Opts::honest();
            o.ee_extra = Some((kind, vec![3, 4]));
            assert_eq!(alert_of(o), A::IllegalParameter, "{kind} in EncryptedExtensions");
        }
        for kind in of_hellos.into_iter().chain([types::SUPPORTED_GROUPS, types::ALPN, types::EARLY_DATA]) {
            let mut o = asks_for_a_certificate();
            o.request_extra = Some((kind, vec![0, 2, 4, 3]));
            assert_eq!(alert_of(o), A::IllegalParameter, "{kind} in a CertificateRequest");
        }
        for kind in of_hellos.into_iter().chain([types::SERVER_NAME, types::SUPPORTED_GROUPS, types::ALPN]) {
            let mut o = Opts::honest();
            o.cert_extension = Some(kind);
            assert_eq!(alert_of(o), A::IllegalParameter, "{kind} in a Certificate");
        }
        // Nobody asked for one that is not known. (In a CertificateRequest it is passed over: the fake server always sends one.)
        let mut o = Opts::honest();
        o.ee_extra = Some((0xfafa, vec![]));
        assert_eq!(alert_of(o), A::UnsupportedExtension);
        // A request may name the server that it is for (RFC 9261) and say what certificates may be signed with.
        for kind in [types::SERVER_NAME, types::SIGNATURE_ALGORITHMS_CERT] {
            let mut o = asks_for_a_certificate();
            o.request_extra = Some((kind, vec![0, 2, 4, 3]));
            let mut c = client();
            handshake_with(&mut c, &mut Fake::new(o), 1 << 20).unwrap();
            assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        }
    }

    #[test]
    fn a_list_of_the_server_that_does_not_parse_is_decode_error_although_nothing_uses_it() {
        // No length, an empty list, half an entry, a length past the end, and a byte left over.
        for body in [&[][..], &[0, 0], &[0, 3, 0, 29, 0], &[0, 4, 0, 29], &[0, 2, 0, 29, 0]] {
            let mut o = Opts::honest();
            o.ee_extra = Some((types::SUPPORTED_GROUPS, body.to_vec()));
            assert_eq!(alert_of(o), A::DecodeError, "supported_groups {body:?}");
            for kind in [types::SIGNATURE_ALGORITHMS, types::SIGNATURE_ALGORITHMS_CERT] {
                let mut o = asks_for_a_certificate();
                o.request_algorithms = kind != types::SIGNATURE_ALGORITHMS;
                o.request_extra = Some((kind, body.to_vec()));
                assert_eq!(alert_of(o), A::DecodeError, "{kind} {body:?} in a CertificateRequest");
            }
        }
    }

    #[test]
    fn a_group_that_the_server_lists_twice_is_illegal_parameter() {
        let mut o = Opts::honest();
        o.ee_extra = Some((types::SUPPORTED_GROUPS, vec![0, 6, 0, 29, 0, 23, 0, 29]));
        assert_eq!(alert_of(o), A::IllegalParameter);
    }

    #[test]
    fn a_certificate_message_with_a_context_extensions_or_nothing_in_it_is_refused() {
        let mut o = Opts::honest();
        o.context = vec![1];
        assert_eq!(alert_of(o), A::IllegalParameter);
        let mut o = Opts::honest();
        o.cert_extension = Some(5);
        assert_eq!(alert_of(o), A::UnsupportedExtension);
        let mut o = Opts::honest();
        o.empty_chain = true;
        assert_eq!(alert_of(o), A::DecodeError);
    }

    #[test]
    fn a_signature_scheme_that_was_not_offered_is_refused_before_the_verifier_is_asked() {
        let seen = Arc::new(Mutex::new(Seen::default()));
        let config = harness::config(Box::new(Recording { seen: Arc::clone(&seen), answer: Ok(()) }));
        let mut o = Opts::honest();
        o.scheme = 0x0805;
        let mut c = client_with(config);
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::IllegalParameter);
        assert!(seen.lock().unwrap().chain.is_empty(), "the verifier was asked");
    }

    // ---------------------------------------------------------------------------
    // HelloRetryRequest

    fn asking() -> ClientConnection {
        let mut config = harness::config(pinned());
        config.ask_for_retry = true;
        client_with(config)
    }

    #[test]
    fn a_retry_request_gets_a_second_hello_that_differs_only_in_the_share_and_the_cookie() {
        let mut c = asking();
        let first = c.output();
        let mut o = Opts::honest();
        o.retries = 1;
        o.retry_cookie = Some(vec![0xc0, 0x0c, 0x1e]);
        let mut f = Fake::new(o);
        let answer = f.on_bytes(&first);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let second = c.output();
        let (one, two) =
            (ClientHello::parse_message(&first[5..]).unwrap(), ClientHello::parse_message(&second[5..]).unwrap());
        assert_eq!((one.random, one.legacy_session_id), (two.random, two.legacy_session_id));
        assert!(one.key_shares.unwrap().is_empty());
        let shares = two.key_shares.unwrap();
        assert_eq!(shares.iter().map(|e| (e.group, e.key_exchange.len())).collect::<Vec<_>>(), [(GROUP, 32)]);
        assert_eq!(two.supported_groups.unwrap().iter().collect::<Vec<_>>(), [HYBRID, GROUP, SECP256R1]);
        assert_eq!(two.cookie, Some(&[0xc0, 0x0c, 0x1e][..]));
        assert_eq!(one.server_name, two.server_name);
        // And the handshake goes on to the end, with the transcript of section 4.4.1.
        let answer = f.on_bytes(&second);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let wire = c.output();
        f.on_bytes(&wire);
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert_eq!(f.client_finished, Some(true));
    }

    #[test]
    fn a_second_retry_request_is_unexpected_message() {
        let mut c = asking();
        let mut o = Opts::honest();
        o.retries = 2;
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::UnexpectedMessage);
    }

    #[test]
    fn a_retry_request_that_changes_nothing_or_asks_for_a_group_we_cannot_use_is_illegal_parameter() {
        for (group, cookie, asked_for_retry, reason) in [
            (None, None, true, "asks for nothing"),
            (Some(0x0018), None, true, "not new and offered"),
            (Some(GROUP), None, false, "not new and offered"),
            (Some(GROUP), Some(vec![1]), false, "not new and offered"),
            (Some(SECP256R1), None, false, "not new and offered"),
            (Some(SECP256R1), Some(vec![1]), false, "not new and offered"),
            (Some(0x0018), None, false, "not new and offered"),
            (Some(HYBRID), None, false, "not new and offered"),
            (Some(HYBRID), Some(vec![1]), false, "not new and offered"),
        ] {
            let mut config = harness::config(pinned());
            config.ask_for_retry = asked_for_retry;
            let mut c = client_with(config);
            let mut o = Opts::honest();
            o.retries = 1;
            o.retry_group = group;
            o.retry_cookie = cookie;
            let mut f = Fake::new(o);
            let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
            assert_eq!(failed.alert.description, A::IllegalParameter, "{group:?} {asked_for_retry}");
            // (a request that asks for nothing would otherwise fail later, at the ServerHello, with the same alert)
            assert!(failed.reason.contains(reason), "{failed:?}");
        }
    }

    fn asks_for_a_certificate() -> Opts {
        let mut o = Opts::honest();
        o.order = vec![Msg::Ee, Msg::Request, Msg::Cert, Msg::Cv, Msg::Fin];
        o
    }

    #[test]
    fn a_server_that_asks_for_a_certificate_gets_an_empty_one_and_the_handshake_ends() {
        for chunk in CHUNKS {
            let mut c = client();
            let mut f = Fake::new(asks_for_a_certificate());
            handshake_with(&mut c, &mut f, chunk).unwrap();
            assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
            assert_eq!(f.client_messages, [ht::CERTIFICATE, ht::FINISHED]);
            assert_eq!(f.client_finished, Some(true));
            assert_eq!(c.write(b"ping"), Ok(4));
            f.on_bytes(&c.output());
            assert_eq!(f.data, b"ping");
            assert!(f.alerts.is_empty(), "{:?}", f.alerts);
        }
    }

    #[test]
    fn a_certificate_request_with_a_context_or_without_algorithms_is_refused() {
        let mut o = asks_for_a_certificate();
        o.request_context = vec![1];
        assert_eq!(alert_of(o), A::IllegalParameter);
        let mut o = asks_for_a_certificate();
        o.request_algorithms = false;
        assert_eq!(alert_of(o), A::MissingExtension);
    }

    #[test]
    fn a_certificate_request_is_taken_once_and_only_before_the_certificate() {
        for order in [
            vec![Msg::Ee, Msg::Request, Msg::Request, Msg::Cert, Msg::Cv, Msg::Fin],
            vec![Msg::Ee, Msg::Cert, Msg::Request, Msg::Cv, Msg::Fin],
            vec![Msg::Ee, Msg::Cert, Msg::Cv, Msg::Request, Msg::Fin],
        ] {
            let mut o = Opts::honest();
            o.order = order.clone();
            assert_eq!(alert_of(o), A::UnexpectedMessage, "{order:?}");
        }
    }

    /// A client and a fake server in AES-128-GCM, both with `left` records to go on the client's first key.
    fn near_the_limit(left: u64) -> (ClientConnection, Fake) {
        let mut o = Opts::honest();
        o.suite = 0x1301;
        let mut c = client();
        let mut f = Fake::new(o);
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        let sequence = crate::record::AES_GCM_RECORDS - left;
        harness::skip_to(&mut c, sequence);
        f.layer.skip_to(None, Some(sequence));
        (c, f)
    }

    #[test]
    fn an_aes_gcm_connection_changes_its_key_before_the_limit_and_goes_on() {
        let (mut c, mut f) = near_the_limit(2);
        for piece in [b"a", b"b", b"c", b"d"] {
            assert_eq!(c.write(piece), Ok(1));
            f.on_bytes(&c.output());
        }
        assert_eq!(f.data, b"abcd");
        // One update, in the last record that the first key had room for.
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
        assert!(f.alerts.is_empty(), "{:?}", f.alerts);
    }

    #[test]
    fn a_write_of_several_records_that_would_cross_the_limit_changes_the_key_first() {
        let (mut c, mut f) = near_the_limit(3);
        let data = vec![7u8; 3 * (1 << 14)];
        assert_eq!(c.write(&data), Ok(data.len()));
        f.on_bytes(&c.output());
        assert_eq!(f.data, data);
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
    }

    #[test]
    fn the_close_after_the_last_write_under_a_key_still_fits() {
        let (mut c, mut f) = near_the_limit(2);
        assert_eq!(c.write(b"a"), Ok(1));
        c.close();
        f.on_bytes(&c.output());
        assert_eq!(f.alerts.len(), 1, "{:?}", f.alerts);
        assert_eq!(f.client_messages, [ht::FINISHED]);
    }

    #[test]
    fn a_server_that_picks_aes_128_gcm_is_talked_to_in_it() {
        let mut o = Opts::honest();
        o.suite = 0x1301;
        let mut c = client();
        let mut f = Fake::new(o);
        handshake_with(&mut c, &mut f, 7).unwrap();
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert_eq!(f.client_finished, Some(true));
        assert_eq!(c.write(b"ping"), Ok(4));
        f.on_bytes(&c.output());
        assert!(f.alerts.is_empty(), "{:?}", f.alerts);
    }

    #[test]
    fn the_suite_of_the_server_hello_must_be_that_of_the_retry_request() {
        let mut o = Opts::honest();
        o.retries = 1;
        o.retry_group = None;
        o.retry_cookie = Some(vec![7, 7]);
        let mut c = client();
        let mut f = Fake::new(o);
        let request = f.on_bytes(&c.output());
        feed(&mut c, &request, 1 << 20).unwrap();
        f.o.suite = 0x1301;
        let answer = f.on_bytes(&c.output());
        let failed = feed(&mut c, &answer, 1 << 20).expect_err("the client must refuse");
        assert_eq!(failed.alert.description, A::IllegalParameter);
    }

    #[test]
    fn a_retry_request_with_only_a_cookie_keeps_the_share_and_answers_with_the_cookie() {
        let mut c = client();
        let first = c.output();
        let mut o = Opts::honest();
        o.retries = 1;
        o.retry_group = None;
        o.retry_cookie = Some(vec![7, 7]);
        let mut f = Fake::new(o);
        let answer = f.on_bytes(&first);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let second = c.output();
        let (hello_one, hello_two) =
            (ClientHello::parse_message(&first[5..]).unwrap(), ClientHello::parse_message(&second[5..]).unwrap());
        let (one, two) = (hello_one.key_shares.unwrap(), hello_two.key_shares.unwrap());
        for group in [HYBRID, GROUP, SECP256R1] {
            assert_eq!(one.find(group).unwrap().key_exchange, two.find(group).unwrap().key_exchange, "{group:#06x}");
        }
        assert_eq!(two.iter().count(), 3);
        assert_eq!(hello_two.cookie, Some(&[7, 7][..]));
    }

    // ---------------------------------------------------------------------------
    // X25519MLKEM768

    fn picks_the_hybrid() -> Opts {
        let mut o = Opts::honest();
        o.group = HYBRID;
        o
    }

    #[test]
    fn a_server_that_picks_the_hybrid_from_the_first_hello_finishes_the_handshake_with_no_retry() {
        for chunk in CHUNKS {
            let mut c = client();
            let mut f = Fake::new(picks_the_hybrid());
            handshake_with(&mut c, &mut f, chunk).unwrap();
            assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) }, "chunk {chunk}");
            assert_eq!(f.client_finished, Some(true), "chunk {chunk}");
            assert!(!harness::retried(&c));
            c.write(b"over the hybrid").unwrap();
            f.on_bytes(&c.output());
            assert_eq!(f.data, b"over the hybrid");
        }
    }

    #[test]
    fn after_a_retry_request_with_only_a_cookie_the_server_may_still_pick_the_hybrid() {
        let mut c = client();
        let mut o = picks_the_hybrid();
        o.retries = 1;
        o.retry_group = None;
        o.retry_cookie = Some(vec![7, 7]);
        let mut f = Fake::new(o);
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert_eq!(f.client_finished, Some(true));
        assert!(harness::retried(&c));
    }

    #[test]
    fn a_retry_request_for_the_hybrid_gets_a_second_hello_with_its_share_alone_and_finishes() {
        let mut c = asking();
        let first = c.output();
        let mut o = picks_the_hybrid();
        o.retries = 1;
        o.retry_group = Some(HYBRID);
        let mut f = Fake::new(o);
        let answer = f.on_bytes(&first);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let second = c.output();
        let shares = ClientHello::parse_message(&second[5..]).unwrap().key_shares.unwrap();
        assert_eq!(shares.iter().map(|e| (e.group, e.key_exchange.len())).collect::<Vec<_>>(), [(HYBRID, 1216)]);
        let answer = f.on_bytes(&second);
        feed(&mut c, &answer, 1 << 20).unwrap();
        f.on_bytes(&c.output());
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert_eq!(f.client_finished, Some(true));
        // After a request for the hybrid, the classical group is no longer one that was sent.
        let mut c = asking();
        let mut o = Opts::honest();
        o.retries = 1;
        o.retry_group = Some(HYBRID);
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::IllegalParameter);
        assert!(failed.reason.contains("group that was not sent"), "{failed:?}");
    }

    /// The share that the fake answers the hello of `client()` with.
    fn server_hybrid_share() -> Vec<u8> {
        let out = client().output();
        let hello = ClientHello::parse_message(&out[5..]).unwrap();
        let share = hello.key_shares.unwrap().find(HYBRID).unwrap().key_exchange;
        let (ciphertext, _) = mlkem768::encapsulate(share[..1184].try_into().unwrap(), &[0x43; 32]).unwrap();
        [&ciphertext[..], &crypto::x25519::public_key(&[0x42; 32])].concat()
    }

    #[test]
    fn a_hybrid_share_of_the_wrong_length_or_with_a_zero_x25519_half_is_illegal_parameter() {
        let good = server_hybrid_share();
        for n in [1, 32, 1088, 1119, 1121, 1216] {
            let mut share = good.clone();
            share.resize(n, 9);
            let mut o = picks_the_hybrid();
            o.share = Some(share);
            assert_eq!(alert_of(o), A::IllegalParameter, "{n} bytes");
        }
        let mut share = good;
        share[1088..].fill(0);
        let mut o = picks_the_hybrid();
        o.share = Some(share);
        let failed = refusal(o);
        assert_eq!(failed.alert.description, A::IllegalParameter);
        assert!(failed.reason.contains("all zeros"), "{failed:?}");
    }

    /// A changed or misplaced half gives the client other keys: the server's first protected record does not open.
    /// Nothing tells a changed ciphertext from a changed X25519 value.
    #[test]
    fn a_changed_hybrid_share_fails_at_the_first_protected_record() {
        let good = server_hybrid_share();
        let mut ciphertext = good.clone();
        ciphertext[500] ^= 1;
        let mut x25519 = good.clone();
        x25519[1100] ^= 1;
        let swapped = [&good[1088..], &good[..1088]].concat();
        for (what, share) in [("ciphertext", ciphertext), ("X25519", x25519), ("swapped", swapped)] {
            let mut o = picks_the_hybrid();
            o.share = Some(share);
            let mut c = client();
            let mut f = Fake::new(o);
            let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
            assert_eq!(failed.alert.description, A::BadRecordMac, "{what}");
            // The alert goes under the client's handshake keys, which this server does not have: after the
            // change_cipher_spec comes a protected record (outer type 23) and no alert in the clear.
            let out = c.output();
            assert_eq!((&out[..6], out[6]), (&[20, 3, 3, 0, 1, 1][..], 23), "{what}");
        }
    }

    // ---------------------------------------------------------------------------
    // P-256 key exchange

    /// The honest share of the fake server for secp256r1.
    fn server_p256_share() -> Vec<u8> {
        crypto::ecdh_p256::SecretKey::from_bytes(&[0x42; 32]).unwrap().public_key().to_vec()
    }

    fn picks_p256() -> Opts {
        let mut o = Opts::honest();
        o.group = SECP256R1;
        o
    }

    #[test]
    fn a_server_that_picks_secp256r1_from_the_first_hello_finishes_the_handshake_with_no_retry() {
        for chunk in CHUNKS {
            let mut c = client();
            let mut f = Fake::new(picks_p256());
            handshake_with(&mut c, &mut f, chunk).unwrap();
            assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) }, "chunk {chunk}");
            // The Finished of the client is computed from the x coordinate that the fake derived on its side.
            assert_eq!(f.client_finished, Some(true), "chunk {chunk}");
            assert!(!harness::retried(&c));
            assert!(f.first_hello.is_empty());
            c.write(b"over P-256").unwrap();
            f.on_bytes(&c.output());
            assert_eq!(f.data, b"over P-256");
        }
    }

    #[test]
    fn the_p256_share_of_the_hello_is_a_point_on_the_curve_and_its_key_is_the_one_the_secret_uses() {
        let mut c = client();
        let out = c.output();
        let hello = ClientHello::parse_message(&out[5..]).unwrap();
        let share = hello.key_shares.unwrap().find(SECP256R1).unwrap().key_exchange;
        // The fake server's key takes it (65 bytes, uncompressed, on the curve) and the two sides agree.
        let theirs = crypto::ecdh_p256::SecretKey::from_bytes(&[0x42; 32]).unwrap();
        assert_eq!(share.len(), 65);
        assert_eq!(share[0], 4);
        let shared = theirs.shared_secret(share).unwrap();
        // (the fourth draw of `Scripted::new(90)`: the byte i is 90 + 4 + i)
        let secret: [u8; 32] = std::array::from_fn(|i| 94u8.wrapping_add(i as u8));
        let mine = crypto::ecdh_p256::SecretKey::from_bytes(&secret).unwrap();
        assert_eq!(mine.public_key()[..], *share);
        assert_eq!(mine.shared_secret(&server_p256_share()).unwrap(), shared);
    }

    #[test]
    fn a_retry_request_for_secp256r1_gets_a_second_hello_with_one_p256_share_and_finishes() {
        let mut c = asking();
        let first = c.output();
        let mut o = picks_p256();
        o.retries = 1;
        o.retry_group = Some(SECP256R1);
        o.retry_cookie = Some(vec![9, 8, 7]);
        let mut f = Fake::new(o);
        let answer = f.on_bytes(&first);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let second = c.output();
        let two = ClientHello::parse_message(&second[5..]).unwrap();
        let shares = two.key_shares.unwrap();
        assert_eq!(shares.iter().map(|e| (e.group, e.key_exchange.len())).collect::<Vec<_>>(), [(SECP256R1, 65)]);
        assert_eq!(two.supported_groups.unwrap().iter().collect::<Vec<_>>(), [HYBRID, GROUP, SECP256R1]);
        assert_eq!(two.cookie, Some(&[9, 8, 7][..]));
        let answer = f.on_bytes(&second);
        feed(&mut c, &answer, 1 << 20).unwrap();
        f.on_bytes(&c.output());
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        assert_eq!(f.client_finished, Some(true));
        assert!(harness::retried(&c));
    }

    #[test]
    fn a_retry_request_for_x25519_after_a_hello_with_no_share_still_gets_one_x25519_share() {
        let mut c = asking();
        let first = c.output();
        let mut o = Opts::honest();
        o.retries = 1;
        let mut f = Fake::new(o);
        let answer = f.on_bytes(&first);
        feed(&mut c, &answer, 1 << 20).unwrap();
        let second = c.output();
        let shares = ClientHello::parse_message(&second[5..]).unwrap().key_shares.unwrap();
        assert_eq!(shares.iter().map(|e| (e.group, e.key_exchange.len())).collect::<Vec<_>>(), [(GROUP, 32)]);
    }

    #[test]
    fn a_server_share_for_secp256r1_that_is_not_a_point_of_the_curve_is_illegal_parameter() {
        let good = server_p256_share();
        let mut off_curve = good.clone();
        off_curve[64] ^= 1;
        let mut x_too_big = good.clone();
        x_too_big[1..33].copy_from_slice(&[0xff; 32]);
        let mut compressed = vec![2u8];
        compressed.extend_from_slice(&good[1..33]);
        let mut hybrid = good.clone();
        hybrid[0] = 6;
        let mut infinity = vec![4u8];
        infinity.extend_from_slice(&[0; 64]);
        for (what, share) in [
            ("a point off the curve", off_curve),
            ("a coordinate that is at least p", x_too_big),
            ("a compressed point", compressed),
            ("a hybrid prefix", hybrid),
            ("all zeros", infinity),
        ] {
            let mut o = picks_p256();
            o.share = Some(share);
            let failed = refusal(o);
            assert_eq!(failed.alert.description, A::IllegalParameter, "{what}");
            assert!(failed.reason.contains("not a point of the curve"), "{what}: {failed:?}");
        }
    }

    #[test]
    fn a_server_share_for_secp256r1_of_the_wrong_length_is_illegal_parameter() {
        let good = server_p256_share();
        for n in [1, 32, 33, 64, 66, 97] {
            let mut share = good.clone();
            share.resize(n, 0x04);
            let mut o = picks_p256();
            o.share = Some(share);
            let failed = refusal(o);
            assert_eq!(failed.alert.description, A::IllegalParameter, "{n} bytes");
        }
        // An X25519 share for the group secp256r1 is one of them: 32 bytes.
        let mut o = picks_p256();
        o.share = Some(crypto::x25519::public_key(&[0x42; 32]).to_vec());
        assert_eq!(alert_of(o), A::IllegalParameter);
        // And a P-256 point for X25519 is 65 bytes where 32 are due.
        let mut o = Opts::honest();
        o.share = Some(good);
        assert_eq!(alert_of(o), A::IllegalParameter);
    }

    #[test]
    fn a_server_that_picks_a_group_that_was_not_offered_is_illegal_parameter_in_hello_and_retry() {
        // secp384r1 is in neither list.
        let mut o = Opts::honest();
        o.group = 0x0018;
        o.share = Some(vec![4; 97]);
        assert_eq!(alert_of(o), A::IllegalParameter);
        // After a retry that asked for secp256r1, a ServerHello with X25519 is for a group that was not sent.
        let mut c = asking();
        let mut o = Opts::honest();
        o.retries = 1;
        o.retry_group = Some(SECP256R1);
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::IllegalParameter);
        assert!(failed.reason.contains("group that was not sent"), "{failed:?}");
        // And the other way round.
        let mut c = asking();
        let mut o = picks_p256();
        o.retries = 1;
        o.retry_group = Some(GROUP);
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::IllegalParameter);
        assert!(failed.reason.contains("group that was not sent"), "{failed:?}");
    }

    /// Gives the bytes that it was told to, in order, and then fails.
    struct Fixed(std::collections::VecDeque<[u8; 32]>);

    impl crate::connection::Random for Fixed {
        fn fill(&mut self, buf: &mut [u8]) -> Result<(), crate::connection::RandomError> {
            // (the ML-KEM seed takes two)
            for part in buf.chunks_mut(32) {
                part.copy_from_slice(&self.0.pop_front().ok_or(crate::connection::RandomError)?);
            }
            Ok(())
        }
    }

    #[test]
    fn a_p256_secret_of_zero_or_n_or_more_is_replaced_by_the_next_32_bytes() {
        let n = unhex("ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551");
        let n: [u8; 32] = n.try_into().unwrap();
        let mut above = n;
        above[31] = 0x52;
        let good = [0x11u8; 32];
        let random = Fixed([[1; 32], [2; 32], [3; 32], [0; 32], n, above, [0xff; 32], good, [4; 32], [5; 32]].into());
        let config = Arc::new(harness::config(pinned()));
        let mut c = ClientConnection::new(config, Box::new(random)).unwrap();
        let out = c.output();
        let hello = ClientHello::parse_message(&out[5..]).unwrap();
        let share = hello.key_shares.unwrap().find(SECP256R1).unwrap().key_exchange;
        assert_eq!(share, crypto::ecdh_p256::SecretKey::from_bytes(&good).unwrap().public_key());
        // n - 1 is the largest that is taken.
        let mut below = n;
        below[31] = 0x50;
        let random = Fixed([[1; 32], [2; 32], [3; 32], below, [4; 32], [5; 32]].into());
        let mut c = ClientConnection::new(Arc::new(harness::config(pinned())), Box::new(random)).unwrap();
        let out = c.output();
        let hello = ClientHello::parse_message(&out[5..]).unwrap();
        let share = hello.key_shares.unwrap().find(SECP256R1).unwrap().key_exchange;
        assert_eq!(share, crypto::ecdh_p256::SecretKey::from_bytes(&below).unwrap().public_key());
    }

    #[test]
    fn a_random_source_that_never_gives_a_p256_key_starts_no_connection() {
        // 64 candidates in a row that are not keys, and then a good one: the source counts as broken.
        let mut bytes = vec![[1; 32], [2; 32], [3; 32]];
        bytes.extend(std::iter::repeat([0u8; 32]).take(64));
        bytes.extend([[0x11; 32], [4; 32], [5; 32]]);
        let config = Arc::new(harness::config(pinned()));
        assert_eq!(ClientConnection::new(config, Box::new(Fixed(bytes.into()))).unwrap_err(), StartError::NoRandom);
        // 63 of them and a good one is still a key.
        let mut bytes = vec![[1; 32], [2; 32], [3; 32]];
        bytes.extend(std::iter::repeat([0u8; 32]).take(63));
        bytes.extend([[0x11; 32], [4; 32], [5; 32]]);
        let config = Arc::new(harness::config(pinned()));
        assert!(ClientConnection::new(config, Box::new(Fixed(bytes.into()))).is_ok());
    }

    #[test]
    fn a_failing_random_source_at_the_retry_ends_the_connection_with_internal_error() {
        // hello random, session id and the X25519 secret; the P-256 secret is not drawn when no share is sent,
        // and the retry needs one.
        // For the hybrid, the X25519 key and then the ML-KEM seed: each may be the one that fails.
        for (group, more) in [(GROUP, 0), (SECP256R1, 0), (HYBRID, 0), (HYBRID, 1), (HYBRID, 2)] {
            let mut config = harness::config(pinned());
            config.ask_for_retry = true;
            let random = Fixed([[1; 32], [2; 32], [3; 32], [4; 32], [5; 32]].into_iter().take(3 + more).collect());
            let mut c = ClientConnection::new(Arc::new(config), Box::new(random)).unwrap();
            let first = c.output();
            let mut o = Opts::honest();
            o.retries = 1;
            o.retry_group = Some(group);
            let mut f = Fake::new(o);
            let answer = f.on_bytes(&first);
            let failed = feed(&mut c, &answer, 1 << 20).unwrap_err();
            assert_eq!(failed.alert.description, A::InternalError, "{group:#06x}");
        }
    }

    // ---------------------------------------------------------------------------
    // Alerts and records

    #[test]
    fn an_alert_from_the_server_in_the_middle_of_the_handshake_ends_it_and_none_goes_back() {
        // In the clear, instead of the ServerHello.
        let mut c = client();
        c.output();
        let failed = feed(&mut c, &[21, 3, 3, 0, 2, 2, 40], 1 << 20).unwrap_err();
        assert_eq!((failed.alert.description, failed.from_peer), (A::HandshakeFailure, true));
        assert!(c.output().is_empty());
        // Protected, after the EncryptedExtensions; and a warning-level close_notify is not an end that is clean.
        let mut o = Opts::honest();
        o.stop_with = Some((1, Stop::Alert(A::InternalError)));
        let mut c = client();
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1).unwrap_err();
        assert_eq!((failed.alert.description, failed.from_peer), (A::InternalError, true));
        assert!(c.output().is_empty(), "an alert was answered with an alert");
        assert_eq!(c.write(b"x"), Err(failed));
    }

    /// A socket with a `Fake` at the other end: what is written to it is answered at once, and behind the answer the
    /// socket ends, or it stays open and says that the time for a read is over.
    struct Wire {
        fake: Fake,
        answer: std::collections::VecDeque<u8>,
        /// All that was written to it.
        written: Vec<u8>,
        stays_open: bool,
    }

    impl Wire {
        fn new(o: Opts) -> Wire {
            Wire { fake: Fake::new(o), answer: Default::default(), written: Vec::new(), stays_open: false }
        }
    }

    impl std::io::Read for Wire {
        fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
            if self.stays_open && self.answer.is_empty() {
                return Err(std::io::ErrorKind::TimedOut.into());
            }
            std::io::Read::read(&mut self.answer, buf)
        }
    }

    impl std::io::Write for Wire {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            // A stream that is dropped while a failed test unwinds still writes. A second panic would end the whole
            // run, so the peer takes no more then.
            #[cfg(panic = "unwind")]
            if std::thread::panicking() {
                return Ok(buf.len());
            }
            self.written.extend_from_slice(buf);
            self.answer.extend(self.fake.on_bytes(buf));
            Ok(buf.len())
        }

        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    impl Timeouts for &mut Wire {
        fn set_read_timeout(&self, _: Option<std::time::Duration>) -> std::io::Result<()> {
            Ok(())
        }
        fn set_write_timeout(&self, _: Option<std::time::Duration>) -> std::io::Result<()> {
            Ok(())
        }
    }

    fn connect_over(wire: &mut Wire) -> Result<TlsStream<&mut Wire>, ConnectError> {
        TlsStream::connect_with(wire, Arc::new(harness::config(pinned())), Box::new(Scripted::new(90)), None)
    }

    #[test]
    fn a_protected_close_notify_in_the_middle_of_the_handshake_does_not_finish_it() {
        for whole in [Opts::honest(), asks_for_a_certificate()] {
            // Behind the ServerHello, and behind each message after it that is not the Finished.
            for sent in 0..whole.order.len() {
                let mut o = whole.clone();
                o.stop_with = Some((sent, Stop::Alert(A::CloseNotify)));
                let behind = &whole.order[..sent];
                let mut c = client();
                handshake_with(&mut c, &mut Fake::new(o.clone()), 1 << 20).unwrap();
                // (the EncryptedExtensions name a protocol, which counts only once the Finished was checked)
                assert_eq!((c.status(), c.alpn()), (Status::Closing, None), "behind {behind:?}");
                let error = connect_over(&mut Wire::new(o)).unwrap_err();
                assert!(matches!(error, ConnectError::Tls(Error::Failed(_))), "behind {behind:?}: {error}");
            }
            // The same socket with the whole flight does give a stream.
            assert!(connect_over(&mut Wire::new(whole)).is_ok());
        }
    }

    #[test]
    fn a_connect_does_not_wait_behind_a_close_notify_that_came_before_the_finished() {
        for sent in 0..4 {
            let mut o = Opts::honest();
            o.stop_with = Some((sent, Stop::Alert(A::CloseNotify)));
            let mut wire = Wire::new(o);
            wire.stays_open = true;
            match connect_over(&mut wire) {
                Err(ConnectError::Tls(Error::Failed(failed))) => {
                    assert_eq!((failed.alert, failed.from_peer), (Alert::close_notify(), true), "after {sent} messages")
                }
                other => panic!("after {sent} messages: {other:?}"),
            }
        }
        // Without it there is more to wait for.
        let mut o = Opts::honest();
        o.order.truncate(3);
        let mut wire = Wire::new(o);
        wire.stays_open = true;
        let error = connect_over(&mut wire).unwrap_err();
        assert!(matches!(&error, ConnectError::Io(e) if e.kind() == std::io::ErrorKind::TimedOut), "{error}");
    }

    #[test]
    fn a_connect_cut_short_answers_a_close_notify_under_its_keys_and_says_nothing_without_one() {
        // The server closes behind its EncryptedExtensions, or it goes away there without a word.
        // The compatibility record, then one protected record that holds an alert of two bytes.
        let protected = &[20, 3, 3, 0, 1, 1, 23, 3, 3, 0, 19][..];
        for (stop_with, said) in [(Some((1, Stop::Alert(A::CloseNotify))), protected), (None, &[])] {
            let mut o = Opts::honest();
            o.order.truncate(2);
            o.stop_with = stop_with;
            let mut wire = Wire::new(o);
            connect_over(&mut wire).unwrap_err();
            let hello = 5 + usize::from(u16::from_be_bytes([wire.written[3], wire.written[4]]));
            let after = &wire.written[hello..];
            assert!(after.starts_with(said), "{stop_with:?}: {after:?}");
            assert_eq!(after.len(), if said.is_empty() { 0 } else { 6 + 5 + 19 }, "{stop_with:?}");
        }
    }

    #[test]
    fn application_data_before_the_handshake_is_done_is_unexpected_message() {
        let mut o = Opts::honest();
        o.stop_with = Some((1, Stop::Data));
        assert_eq!(alert_of(o), A::UnexpectedMessage);
    }

    #[test]
    fn an_alert_of_ours_after_the_server_hello_goes_under_the_handshake_keys() {
        let mut faults = [Opts::honest(), Opts::honest(), Opts::honest(), Opts::honest()];
        faults[0].bad_signature = true;
        faults[1].bad_finished = true;
        faults[2].short_finished = true;
        faults[3].stop_with = Some((1, Stop::Data));
        for (n, o) in faults.into_iter().enumerate() {
            let mut c = client();
            let mut f = Fake::new(o);
            let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
            f.on_bytes(&c.output());
            assert_eq!((f.alerts, f.plain_alerts, f.ccs_seen), (vec![failed.alert], 0, 1), "fault {n}");
        }
        // A close while the flight is still coming.
        let mut c = client();
        let mut f = Fake::new(Opts::honest());
        let flight = f.on_bytes(&c.output());
        feed(&mut c, &flight[..flight.len() - 1], 1 << 20).unwrap();
        c.close();
        f.on_bytes(&c.output());
        assert_eq!((f.alerts, f.plain_alerts), (vec![Alert::close_notify()], 0));
    }

    #[test]
    fn an_alert_of_ours_before_the_server_hello_goes_in_the_clear() {
        let mut c = client();
        let mut f = Fake::new(Opts::honest());
        f.on_bytes(&c.output());
        c.close();
        f.on_bytes(&c.output());
        assert_eq!((f.alerts, f.plain_alerts, f.ccs_seen), (vec![Alert::close_notify()], 1, 0));
    }

    // ---------------------------------------------------------------------------
    // Connected

    #[test]
    fn data_goes_both_ways_and_new_session_tickets_are_dropped() {
        let (mut c, mut f) = connected();
        f.send_message(ht::NEW_SESSION_TICKET, &TICKET);
        f.send_data(b"from the server");
        feed(&mut c, &f.take(), 1).unwrap();
        assert_eq!(c.read(100), b"from the server");
        c.write(b"from the client").unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.data, b"from the client");
    }

    #[test]
    fn a_key_update_of_the_server_moves_the_read_keys_and_a_request_is_answered_once() {
        let (mut c, mut f) = connected();
        f.send_update(0);
        f.send_data(b"one");
        f.send_update(1);
        f.send_update(1);
        f.send_data(b"two");
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        assert_eq!(c.read(100), b"onetwo");
        // one answer, under the old keys, then the client writes under new ones
        c.write(b"after").unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
        assert_eq!(f.data, b"after");
        // and the debt is paid: more data from the server asks for no second answer
        f.send_data(b"y");
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
        // an update that asks for nothing is not answered
        let (mut c, mut f) = connected();
        f.send_update(0);
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        assert!(c.output().is_empty());
    }

    #[test]
    fn a_key_update_with_another_value_or_size_or_too_many_in_a_row_is_refused() {
        for (body, alert) in [(vec![2u8], A::IllegalParameter), (vec![], A::DecodeError), (vec![0, 0], A::DecodeError)]
        {
            let (mut c, mut f) = connected();
            f.send_message(ht::KEY_UPDATE, &body);
            assert_eq!(feed(&mut c, &f.take(), 1 << 20).unwrap_err().alert.description, alert, "{body:?}");
        }
        let (mut c, mut f) = connected();
        for _ in 0..32 {
            f.send_update(0);
        }
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        f.send_data(b"x");
        f.send_update(0);
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        for _ in 0..31 {
            f.send_update(0);
        }
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        f.send_update(0);
        f.send_update(0);
        assert_eq!(feed(&mut c, &f.take(), 1 << 20).unwrap_err().alert.description, A::UnexpectedMessage);
    }

    #[test]
    fn our_own_key_update_comes_after_the_limit_and_at_the_limit_of_the_epoch_none_is_sent() {
        let mut config = harness::config(pinned());
        config.limits.rekey_after = 3;
        let mut c = client_with(config);
        let mut f = Fake::new(Opts::honest());
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        for i in 0..7u8 {
            c.write(&[i; 5]).unwrap();
            f.on_bytes(&c.output());
        }
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE, ht::KEY_UPDATE]);
        assert_eq!(f.data.len(), 35);
        let mut config = harness::config(pinned());
        config.limits.rekey_after = 1;
        let mut c = client_with(config);
        let mut f = Fake::new(Opts::honest());
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        harness::set_write_epoch(&mut c, (1 << 48) - 1);
        c.write(b"a").unwrap();
        c.write(b"b").unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED]);
        harness::set_write_epoch(&mut c, (1 << 48) - 2);
        c.write(b"c").unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
        // That was the last one (the epoch is at its limit now): none after it.
        c.write(b"d").unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
        // A request for an update at the limit is not answered either.
        harness::set_write_epoch(&mut c, (1 << 48) - 1);
        f.send_update(1);
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        assert!(c.output().is_empty());
    }

    #[test]
    fn a_ticket_that_does_not_read_as_one_is_decode_error() {
        let cut = &TICKET[..TICKET.len() - 1];
        let left_over = [&TICKET[..], &[0]].concat();
        let no_ticket = [0, 0, 14, 16, 1, 2, 3, 4, 0, 0, 0, 0, 0];
        for (body, what) in [(cut, "cut short"), (&left_over[..], "a byte more"), (&no_ticket[..], "an empty ticket"), (&[][..], "nothing")] {
            let (mut c, mut f) = connected();
            f.send_message(ht::NEW_SESSION_TICKET, body);
            assert_eq!(feed(&mut c, &f.take(), 1 << 20).unwrap_err().alert.description, A::DecodeError, "{what}");
        }
    }

    #[test]
    fn a_handshake_message_when_connected_other_than_an_update_or_a_ticket_is_unexpected_message() {
        for kind in [ht::CERTIFICATE, ht::FINISHED, ht::ENCRYPTED_EXTENSIONS, ht::CERTIFICATE_REQUEST, ht::SERVER_HELLO]
        {
            let (mut c, mut f) = connected();
            f.send_message(kind, &[0, 0, 0, 0]);
            assert_eq!(feed(&mut c, &f.take(), 1 << 20).unwrap_err().alert.description, A::UnexpectedMessage, "{kind}");
        }
    }

    #[test]
    fn nothing_is_sent_after_our_close_notify_and_nothing_is_read_after_the_peers() {
        let (mut c, mut f) = connected();
        c.close();
        f.send_update(1);
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.alerts, [Alert::close_notify()]);
        assert_eq!(f.client_messages, [ht::FINISHED]);
        assert_eq!(c.write(b"x"), Ok(0));
        let (mut c, mut f) = connected();
        f.layer.write_alert(Alert::close_notify()).unwrap();
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        // data after it, in a later call, is dropped
        f.send_data(b"late");
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        assert_eq!(c.read(10), Vec::<u8>::new());
        assert_eq!(c.end_of_input(), Ok(()));
        // Closing before the end of the handshake ends it.
        let mut c = client();
        let mut f = Fake::new(Opts::honest());
        let answer = f.on_bytes(&c.output());
        c.close();
        feed(&mut c, &answer, 1 << 20).unwrap();
        assert_eq!(c.status(), Status::Closing);
        // nothing of the flight was read: no Finished, only the close_notify
        f.on_bytes(&c.output());
        assert_eq!((f.client_finished, f.alerts.len()), (None, 1));
    }

    #[test]
    fn a_failure_after_our_close_notify_is_reported_and_sends_no_alert() {
        let (mut c, mut f) = connected();
        c.close();
        // A record that does not check out, in what the server still sends.
        let record = [&[23, 3, 3, 0, 40][..], &[9; 40]].concat();
        let failed = feed(&mut c, &record, 1 << 20).unwrap_err();
        assert_eq!((failed.alert.description, failed.from_peer), (A::BadRecordMac, false));
        assert_eq!(c.status(), Status::Failed(failed));
        f.on_bytes(&c.output());
        assert_eq!(f.alerts, [Alert::close_notify()]);
    }

    #[test]
    fn more_than_32_records_that_carry_nothing_in_a_row_are_unexpected_message() {
        let (mut c, mut f) = connected();
        for _ in 0..32 {
            f.layer.write_alert(Alert::fatal(A::UserCanceled)).unwrap();
        }
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        f.send_data(b"x");
        for _ in 0..32 {
            f.layer.write_alert(Alert::fatal(A::UserCanceled)).unwrap();
        }
        feed(&mut c, &f.take(), 1 << 20).unwrap();
        f.layer.write_alert(Alert::fatal(A::UserCanceled)).unwrap();
        assert_eq!(feed(&mut c, &f.take(), 1 << 20).unwrap_err().alert.description, A::UnexpectedMessage);
    }

    #[test]
    fn the_defaults_of_the_limits_are_the_servers() {
        let config = harness::config(pinned());
        assert_eq!(config.limits, Limits::default());
    }

    #[test]
    fn a_server_name_answer_is_refused_for_an_address_and_a_share_is_refused_when_none_was_sent() {
        let config = harness::config_for("192.0.2.7", pinned());
        let mut c = client_with(config);
        let mut o = Opts::honest();
        o.ee_extra = Some((types::SERVER_NAME, vec![]));
        let mut f = Fake::new(o);
        let failed = handshake_with(&mut c, &mut f, 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::UnsupportedExtension);
        // A client that sent no share gets a ServerHello with one: the share is for a group that was not sent.
        let mut c = asking();
        let mut f = Fake::new(Opts::honest());
        let failed = handshake_with(&mut c, &mut f, 1 << 20);
        assert_eq!(failed.unwrap_err().alert.description, A::IllegalParameter);
    }

    #[test]
    fn the_compatibility_record_comes_before_the_finished_and_none_is_taken_after_the_handshake() {
        let (mut c, f) = connected();
        assert_eq!(f.ccs_seen, 1, "ours, before the Finished");
        let mut g = Fake::new(Opts::honest());
        let mut d = client();
        handshake_with(&mut d, &mut g, 1 << 20).unwrap();
        // One more `change_cipher_spec` now: the window of Appendix E.4 is closed.
        let failed = feed(&mut c, &[20, 3, 3, 0, 1, 1], 1 << 20).unwrap_err();
        assert_eq!(failed.alert.description, A::UnexpectedMessage);
    }

    #[test]
    fn a_message_ends_a_run_of_records_that_carry_nothing() {
        let (mut c, mut f) = connected();
        for _ in 0..2 {
            for _ in 0..32 {
                f.layer.write_alert(Alert::fatal(A::UserCanceled)).unwrap();
            }
            f.send_update(0);
        }
        feed(&mut c, &f.take(), 1 << 20).unwrap();
    }

    #[test]
    fn the_queues_are_bounded_and_a_write_of_many_records_counts_them_all() {
        let mut config = harness::config(pinned());
        config.limits.read_queue = 100;
        config.limits.write_queue = 1000;
        let mut c = client_with(config);
        let mut f = Fake::new(Opts::honest());
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        for _ in 0..3 {
            f.send_data(&[7; 60]);
        }
        let wire = f.take();
        let taken = c.receive(&wire).unwrap();
        assert!(taken < wire.len(), "{taken} of {}", wire.len());
        assert!(c.read(1 << 20).len() >= 100);
        assert_eq!(c.write(&[1; 5000]), Ok(1000));
        // The output has not been fetched: more than `write_queue` waits, so nothing more is taken.
        f.send_data(b"more");
        assert_eq!(c.receive(&f.take()), Ok(0));
        c.output();
        assert!(c.receive(&f.take()).is_ok());
        // Records under one key: a write of three records, then a small one, with a limit of 3.
        let mut config = harness::config(pinned());
        config.limits.rekey_after = 3;
        let mut c = client_with(config);
        let mut f = Fake::new(Opts::honest());
        handshake_with(&mut c, &mut f, 1 << 20).unwrap();
        assert_eq!(c.write(&vec![0; 40_000]), Ok(40_000));
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED]);
        c.write(b"x").unwrap();
        f.on_bytes(&c.output());
        assert_eq!(f.client_messages, [ht::FINISHED, ht::KEY_UPDATE]);
    }

    // ---------------------------------------------------------------------------
    // RFC 8448 section 3, the client's side

    fn items(section: u32, from: &str) -> Vec<&'static crate::rfc8448::Item> {
        crate::rfc8448::ITEMS
            .iter()
            .filter(|i| i.section == section && i.from == from && i.kind == "handshake")
            .collect()
    }

    fn messages(payload: &[u8]) -> Vec<Vec<u8>> {
        let mut reader = MessageReader::new(1 << 20);
        reader.feed(payload).unwrap();
        let mut out = Vec::new();
        while let Some(m) = reader.next_message().unwrap() {
            out.push(m.as_bytes().to_vec());
        }
        out
    }

    /// Accepts the chain of the trace (an RSA key that `crypto` cannot check) and keeps what it was shown. This is
    /// what a verifier that checks nothing looks like; it exists in this one test, which is about the client's own
    /// bytes.
    struct Trace(Arc<Mutex<Vec<u8>>>);

    impl CertVerifier for Trace {
        fn schemes(&self) -> &[u16] {
            &[0x0804, 0x0403]
        }

        fn verify(&self, p: &Presented<'_>) -> Result<(), CertError> {
            *self.0.lock().unwrap() = p.signed.to_vec();
            Ok(())
        }
    }

    #[test]
    fn the_client_of_rfc_8448_section_3_derives_the_same_secrets_and_writes_the_same_finished() {
        let trace = &crate::rfc8448_vectors::TRACE_3;
        let hello = unhex(items(3, "client")[0].payload);
        let server_hello = unhex(items(3, "server")[0].payload);
        let flight = unhex(items(3, "server")[1].payload);
        let finished = unhex(items(3, "client")[1].payload);
        // The client's private key, from the RFC: its public key is the share in the trace's ClientHello.
        let private: [u8; 32] =
            unhex("49af42ba7f7994852d713ef2784bcbcaa7911de26adc5642cb634540e7ea5005").try_into().unwrap();
        let parsed = ClientHello::parse_message(&hello).unwrap();
        assert_eq!(parsed.key_shares.unwrap().find(GROUP).unwrap().key_exchange, crypto::x25519::public_key(&private));
        let signed = Arc::new(Mutex::new(Vec::new()));
        let mut config = ClientConfig::new(ServerName::parse("server").unwrap(), Box::new(Trace(Arc::clone(&signed))));
        config.alpn = Vec::new();
        let mut c =
            harness::from_hello(config, Box::new(Scripted::new(1)), hello.clone(), Vec::new(), private, vec![0x1301]);
        // (the trace's ClientHello also offers record_size_limit, which the server answers; nothing else is extra)
        harness::also_allow(&mut c, 0x001c);
        // The hello goes out as the trace has it (the record header of the trace says 3.1, ours 3.3).
        assert_eq!(c.output()[5..], hello[..]);
        // The server's two records as they came over the wire: the second is under AES-128-GCM.
        for record in [items(3, "server")[0].record, items(3, "server")[1].record] {
            feed(&mut c, &unhex(record), 1 << 20).unwrap();
        }
        assert_eq!(c.status(), Status::Connected { alpn: None });
        // The bytes that were signed: the hash is made here from the messages of the trace.
        let parts = messages(&flight);
        let mut transcript = hello.clone();
        for m in [&server_hello, &parts[0], &parts[1]] {
            transcript.extend_from_slice(m);
        }
        let mut expected = vec![0x20; 64];
        expected.extend_from_slice(b"TLS 1.3, server CertificateVerify\0");
        expected.extend_from_slice(&crypto::sha2::sha256(&transcript));
        assert_eq!(*signed.lock().unwrap(), expected);
        // Our Finished, opened with the client handshake traffic secret of the RFC, is the Finished of the trace.
        let secret = TrafficSecret::from_bytes(unhex(trace.client_handshake_traffic).try_into().unwrap());
        let out = c.output();
        let mut opener = crate::record::GcmOpener::new(&secret);
        // The trace is one of TLS_AES_128_GCM_SHA256, so the record is that of the RFC to the byte.
        assert_eq!(out, unhex(items(3, "client")[1].record));
        let opened = opener.open(&out).unwrap();
        assert_eq!(opened.content_type, crate::plaintext::ContentType::Handshake);
        assert_eq!(opened.content, finished);
        assert_eq!(5 + u16::from_be_bytes([out[3], out[4]]) as usize, out.len());
        // The application secrets are those of the RFC, for the client's writing and the server's.
        let (write, read) = harness::secrets(&c).unwrap();
        assert_eq!(write[..], unhex(trace.client_application_traffic)[..]);
        assert_eq!(read[..], unhex(trace.server_application_traffic)[..]);
    }

    // ---------------------------------------------------------------------------
    // A recorded session with OpenSSL in X25519MLKEM768: the known answer for the hybrid from a stranger.

    /// The certificate of `openssl s_server` 3.5.10 (`-tls1_3 -groups X25519MLKEM768`), its P-256 point, what it sent
    /// up to its Finished to the client of this module with the random bytes of `Scripted::new(77)`, and the two
    /// secrets of its `-keylogfile`. To record them again, print these in `client_openssl::live`.
    const CERT: &str = concat!(
        "3082017e30820123a00302010202144beebc9da17c0d95d872b0e9b3094bfc5dc140e3300a06082a8648ce3d040302301431",
        "12301006035504030c096c6f63616c686f7374301e170d3236313232353137353630305a170d323631323236313735363030",
        "5a30143112301006035504030c096c6f63616c686f73743059301306072a8648ce3d020106082a8648ce3d03010703420004",
        "cad62d72790f404e0451c4147cdcfef8642b296d8b5b5e49c3305125962f9ab07b521072229a4963f702c19e2d02fc3eb6bf",
        "1e4532677d2518f20c113d409c8ea3533051301d0603551d0e041604145557d511819f705e94fb0c327da4cca11ae7942b30",
        "1f0603551d230418301680145557d511819f705e94fb0c327da4cca11ae7942b300f0603551d130101ff040530030101ff30",
        "0a06082a8648ce3d0403020349003046022100f0abd67afedab4146112a9fc2bdc80b0be7164d99640560712b100ef756e82",
        "16022100a56250b4cfe62b3058061142bfb9bcfebeba5687210220755682d2932bed2d4d",
    );
    const POINT: &str = concat!(
        "04cad62d72790f404e0451c4147cdcfef8642b296d8b5b5e49c3305125962f9ab07b521072229a4963f702c19e2d02fc3eb6",
        "bf1e4532677d2518f20c113d409c8e",
    );
    const FLIGHT: &str = concat!(
        "16030304ba020004b60303513eacf6411b270eec85b503c863687deb757a203e8be525fd73e8e672d6008e204f5051525354",
        "55565758595a5b5c5d5e5f606162636465666768696a6b6c6d6e130300046e002b000203040033046411ec04603416a39e38",
        "c465f8b756a38230eaa38dfd54b6188c701c8aee6f216fd960b7764d206f2c360ea80908950b41ccdebfab0c1511b863c0ba",
        "8b337fd14d68349439993fa6618ec511c0c53afa14f705a2f49cf0da0840259c5eed70d8f679e43b504066470969a9e8ddca",
        "e88f74e4c9a1b3ec17afe8aff6647618df6c23ae9d46f92d2ba2560b7253048d23b9de34be922b53b776d3d217e792446399",
        "f9b78d4752d244c75fb712fb86ba1af1de0363767517cf32672fdbb3d9f11b9a7b049ee38610cc78e1b4a736a6bdbe38181d",
        "9ab78b29994d09f1297465dd2fabefb9747ada5139f2ebd69045cd22966b21ce23642ab5f8e7ddabb64fdb72fef344d5c9b3",
        "7f033d71d49a798de5fe5564704efb184842e18233d4e398a8544b9851d02b43b933887e7f97d4f038bb5b81f650e29ea0cf",
        "69204a99b43812206155575ecdeef631ea3267eb303674f8702afb2029680361f6f2aa12e69d96719f04ae23df011d1cafe9",
        "0b16c64f9af48ef5b18f90804b7560fac8f620364405c198e72926f79e2d33175c3529a3245b3edc5356b4cd8a549296f91f",
        "391e52951ce4749a7fa466e1a1ada0e03cb39cf5315f3e1e48d0c455fad2bd0d409ef2bafe0d8e29c2d7026217921d93b676",
        "86536c5fe801b5e26a928a11646f60d2df302b999cd1ffc1bd9ff4a3d672ea500efc82598de8b98b73567d3c07c8e3726037",
        "5c04ab9109be504dfd5e4b67edd13e17484248a5e2e600fb7ab8f85c4f99a6a1e2375c8d205ae8b06385df8cbd8a9a4f650f",
        "8f61777fdff990a9756070ccbd6e37c4330c67ce7248ef33a93101038f842a524a24777e0015cc9a30090d41bbe34ac2599d",
        "8236195726c69491130894a50d80b652ec06c31eed06e815a60230cd3d94cef998f0a4fbae1e3c70d72d108f0a541b81b93a",
        "7e35bc742f0ddcda17410c96709862c53a2e2710acfe6db3308dcdc823def8be705443a875e280eec79a5cce9252d6222d1b",
        "0e3903792535055b1094052220435b83eb7fbeac2d1083cedba1a7ef166f67168ad991453b6c2e4f690187c6a7616ded7ebf",
        "82b4a6821b625120ded0810ab45776fc97eb5df631adecb916d49701150c22c2de7e9561dc59cf92bb5792d4920735899490",
        "08fbdc86e1f28e605edf1ce02d664ad03749e53a73dd7a4b803a3f47c94dd9fd6cc32510f71a4816d82f6096728b69b795cd",
        "714f9f3a896c933add853e6c978f517355ff19989cc0c303dfa1a15e517c9bde8019075c28ba78c8fa5772e07f53e9d80977",
        "026534fcb03a4bf5542801da7326b1e9c4ea8effe2dae66a5e25322bea11a38d00b492f8351798dbd6f1f46975a641d446cf",
        "da24d3685716684eec98fb9b7cbe47795b07abd49942bc9cb113ca8cfd7a564057fe263fbf9627ff859106f27814b9c588be",
        "bb0a95fd87c2e1216c3948c55f50400618ff96a43b9de4ff9326f9d091d5f4f2047f0ee6db1cb535cf2b31a6cd67e3aa516a",
        "5ccef7f9e1ee3259d4b88d951de132b2a3e483f3890f565d688d67d752d6303b4c480643d52bb841e1c828005a850b19e1af",
        "487b2397b6e500216e7cd11077ea7d14030300010117030300201027bc8edc966d29db32e36e60104741ce7974eda95625fb",
        "cbeb004771a2331d17030301a0a5f21304084d5b68038b4992ffb8d8ecebb789bdfd5418308696a74f6b874843893944da28",
        "6f540c517d2f0bbbdf1a23074d91dd8314b1e512da401322d5201097ae669fb1958fbd508d2325bef3f22dab8a81e70e5cfd",
        "a600d6bcec1a94652b17ac9c50f15594a224959f17a9004f8ab574fa504514036927787fa205e1d5c6f3fb547c692b9f247e",
        "83cf0805a9c653334dd32946d18cca2fc3195e6a5646ddc39b0320955a54937b09bf2fbd2672c06624cd4167891c1191b54b",
        "75e2512e1f74652cba653ae7b8d85ccbba7834aacddd94f8656aea6afc7792fd4b44f856a93c51eb2582ee4be44884c23c00",
        "b7e95673aeefd68d218cc13a4aa3c58189f7d958f2c3bb7cd49e23dedb3cb7879590fd9fa19c3423eafe7076dd334e839f3a",
        "686b0bd6826efc2f8ec606e27b09162e1012cb9377987ce0e8c5e5048827e99ae59cb59679bcd90fef3af2d788ba87e3fe4e",
        "5946373ac0075baad44d84669054db2f6d3a5c865284abda065602af1ee7b84d849756ca964fccfd67562d5256cd2afe07bc",
        "da2ea90df12b914067e7a2eb67f6ce33fdaa59e20330d830030e3416f4170303005f8d892e68e444098ed5c5544812195175",
        "0357627ee462e693385fdf470a8203ae3c76c15581f398c6061fbb9f405438556ff9b3511cf352431b16fd3544d582e7a485",
        "bb0528dc66c659103962b440fe328f68b28ac4a24729b43df0047537a8170303003586b78c933a6926bb14386a78026edd93",
        "2e7ae1bf48fbde21aadc6ab79320e3f3d60a825f6aa521a81ece450fe20f62e3a757029aa5",
    );
    const CLIENT_SECRET: &str = concat!(
        "e453a82b36cde2e155b04449f3af2553c003e20252457361cb624741cf7da211",
    );
    const SERVER_SECRET: &str = concat!(
        "857feb7d30988f0624e8afaad023cc0466dca4ec2c4548a516390adae8e8f49b",
    );

    #[test]
    fn a_recorded_hybrid_session_of_openssl_gives_the_secrets_of_its_key_log() {
        let key = crypto::p256::VerifyingKey::from_bytes(&unhex(POINT)).unwrap();
        let config = harness::config_for("localhost", Box::new(Pinned { leaf: unhex(CERT), key }));
        let mut c = ClientConnection::new(Arc::new(config), Box::new(Scripted::new(77))).unwrap();
        c.output();
        feed(&mut c, &unhex(FLIGHT), 1 << 20).unwrap();
        assert_eq!(c.status(), Status::Connected { alpn: Some(b"h2".to_vec()) });
        let (ours, theirs) = harness::secrets(&c).unwrap();
        assert_eq!((ours.to_vec(), theirs.to_vec()), (unhex(CLIENT_SECRET), unhex(SERVER_SECRET)));
    }
}
