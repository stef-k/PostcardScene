# Unattended operation on Raspberry Pi 5 (#127)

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
