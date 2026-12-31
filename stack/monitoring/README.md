# monitoring

Cloud logs and metrics ingestion for Google Cloud Monitoring, AWS CloudWatch,
and Azure Monitor, built on `crypto`, `datetime`, `json`, `client` and
`object_store`.

## A first metric line

Write a metric as the line that AWS CloudWatch reads from a log. No account is needed for that: only the clients, which send to a cloud, need one. With `cargo rattle` installed, take the source of `monitoring`, make a program beside it, and add the crates from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/monitoring
cargo rattle add --path ../rattle/stack/datetime
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use datetime::{zone::Offset, DateTime};
use monitoring::{format_emf, MetricPoint};

#[unconfined]
fn main() {
    let Some(time) = DateTime::from_unix(1_798_544_096, 0, Offset::UTC) else { return println!("no such time") };
    let point = MetricPoint { name: "jobs".into(), value: 3.0, unit: "Count".into(), timestamp: time };
    match format_emf("shop", &[point], 1_798_544_096_000) {
        Ok(line) => println!("{line}"),
        Err(_) => println!("refused"),
    }
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
{"_aws":{"Timestamp":1798544096000,"CloudWatchMetrics":[{"Namespace":"shop","Dimensions":[[]],"Metrics":[{"Name":"jobs","Unit":"Count"}]}]},"jobs":3}
```

## Read this first

This is plain Rust, **tested and not proved**, and it has had **no outside
review**. All three cloud clients are tested over loopback sockets against
scripted fake servers. Against a live account: on 2026-12-22 `aws-live
cloudwatch` sent a metric point and a log event to CloudWatch in `eu-north-1`,
and both were read back with the AWS CLI. The Google and Azure clients have not
been run against live endpoints.

Endpoints must use `https://`; plain `http://` is refused unless the host is a
loopback address (`localhost`, `127.0.0.1`, or `[::1]`) for local testing.

OCI Monitoring is not included here because OCI request signing requires RSA
signatures, which `crypto::rsa` does not yet implement; it will follow
separately once RSA signing is available.

## What is here

| Module | What it owns |
|---|---|
| `point` | `MetricPoint`, `LogEntry`, `Severity`, size limits, CloudWatch `StandardUnit` allowlist (`CLOUDWATCH_UNITS`, `validate_cloudwatch_unit`), endpoint scheme validation (`build_endpoint_url`), and input validation (`validate_name`, `validate_segment`, `validate_point`, `validate_points`, `validate_log`). |
| `error` | `Error` and `ServerError` with JSON error code/message parsing. |
| `gcp` | `GcpClient::write_time_series` (`POST /v3/projects/{p}/timeSeries` with `global` monitored resource) and `format_log_line` for Cloud Logging JSON lines. |
| `aws` | `AwsClient::put_metric_data`, `AwsClient::put_log_events` (signed via `object_store::sigv4::sign`), and `format_emf` (capped at 100 metrics) for CloudWatch Embedded Metric Format. |
| `azure` | `AzureClient::ingest_logs` (`POST /dataCollectionRules/{dcr}/streams/{stream}?api-version=2023-01-01`), `AzureClient::send_custom_metric` (`POST /{resource_id}/metrics`), and `format_custom_metric`. |

## Provider notes

- **AWS CloudWatch Logs (`put_log_events`)**: the target log group and log
  stream must already exist before calling `put_log_events`. Events must be in
  non-decreasing chronological order and span at most 24 hours (`86_400_000`
  ms). CloudWatch answers 200 also when it drops events that are too old (14
  days, or the log group's retention) or too new (2 hours ahead):
  `put_log_events` then gives `Error::Rejected`, with how many it dropped at
  each end of the batch. It stored the others, so don't send those again.
- **Temporary AWS credentials (STS)**: both calls send the session token as
  `X-Amz-Security-Token` and sign it.
- **Azure Monitor (`ingest_logs` / `send_custom_metric`)**: for `ingest_logs`,
  the Data Collection Rule (DCR) stream declaration or KQL transformation must
  declare the `TimeGenerated`, `Severity`, and `Message` columns. For
  `send_custom_metric`, configure the regional metrics endpoint
  (`https://<region>.monitoring.azure.com`) with a Bearer token scoped for
  `https://monitoring.azure.com/`.

## The properties it keeps

Tested in `src/tests.rs`:

- non-loopback `http://` endpoints are refused while `https://` and loopback
  `http://` (`localhost`, `127.0.0.1`, `[::1]`) are accepted;
- empty names, control characters, path traversal segments, non-finite metric
  values, duplicate metric names in a batch, invalid CloudWatch `StandardUnit`
  values, EMF batches over 100 metrics, unsorted or >24h `put_log_events`
  batches, invalid signing dates, and oversized batches/messages are refused
  before anything is sent;
- tokens and credentials are redacted in `Debug`;
- each cloud client sends the documented path, headers, and required JSON or
  query keys, and parses server error responses into `Error::Server`.
