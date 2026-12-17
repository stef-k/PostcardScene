# Video preview qualification, 17 December 2026

**Hold all three profiles and keep export off.** Tested application revision
`084452665d8d7e660ae2f4859a0ff8f516baad65` for [#247](https://github.com/stef-k/PostcardScene/issues/247).
The [independent PASS](https://github.com/stef-k/PostcardScene/pull/256#pullrequestreview-6399186551)
covers correctness and managed placement. The
[production gates](247-video-preview.md#implementation-gates-after-review)
remain open. No implementation change or demonstrated application defect.

## ARM64 boundary

On Ubuntu ARM64 the live 0.1.0.dev4 environment had web UID 997 and
runtime UID 999 directly in system.slice. No trial approval or child
slice. Kept the same live PIDs and data. Prior local use since boot
unknown. Do not enroll this installation on this evidence.

Used an archive of the reviewed source with the installed Python 3.14
environment. Separate transient systemd services used the same two UIDs,
an isolated database and socket, disposable credentials and generated
media only. Web could not read the mode 0600 clip. Used production
Waitress options, PhotoListener with spawned reader instead of the full
player, and extracted Caddy 2.6.2 as UID 65534 for HTTPS. Mapped config,
active link, socket, slice and service lookups to trial paths and names.
No simulated counter values. Each service had an 850 MiB limit, 125%
CPU quota and nice 5. Private loopback only, no browser access. A byte
sink logged in, created a whole-folder draft and saved budgets with CSRF.
Used the [stock site](247-stock-delivery.md#stock-profile) on 443 with
a verified temporary IP certificate and upstream port 8080.

Slice inode 75914 survived all services stopping, switching transport and
restarting all three. StopWhenUnneeded was no. On fresh login the original
HTTPS enrollment still delivered 6 MiB. Anonymous presentations GET
redirected. Missing CSRF returned 400. Missing, malformed and wrong-mode
approval returned 403. Setting web memory.high 6 MiB above current
returned 409 memory. Restoring it delivered 6 MiB. Reuse the review's
installed Linux and simulated recovery checks within their recorded limits.
On the real socket the same video packet from UID 999 returned
runtime refusal while UID 997 received the expected MP4 header. Deliberate
recreation of the isolated slice as 80440 invalidated the old approval.
No installed ARM64 upgrade, restore, reboot or production restart.

## Transfer pressure

One series per mode, in table order. Direct had one warm-up transfer.
Per row alternate four complete reads with three reads stopped after 32
bytes. During each hold attempt eight competing POSTs and eight Settings
GETs at 400 ms plus request time. Disconnect and wait 1.1 s. Wait 4.2 s
after complete reads. Each mode ran over two minutes. All 16 complete
lengths matched, including downgrade. All 96 competing POSTs returned
409 per mode. All 96 GETs returned 200, p95 to headers 22 ms direct and
27 ms HTTPS, maximum 44 ms each. No matched control latency claim.

MiB. Sample the service slice about every 25 ms plus probe time. Show
absolute memory.current start / peak / end, maximum slice socket charge
and maximum total open descriptors including children. Costs overlap.

| Budget | Direct memory | Sock | FDs | HTTPS memory | Sock | FDs |
| --- | --- | --- | --- | --- | --- | --- |
| 128 | 134.7 / 196.9 / 137.1 | 4.06 | 42 | 150.3 / 219.8 / 161.6 | 6.36 | 48 |
| 256 | 137.0 / 202.0 / 139.9 | 4.06 | 45 | 161.8 / 227.1 / 163.8 | 8.54 | 49 |
| 512 | 140.1 / 213.4 / 142.2 | 4.06 | 45 | 163.4 / 239.1 / 166.2 | 8.50 | 48 |
| 128 again | 142.4 / 203.6 / 144.3 | 4.06 | 34 | 166.3 / 229.0 / 169.5 | 6.41 | 42 |

Anonymous start to final grew 132.5 → 142.0 direct and 147.6 → 166.6
HTTPS. Both below 28 MiB growth over this interval, both still rising.
FDs ended at 22 and 30. Socket readings returned to zero after each
cycle. Thresholds of 4 / 8 / 8 MiB govern starts only. Deleted open
files excluding /dev/zero reached 32 KiB direct and zero HTTPS in samples.
No body-sized spill observed. Short-lived or named writes could escape
this probe. No swap configured, so zero swap gives no swap-pressure proof.

In an additional HTTPS 128 run, unrelated TCP queues in system.slice
raised its socket reading to 7,675,904 bytes. Admission returned 409
memory. After drain to 8,192 bytes a full retry succeeded. A held
response produced three busy then seven memory refusals. Disconnect
and retry delivered 6 MiB. An earlier client outside system.slice left
that counter at 8,192 bytes and did not trigger refusal.

## Browser costs and benefit

Tested the reviewed video-preview.js with a separate loopback fixture
server, no appliance export. Generated five-second 1080p30 testsrc2
H.264 ultrafast MP4 with AAC sine at 16 / 26 / 48 Mbit/s video targets.
Extended mdat with padding before the final moov to the logical ceiling,
using the actual head and tail windows. An initial invalid padding attempt
gave no frames. Discarded initial memory readings when Chrome moved to
its own scope. Used dedicated 640 MiB cgroups with swap disabled. Values
include the browser baseline, exclude the fixture server and cannot
account for external GPU allocations.

On x86-64 Chrome 159, alternate 1280 and 375 px with keyboard start.
Count frame callbacks with mute and zero volume. After the three clips,
repeat the largest three times including one touch Stop. Record baseline,
kernel memory.peak, memory.current five seconds after the series and
remaining space to the browser cap at peak, all MiB.

| Budget | Body / logical MiB | Frames by target | Reached two seconds | Base / peak / end | Spare |
| --- | --- | --- | --- | --- | --- |
| 128 | 6 / 96 | 60 / 40 / 27 | 1 of 3 | 149.7 / 466.2 / 326.1 | 173.8 |
| 256 | 9 / 256 | 60 / 59 / 47 | 2 of 3 | 149.8 / 538.4 / 394.8 | 101.6 |
| 512 | 18 / 384 | 59 / 60 / 60 | 3 of 3 | 150.1 / 442.6 / 226.1 | 197.4 |

Each tier finished one additional clip. Short motion ended with bounded
sample feedback. Low peak on one 512 run cannot establish lower cost.

### Repetition and failure

In fresh scopes repeat the largest clip 16 times with Stop on attempt
four. Peaks / 12-second ends were 574 / 307, 587 / 401 and 420 / 173
MiB respectively. The 128 run waited 600 ms after each outcome. The
others targeted starts 3.3 and 4.3 seconds apart. Profile directories
peaked around 2.5 MiB. This misses deleted temporary files and storage
outside the profile.

**256 failed the constrained browser trial.** At 600 ms after each outcome,
the browser closed on attempt 14. systemd recorded an OOM kill. A longer
fresh run targeting 3.3 seconds between starts, above the three-second
admission spacing, closed on attempt 21. Last completed current 497.4 MiB,
peak 640 MiB, memory.events oom_kill 1. The page disappeared instead of
remaining available for photo review. Both failures used the isolated JS
fixture. The observations do not distinguish browser reclamation, decoder
costs and application retention. No safe browser minimum established.

### Local ARM64 browser only

Separate network namespace, disposable Chromium 158 profile, headless,
145% CPU quota, private devices. A separate static fixture process supplied
the largest padded sample. No connection to the trial or appliance API.
Six automatic starts per profile, 700 ms after each outcome, Stop after
250 ms on attempt three. Record muted zero-volume callbacks. Sample
current and allocated profile directory space roughly every 200 ms for
175 samples. First column of costs uses sample ten during startup before
motion. Kernel peaks cover startup too.

| Budget | Frames excluding Stop | Early / peak / final MiB | Spare to 640 | Profile peak MiB |
| --- | --- | --- | --- | --- |
| 128 | 21–26, short | 167.6 / 355.0 / 174.8 | 285.0 | 2.71 |
| 256 | 40–45, short | 161.5 / 358.2 / 164.1 | 281.8 | 2.71 |
| 512 | 52–56, finished | 162.4 / 420.2 / 165.2 | 219.8 | 2.72 |

All three Stops reported stopped with zero callbacks. No OOM kills.
These measurements do not authorize local export. Never add separate
peaks as if measured together. No concurrent local playback, real mobile
device, acoustic or hardware decoder claim. Reuse earlier
[PipeWire evidence](247-implementation.md#browser-trials) only for those
recordings and that sink.

## Storage and integrated setup

In a disposable x86-64 KVM guest, Linux 6.14, mount a read-only loopback
SMB share through kernel CIFS 2.0 with cache=none, soft and actimeo=1.
Use the real listener handler, socketpair, spawned reader and packet
validator with simulated approval, UID lookup and budget selection.
A 10,655,685-byte MP4 delivered 6 MiB in 1.85 s. Pause the SMB server.
Timeout in 4.11 s, zero bytes and child retired. Resume and retry
delivered 6 MiB in 1.97 s. Unmount exposed a valid 16,574,068-byte
same-name local MP4. Storage refusal, zero bytes. After remount the
first read refused storage after 6 MiB of internal packets. A retry
after two seconds succeeded in 1.89 s. Only terminal success counts.
No HTTP export on this probe. Earlier guest runs with dependencies on
the slow shared filesystem timed out even during recovery. With packages
copied into guest RAM, actimeo=0 also refused the first remount read.
No proof of immediate recovery, physical NAS, NFS or simultaneous
installed playback.

On the exact application head 100 tests passed across test_presentations,
test_photo_recovery, test_photo_groups, test_guided_photos,
test_mounted_photos, test_photo_picks and test_photo_setup. Covers exact
multi-source playback, mixed groups with simulated mounts, overlap,
missing picks, direct and recursive scope, copy, validation, rollback,
inactive save, stale confirmation, explicit Show and scheduled Sleep.
Reuse [#246 software acceptance](https://github.com/stef-k/PostcardScene/issues/246)
at `f8492e53a43d028db7a94081f7d3c6a988af2407` for prior selection and
restore journeys. The video change requires its own integrated evidence.

Two extra authenticated Chrome journeys used Waitress, actual IPC,
generated 16 Mbit/s MP4 and the scheduled software host. Simulated
consent, peer UID lookup and counters. Start A explicitly. During muted
preview of B ordered deliveries advanced 2 → 3 at 1280 px and 4 → 6
at 375 px with unchanged A. Keyboard Stop on desktop. Schedule Sleep
during narrow preview and verify suppression through photo review and
inactive save. Second journey added 26 exact picks in two POST batches
beside B in one summary. Keyboard review and removal on page two left
25 names saved. An initial harness string predicate hit CSP. Used a
function predicate and kept CSP intact. No physical panel observation.

## Profile decisions

Subtract trial demand and the 28 MiB retained allowance from each budget
before sockets, residuals or swap. This gives arithmetic room, separate
from measured free memory. The 512 MiB playback reserve is additional.

| Budget | Direct / HTTPS room MiB | Verdict |
| --- | --- | --- |
| 128 | 16 / 4 | Hold default. Narrow HTTPS margin, socket overshoot and no concurrent installed playback proof. |
| 256 | 138 / 126 | Hold. Extra completed clip, but reproducible constrained browser loss. |
| 512 | 376 / 364 | Hold. Best fixture coverage and largest transfer cost. Combined playback and browser headroom unproven. |

Still require a clean isolated installed ARM64 target with exclusive
remote decoding, full managed recovery, active physical playback and
Sleep, real share interruption alongside playback and integrated #237
acceptance. Repeat pressure to stability with swap, named and deleted
output accounting, matched controls, crash under load, competing tabs,
actual remote clients, more recordings and external LAN/TLS and protocol
cases in the linked gates. Preserve the browser failures for diagnosis.
No release, default change or closure recommended.
