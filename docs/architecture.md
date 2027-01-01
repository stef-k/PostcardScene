# Architecture

This document captures the architectural direction for PostcardScene. It preserves decisions that should constrain implementation while leaving genuinely unresolved choices open until the issue that owns them has enough evidence to decide.

## Product shape

PostcardScene is a self-hosted ambient media and information display appliance, not merely a slideshow and not primarily a web application.

Photography is the primary use case and travel is an important part of the project's identity, but the runtime is intentionally broader. It should be able to combine:

- images
- portrait image pairs
- video and optional audio
- web pages
- live maps
- weather
- news/RSS
- location/context data
- generic remote data
- future information widgets

The initial target is a Raspberry Pi-class ARM64 Linux host connected to a modern
television or monitor. Native 1080p and native 4K HDMI are intended display
capabilities. V0 requires native 1080p HDMI qualification on representative
hardware (#31/#66). Physical 4K qualification is deferred to #194 and is not a
V0 release gate. Display qualification is independent of video source resolution.
Reliable composable 1080p video is required. Native 4K source video is optional
and may be claimed only after separate physical playback qualification (#76).

The implementation should remain portable enough to run on other supported Linux systems instead of hard-coding application logic to Raspberry Pi hardware.

## Design principles

### The display experience is primary

The web application exists to configure, observe, and control the display appliance. The long-running runtime/player is the product execution environment.

### Rendering is viewport-driven

1080p and 4K are reference display sizes, not scene coordinate systems. PostcardScene-owned Scene and Widget presentation must derive geometry from the active logical viewport and the region assigned to the content. Do not create separate 1080p/4K layouts or encode scene geometry in fixed output-resolution coordinates.

Media fitting/cropping, portrait pairing, overlays, and later rich composition must remain structurally usable when the selected safe display mode or aspect ratio changes. Deliberately fixed logical-pixel interaction affordances may exist where their size is part of the control contract; they must not become a substitute for responsive scene geometry. Hardware support claims remain scoped separately to the modes and display paths that have actually been validated.

### Keep the server architecture proportionate

Complexity should live in content selection, composition, rendering, media indexing, scheduling, context, hardware integration, recovery, and reliability rather than in unnecessary web-framework or distributed-system machinery.

### Graceful degradation

A disconnected NAS, malformed media item, crashed browser, unavailable display, failed power-control backend, or future external-provider outage must not unnecessarily take down the entire appliance.

### Long-running work does not belong in web requests

Source reconciliation, scheduling, renderer supervision, and later cached-provider refresh are long-running application work. They belong to the runtime/player process or a narrowly factored component it owns, not to Flask request handlers.

V0 does not require Redis, Celery, RabbitMQ, a distributed queue, or an additional always-on worker service.

### Configuration through the product

Important normal operating behavior should be tunable from the authenticated PostcardScene web interface rather than requiring users to edit service files or scripts.

Host-level installation, recovery, device permissions, and other privileged operations remain bounded administrative responsibilities rather than ordinary web actions.

### Security is an appliance boundary

PostcardScene deliberately combines remote administration, filesystem access, arbitrary administrator-selected web content, subprocesses, and display hardware. These are separate trust boundaries and must not be collapsed merely because they run on one host.

### Recovery is part of correctness

A feature is not operationally complete if its durable state cannot be classified, backed up when necessary, and restored or regenerated predictably.

### Do not overbuild the first release

The architecture must allow rich contextual scenes later, but V0 should first prove a reliable, secure, installable, diagnosable, and recoverable media appliance.

## Technology direction

Initial application direction:

```text
Python
Flask
Waitress 3.x             # sole production WSGI server
SQLAlchemy
SQLite
Alembic (direct integration with a thin Flask CLI adapter)
Flask-Login
Flask-WTF
Pillow
requests                 # when HTTP/provider work becomes active
feedparser               # when RSS/Atom work becomes active
```

Runtime/system components:

```text
Chromium
systemd
SMB / NFS mounts
Linux graphics stack selected by #31
HDMI-CEC tools
DDC/CI tools
Linux DRM/KMS display control
```

### Why Flask

PostcardScene needs a proper web settings/control surface, authentication, forms, persistence, and APIs, but the web layer is not the main application runtime.

Flask plus a small set of mature libraries provides the required control-plane capabilities without making the rest of the application conform to a larger full-stack framework.

The project should not become a collection of thin Flask extensions. Ordinary Python should be used where framework integration is unnecessary.

### Why SQLite initially

Users, settings, schedules, source definitions, scene definitions, media catalog records, and other application state do not initially require a separate database server.

SQLite keeps installation and recovery simple. Original media remains in filesystems or external services rather than in the database.

## High-level architecture

```text
                              PostcardScene
                                   |
              +--------------------+--------------------+
              |                                         |
        CONTROL PLANE                         LONG-RUNNING RUNTIME
              |                                         |
            Flask                               Runtime/player service
              |                                         |
      Auth / Settings / UI                    Scene / sequence engine
      Status / Control API                    Operating scheduler
      Configuration                            Background jobs
              |                               Renderer supervision
              |                                         |
              +-------------+---------------------------+
                            |
                     SQLite / state
                            |
              +-------------+---------------------------+
              |                                         |
      Source definitions                         Media catalog
                                                        |
                                           filesystem MediaItems
                                                        |
                              +------------+------------------+
                              |                               |
                       Chromium controller             Display power
                 trusted SceneCanvas / isolated web      CEC/DDC/DRM
                              |
                                           |
                                  Linux graphics session
                                           |
                                      HDMI display
```

The web/control and runtime/player processes must be independently restartable.
#122 freezes `postcardscene-runtime.service`, weak graphics startup ordering,
shared installed `/etc/postcardscene/config.py` consumption, and journald lifecycle
logging; see the [installed service contract](reference/runtime.md#installed-runtime-service-122).
#125 packages the independent [web unit](reference/runtime.md#installed-web-service-125)
with the #131 entry point and identity, bounded supervision and restricted filesystem/
device authority. #26 retains installation and provisioning ownership. #124 connects one shared
output monitor with [serialized signal-power coordination](architecture/graphics-and-panel.md#shared-display-mutation-124);
physical graphics validation is recorded in #66. For [compatibility wake](architecture/graphics-and-panel.md#compatibility-mode-218),
the panel coordinator reserves durable responsibility before every combined
Signal observation or command. Under the SQLite writer, the intent lock
orders discharge against Sleep before the database update. Restart follows
the committed flag. Only the live owner can establish a fresh wake edge and readiness. Managed Ubuntu playback is
opt-in and uses signed Google Chrome Stable ARM64. RuntimeHost keeps each
context's [native disk cache](architecture/graphics-and-panel.md#managed-chrome-caches-126)
separate from its profile. Under low-space pressure it can reclaim HTTP and
code cache files for inactive managed browsers without stopping playback.

A Chromium, cataloging, source, or media failure must be recoverable without losing access to the web administration interface. Restarting the control plane should not unnecessarily destroy the active display session.

#189 selects one durable [SceneCanvas](architecture/rendering.md#scenecanvas-189)
for V0 single-Widget playback and later layered Scenes. Photos and local video
are ordinary HTML layers. Trusted playback uses a [separate incognito
profile](architecture/graphics-and-panel.md#managed-chrome-caches-126) inside
its existing user-data directory to avoid accumulating loopback site history.
Configured third-party web pages retain their isolated
profile and top-level surface. Neither mpv nor labwc is a second Scene engine.
The [C1 presenter](architecture/runtime-and-scheduling.md#image-and-web-presenter-93-c1)
connects the trusted image adapter and isolated web browser to the playback
worker. [C2](architecture/runtime-and-scheduling.md#pinned-video-presenter-93-c2)
adds pinned video on the trusted Canvas. [C3](architecture/runtime-and-scheduling.md#managed-playback-delivery-93-c3)
wires both contexts and local controls into the managed runtime.
V0 executes only `single` Scenes through this worker. A portrait pair is one
Widget, not two Scene regions. Legacy split layouts remain non-executable. Rich
multi-Widget composition belongs to V1.
See the [mixed-Sequence qualification](evidence/94-pi-mixed-sequence.md).
The [utility screensaver (#115)](architecture/runtime-and-scheduling.md#static-content-protection-and-utility-screensaver-115)
is a system-owned presentation in the same trusted SceneCanvas, not another
Scene, renderer or panel intent. #115 Unit A makes scheduled operation the sole
source of unattended panel intent. [#331](architecture/operating-modes.md) coordinates local use and wake through the same owner. [#218](architecture/graphics-and-panel.md#compatibility-mode-218)
adds explicit signal sleep with directed CEC wake inside that same owner.
Automatic selection stays unchanged. Physical qualification remains #116. Static
protection reduces exposure but cannot guarantee panel safety.
The [local input contract](architecture/runtime-and-scheduling.md#local-action-admission)
separates chrome reveal from deliberate saver activation. The
[presentation contract](architecture/rendering.md#guarded-static-re-presentation-115)
gates trusted same-key paint before expiry and skips same-URL web repeats.
After a confirmed browser exit, #127 allows running playback to restore the
unexpired held page as a last resort. Both this recovery and different URLs
can paint provisionally before playback commits them.

The general control-plane/runtime IPC mechanism remains intentionally open. #113
adds only the narrow local [panel status socket](architecture/control-plane-and-security.md#local-panel-control-113).
#240 adds a separate [playback observation socket](architecture/control-plane-and-security.md#playback-observations-240)
for authenticated Overview. It projects [worker evidence](architecture/runtime-and-scheduling.md#playback-execution-worker-89)
including [Immich photo quality](architecture/immich.md#photo-quality)
without extending panel v3 or granting playback commands.
For guided setup #235 adds a separate [read-only photo socket](architecture/control-plane-and-security.md#remote-photo-setup-235).
The [grouped photo service](architecture/composition-and-catalog.md#grouped-photo-presentations-244)
uses ordinary Sequence occurrences and existing Source authority. The setup
socket supports approved local and already-mounted SMB/NFS folders (#245).

For #247, the [setup player](architecture/control-plane-and-security.md#individual-video-preview-247)
uses authenticated HTTP byte ranges through Waitress and Caddy. Runtime
owns storage reads. Remote preview leaves the active show running. The approved #239 design
adds one transient [local setup mode](architecture/runtime-and-scheduling.md#local-setup-hold-239),
one ephemeral [administration context](architecture/graphics-and-panel.md#local-administration-context-239)
and one independently revocable [visit binding](architecture/control-plane-and-security.md#local-visit-authority-239).
It reuses the [same administration workflow](ui-design.md#setup-on-the-appliance-239),
player and transactions. No migration, persistent session registry, desktop,
additional service or general IPC or interception framework is needed.
[Issue #239](https://github.com/stef-k/PostcardScene/issues/239) owns staged
delivery and software acceptance. The production web server mounts the local
namespace only for a resolved origin. Runtime offers setup through the
[managed display controls](reference/runtime.md#setup-on-the-appliance)
when the session, media and schedule owners are available. Unit E retains
integrated acceptance and #241 owns physical candidate journeys.

The [unified picker](ui-design.md#prepare-photos-246-design) uses #251
services to keep
[durable unfinished configuration](architecture/control-plane-and-security.md#guided-draft-lifetime-246)
in shared SQLite. [Instance identities and restore rules](architecture/installation-recovery-and-operations.md#guided-identities-and-restore-246)
preserve bindings across recovery while retiring old editing authority.
Only explicit inactive save converts it into playable
configuration, including [new approved scopes](architecture/composition-and-catalog.md#picker-scope-and-overlap-246)
in the same transaction. Activation remains separate.
After a crash #127 permits reclaiming a verified abandoned endpoint before
panel startup.

## Architecture map

This entry point and the linked subsystem documents collectively form the
architecture authority. Read this overview first, then the relevant contracts
for the issue. Cross-cutting changes require every affected subsystem document;
no subsystem document is standalone authority detached from this overview.

| Subsystem contract | Detailed responsibilities |
| --- | --- |
| [Composition and catalog](architecture/composition-and-catalog.md) | Composition persistence, filesystem authority, catalog reconciliation and later provider context/cache boundaries. |
| [Connections](architecture/connections.md) | V1.3 outbound access, provider keys, recovery, runtime refresh and acceptance. |
| [Direct Immich and media selection](architecture/immich.md) | Approved V1.5 connection, V1 directory rules, delivery and qualification. |
| [Headlines and mapped values](architecture/feeds-and-data.md) | V1.6 feed and JSON setup, outbound limits, display and repair. |
| [Weather](architecture/weather.md) | V1.4 provider choice, fallback, Widget, shared saver data and acceptance. |
| [Configurable utility screensaver](architecture/utility-screensaver.md) | Approved #329 ordered components, preview, fallback and migration. |
| [Rich Scenes](architecture/rich-scenes.md) | V1.2 placement, migration, playback, isolation and acceptance changes to the V0 contracts. |
| [Rendering](architecture/rendering.md) | Image delivery/presentation, video/audio, scene rendering, untrusted web content and live-update transport. |
| [Three-state operating schedule](architecture/operating-modes.md) | Approved #331 revision for activity, Sleep deferral and local wake. |
| [Runtime and scheduling](architecture/runtime-and-scheduling.md) | Runtime lifecycle, display-step planning, playback execution and operating schedules. |
| [Graphics and panel](architecture/graphics-and-panel.md) | Wayland/labwc, output policy, Chromium/shared surfaces, overlay/input and physical panel power. |
| [Control plane and security](architecture/control-plane-and-security.md) | Flask management surfaces, authentication, network exposure, secrets and privilege boundaries. |
| [Installation, recovery and operations](architecture/installation-recovery-and-operations.md) | Package bootstrap, shared persistence/migrations, reliability, release/install/update, backup/restore and release evidence. |

The core model remains `Source -> Widget -> Scene -> Sequence`, with the
filesystem MediaItem catalog beneath Source. Detailed contracts belong in the
subsystem documents rather than being repeated here.

User/operator/product documents retain separate roles: [Composition](composition.md),
[Sources](sources.md), [Display hardware](display-hardware.md),
[Operations](operations.md), [UI design](ui-design.md) and [Roadmap](roadmap.md).
They are not replaced by the subsystem architecture contracts.

#139 freezes the [managed-host read-only preflight](architecture/installation-recovery-and-operations.md#managed-host-preflight-139):
ARM64 Ubuntu Server 24.04/26.04 LTS and Raspberry Pi OS/Debian 13 Trixie,
with closed distro package/seat authority. #140 implements the
[initial installer](architecture/installation-recovery-and-operations.md#managed-initial-installation-140)
with explicit bootstrap, versioned activation and real two-UID Linux software
evidence. #143 retains final published-bundle manifest/member authentication.
[Managed removal and recovery](architecture/installation-recovery-and-operations.md#managed-removal-and-reinstall-142)
distinguishes interrupted administrator creation, ordinary data-preserving
removal and confirmed application-data deletion with stable service identities.

#161 freezes the [concrete update recovery gate](architecture/installation-recovery-and-operations.md#concrete-update-recovery-evidence-161):
`verify(selected_archive) -> immutable VerifiedBackup`, carried with the selected
path in memory and required to compare equal on later verification. Persisted
backup status is advisory. #175 adds internal [pre-mutation update primitives](architecture/installation-recovery-and-operations.md#forward-update-preparation-175);
#176 adds the internal [recovery-locked commit](architecture/installation-recovery-and-operations.md#recovery-locked-forward-commit-176).
#177 completes [public finish-forward update](architecture/installation-recovery-and-operations.md#committed-finish-forward-update-177);
#178 supplies [installed update evidence and the #144 audit](architecture/installation-recovery-and-operations.md#managed-update-evidence-and-144-audit-178),
using an unpublished synthetic predecessor without physical support claims.

## Rich Scenes direction

[V1](roadmap.md#rich-scenes--v1) extends Scene placements and the existing
playback worker together. The Scene remains the unit of transport, timing
and retirement. A layer refresh cannot restart unrelated media or renew
static exposure. [V1.2](architecture/rich-scenes.md) owns trusted composition and audio arbitration.
[Separate V1 work](https://github.com/stef-k/PostcardScene/issues/318) owns isolated web regions. Existing saved splits need an explicit
path into playback so an upgrade cannot unexpectedly show skipped content.

[Built-in connections](architecture/composition-and-catalog.md#data-collection-and-caching)
are read-only upstream. [Connections](architecture/connections.md#runtime-ownership)
owns one sequential background attempt across Project issues, Weather,
feeds and mapped JSON, including manual reads. This trades slower cold
starts and outage recovery for a single place to settle quota and results.
Playback reads immutable RAM observations. [Display admission](architecture/connections.md#display-admission)
orders each immediate send and bounds local permission to two seconds.
[Immich](architecture/immich.md#refresh-and-fair-playback) shares capacity
while retaining independent media deadlines. Keep separate installation
key authority and credential re-entry on restore.
Configured web navigation grants no server-side fetch authority.

## Open architectural decisions

The following are intentionally unresolved until the owning issue has enough evidence:

1. **General control-plane/runtime IPC** — Unix socket, localhost HTTP, another narrow local protocol, or a combination. #52 freezes only catalog refresh requests as coalescing SQLite tokens; general live status/playback transport remains open. #113 freezes only the panel-specific AF_UNIX status seam.
5. **Wayfarer native integration** — API endpoints/authentication and whether Wayfarer provides a dedicated display-oriented page.
6. **Provider/plugin registration** — whether a formal plugin mechanism ever becomes worthwhile.
7. **Frontend enhancement** — whether HTMX or another small enhancement is justified after the basic Flask/Jinja UI exists.
9. **Graphics output and renderer integration** — #189 selects Chromium SceneCanvas. The [graphics qualification boundary](architecture/graphics-and-panel.md#qualification-boundaries) separates #66 Phase A's implementation prerequisite from the physical 1080p Phase B baseline for #31. #194 tracks non-blocking 4K qualification. [#76](evidence/76-pi-video.md) establishes the separate production 1080p video and HDMI audio boundary after #93.
10. **Kiosk authenticated-session persistence** — whether V0 persists third-party web-session cookies and how that state is isolated/recovered.
11. **Release artifact format** — frozen by #138: one pure-Python wheel plus hash-locked runtime requirements, inside a future GitHub Release native archive. See the [release-input contract](architecture/installation-recovery-and-operations.md#deterministic-release-inputs-138); #140/#143 retain installer/manifest/publication ownership.
12. **Production web serving/network boundary** — frozen by #131: Waitress, loopback direct HTTP or one same-host HTTPS proxy, mandatory trusted Hosts and separate web UID/private signing authority. See the [control-plane contract](architecture/control-plane-and-security.md#production-serving-131); #125 owns supervision and #26 provisioning.
13. **Renderer live-update transport** — ordinary HTTP polling is preferred where adequate; SSE, WebSockets, or another server-push mechanism is selected only if a concrete V1/V2 requirement proves it useful.

These are deliberate implementation decisions, not reasons to invent answers early. When one is resolved, update this entry point and the affected subsystem contract in the same change that relies on the decision.
