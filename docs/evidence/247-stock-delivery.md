# Stock delivery pressure experiment for #247

[Design](247-video-preview.md#outstanding-delivery-contract) at the #246
base `8e8c011ff8ec464e8282cef5b2a7791b7616c4dc`. Disposable Linux
7.0.0-44-generic x86-64 loopback, Python 3.12.3, locked Waitress 3.0.2
and Ubuntu Caddy 2.6.2-6ubuntu0.24.04.3 extracted without installation.
No product route or original bytes. Use only disposable test state.

## Stock profile

Use the repository's web.server.serving_options with trusted 127.0.0.1
and the matching direct_http or reverse_proxy_https mode. Set Waitress
channel_timeout=12 and cleanup_interval=1. Use a temporary trusted
IP-SAN certificate and verify it at the client. This is the TLS lab site
(ports varied for concurrent runs). Run Caddy from the scratch directory.

```caddyfile
{
    admin off
    auto_https off
    servers {
        protocols h1
        timeouts {
            read_header 5s
            read_body 5s
            write 9s
            idle 15s
        }
    }
}
https://127.0.0.1:18443 {
    bind 127.0.0.1
    tls cert key
    reverse_proxy 127.0.0.1:18080 {
        header_up -Forwarded
    }
}
```

Leave stock forwarding defaults for this single hop. No plugin, buffer
override, server subclass or socket changes. The test did not verify
spoof resistance, renewals, production log redaction or external TLS.

## Repeat the workload

1. Run each server experiment in a fresh systemd user scope with cgroup
   v2 memory accounting. Start Caddy inside that scope for HTTPS only.
   Use separate client processes outside. Host tcp_wmem maximum 4 MiB.
   For playback reuse tests/test_presentations.py's journey and endpoints
   fixtures. Disable schedule restrictions, save and show draft(a), wait
   for the first image. Serve that Flask app through create_server. Reuse
   the fixture login cookie and matching Werkzeug user agent on loopback.
2. Intercept only two synthetic POST paths before Flask dispatch. In a
   request context try one process-wide nonblocking lock. Return 409 on
   contention. While holding it reject with 409 and unlock if less than
   two seconds since admission or the scope's memory.stat sock field is
   at least 8 MiB. Otherwise record monotonic time and write 8 or 144
   chunks of 65,536 identical bytes into a fresh BytesIO. Its idempotent
   close closes storage and releases the lock. Rewind and return Flask
   Response with the native wsgi.file_wrapper, direct_passthrough and exact
   length. Only the ordinary controls exercise actual login enforcement.
3. Issue 360 empty POSTs at 250 ms intervals on fresh HTTP/1.1 connections
   with Connection close, requesting SO_RCVBUF 4096 before connect. Read
   headers, consume refusals and retain every accepted socket. Leave odd
   bodies unread and read 1 KiB from each even body per tick. Mixed starts
   use 512 KiB for 40 seconds then 9 MiB for 50. Large uses 9 MiB throughout.
   The comparison omits starts for 90 seconds. GET /presentations before
   pressure and every other tick. Close all held clients, wait four seconds
   then fully read three 9 MiB retries, each followed by a GET and 2.1 s
   pause, including on the comparison run.
4. Sample memory.current, memory.stat sock, server FD counts and logical
   sizes of open deleted files about every 100 ms. Count pytest/Waitress
   and Caddy FDs, excluding clients and child processes. Scope memory
   includes scheduled runtime, subprocesses and file charges. Check every
   observed delivery against repeating A image bytes, unchanged saved
   snapshot and display on. Fail after three seconds without progress.
   Runs overlapped on this host in separate scopes.

## Sustained starts

Each row had **184 authenticated GETs returning 200**, 75 ordered software
image deliveries including the initial one and three complete recovery
bodies. The longest observed unchanged delivery count spanned 1.42 s.
No deleted-file bytes observed. Final socket charge zero to displayed
precision. Counts below exclude recovery. Latencies are nearest-rank p95
milliseconds including connect and TLS, through body for controls and
refusals. Peaks cover the first 90 seconds, in MiB except FDs.

| Path | Admitted / busy | Busy ms | GET ms | Scope start / peak | Socket peak | Peak FDs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HTTPS comparison | 0 / 0 | — | 60.41 | 90.84 / 166.37 | 0 | 44 |
| HTTPS mixed | 14 / 346 | 47.32 | 60.90 | 91.89 / 195.34 | 15.14 | 44 |
| HTTPS large | 4 / 356 | 45.50 | 61.17 | 91.61 / 221.41 | 12.75 | 44 |
| Direct mixed | 14 / 346 | 1.57 | 16.57 | 82.47 / 172.97 | 10.49 | 33 |
| Direct large | 1 / 359 | 1.35 | 17.02 | 83.64 / 164.46 | 2.51 | 36 |

Both mixed runs admitted 13 small bodies. Small responses can leave the
wrapper quickly. The socket check still saw their outstanding cost.
Caddy logged write timeouts with partial output. A 200 header alone does
not establish success. Direct large held one buffer for the pressure
interval. A stalled client can temporarily deny video to everyone.

The HTTPS peak differences against comparison were 29 and 55 MiB
rounded. These are differences of sampled maxima with noisy subprocess
timing. The comparison itself grew during administration. Neither 8 MiB
socket admission nor the historical 32–64 MiB estimate is a ceiling.
The [qualification plan](247-video-preview.md#aggregate-qualification)
retires that estimate. These workloads qualify no memory profile.
There was no matched direct baseline.

## Repeated pressure and recovery

Keep the same processes for six cycles. Each HTTPS cycle used 80 large
starts over 20 seconds, GET every other start, then the same disconnect,
four-second wait and three full retries with GETs. In 184 seconds, each
cycle admitted three slow clients, returned 77 busy replies and completed
all three retries. Busy p95 was 47.22 ms. All 258 authenticated GETs
succeeded (61.15 ms p95, 151.82 ms maximum). The software endpoint
received 138 ordered images with unchanged selection. The longest observed
unchanged count spanned 1.34 s.

| Cycle | Scope peak MiB | End MiB | Socket peak MiB | Peak server FDs |
| --- | ---: | ---: | ---: | ---: |
| 1 | 198.8 | 159.0 | 12.0 | 47 |
| 2 | 222.0 | 172.7 | 10.3 | 43 |
| 3 | 230.1 | 204.5 | 10.5 | 43 |
| 4 | 231.7 | 199.2 | 10.3 | 43 |
| 5 | 235.8 | 184.5 | 10.2 | 43 |
| 6 | 239.7 | 186.5 | 10.4 | 44 |

Socket charge returned to zero each cycle. No deleted-file bytes observed.
End memory fell after cycle three but sampled peaks continued to rise.
A nine-second write timeout and bounded body count do not establish an
appliance memory limit. There is no matched 184-second control run.

To isolate transport, replace the application with plain Flask returning
a fixed small control response, omit runtime and playback and run six
cycles of 48 large starts over 12 seconds, two seconds disconnected and
three full retries as above. HTTPS scope peaks were 111.0, 119.5, 121.1,
120.6, 121.9 and 121.3 MiB. Peak FDs stayed at 24. Direct peaks were
100.6, 104.2, 113.7, 117.1, 116.6 and 127.4 MiB with at most 13 FDs.
All 18 full retries per mode completed. Socket charges returned to zero
each cycle. The final direct increase warranted a longer repetition check.

In a fresh isolated direct run repeat 20 shorter cycles of eight large
starts over two seconds, close, wait 150 ms, fully read one large retry,
GET and pause 2.1 s. Each cycle admitted one slow body and refused seven.
All 20 retries completed. Peaks stepped up from 82.5 MiB in cycle one
to 127.6 in cycle eleven, then stayed between 130.5 and 131.1 MiB for
the last nine. End socket charge was zero and end FD count 11 each time.

These short runs demonstrate transport stability after warm-up under the
specified loads. Require longer matched installed runs to resolve combined
peak growth, include real IPC, reader and decoder costs, exercise service
cgroup placement across restarts and set acceptance budgets. A software
endpoint checks scheduled progression only. No physical display, browser
preview, audio, live mount or installed privilege evidence here.
