# server

The I/O half of the Rattle back end: a `std::net` server that reads requests from a connection, routes each one with [`http`](../http/README.md), calls your handler and writes the answer. Every decision lives in the pure `http` crate. What remains here is a small amount of trusted I/O. Tracking: [#35](https://github.com/rattle-foundation/rattle/issues/35).

[Running a server](RUNNING.md) goes from one program to HTTPS, nginx in front and a clean stop. See [Limits](#limits) for what the server accepts, how long it waits and how to change those limits.

## A first server

With [`cargo rattle` installed](../../README.md#get-started) (without Cargo, write `cargo-rattle`), take the source of `server`, make a program beside it, and add the crates from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/server  # server, and the crates that it needs
cargo rattle add --path ../rattle/stack/http    # the program uses `http` itself too
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that `main` may do input and output:

```rust
use http::{response::Response, router::Router};
use server::{serve, Call, Handler};

#[unconfined]
fn main() -> std::io::Result<()> {
    let router = Router::new().route("GET", "/hello/:name", Box::new(|call: &Call| match call.param("name") {
        Some(name) => Response::text(200, &format!("hello, {name}")),
        None => Response::text(500, "internal server error"),
    }) as Handler);
    serve(std::net::TcpListener::bind("127.0.0.1:8080")?, router)
}
```

```sh
cargo rattle prove  # x86_64 Linux only; a minute or two
cargo rattle run    # then open http://127.0.0.1:8080/hello/world in a browser
```

The browser shows:

```text
hello, world
```

On x86_64 Linux, `cargo rattle prove` proves this program: its code and that of `server`, `http`, `http2`, `runtime` and `datetime` have no undefined behavior. It may still panic, and the contracts of `http` are not checked, since the program does not have what they are about.

In a `.rt` file, a function of your own that builds a `Response` (or an element of `ui`) needs `#[unconfined]`, as `main` does: dropping one may do any IO, and `prove` names the function that lacks it. The closures inside `main` need nothing.

A handler gets a `Call`: the parsed `request`, the route's decoded `params`, the whole `body`, and `peer`, the client's address (`None` through `handle` on a stream that is not a socket). `handle` returns `Err` when an answer stopped short, so that its caller does not end the stream as it ends one with a whole answer. Behind a proxy `peer` is the proxy; read the client from a header the proxy sets only when you trust it.

**A handler must return an error, not panic.** Where this page says what happens when a handler or a streamed piece panics, it holds for a program built with `rustc` only. Rattle does not unwind: [a panic aborts](../../rattle/docs/REFERENCE.md#a-panic-aborts), so one request whose handler panics ends the whole server. Answer with a status such as 500 instead, let a streamed piece return its error, and use no `unwrap`, `expect`, `assert!` or indexing on what a request sent. How a server should outlive a panic under Rattle is not decided.

| Case | Answer |
|---|---|
| Malformed head (this includes an HTTP/1.1 request with no `Host`, with two, or with an invalid one) / a coding other than `chunked` / HTTP 2+ in the request line | 400 / 501 / 505, and the handler never runs |
| Malformed chunked body or `Content-Length` and `Transfer-Encoding` together | 400 |
| Unknown path / known path, other method | 404 / 405 with `Allow` |
| Handler panics | 500, and the server keeps serving (built with rustc; a program built with Rattle aborts on a panic) |
| Handler built with `fallible` returns `Err(Failure)` | 500, the connection stays open, and the server keeps serving, under rustc and under Rattle |
| `Expect: 100-continue` (HTTP/1.1) with a body | `100 Continue` before the body is read, unless the request gets its final answer at once (413, 404, 405) or some of the body has come already (RFC 9110 section 10.1.1). HTTP/2 sends it for each request whose body is still to come, but not one refused by its fields |
| One empty line before a request line | Skipped (RFC 9112 section 2.2) |
| `HEAD` | No body. A `GET` route also takes `HEAD` and lists it in `Allow`. For a separate `HEAD` handler, register it before `GET`: the first matching route wins |
| Handler returns `Response::streaming(..)` | Pieces written as they come: chunked for HTTP/1.1, until the connection closes for HTTP/1.0, nothing for `HEAD`, 204 and 304. If a piece fails, no end is written and the connection closes. An HTTP/1.0 client has only that close to go by: over TLS it is an error alert (`Transport::cut`), on a plain socket nothing tells it from the end |
| Handler returns `Response::streaming_sized(.., length, ..)` | Pieces written as they are, with `Content-Length`. Pieces that end short of `length`, or would pass it, cut the body and close the connection, so the client sees a short body, never a wrong one that looks whole |

Every final answer, over either version, has a `Date` (RFC 9110 section 6.6.1), worked out once a second. A handler that sets its own keeps it, and interim answers such as `100 Continue` have none.

An HTTP/1 connection is closed, with `Connection: close` in the last answer, after `Connection: close` (in any case, in any field, among other items), after any HTTP/1.0 request, after a streamed answer whose body ends with the connection (`Response::until_close`, which rpc's downloads and event streams use), after a refused request, after a 404 or 405 for a request that has a body, after a panic, and at the request limit below. A head that comes in small pieces is searched once, not again from its start for each piece.

## Sharing state between routes

A route's handler lives longer than the function that makes the router, so it cannot borrow what two routes share. Put that into an `Arc`, and give each route `server::with(&app, function)`: the function gets the struct and the call. What changes goes into a `Mutex`. This program keeps notes, one for each `POST`:

```rust
use http::{response::Response, router::Router};
use server::{serve, Call, Handler};
use std::sync::{Arc, Mutex};

#[derive(Drop)]
struct App {
    notes: Mutex<Vec<String>>,
}

#[unconfined]
fn add(app: &App, call: &Call) -> Response {
    app.notes.lock().push(String::from_utf8_lossy(call.body).into_owned());
    Response::text(201, "added")
}

#[unconfined]
fn list(app: &App, _: &Call) -> Response {
    Response::text(200, &app.notes.lock().join("\n"))
}

#[unconfined]
fn router() -> Router<Handler> {
    let app = Arc::new(App { notes: Mutex::new(Vec::new()) });
    Router::new()
        .route("GET", "/notes", server::with(&app, list))
        .route("POST", "/notes", server::with(&app, add))
}

#[unconfined]
fn main() -> std::io::Result<()> {
    serve(std::net::TcpListener::bind("127.0.0.1:8080")?, router())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[unconfined]
    fn keeps_a_note() {
        let router = router();
        assert_eq!(server::answer(&router, "POST", "/notes", &[], b"tea").status, 201);
        assert_eq!(server::answer(&router, "GET", "/notes", &[], b"").body, b"tea");
    }
}
```

```sh
cargo rattle prove  # x86_64 Linux only; a minute or two
cargo rattle run
```

With the server running, in a second terminal:

```sh
curl -d tea http://127.0.0.1:8080/notes  # prints: added
curl http://127.0.0.1:8080/notes         # prints: tea
```

Where a handler needs more than the state, a closure that `move`s its own `Arc::clone` of it works as well.

In a `.rt` file a struct of your own that goes into an `Arc` needs `#[derive(Drop)]`, and the build says so where it is missing. Write the derive, not an `impl Drop` by hand: `prove` refuses an empty `drop` of your own when a field may do IO as it is dropped, unless you mark it `#[unconfined]`.

## Testing your program

`server::answer` gives what a router answers to one request, with its status, headers and body, so a test needs no socket and no port. Move the routes of [the first program](#a-first-server) into a function, so that the tests and `main` share them:

```rust
use http::{response::Response, router::Router};
use server::{serve, Call, Handler};

#[unconfined]
fn router() -> Router<Handler> {
    Router::new().route("GET", "/hello/:name", Box::new(|call: &Call| match call.param("name") {
        Some(name) => Response::text(200, &format!("hello, {name}")),
        None => Response::text(500, "internal server error"),
    }) as Handler)
}

#[unconfined]
fn main() -> std::io::Result<()> {
    serve(std::net::TcpListener::bind("127.0.0.1:8080")?, router())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[unconfined]
    fn greets_by_name() {
        let router = router();
        let greeting = server::answer(&router, "GET", "/hello/ann", &[], b"");
        assert_eq!((greeting.status, greeting.body.as_slice()), (200, b"hello, ann".as_slice()));
        assert_eq!(server::answer(&router, "GET", "/nothing", &[], b"").status, 404);
    }
}
```

```sh
cargo rattle test
```

Each function that uses the server needs `#[unconfined]`, the tests too: `cargo rattle prove` proves them with the program. To test what the server itself does with the bytes of a request (its limits, a chunked body), give `handle` a stream of your own that reads and writes; in a `.rt` file that struct needs `#[derive(Drop)]`.

## Limits

`serve` and `Server::serve` use fixed limits, also over [HTTPS](#https). For plain HTTP/1, [pass an `AsyncConfig` to `Server::serve_async`](#many-connections-on-a-few-threads) to set `max_connections`, `loops`, `workers` and `timeout`. Each must be greater than zero or the server returns `InvalidInput`. The free function `serve_async` uses the [defaults](src/asynch.rs).

Names such as `MAX_BODY` are source constants, not environment variables. To change a fixed limit, edit the named constant in [src/lib.rs](src/lib.rs) or the linked source and rebuild. A proxy can impose a lower limit. Raising its limit won't raise the server's.

### Connections

| What counts | Limit per server | What happens |
|---|---|---|
| `serve` (`MAX_CONNECTIONS`) | 256 connections | One thread per connection. A full server or a failure to start a thread gives 503 on plain HTTP, a close without an answer on other transports. The thread that accepts a connection serves it if another one is in `accept`, and else gives it to a thread that waits or to a new one and takes the next, so that no connection waits in the system's queue (where no timeout ends it) until a thread has woken. Two threads (`ACCEPTORS`) wait in `accept`; a thread that is done and not needed there waits up to 1 s (`THREAD_IDLE`) and ends |
| `serve_async` | `max_connections` defaults to 10,000 (`MAX_ASYNC_CONNECTIONS`) | One more gets 503. The system's open file limit may come first |
| Async threads | `loops` defaults to 2, `workers` to 8 | Handlers and producers of streamed pieces share the workers. When all are busy, jobs queue |
| [Handshakes](#transports) (`MAX_HANDSHAKES`) | 64 **of** the 256 connections | One more is closed without an answer |
| [Switched connections](#switching-protocols) (`MAX_UPGRADED`) | 256 **in addition to** the ordinary connections, in either mode | One thread each. One more switch gets 503 |
| Failed accepts, per accept loop | For lack of room (no file descriptor, buffer or memory) they are retried as long as it lasts. For any other reason: 600 retries (`ACCEPT_FAILURES`). Both 100 ms apart (`ACCEPT_WAIT`) | The next failure of the second kind returns the last error. Success clears the count. Interrupts, aborted connections and resets are retried without counting or waiting |

### Requests and responses

| What counts | Limit | What happens |
|---|---|---|
| HTTP/1.1 requests per connection (`MAX_REQUESTS`) | 100 | Answered one at a time in order, even if pipelined. The last answer says `Connection: close`. HTTP/1.0 gets one answer |
| [HTTP/2 streams](src/h2.rs) per connection (`MAX_STREAMS`) | 16 open or half-closed, no server limit on successive requests | One more gets `REFUSED_STREAM`. One connection takes one place, but can hold 16 request bodies. One handler runs at a time, in order of request completion |
| Request body (`MAX_BODY`, or `Server::max_body` for one server: `Server::new(listener)?.max_body(8 << 20)`), either version | 1 MiB per request, after removing chunk or frame boundaries | 413 if a valid `Content-Length` exceeds it, before reading the body, or as soon as chunk sizes or HTTP/2 DATA exceed it. A handler gets the whole body, never a prefix |
| [HTTP/1 head](../http/src/request.rs) | 16 KiB (`MAX_HEAD`) including request line and final blank line, and 100 fields (`MAX_HEADERS`) | 431 for exceeding either limit |
| [HTTP/1.1 chunk size lines](../http/src/chunked.rs) | 1 KiB each (`MAX_CHUNK_LINE`), including extensions and CRLF; 16 KiB running excess (`MAX_EXCESS`) | 431. For each nonzero chunk add the line's bytes to the excess, then subtract 16 plus twice the chunk size, never going below zero |
| HTTP/1.1 trailers | 8 KiB including the final blank line (`MAX_TRAILER_BYTES`), 32 fields (`MAX_TRAILERS`) | 431 for exceeding either limit. Trailers are dropped |
| HTTP/2 request fields (`MAX_HEADERS`) | 100, reserving one for `Host` even if absent. Count each `cookie` before joining; don't count pseudo-fields | 431. The byte limits below apply first |
| [Response headers and body](../http/src/response.rs) | No corresponding server size cap | The handler chooses the size. `streaming_sized` promises an exact length, not an upper bound |

`Server::max_body` sets the limit on a body for one server; `handle`, and `serve` the function, keep `MAX_BODY`. There is no limit for each route: a handler checks `call.body.len()`. The other limits of the chunk decoder are constants. Keep changes to the chunk decoder in step with [its Rattle source](../http/chunked/src/chunked.rt).

### HTTP/2 frames and windows

[The server](src/h2.rs) sets `max_concurrent_streams` to `MAX_STREAMS`, **not** the 100 in [`http2::conn::Config::default()`](../http2/src/conn.rs). It takes `max_frame_size`, `max_header_list_size` and `initial_window_size` from those defaults. To change them, set those fields where the server builds `Config` and rebuild. `serve` doesn't take a `Config`.

| What counts | Value in `serve` | Bounds and behavior |
|---|---|---|
| Incoming [frame](../http2/src/frame.rs) payload (`max_frame_size`) | 16,384 bytes, excluding the 9-byte frame header | Allowed setting: 16,384 to 16,777,215. Exceeding the configured size ends the connection with `FRAME_SIZE_ERROR`. Outgoing frames use the client's maximum, initially 16,384 |
| Encoded HEADERS and CONTINUATION block | 80 KiB (`max_header_list_size` + `max_frame_size`) | Over that: `GOAWAY` with `ENHANCE_YOUR_CALM` |
| Decoded [HPACK](../http2/src/hpack/block.rs) list (`max_header_list_size`) | 64 KiB per block, including pseudo-fields; name and value bytes plus 32 per field | Over that: `GOAWAY` with `COMPRESSION_ERROR`, not 431. Trailers are decoded separately and dropped |
| HPACK dynamic tables (`DEFAULT_TABLE_SIZE`) | 4,096 bytes each way | The client can lower the response encoder's limit. A request table update above the limit gives `COMPRESSION_ERROR` |
| Receive [windows](../http2/src/stream.rs) (`initial_window_size`) | 1 MiB per stream and for the connection, raised from 65,535 bytes with `WINDOW_UPDATE` on the connection | `Config` accepts 65,535 to 2³¹ − 1 bytes. The server returns credit as it takes DATA, independently of `MAX_BODY` |
| Send windows | Initially 65,535 bytes each | DATA needs room in both windows. The client sets the initial stream window (0 to 2³¹ − 1) and sends `WINDOW_UPDATE`. Exceeding a receive window or growing a window past 2³¹ − 1 gives `FLOW_CONTROL_ERROR` |

### Timeouts and shutdown

`TIMEOUT` is 10 s. In async mode `AsyncConfig::timeout` defaults to `TIMEOUT` and replaces it for HTTP/1, not for drains or shutdown. These are I/O limits: they don't time a handler, its wait for a worker or the production of a piece. `handle` can't set socket timeouts on a caller's stream or interrupt a blocked read or write.

| Wait | Limit | At expiry |
|---|---|---|
| Non-raw transport setup (`HANDSHAKE_TIMEOUT`) | 10 s total, a separate deadline the transport must enforce | Close |
| HTTP/1 first byte, initially and between requests | `TIMEOUT` | Close |
| HTTP/1 head and body together | `TIMEOUT` from the first byte, or from starting a request already buffered. Progress doesn't restart it | Close |
| HTTP/1 write | `TIMEOUT` for a buffered answer, **per piece** for a streamed one (head with first piece). The 64 KiB slices of a blocking write (`WRITE_SLICE`) share its deadline | Close |
| HTTP/2 cleartext preface detection | `TIMEOUT` for the first byte, then `TIMEOUT` to finish or differ from the preface | Close |
| HTTP/2 connection since start or last answer | `TIMEOUT` with no open request, twice that (20 s) with requests in progress but no answer. PING doesn't restart it | `GOAWAY` `NO_ERROR` |
| HTTP/2 incomplete body | `TIMEOUT` from decoding the request headers, checked between turns of the connection loop | `RST_STREAM` `CANCEL` |
| HTTP/2 write | `TIMEOUT` per batch of frames, with at most 64 KiB of body (`PART`) per batch | Close |
| HTTP/2 wait for the client's windows | One allowance per answer, initially `TIMEOUT`. Sending data earns back 1 s per 4,096 bytes (`MIN_RATE`), up to `TIMEOUT`. A new piece doesn't reset it | Close |
| After `101` | No read timeout; writes keep the socket timeout. The new protocol can set both on [`Wire`](../http/src/response.rs) | Up to that protocol |

**Memory for request bodies.** A handler gets its body whole. Over HTTP/1 the bytes of a body beyond its first 1 MiB (`MAX_BODY`) count in one bound for the whole server, `Server::max_bodies`, 1 GiB unless set. They count while the body is read and until its handler returns.

| Served by | Connections | HTTP/1 bodies take at most | At the defaults | What to set |
|---|---|---|---|---|
| `serve` | 256 (`MAX_CONNECTIONS`, fixed) | `max_bodies` + 256 MiB | 1.25 GiB | `max_bodies` |
| `serve_async` | 10,000 (`AsyncConfig::max_connections`) | `max_bodies` + 10,000 MiB | about 10.8 GiB | `max_bodies` and `max_connections` |

A body that there is no room for is answered 503 with `Retry-After: 1`: it does not wait, and it gives back what it holds at once, so that the others can finish. One that is longer than `max_bodies`, or than `max_body`, is answered 413. With a 32 MiB limit, 64 uploads at once held 2 GiB before there was this bound, and about 1.1 GiB with it: 33 were served and 31 got 503. What a handler copies out of a body does not count.

**One address's share.** Alone, one address may take all of `max_bodies`: an idle server, or one behind a single proxy, never meets a share. While another address holds some of it, or was refused for lack of room in the last 5 seconds, a body that an address starts beside one it already holds is refused (503) once that address would hold more than half. The first body of an address is never held to the share, and a body that started before the other one came is not cut for it: so the other one gets room as those finish, not at once. An IPv6 address counts by its first 64 bits, as for `middleware`'s rate limit. So this is no defense against a client with many addresses, and two proxies in front of one server count as two clients. Nor does it give three clients a third each: two that keep sending large bodies can hold half each, and a third then gets room only when it is the first to ask after some came free.

**After a burst, on Linux.** The process may stay large when the work is done: the C library (glibc) keeps freed memory for each of the arenas it has made, up to eight times the number of cores, and `serve` has a thread for each connection. This is memory to be used again, not memory that is lost. On a 64-core machine, after TLS with uploads, downloads and broken connections side by side, an idle server held 350 to 1,800 MiB; with `MALLOC_ARENA_MAX=2` in its environment the same load left 35 to 110 MiB. Set it where memory is scarce, and measure what it costs in speed.

HTTP/2 does not count in `max_bodies`: it has a bound of its own, `MAX_ASYNC_BODIES` (64 MiB, or twice `max_body` if that is more), under `serve` as under `serve_async`.

After the last answer the server shuts down its write side, then reads and discards incoming bytes so a reset won't cost the client the answer ([RFC 9112 section 9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)).

| What waits | Limit | What happens |
|---|---|---|
| Drain after the last answer | 2 s (`DRAIN_TIME`) or 8 MiB (`MAX_DRAIN` = 8 × `MAX_BODY`; twice `Server::max_body` if that is more), whichever comes first | The connection keeps its place until the client closes or the drain ends |
| Drains of connections turned away with 503 | 64 at once (`MAX_DRAINS`), separate from the connection limit | With no place or no thread, `sweep` tries up to 16 nonblocking reads of 4 KiB each |
| [Clean stop](#stopping-cleanly) | Pass the grace period to `Stopper::stop` as a `Duration`; no default. A deadline beyond what the clock can represent means no deadline | Handshakes are cut at once. Idle connections check every 50 ms (`IDLE_TICK`); async tasks are woken. A drain gets at most one more tick once it sees the stop. At the deadline remaining connections, switched ones too, are cut and counted in `Report::cut_off` |
| Waking a blocking `accept` | 5 s (`WAKE_TIMEOUT`) per address | A wake attempt can outlast the grace period. If none connects and no connections remain open, the wait for the accept loop is capped at another 5 s and by the remaining grace period |

## HTTP/2

The same port speaks HTTP/2 with prior knowledge ([RFC 9113 section 3.3](https://www.rfc-editor.org/rfc/rfc9113#section-3.3)): a client that starts with the 24-byte preface `PRI * HTTP/2.0 ...` gets HTTP/2, and any other first bytes get HTTP/1.1 as before. Nothing is set up for it: `curl --http2-prior-knowledge http://127.0.0.1:8080/` works against any server built with `serve`. A handler is the same for both: it gets a `Call` with the same `Request` (`:method`, `:path` and `:authority` become the method, the path and query, and `Host`; several `cookie` fields become one; the version reads `(1, 1)`), and its `Response` is sent as HTTP/2 frames.

| What | How |
|---|---|
| Which version | The first 24 bytes. A byte that is not the preface's ends the look, so a short HTTP/1.1 request never waits. Only the whole preface makes it HTTP/2 |
| Streams | Received side by side but **answered one at a time**. A slow handler holds up the other streams of its connection and nobody else |
| Waiting for the client's window | The connection keeps reading: PING, WINDOW_UPDATE, a reset and new requests are seen at once. The [timeout](#timeouts-and-shutdown) limits waiting, not the length of an answer: a client reading steadily at 4 KiB a second can hold its connection for about 7 hours for 100 MiB |
| Malformed request (RFC 9113 sections 8.2, 8.3) | `RST_STREAM` `PROTOCOL_ERROR`, the handler never runs. Malformed is: a name or value that is not UTF-8 (a value in Latin-1, say, which RFC 9113 would let through as bytes), an upper-case name, a connection-specific field, `te` other than `trailers`, a pseudo-field late, twice or unknown, a missing `:method`, `:scheme` or `:path`, a `:path` that is not an absolute path, a NUL, CR or LF in a value or a blank at its ends, a bad `:authority`, a `host` that differs from it, a wrong `content-length` |
| `CONNECT` / too many fields / body too large | 501 / 431 / 413. If the client can still send a body after the answer, `RST_STREAM` `NO_ERROR` tells it to stop (section 8.1) |
| Streamed body that fails or is not as long as promised | `RST_STREAM` `INTERNAL_ERROR`, never `END_STREAM`: the client sees a cut body, never a wrong one that looks whole |
| `101`, or another status under 200 | 501: an interim answer can't be the last one, there is no upgrade in HTTP/2, and a WebSocket over it (RFC 8441) is not built |
| Handler panics | 500 on that stream; the connection goes on |
| Protocol error by the client | `GOAWAY` and the connection ends. Requests that had arrived but were not answered yet are dropped, so the stream named in `last_stream` may not have been answered |
| Stop | `GOAWAY` `NO_ERROR` once no requests remain in progress or queued for an answer; the deadline cuts what is left |

There is no `Upgrade: h2c` (RFC 9113 removed it), no server push (the connection tells the client `ENABLE_PUSH` 0), no WebSocket over HTTP/2 and no priorities (ignored, as RFC 9113 deprecates them). `Response::until_close` is sent as any streamed body and a response has no trailers.

## Many connections on a few threads

`serve` keeps a thread busy for each connection. That is simple and gives each handler a thread of its own, but a thread costs memory and time to switch, so a server that holds thousands of mostly idle keep-alive connections is better served by waiting for all of them in one place. `Server::serve_async` does that with the [`runtime`](../runtime/README.md) crate: a few event-loop threads, each running an executor that waits for the sockets of its share of the connections with one wait (`epoll` on Linux, `WSAPoll` on Windows, `poll(2)` elsewhere), so an idle connection is a small task and a socket, not a thread.

```rust
use server::{AsyncConfig, Server};

let server = Server::new(std::net::TcpListener::bind("127.0.0.1:8080")?)?;
let stopper = server.stopper();          // `stop` works as for `serve`
server.serve_async(router, AsyncConfig { loops: 2, workers: 8, ..AsyncConfig::default() })?;
```

`serve_async(listener, router)` is the same with the defaults and no way to stop it. `serve` stays what it is and is still the default: handlers are ordinary blocking code, and with a thread each, one that waits for a database or for another request cannot hold up the rest. A thread whose connection has ended waits up to a second for the next one, and serves it; a thread that caught a panic, or that a `101` gave to the program, ends instead. What a handler keeps in thread locals therefore stays for the next connection, as it does in `serve_async`, whose workers live long: never rely on the end of a thread to forget something. Use `serve_async` for a server with many connections and handlers that are quick.

| Case | What happens |
|---|---|
| Threads | `loops + workers` (and 4 handshake threads with a `Session`, or `loops` if that is more), from the start, whatever the number of connections (`Stopper::async_threads` says how many; the test counts the threads of the process). See [connection limits](#connections) |
| A handler | Runs on a worker, never on a loop, so a handler that waits does not keep another connection from being read, answered or timed out. At most `workers` handlers run at the same time; the other requests wait their turn. A handler that waits for another request's handler to finish needs more workers than it has waiting |
| A streamed answer | Each piece is made on a worker and written by the loop as the client takes it |
| HTTP/1 | The same bytes in both modes (the tests ask the thread mode and this one for each request and compare), with the same rules for `100 Continue`, keep-alive and `Connection: close` |
| A `101` | The head is written and the socket is given to `then` on a thread of its own, since it runs blocking code for as long as it likes. Such threads are counted in `async_threads` and bounded by `MAX_UPGRADED`, like the connections |
| A stop | As for `serve`, except that a connection that waits for a request is closed at once, not within `IDLE_TICK`: its task is woken, so nothing looks at a flag every 50 ms |
| `accept` fails | The [retry limit](#connections) applies to each loop. A loop that reaches it takes no more connections, and the others go on. `serve_async` returns the first such error only when no loop accepts any more, even if a `stop` is what ended the last ones, and it does not wait for the connections that are still open. There is no thread to start for an ordinary connection |
| HTTP/2 | Only when a `Session` says that the set-up agreed on it (ALPN `h2` over TLS): then it is served as below. Without one the 24-byte preface of HTTP/2 with prior knowledge is not an HTTP/1.1 request, so it gets `400` and the connection is closed, and no handler runs. Use `serve` for HTTP/2 in cleartext |
| A transport that is not `Plain` | Served when it gives a `Session` (`Transport::session`): the protocol as bytes in and bytes out, with no socket and no clock. [`https`](../https/README.md) does. Any other one gets `InvalidInput`; use `serve` |
| A handshake | Within `HANDSHAKE_TIMEOUT` and the timeout; its `receive` runs on one of the handshake threads, so that it neither holds a loop nor waits behind the handlers. At most `MAX_ASYNC_HANDSHAKES` (1024) at once, far above `serve`'s `MAX_HANDSHAKES`, since here none holds a thread; one more is closed and counted. A stop cuts them at once |
| The end of a session | `close` after a whole answer or an idle end (TLS: `close_notify`), `abort` after a cut answer or a failure (an error alert), written within a second. A connection turned away is closed with no answer |

## Switching protocols

A handler that answers `101` with `Response::switching(then)` (a WebSocket handshake, say) gets the stream (a `Box<dyn http::response::Wire>`: `Read + Write + Send` and the two timeouts; the socket itself on plain HTTP, the TLS stream over HTTPS): the server writes the head, then calls `then(stream, early)` on the connection's thread, where `early` are the bytes the client sent after its request. The connection is closed when `then` returns, and a panic in it is caught. A switch is refused, with `Connection: close`, when it cannot be served: `501` from `handle` (no socket to give), `503` when the connection is closing anyway (`Connection: close`, HTTP/1.0, the last allowed request, a stop), for `HEAD` or at the [switched connection limit](#connections).

## Stopping cleanly

```rust
let server = server::Server::new(listener)?;
let stopper = server.stopper();          // Clone, Send, Sync: hand it to any thread
std::thread::spawn(move || {
    // when your program decides to stop:
    let report = stopper.stop(std::time::Duration::from_secs(10));
    eprintln!("{} connection(s) cut off", report.cut_off);
});
server.serve(router)?;                   // returns once the stop is done
```

`serve(listener, router)` is the same server that nobody can stop.

| At the stop | What happens |
|---|---|
| New connection | Refused: the listener is closed, the system turns it away |
| Connection waiting for a request | The thread checks the flag on each idle tick; async tasks are woken directly |
| HTTP/1 request being read or answered | Finished; the answer says `Connection: close`. Requests pipelined behind it are not started |
| Answered, and waiting for the client to close | The [drain is shortened](#timeouts-and-shutdown), or cut off at the deadline |
| Still open at the deadline | Cut off, and counted in `Report::cut_off`. A handler may keep running; exit the program after `serve` returns |

`accept` is woken by a connection to the listener's own address, so there is no busy waiting (the loops of `serve_async` are woken directly, with no connection). For a listener on `0.0.0.0` or `::` that is loopback; if nothing can connect there, `Report::woken` is false and the loop ends at the next connection from anyone. A full connection limit does not block it. A request still in transit at the very moment of the stop may be dropped.

A service is asked to stop by its platform: `SIGTERM` from Docker, Kubernetes, Cloud Run and systemd, Ctrl-C in a terminal, the console's events on Windows. `hold_stop` holds that request back (call it first in `main`, before any thread; it is `runtime::stop`), and `Stopper::stop_after` does the rest in order: waits for it, lets you fail the readiness check, serves for a drain time, then stops with a deadline.

```rust
let stop = server::hold_stop()?;         // first
let server = server::Server::new(listener)?;
let stopper = server.stopper();
let end = std::thread::spawn(move || stopper.stop_after(
    || stop.wait(), Duration::from_secs(3), Duration::from_secs(5), || shutdown.begin()));
server.serve(router)?;
let _ = end.join();                      // `serve` returns without an error only after the stop
```

A handler that runs for long, and one that has [switched protocols](#switching-protocols), has to look for the stop itself. Give it a clone of the stopper, taken before `serve`: `stopper.is_stopping()` is true from `stop` on. With `stop_after` that is after the drain time; its last argument runs when the drain begins.

```rust
let watch = server.stopper();            // moved into the handler
while !watch.is_stopping() { /* one piece of the work */ }
```

## Transports

`Server` is plain HTTP. `Server::with_transport(listener, transport)` serves another way of turning a socket into a stream, a type that implements `Transport` ([`https`](../https/README.md) has the one for TLS); the accept loop, the limits, the timeouts and `stop` are the same code for all of them.

```rust
pub trait Transport: Send + Sync + 'static {
    type Stream: Wire + 'static; // http::response::Wire: Read + Write + Send + the two timeouts of the socket under it
    const RAW: bool;
    fn accept(&self, socket: &Arc<TcpStream>, deadline: Instant) -> io::Result<Self::Stream>;
    fn is_secure(&self) -> bool;
    fn speaks_http2(&self, stream: &Self::Stream) -> bool { false } // a default
    fn cut(&self, stream: &mut Self::Stream) {} // a default
}
```

`accept` runs on the connection's own thread before its first request. A transport that is `RAW` (`Plain`) has nothing to do there, and nothing below applies to it: it behaves as before. For any other:

| Case | What happens |
|---|---|
| `accept` takes longer than `HANDSHAKE_TIMEOUT` (10 s) in total | It is given the `deadline` and must fail with `TimedOut` by then; the connection is closed |
| `accept` returns an error or panics | The connection is closed with no answer from the server (the transport sends what its protocol says first), and counted in `Stopper::handshakes().failed` |
| `MAX_HANDSHAKES` (64) connections are in `accept` already | The new one is closed at once, with no bytes, and counted in `handshakes().refused`. The client sees its handshake end as a reset or an end of file (the `client` crate says `connection reset`, or `TLS: the connection ended without a close_notify`), so many clients that connect at the same moment can meet this. No request has gone out by then: it can try again. Established connections keep their places, and a slow client can hold only these 64 of the 256 of `MAX_CONNECTIONS`; a client that reconnects without end holds them for as long as it does, so a public server also wants a proxy or a limit per address |
| A `stop` while connections are in `accept` | They are cut at once (they have no request to finish) |
| `MAX_CONNECTIONS` reached | The new connection is closed with no answer (a raw transport answers 503, as before) |
| A streamed HTTP/1 answer stops short, or the connection ends with an I/O error | The server calls `cut`, then shuts down the write side and only then drops the stream. TLS sends an error alert there, so that the client does not take the answer for a whole one |
| A `101` | Works as on plain HTTP: `then` gets the transport's stream as a `Box<dyn Wire>`, and the server takes the read timeout off it (a TLS stream keeps what it has read and what it has not yet written, so the new protocol sees a stream of bytes) |

`Server::is_secure()` says what `Transport::is_secure` says; the server does nothing with it. A program that sets `Secure` on cookies or redirects to `https://` asks it. `Call` is unchanged.

### HTTP/2 over TLS

A transport that has agreed on HTTP/2 by other means than the first bytes says so in `Transport::speaks_http2`, which is asked once per connection, after `accept`, with the stream it made. For TLS that is ALPN `h2` ([`https`](../https/README.md) says it when `h2` was chosen). Then the server runs HTTP/2 on the stream at once: it does not look for the preface to decide (RFC 9113 section 3.3 says that HTTP/2 over TLS must use ALPN, and the look is for cleartext, so a transport that is not `RAW` never has it), and the preface must be the first bytes that the client sends (section 3.4). A client that sends something else, HTTP/1.1 text for example, gets no HTTP/1.1 answer and the connection ends. The handlers, the limits and the table above are the same as for prior knowledge, and the default answer is `false`: HTTP/1.1. The method is the one new public name; the `h2` module stays private.

## HTTPS

There is no TLS in this crate: it stays small, and a plain-HTTP program does not build or link the crypto. [`https`](../https/README.md) serves the same routes over TLS 1.3 (`https::serve(listener, router, tls)`), as a `Transport` (see above). It is tested and not proved and has had no outside review, so until it has ([the plan](../../rfcs/0000-https.md), [#35](https://github.com/rattle-foundation/rattle/issues/35)) put a reverse proxy in front of a public server that ends TLS: Caddy, nginx, or the load balancer of your cloud provider.

- **Bind to an address that only the proxy can reach**: `127.0.0.1`, or a private network. Never a public address. Whoever reaches this server directly sends passwords and cookies in the clear.
- **Let the proxy redirect `http://` to `https://`, and turn on HSTS there** (`Strict-Transport-Security`), so that a browser doesn't try plain HTTP again.
- **The peer's address is the proxy's.** A client can send `X-Forwarded-For` too, so believe such a header only if your proxy overwrites it.
- **Don't write TLS, key exchange or signatures in an app.**

With [Caddy](https://github.com/caddyserver/caddy), which gets and renews the certificate by itself, the whole configuration is:

```
app.example.com {
	header Strict-Transport-Security "max-age=31536000"
	reverse_proxy 127.0.0.1:8080
}
```

## Running and updating behind a proxy

Use two private addresses on the same machine, for example `127.0.0.1:8080` and
`127.0.0.1:8081`. Only the proxy listens on public ports. A local process can reach
loopback too: keep the stop control on a private pipe, not on a public route.
Run each service under its own unprivileged account. Budget for both copies during
the change, including [open connections](#connections) and database pools.

For nginx, keep the active `proxy_pass http://127.0.0.1:8080;` in `current.conf`
beside `nginx.conf`. An example inside `http`:

```nginx
log_format service '$pid $request_id $request_method $status $request_time '
                   '$upstream_addr $upstream_status $upstream_response_time';
server {
    listen 443 ssl;
    server_name app.example.com;
    ssl_certificate     /etc/ssl/app/fullchain.pem;
    ssl_certificate_key /etc/ssl/app/key.pem;
    access_log /var/log/nginx/service.log service;
    location / {
        proxy_set_header Host $host;
        proxy_set_header X-Request-ID $request_id;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_next_upstream off;
        include current.conf;
    }
}
```

Provision the certificate for the public name. Keep its key readable only by the
proxy, out of the application and repository. On renewal, check the configuration,
reload the proxy and verify the name, chain and expiry from a client. Alert before
expiry. Keep the previous working pair until that check passes. Caddy can do the
renewal itself. Don't log tokens, request bodies or query strings. Correlate the
proxy's request ID with application logs, including the build ID and errors; watch
upstream response times, 5xx, open files and memory across the change.

1. Leave the old process serving. Start the new one on the other address. Check
   readiness directly: return a build ID only when dependencies are usable. Both
   versions must understand the data format during the overlap and rollback.
2. Save the old include. Replace it by rename on the same filesystem, check the
   configuration and gracefully reload nginx. Serialize reloads, including renewals.
   If the check fails, restore the include. If the new version fails after reload,
   restore it, reload again and drain the unsuccessful generation the same way.
3. Open a **new** HTTPS connection and check the build ID. This checks the switch,
   not the drain: an old nginx worker can still be reading a body before it even
   connects to the old server. Wait for **all** previous workers to exit. Track
   their process identities before reloading. Set a policy for long streams and
   upgraded connections: a forced deadline can interrupt them.
4. Tell the old process to [stop](#stopping-cleanly). Wait for `serve` to return
   and inspect `Report`: `woken` should be true and `cut_off` zero. A signal sent
   instead of `stop` is not a drain. Keep the old binary for rollback. Never
   blindly replay a write whose response was lost; deduplication is a separate
   application guarantee.

Rehearse this locally with `python3 -B stack/server/clients/test.py --update`.
It needs Linux with `pidfd_open`, Python 3.11+, rustc, nginx with SSL, OpenSSL, NSS
`certutil` and curl. It uses a temporary CA, two real servers and an unprivileged
nginx. It switches, rolls back, then switches while the old handler holds a POST.
The test checks the response body, the upstream and status in the access log,
worker exit and both drain reports. It does not cover a crashed proxy or a
database migration.

## Under load

[LOAD.md](LOAD.md) has requests a second and latency percentiles under [`load`](../load/README.md), with and without kept connections, next to nginx on the same machine, and a soak of 30 minutes.

## Tests

The [server tests](src/tests.rs) use an in-memory pipe (a byte at a time and all at once) and real loopback sockets. There are separate tests for [async mode](src/tests/asynch.rs), [drains](src/tests/drain.rs) and [transports](src/tests/transport.rs). The transport tests use a small greeting protocol that can be left half done.

```sh
stack/test.sh server
python3 -B stack/server/h2-curl.py PROGRAM  # against curl --http2-prior-knowledge, if curl has HTTP/2
python3 -B stack/server/clients/test.py
python3 -B stack/server/running.py         # runs the commands of RUNNING.md, on Linux with nginx
```

`clients/test.py` builds [a small server](clients/routes.rs) with `rustc` and sends the same nine requests from curl and headless Chrome or Chromium (`CHROME` picks the executable). It uses plain HTTP on loopback, first directly and then through a temporary nginx if `nginx` is on `PATH`. The proxy check needs nginx 1.19.5 or newer for `-e stderr`. It also runs the cases directly over HTTP/2 if curl supports it. This check is separate from `test.sh`.

For HTTPS on Linux, run `python3 -B stack/server/clients/test.py --https`. This needs OpenSSL, NSS `certutil` (`libnss3-tools` on Debian, `nss-tools` on Fedora), curl with HTTP/2, and nginx 1.25.1 or newer with SSL and HTTP/2. Nothing is skipped in this mode.

Both clients send all nine requests over HTTP/1.1 and HTTP/2, directly to [`https`](../https/README.md) and through nginx. The check reads the protocol of each response, so falling back to HTTP/1.1 is not a pass for HTTP/2. The proxy uses HTTP/1.1 over TLS to the server and verifies its certificate. A temporary CA signs a certificate for `localhost` only. Chrome uses a temporary home and trust database, and both clients must refuse the certificate for `127.0.0.1`. No system trust settings change.

#### HTTP/2 in the async mode

One task owns the connection, and the handlers run on the workers: a slow handler or a slow streamed body does not delay the other streams, and the DATA of the answers that are ready takes turns, a frame of 16 KiB each. The requests get the same answers as from `serve`. The bounds:

| | |
|---|---|
| Handlers and body pieces of one connection at the workers | `MAX_ASYNC_HANDLERS` (4), also counting those whose stream the client has reset. A connection that has ended keeps its place among `max_connections` until they are done |
| Resets | A client that has `MAX_ASYNC_RESETS` (100) more streams reset than answered gets `GOAWAY` `ENHANCE_YOUR_CALM` |
| Request bodies of all connections | `MAX_ASYNC_BODIES` (64 MiB). One address (of IPv6, its first 64 bits) may hold as much as is still free, so half of it at most when it is alone; behind a proxy all requests have one address and so at most 32 MiB. A request that would pass that is reset with `REFUSED_STREAM` |
| Every answer waiting for a window | Twice the timeout in all, which only data that goes out gives back; then `GOAWAY` `ENHANCE_YOUR_CALM` |
| What waits to be written | Nothing more is read until it is written, within the timeout, so a client that does not read cannot pile up answers to its `PING`s |
| A window that stays shut | The stream is reset with `CANCEL` when the client's window has been shut for the time it earned (as in `serve`); the other streams go on |
| A stop | `GOAWAY`, what is running is finished, and new requests are refused |

Tested in `src/tests/h2_async.rs`.

The HTTP/2 cases (`src/tests/h2.rs`; the last four use a transport that says `speaks_http2`, with and without HTTP/2, an HTTP/1.1 request sent to the one that does, and a client that still sends when that one gives its connection up) send raw bytes (preface, SETTINGS, HEADERS, DATA) and read the frames that come back with a client's HPACK decoder: a GET, a body in two frames, two streams on one connection in both orders, each malformed request above, a body over the limit, the errors, streamed bodies, a stop, the timeouts, a response that waits for the client's window over a real socket, and an HTTP/1.1 client and an HTTP/2 client on one port. `h2-curl.py` starts a program built with `serve` (the `notes` example) and asks it for `/health` and a page over HTTP/2 with curl; it is not part of `test.sh`, and says so when curl has no HTTP/2.
