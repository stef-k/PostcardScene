# Roadmap

[User guide](index.md) · [Tested hardware](display-hardware.md) · [Contributor reference](architecture.md)

The [current guide](index.md) describes the source tree. Check the [release notes](https://github.com/stef-k/PostcardScene/releases)
for what you can download. The detailed lists below are engineering goals
and release criteria. An entry here does not establish that it has shipped.

| Stage | What it means for your frame |
| --- | --- |
| [V0](#foundation--v0) · [released](https://github.com/stef-k/PostcardScene/releases/tag/v0.1.0) | Local and mounted media, web pages, one Widget per Scene, schedules and appliance administration. |
| [V1](#rich-scenes--v1) · planned | Richer layouts, Immich, weather and feeds. |
| [V2](#contextual-travel--v2) · planned | Travel displays that change with location and Wayfarer data. |

The phases describe capability boundaries rather than fixed release dates.

## Foundation / V0

Goal: prove that PostcardScene can operate reliably, securely, and recoverably as an unattended media-display appliance before expanding into rich external-data integrations.

### Application foundation

- Python project/package structure
- repeatable dependency/test/lint development workflow
- Flask web/control application
- SQLAlchemy + SQLite persistence
- explicit database migrations/schema identity
- local authentication and host-authorized administrator recovery
- responsive settings/status UI foundation
- separate web/control and long-running runtime/player services
- long-running/background work kept outside Flask requests
- status/health information sufficient to diagnose degraded subsystems

### Core domain

Implement the foundational composition model from the beginning:

```text
Source -> Widget -> Scene -> Sequence
```

V0 only needs a small number of concrete implementations, but media playback should not bypass this model with a separate throwaway slideshow architecture.

Filesystem `MediaItem` catalog records are normalized data produced beneath a `Source`; they do not become a fifth universal composition concept.

### Media sources and catalog

- local directory source
- mounted network-directory source
- SMB/NFS documented as normal Linux mounts
- safe canonical path/symlink boundaries
- source availability/error handling with bounded network-filesystem behavior
- persistent filesystem media catalog suitable for large libraries
- normalized V0 media identity/metadata
- incremental add/change/remove reconciliation
- source outage distinguished from authoritative item deletion
- bounded/cancellable catalog scans owned by the runtime/background-work boundary
- authenticated filesystem Source management, persisted catalog health/counts,
  and runtime-owned manual refresh are operational through the Sources UI (#25)

Do not copy the user's original media into PostcardScene merely to index it.

### Image playback

- image-specific catalog eligibility and immutable Source-relative selection/freshness (#56)
- automatic pairing of two consecutive distinct portraits, with landscape/square/unpaired single fallback (#56)
- caller-owned first/lookahead grouping with consumed count; no image-owned stream
- `fit=contain|cover`, default contain, with fixed black background and centered position
- viewport-driven image/pair geometry with no separate 1080p/4K layout branch; fit/crop and pair regions derive from the active content region
- correct orientation/EXIF presentation behavior
- Chromium image presentation through trusted disposable delivery (#57) and the shared #31 controller (#58)
- useful 1080p/4K quality without unnecessary source recompression
- intentional color/profile behavior and actual browser-format evidence (#59)
- bounded loading/decode behavior for malformed, huge, unreachable or unsupported media
- optional simple fixed image-local fade in #57, without Widget transition configuration

#5 owns image eligibility/grouping/presentation/quality. Catalog metadata readiness
does not establish Chromium format support. Scene/Sequence duration configuration
belongs to #19/#20; runtime dwell, order/shuffle, history and global transport
(Previous/Next/Play/Pause/common controls) belong to #8. Panel safety remains #10.

### Video and audio playback

- ordinary HTML video layers in the shared Chromium SceneCanvas
- local/network video files through the common catalog
- play-full-duration behavior
- controlled skip/failure/load-timeout behavior
- recovery from player/media failure
- hardware decode where supported by the validated runtime
- default-silent Widget audio (`audio_enabled=false`, integer `volume=50`, bounded 0–100); mute stays transient
- intended HDMI/audio-output behavior where supported
- no orphan audio after scene change, skip, sleep, or player restart
- honest supported codec/container boundary rather than universal-format claims

#93 integrates the video layer using #71 catalog selection and #72 fresh pinned
file authority. Keep #73–#75's bounded playback, transport and fail-silent audio
semantics. The standalone mpv implementation is a completed reference, not a
production surface. #8 owns order/shuffle/history and global transport.
#10 owns sleep suppression.

Reliable composable 1080p video is required. #76 establishes the
[tested H.264/MP4 and VP9/WebM 1080p30 boundary](composition.md#video-compatibility)
on installed Ubuntu 26.04.1 ARM64 with native Chrome and explicitly routed
HDMI audio. Native 4K video is optional and not qualified. No transcoding,
persistent proxy or alternate native window. Preserve originals and skip
unsupported content safely.

### Basic web scenes

#82 implements HTTP/HTTPS URL semantics, immutable web-target resolution and
authenticated structured web Source management. The isolated untrusted-web profile
may persist ordinary site state but remains replaceable/non-backup state. Rendering
is supplied by #83 with bounded fresh navigation, one fresh-browser retry and
black fallback. [#84](evidence/66-pi-phase-b.md#installed-web-scenes-84) qualifies
the web path on the native 1080p #31 reference and supplies the web evidence for
#94. It does not qualify mixed Scenes, panel protection or native 4K.

- supported HTTP/HTTPS URL scene/widget
- Chromium kiosk integration
- isolated kiosk browser profile/session separate from PostcardScene administration
- safe URL scheme validation
- configurable duration and bounded load/retry behavior
- basic renderer supervision/restart and safe blanking
- intentional support for local-network URLs within the documented security boundary
- any private/authenticated third-party page uses an explicit isolated session mechanism rather than generic credentials embedded in URLs

This is sufficient to display a Wayfarer share/display URL before native Wayfarer integration exists.

### Basic scenes and sequences

- single-content scene
- portrait-pair scene
- `single`-Scene execution only; persisted split layouts reserved for V1 composition
- scene duration
- ordered/shuffled sequences
- small recent-play/runtime history where useful
- manual next/previous/pause/resume controls where appropriate
- bounded skipping/fallback when sources/items fail
- safe blank/idle behavior when no eligible content remains

#87 supplies explicit nullable active-Sequence selection (`None` means safe idle),
immutable configuration/occurrence snapshots, and default image/web dwell of 30
seconds (integer 1–86400). Membership duration overrides Scene duration; otherwise
image/portrait-pair/web use default dwell and video uses natural EOF. Explicitly
timed video ends at EOF or its deadline, whichever occurs first. Panel-safety
thresholds remain separate. Runtime restart discards cursor/history/shuffle state;
configuration is reread at display-step boundaries.

#88 supplies pure bounded display-step planning: canonical ordered media, shuffled
membership cycles, per-Widget media streams with 32 consumed recent identities,
caller-owned portrait lookahead, and 32 revalidated Previous/Next history steps.
It adds no runtime worker, timer, rendering or controls; #89 owns execution.

The portrait pair is one Widget in a `single` Scene. V0 single-Widget media
Scenes and V1/V2 layered Scenes use one Chromium SceneCanvas. Existing split
layouts remain valid persistence but are non-executable in V0. Multi-Widget
authoring belongs to V1. The [mixed-Sequence run](evidence/94-pi-mixed-sequence.md)
joins the installed #93 path and completed #31, #59, #76 and #84 evidence on the
reference Ubuntu/Pi 1080p appliance. It does not qualify scheduling, panel
protection, another OS or native 4K.

### Operating schedule

#101 implements durable weekly active windows and pure IANA-timezone evaluation:

- at most 64 same-day half-open active windows, Monday 0 through Sunday 6;
- OR semantics, overlaps allowed, full day 0–1440 minutes;
- overnight spans require two explicit adjacent-day rows;
- disabled means active; enabled with no windows means sleep;
- current UTC instant converted through the application timezone: skipped DST
  minutes never occur, repeated minutes obey the same rule both times;
- one durable active/sleep override for integer 1–10080 minutes, absolute UTC
  expiry and compare-clear cleanup of observed expiration;
- atomic configuration replacement and detached immutable snapshots.

#102 adds one independently constructible runtime schedule thread: immediate
current-state evaluation, a fixed 15-second polling budget, cooperative shutdown,
and one bounded injected operating target. Ordinary failures degrade/retry; target
cleanup uncertainty stops the runtime. No transition replay or queue is added.
#103 adds authenticated server-rendered weekly configuration and bounded
temporary overrides, with a request-time configured decision and DB-only saves.
#104 was accepted and merged in PR #206. It connects playback suppression
and panel operating intent in RuntimeHost. Sleep retires playback/audio before
panel-off. Wake checks current Active readiness at the release boundary without
clearing Pause. Existing Schedule overrides are the
manual operating controls. Physical standby/wake remains #116.

### Display power and static-content protection

#218 extends #110 with an opt-in HDMI signal + CEC wake mode.
The saved choice (`auto|cec|ddc|signal|signal_cec`, automatic CEC -> DDC
-> signal priority and strict explicit selection), wake delay (0–30 seconds,
default 5), and maximum static duration (300–14400
seconds, default 1800) persist together. #111–#114 supply bounded hardware owners, verified
physical or signal-only status, readiness, local status and Display settings.
#104 removed transient diagnostic Wake/Sleep and moved the local socket to
status-only access. #115 Unit A removes dormant protection-power infrastructure
and bumps both ends of that socket to strict v3. The accepted schedule/playback
join remains intact, with scheduled operation as the sole panel-power intent.

[#115 Unit B](https://github.com/stef-k/PostcardScene/issues/115) adds a
hardware-agnostic static-content precaution in the existing player and
SceneCanvas. Normal dwell still applies. Running playback prefers a different
eligible result at static expiry. If that is not available, or if playback is
paused at expiry, the built-in clock/date saver takes over. It also covers
unavailable selected playback, reusing bounded recovery. Deliberate Idle is
black. No protection standby, power-on arbitration, duplicate video watchdog
or burn-in guarantee. Existing retirement, safe blanking and fatal recovery
remain. #115 retains the default of 1800 seconds and inclusive 300–14400 range
with no Off in V0. Saved values stay unchanged without a migration. An outage
does not renew static age or make an expired presentation eligible again.

[#116](https://github.com/stef-k/PostcardScene/issues/116) still qualifies
scheduled sleep/wake, backend/device truthfulness and the visible utility
screensaver on real Pi/HDMI. Nothing in #115 hands physical panel authority to
the screensaver. See [runtime](architecture/runtime-and-scheduling.md#static-content-protection-and-utility-screensaver-115)
and [panel power](architecture/graphics-and-panel.md#display-power-management).

### Linux graphics/runtime and unattended operation

- separate `postcardscene-web.service` and `postcardscene-runtime.service` systemd services
- service ordering and restart behavior
- standard runtime user/group and durable-state/cache/log/device ownership expectations
- shared native Wayland/labwc session on Raspberry Pi 4/5 ARM64, qualifying Ubuntu Server LTS first (#62/#66); qualify Raspberry Pi OS physically only before advertising its support
- dedicated non-root user, distro-appropriate logind/libseat or seatd authority, no full desktop/display manager; provisioning remains #26
- Chromium and transient appliance controls target the same intended HDMI display/session
- safe blank/background state during boot/renderer restart
- EDID/display discovery and deterministic mode selection
- physically qualified native 1080p HDMI output (#31/#66), independent of video source resolution
- intended native 4K HDMI compatibility without a 1080p cap; physical 4K is an open follow-up (#194), not a V0 release gate
- output-mode qualification remains separate from renderer geometry; PostcardScene-owned presentation derives from the active logical viewport and must not assume fixed 1080p/4K coordinates
- boot with no display connected plus later hotplug/reconnect
- graphics acceleration and audio-output baseline in #66, video decode evidence in #76
- bounded cache/log growth and disk-space diagnostics
- host reboot/power-loss and runtime failure recovery
- representative Raspberry Pi-class ARM64 physical evidence for hardware-specific support claims

#122 packages the RuntimeHost unit with five-second failure restart, five starts
per minute, a 30-second cleanup bound and weak graphics ordering. Installed
services share `/etc/postcardscene/config.py`; durable/cache/transient roots and
journald-only logs follow the [operations contract](reference/runtime.md#installed-runtime-service-122).
#26 installs/enables/provisions these assets; physical recovery evidence is #127.

This work owns the behavior of an already-installed runtime. Physical panel standby is a separate subsystem, and release packaging/install/update is owned separately.

### Release engineering and managed installation

- GitHub Actions CI for supported Python/runtime combinations
- deterministic dependency resolution/locking
- coherent formatter/linter/static-analysis policy
- dependency vulnerability inventory for release candidates
- supported OS/Python/architecture matrix
- authoritative version identity
- versioned GitHub Release artifacts
- final-artifact checksums
- clean-environment installation/start smoke testing
- standard native-Linux installation layout separating payload, configuration/secrets, durable state, cache/runtime state, and backups
- managed installation/bootstrap path using an isolated project-owned Python environment or equivalent supported mechanism
- dedicated runtime user/device-group/directory creation
- dependency checks for Python, graphics stack, maintained distro browser packages, and display tools
- first-run administrator setup
- explicit database migration on install/update
- previous-release migration/upgrade testing once more than one release exists
- safe forward update preserving durable state with a verified pre-update backup boundary
- truthful partial-failure behavior
- safe removal/reinstall preserving durable state/backups by default
- stable status/doctor-style diagnostics
- exact release-candidate evidence tied to source/tag/version/artifact checksum
- release and upgrade notes

#138 freezes static `pyproject.toml` version authority, exact
`v<version>` release-tag agreement, and CPython 3.12–3.14 CI coverage.
The canonical pure-Python wheel and reproducible hash-locked runtime requirements
are validated by a clean binary-only install. The GitHub Release native archive contains #140/#142/#153's installer lifecycle
and #143's manifest/checksums; extracted final-byte smoke precedes publication. See the
[release-input architecture](architecture/installation-recovery-and-operations.md#deterministic-release-inputs-138).
Generic Linux CI does not establish ARM64 or display support. V0 does not require
PyPI publication, a `.deb`, APT repository, Docker image, target source builds,
auto-update daemon, or transactional rollback engine.

#140 implements clean native installation from those inputs after #139 preflight,
with separate runtime/web UIDs, shared SQLite sidecars, private signing authority,
explicit bootstrap and versioned service activation. Real two-UID Linux CI proves
software/DAC behavior; #143 adds final artifact verification while physical Pi
gates remain open. See [managed operations](reference/installation.md#managed-initial-installation-140).

#144 implements recovery-backed forward update through #175–#178: verified target
bundle, continuous backup lock, explicit migration and finish-forward-only durable
commit. The single installed-Linux lane uses an unpublished synthetic predecessor;
#145 retains exact-candidate closure and no physical support gate is closed by CI.

### Backup and restore

Back up PostcardScene's own durable state, not the user's external media libraries.

V0 should provide:

- authoritative durable-state inventory
- SQLite-consistent backup rather than blind live-file copy
- database/archive integrity verification
- application/schema/archive version identity
- required installation-owned secret/key state where credentials must remain recoverable, or explicit credential-reentry classification
- filesystem media catalog classified as regenerable derived state; require fresh reconciliation after restore
- local or administrator-provided already-mounted backup destination
- manual and scheduled backup
- integrity checksums
- atomic publication of complete backups
- bounded retention of owned archives only
- backup listing/freshness/verification
- deliberate in-place restore
- deliberate clean replacement-host/cross-host restore
- disposable restore drill
- post-restore database/schema/secret-state validation
- pre-update recovery integration where schema/state changes justify it

External photos/videos, NAS libraries, Immich assets, replaceable caches, thumbnails, and logs are excluded by default.

### Security, trust boundaries, and secrets

- explicit control-interface bind/network/HTTP/HTTPS/reverse-proxy support boundary
- persistent protected session/application secret
- secure password/session/CSRF behavior
- bounded login abuse protection
- credential-at-rest strategy before long-lived third-party credentials are introduced
- deliberate local administrator/password recovery
- isolated untrusted Chromium web-scene profile
- safe URL schemes and no arbitrary local-file/script execution through web scenes
- validated filesystem and subprocess arguments
- unprivileged Flask process; narrow privileged helpers only where required
- redaction of secrets from errors/logs/status/doctor/backups
- no external telemetry/analytics by default
- release dependency/advisory and artifact-secret checks
- bounded end-to-end V0 trust-boundary closure review

V1/V2 provider integrations must extend this security/privacy model for outbound HTTP, credentials, retention, and third-party data handling.

### End-user experience and user journeys

Before V0 release, validate the ordinary journey from first login to a visible
presentation, then changing content, checking what is playing or why it is not,
setting the schedule and recovering from an unavailable source. The guided path
uses one bounded picker to add whole folders or individual photos from multiple
approved local or already-mounted SMB/NFS folders to a presentation. Provide
representative photo previews. Let administrators browse and play individual
videos through completion in setup (#247). Adding individual videos to saved
presentations remains [post-V0 work](https://github.com/stef-k/PostcardScene/issues/209).
Reuse the existing composition model. Autosave
unfinished work across sign-out and reboot. Let administrators resume, rename
or delete drafts. Require explicit inactive save and protect the selected
presentation against deletion. Preserve shared dependencies and original media. Show the
configured selection separately from confirmed playback or unknown state.

Use the same authenticated setup interface either locally on the appliance or
remotely from a phone or computer. Remote browsing, preview, inactive save,
cancellation and failed validation leave playback untouched and never show
admin UI on the appliance display. Explicitly entering local setup temporarily
uses that display and suppresses playback and audio. Leaving setup without
activation preserves the existing presentation. Draft edits never mutate the
active presentation, even when starting from shared dependencies. Activation
requires separate confirmation, respects scheduled Sleep and may briefly show
black.

Validate desktop and narrow/mobile use, keyboard access and contextual help. The
[V0 usability epic](https://github.com/stef-k/PostcardScene/issues/211) owns
acceptance after #10 and #11 close and before the final documentation and release
gates. Folder-name conventions, broader item selection and richer provider
setup remain [post-V0 source work](https://github.com/stef-k/PostcardScene/issues/209).
Portable packages and SSH content deployment belong to
[separate post-V0 planning](https://github.com/stef-k/PostcardScene/issues/213).

### Documentation and operator guidance

Documentation is part of feature completion rather than a final cleanup stage.
Use concise inline guidance, actionable empty/error states and links from relevant
control pages to existing operator or user documentation. Keep help discoverable
without introducing a second help platform.

V0 documentation should remain lean while covering:

- development/test/dependency workflow once stable
- supported/tested Linux/Python/architecture/hardware expectations
- installation, first-run, upgrade, safe removal/reinstall
- service/status/log/disk troubleshooting
- media source/catalog/reconciliation behavior
- image/video/audio behavior and limitations
- graphics-session and physically tested 1080p behavior, with intended but unqualified 4K identified separately
- display-power configuration and practical CEC/DDC/DRM limitations
- timezone/DST scheduling behavior
- control-network/security/secrets/password-recovery boundary
- backup, verification, in-place restore, and replacement-host recovery
- MIT project license plus required third-party notices/attributions before public distribution
- release notes/changelog discipline
- responsive/accessibility baseline for the control UI

Prefer updating the existing authority documents and the installation, runtime
and display guides linked from [Appliance operations](operations.md), rather than
creating many small documents prematurely.

### V0 completion criteria

V0 is successful when a supported Raspberry Pi-class Linux system can consume a verified PostcardScene release through the documented native installation path, boot into a controlled safe graphics/display state, start PostcardScene unattended, maintain a bounded local/NAS media catalog, play correctly presented images and controlled video/audio, display isolated supported URLs, compose basic scenes, obey timezone-correct schedules, sleep/wake the physical display reliably, degrade safely through source/media/renderer/display failures, expose a documented secure administration boundary, create and verify a complete application-state backup, restore it in place and onto a clean replacement host, and provide sufficient operator documentation to install, diagnose, update, remove/reinstall, back up, recover, and secure the appliance without reading implementation code.

Before closing V0, the exact candidate must also pass its release-readiness, security, backup/restore, physical-hardware, end-user journey, documentation/license/notice, and no-known-blocker closure gates tracked by the V0 issue.

Do not postpone reliability, security, recovery, or operability work merely to add additional content providers.

---

## Rich scenes / V1

Build a presentation from local or Immich media and current information.
Preview it before it reaches the frame. If a service goes offline, keep
useful content visible and show the administrator what needs attention.

The [V1 tracker](https://github.com/stef-k/PostcardScene/issues/309) owns
progress and dependencies. The eight core units, [isolated web regions](https://github.com/stef-k/PostcardScene/issues/318), [configurable utility screensaver](https://github.com/stef-k/PostcardScene/issues/329) and [three-state operating schedule](https://github.com/stef-k/PostcardScene/issues/331) share [one milestone](https://github.com/stef-k/PostcardScene/milestone/2).
Their numbers describe the preferred implementation order within V1.

### Implementation order

| Unit | User outcome |
| --- | --- |
| [V1.1 · UI foundation](https://github.com/stef-k/PostcardScene/issues/299) | Find the right editor, start a draft, resolve overlapping picks and reach videos on small screens or by keyboard. Fix shared contrast, focus and navigation. Reduce routine CI duplication while retaining supported Python versions and full release coverage. |
| [V1.2 · Rich composition](https://github.com/stef-k/PostcardScene/issues/310) | Create, edit, preview and play trusted Widgets in [customizable responsive regions](architecture/rich-scenes.md). Arrange layers, opacity, photo or video backgrounds, text, photo strips and transitions. |
| [V1.3 · External data](https://github.com/stef-k/PostcardScene/issues/311) | [Test and manage secure connections](architecture/connections.md), control refresh and understand stale data and outages. |
| [V1.4 · Weather](https://github.com/stef-k/PostcardScene/issues/312) | Preview conditions, temperature and daily forecast for a chosen location and units. Reuse Weather on the utility screensaver. |
| [V1.5 · Immich](https://github.com/stef-k/PostcardScene/issues/313) | Browse albums, preview and select assets, then play photos, strips and videos in ordinary Scenes. |
| [V1.6 · Feeds and data](https://github.com/stef-k/PostcardScene/issues/314) | [Choose RSS/Atom headlines or labelled JSON fields](architecture/feeds-and-data.md) for trusted text panels and utility rows without writing code. |
| [V1.7 · Integrated editor](https://github.com/stef-k/PostcardScene/issues/209) | Build and revise complete mixed presentations in one workflow. Include individual videos and dynamic folder-name selections alongside existing photo and folder picks. |
| [V1.8 · Integrated design](https://github.com/stef-k/PostcardScene/issues/315) | Redesign and implement navigation, visual hierarchy, interactions and feedback across the full application, including existing administration and projected content. |

Composition and external data can progress independently after the UI
foundation. Each integration needs both and delivers its own working setup,
editing and preview. Follow the [shared workflow](ui-design.md#rich-scenes-workflow)
from the first unit onward.

### Design work across V1

Advance the research portion of [#315](https://github.com/stef-k/PostcardScene/issues/315)
to the merged V1.2 baseline. Use the [walkthrough](evidence/315-ui-journeys.md)
and [task layout](ui-design.md#task-layout) now. Keep #310 complete.
The approved #309 sequence puts #321 before #311 and #322 immediately after it.

- Before provider screens proliferate, align the shared form layout,
  scoped actions and invalid-field focus. Apply these patterns from
  #311 onward. Keep the existing connection and credential boundaries.
- Before Weather or other text Widgets, correct glyph clipping in shared
  paint and expose truncation at review. Fit the [whole frame](ui-design.md#whole-frame-preview)
  before adding provider inspectors. Deliver these as focused corrections
  using existing geometry and draft semantics. Backend work remains independent.
- #312–#314 own each provider's usable setup and preview. #209 integrates
  the workspace, layer controls, return from Source selection, richer
  media picks and mixed preview versus playback. Reuse the early fixes.
- #315 still implements and accepts the final navigation, legacy settings
  alignment, administration, recovery paths and projected refinements after
  #209. Compare first show, editing and Source repair against the baseline
  on desktop, phone and local setup. Research alone cannot close #315.

### Weather

See the [approved V1.4 contract](architecture/weather.md) for worldwide provider choice, ordered fallback, limits, setup and acceptance.

The saver uses the same authorized cached Weather and presentation as the
Widget. Omit missing or unusably stale data without affecting its offline
clock and date. Calendar remains unassigned.

### Configurable utility screensaver

[#329](https://github.com/stef-k/PostcardScene/issues/329) is a separate V1
work unit after Weather (#312), before or alongside feeds and mapped data (#314).
From Display settings, add, remove and reorder eligible information components,
choose configured Sources, adjust supported presentation options and preview
before saving. Use automatic bounded layout and movement rather than a second
Scene editor.

Keep the system-owned utility presentation, offline clock/date fallback,
static-content protection and scheduled Sleep behavior. Reuse authorized
Widgets and shared cached data without additional polling per consumer.
Start with Weather and coordinate eligible headline and mapped-data components
with #314. Preserve existing saver configuration on upgrade; omit unavailable
or expired optional data gracefully. New provider types and Calendar do not
become requirements of this unit. Define and approve the detailed design
[contract](architecture/utility-screensaver.md) before implementation.

### Three-state operating schedule

[#331](https://github.com/stef-k/PostcardScene/issues/331) extends the existing
weekly schedule and temporary overrides to select Presentation, Screensaver
or Sleep. Presentation plays normally; Screensaver keeps the panel on with the
silent moving utility display configured through #329; Sleep retains existing
panel-off intent and silent suppression. Coordinate with #329 and complete
before integrated V1 acceptance.

Reuse the existing scheduler, timezone evaluation, runtime coordinator,
utility renderer and sole panel-power authority. Preserve the effective
behavior of existing schedules and overrides on upgrade. The [revised proposal](architecture/operating-modes.md) defers Sleep during
local use and applies current policy on Return or inactivity. Preserve Pause,
recovery, readiness and audio safety.
Do not cycle panel power merely to switch between Presentation and Screensaver.

### Convention-based media selection

V1 must support dynamic directory-name selections for both filesystem
(local and mounted) and direct Immich Sources, coordinated across
[#313](https://github.com/stef-k/PostcardScene/issues/313) and
[#209](https://github.com/stef-k/PostcardScene/issues/209). Users choose an
authorized scope and one or more literal, case-sensitive directory names
(OR); matching directories below that scope contribute eligible descendant
media. Filenames and the selected scope itself are not name matches.
Keep ordinary individual, folder and Immich album selections available.
Provide bounded representative previews and include new matches after an
authoritative refresh without widening scope on failure.

Reuse the same selection semantics across providers, with provider-specific
discovery and access checks. Immich remains a standalone read-only direct
integration using its own API and authorized asset identities; no Media
Gateway dependency, filesystem mount requirement or duplicate filesystem
catalog. Provider path metadata is not local filesystem authority.
No general-purpose query language or plugin framework.

#313 delivers direct Immich including directory conventions. #209 delivers
filesystem conventions and integrated cross-provider editing. #309 verifies
both before final V1 acceptance. The [approved design](architecture/immich.md)
covers discovery, bounded refresh, playback and access changes.

### V1 completion criteria

Upgrade from V0 without losing existing shows or drafts. Create, preview,
save and activate mixed Scenes such as photo + Weather, news + Weather and
photo strip + main content. Deliver independently movable and resizable isolated web/map regions alongside
trusted Widgets in split and layered Scenes under [#318](https://github.com/stef-k/PostcardScene/issues/318).
Until its separate compositor review passes and the capability ships,
#310 keeps fullscreen web separate and rejects mixed web, preserving [web isolation](architecture/rendering.md#web-content-isolation).
Verify dynamic convention-based selection for both filesystem and Immich Sources,
including preview, authoritative refresh and scope preservation (#313, #209).
Verify all three scheduled operating states and backward-compatible schedule
migration under #331, including the configurable utility saver under #329.
Keep local content, scheduling, silent Sleep and recovery working when remote
data is slow, missing or stale. Complete the application-wide design changes
and verify the resulting journeys on the appliance and remotely.

---

## Contextual travel / V2

Goal: exploit the relationship between PostcardScene, Wayfarer, location-aware media, and live travel to create the project's most distinctive experience.

### Native Wayfarer integration

In addition to generic URL display, add structured Wayfarer access for data such as:

- live/current location
- shared timeline state
- current trip
- route/timeline information
- relevant place information

Coordinate with Wayfarer design as needed to define a clean native API and/or dedicated display-oriented timeline/map view.

### Shared location context

Allow live/current location to become reusable context for independent widgets/providers.

Example:

```text
Wayfarer live location
        |
        +--> map/live marker
        +--> local weather
        +--> local time/place context
        +--> nearby Immich photographs
```

The components should remain separately reusable rather than becoming one hard-coded "Wayfarer scene" implementation.

### Location-aware Immich selection

- query/select assets near the current or selected location
- configurable geographic radius
- recent-upload filtering
- historical-nearby-photo options
- photo strip or scene recommendations based on location

### Live postcard scenes

Support polished compositions such as:

```text
Wayfarer live map
+ current place
+ local weather
+ current local time
+ recent/nearby Immich photos
```

This is the clearest expression of the PostcardScene name: a dynamic postcard combining a place, imagery, and live context.

### Conditional scenes

Allow scenes to become eligible based on meaningful conditions, for example:

- live Wayfarer location is available
- recent nearby Immich uploads exist
- source data is sufficiently fresh
- a configured weather condition is present
- a trip/live-sharing state is active

Conditions should complement time-based sequences rather than replace them.

### Richer presentation

Potential V2 improvements include:

- additional layout templates
- more sophisticated but restrained animations
- crossfades/slides/zoom effects
- optional Ken Burns-style image movement
- richer map/context overlays
- improved scene transition choreography

Visual richness must not compromise reliability, privacy, security, or the
static-exposure precaution. If contextual Weather or an approved Calendar
capability is suitable for the saver, reuse the owning Widget/provider boundary
and its location/privacy rules. Unavailable optional information never obscures
the offline clock/date.

### V2 completion criteria

V2 is successful when travel activity can drive the display context automatically: Wayfarer identifies where the live journey is, weather and place information follow that location, Immich supplies relevant imagery, and PostcardScene composes the result into a coherent live ambient scene.

---

## Beyond V2

Possible future capabilities should be driven by actual use rather than committed prematurely. Candidates may include:

- additional media/photo services
- additional weather/news/data providers
- Home Assistant or home-dashboard integrations
- multiple physical displays
- reusable/shared scene packs
- more formal provider/plugin registration
- richer rule/condition systems
- Debian package/APT distribution if native release installation demonstrates a real need for it
- configuration-only export/import if full backup/restore proves insufficient for portability
- optional mobile-native remote control only if the responsive web UI is not enough

These are not foundation requirements unless explicitly promoted into an earlier milestone.

## Roadmap rule

When choosing between adding another provider and making the existing display runtime more reliable, secure, recoverable, installable, or operable, prefer the latter until the Foundation completion criteria are satisfied.

The project should grow outward from a stable display appliance, not inward from a large collection of integrations.
