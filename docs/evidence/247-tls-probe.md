# Downstream HTTPS experiment for #247

[Design and deployment](247-video-preview.md#https-proxy) · Synthetic
loopback traffic only. No PostcardScene route, login, media, reader or
production module. Do not expose this lab. The probe trusts a size header
and checks timing only. Use a disposable unprivileged account in isolation.

## Observations

Ubuntu noble nginx and nginx-dev 1.24.0-2ubuntu7.23, Linux
7.0.0-44-generic x86-64, Python 3.12.3, Waitress 3.0.2.
Two nginx workers. Verified local certificate. Offered h2 first and
negotiated http/1.1 throughout. Each row held a fresh TLS connection
open with 4096 requested receive bytes. Start times at module admission.
Last column samples Linux TIOCOUTQ immediately before final close.

| POST in run order | HUP at ~300 ms | Retirement ms | Pending bytes |
| --- | --- | ---: | ---: |
| 9 MiB unread | yes | 8006 | 1789244 |
| 9 MiB, read up to 4096 every 100 ms after contention | no | 8012 | 1479996 |
| 512 KiB unread | yes | 8014 | 520471 |
| Withheld one-byte request body | no | 8014 | 0 |
| 512 KiB unread | yes | 8013 | 520471 |
| 9 MiB unread | yes | 8010 | 1789244 |

- At 300 ms both small responses had **no live upstream connection**.
  Only the duplicate held the TLS socket. The old worker stayed until
  retirement. For each row eight concurrent starts returned 409, a
  separate control POST returned 200 in 1.60–1.89 ms and ss at 8.2 s
  showed no active transfer or nonzero Send-Q before closing the client.
  Each fresh 9 MiB recovery succeeded. No upstream call for missing body.
- Eight simultaneous unread starts on an idle proxy yielded one sample
  upstream. At 250 ms Send-Q was 2,633,728 upstream and 1,789,244 TLS,
  proxy upstream Recv-Q 64,512. Reset the clients, then reset seven
  further TLS transfers at ~60 ms each. Those seven retired in 61–81 ms.
  Twenty subsequent full bodies 60 ms apart retired in 20–21 ms. Count
  39 sample calls overall. A full client reads Content-Length then closes,
  so this includes peers closing without waiting for TLS close_notify.
- Active worker FDs rose from 8 to 12 for large transfers and 10 for
  detached small responses. Final workers and combined Python client/server
  returned to eight each. No deleted files seen at snapshots, body and
  proxy directories empty. These are point samples. No RSS, acoustic,
  integrated authorization, installed ARM64 or internet-latency claim.
- Earlier iteration waited on TIOCOUTQ alone. A reset left a stale 28,405
  count despite TCP teardown, delaying admission to timeout and breaking
  recovery. Check terminal TCP state too. Keep explicit epoll removal
  because the duplicate outlives nginx's original descriptor. Treat any
  alert, stale callback or unverified detach as a qualification failure.

A second run from the documented blocks in a clean scratch directory
produced 39 sample calls, retirement in 8008–8016 ms across the six
rows, no nonzero queues at the six post-cutoff checks and control 200
in 1.53–1.73 ms. No nginx alerts in either final run.

## Reproduce

From the repository with locked Python dependencies set
`PY=$PWD/.venv/bin/python`. In an empty private scratch directory on
Ubuntu 24.04 with gcc, make, OpenSSL, iproute2 and nginx runtime libraries,
save the four blocks below as config, guard.c, nginx.conf and probe.py.
Use matching archive packages for the measured build. Requalify other
builds. Verify loopback ports 18443 and 18080 are unused. Run in Bash.

```bash
set -e
base=$PWD
/usr/bin/apt download nginx nginx-dev libpcre2-dev zlib1g-dev
for f in *.deb; do dpkg-deb -x "$f" .; done
mkdir guard
mv config guard.c guard/
touch slot
sed -i "s|@BASE@|$base|g" guard/guard.c nginx.conf
(
    cd usr/share/nginx/src
    source conf_flags
    bash configure "${NGX_CONF_FLAGS[@]}" \
        --with-cc-opt="-I$base/usr/include -I$base/usr/include/x86_64-linux-gnu" \
        --with-ld-opt="-L$base/usr/lib/x86_64-linux-gnu" \
        --add-dynamic-module="$base/guard"
    make -f objs/Makefile modules
    cp objs/ngx_http_guard_module.so "$base/"
)
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
    -addext subjectAltName=DNS:localhost -keyout key -out cert
usr/sbin/nginx -p "$base/" -c nginx.conf -t
"$PY" -u probe.py >out 2>log
grep retire log
grep -c '^upstream' out
find body proxy -type f
```

Compare out (ss, /proc, control seconds and upstream calls) to log
(retirement milliseconds, queue bytes and generation changes). Discard
the private directory including its test key afterwards.

## config

```sh
ngx_module_type=HTTP
ngx_module_name=ngx_http_guard_module
ngx_module_srcs="$ngx_addon_dir/guard.c"
. auto/module
```

## guard.c

```c
#include <ngx_config.h>
#include <ngx_core.h>
#include <ngx_http.h>
#include <sys/file.h>

typedef struct {
    ngx_event_t tick;
    ngx_connection_t *live;
    ngx_msec_t start;
    int sock, lock;
} sample;

extern ngx_module_t ngx_http_guard_module;

static void detached(void *data) {
    sample *s = data;
    s->live = NULL;
}

static void check(ngx_event_t *ev) {
    sample *s = ev->data;
    ngx_msec_t age = ngx_current_msec - s->start;
    int q = -1;
    struct linger normal = {0, 0};

    if (s->live && age >= 8000) {
        ngx_connection_t *c = s->live;
        c->read->timedout = 1;
        c->close = 1;
        c->error = 1;
        c->read->handler(c->read);
    }
    if (!s->live) {
        struct tcp_info info;
        socklen_t len = sizeof info;
        int reset = getsockopt(s->sock, IPPROTO_TCP, TCP_INFO, &info, &len) == 0
                    && info.tcpi_state == TCP_CLOSE;
        if (ioctl(s->sock, TIOCOUTQ, &q) == 0 && q == 0) {
            setsockopt(s->sock, SOL_SOCKET, SO_LINGER, &normal, sizeof normal);
        } else if (!reset && age < 8000) {
            ngx_add_timer(ev, 20);
            return;
        }
        ngx_log_error(NGX_LOG_NOTICE, ev->log, 0, "retire age=%M q=%d", age, q);
        close(s->sock);
        close(s->lock);
        ngx_free(s);
        return;
    }
    ngx_add_timer(ev, 20);
}

/* A dup keeps the underlying file alive past nginx close. */
static void unwatch(void *data) {
    ngx_connection_t *c = data;
    if (c->read->active || c->write->active) {
        if (ngx_del_conn(c, 0) != NGX_OK) {
            ngx_log_error(NGX_LOG_ALERT, c->log, 0, "cannot detach sample");
        }
    }
}

static ngx_int_t admit(ngx_http_request_t *r) {
    ngx_connection_t *c = r->connection;
    ngx_pool_cleanup_t *cl, *watch;
    struct linger abortive = {1, 0};
    sample *s;
    int lock, sock;

    if (r->uri.len != 7 || ngx_strncmp(r->uri.data, "/sample", 7))
        return NGX_DECLINED;
    if (r != r->main || r->http_version != NGX_HTTP_VERSION_11
        || r->method != NGX_HTTP_POST || !c->ssl)
        return NGX_HTTP_BAD_REQUEST;
    lock = open("@BASE@/slot", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (lock < 0) return 503;
    if (flock(lock, LOCK_EX | LOCK_NB)) {
        int status = errno == EWOULDBLOCK ? 409 : 503;
        close(lock);
        return status;
    }
    sock = fcntl(c->fd, F_DUPFD_CLOEXEC, 0);
    cl = ngx_pool_cleanup_add(c->pool, 0);
    watch = ngx_pool_cleanup_add(r->pool, 0);
    if (sock < 0 || !cl || !watch || !ngx_del_conn ||
        setsockopt(sock, SOL_SOCKET, SO_LINGER, &abortive, sizeof abortive)
        || !(s = ngx_calloc(sizeof *s, ngx_cycle->log))) {
        if (sock >= 0) close(sock);
        close(lock);
        return 503;
    }
    r->keepalive = 0;
    s->sock = sock;
    s->lock = lock;
    s->live = c;
    s->start = ngx_current_msec;
    ngx_http_set_ctx(r, s, ngx_http_guard_module);
    s->tick.handler = check;
    s->tick.log = ngx_cycle->log;
    s->tick.data = s;
    watch->handler = unwatch;
    watch->data = c;
    cl->handler = detached;
    cl->data = s;
    ngx_add_timer(&s->tick, 20);
    return NGX_DECLINED;
}

static ngx_int_t stamp(ngx_http_request_t *r, ngx_http_variable_value_t *v,
    uintptr_t data) {
    sample *s = ngx_http_get_module_ctx(r, ngx_http_guard_module);
    if (!s) {
        v->not_found = 1;
        return NGX_OK;
    }
    v->data = ngx_pnalloc(r->pool, NGX_INT_T_LEN);
    if (!v->data) return NGX_ERROR;
    v->len = ngx_sprintf(v->data, "%M", s->start) - v->data;
    v->valid = 1;
    v->not_found = 0;
    return NGX_OK;
}

static ngx_int_t declare(ngx_conf_t *cf) {
    ngx_str_t name = ngx_string("sample_time");
    ngx_http_variable_t *v = ngx_http_add_variable(cf, &name, 0);
    if (!v) return NGX_ERROR;
    v->get_handler = stamp;
    return NGX_OK;
}

static ngx_int_t install(ngx_conf_t *cf) {
    ngx_http_core_main_conf_t *m =
        ngx_http_conf_get_module_main_conf(cf, ngx_http_core_module);
    ngx_http_handler_pt *h =
        ngx_array_push(&m->phases[NGX_HTTP_PREACCESS_PHASE].handlers);
    if (!h) return NGX_ERROR;
    *h = admit;
    return NGX_OK;
}

static ngx_http_module_t ctx = {declare, install, NULL, NULL, NULL, NULL, NULL, NULL};
ngx_module_t ngx_http_guard_module = {
    NGX_MODULE_V1, &ctx, NULL, NGX_HTTP_MODULE,
    NULL, NULL, NULL, NULL, NULL, NULL, NULL, NGX_MODULE_V1_PADDING
};
```

## nginx.conf

```nginx
load_module @BASE@/ngx_http_guard_module.so;
pid @BASE@/master.pid;
error_log stderr notice;
worker_processes 2;
events { worker_connections 256; }
http {
    access_log off;
    client_body_temp_path @BASE@/body;
    proxy_temp_path @BASE@/proxy;
    fastcgi_temp_path @BASE@/fastcgi;
    uwsgi_temp_path @BASE@/uwsgi;
    scgi_temp_path @BASE@/scgi;
    server {
        listen 127.0.0.1:18443 ssl;
        ssl_certificate @BASE@/cert;
        ssl_certificate_key @BASE@/key;
        ssl_protocols TLSv1.2 TLSv1.3;
        server_name localhost;
        add_header Strict-Transport-Security "max-age=31536000" always;
        if ($host != localhost) { return 400; }
        client_header_timeout 5s;
        client_body_timeout 10s;
        keepalive_timeout 15s;
        proxy_http_version 1.1;
        proxy_set_header Connection close;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Forwarded "";
        proxy_set_header X-Preview-Guard $sample_time;
        proxy_next_upstream off;
        proxy_buffering off;
        proxy_ignore_headers X-Accel-Buffering X-Accel-Redirect;
        proxy_max_temp_file_size 0;
        proxy_buffer_size 16k;
        proxy_buffers 8 16k;
        location = /sample {
            keepalive_timeout 0;
            lingering_close off;
            client_max_body_size 4k;
            client_body_buffer_size 8k;
            proxy_pass http://127.0.0.1:18080;
        }
        location / { proxy_pass http://127.0.0.1:18080; }
    }
}
```

## probe.py

```python
import concurrent.futures
import os
import pathlib
import signal
import socket
import ssl
import struct
import subprocess
import threading
import time
from io import BytesIO
from time import monotonic as now

from waitress import create_server


def app(env, start):
    if env["PATH_INFO"] == "/sample":
        assert 0 <= now() * 1000 - int(env["HTTP_X_PREVIEW_GUARD"]) < 8000
        size = int(env.get("HTTP_X_SIZE", 9437184))
        assert size in (524288, 9437184)
        print("upstream", size, round(now(), 3))
    else:
        assert "HTTP_X_PREVIEW_GUARD" not in env
        size = 2
    assert env["wsgi.url_scheme"] == "https"
    start(
        "200 OK",
        [("Content-Length", str(size)), ("Content-Type", "application/octet-stream")],
    )
    return env["wsgi.file_wrapper"](BytesIO(b"x" * size), 65536)


srv = create_server(
    app,
    host="127.0.0.1",
    port=18080,
    trusted_proxy="127.0.0.1",
    trusted_proxy_headers={"x-forwarded-host", "x-forwarded-for", "x-forwarded-proto"},
)
threading.Thread(target=srv.run, daemon=True).start()
ctx = ssl.create_default_context(cafile="cert")
ctx.set_alpn_protocols(["h2", "http/1.1"])


def post(path="/sample", size=9437184, slow=False, partial=False):
    c = socket.socket()
    if slow:
        c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    c.settimeout(12)
    c.connect(("127.0.0.1", 18443))
    s = ctx.wrap_socket(c, server_hostname="localhost")
    assert s.selected_alpn_protocol() == "http/1.1"
    s.sendall(
        f"POST {path} HTTP/1.1\r\nHost: localhost:18443\r\nX-Preview-Guard: 1\r\nX-Size: {size}\r\nContent-Length: 1\r\n\r\n".encode()
        + (b"" if partial else b"x")
    )
    if slow:
        return s
    with s:
        b = s.makefile("rb")
        status = int(b.readline().split()[1])
        for line in b:
            if line == b"\r\n":
                break
            if line.lower().startswith(b"content-length:"):
                n = int(line.split()[1])
        assert len(b.read(n)) == n
        if status == 200:
            assert n == (size if path == "/sample" else 2)
        return status


def snap():
    print(
        subprocess.check_output(
            ["ss", "-Hntap", "sport = :18443 or sport = :18080 or dport = :18080"],
            text=True,
        )
        .replace("LISTEN", "listen")
        .splitlines()[:200]
    )
    for pid in pathlib.Path(
        f"/proc/{ng.pid}/task/{ng.pid}/children"
    ).read_text().split() + [os.getpid()]:
        f = list(pathlib.Path(f"/proc/{pid}/fd").iterdir())
        print(
            pid,
            len(f),
            [
                os.readlink(i)
                for i in f
                if i.is_symlink() and "deleted" in os.readlink(i)
            ],
        )


ng = subprocess.Popen(
    ["usr/sbin/nginx", "-p", os.getcwd() + "/", "-c", "nginx.conf", "-g", "daemon off;"]
)
try:
    time.sleep(0.2)
    assert ng.poll() is None
    snap()
    for mode in ["unread", "trickle", "small", "partial", "small", "unread"]:
        print(mode, now())
        s = post(
            size=524288 if mode == "small" else 9437184,
            slow=True,
            partial=mode == "partial",
        )
        t = now()
        time.sleep(0.3)
        snap()
        if mode in ("small", "unread"):
            ng.send_signal(signal.SIGHUP)
            time.sleep(0.3)
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            assert list(pool.map(lambda i: post(), range(8))) == [409] * 8
        a = now()
        print("control", post("/"), now() - a)
        if mode == "trickle":
            while now() - t < 8:
                s.recv(4096)
                time.sleep(0.1)
        time.sleep(max(0, 8.2 - (now() - t)))
        snap()
        assert post() == 200
        s.close()
        time.sleep(0.06)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        clients = list(pool.map(lambda i: post(slow=True), range(8)))
    time.sleep(0.25)
    snap()
    for c in clients:
        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        c.close()
    time.sleep(0.15)
    for i in range(7):
        s = post(slow=True)
        time.sleep(0.06)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        s.close()
        time.sleep(0.1)
    for i in range(20):
        assert post() == 200
        time.sleep(0.06)
    snap()
finally:
    ng.terminate()
    ng.wait()
```
