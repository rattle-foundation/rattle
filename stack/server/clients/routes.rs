// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// The routes for test.py. Print the port once the listener is ready.
use http::{response::Response, router::Router};
use server::Handler;
use std::net::TcpListener;

fn main() {
    let router = Router::<Handler>::new()
        .route("GET", "/", Box::new(|_| Response::text(200, "home")))
        .route("GET", "/bin/:item", Box::new(|c| Response::text(200, c.param("item").unwrap_or("?"))))
        .route("GET", "/docs/*page", Box::new(|c| Response::text(200, c.param("page").unwrap_or("?"))))
        .route("POST", "/bin/:item", Box::new(|c| Response::text(201, &String::from_utf8_lossy(c.body))))
        .route("HEAD", "/status", Box::new(|_| Response::text(200, "up")));
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    #[cfg(not(https))]
    let server = server::Server::new(listener).unwrap();
    #[cfg(https)]
    let server = {
        use std::path::Path;
        let tls = https::Tls::from_pem_files(Path::new("server.pem"), Path::new("server.key")).unwrap();
        https::server(listener, tls).unwrap()
    };
    println!("{port}");
    server.serve(router).unwrap();
}
