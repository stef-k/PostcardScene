# Video preview qualification in progress (#247)

**Draft only. No qualified mapping or default.** Compare against the
[accepted gates](247-video-preview.md#implementation-gates-after-review).
The operator should leave export disabled. The database starts at 128 MiB.

See the [reviewed-head qualification](247-qualification.md) for updated
ARM64, CIFS, playback and browser evidence, including a browser OOM kill.

## Managed placement correction

Reproduced [the deployment blocker](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6398651949)
on the original validators. Simulated loaded units passed with canonical
drop-ins. Adding slice.conf yielded `managed_service_authority_invalid`
and `restore_host_invalid`. Both validators remain unchanged. The packaged
web and runtime fragments now select the implicit slice. See
[maintenance](../operations/installation.md#video-export-and-recovery)
and [trial enrollment](../operations/runtime.md#original-video-samples-247).

On Linux x86-64 three transient systemd user services stood in for the
owners. The implicit slice had StopWhenUnneeded=no. Inode 20506 survived
restart, stopping all three, daemon reload and replacement with new
service cgroups. Explicit stop and recreation produced 20953. In a separate
run with real boot and cgroup observations, mapped paths and simulated
file ownership, video_approved stayed true through service restart and
idle on 21446, then refused loss and replacement at 21585. No host reboot
or installed ARM64 inference. File fixtures exercised changed boot ID,
pending phase, active link replacement and config republication.

With a simulated stale zero at system.slice, 4 MiB at the slice or
2 MiB each at web and Caddy now refuse 128. Use the maximum across
both ancestors and summed live sockets. Concurrent lag can still hide
pressure. Shared-slice contention needs installed playback qualification.

## Trial 6 accounting

Reproduced [the blocked review](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6398237415)
at `a7af6d4075873876afc591aadf5ba265542ce0ec`. Linux 7.0.0-44 x86-64,
ext4, temporary systemd user services in one surviving slice. Feed real
service and slice counters and host pin totals to `_headroom`. Map system
paths and web membership to those units and select HTTPS. Use Python
ballast for web and Caddy, a counting sink for `sample_video` and 800/900
MiB service high/max. This isolates accounting from transport and IPC.

1. Sync a fresh 18 MiB MP4-signature file, advise DONTNEED only on it,
   read with 512 and require 18 MiB plus done. All 18 MiB inactive file,
   128 admitted. From outside the slice map shared and mlock the file.
   With 17.875 MiB unevictable, 128 refused before and after removing
   32 MiB unrelated sibling ballast.
2. Hold the lock, stop runtime, verify cgroup disappearance and recreate
   the same unit without rereading. Inode 17057 became 17101. Service file
   and unevictable both zero. Parent still reported 18 MiB file and
   17.875 MiB unevictable. **Trial 5 incorrectly admitted 128.**

### Stable accounting boundary

Require [persistent placement](../operations/runtime.md#original-video-samples-247)
under system.slice for this isolated trial. Use one system-postcardscene.slice
for web, runtime and participating Caddy. No additional process. The flat
layout refuses video. Charging all system.slice residuals would have
included about 50 MiB kernel and 45 MiB shmem here, far beyond the
4 MiB HTTPS default margin. Never subtract an estimated idle cost.

Take the greater of the hierarchical reading and summed live readings
separately for kernel, dirty, writeback, unevictable, off-list file and
swap. Bound off-list by at least shmem since shmem normally sits outside
the file LRUs. A lock may cover anonymous pages, so retain possible
overlap with off-list file. Keep trial 5's clean-cache exception, pins,
retention and service ceilings. Check full current at both limits on
each service and both ancestors. Keep system.slice sockets and host
availability. Bump policy identity so mixed versions reject starts.

### Corrected recreation and pressure run

Repeat with 55/24/75 MiB ballast in web/proxy/runtime, real host availability
and outer system.slice socket and capacity readings. The user slice models
the nested slice, with no actual system-service installation.

- Clean 128 admitted with 214.906 MiB parent anonymous and 1.051 MiB
  kernel. Locked 128 refused through sibling release and runtime
  replacement (18266 to 18310). Stop **all** test services and verify
  the slice inode survives. Recreate all three. Still 17.875 MiB locked,
  128 refused and 512 fit. After munlock and unmap, zero unevictable
  and 18 MiB inactive file, 128 admitted.
- Restart the reader, deliver 18 MiB at 512, then twice check 128 and
  deliver 6 MiB plus done with over two seconds between checks. Parent
  anonymous about 177 MiB, kernel 0.871 MiB. No global cache drop.
- Set slice high/max to 800/900 MiB and touch 230 MiB more in a sibling.
  Both refused. The first heavier run unexpectedly still refused after
  release. Repeated with current measured at 195.828 MiB after release,
  leaving less than the required 608 MiB at high for 128. Raising only
  trial high to 840 MiB restored admission. A lighter run recovered
  without changing limits. This tests capacity refusal, not sustained load.

Counters can lag and are sampled separately. The gate cannot establish
slice history after removal. Keep placement stable since boot. Simulated
tests cover dirty, writeback, kernel, shmem, swap and off-list residuals
after replacement. Only the lock case demonstrates real surviving file
charges here. No profile qualified. Installed ARM64 sustained pressure,
actual UID and deployment boundaries, physical playback, browser resource
qualification and #237 integrated acceptance remain open.

## Trial 5 accounting

[Review at 417b8ee](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6397748928)
showed 145 MiB resident after eight cold reads. This experiment proposes
a **narrower incremental limit** than total residency. Exclude only the
estimated clean reclaimable Linux filesystem cache remaining between
starts. Continue reporting total residency separately. This change needs
independent acceptance before qualification. Keep the table below provisional.

- Keep trial 4's full additional demand (including the new read), 28 MiB
  retention across downgrades and restarts, live common sockets and all
  participating swap. Add each owner's entire kernel, dirty, writeback,
  unevictable and shmem charges plus positive file bytes outside active
  and inactive file LRUs. Accept double counting. Reject missing accounting
  and unmatched host FOLL_PIN acquisition/release totals. These counters
  cannot establish that every page is reclaimable. Exclude environments
  with untracked pins or uncertain storage behavior from qualification.
- Never subtract cache from memory.current at high or max. Preserve the
  service checks, host MemAvailable and 512 MiB playback reserve. The
  128 MiB HTTPS case has just 4 MiB left for sockets, swap and all new
  residual charges combined. Real deployments could stay blocked.
  Owner anonymous ceilings do not prove 28 MiB combined retention.
  Require matched installed measurements of that allowance, reader and
  SceneCanvas coexistence, readahead, kernel and socket overshoot and all
  margins before acceptance. Keep export disabled outside isolated trials.
- [Trial enrollment](../operations/runtime.md#original-video-samples-247)
  now restricts video alone. Local non-video administration does not
  require revocation or reboot. The editor checks approval and the saved
  policy on initial render and every selection refresh. Restored 64 shows
  Settings guidance and no Start. An unreadable policy has separate feedback.
  The authenticated regression failed before correction and recovered
  after explicitly saving 256 without restarting. Chrome also recovered
  from 64 to 128 on autosave, played intercepted WebM muted, preserved
  Stop and focus, and cancelled a pending start when a later autosave
  returned a different policy. No second sample request.

### Cold reads under competing playback

Linux 7.0.0-44 x86-64, ext4. Temporary systemd user unit with MemoryHigh
320 MiB, MemoryMax 400 MiB and swap disabled. One combined pytest scope
with the authenticated presentation journey, CSRF, listener, spawned
reader, native Waitress wrapper consumed to disposal and three ordered
one-second photos on scheduled software endpoints. Simulated UID, consent,
HTTPS selection, socket, host availability and service layout. No network
delivery. Feed combined memory.stat as runtime and real host pin readings
into trial 5. Other owners use fixture counters. The real pressure limit
is separate from simulated service admission.

1. Write distinct 20 MiB MP4-signature fixtures at the selected path.
   Sync each new fixture, advise DONTNEED only on that fixture, require
   zero initial mincore residency. Retain old inodes under non-video names.
   Wait 4.1 s after each disposal. Eight 512 starts delivered 18 MiB each
   in 445–480 ms per request. Fixture residency grew by 18.125 MiB each.
2. Select 128 and reload the admission module. Include 145 MiB cache in
   simulated runtime current. One byte short of 582 MiB free refused.
   At equality, mlock of 6 MiB of the first file refused, then after
   unlock a separate dirty file (6.008 MiB dirty total) refused. After
   fsync and 500 ms, 0.012 MiB dirty, zero unevictable, 1.445 MiB kernel.
   The 6 MiB sample succeeded in 451 ms. Residency reached 151.125 MiB.
3. Touch 138 MiB anonymous in the same scope. Allocation took 41 ms.
   Fixture residency immediately measured 79.125 MiB, then 33.75 MiB
   after a three-second hold and release. Peak 320.2 MiB, 460 high
   events, zero max or OOM events. All 34 deliveries in order, two
   during pressure. An earlier run with simulated residuals took 39 ms,
   falling to 86.375 then 41.125 MiB with 33 ordered deliveries.

These are allocation times under reclaim, not isolated reclaim latency
or proof of uninterrupted physical playback. Repeat this distinct-file
downgrade alongside matched controls under installed finite limits with
actual restarts, pinned and dirty samples, per-owner peaks, reclaim stalls,
frame deadlines and recovery. No shared cache eviction or idle subtraction.

## Trial 4 admission

At [a7d6a0d](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6396868189)
the authenticated presentation journey, with the real gate, 8 GiB available,
1 MiB per scope and zero sockets, returned 409 memory instead of the sample.
The 128 MiB default cost at least 222 MiB.

Trial 4 supersedes the transport-only enrollment and BytesIO in the design.
Its remote-only setup restriction is superseded by trial 5. Earlier
measurements do not validate the new residual checks.

| Budget MiB | MP4 head + tail MiB | Source / Blob MiB | Spacing s | Refuse sock MiB ≥ | Extra direct / TLS MiB |
| --- | --- | --- | --- | --- | --- |
| 128 | 5 + 1 | 96 | 2 | 4 | 84 / 96 |
| 256 | 8 + 1 | 256 | 3 | 8 | 90 / 102 |
| 512 | 16 + 2 | 384 | 4 | 8 | 108 / 120 |

WebM uses only the head. Retire 64 from Settings because even the cold
reader leaves too little room for delivery. Keep 0017 and restored choices
readable. No export at 64 or automatic increase.

- One private anonymous mapping up to the sample cap, committed on write,
  shrunk to verified length, released on native wrapper close. Limit each
  Waitress read to one 64 KiB packet. No new disk spool or proxy changes.
- For a maximum sample of S MiB allow S + 8 web, S + 64 runtime including
  reader and file reads, and 12 for Caddy on HTTPS. These include provision
  for new socket charges above the starting gate. Always add 28 MiB for
  shared retention including prior 512 starts, plus live system.slice sock
  and all participating service swap to the incremental comparison.
  No idle subtraction, credit from unrelated reclamation or reset when
  sockets empty. The allowance is over twice the roughly 12 MiB combined
  post-transfer growth in the initial revised TLS series below.
- Reject outside the trial's pre-start anonymous plus swap ranges, even
  with unlimited cgroups. Web 96, runtime 160, Caddy 48 MiB ceilings
  accommodate the observed idle services (including about 132 MiB anonymous
  in the separate installed runtime) with margin. These conservative
  exclusions can block unrelated heavy users. They do not measure ownership.
- Check actual memory.current under both high and max against each owner's
  additional demand plus its swap. Require 512 MiB extra for playback on
  runtime, system.slice and host. Check the combined additional demand and
  swap at system.slice and host MemAvailable. Require standard system units
  and accounting. Counters are samples, not reservations. The margins are
  trial assumptions requiring sustained installed validation.

### ARM64 paired trials

Ubuntu 26.04.1 ARM64, Python 3.14.4 on piserver. Same isolated UID and
listener arrangement as the historical trial, under /run/pcs256. No access
to the 0600 clip as web. Temporary system.slice services in a loopback-only
network namespace. Production Waitress options, separate managed config,
approval, DB and socket, installed interpreter and checkout source.
Used stock Caddy 2.6.2 with the linked HTTP/1.1 site on 443, upstream 8080,
verified temporary IP certificate. A separate Python client in that namespace
logged in, created a whole-folder draft and saved budgets with CSRF. LAN
mode bound 0.0.0.0 but clients used loopback. No setup browser on the host.

FFmpeg testsrc2, 1080p30, five seconds at 48 Mbit/s target, ultrafast H.264
MP4, 23,518,488 bytes. Sample service memory.current and common sock every
10 ms through 600 ms after completion. Read 64 KiB chunks or stop after
32 bytes, compete, GET Settings, hold three seconds then disconnect.

1. For sizing only, bypassed admission. Direct BytesIO web grew from
   71.58 MiB to 109.95 after full and stalled transfers through 512,
   still 110.05 after downgrade. With the new mapping, control then full
   and stalled at each tier, repeat 512 and return to 128. Web went from
   71.84 to 73.90 direct and 70.66 to 72.69 HTTPS. HTTPS runtime went
   from 55.97 to 63.77 and proxy 26.31 to 28.07 MiB. Cold reader increase
   about 60 MiB. Largest observed HTTPS web and proxy increases per
   attempt under 23 and 6 MiB respectively.
2. Restored admission with trial 4 logic at 5c32bd9, substituting only
   temporary unit names in the gate. In loopback, LAN bind and HTTPS,
   memory.high 8 MiB above web usage refused 128. After restoring capacity
   each delivered 6,291,456, 9,437,184 and 18,874,368 bytes at the
   respective tiers. Concurrent requests during stalled 512 returned busy,
   Settings worked and retry delivered 18 MiB. Early downgrade still busy
   within four seconds. In a further HTTPS series a Settings control and
   pressure refusal each added at most 0.10 MiB sampled per service.
   Three full 512 transfers interleaved with two stalls peaked at
   97.34 / 117.90 / 32.86 MiB web / runtime / proxy, sock 8.55 MiB.
   After spacing, downgrade delivered 6 MiB.
3. Restarted just the HTTPS web unit after 512. With unrelated TCP
   queues at 5.32–6.75 MiB five downgraded attempts refused memory.
   Recovery at 0.01 MiB delivered 6 MiB. Another run admitted full and
   stalled 128 at 3.84 MiB, peaked at 10.54 MiB sock, refused twice at
   4.41 MiB and recovered. This demonstrates overshoot, not a hard cap.

Separately, a local authenticated software playback probe held 18 then
6 MiB responses open for 3.5 seconds each with competing busy requests.
A single static image gave no progression signal. With three distinct
images, two then three further ordered deliveries occurred with unchanged
active state. Simulated counters and UID. No installed playback claim.
These short trials cannot establish long-term retention, cold filesystem
cache behavior, arbitrary restart overlap or physical playback safety.

## Corrections after the independent review

At [4953bc9](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6396320830)
local probes reproduced admission after resetting the web baseline and
separately after unrelated reclamation masked proxy growth. The authenticated
route reported a changed selection after a second pread failed. Both success
and refusal accepted an empty record as EOF. Chrome hid Stop at 375 px and
lost keyboard focus after a delayed save.

- Trial 3 removes the baseline. Charge full cgroup v2 memory.current and
  memory.swap.current of web, runtime, Caddy on HTTPS and user.slice, plus
  the common system.slice socket counter even where charges overlap.
  This includes non-preview allocations and cache. Keep the existing host
  and finite cgroup reserve checks. Assume the standard service layout and
  all local setup browsers under user.slice. Missing accounting refuses.
  Simulated counters check fresh web state, unchanged aggregate despite
  retained proxy bytes, runtime and user-session charges and downgrade.
- Always allow for a possible local browser. Add 128 MiB (above the earlier
  observed Chrome peak increase) and two sample copies to the earlier
  reader and delivery estimate. Before residuals that is 193.5, 222, 240
  and 294 MiB respectively. **64 and the default 128 always refuse**.
  Even 256 and 512 can refuse indefinitely. This deliberately conservative
  gate does not establish a bound on browser internals or prove usable
  profiles. Remeasure placement, Blob materialization and retention before
  considering a less restrictive mapping.
- Both private hops prefix each media record with one zero byte outside the
  payload length. JSON aborts can replace any record. Linux SO_PASSCRED
  distinguishes even zero-length records from EOF under the same deadline.
  Spawned-reader faults exercise storage, timeout and allocation errors
  through the authenticated route, including a short remainder. No partial
  attachment. Protocol faults report reader unavailability. Two local
  spawned readers exited cleanly without a traceback on disconnect before
  the header and after one full packet with a 7 MiB plus 8 byte fixture.
- Chrome with a generated WebM and intercepted video response exercises
  keyboard start, advancing frames, 1280 to 375 px resize, touch Stop and
  Enter then Space while a save reply is delayed. The matching control
  retains focus and stopped status without another media request.

## Historical ARM64 trial

Product revision b5aac973d5efe1d92d0681140572cb91e0472dd2 on piserver,
Ubuntu 26.04 ARM64, Python 3.14.4, installed Waitress 3.0.2 and extracted
distribution Caddy 2.6.2. Used temporary system.slice services, installed
postcardscene-web and postcardscene UIDs and group, separate configuration,
database, signing authority, approval, media and socket directory. Web UID
read of the 0600 recording failed. The running appliance remained separate.
Used the production web entry point and the actual PhotoListener with
managed runtime config and spawned reader, without the rest of RuntimeHost.
The service limit lookup for postcardscene-runtime.service consequently
saw the live unit while the sampled reader ran in pcs247-runtime.service.
This is isolated ARM64 evidence, not an installed upgrade or playback run.

Start each mode afresh. Log in, open a saved draft with one local whole
folder, change settings via CSRF forms, wait 4.2 seconds, then POST the
same draft and read in 64 KiB chunks. Use ascending profiles in one process
per mode. Direct loopback on 18080. HTTPS inside a network namespace with
the [stock site](247-stock-delivery.md#stock-profile) on 443, upstream
127.0.0.1:8080, trusted temporary IP certificate and no access log.
The client verified the chain. Sample service memory.current and anonymous
bytes plus system.slice sock every 10 ms until 500 ms after completion.
All eight transfers returned the expected lengths in 0.84–0.94 seconds.

MiB below. Prefix also applies to WebM. Ceiling covers source and logical
Blob. The last columns give incremental sampled aggregate service peak and
end, followed by peak incremental slice socket charge. Do not sum overlapping
counters. Each start uses 64 KiB packets and checks available memory for
the budget plus 512 MiB reserve, including finite service caps.

| Budget | Head + tail | Ceiling | Spacing s | Socket refusal | Direct peak / end / sock | HTTPS peak / end / sock |
| --- | --- | --- | --- | --- | --- | --- |
| 64 | 1 + 0.25 | 32 | 2 | 2 | 61.9 / 7.8 / 0.16 | 62.2 / 9.3 / 0.31 |
| 128 | 5 + 1 | 96 | 2 | 4 | 57.8 / 0.1 / 0.37 | 58.1 / 1.5 / 3.80 |
| 256 | 8 + 1 | 256 | 3 | 8 | 68.1 / 5.5 / 1.67 | 67.8 / 5.2 / 4.32 |
| 512 | 16 + 2 | 384 | 4 | 8 | 84.8 / 15.3 / 1.59 | 85.1 / 19.7 / 8.71 |

The first 64 MiB experiment with 2 + 0.5 MiB reached 67,174,400 bytes
over baseline on HTTPS. Reduced and repeated above. A 512 to 64 downgrade
after earlier direct transfers refused in 11 ms. The revised 64 tier has
little margin. At 512 the HTTPS socket counter overshot by 0.71 MiB even
without deliberate stalls. That build used a trial allowance of 58 MiB plus
four times the sample cap and charges slice anonymous growth since the
lowest observed start plus current socket usage. Other processes could mask
growth or provoke refusal. A web restart lost the observed floor.

At 256 MiB repeat three cycles per mode with a 4096-byte receive buffer,
read only 32 response bytes, immediately attempt a competing POST, wait
three seconds, fetch Settings, disconnect, wait four seconds, fully read
a retry, wait three seconds. All slow starts returned 200, competing POSTs
returned busy in 8–9 ms direct and 18–19 ms HTTPS. Settings remained
available and all retries returned 9 MiB. Socket usage returned to 8192
bytes after each retry. Aggregate anonymous residency after recovery was
168.0, 168.3, 168.5 MiB direct and 217.5, 217.8, 218.1 MiB HTTPS.
These short observations cannot exclude continuing growth.

## Browser trials

Headless Chrome 159.0.8154.107 on Linux x86-64 over SSH forwarding to
the direct service, real pages and media, no Playwright mute flag. FFmpeg
testsrc2 at 30 fps, five seconds, ultrafast H.264 with AAC sine, index at
end. The 16 Mbit/s target used 1280 × 720, the others 1920 × 1080.
Numbers are observed frame callbacks. Short results gave bounded-sample
feedback. 60–61 reached the two-second stop. Video was absent before the
gesture and removed afterwards. Widths 375 and 1280 had no page overflow.

| Bytes / target Mbit/s | 64 | 128 | 256 | 512 |
| --- | --- | --- | --- | --- |
| 9,921,510 / 16 | 9 | 60 | 60 | 60 |
| 17,236,250 / 26 | 11* | 36 | 61 | 60 |
| 23,566,122 / 48 | 8* | 28 | 48 | 61 |

The first row's 64 and 128 observations used the revised trial. Other
observations used a05c521 with identical browser and upper-tier windows.
Asterisks mark the superseded 64 tier. Each adjacent increase yielded
sustained motion on one more fixture. No broad camera compatibility claim.
The isolated PipeWire monitor recorded zero samples above silence on the
16 Mbit/s runs. Playing the extracted audio to the same sink produced
nonzero samples. No acoustic measurement.

On the largest fixture, sampling Chrome process PSS at roughly 100 ms
intervals gave peak increases of 119899, 120702, 100924 and 95751 KiB in
ascending order on the original trial. End changes were +26141, −8128,
−8564 and −18316 KiB. Keyboard Stop during fetch left focus on the
control and zero video elements. At 375 px the revised trial also stopped
during autosave and via touch and keyboard during motion with focus retained.
This unconstrained remote browser alone
could exceed the small appliance tiers if colocated.

## Integration and open gates

Local tests exercise the real draft, review, conversion and scheduling
owners with software playback endpoints. test_presentations covers direct
entry, copy, validation, grouping, exact picks, stale confirmation, inactive
save, separate Show and Sleep. test_photo_groups, test_guided_photos and
test_mounted_photos exercise exact streams across sources, overlap, missing
items, mixed groups and mount decoys with simulated topology. The extended
remote-copy journey checks ordered images and unchanged active state
during a FIFO-stalled video read, timeout, child retirement and successful
retry. test_photo_recovery covers the rendered narrow selection and recovery.
No final #237 acceptance.

Still require the actual installed service topology, real mounted outage,
remote direct LAN and external TLS enrollment, forwarding and renewal,
restart and crash under pressure, protocol and malformed client cases,
matched refusal and control loads, spill and FD accounting, near-threshold
and sustained pressure, and playback headroom. Verify constrained and local
browser memory and disk near Blob ceilings, overlapping tabs, more recording
types and cancellation races. The remaining integrated #237 browser journey
and independent review stay open. No release or hardware support claim.
