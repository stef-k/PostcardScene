# A muted folder sample in Prepare photos (#247)

Design for review against `8e8c011ff8ec464e8282cef5b2a7791b7616c4dc`.
No feature ships here. #246 is complete. #237 still owns integrated acceptance.

**Support opt-in HTTPS and direct delivery.** Use one authenticated
POST per start, one disposable setup reader and one short-lived browser Blob.
Show up to two seconds from the beginning.
For larger MP4s, include a fixed tail as well as the beginning. An ordinary
end-indexed recording otherwise looks broken. No container rewriting, codec
dependency, transcoding, media service, renderer URL or server-side lease.

## What the administrator gets

- In the [existing summary](../ui-design.md#prepare-photos-246-design),
  offer **Preview one video muted** on each acknowledged whole-folder row,
  even before photo review. Never offer it for individual
  picks, browsing alone or a saved presentation. Explain that only photos
  will play on the frame. Do no video discovery or loading until activation.
- Use one keyboard-operable start/stop control with the folder in its
  accessible name, inline contained video and announced loading, playing
  and terminal status. Keep focus stable. Stop works during loading too.
  Starting another retires the first. Retry always requires another gesture.
- Use the existing autosave ordering. Wait for acknowledgement and require
  the same selected row before starting. Never mutate the draft, issue or
  invalidate photo review proof, block removal or make Save depend on video.
  Video-only folders still fail photo eligibility. Preserve exact picks,
  coverage decisions, grouping, Fit/Fill and activation semantics.
- Explain separately when no video was found in a complete search, formats
  are unsupported, the search or byte budget ran out, storage disappeared,
  the selection changed, the reader is busy/unavailable or time ran out.
  For incomplete bytes that fail decoding say the bounded sample could not
  play in this browser. Never diagnose a corrupt original from a prefix.
  A partial sample that starts then stalls is also limited. Distinguish
  complete-file decode failure from absence. Retry may select the same
  unsupported first candidate.
  Offer a narrower folder for limits and retry after storage recovery.

## Video preview memory budget

Add one labelled **Video preview memory budget** selector under **Settings →
Advanced**. Propose 64, 128, 256 and 512 MiB with 128 MiB intended for new
and upgraded installations, subject to qualification. Explain that this is
an incremental appliance memory budget. Larger samples may play more clips
and disclose more original bytes, including more whole files. They cannot
guarantee decoding. Saving neither allocates memory nor enables export.

Reuse the login-protected, CSRF-checked FlaskForm and separate save action
pattern in `web/settings.py` and `settings.html`. Show the saved choice,
accessible errors and save confirmation. Reject missing, repeated or
unknown choices without changing any settings. Persist only the selected
integer MiB in the singleton `ApplicationSettings` via `settings.py` and
short transactions. Use an explicit Alembic migration with a constrained
integer and qualified default. Verify fresh install, upgrade, restart and
restore preserve valid choices and unrelated state. Never repair on startup.

Use one Flask-independent typed policy beside those settings. Own the
default, allowed values, strict integer validation and immutable derived
limits there. Generate form choices and live model constraints from it.
Check the frozen migration against it at introduction. No second setting
in operator config, per-limit controls, generic registry or JS limit table.
Keep export permission, supported deployment constraints and playback
reserve under trusted host control through `configuration.py`. A restored
choice cannot authorize export or override host limits.

For each start, web reads the policy under the slot before discovery.
Send its identity (choice and mapping version) internally with the scope.
The listener independently resolves the current setting and requires a
match before spawn. Pass the snapshot to the worker. Recheck in web before
release. Reject invalid, missing, stale or incompatible policy without
falling back to a larger allowance. Discard changed results and invite a
fresh start. Saves apply to subsequent starts without restart. Already
released responses retain their bounds. Supply browser caps from the same
policy in the editor and reject stale policy identity on response headers
before consuming the body. Refresh stale editor limits before retry.
Never accept limits or a profile selector from a preview request.

## Host permission for original bytes

**Off on new and upgraded installations.** Keep #235 re-encoded photos
unchanged. #22 MEDIA_ALLOWED_ROOTS authorizes storage access only. Make
this separate administrator export capability available solely on a
managed #131 installation with the
qualified transport below. Otherwise explain unavailability in the summary,
omit Start and reject authenticated video POSTs with 403 before IPC or
discovery. Never infer consent from login, CSRF, a draft, a Source, the
LAN switch, a forwarded header or a UI acknowledgement.

For implementation, extend the [production guide](../operations/runtime.md#production-control-plane-131)
and installation/recovery guidance with this procedure.

1. Audit **all** approved local and mounted roots and their writers.
   Any logged-in administrator or compromised session can repeat starts
   across provisional folders without photo review or Save. Original
   windows can contain audio, location, an entire short file or unrelated
   data behind plausible signatures. The reviewer recovered coordinates
   and decoded AAC. Warn before Start. Mute, Stop and two seconds govern
   only the UI. Delivered bytes can be retained indefinitely.
2. Keep loopback by default. A non-loopback direct bind additionally requires
   WEB_ALLOW_INSECURE_REMOTE_HTTP=True on a deliberately trusted private
   LAN. Passwords, sessions and originals all travel in plaintext.
   Never downgrade HTTPS to obtain preview or put a proxy in front of
   direct mode. Preserve trusted Hosts, cookie and forwarding rules.
3. With both services stopped, explicitly create
   `/etc/postcardscene/video-export` as root:postcardscene 0640 containing
   exactly one LF-terminated ASCII line, `direct-loopback` for direct loopback,
   `direct-plaintext-lan` for a remote direct bind
   or `https-caddy-v1` for reverse_proxy_https only. Restart both. This single
   approval covers every current and future approved root. Remove it
   before changing roots, transport or restoring, then reassess locally.
   Exclude it from backups and provisioning defaults. To revoke, stop
   web, remove approval and restart runtime then web. No recall of bytes.
4. Both processes independently check the actual trusted serving mode,
   bind and approval before allowing video. Pass validated host policy
   through load_runtime_config. Follow the local CEC approval precedent,
   checking protected ancestors, no links, regular single-link file,
   exact owner, mode and bounded contents. Fail closed on any mismatch.
   Recheck approval per start in web and listener before spawn, and in
   web before release. Additionally require the installed web UID via
   SO_PEERCRED for video, since shared group membership alone is broader.

## Authority and selection

Follow [draft authorization](../architecture/control-plane-and-security.md#authorization-and-concurrency).
Require same-origin authenticated CSRF POST with only opaque draft ID,
revision and whole-folder ordinal besides CSRF. Reject extra selectors,
Range and conditional range requests. Authorize the current login, owner,
revision, row type, source instance and configuration in a short read.
Resolve kind, literal root and recursion from that row, including approved
new scopes without a Source. Recheck with fresh state after IPC before
releasing any bytes. At both checks reject the target ordinal in Draft.conflicts,
including a new mounted declaration over a Local decoy.
Discard on conflict, deletion, restore or revocation.
Never hold SQLite across storage or transfer.

Use [#245](../architecture/control-plane-and-security.md#remote-photo-setup-235)
photos.sock with unchanged directory, peer checks, serial listener and spawned
768 MiB worker. A distinct first-and-only video action (32 KiB request cap) takes the resolved
scope and no candidate list. Keep photo packets and budgets unchanged.
Do not start a child inside the daemon worker. Reuse these existing seams.

1. Apply runtime PathPolicy, explicit storage kind and Folder.open_root,
   entries and recursive traversal. Use sorted per-directory depth-first
   order within the observed listing, at most 512 entries total plus the
   existing truncation probes, 16 directory levels and eight regular
   #23 video candidates. A partial listing cannot prove absence. Skip
   unsupported suffixes and oversize files within these limits. Select
   the first nonempty MP4 or WebM within size limits, case insensitive.
   Never let the client advance through candidates. A failed decode ends
   this attempt. Report a limit before absence if anything was cut short.
2. Keep canonical relative path, device/inode, size and nanosecond mtime
   from the verified entry. Reuse the [#72](../architecture/rendering.md#pinned-video-file-authority-72)
   primitive `filesystem_source._open_media_item` within the worker,
   factoring a shared internal opener if needed. The catalog-based
   capture_video_source API cannot represent an unsaved folder. Never
   fabricate a #71 selection. Require no-follow regular-file freshness,
   matching identity, literal descriptor path and deepest covering mount
   for every directory, entry and pin as in #245.
3. Read only the pinned FD. Check MP4 ftyp or WebM EBML signature in the
   included head before accepting it. Reject mismatches without returning
   data. Signatures filter obvious mistakes, they cannot authenticate content.
   Recheck fstat, pinned mount, root identity and observed mount records
   before success. Fail closed on changes, short reads or I/O errors.
   Never reopen bytes by name, retry as local or suppress a mount failure
   with another candidate. Same-size in-place edits preserving timestamps
   remain outside freshness guarantees.

## Response derived from the budget

For each qualified profile publish a measured mapping to maximum sample
bytes, MP4 head and tail, WebM prefix, original and logical Blob ceilings,
start spacing, socket refusal threshold and required free headroom.
Keep windows packet-aligned and within the sample cap. Derive read and
packet counts from the windows and packet size. Enforce the same lengths
at the pin, both IPC hops, HTTP wrapper and browser. Keep discovery,
deadlines, worker isolation and concurrency bounds independent of budget.

| Eligible candidate | Bytes allowed in one attempt |
| --- | --- |
| MP4 fitting head plus tail | Entire file once |
| Larger MP4 within both ceilings | Fixed head and tail, disjoint |
| WebM within original ceiling | Prefix through EOF or prefix cap, within Blob ceiling |

Reject larger candidates. Count signature bytes once. The experiments
used 8 MiB head or prefix, 1 MiB tail, 9 MiB maximum response, 256 MiB
original and logical ceiling and at most 144 reads of up to 64 KiB.
These are reference inputs only. No profile inherits them by default.
No offset input, seeking,
continuation, automatic second fetch or fallback to another transport.
Send one bounded JSON status (at most 1 KiB, format and original size on
success), then exactly the implied binary seqpackets of 64 KiB except
the final remainder. Check recvmsg truncation flags, lengths, order, final
success after freshness checks and terminal closure at both hops. Close
unused socket ends. Reject trailing packets and interleaving. Release
nothing to HTTP on incomplete results. Close the pin before browser play.

- One setup worker across all clients and one sample per page. Start
  the runtime clock before spawn, changing the current post-spawn start.
  Keep the five-second web IPC budget including
  queueing and four-second runtime budget including spawn, traversal,
  reads and relay. Use monotonic remaining time on every operation,
  poll shutdown and peer closure at most 100 ms apart, cap blocked sends
  at 250 ms. Never reset deadlines per packet. Contain protocol faults
  inside PhotoListener so they cannot stop RuntimeHost.
- Close IPC on completion, disconnect, stop or error. Join for 100 ms,
  kill if necessary and join for 400 ms. Refuse replacement while alive.
  A browser abort may be invisible behind WSGI or a proxy. The deadline
  bounds orphan work independently. Never wait for browser playback on
  the runtime, retain a file handle for Stop or promise kernel task exit.
- Return one no-store, nosniff attachment of application/octet-stream with
  exact length and allowlisted format and size headers. No HTML rendering,
  CORS grant, URL parameters, paths, filenames, tokens in logs or permanent
  artifact. Keep errors small and typed. Apply existing transport warnings.

## Outstanding delivery contract

Keep stock Waitress 3.0.2 and four threads for both modes. Keep stock
same-host Caddy for HTTPS. The product needs bounded resource use,
responsive administration and continued playback. Bytes already handed to
a client or TCP can outlive Stop. Neither TCP acknowledgements nor exact
socket retirement establish that the client discarded the sample.

### One application admission rule

- After login, CSRF, origin, host approval and input checks, take one
  nonblocking process-wide slot before draft lookup or IPC. Reject contention
  across all sessions with a small 409 and inline “Preview busy, try again
  later”. Never queue, poll or automatically retry. Keep POST input within
  4 KiB, headers out within 8 KiB and typed errors within 1 KiB.
- Under that slot enforce the derived spacing and socket limit. Require
  qualified host capacity and current headroom for the worst additional
  cost plus playback reserve within both host and service limits. Include
  residual preview memory against the selected budget even after a downgrade.
  Allocate only as work proceeds. Refuse before discovery on pressure or
  uncertain headroom. On allocation failure abort, clean up and explain
  insufficient memory without retrying or displacing playback.
  The [stock transport experiment](247-stock-delivery.md)
  starts with two seconds between admissions and refuses at 8 MiB of
  charged socket memory, including earlier responses. On refusal release
  immediately without discovery. Reserve spacing even for failed reads.
  These are qualification inputs. Tune against the installed results.
- On Linux read the hierarchical `sock` field of cgroup v2
  `memory.stat` at a stable common ancestor of web and proxy
  (system.slice for the standard system services, also for direct).
  Include other traffic there conservatively. Confirm placement, accounting
  of outstanding output and access as the installed web UID at qualification.
  Missing or invalid accounting disables video. Keep the parent through
  restarts and test that charges remain visible. Never grant extra privilege.
  Aggregate socket accounting avoids tracking connections. It may refuse
  video during unrelated network load. A sampled counter can lag and one
  admitted response can overshoot it.
- Carry the remaining five-second web deadline from reservation through
  draft checks, IPC and final authorization. Discard late results. Assemble
  directly in one seekable BytesIO, rewind and hand off via the native
  `wsgi.file_wrapper` and Flask direct_passthrough with exact Content-Length.
  Require that wrapper unchanged. No generator fallback or filtering.
  Before transfer close on every error. After transfer release the slot
  exactly once on backing buffer close after drain or teardown. Verify
  exception paths and early disconnects with the locked server. Never wait
  for drain on a request thread or release on a timer while data is retained.
- Start qualification with Waitress channel_timeout 12 s and
  cleanup_interval 1 s. These are service-wide inactivity settings.
  Verify ordinary uploads, forms and persistent connections. Even an unread
  direct response held the slot for 90 seconds. Maintenance marks an
  idle channel for close but write readiness can be delayed indefinitely.
  Never promise a disposal deadline or rely on idle expiry for capacity.
  Leave photo setup and
  controls usable and recover on disposal. Stop ends browser use immediately.
  No custom task, channel, socket polling or close callback in the event loop.

### Secure deployment after implementation

Use [#131](../operations/runtime.md#production-control-plane-131)
reverse_proxy_https with exact external trusted Host, insecure opt-in false,
loopback 127.0.0.1:8080 and one dedicated distribution Caddy site.
Supply the tested [configuration](247-stock-delivery.md#stock-profile)
with the real external name, address, port 443, trusted chain and protected
key. Validate the site and TLS trust before granting host consent.
Use HTTP/1.1 initially across the origin, sacrificing multiplexing.
Keep bounded read, write and idle times. No extra listener, second hop,
alternate route, compression, response buffering to disk, cache or replay.
Suppress request-bearing diagnostics and access logs. Keep security updates
possible with preview disabled.

Replace inbound forwarding values with actual client IP, external Host and
HTTPS scheme. Preserve exactly one trusted loopback hop, application-visible
HTTPS, Host validation and Secure cookies. Require the host operator to
verify this profile at enrollment and revoke before changing it. The
approval attests deployment under #131's existing trusted-host boundary.
It cannot authenticate proxy software or detect silent operator drift.
Never treat a client header as approval. Refuse missing or mismatched
consent and unqualified configurations. Verify the secure journey again
after changes, including certificate renewal and service restarts.
With the lab admin endpoint disabled, use restart for certificate or site
changes. Verify actual service membership and accounting for web and
Caddy under load across restarts. A readable counter alone is insufficient.

### Aggregate qualification

Hard application bounds are one setup producer, one profile-bounded body,
one packet in transit per relay direction outside bounded socket queues,
no media spool or retained file FD after IPC. Waitress buffer closure
can precede downstream completion. Count overlapping upstream and TLS
responses, both legs' socket memory including orphan queues, transient
send copies, allocator retention, TLS state and descriptors. Include
runtime, spawned reader, IPC and web peaks. Account separately for the
setup browser. Keep ordinary connection and request limits. General
connection exhaustion is outside this preview guarantee.

The [independent review](https://github.com/stef-k/PostcardScene/pull/255#pullrequestreview-6395047176)
found roughly 75 MiB extra Python anonymous residency after repeated
synthetic HTTPS delivery. Retire the 32–64 MiB estimate. Neither allocator
diagnostics nor short runs establish a safe default or exclude leaks.

Qualify each proposed mapping on installed ARM64 in both modes against
paired no-preview and matched refusal loads. Measure interval peaks and
post-warm-up trends by component. Include near-threshold residual queues
followed by maximum bodies, counter lag, clustered completions and restarts.
For local setup include the setup browser in the appliance budget, with
fetch copies, Blob materialization, decoding surfaces and delayed cleanup.
Allow for overlapping tabs and recently stopped samples. Measure remote
clients separately. Budget for local use whenever placement is uncertain.

Before acceptance establish numerical budgets for total incremental peak and
steady memory within the chosen profile, socket overshoot, FDs, spill, refusal and recovery latency
on the target with playback headroom. Require no media spill, no sustained
growth across repeated pressure and recovery cycles, prompt busy responses,
successful ordinary controls with latency compared to baseline and no
missed playback transitions. Include repeated full successes as well as
stalls. If measurements fail, adjust admission or profile and remeasure.
Keep secure preview mandatory. Revisit transport internals only for a
demonstrated unmet product requirement.

## Historical transport experiments

The [superseded design](https://github.com/stef-k/PostcardScene/blob/b7a86b3a3b2964e461170e2fc15ce398020d5d31/docs/evidence/247-video-preview.md)
and [nginx lab](https://github.com/stef-k/PostcardScene/blob/b7a86b3a3b2964e461170e2fc15ce398020d5d31/docs/evidence/247-tls-probe.md)
preserve the prior mechanisms and reproduction. The module retired six
slow TLS starts in 8.006–8.014 seconds but required native packaging and
cross-worker coordination for a guarantee the product does not need.
Neither that module nor the direct adapter below is proposed.

Disposable loopback probes on Linux 7.0 x86-64, Python 3.12 and the
repository Waitress 3.0.2. Synthetic bytes, no product route. Observations
below are samples, not installed acceptance.

- **Reproduction.** One caller opened eight sequential POST connections
  with SO_RCVBUF requested at 4 KiB before connect. Wait for iterable
  completion after each exact-length 144 × 64 KiB response, read nothing
  and keep sockets open. /proc/self/fd showed eight deleted files of
  9,437,184 bytes each (72 MiB logical). Each channel still held 7,641,088
  bytes and ss showed 1,789,952 in Send-Q. Waitress defaults spill above
  1 MiB and apply producer backpressure above 16 MiB. Its maintenance
  tests inactivity, and successful sends refresh last_activity.
- **Direct adapter.** Same client buffer and size with native memory
  wrapper, task wait and trigger close. With no reads and separately
  recv(4096) every 100 ms, eight further starts each returned 409 and
  an unrelated control POST succeeded in each run. One sample socket,
  zero deleted files. At 8.017 / 8.015 s the callback saw 7,641,088
  channel bytes and 1,789,952 / 1,556,480 TCP bytes before abort.
  The trickler received 239,734 bytes. Subsequent snapshots showed no
  server channels or send queues. Both recovery requests delivered
  9,437,184 bytes and retired in 25 ms each. An earlier close during
  poll construction caused EBADF, hence the trigger callback.
- **Independent checks.** Five mid-response client resets each freed
  admission. With keep-alive requested and only 512 KiB, Waitress showed
  zero queued bytes while TCP still held 518,144. Retry was busy until
  abort at 8.003 s. A separate Flask direct-passthrough probe held one
  unread 9 MiB response, rejected eight concurrent starts, then after
  reset delivered twenty full responses 60 ms apart with no remaining
  channels or deleted files. With sendbuf_len capped at 64 KiB, eight
  more slow starts (seven resets then one timeout) each held exactly
  two extra FDs in the combined process, client and server. Each competing
  POST got 409. Full recovery left zero extra FDs.
- **Negative proxy test.** Same adapter behind temporary same-host Caddy
  2.6.2 TLS, HTTP/1.1 only, nine-second write timeout. At about ten seconds
  ss still showed FIN-WAIT-1 Send-Q of 1,787,439 unread or 1,428,295
  trickling bytes without a proxy FD. A fresh full transfer succeeded
  while each old queue remained. Even a write deadline and FD closure
  do not prove downstream retirement.

Lower watermarks can block workers and raising spill thresholds moves
accumulation to RAM. A global connection cap also penalizes controls.
Smaller samples still need transport ownership and sacrifice useful
frames. Use the measured windows below as a comparison. Avoid another service, streaming
framework or browser receipt protocol. A failed qualification blocks
implementation acceptance. Secure remote preview remains required.

## Browser lifetime

Add only `media-src blob:` on the editor document, retaining the rest of
the control CSP. Fetch once, check status, type and lengths and cap the
body while reading. Construct a typed video Blob. For split MP4, concatenate
head, repeated references to one zero-filled 1 MiB Blob plus a sliced
remainder for the omitted middle, then tail. This preserves sample offsets
without parsing MP4 or allocating a file-sized JS array. Cap logical size
before construction. Browser internals may materialize it. WebM needs no gap.

Set defaultMuted, muted, volume zero and playsInline before attaching.
No autoplay attribute, native controls, remote playback, picture-in-picture,
loop or seek UI. Stop on unmute. Call play only for the current gesture's
request. Require advancing video-frame callbacks with nonzero dimensions.
Fail visibly on unsupported APIs or play refusal. Allow eight seconds from
click to first frame including fetch, one second without progress and at
most two seconds of playback by media or elapsed time, whichever comes
first. Stop at EOF or ten seconds from click regardless. Never call a
stalled clock successful playback. Timer delivery can be delayed by suspension.

On Stop, replacement, relevant input, navigation, pagehide, hidden page,
logout, detected stale state, save, error, timeout or completion, invalidate
the attempt generation first. Abort fetch, cancel callbacks and timers,
pause, detach src, load the empty element, revoke its URL and drop buffers.
Ignore late completions and never resume on Back. No server session to
renew. Other-tab revocation cannot recall delivered data.

## Feasibility at the merged base

Temporary Linux experiments, no application route. FFmpeg 6.1.1 generated
testsrc2 at 30 fps with a sine track. H.264 ultrafast at 16 Mbit/s,
GOP 60 and AAC produced 18 seconds at 1920×1080. Stream-copy variants
used faststart, the first three seconds and six repetitions. VP9 realtime
at 4 Mbit/s with Opus used 10 seconds at 1280×720 and four repetitions.
These are recording-like fixtures, not a survey of cameras.

Headless Google Chrome 159.0.8154.107 via Playwright at 1280×800 and
375×800 used intercepted POST responses, a real button, Blob URLs and
video-frame callbacks. Removed Chrome's default test mute flag. Checked
paused and empty before start, muted at each callback, paused and src
removed on stop. Successful runs reached 61 callbacks through two seconds.
Times below are first callback milliseconds from click, desktop / narrow.

| Fixture in bytes | Prefix alone | Proposed response |
| --- | --- | --- |
| MP4 6,596,447 | Whole | 344 / 297 |
| Fast-start MP4 36,866,979 | 396 / 346 | 429 / 413 |
| End-indexed MP4 36,866,979 | Zero frames | 446 / 395 |
| End-indexed MP4 221,193,594 | Zero frames | 496 / 397 |
| WebM 3,569,585 | Whole | 113 / 113 |
| WebM 14,274,759 | 430 / 331 | Same prefix |
| 1,024 zero bytes as MP4 | NotSupportedError | Reject before delivery |

An entire-file cap alone loses both longer MP4s. A fixed prefix fails
even on the 18-second recording. Two fixed windows cost one extra MiB
and keep the same POST. At 16 Mbit/s the head holds roughly four seconds.
At 50 Mbit/s expect only about 1.3 seconds. Large indexes, late first
frames, HEVC, MOV, high-rate 4K, long clips and slow shares can miss.
Offer best effort without requiring conversion. Do not add a demuxer,
sparse HTTP range broker, second player or background scan to improve hit rate.

### Isolation and cancellation evidence

- A temporary spawned Python reader used the actual #72 shared opener
  on the 221 MB local file and a Unix seqpacket pair. All 144 packets
  matched the expected 9,437,184 bytes in 54 ms including spawn. Injecting
  a 30-second sleep after packet one and closing the receiver followed
  by join/kill/join reaped the child in 101 ms. Single observations.
- A separate Chrome fetch against a slow local HTTP POST returned AbortError
  on cancellation during body read. The sender saw disconnect after nine
  64 KiB chunks. This does not prove Waitress disconnect propagation.
- On this base, 64 tests passed across test_video_file, test_mounted_photos
  and test_photo_setup. test_presentations.test_remote_copy_during_normal_progression
  also passed. Scheduled software playback advanced in order with unchanged
  selection during a FIFO-stalled simulated share, followed by timeout,
  child retirement and successful browse. These exercise existing paths.
  [Installed UID evidence](235-remote-photos.md#mounted-reader-extension-245)
  is inherited. No live NAS, physical phone, acoustic or HDMI claim.

## Implementation gates after review

Exercise the actual route, worker and installed identities together. Verify
unauthenticated, CSRF, stale login/revision, wrong owner, changed Source,
forged scope, ranges, symlink, rename, decoy, mount loss and recovery.
Test malformed packets, deadlines, cancellation during reads and decode,
replacement races, blocked sends, peer loss, process shutdown and late
results. Repeat with missing, malformed, revoked and restored host approval,
both direct bind classes, positive HTTPS and unqualified HTTPS denial.
Test forged forwarding, alias paths, certificate renewal, restart, crash,
concurrent clients, protocol negotiation and restart under pressure.
Repeat the [stock load cases](247-stock-delivery.md) with installed ARM64
services and real authorization. Verify zero unauthorized reads,
zero discovery on busy, simultaneous starts, incomplete requests,
client resets, lost accounting, unrelated network pressure and recovery
after clients release. Check Stop through the entire busy interval.
Exercise headers, pipelining, control traffic, task
errors, slow ACKs, trickle, disconnect and repeated starts on the installed
stack. Measure admission and cleanup latency, packet queues and resource
peaks across web, runtime and proxy. Synthetic delivery omits preview
authorization and IPC.
Measure temporary output and FD counts through disconnect and recovery.

Verify Settings authorization and persistence, damaged values, mixed
versions, changes during IPC, stale tabs, downgrade under load and refusal
with insufficient memory. Compare the same representative recordings
across profiles, including high bitrates, late first frames and large
end indexes. Report additional clips reaching sustained muted motion
within deadlines and failures by cause. Require meaningful demonstrated
compatibility gains to justify higher tiers. Revise and remeasure unsafe
or ineffective mappings before shipping. Publish the qualified default,
limits, host requirements and trade-offs in operator guidance.

Bound constrained-browser peak memory and disk use over repeated logical
Blobs near each profile ceiling (include the 256 MiB reference in lab tests), including decoder surfaces, backing storage and delayed
reclamation. Verify real browser start, motion, silence and retirement on desktop
and narrow layouts, including keyboard and touch Stop during autosave,
fetch and decode, focus, announced errors, no late restart and retained
photo review. Verify unrelated playback advances during successful and
stalled video reads.

Complete #237 on the resulting revision. Cover exact photos across sources,
mixed local and mounted groups, one removable summary across batches,
overlap and missing items, original single-folder direct entry, recursion,
picks, copy and preview. Check cancellation, failed validation, inactive
save, unchanged photo-only graph, stale confirmation, explicit Show on frame
and scheduled Sleep. Reuse applicable evidence with its revision and limits.
Update architecture overview, control/security and rendering contracts,
UI and operator guidance together on implementation. Leave #237 acceptance
and closure separate. No #238 or new hardware qualification.
