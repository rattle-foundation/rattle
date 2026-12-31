# client

An HTTP/1.1 client for the Rattle back end, on `std::net`: it connects, writes one request and reads the answer. Every decision lives in pure modules with no I/O (`url`, `request`, `response`, `cookie`), so they can be proved; what remains in `lib.rs` is a small amount of trusted I/O. Tracking: [#35](https://github.com/rattle-foundation/rattle/issues/35).

## A first request

First start the program of [A first server](../server/README.md#a-first-server) and leave it running. Then, in a second terminal, in the folder where you cloned:

```sh
cargo rattle new fetch
cd fetch
cargo rattle add --path ../rattle/stack/client
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use client::{request::Request, send, Options};

#[unconfined]
fn main() -> Result<(), client::Error> {
    let request = Request::new("GET", "http://127.0.0.1:8080/hello/world")?;
    let answer = send(&request, &Options::default())?;
    println!("{} {}", answer.status, String::from_utf8_lossy(&answer.body));
    Ok(())
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
200 hello, world
```

## HTTP and HTTPS

`http://` is plain: use it for services on a private network, never across the internet. **`https://` and `wss://` are TLS 1.3 ([#35](https://github.com/rattle-foundation/rattle/issues/35)) and need `Options.tls`, the roots to trust** (DER certificates, `client::Roots`). Without them the URL is refused with `BadUrl` before any connection is made: there is no way to ask for no check, and nothing is downgraded to plain. The server's certificate must chain to one of the roots, be for the host of the URL (the name that is checked, as written there), and be valid now (the system clock, read once for each handshake). The server's certificate comes first in the chain. The others may come in any order, because `x509::verify` builds the path. **This code has had no outside review** (see `tls` and `x509`). The client offers ChaCha20-Poly1305 and AES-128-GCM, with X25519MLKEM768, X25519 or P-256 key exchange (the first protects recorded traffic against a later quantum computer; certificates stay classical), so a server that takes only AES-256-GCM cannot be reached yet.

```rust
use client::{request::Request, send, Options, Roots};

let mut roots = Roots::new();
roots.add_der(&std::fs::read("ca.der")?)?;
let options = Options { tls: Some(std::sync::Arc::new(roots)), ..Options::default() };
let answer = send(&Request::new("GET", "https://example.com/")?, &options)?;
```

`add_der` takes one certificate in DER, not the text of a PEM file. For a PEM file, such as the `ca.pem` that `openssl` writes:

```rust
let roots = Roots::from_pem(&std::fs::read_to_string("ca.pem")?)?;
```

It takes every `CERTIFICATE` block and is all or nothing: a file with no certificate, or with one that cannot be read, is an error.

A failed handshake is `Error::Tls(..)`, whose text says what to fix: the certificate is not valid for the name that was asked for, a certificate in the chain has expired or is not valid yet, the certificate has no path to a trusted root, an alert of the server's. A connection that ends **without `close_notify`** is `Error::Tls(Truncated)` (from `open`, a body that is read later gives an `io::Error` of kind `UnexpectedEof` that says so), also when it ends after the last byte of a body that has no length: the answer might have been cut, and a cut cannot be told from an end otherwise.

```rust
use client::{request::Request, send, Options};

let request = Request::new("POST", "http://10.0.0.5:8080/notes")?
    .header("Content-Type", "application/json")?
    .body(br#"{"text":"hi"}"#);
let answer = send(&request, &Options::default())?;
println!("{} {}", answer.status, String::from_utf8_lossy(&answer.body));
```

| Part | What it does |
|---|---|
| `Url::parse` | `http://` and `https://` (`secure`). A host name, a dotted IPv4 address or `[IPv6]` (a host that ends in a number, such as `0x7f.1`, `127.1` or `1.2.3.`, is refused unless it is a dotted IPv4 address, so that the host that a caller sees is the one that is dialed), and a port (default 80, 443 for `https`). `user@host` is refused, the fragment is dropped, an empty path becomes `/` |
| `Url::join` | Reads a reference, such as the `Location` of a redirect, at a URL (RFC 3986 section 5.2): a whole URL, `//host/path`, `/path`, `../path` or `?query`. The answer obeys the rules of `Url::parse`, and `to_string` gives the text that `Request::new` takes |
| `Request` | `new(method, url)` takes `GET`, `HEAD`, `POST` or any other token. `header` and `body` add your own fields and body. `expect_continue()` opts into `Expect: 100-continue`. `Host`, `Content-Length`, `Transfer-Encoding` and `Connection` are written by the client and refused if you set them; a method, name or value that could split the request is refused when you give it |
| `send` | One request for each connection, always `Connection: close`. Skips up to 8 `1xx` answers and returns the final one. A 4xx or 5xx is an answer, not an error, also when it comes before the server has read the whole body A request with `expect_continue()` sends `Expect: 100-continue` (RFC 9110 section 10.1.1): the head goes first, the client waits for `100 Continue` with a short deadline (never past `timeout`), then sends the body. A final status instead of `100` (a `401` or `417` say) is returned without the body being sent; other `1xx` answers are skipped; if no answer arrives in time the body is sent anyway |
| `send_via` / `open_via` | Like `send` and `open`, but through a forward proxy (`proxy::Proxy`): connects to the proxy and writes the target in absolute-form (RFC 9112 section 3.2.2), with the `Host` of the target. For `https://` and `Options.tls`, asks the proxy for a tunnel with `CONNECT` and runs TLS inside it (an answer that is not 2xx is `Error::Tunnel(status)`). `Proxy-Authorization` goes to the proxy only, when the proxy has one |
| `proxy::Proxy` | A forward proxy: `Proxy::new("host:port")` (the address may carry an `http://` prefix, the form `http_proxy` commonly holds; or `Proxy::with_authorization` for a `Proxy-Authorization` value, refused when it holds a control byte other than TAB or DEL; the fields are private, read through `host()`, `port()` and `authorization()`). `proxy::from_env(url)` reads `http_proxy` (`https_proxy` for an `https://` URL) and `no_proxy` only when asked, matching the names exactly; `HTTP_PROXY` (uppercase) is ignored, because a CGI script could set it from a request header. An `http_proxy` address that does not parse means no proxy applies; a `user:password@` before the host (percent-encoded, as in a URL) is sent to the proxy as a `Basic` `Proxy-Authorization`; a plain `no_proxy` entry names the host exactly, and a leading dot (`.example.com`, or `*.example.com`) names that domain and its subdomains, and an IPv6 address is written in brackets (`[::1]`), an entry may end in `:port` to name that port of the host only |
| `open` | Like `send`, but gives the head once it is read and a `Body` to read as it arrives (a stream of events). Connecting, writing and the head share the timeout; then each read waits at most the timeout, so a stream lasts while data keeps coming. A body with a length ends there, and a close before it is an `UnexpectedEof` error; a chunked answer is refused |
| `pool::Pool` | A pool of idle connections. `send` takes `&self`, so any number of threads can share one pool; it takes an idle connection to the host when it has one and puts it back when the answer was read whole, is HTTP/1.1 (an HTTP/1.0 answer is never kept), neither side said `close`, no byte came after the end of the answer, and the body did not end at the connection close (RFC 9112 section 9.3); a write that failed, or a request that carried a body with an error answer, is not pooled, because the server may not have read the whole request. An idle connection is peeked before reuse without blocking: any byte waiting or an end of file means it is dropped and a fresh one is taken. Limits: `per_host` idle connections to one host (compared case-insensitively, an IPv6 address in any text form; a host at its limit gives up its longest-idle connection and keeps the new one), `total` in all (when full, the connection that has been idle longest is dropped and the new one is kept), and an `idle` time after which an idle connection is dropped, counted from when it was returned and measured against a clock that is passed in. A request that fails because a reused connection died before any byte of the answer is retried once on a fresh connection, only for an idempotent method (RFC 9110 section 9.2.2). Only a connection of the same scheme, host, port and, for `https://`, the same roots (`Options.tls`, compared by content) is given to a request: a plain connection is never handed to an `https://` request, nor one checked against other roots. A connection whose secure channel failed, was cut without `close_notify` or has bytes waiting is dropped, never put back. A request with `expect_continue()` waits for `100 Continue` on a pooled connection as `send` does, and the connection goes back only when the body was sent: after a final status that came instead of `100` the server may still wait for the body, so it is dropped |
| `websocket::connect`, `connect_secure` | Neither offers `permessage-deflate` (`ws::handshake::Opening::with_deflate` does, for a handshake you make yourself). `connect` opens a WebSocket to a `ws://` (or `http://`) URL and refuses `wss://` (the socket is over a `Box<dyn http::response::Wire>`, as a server route's is); `connect_secure` does the same over TLS for a `wss://` (or `https://`) URL, with `Options.tls`, and refuses `ws://`: neither one can turn into the other. The TLS handshake shares the timeout; after it the stream touches no timeout, so set one on `socket.get_ref().get_ref()` to wait less. The handshake shares the timeout; an answer that is not the server's `101` for our own key is `Malformed`. Gives a `ws::blocking::Socket` and the subprotocol chosen. The key and each frame's mask come from a `RandomState` keyed by the system, new for each connection. Messages are limited to `max_body` |
| `cookie::Jar` | Off unless the caller creates one. `store(host, target, secure, now, fields)` stores the `Set-Cookie` fields of an answer; `cookie_header(host, target, secure, now)` gives the `Cookie` field for a later request to a matching host and path. The storage model follows RFC 6265bis: a cookie without `Domain` goes only to the exact host that set it; `Domain` must domain-match the request host (5.1.3), an IP host cannot have one, and a single label such as `com` or a name that ends in a dot is refused. **There is no public suffix list**: `Domain=co.uk` or `Domain=github.io` is accepted and the cookie then goes to every host under it, so use the jar only with hosts you trust; the path matches as 5.1.4 says, with the default path taken from the request path; `Secure` is stored only from an `https` answer and sent only over `https`, and an `http` answer cannot replace, delete or evict it; the `__Secure-` and `__Host-` name prefixes are enforced; `Max-Age` wins over `Expires` against the caller's clock, and a non-positive `Max-Age` deletes the cookie; the per-host and total limits evict the oldest cookies, those that are not `Secure` first; cookies are sent longest path first, then earliest creation. A field whose name is not a token, or whose value is not cookie octets (no space, comma or backslash, quotes only around the whole), is dropped; browsers keep many of these, and some servers send them |
| `Error` | `BadUrl`, `BadRequest`, `Connect` (no address for the host, which is `NotFound`, or no connection), `Timeout`, `Io` (the connection failed later), `Malformed` (not an answer, or cut short), `Tunnel` (a proxy refused `CONNECT`), `TooLarge` and `Tls` (the handshake or the secure channel failed, or ended without `close_notify`). It is a `std::error::Error`, with a text for the log |

The head of an answer has to be UTF-8, as that of a request in `http`: one with, say, a file name in Latin-1 in `Content-Disposition` is `Malformed`.

The body ends where RFC 9112 section 6.3 says: none for HEAD, 204 and 304; chunked (decoded by `http::chunked`, the decoder the server uses: sizes checked for overflow, extensions ignored, trailers read and dropped, a bare LF refused); `Content-Length`; otherwise when the server closes. A `Content-Length` beside `Transfer-Encoding`, two different ones and any transfer coding but plain `chunked` are refused. A body that ends before its length is an error, never a short answer.

`Options` (every field can be changed; it is `Clone` and no longer `Copy`, since `tls` holds the roots): `timeout` 30 s for the whole exchange, looking up the host and the TLS handshake included, so a server that sends a byte now and then cannot hold the caller (where a host has several addresses, each is tried for its share of the time that is left, two seconds at least, so one that never answers leaves time for the next; with two seconds or less in all there is none left); `max_head` 16 KiB (also the limit of a chunk size line and of the trailer section); `max_headers` 100 (also the most trailer fields); `max_body` 10 MiB; `tls` none (no `https://` and no `wss://`). One limit is not an option: size lines may add up to at most 16 KiB beyond 16 bytes a chunk and two for each byte of data, so a body of one byte chunks in long lines is refused as too large (`http::chunked::MAX_EXCESS`). A refused body may have cost up to one read buffer (8 KiB) more than `max_body` from the socket.

A server that closes before it has read everything you sent resets the connection, and what it had not yet sent is lost on any system. Windows also drops what had arrived but was not read yet (macOS can too), so there you may get a connection error instead of the 413, or instead of a WebSocket's last message.

`Url` reads by RFC 3986, not by the URL standard of browsers: a `\` is an ordinary byte, where a browser reads `/`, and `%2e` is no dot segment. So `join` does not tell where a browser would go with a text that somebody else wrote.

Redirects are not followed: the 3xx answer is returned, because a client that follows blindly can be sent to a place (another host, an internal address) the caller never named. To follow one, join its `Location` to the URL of the request, and check where it leads:

```rust
let answer = send(&request, &options)?;
if let Some(location) = answer.header("Location") {
    let next = request.url().join(location)?;
    if (&next.host, next.port, next.secure) == (&request.url().host, request.url().port, request.url().secure) {
        let answer = send(&Request::new("GET", &next.to_string())?, &options)?;
    }
}
```

```rust
use client::pool::{Limits, Pool};
use client::{request::Request, Options};

let pool = Pool::new(Limits::default());
let request = Request::new("GET", "http://10.0.0.5:8080/notes")?;
let answer = pool.send(&request, &Options::default())?;
```

A forward proxy (RFC 9110 section 7.6) is given by the caller: `Proxy::new("host:port")` names the proxy, and `send_via` or `open_via` connect to it and write the target in absolute-form (`GET http://example.com/path HTTP/1.1`), with the `Host` of the target. `Proxy-Authorization` is sent to the proxy only, and only when the proxy was given one with `Proxy::with_authorization`; the field is refused as a direct header, so it is never sent to a target without a proxy. It crosses the network to the proxy in clear text, like everything this client sends. No environment variable is read unless the caller asks: `proxy::from_env(url)` reads `http_proxy`, or `https_proxy` for an `https://` URL, and `no_proxy`, matching the names exactly (the system lookup of a name ignores case on Windows), and ignores `HTTP_PROXY` (uppercase), which a CGI script could set from the `Proxy:` header of a request.

An `https://` URL goes through a tunnel (RFC 9110 section 9.3.6): the client sends `CONNECT host:port` to the proxy, with its `Proxy-Authorization`, and after a 2xx answer runs TLS with the server inside that connection, so the certificate is checked against the name of the URL and the proxy sees neither the request nor the answer. Nothing of the proxy is written inside the tunnel. Another answer is `Error::Tunnel(status)`, and its body is not read. `Pool::send_via` keeps a connection for its target and its proxy, and for no other.

Not here yet: the system's roots, the `TLS_AES_256_GCM_SHA384` suite for servers that take only that one, a request body that streams, a proxy that is itself reached over TLS, or a proxy for `wss://` and `ws://`.

```sh
stack/test.sh client
```

## Fuzzing

```sh
sh fuzz/run.sh url 1200   # or cookie; from this folder
```

Two libFuzzer targets, built with rustc and linked with the libFuzzer of clang (no crate).

| Target | Reads | Checks, besides the absence of a panic |
|---|---|---|
| `url` | any UTF-8 as a URL, and a reference read at it | the target holds no byte that could end or split the request line and the port is one that was read; a URL read, written out and read again is the same URL, the one a reference gives included |
| `cookie` | any bytes as `Set-Cookie` fields | the jar stays within its limits; every cookie it keeps is sent to the host and the path it was set for; an answer over plain `http` stores no `Secure` cookie and takes none that is already there |

**First run:** AlxcBTW, on Linux at `8e5bb81b4` with clang 21, ten minutes each on one core: `url` 214,257,981 inputs, `cookie` 20,222,546 inputs, nothing found.
