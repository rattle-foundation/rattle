# aws-live

One check of each AWS client of this stack against a real account, with one line for each step that passes. The `s3`, `sqs` and `dynamodb` checks write, read back and remove. It creates no resource; the bucket, queue, table and so on that a check works on have to exist.

```sh
STACK_OUT="$PWD/out" stack/test.sh aws-live
export AWS_REGION=eu-north-1
export AWS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
eval "$(aws configure export-credentials --format env)"   # temporary credentials of your CLI session
out/aws_live sqs my-queue
```

| Check | What it needs | What it does |
|---|---|---|
| `s3 BUCKET` | a bucket | PUT, GET, HEAD, DELETE of one object |
| `secrets SECRET_ID` | a secret; its value in `RATTLE_LIVE_SECRET` | reads it and compares |
| `cloudwatch NAMESPACE LOG_GROUP LOG_STREAM` | a log group and a stream | one metric point, one log event |
| `sqs QUEUE` | a standard queue | send, receive, delete |
| `dynamodb TABLE` | a table with the string key `id` | put, get, delete |
| `redshift WORKGROUP DATABASE` | a serverless workgroup | one statement with a parameter |
| `bedrock MODEL` | access to the model | one message |
| `rds HOST USER DATABASE` | a PostgreSQL instance; `PGPASSWORD`; the RDS bundle in `AWS_CA_BUNDLE` | connects over TLS, one query |
| `get URL TEXT` | a page | GET, for a site on CloudFront or a service on ECS |

On 2026-12-22 `s3`, `secrets`, `cloudwatch`, `sqs`, `dynamodb` and `rds` (RDS for PostgreSQL 18.3, not Aurora) passed against a real account in `eu-north-1`. `redshift`, `bedrock` and `get` have not run.

The `s3` and `dynamodb` checks remove what they wrote also when a step fails; if the removal fails too, the object or item stays. The `sqs` check deletes its message only after it has received it. If the receive fails or does not give the message back, the message stays in the queue. The `cloudwatch` check does not remove its metric point or its log event. Give `sqs` a queue made for this: other messages are not deleted, but a receive hides them from their reader for the queue's visibility timeout. A Redshift serverless workgroup is billed while it runs, not by the request alone.

No secret is printed. The requests themselves are billed by AWS as any request is.
