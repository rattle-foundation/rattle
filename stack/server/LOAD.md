# The server under load

What [`server`](README.md) answers under [`load`](../load/README.md), next to nginx on the same machine with the same command. The server measured is [`notes`](../notes/README.md), the example app, on `GET /health` (a fixed `ok`).

**Read these as sizes, not as a ranking.** The load and the server share the four processors of a virtual machine, so each takes processor time from the other, and no number here is the most either server can do.

## What was measured

| | |
|---|---|
| Commit | `86ef76c6b58c990e1002453ac438e3f52e55254e`; "before" is `b7c0b8f8` |
| Machine | A cloud container: a KVM virtual machine, Intel Xeon at 2.10 GHz (family 6, model 207), 4 virtual processors, 16 GiB of memory, Ubuntu 24.04.5, Linux 6.18.44 |
| Compiler | `rustc 1.100.1 (20ddd0171 2026-11-25)`, release build (`-C opt-level=3`) |
| Other server | nginx 1.24.0, the Ubuntu package |
| Network | loopback, plain HTTP/1.1 |
| Date | 28 December 2026 |

## The commands

From the root of the repository:

```sh
STACK_OUT=$PWD/out STACK_RUSTFLAGS="-C opt-level=3" stack/test.sh load notes   # also builds out/load and out/notes
NOTES_DB=/tmp/notes.db out/notes 127.0.0.1:18080 &                        # the server of this stack
nginx -c "$PWD/nginx.conf"                                                # the other one, on port 18081

out/load http://127.0.0.1:18080/health -c 64 -d 30s                       # kept connections
out/load http://127.0.0.1:18080/health -c 64 -d 30s --new-connections     # a new one for each request
out/load http://127.0.0.1:18081/health -c 64 -d 30s                       # the same two for nginx
out/load http://127.0.0.1:18081/health -c 64 -d 30s --new-connections
```

`nginx.conf`, with `keepalive_requests` at 100 because this server closes a connection after its 100th request (`MAX_REQUESTS`), and no access log because `notes` writes none:

```nginx
worker_processes auto;   # 4 here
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

Each connection sends its next request when the last answer has come. The four runs above were made in that order, three times over, each time followed by the last one against the build of `notes` from before, with 4 s between runs. The table has the run with the median rate of the three; the last column has the rates of all three.

| Server | Connections | Answers a second | p50 | p90 | p99 | p99.9 | max | All three rates |
|---|---|---|---|---|---|---|---|---|
| `notes` | kept | 378,390 | 155 us | 235 us | 558 us | 1.03 ms | 115 ms | 384,581 / 353,939 / 378,390 |
| nginx | kept | 148,122 | 322 us | 902 us | 1.59 ms | 2.77 ms | 226 ms | 148,903 / 148,122 / 143,652 |
| `notes` | new for each request | 69,361 | 862 us | 1.25 ms | 2.18 ms | 3.80 ms | 146 ms | 69,954 / 67,884 / 69,361 |
| nginx | new for each request | 59,498 | 1.01 ms | 1.64 ms | 2.81 ms | 4.42 ms | 259 ms | 55,734 / 59,566 / 59,498 |
| `notes` before | new for each request | 47,274 | 1.30 ms | 1.87 ms | 2.76 ms | 3.91 ms | 29.4 ms | 46,847 / 47,359 / 47,274 |

No request failed in any run.

"Before", one thread waited in `accept` and woke another one to serve each connection. That wake-up was the largest single cost of a short connection. Now the thread that accepts a connection serves it, and two (`ACCEPTORS`) wait in `accept`, so that one is left there. In shorter runs (three of 2 s each) 4 and 8 threads there gave the same rate as 2.

The table that was here before (23 December, 2 processors that were one core) had about half of nginx's rate with new connections. Its numbers are from another machine and an older server, so they do not compare with these.

## At a fixed rate

`-r 5000` sends 5,000 requests a second at fixed times, so latency counts from when each request was due (see [`load`](../load/README.md#two-ways-to-load-a-server)). One run each.

```sh
out/load http://127.0.0.1:18080/health -c 64 -d 30s -r 5000                       # and port 18081
out/load http://127.0.0.1:18080/health -c 64 -d 30s -r 5000 --new-connections     # and port 18081
```

| Server | Connections | Time | p50 | p90 | p99 | p99.9 | max |
|---|---|---|---|---|---|---|---|
| `notes` | kept | latency | 199 us | 310 us | 449 us | 1.06 ms | 4.26 ms |
| `notes` | kept | service | 105 us | 191 us | 298 us | 477 us | 4.19 ms |
| nginx | kept | latency | 168 us | 290 us | 440 us | 789 us | 5.42 ms |
| nginx | kept | service | 79.6 us | 172 us | 289 us | 456 us | 5.31 ms |
| `notes` | new for each request | latency | 215 us | 358 us | 545 us | 1.67 ms | 9.24 ms |
| `notes` | new for each request | service | 126 us | 230 us | 377 us | 643 us | 8.29 ms |
| nginx | new for each request | latency | 189 us | 318 us | 491 us | 824 us | 4.12 ms |
| nginx | new for each request | service | 104 us | 193 us | 336 us | 466 us | 3.82 ms |

All 150,000 requests of each run were answered. 5,000 a second is far below what either server reached above (7% for `notes` with new connections), so this shows latency with little load, where nginx is somewhat faster.

## Soak

### Thirty minutes

Against `notes`, on the same machine and commit, after the runs above and in the same server process:

```sh
out/load soak http://127.0.0.1:18080/health --pid $NOTES_PID -c 16 -r 2000 -d 30m --interval 1m --warmup 5m --new-connections
```

| | At the start (0 s) | Baseline (300 s) | Highest look | At the end (1,800 s) |
|---|---|---|---|---|
| Memory (`VmRSS`) | 8.0 MiB | 8.0 MiB | 8.0 MiB | 8.0 MiB |
| Open files | 4 | 5 | 5 | 4 |

3,600,000 requests were sent, each on a connection of its own, and answered, none failed, and `load soak` passed. Memory read 8.0 MiB at all 31 looks. Latency was 293 us at p50, 554 us at p99, 1.07 ms at p99.9 and 24.5 ms at most.

### Eight hours

The same command with `-d 8h --interval 5m`, run by a second person on another machine: a Linux container with four processors of an EPYC 9B45, which did other work meanwhile. Commit `6cc05aa604e10c1df437f26a115a146c579fc6cf`, the same server code, built with `rustc` at `opt-level=3`, on 28 December 2026 from 12:58 to 20:58 UTC. [Their report](https://github.com/rattle-foundation/rattle/pull/919#pullrequestreview-6536480992) has these numbers.

| | |
|---|---|
| Memory | 4.2 MiB at the start, 4.0 MiB at every look after it |
| Open files | 4 to 5 |
| Requests | 57,600,000, each on a connection of its own, all answered with 200 and none sent again |
| Latency | 150 us at p50, 730 us at p99, 2.7 ms at p99.9, 31.8 ms at most |

## Not measured

A second machine for the load, a path that does work (`/health` does none), bodies, TLS, HTTP/2, `serve_async`, and more than 64 connections.
