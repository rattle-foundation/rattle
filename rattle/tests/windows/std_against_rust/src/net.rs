// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::net` over the loopback: TCP and UDP with timeouts, without blocking, `peek`, `shutdown`, a peer that goes
//! away, IPv6, an address in use, and the kind of each failure. No port is printed.

use std::fmt::Debug;
use std::io::{self, BufRead, BufReader, ErrorKind, Read, Write};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, Shutdown, SocketAddr, TcpListener, TcpStream, ToSocketAddrs, UdpSocket};
use std::thread;
use std::time::{Duration, Instant};

fn show<T: Debug>(what: &str, result: io::Result<T>) {
    match result {
        Ok(value) => println!("{what}: ok {value:?}"),
        Err(e) => println!("{what}: {:?}", e.kind()),
    }
}

/// A read that ran into its timeout: `WouldBlock` on Linux and `TimedOut` in Rust on Windows. The page on Windows
/// says to ask for both.
fn timed<T: Debug>(what: &str, result: io::Result<T>) {
    match result {
        Err(e) if e.kind() == ErrorKind::WouldBlock || e.kind() == ErrorKind::TimedOut => println!("{what}: timed out"),
        other => show(what, other),
    }
}

fn pause() {
    thread::sleep(Duration::from_millis(50));
}

fn pair(listener: &TcpListener) -> (TcpStream, TcpStream) {
    let client = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
    let (server, from) = listener.accept().unwrap();
    assert!(from == client.local_addr().unwrap());
    (client, server)
}

fn tcp(at: &str) {
    println!("== tcp {at}");
    let Ok(listener) = TcpListener::bind(at) else {
        println!("no bind");
        return;
    };
    let address = listener.local_addr().unwrap();
    println!("local v4 {} ip {}", address.is_ipv4(), address.ip());
    show("bind in use", TcpListener::bind(address).map(|_| ()));

    let (mut client, mut server) = pair(&listener);
    println!("peer {}", client.peer_addr().unwrap() == address);
    show("nodelay", client.nodelay());
    show("set_nodelay", client.set_nodelay(true));
    show("nodelay", client.nodelay());
    show("set_ttl", client.set_ttl(42));
    show("ttl", client.ttl());
    show("take_error", client.take_error().map(|e| e.map(|e| e.kind())));
    show("read_timeout", server.read_timeout());
    show("zero timeout", server.set_read_timeout(Some(Duration::ZERO)));
    show("zero write timeout", server.set_write_timeout(Some(Duration::ZERO)));
    show("set timeout", server.set_read_timeout(Some(Duration::from_millis(100))));
    show("read_timeout", server.read_timeout());
    show("set write timeout", server.set_write_timeout(Some(Duration::from_secs(5))));
    show("write_timeout", server.write_timeout());
    let mut four = [0u8; 4];
    let start = Instant::now();
    timed("read timed out", server.read(&mut four));
    println!("waited {}", start.elapsed() >= Duration::from_millis(90));
    show("no timeout", server.set_read_timeout(None));

    client.write_all(b"abcdef").unwrap();
    pause();
    show("peek", server.peek(&mut four).map(|n| (n, four)));
    show("peek again", server.peek(&mut four).map(|n| (n, four)));
    show("read", server.read(&mut four).map(|n| (n, four)));
    show("read rest", server.read(&mut four).map(|n| (n, four)));

    show("nonblocking", server.set_nonblocking(true));
    show("read nothing", server.read(&mut four));
    show("peek nothing", server.peek(&mut four));
    client.write_all(b"g").unwrap();
    pause();
    show("read one", server.read(&mut four));
    show("blocking", server.set_nonblocking(false));

    let mut twin = client.try_clone().unwrap();
    println!("twin {} {}", twin.local_addr().unwrap() == client.local_addr().unwrap(), twin.peer_addr().is_ok());
    twin.write_all(b"from the twin\n").unwrap();
    let mut line = String::new();
    BufReader::new(&server).read_line(&mut line).unwrap();
    println!("{line:?}");

    show("shutdown write", client.shutdown(Shutdown::Write));
    show("peer reads the end", server.read(&mut four));
    show("write after shutdown", client.write(b"x"));
    server.write_all(b"back").unwrap();
    show("still reads", client.read(&mut four).map(|n| (n, four)));
    show("shutdown write again", client.shutdown(Shutdown::Write));
    show("shutdown read", client.shutdown(Shutdown::Read));
    show("read after shutdown read", client.read(&mut four));
    show("shutdown both", server.shutdown(Shutdown::Both));
    show("read after both", server.read(&mut four));
    show("write after both", server.write(b"x"));

    println!("-- the peer closes early");
    let (mut client, server) = pair(&listener);
    drop(server);
    pause();
    show("read", client.read(&mut four));
    let mut failed = None;
    for _ in 0..50 {
        if let Err(e) = client.write(b"more") {
            failed = Some(e.kind());
            break;
        }
        thread::sleep(Duration::from_millis(5));
    }
    println!("write {failed:?}");
    show("read after", client.read(&mut four));

    let (mut client, server) = pair(&listener);
    client.write_all(b"never read").unwrap();
    pause();
    drop(server);
    pause();
    show("read after a reset", client.read(&mut four));

    let (mut client, mut server) = pair(&listener);
    server.write_all(b"last words").unwrap();
    drop(server);
    pause();
    let mut all = String::new();
    show("read to end", client.read_to_string(&mut all).map(|_| all.clone()));

    println!("-- accept");
    show("listener nonblocking", listener.set_nonblocking(true));
    show("nothing to accept", listener.accept().map(|_| ()));
    let c = TcpStream::connect(address).unwrap();
    pause();
    show("accept", listener.accept().map(|_| ()));
    drop(c);
    show("listener blocking", listener.set_nonblocking(false));
    let second = listener.try_clone().unwrap();
    let talker = thread::spawn(move || {
        for n in 0..5u8 {
            TcpStream::connect(address).unwrap().write_all(&[n]).unwrap();
        }
    });
    let got: Vec<u8> = second.incoming().take(5).map(|s| {
        let mut one = [0u8];
        s.unwrap().read_exact(&mut one).unwrap();
        one[0]
    }).collect();
    talker.join().unwrap();
    println!("incoming {got:?}");

    println!("-- much data");
    let (mut client, mut server) = pair(&listener);
    let reader = thread::spawn(move || {
        let mut all = Vec::new();
        server.read_to_end(&mut all).unwrap();
        (all.len(), all.iter().map(|b| *b as u64).sum::<u64>())
    });
    let block: Vec<u8> = (0..100_000u32).map(|n| (n % 251) as u8).collect();
    for _ in 0..50 {
        client.write_all(&block).unwrap();
    }
    drop(client);
    println!("got {:?}", reader.join().unwrap());

    let (client, _server) = pair(&listener);
    client.set_nonblocking(true).unwrap();
    let mut client = client;
    let mut stopped = None;
    for _ in 0..100_000 {
        if let Err(e) = client.write(&block) {
            stopped = Some(e.kind());
            break;
        }
    }
    println!("full buffer {stopped:?}");

    drop(listener);
    drop(second);
    show("refused", TcpStream::connect(address).map(|_| ()));
    show("refused with timeout", TcpStream::connect_timeout(&address, Duration::from_secs(5)).map(|_| ()));
    show("zero connect timeout", TcpStream::connect_timeout(&address, Duration::ZERO).map(|_| ()));
}

fn udp(at: &str) {
    println!("== udp {at}");
    let Ok(a) = UdpSocket::bind(at) else {
        println!("no bind");
        return;
    };
    let b = UdpSocket::bind(at).unwrap();
    let to_a = a.local_addr().unwrap();
    let to_b = b.local_addr().unwrap();
    show("bind in use", UdpSocket::bind(to_a).map(|_| ()));
    let mut eight = [0u8; 8];
    show("send_to", a.send_to(b"hello", to_b));
    show("peek_from", b.peek_from(&mut eight).map(|(n, from)| (n, from == to_a)));
    show("recv_from", b.recv_from(&mut eight).map(|(n, from)| (n, from == to_a, eight)));
    show("send empty", a.send_to(b"", to_b));
    show("recv empty", b.recv(&mut eight));
    show("send long", a.send_to(&[7u8; 100], to_b));
    let less = b.recv(&mut eight).map(|n| (n, eight));
    // (on Windows both are answered otherwise than in Rust, as the page on Windows says)
    if cfg!(windows) {
        eight = [7; 8];
        println!("send unconnected fails {}", a.send(b"x").is_err());
    } else {
        show("recv into less", less);
        show("send unconnected", a.send(b"x"));
    }
    show("peer_addr", a.peer_addr().map(|_| ()));
    show("connect", a.connect(to_b));
    println!("peer {}", a.peer_addr().unwrap() == to_b);
    show("send", a.send(b"abc"));
    show("recv", b.recv(&mut eight));
    show("peek", { b.send_to(b"q", to_a).and_then(|_| a.peek(&mut eight)) });
    show("recv it", a.recv(&mut eight));
    show("timeout", b.set_read_timeout(Some(Duration::from_millis(100))));
    timed("recv timed out", b.recv(&mut eight));
    show("zero timeout", b.set_read_timeout(Some(Duration::ZERO)));
    show("nonblocking", b.set_nonblocking(true));
    show("recv nothing", b.recv(&mut eight));
    show("too long", a.send(&vec![0u8; 70_000]));
    show("broadcast", a.broadcast());
    show("set_broadcast", a.set_broadcast(true));
    show("broadcast", a.broadcast());
    show("ttl", a.set_ttl(9).and_then(|_| a.ttl()));
    drop(b);
    show("send to gone", a.send(b"x"));
    pause();
    a.set_read_timeout(Some(Duration::from_millis(100))).unwrap();
    show("recv from gone", a.recv(&mut eight));
}

fn addresses() {
    println!("== addresses");
    for text in ["127.0.0.1", "0.0.0.0", "10.1.2.3", "192.168.0.1", "172.31.0.1", "169.254.1.1", "224.0.0.1", "255.255.255.255",
        "192.0.2.5", "::", "::1", "fe80::1", "fc00::1", "ff02::1", "2001:db8::", "::ffff:1.2.3.4", "1:0:0:2:0:0:0:3",
        "1:2:3:4:5:6:7:8", "01.2.3.4", "1.2.3", "::g", ""]
    {
        match text.parse::<IpAddr>() {
            Ok(a) => println!("{text:?} {a} {a:?} {} {} {}", a.is_loopback(), a.is_unspecified(), a.is_multicast()),
            Err(e) => println!("{text:?} {e}"),
        }
    }
    for text in ["1.2.3.4:5", "[::1]:80", "[fe80::1%3]:80", "1.2.3.4", "::1:80", "1.2.3.4:65536", "[1.2.3.4]:1"] {
        match text.parse::<SocketAddr>() {
            Ok(a) => println!("{text:?} {a} {:?} {}", a.ip(), a.port()),
            Err(e) => println!("{text:?} {e}"),
        }
    }
    let four = Ipv4Addr::new(192, 168, 1, 2);
    println!("{:?} {} {} {}", four.octets(), four.is_private(), four.is_link_local(), four.to_ipv6_mapped());
    println!("{:?}", Ipv6Addr::LOCALHOST.segments());
    println!("{} {} {}", u32::from(four), Ipv4Addr::from(0x01020304u32), Ipv4Addr::from(u32::MAX) > four);
    for name in [("127.0.0.1", 7), ("::1", 7)] {
        show("resolve", name.to_socket_addrs().map(|a| a.collect::<Vec<_>>()));
    }
    show("localhost", "localhost:9".to_socket_addrs().map(|a| { let mut v: Vec<_> = a.collect(); v.sort(); v }));
    show("no port", "localhost".to_socket_addrs().map(|_| ()));
    show("bad port", "localhost:x".to_socket_addrs().map(|_| ()));
    show("no such name", "nowhere.invalid:1".to_socket_addrs().map(|_| ()));
    show("not here", TcpListener::bind("192.0.2.1:0").map(|_| ()));
    show("not here udp", UdpSocket::bind("192.0.2.1:0").map(|_| ()));
}

fn main() {
    addresses();
    for at in ["127.0.0.1:0", "[::1]:0"] {
        tcp(at);
        udp(at);
    }
    println!("{}", ErrorKind::WouldBlock == ErrorKind::TimedOut);
}
