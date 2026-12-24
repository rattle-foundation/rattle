# The server under load

What [`server`](README.md) answers under [`load`](../load/README.md), next to nginx on the same machine with the same command. The server measured is [`notes`](../notes/README.md), the example app, on `GET /health` (a fixed `ok`).

**Read these as sizes, not as a ranking.** The load and the server share two hardware threads of a virtual machine, so each takes processor time from the other, and no number here is the most either server can do.

## What was measured

| | |
|---|---|
| Commit | `d7de52e28bb4b6e49ed68403c007e65d24d6935a` |
| Machine | Google Colab, CPU runtime: a KVM virtual machine, Intel Xeon at 2.20 GHz, 2 logical processors (1 core, 2 threads), 12 GiB of memory, Ubuntu 24.04.5, Linux 6.6.159+ |
| Compiler | `rustc 1.99.0-nightly (d453bdd8f 2026-08-14)`, release build (`-C opt-level=3`) |
| Other server | nginx 1.24.0, the Ubuntu package |
| Network | loopback, plain HTTP/1.1 |
| Date | 23 December 2026 |

## The commands

From the root of the repository:

```sh
STACK_OUT=out STACK_RUSTFLAGS="-C opt-level=3" stack/test.sh load notes   # also builds out/load and out/notes
NOTES_DB=/tmp/notes.db out/notes 127.0.0.1:18080 &                        # the server of this stack
nginx -c "$PWD/nginx.conf"                                                # the other one, on port 18081

out/load http://127.0.0.1:18080/health -c 64 -d 30s                       # kept connections
out/load http://127.0.0.1:18080/health -c 64 -d 30s --new-connections     # a new one for each request
out/load http://127.0.0.1:18081/health -c 64 -d 30s                       # the same two for nginx
out/load http://127.0.0.1:18081/health -c 64 -d 30s --new-connections
```

`nginx.conf`, with `keepalive_requests` at 100 because this server closes a connection after its 100th request (`MAX_REQUESTS`), and no access log because `notes` writes none:

```nginx
worker_processes auto;   # 2 here
pid /tmp/nginx-load.pid;
error_log /tmp/nginx-load.err;
events { worker_connections 1024; }
http {
    access_log off;
    keepalive_requests 100;
    server {
        listen 127.0.0.1:18081;
        location = /health { default_type "text/plain; charset=utf-8"; return 200 "ok"; }
    }
}
```

The two answers have the same status, type and body. nginx also sends `Server`, `Date` and `Connection` fields, so its answers are longer.

## As fast as they are answered

Each connection sends its next request when the last answer has come. The four runs above were made in that order, three times over, with 15 s between runs. The table has the run with the median rate of the three; the last column has the rates of all three.

| Server | Connections | Answers a second | p50 | p90 | p99 | p99.9 | max | All three rates |
|---|---|---|---|---|---|---|---|---|
| `notes` | kept | 35,009 | 1.40 ms | 3.16 ms | 7.46 ms | 16.3 ms | 60.7 ms | 35,842 / 35,009 / 32,668 |
| nginx | kept | 39,294 | 1.31 ms | 2.91 ms | 5.74 ms | 11.6 ms | 32.1 ms | 38,851 / 39,294 / 39,696 |
| `notes` | new for each request | 5,875 | 9.74 ms | 16.4 ms | 22.9 ms | 31.0 ms | 51.7 ms | 5,875 / 5,932 / 5,510 |
| nginx | new for each request | 11,923 | 4.77 ms | 8.02 ms | 11.1 ms | 14.5 ms | 36.9 ms | 11,990 / 11,407 / 11,923 |

No request failed in any run.

With kept connections the two are close (`notes` answered about 11% fewer). With a new connection for each request `notes` answered about half as many as nginx. These runs do not show why: `serve` starts a thread for each connection, which is one thing to measure.

## At a fixed rate

`-r 5000` sends 5,000 requests a second at fixed times, so latency counts from when each request was due (see [`load`](../load/README.md#two-ways-to-load-a-server)). One run each.

```sh
out/load http://127.0.0.1:18080/health -c 64 -d 30s -r 5000                       # and port 18081
out/load http://127.0.0.1:18080/health -c 64 -d 30s -r 5000 --new-connections     # and port 18081
```

| Server | Connections | Time | p50 | p90 | p99 | p99.9 | max |
|---|---|---|---|---|---|---|---|
| `notes` | kept | latency | 153 us | 330 us | 743 us | 1.94 ms | 6.28 ms |
| `notes` | kept | service | 73 us | 187 us | 519 us | 1.61 ms | 4.87 ms |
| nginx | kept | latency | 149 us | 312 us | 1.00 ms | 2.34 ms | 15.9 ms |
| nginx | kept | service | 70 us | 177 us | 878 us | 2.09 ms | 14.8 ms |
| `notes` | new for each request | latency | 25.8 ms | 825 ms | 1.06 s | 1.11 s | 1.12 s |
| `notes` | new for each request | service | 7.35 ms | 17.0 ms | 23.9 ms | 32.2 ms | 50.5 ms |
| nginx | new for each request | latency | 215 us | 554 us | 2.56 ms | 13.7 ms | 22.4 ms |
| nginx | new for each request | service | 136 us | 379 us | 2.03 ms | 12.4 ms | 21.0 ms |

All 150,000 requests of each run were answered. With new connections, 5,000 a second is about 85% of the median rate `notes` reached above and about 42% of nginx's, so the two servers were not equally busy. `notes` answered the 5,000 a second over the whole run, but requests waited behind each other for up to a second.

## Soak

Thirty minutes against `notes`, on the same machine and commit, after the runs above and in the same server process:

```sh
out/load soak http://127.0.0.1:18080/health --pid $NOTES_PID -c 16 -r 2000 -d 30m --interval 1m --warmup 5m
```

| | At the start (0 s) | Baseline (300 s) | Highest look | At the end (1,800 s) |
|---|---|---|---|---|
| Memory (`VmRSS`) | 5.8 MiB | 5.8 MiB | 5.8 MiB | 5.8 MiB |
| Open files | 8 | 17 | 20 | 4 |

3,600,000 requests were sent and answered, none failed, and `load soak` passed. Memory read 5.8 MiB at all 31 looks. Latency was 254 us at p50, 749 us at p99, 1.76 ms at p99.9 and 66.9 ms at most.

This is not the eight hours that [the issue](https://github.com/rattle-foundation/rattle/issues/73) asks for, and says nothing about a day.

## Not measured

A second machine for the load, a path that does work (`/health` does none), bodies, TLS, HTTP/2, `serve_async`, and more than 64 connections.
