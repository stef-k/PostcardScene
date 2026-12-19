# Prepare photos and video preview (#247)

Unit 4 software evidence for `49ba3460f9e5276061a183eaa06f212b277ba613`,
2026-12-19. This supplements [the picker evidence](235-remote-photos.md)
and [operator instructions](../operations/runtime.md). The change containing
this record affects documentation only. Final combined review belongs to
[#237](https://github.com/stef-k/PostcardScene/issues/237).

## Repeatable checks

With Chrome, ffmpeg and the locked project environment available, run

```bash
uv run --with playwright python -m pytest -q tests/test_{photo*,guided_photos,mounted_photos,presentations,video_preview}.py
uv run ruff check .
uv run ruff format --check .
```

All 98 tests passed locally, including the optional browser cases. Both Ruff
checks passed. [Quality](https://github.com/stef-k/PostcardScene/actions/runs/50478099549)
passed for Python 3.12–3.14 and installed Linux on this PR head. The 3.12
root step passed 197 restore, installer and update checks. Installed Linux
ran the canonical units as distinct users and verified normal and interrupted
updates preserving state, configuration and key. No service or migration
change since the merged prerequisite. No new physical qualification.

- **PASS · Authority and streaming.** Login, CSRF, conflicting origins,
  session mismatch, traversal, links, replacement during delivery, stale
  ranges, missing files, full and partial bodies and malformed ranges.
  FIFO blocks at open, first and subsequent reads exercised cancellation.
  Simulated mount changes, timeouts, empty and unsupported media remained
  distinguishable. The serial photo path continued during video stalls.
- **PASS · Selection and continuity.** Exact and mixed groups, listing
  overflow, 768 picks across requests, late eligible members, missing
  and returning picks, unavailable folders, proven and uncertain overlap,
  removal, rollback and recovery. No fallback to unselected siblings.
  Reused [#246](https://github.com/stef-k/PostcardScene/issues/246) for
  both themes, maximum aggregate capacity and review pagination. The
  grouped writer, summary and planner are unchanged.
- **PASS · Activation.** Real RuntimeHost with software display, panel and
  overlay endpoints delivered ordered A frames through preview, cancellation,
  invalid timing, failed storage, inactive save and stale confirmation.
  Fresh Show switched to B. During scheduled Sleep, selection changed
  without waking or delivering frames and output remained suppressed.

## Browser and frame observations

Additional one-off runs used Chrome 159.0.8154.112, Playwright, stock
Caddy 2.6.2 with a test certificate, Waitress 3.0.2 with production proxy
options, fixture Flask, SQLite and real runtime IPC on loopback.

- **PASS · Exact selection.** At 1280 × 800 by keyboard, picked blue from
  A and navigated to B. Restarted Chrome, signed in and resumed the same
  draft at 320 × 800 with emulated touch. Navigated away and Back, added
  yellow from B, previewed and saved inactive. One summary and two saved
  names, no videos. A continued until separate confirmation. Delivered
  frames then alternated blue and yellow.
- **PASS · Single folder.** At 1024 × 800 entered a path, included
  subfolders and added a direct pick. The provisional overlap warned of
  possible repeats. Removed the pick, previewed and saved inactive. Edited
  a copy, opened the group, waited for browsing to finish, removed the
  recursive rule and picked only yellow. Preview and inactive save left A
  advancing. Show on frame delivered yellow.
- **PASS · Native controls.** Two nine-second VP8/Opus files. No initial
  source. Switched A/B/A with decoded frames, muted starts and deliberate
  unmute. Paused, sought to 6, 1 and 8.65 seconds, completed, replayed and
  stopped. Stop cleared the source. Navigation retired a playing replacement.
  No outstanding preview requests at completion or after navigation. Both
  slots returned. No horizontal overflow. Reflow tests covered fullscreen
  exit and offscreen pause. Reuse [Unit 3](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6423159896)
  for native fullscreen exits, late replies and corrupt media feedback.
- **PASS · Audio state.** Separately ran the trusted ScenePresenter in
  headless Chrome alongside an authenticated loopback Flask browser.
  During remote play, unmute, seek, pause/resume, switch, Stop and Close
  draft, the trusted video advanced from 0.004 through 0.460 to 0.971 s,
  unpaused and unmuted at volume 0.67. HDMI readiness and PCM ownership
  were simulated. No physical sound measurement.

## Separate processes and mounted storage

**PASS · Packaged cross-UID preview.** Disposable offline x86-64 KVM,
Linux 6.14, Python 3.12, unpacked wheel SHA-256
`216087435ab95fedb35c3d65fbce1d67e89b0e420fb6cdf1da83579eca269927`.
Started the packaged PhotoListener and production web app separately,
with installed paths and modes, shared GID 1001, no supplementary groups,
stock Waitress and Caddy HTTPS. This guest did not run the installer or
systemd. The hosted installed job above exercises those separately.

- Runtime UID 1001 owned the 0750 socket directory and 0660 photos.sock.
  Web UID 1002 could open neither local nor mounted recording directly.
  An outsider failed filesystem access. A peer with supplementary access
  but the wrong primary GID connected and was refused by the listener.
  Normal login and selection returned the exact bytes 140001–140003
  through HTTPS. Killing the listener gave 503, restarting restored 206.
  Restarting web invalidated the reference (404), reselection restored 206.
- **PASS · Real CIFS mount.** A Linux SMB 2.0 client mounted an isolated
  Impacket server on guest loopback with caching disabled and noserverino.
  Server inode reporting in this fixture initially caused ESTALE on open.
  Pausing the server returned 504 in 4.07 s while a local selection and
  range succeeded. Resuming restored 206. Unmount exposed a same-name
  local decoy. Old range and fresh selection both returned 503. Remount
  rejected the old reference with 409 and fresh selection delivered 206.
- **PASS · Mixed journey.** Web UID previewed and saved a whole local
  folder plus one exact mounted photo through the guided services.
  Runtime UID consumed both catalog refresh requests. Review was inactive.
  After explicit activation the planner returned a, exact, b, exact, a,
  exact. Neither the unselected network sibling nor the videos appeared.
  This measures planned identities. No external NAS, NFS, network hardware
  or unkillable kernel wait was exercised.

## Repeated use and cleanup

**PASS · Bounded streaming in the observed run.** One-off Python 3.12
probe using the browser test stack above with separate HTTP/1.1 TLS
connections and a Flask fixture login. Web and scheduled RuntimeHost shared
the pytest process. Caddy and spawned readers ran separately. Measurements
below cover the Python parent, including test code, unless indicated.

1. Create a sparse file with 64 KiB of repeating byte values at 8 GiB.
   Hold a range from zero, consuming 32 bytes per seek. Request 20 adjacent
   256-byte ranges starting at 8 GiB, checking status and every byte.
   Abandon the slow request, wait for both slots and no active jobs, then
   sample after 300 ms and garbage collection. Repeat 98 times.
2. All 1,960 seeks returned exact 206 bodies without retry in the 197 s
   run. All 133 delivered A frames matched cyclic blue, green, red.
   With two slow clients, a third was refused (503), photo browse worked
   and seeks resumed on release. At saturation observed 40 descriptors,
   14 sockets, 17 threads and two active readers.
3. Across 98 post-cycle samples observed 26–31 descriptors including
   5–6 sockets, 15 threads, both slots free and zero active video jobs.
   One or two Python children including the multiprocessing tracker and
   periodic non-video work. No deleted open files sampled. The sparse file
   stayed at 128 allocated 512-byte blocks. No preview cache observed.
4. RSS rose from 104,456 to 170,984 KiB. Traced live allocations rose
   from 0.51 to 33.13 MB with a 34.38 MB peak. SQLAlchemy compilation
   dominated the final snapshot. Both observed statement caches cycled
   down from about 750 to 500 entries. In the last 14 cycles live bytes
   fell twice from over 32 MB to about 29 MB and RSS grew 1,784 KiB.
   No accumulating video handles or workers observed. These numbers do
   not establish a long-term memory ceiling or measure proxy/browser RAM.

An earlier extension stopped on one unexpected 503 after at least 400 successful
seeks with one slow connection. The assertion captured status only.
Interrupted the probe during Caddy shutdown with that client still open.
Cause unresolved. An earlier 840-seek run and the longer follow-up did not reproduce
the refusal. Preserve this observation for independent review. Capture the
error body, admission state and timing if it recurs. See also
[Unit 2](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6422769619)
for TLS disconnect during injected stalls, saturation and cancellation.

With Chrome throttled to 512,000 bytes/s, played a 702 s, 77,373,541-byte
WebM and sought to 102 s. Chrome requested offsets 0, 77,365,248 and
10,878,976. Stop, Close draft and browser exit each began with an open
request and occupied slot. All three released both slots and retired
the readers. Stop and Close also left no pending browser media requests.

## Scope of the recommendation

**PASS for #247 software acceptance, pending fresh independent review.**
Reuse [Unit 1](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6422572683)
for removal of the trial restrictions, inspection of the sole retired
0017 preference and unchanged refusal of existing 0017 databases. No
reproducible product defect identified. The transient 503 and finite
memory observation above remain limitations. The four #237 software
journeys have supporting evidence here. Parent acceptance remains open.

**DEFERRED** to #239 for appliance-local takeover and exit, #209 for
individual saved video membership, #238 for targeted editing and #211
for release-candidate journeys. No physical display, sound, touch or
external NAS claim.
