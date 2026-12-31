# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Run the same requests with curl and Chrome, directly and through nginx. Add --https for TLS."""

import argparse
from contextlib import ExitStack, closing, contextmanager
from functools import partial
from http.client import parse_headers
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
STACK = HERE.parents[1]
sys.path.insert(0, str(STACK))
from chrome import Chrome  # noqa: E402


def check(client, request):
    def expect(method, path, status, text, *, allow=None, body=None):
        # HEAD keeps the length of the handler's text, in bytes, but not the text.
        want = [status, "" if method == "HEAD" else text, str(len(text.encode())), allow]
        got = request(method, path, body)
        if got != want:
            raise SystemExit(f"FAIL {client} {method} {path} (status, body, Content-Length, Allow): "
                             f"got {got!r}, expected {want!r}")

    expect("GET", "/bin/%D1%91%20A", 200, "ё A")
    expect("GET", "/docs/a/b%20c", 200, "a/b c")
    expect("HEAD", "/bin/42", 200, "42")
    expect("HEAD", "/status", 200, "up")
    expect("GET", "/status", 405, "method not allowed", allow="HEAD")
    expect("PATCH", "/bin/12", 405, "method not allowed", allow="GET, POST, HEAD")
    expect("PUT", "/docs/intro", 405, "method not allowed", allow="GET, HEAD")
    expect("GET", "/missing", 404, "not found")
    expect("POST", "/bin/12", 201, "ok", body="ok")
    print(f"ok {client}")


CURL = ["curl", "-q", "-4", "-sS", "--noproxy", "*", "--max-time", "10"]


def curl(origin, method, path, body, *, h2=False, ca=None):
    args = [*CURL, "--include"]
    if ca:
        args += ["--cacert", ca, "--http2" if h2 else "--http1.1"]
    else:
        args += ["--http2-prior-knowledge" if h2 else "--http1.1"]
    args += ["--head"] if method == "HEAD" else ["-X", method]
    if body is not None:
        args += ["--data-binary", body]
    response = BytesIO(subprocess.check_output([*args, origin + path]))
    version, status, *_ = response.readline().split()
    if version != (b"HTTP/2" if h2 else b"HTTP/1.1"):
        raise SystemExit(f"FAIL curl {method} {path}: unexpected protocol {version!r}")
    headers = parse_headers(response)
    return [int(status), response.read().decode(), headers.get("Content-Length"), headers.get("Allow")]


def fetch(chrome, method, path, body, *, protocol):
    options = {"method": method, "body": body, "cache": "no-store", "redirect": "error"}
    url = json.dumps(path)
    answer = chrome.evaluate(f"""performance.clearResourceTimings();
        fetch({url}, {json.dumps(options)})
        .then(async r => [r.status, await r.text(), r.headers.get('Content-Length'), r.headers.get('Allow')])
        .catch(String)""")
    if isinstance(answer, list):
        # A successful fetch alone wouldn't catch a fallback from h2 to HTTP/1.1.
        chrome.wait(f"performance.getEntriesByName(location.origin + {url}, 'resource')[0]?.nextHopProtocol",
                    protocol, f"Chrome {method} {path} protocol", timeout=3)
    return answer


def both(chrome, origin, where, *, ca=None, h2=False):
    protocol = "h2" if h2 else "http/1.1"
    check(f"curl {where} {protocol}", partial(curl, origin, ca=ca, h2=h2))
    page = chrome.page("Page.navigate", {"url": origin + "/"})
    if "errorText" in page:
        raise SystemExit(f"FAIL Chrome opening {origin}: {page['errorText']}")
    chrome.wait("[location.origin, document.body?.textContent]", [origin, "home"], f"opening {origin}")
    check(f"Chrome {where} {protocol}", partial(fetch, chrome, protocol=protocol))


def certificates(work):
    """Trust a short-lived CA in the test browser's home, never in the user's."""
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=work, check=True)

    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
            "-keyout", "ca.key", "-out", "ca.pem", "-days", "1", "-subj", "/CN=Rattle test CA",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign")
    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", "server.key")
    openssl("req", "-new", "-key", "server.key", "-subj", "/CN=localhost", "-out", "server.csr")
    (work / "server.ext").write_text("subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\n"
                                     "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n", encoding="ascii")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-CAcreateserial", "-days", "1", "-extfile", "server.ext", "-out", "server.pem")
    home = work / "home"
    db = home / ".pki/nssdb"
    db.mkdir(parents=True)
    subprocess.run(["certutil", "-N", "-d", f"sql:{db}", "--empty-password"], check=True)
    subprocess.run(["certutil", "-A", "-d", f"sql:{db}", "-t", "C,,", "-n", "Rattle test CA",
                    "-i", work / "ca.pem"], check=True)
    return {**os.environ, "HOME": str(home), "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache")}


def wrong_name(chrome, ca, port):
    # The certificate is valid for localhost, not for its IP address.
    url = f"https://127.0.0.1:{port}/"
    result = subprocess.run([*CURL, "--cacert", ca, url], capture_output=True)
    if result.returncode != 60:
        raise SystemExit(f"FAIL curl: expected a certificate error, got {result.returncode}: {result.stderr!r}")
    error = chrome.page("Page.navigate", {"url": url}).get("errorText")
    if error != "net::ERR_CERT_COMMON_NAME_INVALID":
        raise SystemExit(f"FAIL Chrome: expected a certificate name error, got {error!r}")
    print("ok curl and Chrome refuse the wrong certificate name")


@contextmanager
def running(command, **options):
    with subprocess.Popen(command, **options) as process:
        try:
            yield process
        finally:
            process.terminate()


@contextmanager
def through_nginx(work, server_port, https):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    # Keep even a system nginx's logs, pid and temporary files out of system directories.
    config = work / "nginx.conf"
    scheme = "https" if https else "http"
    tls = """
        http2 on;
        ssl_certificate server.pem;
        ssl_certificate_key server.key;
        ssl_protocols TLSv1.3;
        proxy_ssl_protocols TLSv1.3;
        proxy_ssl_trusted_certificate ca.pem;
        proxy_ssl_verify on;
        proxy_ssl_server_name on;
        proxy_ssl_name localhost;""" if https else ""
    config.write_text(f"""daemon off;
master_process off;
pid nginx.pid;
error_log stderr;
events {{}}
http {{
    access_log off;
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    uwsgi_temp_path uwsgi;
    scgi_temp_path scgi;
    server {{
        listen 127.0.0.1:{port}{" ssl" if https else ""};{tls}
        location / {{ proxy_http_version 1.1; proxy_pass {scheme}://127.0.0.1:{server_port}; }}
    }}
}}
""", encoding="ascii")
    with running(["nginx", "-e", "stderr", "-p", work, "-c", config]) as proxy:
        for _ in range(100):
            if proxy.poll() is not None:
                raise SystemExit("nginx failed to start")
            if (work / "nginx.pid").exists():
                yield port
                return
            time.sleep(0.05)
        raise SystemExit("timed out starting nginx")


def main(work, https):
    http2 = b"HTTP2" in subprocess.check_output(["curl", "-q", "--version"])
    if https and (sys.platform != "linux" or not http2 or not shutil.which("nginx")):
        raise SystemExit("--https needs Linux, curl with HTTP/2 and nginx with SSL and HTTP/2")
    browser_env = certificates(work) if https else None
    env = {**os.environ, "STACK_OUT": str(work), "STACK_BUILD_ONLY": "1"}
    subprocess.run([STACK / "test.sh", "https" if https else "server"], env=env, check=True)
    program = work / "routes"
    extra = ["--cfg", "https", "--extern", "https"] if https else []
    subprocess.run(["rustc", "--edition", "2024", "-D", "warnings", "-L", work,
                    "--extern", "http", "--extern", "server", *extra, HERE / "routes.rs", "-o", program], check=True)
    with running([program], cwd=work, stdout=subprocess.PIPE) as server, ExitStack() as stack:
        port = int(server.stdout.readline())
        targets = [(port, "direct")]
        if shutil.which("nginx"):
            targets.append((stack.enter_context(through_nginx(work, port, https)), "through nginx"))
        else:
            print("skipped proxy: nginx not on PATH")
        if https:
            ca = work / "ca.pem"
            for h2 in (False, True):
                flags = () if h2 else ("--disable-http2",)
                with closing(Chrome(work / ("h2" if h2 else "h1"), env=browser_env, flags=flags)) as chrome:
                    for target, where in targets:
                        both(chrome, f"https://localhost:{target}", where, ca=ca, h2=h2)
                    if h2:
                        wrong_name(chrome, ca, port)
        else:
            with closing(Chrome(work / "profile")) as chrome:
                for target, where in targets:
                    both(chrome, f"http://127.0.0.1:{target}", where)
            if http2:
                check("curl HTTP/2 direct", partial(curl, f"http://127.0.0.1:{port}", h2=True))
            else:
                print("skipped HTTP/2: curl has no HTTP/2")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--https", action="store_true", help="require TLS and both HTTP versions on both paths")
    mode.add_argument("--update", action="store_true", help="switch between two servers behind nginx on Linux")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        if args.update:
            import update
            if not hasattr(os, "pidfd_open") or not shutil.which("nginx"):
                parser.error("--update needs Linux with pidfd_open and nginx")
            work = Path(folder)
            certificates(work)
            env = {**os.environ, "STACK_OUT": folder, "STACK_BUILD_ONLY": "1"}
            subprocess.run([STACK / "test.sh", "server"], env=env, check=True)
            update.run(work, running)
        else:
            main(Path(folder), args.https)
