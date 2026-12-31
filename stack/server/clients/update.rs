// Copyright 2026 The Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// One generation of the server for test.py --update. Only its parent has the stop pipe.
use http::{response::Response, router::Router};
use server::{Handler, Server};
use std::io::{self, BufRead};
use std::net::TcpListener;
use std::sync::{Mutex, mpsc};
use std::time::Duration;

fn main() {
    let generation = std::env::args().nth(1).unwrap();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let server = Server::new(listener).unwrap();
    let stop = server.stopper();
    let (release, wait) = mpsc::channel();
    let wait = Mutex::new(wait);
    let router = Router::<Handler>::new()
        .route("GET", "/ready", Box::new(move |_| Response::text(200, &generation)))
        .route("POST", "/save", Box::new(move |call| {
            println!("started");
            if wait.lock().unwrap().recv_timeout(Duration::from_secs(20)).is_err() {
                return Response::text(503, "not released");
            }
            Response::text(201, &String::from_utf8_lossy(&call.body))
        }));
    let control = std::thread::spawn(move || {
        for line in io::stdin().lock().lines() {
            match line.unwrap().as_str() {
                "finish" => release.send(()).unwrap(),
                "stop" => break,
                _ => panic!("unknown control message"),
            }
        }
        stop.stop(Duration::from_secs(5))
    });
    println!("{port}");
    server.serve(router).unwrap();
    let report = control.join().unwrap();
    assert!(report.woken);
    assert_eq!(report.cut_off, 0);
    println!("drained");
}
