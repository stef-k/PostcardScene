# A muted folder sample in Prepare photos (#247)

Design for review against `8e8c011ff8ec464e8282cef5b2a7791b7616c4dc`.
No feature ships here. #246 is complete. #237 still owns integrated acceptance.

**Recommend one authenticated POST per start, one disposable setup reader
and one short-lived browser Blob.** Show up to two seconds from the beginning.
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
  Offer a narrower folder for limits and retry after storage recovery.

## Authority and selection

Follow [draft authorization](../architecture/control-plane-and-security.md#authorization-and-concurrency).
Require same-origin authenticated CSRF POST with only opaque draft ID,
revision and whole-folder ordinal besides CSRF. Reject extra selectors,
Range and conditional range requests. Authorize the current login, owner,
revision, row type, source instance and configuration in a short read.
Resolve kind, literal root and recursion from that row, including approved
new scopes without a Source. Recheck with fresh state after IPC before
releasing any bytes. Discard on conflict, deletion, restore or revocation.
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
the final remainder. Validate sizes, order and completion at both hops.
Reject truncation, surplus and interleaving. Buffer at most one sample
per stage, with a final success marker after freshness checks. Release
nothing to HTTP on incomplete results. Close the pin before browser play.

- One nonblocking video slot in the installed web process through response
  close, one setup worker across all clients, one sample per page.
  Return busy on contention. Keep the five-second web IPC budget including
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
  Waitress can spill queued output above 1 MiB to temporary storage.
  A closed WSGI iterable does not prove socket drain. Verify an aggregate
  queued-output bound with slow clients before accepting this design for
  production. If buffering cannot be contained, return to design review.
  Require no retained files or proxy caching. Do not promise RAM-only I/O.

### Disclosure requiring design acceptance

This narrowly extends the current photo-only JSON and re-encoded image
boundary. The authenticated administrator can retain the original windows,
including **audio, location metadata and potentially a whole short file**.
Mute and two seconds govern the setup UI. They cannot revoke downloaded
bytes or constrain a modified client. A specially named file with plausible
headers can also contain unrelated bytes. Keep roots trusted and tell the
operator before starting. If original bytes cannot cross this boundary,
defer this feature. A Blob URL, HTTP range token or hiding controls cannot
provide that guarantee. Keep Flask unable to open the library.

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
replacement races, process shutdown and late results. Show bounded memory,
temporary output and descriptor counts under repeated starts, slow clients
and disconnects, including the largest logical Blob on a constrained client.
Measure real browser start, visible motion, silence and retirement on desktop
and narrow layouts, including keyboard, errors and retained photo review.
Verify unrelated playback advances during video success and stalled reads.

Complete #237 on the resulting revision. Cover exact photos across sources,
mixed local and mounted groups, one removable summary across batches,
overlap and missing items, original single-folder direct entry, recursion,
picks, copy and preview. Check cancellation, failed validation, inactive
save, unchanged photo-only graph, stale confirmation, explicit Show on frame
and scheduled Sleep. Reuse applicable evidence with its revision and limits.
Update architecture overview, control/security and rendering contracts,
UI and operator guidance together on implementation. Leave #237 acceptance
and closure separate. No #238 or new hardware qualification.
