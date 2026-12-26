# aws

Clients for the AWS APIs that have no crate of their own here: SQS, DynamoDB, the Redshift Data API and Bedrock.

## Read this first

This is plain Rust, **tested and not proved**, and it has had **no outside review**. The tests are against servers on `127.0.0.1` that answer as the API reference says. Against a real account, with [`aws-live`](../aws-live/README.md) in `eu-north-1` on 2026-12-22: `sqs` and `dynamodb` passed. `redshift` and `bedrock` have **not** run against AWS.

## What is here

| Module | Calls |
|---|---|
| `sqs` | `queue_url`, `send`, `receive`, `delete` |
| `dynamodb` | `put`, `get` (strongly consistent), `delete` of one item; attributes are strings, numbers and booleans |
| `redshift` | `execute` with named parameters, `status`, `rows` (follows the pages) on a serverless workgroup |
| `bedrock` | `converse`: one message to a model, the text of its answer |

```rust
use aws::{sqs, Aws};

let aws = Aws::new("eu-north-1", credentials, client::Options { tls: Some(roots), ..Default::default() })?;
let queue = sqs::queue_url(&aws, "jobs", &date)?;
sqs::send(&aws, &queue, "hello", &date)?;
```

## The properties it keeps

Tested in `src/tests.rs`. `../controls.py` plants bugs that these tests must catch, but not for every point: no planted bug prints a key, or puts a value of a Redshift statement into the SQL.

- every call goes to `https://{service}.{region}.amazonaws.com`; the region is checked and the host is never taken from the caller, so credentials and session tokens go nowhere else (`Aws::loopback` sends to `127.0.0.1`, for tests);
- neither a key nor a token is printed, and an error holds the name of the service's error, not its message;
- arguments that the service would refuse are refused before anything is sent;
- values of a Redshift statement travel beside the SQL, not in it.

## Not here

Credentials are the caller's: no profile files, instance roles or refresh. No retries. No queue attributes, batch calls, `Query`/`Scan`, streaming answers of Bedrock, or provisioned Redshift clusters.
