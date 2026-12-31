// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `Server::max_bodies`: what all HTTP/1 request bodies hold together, in both modes. After each way out of a
//! request the count is back at 0.

use super::{read_answer, router};
use crate::{Budget, Call, Handler, Server, Share, Stopper, MAX_BODY};
use http::response::Response;
use http::router::Router;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::atomic::AtomicUsize;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const MB: usize = MAX_BODY;

/// How many bytes the bodies hold now, of those that count.
fn held(stopper: &Stopper) -> usize {
    stopper.0.budget.held().all
}

fn wait_until_held(stopper: &Stopper, bytes: usize) {
    let end = Instant::now() + Duration::from_secs(60);
    while held(stopper) != bytes {
        assert!(Instant::now() < end, "held {} and not {bytes}", held(stopper));
        std::thread::sleep(Duration::from_millis(1));
    }
}

/// A server with a body limit of 8 MiB and `most` for all bodies, in one of the modes. `/held` answers how much
/// is counted while its handler runs, `/panic` panics.
fn started(asynchronous: bool, most: usize) -> (SocketAddr, Stopper) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let server = Server::new(listener).unwrap().max_body(8 * MB).max_bodies(most);
    let stopper = server.stopper();
    let seen = stopper.clone();
    let router: Router<Handler> = router(Arc::new(AtomicUsize::new(0)))
        .route("POST", "/held", Box::new(move |_: &Call| Response::text(200, &held(&seen).to_string())) as Handler)
        .route("POST", "/panic", Box::new(|_: &Call| -> Response { panic!("on purpose") }) as Handler);
    std::thread::spawn(move || match asynchronous {
        true => server.serve_async(router, Default::default()),
        false => server.serve(router),
    });
    (address, stopper)
}

/// The request's head; for a chunked one `length` is the size of its only chunk.
fn head(path: &str, length: usize, chunked: bool) -> String {
    match chunked {
        true => format!("POST {path} HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n{length:x}\r\n"),
        false => format!("POST {path} HTTP/1.1\r\nHost: a\r\nContent-Length: {length}\r\n\r\n"),
    }
}

/// A connection that has sent the head and `now` bytes of a body of `length`.
fn begun(address: SocketAddr, path: &str, length: usize, chunked: bool, now: usize) -> TcpStream {
    let mut stream = TcpStream::connect(address).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(60))).unwrap();
    stream.write_all(head(path, length, chunked).as_bytes()).unwrap();
    stream.write_all(&vec![b'x'; now]).unwrap();
    stream
}

fn end_of(stream: &mut TcpStream, rest: usize, chunked: bool) {
    stream.write_all(&vec![b'x'; rest]).unwrap();
    if chunked {
        stream.write_all(b"\r\n0\r\n\r\n").unwrap();
    }
}

const BOTH: [(bool, bool); 4] = [(false, false), (false, true), (true, false), (true, true)];

#[test]
fn a_body_counts_beyond_its_first_mebibyte_until_its_handler_is_done() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 5 * MB);
        for (length, counted) in [(100, 0), (MB, 0), (MB + 5, 5), (5 * MB, 4 * MB)] {
            let mut stream = begun(address, "/held", length, chunked, 0);
            end_of(&mut stream, length, chunked);
            let answer = read_answer(&mut stream);
            assert!(answer.starts_with("HTTP/1.1 200") && answer.ends_with(&format!("\r\n\r\n{counted}")), "{asynchronous} {chunked} {length}: {answer}");
            wait_until_held(&stopper, 0);
        }
        stopper.stop(Duration::ZERO);
    }
}

#[test]
fn a_body_that_there_is_no_room_for_gets_503_at_once_and_the_answer_arrives() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 4 * MB);
        let mut first = begun(address, "/held", 4 * MB, chunked, 3 * MB);
        wait_until_held(&stopper, 2 * MB);
        let mut second = begun(address, "/held", 4 * MB, chunked, 0);
        end_of(&mut second, 4 * MB, chunked);
        let answer = read_answer(&mut second);
        assert!(answer.starts_with("HTTP/1.1 503") && answer.contains("Retry-After: 1\r\n"), "{asynchronous} {chunked}: {answer}");
        assert!(matches!(super::date::dates(&answer)[..], [date] if super::date::is_now(date)), "{asynchronous} {chunked}: {answer}");
        // The connection ends cleanly, although all of its body had been sent.
        assert_eq!(second.read(&mut [0]).unwrap(), 0, "{asynchronous} {chunked}");
        wait_until_held(&stopper, 2 * MB);
        // A small body never meets the bound.
        let mut small = begun(address, "/held", MB, chunked, 0);
        end_of(&mut small, MB, chunked);
        assert!(read_answer(&mut small).starts_with("HTTP/1.1 200"), "{asynchronous} {chunked}");
        end_of(&mut first, MB, chunked);
        assert!(read_answer(&mut first).starts_with("HTTP/1.1 200"), "{asynchronous} {chunked}");
        wait_until_held(&stopper, 0);
        stopper.stop(Duration::ZERO);
    }
}

#[test]
fn bodies_that_each_hold_a_part_never_wait_for_each_other() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 3 * MB);
        let mut two: Vec<TcpStream> = (0..2).map(|_| begun(address, "/held", 3 * MB, chunked, 2 * MB + MB / 2)).collect();
        wait_until_held(&stopper, 3 * MB);
        // Neither has room to grow. The first that tries is refused while the other still holds its part, and
        // then the other finishes. (One byte, so that none is left unread when the answer comes.)
        let status = |stream: &mut TcpStream| read_answer(stream)[9..12].to_owned();
        two[0].write_all(b"x").unwrap();
        assert_eq!(status(&mut two[0]), "503", "{asynchronous} {chunked}");
        end_of(&mut two[1], MB / 2, chunked);
        assert_eq!(status(&mut two[1]), "200", "{asynchronous} {chunked}");
        wait_until_held(&stopper, 0);
        stopper.stop(Duration::ZERO);
    }
}

#[test]
fn a_body_longer_than_the_whole_bound_is_413_at_once() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 2 * MB);
        // Refused from the head, or from the size of the first chunk: none of the body is sent.
        let mut stream = begun(address, "/held", 2 * MB + 1, chunked, 0);
        let answer = read_answer(&mut stream);
        assert!(answer.starts_with("HTTP/1.1 413"), "{asynchronous} {chunked}: {answer}");
        assert_eq!(super::date::dates(&answer).len(), 1, "{asynchronous} {chunked}: {answer}");
        wait_until_held(&stopper, 0);
        stopper.stop(Duration::ZERO);
    }
}

#[test]
fn what_a_body_held_is_given_back_however_its_request_ends() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 4 * MB);
        // The client leaves in the middle of the body.
        let stream = begun(address, "/held", 3 * MB, chunked, 2 * MB);
        wait_until_held(&stopper, MB);
        drop(stream);
        wait_until_held(&stopper, 0);
        // A stop cuts the connection.
        let _stream = begun(address, "/held", 3 * MB, chunked, 2 * MB);
        wait_until_held(&stopper, MB);
        stopper.stop(Duration::ZERO);
        wait_until_held(&stopper, 0);
    }
}

#[test]
fn a_handler_that_panics_gives_back_what_its_body_held() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 4 * MB);
        let mut stream = begun(address, "/panic", 3 * MB, chunked, 0);
        end_of(&mut stream, 3 * MB, chunked);
        assert!(read_answer(&mut stream).starts_with("HTTP/1.1 500"), "{asynchronous} {chunked}");
        wait_until_held(&stopper, 0);
        stopper.stop(Duration::ZERO);
    }
}

fn budget(most: usize) -> Arc<Budget> {
    Arc::new(Budget { held: Mutex::default(), most: AtomicUsize::new(most) })
}

fn peer(address: &str) -> Option<SocketAddr> {
    Some(address.parse().unwrap())
}

/// A body of `length` bytes that another client, not on this machine, has sent so far.
fn another(budget: &Arc<Budget>, length: usize) -> Share {
    let mut share = Share::new(Some(budget), peer("10.0.0.2:1"));
    assert!(share.grow(length));
    share
}

#[test]
fn a_body_that_is_refused_gives_back_what_it_holds_at_once() {
    let budget = budget(3 * MB);
    let (mut first, mut second) = (Share::new(Some(&budget), None), Share::new(Some(&budget), None));
    assert!(first.grow(3 * MB) && second.grow(2 * MB));
    assert!(!second.grow(3 * MB));
    // `second` is not dropped yet.
    assert_eq!(budget.held().all, 2 * MB);
    assert!(first.grow(4 * MB));
    assert_eq!(budget.held().all, 3 * MB);
    drop((first, second));
    assert_eq!(budget.held().all, 0);
    assert!(budget.held().by.is_empty());
}

#[test]
fn an_address_is_held_to_half_only_for_what_it_starts_while_another_one_holds_something() {
    let budget = budget(8 * MB);
    let body = || Share::new(Some(&budget), peer("10.0.0.1:5"));
    // Alone, an address takes all of it.
    let (mut a, mut b) = (body(), body());
    assert!(a.grow(5 * MB) && b.grow(4 * MB));
    assert_eq!(budget.held().all, 7 * MB);
    drop(b);
    let mut b = body();
    assert!(b.grow(2 * MB));
    // Another address comes: what was under way goes on beyond half.
    let other = another(&budget, 2 * MB);
    assert!(b.grow(3 * MB));
    assert_eq!(budget.held().all, 7 * MB);
    drop((a, b));
    // What the first address starts now stays within half, but for its first body.
    let (mut first, mut second, mut third) = (body(), body(), body());
    assert!(first.grow(3 * MB));
    assert!(second.grow(2 * MB));
    assert!(!third.grow(4 * MB));
    drop(other);
    // The other one is gone, so there is no share: not for a body that started while it was there either.
    assert!(second.grow(6 * MB));
    let other = another(&budget, 2 * MB);
    assert!(!second.grow(7 * MB));
    drop((first, third, other));
    assert_eq!(budget.held().all, 0);
}

#[test]
fn an_address_that_was_refused_for_lack_of_room_counts_as_waiting_for_a_while() {
    let budget = budget(4 * MB);
    let body = |address| Share::new(Some(&budget), peer(address));
    let (mut a, mut b) = (body("10.0.0.1:5"), body("10.0.0.1:6"));
    assert!(a.grow(4 * MB) && b.grow(2 * MB));
    let mut late = body("10.0.0.2:1");
    assert!(!late.grow(2 * MB));
    drop(b);
    // The room that came free is not taken again by the one that has more than half.
    assert!(!body("10.0.0.1:7").grow(2 * MB));
    assert!(late.grow(2 * MB));
    drop(late);
    for (_, when) in budget.held().refused.iter_mut().flatten() {
        *when = when.checked_sub(crate::WAITS).expect("the machine has run for longer");
    }
    assert!(body("10.0.0.1:8").grow(2 * MB));
}

#[test]
fn a_later_refusal_does_not_hide_that_another_address_waits() {
    let budget = budget(4 * MB);
    let body = |address| Share::new(Some(&budget), peer(address));
    let (mut a, mut b) = (body("10.0.0.1:5"), body("10.0.0.1:6"));
    assert!(a.grow(3 * MB) && b.grow(3 * MB));
    assert!(!body("10.0.0.2:1").grow(2 * MB));
    // The one that fills the bound is refused too, more than once.
    assert!(!body("10.0.0.1:7").grow(2 * MB) && !body("10.0.0.1:8").grow(2 * MB));
    drop(b);
    assert!(!body("10.0.0.1:9").grow(2 * MB), "the room that came free is for the one that waits");
    // A third address is refused: each of the two still sees the other.
    assert!(!body("10.0.0.3:1").grow(4 * MB));
    assert!(!body("10.0.0.1:10").grow(2 * MB));
    let mut third = body("10.0.0.3:2");
    assert!(third.grow(2 * MB));
    drop(a);
    assert!(!body("10.0.0.3:3").grow(4 * MB));
}

#[test]
fn a_network_of_64_bits_is_one_address() {
    let budget = budget(8 * MB);
    let mut one = Share::new(Some(&budget), peer("[2001:db8:1:2::1]:5"));
    let mut same = Share::new(Some(&budget), peer("[2001:db8:1:2:ffff::9]:5"));
    let mut mapped = Share::new(Some(&budget), peer("[::ffff:10.0.0.1]:5"));
    let mut plain = Share::new(Some(&budget), peer("10.0.0.1:9"));
    assert!(one.grow(2 * MB) && same.grow(2 * MB) && mapped.grow(2 * MB) && plain.grow(2 * MB));
    let held: Vec<usize> = budget.held().by.values().copied().collect();
    assert_eq!(held, [2 * MB, 2 * MB]);
}

#[test]
fn the_share_holds_over_both_modes() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 8 * MB);
        // A body that starts while nobody else is there, and one of the same address.
        let mut early = begun(address, "/held", 4 * MB, chunked, 3 * MB);
        wait_until_held(&stopper, 2 * MB);
        let other = another(&stopper.0.budget, 2 * MB);
        // This address holds 2 of 8 now, so a body that would take it past 4 is refused and one that would not is taken.
        // (Only up to the byte that is refused, so that none is left unread when the answer comes.)
        let mut too_much = begun(address, "/held", 4 * MB, chunked, 3 * MB + 1);
        assert_eq!(&read_answer(&mut too_much)[9..12], "503", "{asynchronous} {chunked}");
        let mut fits = begun(address, "/held", 3 * MB, chunked, 0);
        end_of(&mut fits, 3 * MB, chunked);
        assert_eq!(&read_answer(&mut fits)[9..12], "200", "{asynchronous} {chunked}");
        end_of(&mut early, MB, chunked);
        assert_eq!(&read_answer(&mut early)[9..12], "200", "{asynchronous} {chunked}");
        // The only body of an address may pass half.
        wait_until_held(&stopper, MB);
        let mut large = begun(address, "/held", 7 * MB, chunked, 0);
        end_of(&mut large, 7 * MB, chunked);
        assert_eq!(&read_answer(&mut large)[9..12], "200", "{asynchronous} {chunked}");
        drop(other);
        wait_until_held(&stopper, 0);
        stopper.stop(Duration::ZERO);
    }
}

#[test]
fn a_request_sent_behind_another_is_read_with_its_body() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 6 * MB);
        // The first request and the head of the second go out together, the second body later.
        let mut bytes = head("/held", 1, chunked).into_bytes();
        bytes.extend_from_slice(if chunked { &b"x\r\n0\r\n\r\n"[..] } else { &b"x"[..] });
        bytes.extend_from_slice(head("/held", 2 * MB, chunked).as_bytes());
        let mut stream = TcpStream::connect(address).unwrap();
        stream.set_read_timeout(Some(Duration::from_secs(60))).unwrap();
        stream.write_all(&bytes).unwrap();
        assert!(read_answer(&mut stream).starts_with("HTTP/1.1 200"), "{asynchronous} {chunked}");
        end_of(&mut stream, 2 * MB, chunked);
        let answer = read_answer(&mut stream);
        assert!(answer.starts_with("HTTP/1.1 200") && answer.ends_with(&format!("\r\n\r\n{MB}")), "{asynchronous} {chunked}: {answer}");
        wait_until_held(&stopper, 0);
        stopper.stop(Duration::ZERO);
    }
}

#[test]
fn an_address_is_not_held_to_a_share_for_its_own_refusal() {
    let budget = budget(4 * MB);
    let body = |address| Share::new(Some(&budget), peer(address));
    let (mut a, mut b) = (body("10.0.0.1:5"), body("10.0.0.1:6"));
    assert!(a.grow(3 * MB) && b.grow(3 * MB));
    assert!(!body("10.0.0.1:7").grow(2 * MB));
    drop(b);
    // Nobody else holds or waits, so it takes all of it again.
    assert!(body("10.0.0.1:8").grow(3 * MB));
}

#[test]
fn what_a_request_holds_is_counted_for_the_address_it_came_from() {
    for (asynchronous, chunked) in BOTH {
        let (address, stopper) = started(asynchronous, 4 * MB);
        let _stream = begun(address, "/held", 3 * MB, chunked, 2 * MB);
        wait_until_held(&stopper, MB);
        let holders: Vec<String> = stopper.0.budget.held().by.keys().map(ToString::to_string).collect();
        assert_eq!(holders, ["127.0.0.1"], "{asynchronous} {chunked}");
        stopper.stop(Duration::ZERO);
        wait_until_held(&stopper, 0);
    }
}
