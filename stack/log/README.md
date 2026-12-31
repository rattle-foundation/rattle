# log

Structured logs for the Rattle back end: one JSON object for each line, a sink that many threads write to, and one line for each request. Built on `json` (every line is written by its encoder). Tracking: [#35](https://github.com/rattle-foundation/rattle/issues/35).

## A first line

One line of JSON for each event. A `Secret` is never written. With `cargo rattle` installed, take the source of `log`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/log
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use log::{field, Level, Logger, Secret, Sink};

#[unconfined]
fn main() {
    let logger = Logger::new(Sink::stdout(), Level::Info);
    logger.log(Level::Debug, "not written: below Info", Vec::new);
    logger.log(Level::Info, "listening", || vec![field("port", 8080), field("token", Secret("abc"))]);
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
{"time":"2026-12-29T12:00:00.000Z","level":"info","msg":"listening","port":8080,"token":"[hidden]"}
```

The time is that of your run.

## More

```rust
use log::{field, Ctx, Level, Logger, Requests, Routed, Secret, Sink};
use server::Call;

let logger = Logger::new(Sink::stderr(), Level::Info);
logger.log(Level::Info, "listening", || vec![field("port", 8080), field("token", Secret("abc"))]);
// {"time":"2026-12-20T09:30:00.125Z","level":"info","msg":"listening","port":8080,"token":"[hidden]"}

// One line for each request, and the request id in every line the handler writes:
let requests = Requests::new(logger.clone(), |bytes: &mut [u8]| fill_with_random(bytes));
let router = requests.route(Router::new(), "GET", "/users/:id", Box::new(|call: &Call, ctx: &Ctx| {
    ctx.logger.log(Level::Info, "lookup", || vec![field("id", call.param("id").unwrap_or_default())]);
    Response::text(200, "ok")
}) as Routed);
// {"time":"...","level":"info","msg":"request","request_id":"0102030405060708","trace_id":"0af7651916cd43dd8448eb211c80319c","span_id":"00f067aa0ba902b7","method":"GET","route":"/users/:id","status":200,"duration_ms":0.3}
```

| Rule | Why |
|---|---|
| `time` is RFC 3339 in UTC with milliseconds, worked out from `SystemTime` with no library | Right on every day from year 0000 to 9999, rounded down before 1970; a time the format cannot write is held at its end |
| Nothing from a request can end a line, start another or reach a terminal | The encoder escapes controls below U+0020; `log` also escapes DEL, C1 (the one-byte CSI), U+2028/2029 and bidirectional marks (CWE-117). The data is the same after `json::decode` |
| A key already in the line gets `_` added (after eight of them, `_` and a number) | A field called `level` or `msg` cannot forge or repeat the real one, so every line is valid for `json::decode`, which refuses a key twice |
| A `Secret` value, and a field named `authorization`, `cookie`, `set-cookie`, `password`, `passwd`, `secret`, `token`, `api_key` or `apikey` (any case), is written as `[hidden]` | This is all it does. It does not find secrets: not in a message, not in a plain field of another name (add names with `hiding`), not in a string that was copied before it was wrapped |
| A level below the minimum writes nothing and never runs the closure that makes its fields | A debug line costs a comparison when debug is off |
| A whole number over 2^53 - 1 is written as a string | JSON readers keep numbers as `f64` and would round it |
| One `write_all` of the whole line under a lock | Lines of many threads are never mixed (inside one process) |
| A write that fails or panics loses that line, counted in `Sink::lost`, and never reaches the caller | A full disk or a closed pipe must not take the program down. The next line starts on a fresh line, so a half-written line is never joined to a good one (an empty line may appear). A panic can be caught only when built with `rustc`; under Rattle it ends the program |
| The request line has the route pattern, never the path | A path may hold a name or a token, and the client chooses it; the pattern keeps the cardinality of the log |
| `traceparent` is read as the W3C standard says (section 3.2: lowercase hex, 55 characters for version 00, no all-zero id, version `ff` refused, higher versions by their first four fields) and a header that fails any of it, or a second `traceparent`, starts a new trace | Two readers must never disagree about which trace a request is in. Only the `sampled` bit is read, and `ctx.span.traceparent()` (version 00, this request's span as the parent) is the header for a request the handler makes |
| Every line of a request has `trace_id` and `span_id`; the request line also has `parent_id` | Lines are found by trace. The ids are written from the parsed bytes, so no text of the header is ever in a line |
| The request id is made here, never taken from the client | A client's `X-Request-Id` would be its own text in every line |

No global state and no macros: the caller makes a `Logger` and passes it. `Requests` does not change `http` or `server`: like `metrics`, it takes the route pattern where the route is added and returns the handler for `server`. A request that matches no route (404, 405) or is refused before routing never reaches a handler, so it has no line.

Random ids: `log` makes no random bytes itself. `Requests::new` takes an `IdSource`, which is any `Fn(&mut [u8]) + Send + Sync`. `crypto::random::fill` reads the system's random bytes (on Unix and Windows). It returns a `Result`, so the closure has to handle the error.

## Traces out

`log::otlp::Exporter::new("127.0.0.1:4318", "shop")` sends spans to an OpenTelemetry collector by [OTLP over HTTP with JSON](https://opentelemetry.io/docs/specs/otlp/) (`POST /v1/traces`), and `Requests::exporting(exporter)` makes each request a span: the method and the route's pattern as its name, the status, the times, and the parent from `traceparent`. A trace that starts here is sampled; one that came in is sent only if its caller set the `sampled` bit. Call `exporter.flush(limit)` when the program ends.

| Rule | |
|---|---|
| A request never waits and never fails because of the collector | Recording pushes to a queue of at most 2,048 spans; a full queue drops the span and `counts()` says how many |
| One export | At most 256 spans, one deadline of 5 s for connecting, writing and the status line |
| 429, 502, 503, 504 or no connection | Tried again after 1 s, then twice as long, up to 30 s. `Retry-After` is not read |
| Another status that is not 2xx | The batch is dropped and counted |

No TLS and no HTTPS: the collector is on the same machine or a private network. No OTLP for logs or metrics, no gRPC, no protobuf.

Not here: `tracestate` (neither read nor written), sampling by rate, log rotation, and a global logger.

```sh
stack/test.sh log
```
