# A muted folder sample in Prepare photos (#247)

Design for review against `8e8c011ff8ec464e8282cef5b2a7791b7616c4dc`.
No feature ships here. #246 is complete. #237 still owns integrated acceptance.

**Propose opt-in direct HTTP only. Defer proxy video.** Use one authenticated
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

## Host permission for original bytes

**Off on new and upgraded installations.** Keep #235 re-encoded photos
unchanged. #22 MEDIA_ALLOWED_ROOTS authorizes storage access only. Make
this separate administrator export capability available solely on a
managed, directly connected #131 direct_http installation with the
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
2. Keep loopback by default. Non-loopback additionally requires
   WEB_ALLOW_INSECURE_REMOTE_HTTP=True on a deliberately trusted private
   LAN. Passwords, sessions and originals all travel in plaintext.
   Never downgrade HTTPS to obtain preview or put a proxy in front of
   direct mode. Preserve trusted Hosts, cookie and forwarding rules.
3. With both services stopped, explicitly create
   `/etc/postcardscene/video-export` as root:postcardscene 0640 containing
   exactly one LF-terminated ASCII line, `direct-loopback` for loopback
   or `direct-plaintext-lan` for a remote bind. Restart both. This single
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

## Fixed response and limits

| Candidate | Bytes allowed in one attempt |
| --- | --- |
| MP4 through 9 MiB | Entire file once |
| MP4 above 9 through 256 MiB | First 8 MiB and last 1 MiB, disjoint |
| WebM through 256 MiB | First 8 MiB or EOF, whichever comes first |

Larger files exceed the sample limit. Use at most 144 positional reads of
up to 64 KiB, counting signature bytes once. No offset input, seeking,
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

Keep one foreground Waitress process and its four threads. Use one
nonblocking process-wide reservation across sessions, tabs and connections.
After authentication, CSRF and host checks, reserve before draft lookup
or IPC. Contention returns a small 409 busy with no work or automatic
retry. Never queue another sample. Stop can leave Retry temporarily busy.

### Direct HTTP

Use a narrow Linux adapter for locked Waitress 3.0.2. Keep ordinary
requests unchanged. Fail video closed without the adapter or on an
unqualified version. Requalify before changing the lock.

1. Use create_server with an HTTPChannel subclass selecting a WSGITask
   subclass. Expose a private reservation callable via get_environment.
   Associate ownership with this task and channel object, never a reused
   FD number. Require HTTP/1.1, no pending output or other queued request
   at admission, default zero lookahead and forced close on finish.
   Arm zero-time SO_LINGER before output to discard unsent data on abort.
2. Assemble verified packets directly in one seekable BytesIO. Rewind
   and transfer ownership via the native wsgi.file_wrapper and Flask
   direct_passthrough. Require exact Content-Length. No iterator wrapping,
   compression, slicing middleware or fallback. WSGITask.execute hands
   this buffer to HTTPChannel.write_soon. The channel closes it on drain
   or teardown. Avoid a second 9 MiB copy or a Waitress spill file.
3. In task service cleanup after writes finish, hold at most one thread.
   Keep a stable socket object reference and treat concurrent close as
   disconnect. Check channel total_outbufs_len and Linux SIOCOUTQ every 20 ms while
   connected. Only both zero permit graceful close (disarm linger).
   TCP acknowledgement proves no remaining sender queue, never playback
   or client consumption. Disconnect, error or expiry takes the abort path.
   Use server.trigger.pull_trigger(callback) for event-loop handle_close
   on that channel if still connected. Release only after producer cleanup,
   buffer disposal and socket close, including already disconnected cases.
   If retirement cannot be confirmed keep video busy. Never close from
   a worker or while constructing the select set.
4. Use one absolute monotonic eight seconds from reservation including
   the five-second IPC sublimit and fresh authorization. Propagate remaining
   time to DB waits and IPC. Refuse late results. Progress never extends
   time. Require retirement by 8.25 s under supported load including poll
   and callback latency. This is a validation target, not a real-time OS
   guarantee. A blocked process cannot promise timely callbacks. Keep
   admission closed through delays and abort outstanding delivery on exit.

Aggregate video output budget: one 9 MiB body plus at most 8 KiB response
headers, zero spill bytes, zero file FDs and one existing accepted TCP FD.
Unsent plus unacknowledged unique bytes fit that response. Budget separately
for up to another response worth of kernel payload while BytesIO remains
live, transient send chunks (cap at 64 KiB in the adapter), socket overhead
and IPC. Retain at most one packet per relay direction outside bounded
socket queues. Close the IPC socket before delivery. This is not an RSS
bound. Keep video POST bodies within 4 KiB and typed errors within 1 KiB.
Normal connection, input buffering and rejected-request costs remain #131
costs. This does not defend against general connection exhaustion.

### HTTPS proxy

**Defer video in reverse_proxy_https.** Zero video slots, bytes, spill
and delivery FDs. Enforce in both services regardless of approval, even
on loopback with valid forwarding. Keep the existing one-hop HTTPS checks,
Secure cookies, editor and photo preview. No alternate direct listener.
A proxy can acknowledge, cache or spool an entire upstream response.
Require a separate review before enabling any proxy profile, with one
end-to-end reservation, no cache or spill, absolute downstream cutoff
and measured socket retirement across starts. An operator promise to
disable buffering or configure an idle timeout is insufficient.

## Transport experiments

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
frames. Keep the measured windows below. Avoid another service, streaming
framework or proxy-specific control protocol. If the narrow adapter fails
qualification, defer video entirely and return to design review.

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
both bind classes and HTTPS denial including forged requests. Verify zero
unauthorized reads. Exercise headers, pipelining, control traffic, task
errors, slow ACKs, trickle, disconnect and repeated starts on the installed
stack. Measure callback latency, packet queues and resource peaks across
both processes. The probes omit real authorization, IPC and load contention.
Measure temporary output and FD counts through disconnect and recovery.

Bound constrained-browser peak memory and disk use over repeated near-256
MiB logical Blobs, including decoder surfaces, backing storage and delayed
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
