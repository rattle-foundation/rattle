# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Linux integration test for the update procedure in server/README.md. Run via test.py --update."""
from contextlib import ExitStack
import os
from pathlib import Path
import select
import signal
import subprocess
import time


def line(process):
    if not select.select([process.stdout], [], [], 10)[0]:
        raise SystemExit('timed out waiting for the server')
    text = process.stdout.readline()
    if not text:
        raise SystemExit('server exited early')
    return text.strip()


def tell(process, command):
    process.stdin.write(command + '\n')
    process.stdin.flush()


def drain(process):
    tell(process, 'stop')
    if line(process) != 'drained' or process.wait(timeout=10) != 0:
        raise SystemExit('server failed to drain or received another POST')


def run(work, running):
    here = Path(__file__).resolve().parent
    program = work / 'update'
    subprocess.run(['rustc', '--edition', '2024', '-D', 'warnings', '-L', work, '--extern', 'http',
                    '--extern', 'server', here / 'update.rs', '-o', program], check=True)
    # Only nginx needs the front socket. Give it a private name instead of
    # reserving a TCP port and dropping the listener before nginx can bind.
    conf = work / 'update.conf'
    log = work / 'access.log'
    conf.write_text('''daemon off;
worker_processes 1;
pid update.pid;
error_log stderr;
events {}
http {
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    uwsgi_temp_path uwsgi;
    scgi_temp_path scgi;
    log_format route '$pid $request_method $uri $status $upstream_addr';
    access_log access.log route;
    server {
        listen unix:frontend.sock ssl;
        ssl_certificate server.pem;
        ssl_certificate_key server.key;
        location / { proxy_next_upstream off; include current.conf; }
    }
}
''', encoding='ascii')
    nginx = ['nginx', '-e', 'stderr', '-p', work, '-c', conf]
    url = 'https://localhost'
    curl = ['curl', '-q', '--noproxy', '*', '-fsS', '--unix-socket', 'frontend.sock',
            '--cacert', work / 'ca.pem', '--max-time', '20']

    def configure(backend):
        candidate = work / 'next.conf'
        candidate.write_text(f'proxy_pass http://127.0.0.1:{backend};\n', encoding='ascii')
        candidate.replace(work / 'current.conf')
        subprocess.run([*nginx, '-t', '-q'], cwd=work, check=True)

    def ready(expected, previous=None):
        # New connections can still reach the previous worker during a reload. A 5xx,
        # connection error or unknown response is never an acceptable transition.
        end = time.monotonic() + 8
        while time.monotonic() < end:
            answer = subprocess.check_output([*curl, url + '/ready'], cwd=work, text=True)
            if answer == expected:
                return
            if answer != previous:
                raise SystemExit(f'unexpected response during reload: {answer!r}')
            time.sleep(0.02)
        raise SystemExit(f'no answer from {expected}')

    with ExitStack() as stack:
        def start(name):
            app = stack.enter_context(running([program, name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
            return app, int(line(app))

        old, a = start('old')
        new, b = start('new')
        configure(a)
        proxy = stack.enter_context(running(nginx, cwd=work))
        # nginx -t can leave an empty pid file before the master binds.
        pid_file = work / 'update.pid'
        for _ in range(100):
            if proxy.poll() is not None:
                raise SystemExit('nginx exited during startup')
            if pid_file.exists() and pid_file.read_text().strip() == str(proxy.pid):
                break
            time.sleep(0.02)
        else:
            raise SystemExit('nginx did not publish its pid')
        ready('old')
        # Rehearse rollback before committing a write. Wait for the actual worker,
        # not a guessed sleep or a successful return from `nginx -s reload`.
        for backend, current, previous, saving in [(b, 'new', 'old', False), (a, 'old', 'new', False),
                                                    (b, 'new', 'old', True)]:
            pid = int(log.read_text().splitlines()[-1].split()[0])
            worker = os.pidfd_open(pid)
            stack.callback(os.close, worker)
            if saving:
                request = stack.enter_context(running([*curl, '--data', 'receipt-17', url + '/save'],
                                                      cwd=work, stdout=subprocess.PIPE))
                if line(old) != 'started':
                    raise SystemExit('the POST did not reach the old server')
            configure(backend)
            proxy.send_signal(signal.SIGHUP)
            ready(current, previous)
            if saving:
                tell(old, 'finish')
                if request.communicate(timeout=10)[0] != b'receipt-17' or request.returncode:
                    raise SystemExit('lost the in-flight response')
            if not select.select([worker], [], [], 10)[0]:
                raise SystemExit('old nginx worker did not finish')
        drain(old)
        ready('new')
        drain(new)
        proxy.send_signal(signal.SIGQUIT)
        if proxy.wait(timeout=10):
            raise SystemExit('nginx failed to shut down')
        posts = [line.split()[1:] for line in log.read_text().splitlines() if ' POST ' in line]
        if posts != [['POST', '/save', '201', f'127.0.0.1:{a}']]:
            raise SystemExit(f'unexpected writes in access log: {posts}')
        print('ok: switch, rollback, switch with a POST in flight; one 201 from old, new ready, zero cut off')
