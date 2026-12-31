# object-store

A client for S3-compatible object storage: AWS Signature Version 4 (header
signing and presigned URLs) built on `crypto`, and GET, PUT, HEAD, DELETE of
an object over `client`, with path-style addressing.

## A first object

You need an S3-compatible store. To try it, VersityGW with Docker, where a folder is a bucket: `docker run -d -p 127.0.0.1:9000:7070 -e ROOT_ACCESS_KEY=demo-key -e ROOT_SECRET_KEY=demo-secret --entrypoint sh versity/versitygw -c "mkdir -p /data/demo && versitygw --port :7070 posix /data"`. With `cargo rattle` installed, take the source of `object-store`, make a program beside it, and add the crates from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/object-store
cargo rattle add --path ../rattle/stack/datetime
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use object_store::{sigv4::{Credentials, Date}, Config, Store};
use std::time::{SystemTime, UNIX_EPOCH};

#[unconfined]
fn main() {
    let store = Store::new(Config {
        endpoint: "127.0.0.1:9000".into(),
        region: "us-east-1".into(),
        bucket: "demo".into(),
        credentials: Credentials::new("demo-key", "demo-secret"),
        service: "s3".into(),
    });
    // Each request is signed with the time it is made at.
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs()) as i64;
    let (year, month, day) = datetime::calendar::civil_from_days(now / 86400);
    let time = (now % 86400) as u32;
    let date = Date { year, month, day, hour: time / 3600, minute: time / 60 % 60, second: time % 60 };
    if store.put("note.txt", b"buy tea", &date).is_err() {
        return println!("not stored");
    }
    match store.get("note.txt", &date) {
        Ok(body) => println!("{}", String::from_utf8_lossy(&body)),
        Err(_) => println!("not read"),
    }
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
buy tea
```

A bare address is plain HTTP, for this machine or a private network; `https://...` uses TLS, with roots that you give.

## Read this first

This is plain Rust, **tested and not proved**, and it has had **no outside
review**. The signatures match two examples of the Amazon S3 documentation,
a signed `GET` and a presigned one. On 2026-12-22, `aws-live s3` ran PUT, GET,
HEAD and DELETE against Amazon S3 in `eu-north-1`; no other store has been tried.

An endpoint that starts with `https://` is reached over TLS 1.3, with the
roots that the caller gives in `Store::with_options`. A bare host such as
`localhost:9000` is `http://`: use that on a private network, never across
the internet. Credentials with a session token are refused over `http://` unless
the host is this machine, so that the token does not travel in clear text.
A presigned URL made with such credentials carries the token, as
`X-Amz-Security-Token`, and stops working when they expire, even if `expires`
is later.

## What is here

| Module | What it owns |
|---|---|
| `sigv4` | AWS Signature Version 4: `sign` (header signing) and `presign` (presigned URLs). Pure: the date is given by the caller, never read from the clock. The `Debug` of `Credentials` hides the secret key. |
| `encode` | Percent-encoding of object keys (each `/`-separated segment encoded on its own) and query parameters (sorted by encoded key then value), as SigV4 requires. |
| `error` | `Error` and `ServerError`: errors carry the HTTP status and the XML `Code` element (such as `NoSuchKey` or `AccessDenied`). |
| `store` | `Store`: GET, PUT, HEAD, DELETE of an object. Path-style addressing (`endpoint/bucket/key`). An empty key, a control character or a `.` or `..` segment is refused before anything is sent. Size limits on keys and bodies. |

## The properties it keeps

Tested in `src/tests.rs` over loopback sockets against a scripted fake
server:

- the two documented signatures, and that of a presigned `GET` with a session
  token, which botocore 1.45.8 makes too;
- an empty key (it would name the bucket), a control character and a `.`
  or `..` segment are refused before anything is sent; spaces and non-ASCII
  bytes are percent-encoded;
- keys are percent-encoded as SigV4 requires (unreserved characters kept,
  everything else `%XX` uppercase);
- errors are read from the HTTP status and the XML `Code` element;
- keys (1024 bytes) and bodies (10 MiB) have size limits;
- secrets never appear in `Debug` output or in any error.

## Status

Build and test: `stack/test.sh object-store`. Negative controls:
`stack/controls.py object-store`. They break the choice of `https://`, the
refusal to send a session token over `http://`, the token in a presigned URL,
and how repeated headers and runs of spaces are signed. The other properties
above have no control.
