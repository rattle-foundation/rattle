// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::env` and `std::net`: variables and arguments, the standard folders, and the `ErrorKind` of a connection that
//! fails.

use std::ffi::OsString;
use std::io::{self, ErrorKind, Read, Write};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, Shutdown, SocketAddr, TcpListener, TcpStream, ToSocketAddrs, UdpSocket};
use std::os::windows::ffi::{OsStrExt, OsStringExt};
use std::process::Command;
use std::time::{Duration, Instant};

fn show<T: std::fmt::Debug>(what: &str, result: io::Result<T>) {
    match result {
        Ok(value) => println!("{what}: ok {value:?}"),
        Err(e) => println!("{what}: {:?}", e.kind()),
    }
}

/// A socket's timeout is `WouldBlock` in Rattle and `TimedOut` in Rust on Windows: the page on Windows says so.
fn timed<T: std::fmt::Debug>(what: &str, result: io::Result<T>) {
    match result {
        Err(e) if e.kind() == ErrorKind::TimedOut || e.kind() == ErrorKind::WouldBlock => println!("{what}: timed out"),
        other => show(what, other),
    }
}


/// The child: its arguments as UTF-16 units and as they print, and what it reads of the environment it was given.
fn child(all: &[OsString]) {
    let wide: Vec<Vec<u16>> = all.iter().map(|a| a.encode_wide().collect()).collect();
    println!("{wide:?}");
    println!("{all:?}");
    if all[0] == "var" {
        for name in ["T_ABSENT", "t_case", "T_CASE", "T_EMPTY", "T_UNI", "", "a=b", "a\0b"] {
            println!("{name:?} {:?} {:?}", std::env::var(name), std::env::var_os(name));
        }
        println!("long {:?}", std::env::var("T_LONG").map(|v| v.len()));
        println!("not unicode is err {}", matches!(std::env::var("T_ODD"), Err(std::env::VarError::NotUnicode(_))));
        println!("not unicode os {:?}", std::env::var_os("t_odd").map(|v| v.encode_wide().collect::<Vec<_>>()));
        let mut mine: Vec<(String, OsString)> = std::env::vars_os().map(|(k, v)| (k.to_string_lossy().into_owned(), v)).filter(|(k, _)| k.to_uppercase().starts_with("T_")).collect();
        mine.sort();
        println!("listed {}", mine.len());
    } else if all[0] == "folders" {
        let folder = std::env::current_dir().unwrap().display().to_string();
        println!("temp {}", std::env::temp_dir().display().to_string().replace(folder.as_str(), "CWD"));
        // With no `USERPROFILE` Rust asks Windows and Rattle gives `None`: the page on Windows says so.
        if std::env::var_os("USERPROFILE").is_some_and(|v| !v.is_empty()) {
            println!("home {:?}", std::env::home_dir());
        }
    }
}

fn main() {
    let all: Vec<OsString> = std::env::args_os().skip(1).collect();
    if !all.is_empty() {
        child(&all);
        return;
    }
    let me = std::env::current_exe().unwrap();
    let odd = OsString::from_wide(&[0x61, 0xD800, 0x62]);

    println!("== var");
    let mut command = Command::new(&me);
    command.arg("var").arg("é\u{1F600}").arg("a b").env("T_Case", "v1").env("T_EMPTY", "").env("T_UNI", "é ü \u{1F600}");
    command.env("T_LONG", "l".repeat(20000)).env("T_ODD", &odd);
    print!("{}", String::from_utf8_lossy(&command.output().unwrap().stdout));

    println!("== folders");
    let sets: [&[(&str, &str)]; 9] = [
        &[],
        &[("TMP", "C:\\t one"), ("TEMP", "C:\\t two"), ("USERPROFILE", "C:\\u")],
        &[("TEMP", "C:\\t two"), ("USERPROFILE", "relative")],
        &[("TMP", ""), ("TEMP", "C:\\t two")],
        &[("TMP", "relative")],
        &[("TMP", "C:\\t\\")],
        &[("HOME", "C:\\h")],
        &[("HOME", "C:\\h"), ("USERPROFILE", "")],
        &[("TMP", "C:\\é \u{1F600}"), ("USERPROFILE", "C:\\é")],
    ];
    for set in sets {
        let mut command = Command::new(&me);
        command.arg("folders");
        for (name, value) in set {
            command.env(name, value);
        }
        if !set.is_empty() && !set.iter().any(|(name, _)| *name == "TMP") {
            command.env_remove("TMP");
        }
        println!("{set:?}");
        print!("{}", String::from_utf8_lossy(&command.output().unwrap().stdout));
    }
    let mut command = Command::new(&me);
    command.arg("folders").env_remove("TMP").env_remove("TEMP").env_remove("USERPROFILE").env_remove("HOME");
    print!("without {}", String::from_utf8_lossy(&command.output().unwrap().stdout));

    println!("== env");
    println!("exe name {:?}", me.extension());
    let paths = std::env::split_paths("a;b;;\"c;d\";e\\").collect::<Vec<_>>();
    println!("split {paths:?}");
    println!("join {:?}", std::env::join_paths(["a", "b c", "d;e"]).map_err(|_| "refused"));
    println!("join {:?}", std::env::join_paths(["a\"b"]).map_err(|_| "refused"));
    println!("consts {:?}", (std::env::consts::OS, std::env::consts::FAMILY, std::env::consts::ARCH, std::env::consts::EXE_SUFFIX, std::env::consts::DLL_PREFIX));
    show("set_current_dir absent", std::env::set_current_dir("absent"));
    std::fs::create_dir_all("cd é").unwrap();
    show("set_current_dir", std::env::set_current_dir("cd é"));
    println!("now {:?}", std::env::current_dir().map(|d| d.file_name().map(|n| n.to_owned())).map_err(|e| e.kind()));

    println!("== addresses");
    for text in [
        "127.0.0.1:80", "[::1]:8080", "localhost:80", "127.0.0.1", "127.0.0.1:65536", "1.2.3.4:x", "absent.invalid:1",
        "[fe80::1%3]:2", "010.0.0.1:1", "",
    ] {
        match text.to_socket_addrs() {
            Ok(list) => {
                let mut list: Vec<SocketAddr> = list.collect();
                list.sort();
                println!("{text:?}: {list:?}");
            }
            Err(e) => println!("{text:?}: {:?}", e.kind()),
        }
    }
    for text in ["1.2.3.4", "::ffff:1.2.3.4", "2001:db8::", "01.2.3.4", "1.2.3", "::1%1"] {
        println!("{text:?}: {:?}", text.parse::<IpAddr>().map(|a| a.to_string()).map_err(|e| e.to_string()));
    }

    println!("== tcp");
    // a port that refuses and that nobody else can be given: the port of an accepted connection that stays open,
    // once its listener is gone
    let (_calling, accepted) = {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let calling = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        (calling, listener.accept().unwrap().0)
    };
    let free = accepted.local_addr().unwrap();
    let start = Instant::now();
    show("refused", TcpStream::connect(free).map(|_| ()));
    println!("refused after under 10 s {}", start.elapsed() < Duration::from_secs(10));
    timed("refused timeout", TcpStream::connect_timeout(&free, Duration::from_secs(5)).map(|_| ()));
    let far: SocketAddr = "10.255.255.1:9".parse().unwrap();
    let start = Instant::now();
    timed("unreachable", TcpStream::connect_timeout(&far, Duration::from_millis(300)).map(|_| ()));
    let took = start.elapsed();
    println!("unreachable took 300 ms {}", took >= Duration::from_millis(280) && took < Duration::from_secs(3));
    show("zero timeout", TcpStream::connect_timeout(&free, Duration::ZERO).map(|_| ()));
    show("port 0", TcpStream::connect("127.0.0.1:0").map(|_| ()));
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    show("bind twice", TcpListener::bind(address).map(|_| ()));
    show("bind absent address", TcpListener::bind("192.0.2.1:0").map(|_| ()));
    show("bind any", TcpListener::bind("0.0.0.0:0").map(|_| ()));
    show("bind v6", TcpListener::bind("[::1]:0").map(|_| ()));
    let mut client = TcpStream::connect(address).unwrap();
    let (mut server, peer) = listener.accept().unwrap();
    println!("peers {} {}", peer == client.local_addr().unwrap(), client.peer_addr().unwrap() == address);
    show("zero read timeout", client.set_read_timeout(Some(Duration::ZERO)));
    show("read timeout", client.set_read_timeout(Some(Duration::from_millis(200))));
    show("read timeout is", client.read_timeout());
    let mut buffer = [0u8; 16];
    let start = Instant::now();
    timed("read", client.read(&mut buffer));
    let took = start.elapsed();
    println!("read waited {}", took >= Duration::from_millis(180) && took < Duration::from_secs(3));
    show("write", server.write_all(b"hello"));
    show("peek", client.peek(&mut buffer));
    show("read", client.read(&mut buffer));
    show("nonblocking", client.set_nonblocking(true));
    show("read nonblocking", client.read(&mut buffer));
    show("blocking", client.set_nonblocking(false));
    show("nodelay", client.set_nodelay(true).and_then(|_| client.nodelay()));
    show("ttl", client.set_ttl(17).and_then(|_| client.ttl()));
    show("take_error", client.take_error().map(|e| e.map(|e| e.kind())));
    let mut twin = client.try_clone().unwrap();
    show("shutdown write", client.shutdown(Shutdown::Write));
    show("peer reads end", server.read(&mut buffer));
    show("write after shutdown", client.write(b"x"));
    show("twin writes after shutdown", twin.write(b"x"));
    show("shutdown read", client.shutdown(Shutdown::Read));
    show("read after shutdown", client.read(&mut buffer));
    drop(server);
    drop(listener);
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let mut client = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
    let (server, _) = listener.accept().unwrap();
    client.write_all(b"unread").unwrap();
    std::thread::sleep(Duration::from_millis(100));
    drop(server);
    std::thread::sleep(Duration::from_millis(100));
    show("read reset", client.read(&mut buffer));
    show("write reset", client.write(b"x"));
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    show("accept nonblocking", listener.set_nonblocking(true).and_then(|_| listener.accept().map(|_| ())));

    println!("== udp");
    let a = UdpSocket::bind("127.0.0.1:0").unwrap();
    let b = UdpSocket::bind("127.0.0.1:0").unwrap();
    show("send_to", a.send_to(b"datagram", b.local_addr().unwrap()));
    show("recv_from", b.recv_from(&mut buffer).map(|(n, from)| (n, from == a.local_addr().unwrap())));
    show("timeout", b.set_read_timeout(Some(Duration::from_millis(100))));
    timed("recv", b.recv(&mut buffer));
    show("connect", a.connect(b.local_addr().unwrap()).and_then(|_| a.send(b"c")));
    show("recv", b.recv(&mut buffer));
    show("bind twice", UdpSocket::bind(b.local_addr().unwrap()).map(|_| ()));
    show("too large", a.send(&vec![0u8; 70000]));
    show("broadcast", a.set_broadcast(true).and_then(|_| a.broadcast()));
    let closed = b.local_addr().unwrap();
    drop(b);
    a.set_read_timeout(Some(Duration::from_millis(300))).unwrap();
    show("send to closed", a.send_to(b"z", closed));
    std::thread::sleep(Duration::from_millis(100));
    timed("recv after closed", a.recv(&mut buffer));
    println!("v4 {} {}", Ipv4Addr::LOCALHOST.is_loopback(), Ipv6Addr::LOCALHOST);
}
