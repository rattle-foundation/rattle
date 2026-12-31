// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `book` at its edges, and the app through its routes, `server::handle` and a real database file.

use crate::{book, router};
use db::store::Database;
use http::router::Router;
use server::Handler;
use std::io::{Cursor, Read, Write};
use std::path::PathBuf;
use std::sync::{Arc, Barrier};

struct Pipe(Cursor<Vec<u8>>, Vec<u8>);

impl Read for Pipe {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        self.0.read(buf)
    }
}

impl Write for Pipe {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        self.1.write(buf)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

/// A new house in a file of its own.
fn house(name: &str) -> (Router<Handler>, PathBuf) {
    let file = std::env::temp_dir().join(format!("seats-{}-{name}.db", std::process::id()));
    let _ = std::fs::remove_file(&file);
    let mut db = Database::open(&file).unwrap();
    db.execute("CREATE TABLE booking (id INTEGER PRIMARY KEY, seats INTEGER NOT NULL)", &[]).unwrap();
    (router(db), file)
}

/// The status and the page that `router` answers.
fn ask(router: &Router<Handler>, method: &str, path: &str, body: &str) -> (u16, String) {
    let request = format!(
        "{method} {path} HTTP/1.1\r\nHost: seats\r\nConnection: close\r\nContent-Length: {}\r\n\r\n{body}",
        body.len()
    );
    let mut pipe = Pipe(Cursor::new(request.into_bytes()), Vec::new());
    server::handle(&mut pipe, router).unwrap();
    let answer = String::from_utf8(pipe.1).unwrap();
    (answer[9..12].parse().unwrap(), answer)
}

#[test]
fn book_fits_up_to_the_last_seat() {
    assert_eq!(book(0, 0), Some(0));
    assert_eq!(book(0, 1), Some(1));
    assert_eq!(book(0, 20), Some(20));
    assert_eq!(book(20, 0), Some(20));
    assert_eq!(book(19, 1), Some(20));
    assert_eq!(book(0, 21), None);
    assert_eq!(book(20, 1), None);
    assert_eq!(book(21, 0), None);
    assert_eq!(book(1, u32::MAX), None);
    assert_eq!(book(u32::MAX, 1), None);
}

#[test]
fn the_routes_book_and_refuse() {
    let (house, file) = house("routes");
    let (status, page) = ask(&house, "GET", "/", "");
    assert!(status == 200 && page.contains("20 of 20 seats are free"), "{page}");
    let (status, page) = ask(&house, "POST", "/book", "seats=19");
    assert!(status == 200 && page.contains("1 of 20 seats are free") && page.contains("Booked."), "{page}");
    let (status, page) = ask(&house, "POST", "/book", "seats=2");
    assert!(status == 409 && page.contains("1 of 20 seats are free"), "{page}");
    for body in ["seats=0", "seats=two", "seats=-1", "seats=4294967296", ""] {
        let (status, page) = ask(&house, "POST", "/book", body);
        assert!(status == 400 && page.contains("1 of 20 seats are free"), "{body}: {page}");
    }
    assert_eq!(ask(&house, "POST", "/book", "seats=1").0, 200);
    assert!(ask(&house, "GET", "/", "").1.contains("0 of 20 seats are free"));
    let _ = std::fs::remove_file(file);
}

#[test]
fn of_two_who_want_the_last_seat_one_gets_it() {
    for round in 0..1000 {
        let (house, file) = house("race");
        assert_eq!(ask(&house, "POST", "/book", "seats=19").0, 200);
        let (house, start) = (Arc::new(house), Arc::new(Barrier::new(2)));
        let two: Vec<_> = (0..2)
            .map(|_| {
                let (house, start) = (house.clone(), start.clone());
                std::thread::spawn(move || {
                    start.wait();
                    ask(&house, "POST", "/book", "seats=1").0
                })
            })
            .collect();
        let mut got: Vec<u16> = two.into_iter().map(|one| one.join().unwrap()).collect();
        got.sort_unstable();
        assert_eq!(got, [200, 409], "round {round}");
        let _ = std::fs::remove_file(file);
    }
}
