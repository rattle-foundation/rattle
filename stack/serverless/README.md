# serverless

Runs a stack app as an AWS Lambda function, behind a Lambda function URL or an API Gateway HTTP API. You keep the `Router<Handler>` you pass to `server::serve` and hand it to `serverless::run`, which serves it at the runtime API that Lambda names in `AWS_LAMBDA_RUNTIME_API`. Tracking: [#37](https://github.com/rattle-foundation/rattle/issues/37).

## A first function

A server that runs on your machine and, unchanged, on AWS Lambda. With `cargo rattle` installed, take the source of `serverless`, make a program beside it, and add the crates from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/serverless
cargo rattle add --path ../rattle/stack/server
cargo rattle add --path ../rattle/stack/http
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use http::{response::Response, router::Router};
use server::{Call, Handler};

#[unconfined]
fn main() {
    let router = Router::new().route("GET", "/", Box::new(|_: &Call| Response::text(200, "hello")) as Handler);
    // Lambda sets this variable. Elsewhere the same router is served on this machine.
    if std::env::var_os("AWS_LAMBDA_RUNTIME_API").is_some() {
        if serverless::run(&router).is_err() {
            println!("the runtime API failed");
        }
    } else {
        let Ok(listener) = std::net::TcpListener::bind("127.0.0.1:8080") else { return println!("the port is taken") };
        if server::serve(listener, router).is_err() {
            println!("the server stopped");
        }
    }
}
```

```sh
cargo rattle run  # then, in a second terminal: curl.exe http://127.0.0.1:8080/
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

It prints `hello`. (`curl.exe` is what Windows PowerShell needs; elsewhere type `curl`.) Putting the program on Lambda needs an AWS account and a Linux build; this page does not show it.

## More

```rust
fn main() {
    let router = build_router(); // your app's Router<Handler>
    if std::env::var_os("AWS_LAMBDA_RUNTIME_API").is_some() {
        serverless::run(&router).expect("the runtime API failed");
    } else {
        server::serve(std::net::TcpListener::bind("0.0.0.0:8080").unwrap(), router).unwrap();
    }
}
```

Build the binary for Linux, name it `bootstrap`, zip it and deploy it with the `provided.al2023` runtime. There is no TLS, because Lambda talks to the function over its own local runtime API.

Each event is written as an HTTP/1.1 request, answered by `server::handle` in memory, and read back. Routing, 404 and 405, the body limit and `HEAD` work exactly as they do behind a socket. So does a handler that panics: built with rustc it gets 500, but a program built with Rattle aborts on a panic. Wrap a handler that can fail in [`server::fallible`](../server/src/fallible.rs) and return `Err`: that is a 500 under both.

| What it keeps | Why |
|---|---|
| A method, path, query, header or cookie that could end its line is refused, and the app never sees it | A crafted event cannot add a header such as `X-Admin` |
| The client's `Content-Length`, `Transfer-Encoding` and `Connection` are dropped | The body's real length is the only one |
| A body that is not UTF-8 goes back base64 encoded | Lambda's answer is JSON text |
| Each `Set-Cookie` goes back on its own in `cookies` | A comma in `Expires` would split joined cookies wrongly |
| A request id that could change the runtime URL gets nothing posted | The id is part of the path we post to |
| A bad event is posted to the invocation's `error` path, and the loop goes on | One bad event never stops the function |

**On Google Cloud a server can take events without an adapter.** A Cloud Run service is a program that answers HTTP on `PORT`, and events (Pub/Sub, Eventarc) arrive as `POST` requests. Deploy the server with [`deploy`](../deploy/README.md) and no minimum of instances. On 2026-12-25 [`deploy/live/gcp-functions.sh`](../deploy/live/gcp-functions.sh) did this on Google Cloud: a Pub/Sub message was pushed to a private service with no minimum of instances, which answered 204. This is a Cloud Run service that takes events. Google's **Cloud Run functions**, where you hand over source code in one of the languages that Google builds, is another product, and Rust is not one of them.

Cloudflare Workers run wasm, not a native binary. A stack app can run there once the wasm build in [`ui-web`](../ui-web/README.md) can host it.

## A function without a router

For a function that only computes something, `run_json` reads the event itself as the input and answers with the output, both as JSON. Add `json` to the program (`cargo rattle add --path ../rattle/stack/json`) and save this as `src/main.rs` in place of `src/main.rt` (as a `.rt` file it does not compile):

```rust
use serverless::HandlerError;

json::record! {
    pub struct Panel {
        pub tilt: f64, // degrees
        pub diffuse: f64, // W/m²
    }
}

json::record! {
    pub struct Sky {
        pub on_panel: f64,
    }
}

/// Diffuse light on a tilted panel, from a sky that is equally bright everywhere.
fn sky(panel: Panel) -> Result<Sky, HandlerError> {
    if panel.diffuse < 0.0 {
        return Err(HandlerError("diffuse must not be negative"));
    }
    Ok(Sky { on_panel: panel.diffuse * (1.0 + panel.tilt.to_radians().cos()) * 0.5 })
}

fn main() {
    serverless::run_json(sky).expect("the runtime API failed");
}
```

`{"tilt":0,"diffuse":100}` gives `{"on_panel":100}`. This is for `aws lambda invoke` and calls from other services. Behind a function URL, use `run` with a router.

| What happens | What the caller gets |
|---|---|
| The event is not JSON, or does not fit the input type | An error of type `BadEvent`. In a type declared with `record!` or `wire_struct!`, a field that is missing or does not fit is named, the innermost one. An unknown key is not named, and at the top level the error has no field |
| The handler returns `Err(HandlerError(reason))` | An error of type `HandlerError` with the reason, so keep internal details out of it |
| A number in the output is NaN or infinite | `null`, as `json::encode` writes it everywhere. A reader takes it back with an `Option<f64>` field. If you want an error instead, check `is_finite()` and return `Err` |
| The handler panics | The process ends, so return `Err` instead |

## Tests

```sh
stack/test.sh serverless
```
