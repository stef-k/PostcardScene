# Unattended operation on Raspberry Pi 5 (#127)

**Current verdict — BLOCK.** The [targeted retest](#targeted-retest-after-232)
passed all three remaining ordinary recovery checks. Controlled abrupt-host
recovery and independent review remain open. The original #231 record follows.

## Original verdict

**BLOCK for #127 and #11.** RuntimeHost could not restart unattended
after a crash with panel control enabled. The isolated web scene also
failed to return during observation. Controlled abrupt-host recovery
remains a separate V0 requirement.

## Reference run

On 2026-12-13 UTC the installed services ran the wheel built from
`26b189ec5fda529f9c21f070ca63d881426c5c8f` (merged #230).
The local and on-device SHA-256 matched
`3748225eb57daa8f0762baf39f6aee96e40b3b0f343c4686767099bf867458bf`.
Temporary unit overrides isolated the wheel, configuration, SQLite,
signing key, browser profiles and cache. The three installed service
files matched the candidate. This qualifies installed behavior only.

The [#66 reference rig](66-pi-phase-b.md) supplied the accepted native
1080p baseline. This run used Pi 5 Model B Rev 1.0, Ubuntu Server 26.04.1
ARM64, kernel 7.0.0-1024-raspi, systemd 259.9-0ubuntu0.1, labwc 0.9.3-1,
wlroots 0.19.2-1 and Chrome Stable 159.0.8154.58-1.
No additional distribution or display mode is claimed.

## Trial results

| Trial | Result | Observation |
| --- | --- | --- |
| Active and disconnected Idle reboots | PASS | Separate enabled graphics, runtime and Waitress units started on both boots. Login returned 200. New boot IDs, processes, runtime directories and panel sockets. The maintainer saw the blue card after Active and a pointer on black before unplugging at Idle. |
| Durable state | PASS | Candidate schema `0014_signal_cec`, integrity and foreign keys checked clean. Athens timezone, Signal settings, schedule and sources survived. The saved selection was first the still, then Idle. No renderer resumed at Idle. |
| Connect, disconnect, reconnect | PASS | PID 1515 throughout. Catalog generation advanced while disconnected. Both attaches reached 1920×1080 at 60 Hz and the maintainer saw the same card. Disconnection gave degraded, unknown Signal status and closed PCM devices. Login remained available. |
| Web restart | PASS | Runtime, labwc, browser and captured pixels were unchanged. |
| Runtime crash | BLOCK | Login stayed available, black appeared and the old cgroup emptied. Automatic retries exhausted the start limit. See below. |
| Invalid configuration | PASS | A disposable unit with the installed restart policy attempted startup five times before systemd refused another start. |
| Graphics loss | PASS | Runtime PID 7470 remained live and degraded, login returned 200, Chrome retired and both PCMs closed. Restoring labwc returned video and HDMI audio. |
| Trusted Chrome crashes | PASS | Killing the browser separately during still and video playback produced the same black frame as Idle. New owners presented content by the next samples within 16 seconds. Video PCM closed, then reopened under a new PID. Old browser and audio processes were gone. |
| Scheduled Signal Sleep | PASS | A one-minute temporary Schedule Sleep retired playback. Output stayed off in samples from 08:18:00 through 08:18:57. Signal On at 08:18:59 retained ownership through the five-second wake delay. Read-only file monitoring showed the once-per-second accesses to `wlr-randr` stopped after 08:17:58 and resumed at ready release at 08:19:04. HDMI audio followed. No physical standby claim. |
| Isolated web crash | BLOCK | Login stayed reachable. The old browser exited and black gave way to the clock. The previously visible page did not return during 61 seconds of observation despite a healthy fixture server. A manual runtime restart restored the same page. |
| Storage and cleanup | PASS | Warning, critical, actual reclamation and unresolved pressure verified below. |
| Abrupt host | NOT RUN | Only the production SD card was available. Neither reboot nor process failure counts. |

## Runtime restart blocker

At 08:14:27 the RuntimeHost main process received SIGKILL during still
playback. The saved selection had just changed to web. The panel socket survived its listener. The installed service
kept failing startup until systemd refused another attempt. The journal
reported fatal startup and the rate limit without revealing private data,
but did not name the socket. Panel control deliberately rejects existing
endpoints. After stopping the unit and verifying no live listener or old
owner, the operator isolated the exact stale test inode. A manual start
then created a new socket and presented the selected web scene.

The installed lifecycle needs safe stale-endpoint recovery while retaining
the refusal to replace a live or uncertain owner. Repeat the crash with
panel control enabled and require one fresh authority without intervention.

## Storage pressure

The runtime's private 1,152 MiB tmpfs kept pressure off the SD card.
The installed #123 inspection primitive reported healthy, warning at
about 952 MiB free and critical near 192 MiB. An initial same-device cache bind was rejected during setup, so the
trials used a separate filesystem. The first pressure pass
refused the retired web profile with unresolved singleton markers.

A separate fresh inactive web context received a copy of the Pi-generated
cache. With trusted playback live, RuntimeHost examined 18 entries and
removed 11 files. All 11 observed deletions belonged to the inactive web
cache. The active browser PID, singleton identities and control metadata
held. Its cache hash varied during use, so byte-for-byte stability of the
live cache is not claimed. Database, configuration, key, media, backup
and original profile checksums matched across cleanup. Runtime recorded
zero restarts and still reported critical until the filler was released.
The same primitive then returned healthy.

## Restoration and #11 audit

At 08:24 UTC the original dev4 installation, configuration, browser
profiles, signing authority, database and unit definitions matched the
pre-run inventory. The original schema remained `0012_backup_policy`.
SQLite integrity returned ok with no foreign-key violations. Runtime,
graphics, web and the backup timer were enabled and active. Login returned
200, HDMI-A-2 was on at 1080p60, the capture was black and both PCMs
were closed. The maintainer confirmed the TV had returned to black.
Temporary overrides, services, storage and fixtures were removed.

**#11 remains open.** #31/#66, #93 and #122–#126 are complete. Separate
service lifetimes, the controlled background, hotplug, scheduled Signal
ownership and resource reporting worked on the reference Pi. The service
restart failure and missing isolated page recovery prevent acceptance.
The reboot runs exercised fresh playback and Idle with a single still.
They did not challenge a populated Previous history or a paused cursor.

Controlled abrupt recovery also remains open in V0. The safest proposed
follow-up requires a disposable boot copy with the original SD card
physically removed and separate approval. An abrupt interruption during
candidate activity would exercise host and filesystem recovery. Check
schema, integrity, catalog, sockets, services and login before any repair.
Power down cleanly, return the original card and repeat the baseline checks.
No VM, service kill or graceful reboot is counted as abrupt-host evidence.
Installation, backup, security, physical panel and release gates retain
their own scope.

## Targeted retest after #232

On 2026-12-13 UTC the same Pi 5, OS, kernel, systemd, labwc, wlroots and
Chrome versions listed above ran main at
`1ba27b76a280b9a5c0169fd8b358ff6d7de0bd7c`. Only documentation changed
since [#232](https://github.com/stef-k/PostcardScene/pull/232) merged at
`0afcbe91ea5b326e834f6143930bf737687366d8`. The locally built dev4 wheel
matched on the Pi before and after reboot, SHA-256
`ae6939c6470734bee0dad9bf068b1c033bf960d3d2b71557d1b430687e999f0d`.

All three installed services mounted the extracted package read-only.
Temporary overrides isolated configuration, database, signing key, profiles
and cache. The backup timer was held during the test. Initial setup lacked
the managed profile markers and failed startup. Provisioning those markers
restored normal startup before testing. The same-device cache mount reported
cleanup blocked as in #231. The earlier separate-filesystem trial remains
the cache evidence. Administration probes sampled the Waitress login page.
Frame comparisons used native Wayland screencopy, with SHA-256 prefixes
below for the full PPM stream.

### RuntimeHost — PASS

At 09:19:36 systemd sent SIGKILL to main PID 24263 during isolated web
playback with Signal panel control ready. Two seconds later the old cgroup
was gone, the screen matched black Idle (`a8aaf2a0a91b2ff2`) and socket
inode 6024 remained. At 09:19:48 all 19 sampled old PIDs were gone.
One automatic restart produced PID 24991, the sole panel listener on
inode 6053. A web-UID status request returned ready with Signal on.
The blue page matched its original frame (`53c7d6ef03da2433`). No socket
intervention or manual start occurred. Web PID 23953 and labwc PID 23952
held and login returned 200 before, during and after recovery.

### Isolated web — PASS

With a single blue page and one-hour dwell, killing Chrome PID 25004 at
09:19:59 left no such process. PID 25313 revalidated that page (HTTP 304)
and reproduced its frame by 09:20:01. For a fresh load during an outage,
the loopback fixture was stopped, connection refusal confirmed and PID
25313 killed. It exited. Black appeared at 09:20:22, followed by changing
saver frames. Black returned at 09:20:30, then the saver again. This
spacing includes browser startup and is consistent with the existing
five-second backoff. Only the fixture was brought back at 09:20:35.
PID 26955 revalidated the same page at 09:20:39 and the original frame
returned by 09:20:40. Runtime PID 24991 held throughout both faults.
Every sampled login returned 200.

### One normal reboot — PASS

After the web trials, a separate ordered Sequence was selected and runtime
started afresh for setup. Its pages were blue, green and red with 30-second
dwells. Virtual pointer clicks on the native controls paused green.
Next, Previous and Next showed red, green and red with Play visible.
The host rebooted normally from that paused third step.

Boot ID prefix changed from `7f7a3c45` to `6ba48b19`. Runtime, Waitress
and labwc returned automatically as PIDs 1572, 1166 and 1384 with zero
restarts. Panel and input sockets were recreated. Login returned 200
while the output was still black and panel status converged from degraded
to ready. The first page request was blue at 09:24:10. Previous on blue
left it there with Pause visible. Green loaded automatically at 09:24:40.
The same Previous click then returned to blue at 09:24:57.

Sequence 2 survived. Settings, sources, widgets, scenes, placements,
sequences, memberships and schedule rows had the same combined digest
across reboot. Both checks found schema `0014_signal_cec`, integrity
`ok` and no foreign-key violations. No repair was performed.

### Restoration and #11 closure audit

At 09:25 the original dev4 target was active. All 2,824 inventoried files
matched, including installation files, configuration, signing key, database,
Chrome profiles and unit definitions. The original database had no selected
Sequence, schema `0012_backup_policy`, integrity `ok` and no foreign-key
violations. All three services and the backup timer were enabled and active.
Login returned 200, the 1080p60 output matched black Idle and both PCMs
were closed. The fixture, overrides and test files were removed.

**BLOCK for #127 and #11.** On the sole advertised Ubuntu reference,
#31/#66 and #93 supply the controlled session and real renderer baseline.
#122–#126 are complete. The #232 changes concern panel endpoint recovery
and held web playback. Reuse #231 for independent service lifetimes,
trusted image/video and audio retirement, graphics loss, no-display and
hotplug, scheduled Signal ownership, bounded startup failure, sanitized
diagnostics and storage pressure. Together with the retest these cover
ordinary recovery. No additional parent-only gap was identified.

**Controlled abrupt host — NOT RUN.** Only the production SD was present.
With separate approval and a disposable boot card, shut down cleanly,
physically remove and retain the original card, then boot the isolated
candidate on the spare with no production storage attached. Interrupt
power once during active playback and catalog work. Boot the spare again
and check service ownership, login, sockets, playback, schema, integrity,
foreign keys, saved settings and interrupted catalog recovery before any
repair. Record and block on corruption. This tests abrupt host and
filesystem recovery on the spare only. Shut down, reinstall the original
card and repeat the baseline checks above. Independent evidence review
remains pending.
