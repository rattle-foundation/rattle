# Running a server

**This server is not ready for anything critical.** Rattle 0.1 "isn't audited and has known holes" ([promises](../../docs/promises.md)). "Almost nothing in `stack/` is proved yet" ([stack](../README.md)). HTTPS is "tested and mostly not proved, and has had no outside review" ([tls](../tls/README.md#read-this-first), [https](../https/README.md#read-this-first)).

For Linux with `git`, `rustc` 1.89 or newer (the one of Debian 13 is older: take it from [rustup](https://rustup.rs)), `python3`, a C compiler, `curl`, `openssl` and nginx. [`running.py`](running.py) reads the commands and files from this page and runs them; a line `#>` is what they print. On Windows, see [the steps for PowerShell](#windows-powershell).

## 1. Start a program

[`running.rs`](running.rs) is a small whole program. It has a few routes, limits you can set, HTTPS when you give it a certificate, and a clean stop.

Get the source with `git clone https://github.com/rattle-foundation/rattle`. In its root folder, build the crates, then your program, and ask it. The first build takes a while:

<!-- run -->
```sh
export OUT="$PWD/out"
STACK_OUT="$OUT" STACK_BUILD_ONLY=1 STACK_RUSTFLAGS="-C opt-level=3" stack/test.sh https
mkdir -p ~/app && cp stack/server/running.rs ~/app/main.rs && cd ~/app
rustc --edition 2024 -C opt-level=3 -L "$OUT" --extern http="$OUT/libhttp.rlib" \
  --extern server="$OUT/libserver.rlib" --extern https="$OUT/libhttps.rlib" main.rs -o app
./app &
curl -sS --retry 5 --retry-connrefused http://127.0.0.1:8080/
#> hello
```

Only this machine reaches `127.0.0.1`. The first argument gives another address. A handler must return an error, not panic: [built with Rattle, a panic ends the whole server](README.md).

**With Rattle instead of `rustc`.** Put the folder of the [compiler package](../cargo-rattle/README.md#start-a-program) on your `PATH`, and set `REPO` to the root folder of the source. No C compiler is needed for this. In place of the block above, from an empty folder:

<!-- skip -->
```sh
cargo rattle new myapp && cd myapp
cargo rattle add --path "$REPO/stack/http"
cargo rattle add --path "$REPO/stack/server"
cargo rattle add --path "$REPO/stack/https"
rm src/main.rt && cp "$REPO/stack/server/running.rs" src/main.rs
cargo rattle build --release
mkdir -p ~/app && cp target/release/myapp ~/app/app && cd ~/app
```

The steps below then work as they are; the program holds 12 open files in step 6, not 11. Nothing is proved by this build.

## 2. Limits

On by default ([all of them](README.md#limits)). Small names are fields of `AsyncConfig`; capitals are constants in the source, to edit and build again.

| What | Default | To change it |
|---|---|---|
| Open connections | 10,000, then 503 (over HTTPS: closed) | `max_connections` |
| Sending a request, taking an answer, being idle | 10 s each | `timeout` |
| Requests handled at once / threads watching connections | 8 (the others wait) / 2 | `workers` / `loops` |
| Request body | 1 MiB, then 413 | `MAX_BODY` |
| Request head / header fields | 16 KiB / 100, then 431 | `MAX_HEAD` / `MAX_HEADERS` (`http` crate) |
| Requests on one HTTP/1.1 connection | 100, then it closes | `MAX_REQUESTS` |
| TLS handshakes at once | 1024 | `MAX_ASYNC_HANDSHAKES` |
| HTTP/2 request bodies in memory, all connections | 64 MiB | `MAX_ASYNC_BODIES` |

`timeout` does not limit how long your handler runs. No limit on connections counts per client address. HTTP/2 request bodies are shared per address, but [two addresses together can keep a third waiting](README.md#limits).

<!-- run -->
```sh
head -c 1048576 /dev/zero | curl -sS --data-binary @- http://127.0.0.1:8080/size
#> 1048576
head -c 1048577 /dev/zero | curl -sS -o /dev/null -w '%{http_code}\n' --data-binary @- http://127.0.0.1:8080/size
#> 413
kill $!; wait $!
#> stopped: 0 cut off, TLS handshakes 0 failed, 0 refused
```

If handlers wait, on a database for example, write `server.serve(router)?;` for the `serve_async` line. Each connection then has a thread, `config` is not used, and the limits are 256 open connections (`MAX_CONNECTIONS`) and 64 handshakes (`MAX_HANDSHAKES`).

## 3. HTTPS by the server itself

It needs a certificate chain and its key in PEM files. The key must be P-256, not encrypted. To try it, make your own certificate:

<!-- run -->
```sh
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -pkeyopt ec_param_enc:named_curve -nodes -days 30 -keyout privkey.pem \
  -out fullchain.pem -subj /CN=localhost -addext subjectAltName=DNS:localhost 2>/dev/null
./app 127.0.0.1:8443 fullchain.pem privkey.pem &
curl -sS --retry 5 --retry-connrefused --cacert fullchain.pem -w 'HTTP/%{http_version}\n' https://localhost:8443/
#> hello
#> HTTP/2
kill $!; wait $!
#> stopped: 0 cut off, TLS handshakes 0 failed, 0 refused
```

The files are read once: restart after you renew them. It speaks TLS 1.3 only, redirects no `http://` and sends no `Strict-Transport-Security` by itself. For a public server, [put a proxy in front](README.md#https).

## 4. nginx in front

nginx ends TLS and passes plain HTTP to your program. This whole configuration, `~/app/nginx.conf`, uses the certificate of step 3:

<!-- file: nginx.conf -->
```nginx
pid nginx.pid;
error_log stderr;
events {}
http {
    access_log off;
    # Folders that nginx can write to when it does not run as root.
    client_body_temp_path tmp-body;
    proxy_temp_path tmp-proxy;
    fastcgi_temp_path tmp-fastcgi;
    uwsgi_temp_path tmp-uwsgi;
    scgi_temp_path tmp-scgi;
    server {
        listen 8443 ssl;
        ssl_certificate fullchain.pem;
        ssl_certificate_key privkey.pem;
        add_header Strict-Transport-Security "max-age=31536000" always;
        location / {
            proxy_pass http://127.0.0.1:8080;
            proxy_http_version 1.1;
            proxy_set_header Host $http_host;
            proxy_set_header X-Real-IP $remote_addr;
        }
    }
    server {
        listen 8081;
        return 301 https://$host:8443$request_uri;
    }
}
```

The server has no setting for a proxy. Your program must know two things:

- **The client's address.** `call.peer` is now nginx. Read `X-Real-IP`, which nginx sets, and only behind nginx: a client can write any header. Here `BEHIND_PROXY=1` says so.
- **The site's name.** A program that checks `Origin` to refuse other sites' forms compares it with `Host`, so nginx passes `Host` on. [`notes`](../notes/README.md) does, and wants `NOTES_SECURE=1` and `NOTES_CLIENT_HEADER=X-Real-IP` here.

<!-- run -->
```sh
PATH="$PATH:/usr/sbin"   # Debian keeps nginx there
BEHIND_PROXY=1 ./app &
nginx -e stderr -p "$PWD" -c nginx.conf
curl -sS --retry 5 --retry-connrefused --cacert fullchain.pem -H 'X-Real-IP: 203.0.113.9' https://localhost:8443/whoami
#> host localhost:8443, client 127.0.0.1
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' http://localhost:8081/whoami
#> 301 https://localhost:8443/whoami
kill $!; wait $!
#> stopped: 0 cut off, TLS handshakes 0 failed, 0 refused
kill "$(cat nginx.pid)" # stops nginx
```

For a real site: ports 443 and 80 (in the redirect too), your `server_name`, a certificate from an authority, and port 8080 closed to the outside.

## 5. Stop without dropping requests

On `SIGTERM` or Ctrl-C, the program's `stop_after` lets `/ready` answer 503 while it serves for 3 more seconds. Then it takes no new connection, finishes the requests in hand for at most 5 s, and cuts off the rest. Here a request of 6 s is running:

<!-- run -->
```sh
./app & app=$!
curl -sS --retry 5 --retry-connrefused -o /dev/null http://127.0.0.1:8080/
curl -sS http://127.0.0.1:8080/slow > slow.txt & slow=$!
sleep 1; kill -TERM $app
sleep 1; curl -sS -w '%{http_code}\n' http://127.0.0.1:8080/ready
#> stopping
#> 503
sleep 3; curl -sS http://127.0.0.1:8080/ 2>/dev/null || echo refused
#> refused
wait $app $slow; cat slow.txt
#> stopped: 0 cut off, TLS handshakes 0 failed, 0 refused
#> done
```

Let your platform wait longer than both times together, 8 s, before it kills. `docker stop` waits 10 s.

## 6. Open files

Each connection is an open file, and a process often may have only 1024. The program holds some before any client comes. Raise the limit before you start it:

<!-- run -->
```sh
./app & app=$!
curl -sS --retry 5 --retry-connrefused -o /dev/null http://127.0.0.1:8080/
sleep 1; ls /proc/$app/fd | wc -l
#> 11
kill $app; wait $app
#> stopped: 0 cut off, TLS handshakes 0 failed, 0 refused
ulimit -n 16384
```

So 1024 allows about 1,000 connections. Past that, new clients wait without an answer, and nothing says so. 16384 leaves room for all 10,000. If it is refused, raise the hard limit (`ulimit -Hn`). For a container: `docker run --ulimit nofile=16384:16384`.

## 7. What to watch

**The server writes no log**: nothing on a request, a refused connection or a failed accept. Watch:

- `/ready`: that it lives and takes work.
- Open files against the limit: `ls /proc/PID/fd | wc -l`.
- `Stopper::handshakes()`: TLS handshakes failed or refused since the start.
- `cut_off` in the report of a stop.
- Panics, on standard error. Built with Rattle the program then ends, so have the platform start it again (`docker run --restart on-failure`, or `Restart=on-failure` in a systemd unit).

For a line per request use [`log`](../log/README.md), for Prometheus counters [`metrics`](../metrics/README.md).

## Windows (PowerShell)

With `rustc` (1.89 or newer) and the source, from its root folder, in Windows PowerShell 5.1 or newer. `cargo rattle` can't build this program on Windows: it calls C code.

<!-- skip -->
```powershell
$env:STACK_OUT = "$PWD\out"; $env:STACK_BUILD_ONLY = "1"; $env:STACK_RUSTFLAGS = "-C opt-level=3"
powershell -NoProfile -ExecutionPolicy Bypass -File stack\test.ps1 https
New-Item -ItemType Directory -Force $HOME\app | Out-Null
Copy-Item stack\server\running.rs $HOME\app\main.rs
Set-Location $HOME\app
rustc --edition 2024 -C opt-level=3 -L $env:STACK_OUT --extern http=$env:STACK_OUT\libhttp.rlib `
  --extern server=$env:STACK_OUT\libserver.rlib --extern https=$env:STACK_OUT\libhttps.rlib main.rs -o app.exe
$app = Start-Process .\app.exe -PassThru -NoNewWindow
curl.exe -sS --retry 5 --retry-connrefused http://127.0.0.1:8080/
Stop-Process $app
```

It prints `hello`. For HTTPS, the `openssl` that comes with [Git for Windows](https://git-scm.com/download/win) makes the certificate. Then run the program with it:

<!-- skip -->
```powershell
& "C:\Program Files\Git\usr\bin\openssl.exe" req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -pkeyopt ec_param_enc:named_curve `
  -nodes -days 30 -keyout privkey.pem -out fullchain.pem -subj /CN=localhost -addext subjectAltName=DNS:localhost
$app = Start-Process .\app.exe -ArgumentList "127.0.0.1:8443","fullchain.pem","privkey.pem" -PassThru -NoNewWindow
curl.exe -sS --retry 5 --retry-connrefused --cacert fullchain.pem https://localhost:8443/
Stop-Process $app
```

HTTPS with `curl.exe` needs Windows 11 or Server 2022 or newer. `Stop-Process` ends the program at once; Ctrl+C in its own window stops it cleanly. For a public server, run it behind a proxy (step 4, shown for Linux).

## What isn't there yet

- An outside review of TLS or of the server.
- A new certificate without a restart, or one that renews itself.
- A choice of certificate by name (SNI), RSA keys, client certificates.
- A limit on connections per client address (nginx has one). [`middleware`](../middleware/README.md) limits requests.
- A time limit for a handler.

An app with a database and a container: [the guide, part 9](../GUIDE.md#9-ready-for-production). Under load: [LOAD.md](LOAD.md).
