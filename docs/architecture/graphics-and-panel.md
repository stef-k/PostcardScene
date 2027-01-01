# Graphics and panel

Wayland/labwc, output policy, Chromium/shared surfaces, overlay/input and physical panel power.

Read the [architecture entry point and map](../architecture.md) first. Together,
the overview and linked subsystem documents form the architecture authority.

Content and web isolation semantics are in [Rendering](rendering.md); execution and operating intent are in [Runtime and scheduling](runtime-and-scheduling.md).

## Linux graphics session

The live #31/#62 contract selects native Wayland with labwc for Raspberry Pi
4/5-class ARM64. Ubuntu Server LTS ARM64 on Raspberry Pi (24.04 and 26.04 where
packages are available) is the initial V0 qualification path. Raspberry Pi OS
64-bit is a provisioning target, not a release support claim without its own
physical evidence.
One graphics implementation serves both; X11, alternate compositors and full
desktop/display-manager dependencies are outside V0. Windows is outside V0,
while platform-neutral application layers retain their existing boundaries.

#62 packages an isolated appliance labwc configuration and systemd/PAM templates
beneath `postcardscene.graphics`. One dedicated non-root graphical/runtime user
owns the service. The default unattended local-VT session uses pam_systemd/logind
and libseat; seatd is an explicit provisioning alternative. Distro differences
are limited to package/user/seat/device provisioning owned by #26. No managed
installer, application service or renderer is introduced here.

The managed exec-only launcher uses the dedicated UID's PAM runtime directory,
`/run/user/<uid>`, for `wayland-0`. It uses packaged configuration rather than the
administrator's desktop profile, rejects a competing listener or invalid socket
metadata, and passes an allowlisted environment. Inert bindings prevent
older labwc from loading desktop defaults. Empty composition clears to black
without a wallpaper utility; native Wayland clients receive no X display.

`WaylandSession` validates runtime-directory ownership/mode and returns explicit
child graphics variables. Managed clients also require the kernel peer PID to
match the exec-only launcher's record in the service-owned control directory.
The bounded core Wayland sync probe reports compositor availability separately
from process activation and physical display state. Public diagnostics contain
only fixed safe vocabulary. Systemd owns restart and bounded TERM/KILL cleanup;
RuntimeHost remains application lifecycle authority. Renderers must be runtime
children, never labwc autostart jobs. No generic supervisor is added.

### Production browser session (#189/#66)

On Ubuntu the sole production browser is official Google Chrome Stable ARM64
from Google's signed APT repository. The native launcher is
`/opt/google/chrome/google-chrome`. C3c owns package and update authority. No
second browser is selected for Ubuntu or for an unqualified distro. The
[decision and probe record](../evidence/93-browser-decision.md) distinguishes
the former Snap prerequisite from the new installed Chrome gate.

Reuse #66's unattended PAM/logind graphics service and validated labwc socket
in `/run/user/<uid>`. The private control channel stays separate in
`/run/postcardscene-wayland`. Seat selection remains independent from PAM
runtime-directory lifetime. No hand-created session directories, socket
forwarding, personal profiles, system-wide confinement changes or desktop login.

`ChromiumController.managed(context)` pins the package and one fresh private
profile root under `/home/postcardscene/chrome` for the non-root runtime UID.
It never uses old Snap profile data. Invalid package, profile or Wayland
authority does not select another browser, profile or session. Preserve the
ordinary package sandbox and existing #64 bounded CDP startup retry. Installed
Chrome qualification still requires the packaged service on the native HDMI
target.

### Qualification boundaries

The #66 implementation prerequisite is the installed browser/Wayland correction
plus real Ubuntu/Pi 1080p validation of the corrected service, trusted frame
retention, isolated contexts and recovery. Once that evidence is recorded, #58
and then #93 may proceed while #66 and #31 remain open. #76 can qualify video on
the installed Ubuntu 1080p path after #93. Headless/CI and the earlier probe
cannot satisfy the installed 1080p prerequisite.
See the [installed Phase A evidence](../evidence/66-pi-phase-a.md) for the
qualified reference and its limits.

[Operations](../reference/display.md#linux-graphical-session-62) owns the service/PAM/seat
provisioning contract, readiness semantics and evidence limits. #63 implements
connector/EDID/mode/hotplug policy below; #64 owns Chromium isolation/control, #65 shared
surfaces/overlay/input capability, and #66 representative physical validation.
[#66 Phase B](../evidence/66-pi-phase-b.md) records the V0 native 1080p HDMI
baseline for the tested Ubuntu/Pi 5 reference, including viewport and hotplug.
Local input must exercise the installed compositor and production controls.
Compositor-level virtual input on that reference is sufficient. Physical
keyboard, mouse and touchscreen compatibility is optional and not tested.
Native 4K HDMI remains selectable. Physical qualification is deferred to #194
and does not block V0. Advertise only qualified platform/display configurations.
No second OS installation is an implementation prerequisite. #76 alone
qualifies video formats.

### One-display output policy (#63)

`postcardscene.graphics.output.reconcile_display(session, connector_override=...)`
consumes the existing `WaylandSession` readiness and explicit client environment.
Both primary distro paths use the same Linux DRM/wlr-randr code. Only connected
`card*-HDMI-A-*` sysfs connectors are eligible. Zero is normal `no_display`; one
is selected; multiple are `ambiguous` unless a trusted host override names one
exact `HDMI-A-N`. Invalid/disconnected overrides and duplicate card identities
fail closed. The selected name must match a current Wayland output.

Bounded DRM status/EDID reads supply physical presence and manufacturer/product
codes only. `/usr/bin/wlr-randr --json` supplies advertised modes and current
output state. Description, model text, serials and raw EDID are discarded.
JSON/schema/tool failures become fixed degraded reasons, with no X11 fallback.
The command schema and millihertz selector follow
[upstream wlr-randr](https://gitlab.freedesktop.org/emersion/wlr-randr/-/blob/master/main.c).

Policy selects advertised 3840x2160 at 59.8–60.2 Hz, then 1920x1080 in that
class, then preferred/current modes at <=60.2 Hz; otherwise `no_safe_mode`.
Candidates sort by distance to 60, preferred, current, descending width/height,
then refresh. Numeric selectors use millihertz; indistinguishable timings fail
closed unless a unique preferred mode can be controlled with `--preferred`.
Scale is exactly 1, position 0,0, transform normal. No custom timing, high-refresh,
HDR or VRR selection is introduced. Unselected outputs are not reconfigured.

Reconciliation applies at most once, only if needed, using shell-free argv and
a two-second command deadline with capped 256 KiB stdout and discarded stderr.
Fresh JSON must verify the mode identity, enabled state and layout. A command
exit code alone cannot establish readiness. Immutable `DisplayStatus` snapshots
expose selected connector, EDID codes, current/desired mode, scale and fixed
state/reason; no raw environment, tool output or display serial is public.

`monitor_display(session, stop_event, connector_override=...)` is a blocking
snapshot iterator with an interruptible one-second wait after each reconcile.
#124 supplies one RuntimeHost consumer and its existing shutdown Event. Tool waits observe cancellation
at most every 50 ms, with a 250 ms kill/reap allowance. Repeated polls recover
from no-display/connect/disconnect/reconnect and failures without busy retry.
No-display skips the unnecessary Wayland output command and leaves labwc alive.
These are software contracts. #66 owns V0 physical 1080p HDMI/hotplug evidence,
#194 owns deferred physical 4K and #10 owns panel standby/wake. #124 serializes and suspends output reconciliation
under intentional signal ownership as described below.

### Local administration context (#239)

Reserve a labwc shortcut solely to reveal trusted controls. Even a delayed
emitter can at most reveal them. Provide pointer access too. Require a separate
fresh key press or click on the visible action after release of initiating
input. Bind it at the acknowledged input mapping to a runtime-issued action,
mode and generation. Check at admission and execution, consume once and drop
repeats, held contacts, queued stale events and callbacks across remap, focus
loss, suppression or visit change. Never reconstruct scope at receipt.
Return uses a runtime surface above fullscreen independent of DOM, login,
Flask and Chrome responsiveness. Restore ordinary Chrome typing, navigation,
editing and focus keys in setup outside trusted controls. Playback's inert
bindings and five-second hide timer must not obstruct confirmation.

The managed labwc 0.9.3 configuration reserves F12 on release. The existing private emitter sends only `reveal`.
The bottom edge reveals without taking keyboard focus. F12 gives the visible
GTK panel exclusive keyboard focus until Escape, focus loss, confirmation
or 60 seconds. A reveal at or after expiry requires a newly acknowledged
mapping even when the panel looks identical. Tab moves focus. Enter or Space
must start and finish on the same focused button. Overlapping activation keys
cancel confirmation until all are released and a fresh press begins.
Pointer confirmation uses a separate GTK click.
Ordinary item changes, including loading, preserve the setup offer and reveal
deadline within the same eligible playback scope. When video controls change,
acknowledge a fresh mapping and restore focus by action, falling back to Hide
if the action disappeared. On each focused mapping, including after helper
replacement, the GTK helper reads the compositor's already-pressed keys from
that surface's Wayland keyboard enter event on the same seat. It releases
the temporary proxy immediately. Only GTK handles gestures. No keyboard
confirmation is armed before that sample or while an activation key remains
down. Never transfer an armed action to the new mapping.
The warning stays visible without taking focus and offers Continue and Return.

The runtime supplies an immutable `ControlOffer` per uninterrupted mode,
visit and warning generation. Controls binds it and the playback scope to
the acknowledged panel, checks both again before delivering a single
confirmation and discards pending input on replacement. The receiver must
preserve both identities through any later runtime work. A missing setup
capability leaves ordinary playback controls available.

Reuse the supervised controller with a dedicated administration context.
Allocate a fresh runtime-private profile and cache per visit in transient
storage outside both managed profile trees and backup/restore. Disable reuse,
session restoration and downloads. Reap only verified owned remnants after
process retirement, including on startup. Never adopt an orphan or expose
browser control to web pages or the web service.

Establish containment before exposing any page or credential. Permit only
the pinned local application and required same-origin resources in the owned
target. Check every navigation and redirect before it can escape, including
frames, history, new targets, popup and shortcut paths. Block external handlers,
browser UI, developer tools, file, data, script, blob and internal navigation,
including paths that make no network request. Preserve legitimate forms and
inline media. Kiosk flags, request filtering alone and checking a final URL
after paint cannot guarantee this. Keep enforcement specific to this context.
On loss of control or uncertain target state, cover the display, silence and
retire through the [runtime hold](runtime-and-scheduling.md#local-setup-hold-239).

The graphics launcher prepares the packaged configuration in its private
systemd directory before exec for labwc 0.9.3 with the installed emitter.
Other builds retain the ordinary playback configuration. The setup keyboard consumes
browser accelerators by selecting the current workspace and leaves ordinary
editing keys available. Launch requires a matching keyboard configuration
and the pinned compositor peer. Verify the recorded exec PID, its private
`-C` directory and the complete generated keyboard again before Chrome starts.
The launcher owns that configuration for the compositor lifetime.
Check the same peer and setup capabilities again before taking the hold.
When a seat arrives late, repeat private profile checks before offering setup.
The GTK layer covers startup until the supervised page is ready.

Each visit gets a fresh private home, profile, cache and scratch directory
under the session runtime directory, outside managed profiles and backup.
Incognito, startup preferences and download denial prevent session reuse,
restoration and downloads. An inherited debugging pipe carries the visit
cookie. There is no debug listener. On retirement kill and verify the group
before releasing the pipe and removing the pinned directory. On restart
require a private marked directory, a valid launch record and no live group
members. Never adopt an orphan or signal a recorded PID.

The only tab contains a fixed controller-supplied frame host. Its frame
policy and sandbox restrict the embedded application before paint, including
popups, external handlers and top navigation. A Chrome isolated world
guards navigation, link and form actions, context menus and drops. Only
the pinned `/local/` application and same-origin static resources may pass
request interception. Inspect document responses and redirects before
continuing them. Require the local response marker and normal TLS validation.
Pause additional page targets at creation and fail closed on unexpected
targets, frame trees, dialogs, certificate errors or loss of control.
A final URL check alone cannot provide containment. On failure request
cover and retire through the [runtime hold](runtime-and-scheduling.md#local-setup-hold-239).

### Supervised Chromium controller (#64)

`postcardscene.graphics.chromium.ChromiumController` is the single ordinary-Python
browser capability for trusted and untrusted content. Its serialized synchronous API is
`ensure_started`, `navigate`, `blank`, `restart` and `stop`, with bounded operations
and caller cancellation predicates. It consumes `WaylandSession.inspect()` and
`client_environment()` directly; browser/control readiness requires no physical
display. No runtime loop, output monitor or renderer adapter is started here.

`ChromiumLaunchSpec` supplies a trusted absolute package launcher and optional
package invocation words, private profile root and small non-secret environment
overlay. Managed launches use the account home and context-specific XDG config
and cache paths. Browser options are code-owned: native Wayland/Ozone, kiosk, suppressed
first-run/restore UI, disabled extensions/plugins, no sandbox weakening or broad
file access, and one fixed black data page. The controller does not inherit the
parent environment. Package selection is confined to the managed launch
specification.

`BrowserContext.TRUSTED_IMAGE` accepts only explicit-port `http://127.0.0.1/`
caller URLs with an absolute path and no userinfo/fragment. `UNTRUSTED_WEB` accepts
ordinary HTTP/HTTPS URLs without userinfo; #82 defines the application URL and
session policy in [Web-content isolation](rendering.md#web-content-isolation). Caller data/file/script/browser URLs are rejected.
Each root is private, non-root-owned, non-symlinked and context-marked; an existing
personal profile is never adopted. Nested roots and cross-context reuse are
rejected. A profile lock prevents simultaneous owners. The two contexts use
independent process groups, user-data directories and CDP connections. Trusted
state is replaceable, not backup authority; the untrusted-web root follows #82's
persistent-but-replaceable policy in [Web-content isolation](rendering.md#web-content-isolation).

V0 uses loopback CDP with OS-selected ephemeral port, discovered only from fresh,
bounded `DevToolsActivePort` metadata under the dedicated profile. Endpoint host
is constructed as `127.0.0.1`, with proxies disabled and no public control API.
The locked `websockets` synchronous client supplies framing, bounded messages and
queues. In playback contexts the controller limits commands to version/target discovery,
attachment, page lifecycle/navigation, denying downloads and the fixed trusted
Canvas commands. CDP writes acquire the library's protocol mutex in bounded
intervals, then send one prepared frame without blocking. A failed or short
write closes the transport. Retirement disconnects locally without waiting for
a WebSocket close handshake and verifies browser process-group exit separately.
Transport work and reply failure handling are deadline-bounded outside the
playback mailbox. No second write can
complete a partial frame or replay an ambiguous dispatch. See the
[trusted publication contract](rendering.md#trusted-scenecanvas-publication)
for one-shot authorization, which belongs to playback, not transport.
The controller selects one initial black page and fails closed on extra or
replaced page targets. No generic CDP, DOM automation or GPU diagnostic API is
exposed.

Navigation follows the [CDP Page contract](https://chromedevtools.github.io/devtools-protocol/tot/Page/):
command acceptance alone is insufficient. A matching main-frame/loader load event
(or same-document event) and fresh frame state must agree. Browser error pages,
downloads, dialogs, timeouts and cancellations cannot count as loaded content.
`navigate_frame` is trusted-only and verifies the exact frame URL after
DOMContentLoaded without waiting for image transfers. `check_frame` requires
a response from the same document, not just browser target metadata. #58 uses both with #57's
separate decode and progress assertion.
`blank` verifies the fixed black document. Failures retire the browser to expose
labwc's black background. Operations expose only `ChromiumError.reason` and a
separate `cleanup_failed` flag, never URLs/tokens, CDP endpoints, stderr or
profile data.

Launch uses `start_new_session=True`, never `preexec_fn`. Cleanup retains the
unreaped leader until group exit is verified, preventing reuse of that group ID.
TERM receives 250 ms, then group KILL has up to one second for exit confirmation
and leader reaping. A signal result alone is not proof of exit. Uncertain
retirement keeps ownership and prevents replacement. Profile CDP metadata is
validated and cleared before reuse, not used as process ownership evidence.

#### Managed native lifecycle (#93 C3a)

Ordinary scene switches retire the pinned native process group and remove only
the private per-launch `TMPDIR` created by the controller. RuntimeHost's
existing systemd `KillMode=control-group` handles whole-unit shutdown and
unexpected runtime death, including crash handlers outside the browser group.
`PrivateTmp=yes` gives the unit disposable temporary storage. There is no
browser scope, recovery hook or separate service.

The unit mounts the two preprovisioned `profile/BrowserMetrics` directories
read-only with `ReadOnlyPaths`. Managed launch requires that guard. This stops
per-launch metric archives without clearing profile data or changing browser
reporting policy. Missing paths do not prevent catalog-only operation. Ordinary
cache and site-storage policy is separate. C3a verifies alternating normal stops,
abrupt owner death, no leftover live browser or CDP, and retained scratch and
metrics. C3c verifies the installed package and setup on the reference Pi.

#### Managed Chrome caches (#126)

Trusted Canvas launches select the fixed `SceneCanvas` profile in incognito
mode. Each delivery uses an ephemeral loopback port. Loading thousands of
prior origins from `Default` can stall browser control during startup, even
in incognito mode. Leave those preferences untouched. The isolated web
browser continues using its persistent `Default` profile.

For each managed launch, under the context profile lock, validate the installed
`/var/cache/postcardscene` root and create or validate private runtime-owned
directories below `chromium/<context>/<profile>/{Cache,Code Cache}`.
Include both `SceneCanvas` and legacy `Default` for trusted playback and only
`Default` for web.
Missing installation authority, symlinks, incorrect ownership or modes, and
unwritable cache paths fail launch with `invalid_spec`. Never repair permissions
or retry with the profile as a cache destination. Development launch groups
receive no cache flags or installed cache access.

Chrome owns HTTP and compiled code caching. Set `--disk-cache-dir` to the
context directory above the profile and `--disk-cache-size` to 33,554,432 bytes
for `trusted_image` or 536,870,912 bytes for `untrusted_web`. These are advisory
targets. Original images and pinned video (including ranges) remain
`Cache-Control: no-store`. Keep XDG paths, profiles, existing in-profile caches
and persistent website state unchanged. See the [storage limits and exclusions](../reference/runtime.md#chrome-disk-cache).

RuntimeHost checks [#123 health](installation-recovery-and-operations.md#owned-storage-health-123)
at startup, on verified retirement and every minute outside playback. Only
warning or critical on the cache or on durable state verified on the same
filesystem qualifies. Recheck both after an attempt and log fixed states and
counts. Overview remains a separate read-only snapshot.

A managed maintenance thread borrows the validated context marker with
nonblocking exclusive flock. Require an inactive controller and no unresolved
Chrome singleton or startup ownership evidence. Never clear profile metadata
for cleanup. Accept DevToolsActivePort only when absent or unchanged in
identity, change time and contents since the retired browser's verified CDP
connection. Each launch discards the prior connection evidence.

Launch intent interrupts that context's scan. If maintenance already holds
or is acquiring the marker, keep the selection pending. The serialized
playback owner services its mailbox and retries the selected presentation
after release, without spending a failed attempt or advancing history.
External lock contention remains a launch error.

Under the marker, descend only through the fixed cache paths
above using no-follow directory descriptors. Require the runtime UID, private
0700 directories, single-link 0600 regular files and the cache root's Linux
mount ID, including across same-device binds. Unlink files only.

The marker must exclude all writers to the context tree. Operators must stop
the runtime before moving or replacing cache directories or mounts. Compare
each opened directory with its observed identity and reopen the entire chain
from the installed root before each unlink. Abort on identity changes. Linux
does not make the last ancestry check and unlink atomic against a writer
that ignores the marker.

Share one pass per minute across both contexts. Rotate targets and resume
bounded in-memory directory cursors after reopening and validating ancestry.
Stop at eight descendant levels, 1,024 examined entries, 512 unlinks, shutdown
or 100 ms of cooperative work. A syscall can outlast that budget. Neither
retirement nor playback joins this work.

### Shared surfaces and transient overlay/input (#65)

`MpvSurfaceProbe` below is the original software proof. Under #189 it is not
a shipping content owner. #93 retains the serialized switching, black fallback,
private input and overlay contracts for the trusted SceneCanvas and isolated web.

`graphics.surfaces.ContentSurfaces` is the serialized content-class ownership
seam. It consumes the existing trusted/untrusted `ChromiumController` instances
on the same `WaylandSession`; the historical `MpvSurfaceProbe` can still be supplied
for reference tests but is not needed by the #93 C1 presenter. The seam duplicates
neither browser nor output policy. V0 permits **one active content surface at a time**. Switching
classes stops the previous process group before starting the replacement; labwc's
black background is the intentional interstitial and failure fallback. Failed
cleanup retains ownership and blocks replacement. Same-class use may reuse its
controller. The later runtime owner polls `reconcile` and owns shutdown; this
capability adds no Scene, scheduling, history or automatic restart loop.

`graphics.mpv_probe.MpvSurfaceProbe` creates only an inert fullscreen native
Wayland GPU window, with audio, default bindings, OSC and scripts disabled. Its
trusted absolute host launcher has code-owned flags and bounded process cleanup.
Readiness requires a configured, buffer-backed Wayland surface commit, not merely
a live process. Probe-only Wayland trace is capped, consumed and discarded. No
media loading, JSON IPC, codec/hwdec or playback controls are implemented.

`graphics.overlay.Overlay` launches the system-Python GTK3/gtk-layer-shell
helper; GI remains outside main application imports and uv dependencies. #92
extends #65 with common Previous/Play-Pause/Next and capability-aware video
seek/audio controls. Closed target-free state travels over inherited ASCII
pipes (maximum 1024 bytes per frame including newline). Each request carries a
non-repeating sequence and a fresh random challenge sent only with that request.
The helper echoes the combined tag after
applying the command and completing a Wayland round trip. Only one exact reply
is valid per written request. The helper otherwise returns only closed actions tagged with their producing
paint. Replacement mappings retire the old native windows and keep their tags
separate. Unacknowledged or obsolete input cannot be forwarded.
The bottom panel uses OVERLAY with zero exclusive zone and genuinely unmaps on
hide. A separate transparent **8 logical-pixel bottom-edge** surface enables
pointer/touch reveal only while controls are hidden and output is not suppressed.
There is no full-screen hidden interceptor or global pointer observation.
In the [#115 input contract](runtime-and-scheduling.md#local-action-admission),
entering an already mapped hotspot during ordinary playback shows chrome.
Immediately after the first buffer commit the helper queues a nonblocking
Wayland sync on GTK’s connection. It samples focus at callback dispatch,
before later pointer events even in the same socket read. An initial GTK
enter delivered earlier already established the position. A hotspot
mapped under a parked pointer establishes its initial position without showing
chrome or restarting the inactivity interval. A saver hotspot remap or focus
change under an already positioned pointer is not activation. Use the same
hotspot and acknowledged input paint for a fresh click or touch to request
held-content reveal. Local motion on the saver hotspot is chrome-only.

`graphics.local_input.InputChannel` carries the same nine typed actions through
an owner-only runtime-directory socket for diagnostics and compatibility. The
old labwc bindings called an absolute emitter with one allowlisted action. Labwc
[`Execute`](https://github.com/labwc/labwc/blob/a98fd8f9742ef7621c8b479353409fd06b82cf75/src/action.c#L1076-L1082)
spawns that command without event time or playback scope. Even the emitter
process's start time cannot prove scope at dispatch. Labwc's
[double fork](https://github.com/labwc/labwc/blob/a98fd8f9742ef7621c8b479353409fd06b82cf75/src/common/spawn.c#L61-L87)
can delay the emitter's creation after dispatch. The emitter looks up the current
socket only when it runs. Rotating that socket, draining datagrams or checking
generation after send cannot distinguish a delayed invocation from a new key.
The [#115 admission boundary](runtime-and-scheduling.md#local-action-admission)
disables the action-only playback bindings and drops legacy action-only input
before it reaches Controls activity or mailbox admission. Keep those reserved
keys inert in playback. #239 requires normal editing keys in setup. The overlay and hotspot stay
available when scoped. No shell, raw key stream, DOM/CDP injection, browser
control API or additional renderer authority is involved.

`runtime.controls.Controls` owns one cancellable control/input thread. It
forwards actions to #89's bounded mailbox, reads its
snapshot (including its explicit output-suppression boolean) and owns only chrome
visibility: hidden initially, valid activity reveals,
five monotonic seconds without activity hides even when paused. Status updates
never reset this timer. Suppression disables both panel and hotspot. Modest bounded
polling services both private event sources; only needed state changes reach the
helper. One pending command outcome provides small local feedback without another
queue. The input owner serializes pathname mutations under the private directory
lock. It pins the socket file and verifies that a non-sending datagram connect to
that inode reaches the exact bound socket in Linux socket diagnostics. Stale
reclamation also connects to a pinned inode and requires a refused connection.
If bind ownership or removal cannot be proven, retain the directory lock, leave
the unverified pathname untouched and fail fatally. Pathname writers must honor
the lock within the runtime-owned directory.

Controls handle Wayland loss, EOF, a broken pipe and helper exit through the
same retirement path. Controls check the live overlay generation before
dispatching from either endpoint. The overlay also checks liveness before
returning a pipe action, including those buffered during a reply. Ownership of
the helper group begins at spawn, before fallible pipe setup, and is pinned until
no live member remains. Retirement then validates residual
pipe frames without waiting for input, within the existing cleanup budget and
1024-byte frame cap. A late reply may be validated only against its original
outstanding request and cannot change visibility during retirement. An in-limit
fragment at EOF is not a complete frame. After unlinking the verified local
socket, retire and validate queued datagrams without dispatching them, using
the same 100 ms bound as ordinary input reads. Malformed input or an unverified
drain prevents automatic retry, even if a loss was observed first.
Ordinary loss can retry from hidden state only after
the helper and input endpoint are retired and Wayland is ready. Playback keeps
its own worker. Uncertain retirement preserves the primary reason, blocks
replacement and sets shared cancellation. Join remains bounded to five seconds;
#93 propagates uncertainty to systemd.

[Operations](../reference/display.md#shared-surface-and-overlay-capability-65) records the
protocol, software smoke and limits. #8 owns runtime/control UI integration, #6
video behavior, #7 web policy, #10 panel protection, #26 system provisioning,
and #66 representative physical/package evidence for claimed platforms.

## Display power management

Stopping playback is not sufficient. When [Sleep takes effect](operating-modes.md#wake-and-television-power), apply the configured off policy. Signal removal may start a separate TV No Signal timer. Only physical evidence establishes standby.

Power control remains a separate subsystem from the Linux graphics session.

### Persisted policy (#110)

`ApplicationSettings` owns three durable fields, added by explicit migration
`0011_display_power_settings` after `0010_operating_schedule`. Existing appliance,
domain, catalog and schedule state is preserved. Frozen `DisplayPowerSettings`
snapshots and database-only getters/setters in `postcardscene.settings` validate
complete replacements before mutation, use short transactions, and report damaged
persisted values as `DatabaseError` rather than substituting defaults.

- `display_power_backend`: closed `auto|cec|ddc|signal|signal_cec`, default `auto`.
  Automatic selection uses the first usable capability in CEC -> DDC/CI -> signal
  order. Explicit selection is strict, with no fallback. Automatic selection does
  not authorize stacking commands after an uncertain operation. There is no
  disabled mode or plugin registry; no usable backend means degraded/unavailable.
- `display_wake_delay_seconds`: integer 0–30, default 5; booleans rejected.
  This is the post-wake handshake allowance before presentation release.
  When no wake is required, an already-on observation may return immediately;
  there is no sleep delay or per-backend delay matrix.
- `maximum_static_dwell_seconds`: integer 300–14400, default 1800; booleans
  rejected. Playback enforces this field independently of panel power. #115 retains
  the default and inclusive range with no Off value in V0. Existing saved
  values remain valid and unchanged without a migration. The limit is
  independent of Scene duration, membership overrides and default playback
  dwell and is not a hardware safety rating.

SQLite enforces non-null values, backend vocabulary, integer storage and ranges.
These settings are durable appliance state for backup/restore. CEC/DDC selectors
remain trusted host/install authority, outside these administrator policy fields.
#111 supplies backend execution, #112/#113 runtime ownership, and #114 the
authenticated Display policy/status page. #104 joins live scheduling and
playback. Playback enforces static duration in #115. Physical evidence remains #116.

The host/runtime remains alive while the panel sleeps so administration, scheduling, catalog reconciliation, and later provider refresh can continue.

A failed power operation should surface degraded/unknown state rather than falsely claiming the physical panel reached the requested state.

### Bounded backend capabilities (#111)

`postcardscene.power` provides `CecBackend`, `DdcBackend` and `SignalBackend` with
`probe(cancelled)`, `observe(cancelled)`, `request_on(cancelled)` and
`request_off(cancelled)`. The caller supplies a cooperative cancellation predicate
and serializes calls. Frozen `PowerResult` values retain backend, requested state,
physical/signal `on|off|unknown`, evidence `physical|signal_only|none`, closed
status/reason and an independent cleanup-failed marker. Mismatching readback is
degraded while retaining the actual observation; failed readback cannot confirm
completion. Requests never turn a readback failure into fallback availability.

All three use fixed `/usr/bin/cec-ctl`, `/usr/bin/ddcutil` or `/usr/bin/wlopm`
argv, no shell/PATH lookup, explicit environment with C locale, a 16 KiB capture
limit, a three-second deadline per command and 50 ms cancellation polling. Stderr
is discarded except the signal query's private, jointly capped protocol trace.
Direct tools are killed and reaped within 250 ms on timeout/cancellation/failure.
Cancellation before launch and verified pre-exec rejection are the only
command-runner evidence that execution was impossible. For these fixed Linux
CPython launches, rejection requires `ENOENT` or `EACCES` attributed to the
exact executable. An ambiguous launch failure without a child handle is fatal
cleanup uncertainty, as is failed bounded cleanup of a known child. Both preserve
the primary reason and block further commands until supervisor recovery.
Operations have a fixed maximum command count (CEC three, DDC four, signal two),
with no internal retries.
No DB transaction, selection loop, worker, RuntimeHost/UI or playback integration
is introduced.

When managed provisioning is not requested, CEC only accepts an optional
trusted `/dev/cecN` (0–9999, canonical decimal), never discovers adapters and
requires a preexisting claim. A usable adapter must support transmit
(`CEC_CAP_TRANSMIT`, `0x04`) and have exactly one allocated non-TV logical address.
Wake sends Image View On first and requires one complete, newline-terminated
verbose `cec-ctl` transmit record, matching the claimed initiator, TV destination,
Image View On opcode and raw frame, followed by a valid sequence and transmit
status. The exit code alone is not evidence. Status uses known flags in formatter
order and valid retry counts.
An OK can include earlier attempt errors but cannot accompany a terminal failure.
Wake results distinguish definitely unsent, reported failure,
uncertain delivery and successful transmission. Successful transmission and
Standby are followed by TV logical-address-0 power status with a one-second
reply budget. Only a matching three-byte Report Power Status reply establishes
the TV-reported state. Neither it nor a transmit ACK is independent proof of
physical On or standby.
Transitional, absent, malformed or lost-HPD authority remains unknown. No Active
Source or arbitrary CEC messages are added. Parsing
follows [upstream cec-ctl](https://github.com/gjasny/v4l-utils/blob/master/utils/cec-ctl/cec-ctl.cpp).

DDC accepts an optional trusted positive display number (1–9999); otherwise only
one responsive brief-detection entry is accepted. Multiple, duplicate or malformed
identities fail closed. D6 support must be observed before retaining its I2C bus
for this capability's lifetime. Keeping that bus avoids display-number reassignment
after standby; unavailable readback never triggers rediscovery or another backend.
Only D6 `0x01`/`0x04` are written, with a separate bounded readback. Standard
observed values 1 mean on, 2/3/4 mean non-on, and all others (including write-only
5) remain unknown. The parser follows ddcutil's
[brief discovery](https://www.ddcutil.com/command_detect/) (including current
optional DRM fields and complete nonresponsive `Invalid display` entries) and
[non-continuous VCP output](https://www.ddcutil.com/command_getvcp/).
Brief discovery skips the exact leading `Unable to determine dynamic sleep stats
file name` advisory (#215). It still validates the remaining output. If discovery
finds only nonresponsive displays, Auto can continue to Signal. Malformed
output still degrades without fallback. D6 readback does not accept the advisory.

Signal power consumes `WaylandSession` readiness/client environment and one ready
#63 `DisplayStatus` connector. It retains that exact output across intentional off,
uses only `wlopm --on/--off HDMI-A-N`, and queries fresh output modes. Query-only
`WAYLAND_DEBUG=client` evidence must link that output name to its output-power
object and an actual matching mode event, without failure/hotplug. This follows
#65's private trace principle: no trace is logged or exposed. It avoids treating
wlopm's default off value as observation when no mode event arrived (see
[upstream query implementation](https://sources.debian.org/src/wlopm/1.0.0-1/wlopm.c)).
Matching readback proves signal state only; physical state always remains unknown.
The RuntimeHost output monitor coordinates intentional signal sleep with #63
through the shared mutation guard below.

[Operations](../reference/display.md#panel-power-capabilities-111) records host-tool
prerequisites and evidence limits. #26 owns provisioning; #112/#113 own convergence
and live ownership; #116 owns real panel validation. Software tests make no
Pi/display compatibility, actual standby or non-root permission claims.

### Managed CEC Playback role (#221)

The [managed installation](../reference/installation.md#enroll-managed-hdmi-cec-221)
may enroll one HDMI connector. Before RuntimeHost starts, the portable request
must match a separate, root-controlled approval on this host. Without approval,
CEC is unavailable for that request rather than using `CEC_DEVICE` as a legacy
route. The panel coordinator checks the route on its existing passes, even
before the first operating intent and independently of backend choice. One
bounded child matches the DRM card and connector ID against kernel CEC connector
information. No unique match, device access or valid physical address means no
claim. If supplied, `CEC_DEVICE` must match.

On the verified device the child uses nonblocking
[`CEC_ADAP_S_LOG_ADDRS`](https://docs.kernel.org/userspace-api/media/cec/cec-ioc-adap-g-log-addrs.html)
to request one kernel-selected Playback address, without remote-control
passthrough or unregistered fallback. It never sets the physical address,
clears a role or replaces an existing claim. One mode ioctl reserves both
non-passthrough exclusive roles on the same handle. Under that reservation the
child checks that the connector and matching adapter are still unique, then
rechecks the role and physical address on the original pinned handle. If either
role is busy, the child writes no logical addresses, including if another
handle can define a pending role after HPD loss. Closing the handle
releases both reservations. Address-allocation polling and
kernel CEC announcements are not application power messages. The kernel does not
make DRM topology atomic with the write. Route and claim validation runs again
after the request and fails closed if the route changed. A power command or
readback revalidates the route, retains a device descriptor to prevent minor
reuse and uses the existing directed `cec-ctl` protocol in that same child.

After a usable route disappears, one read-only pass gives kernel reclamation
time before an unclaimed route can be provisioned again. Failed provisioning
passes back off from 15 to 60 seconds. Auto may briefly defer fallback while
its own valid allocation is pending, then follows existing selection and
ownership rules. Allocation alone changes neither readiness nor wake history.
Uncertain child cleanup still stops the owner without issuing another command.

### Single panel coordinator (#112)

`runtime.panel.PanelCoordinator` is independently constructed with a database,
shared stop Event and exclusive CEC/DDC/signal backend instances. Its one thread
owns every backend call. #113 supplies live RuntimeHost construction and local
transport below; #114 supplies Display UI. Suppression is owned outside the
panel coordinator. #115 owns the presentation precaution.

**#104 scope correction accepted and merged in PR #206.** The
original #112–#114 transient diagnostics are historical contracts, not part of
the revised V0 scope. Prior acceptance evidence still applies to surviving
requirements. #115 Unit A removes the dormant protection-sleep intent and its
priority. The operating intent alone drives application-requested power. `apply_operating(bool)`
retains its generation-specific Future. A newer intent supersedes the pending
generation without replay. READY requires the current target to converge.
Timeout does not retract an intent, and cancelling its Future is not supported.

Joined startup waits for the first schedule decision before probing. Standalone
panel operation probes immediately. Intent changes wake the thread; reconciliation
has a fixed 15-second budget including hardware operations. Backend cancellation
also observes changed intents and the pass deadline. Shared-stop
checks occur within 50 ms during idle/handshake waits. Join cancels and waits at
most five seconds; timeout, unexpected worker failure or backend cleanup uncertainty
sets shared cancellation and a fixed fatal error. No replacement backend operation
is allowed after cleanup authority loss. Normal shutdown issues no sleep command.

Each pass reads fresh detached display settings before hardware I/O. A failed read
holds the last applied physical/effective state and degrades. Explicit backend
choice is strict. Auto probes CEC, DDC, then signal, skipping definitive unavailable
capabilities; unknown capability holds selection rather than authorizing another
owner. Once usable, the selected backend remains responsible through transient
failures and uncertain request readback, including when standby has removed query
availability. No commands are issued on an unproven capability.
Backend-setting changes while asleep retain the old owner through verified wake
and its handshake; selection changes at an effectively active safe point, or
after an explicit settings change before any command has been issued.

Matching observations normally avoid repeated commands. #217 is the CEC exception:
when the effective intent changes from Sleep to Active and the selected CEC
owner has validated its adapter/address, it attempts one directed Image View On
before querying power. Neither a prior On report nor an unknown report skips it.
Initial Active and an edge without an established CEC owner use ordinary
status-driven convergence. Each attempt revalidates the same configured adapter
and its claimed address. If authority is lost before launch, or cancellation
prevents launch, the wake remains pending and can try again on a later bounded
pass. An On report cannot complete an unsent scheduled wake. An explicit backend
change can still take effect if no power command acquired ownership. Once a CEC
wake may have been sent, unchanged Active passes only observe. A failed or
unconfirmed transmit leaves readiness degraded even if the TV reports On, and
does not permit fallback or automatic replay. A new Sleep → Active edge can
attempt again.

A wake request must establish on and complete the configured wake delay before
readiness. For CEC this uses a fresh On report after successful transmission,
not the transmit result alone. A current verified wake readback establishes CEC
usability for later Standby even if queries then stop answering. After readiness
completes, normal status-driven recovery resumes if a later observation reports Off.
An initially on observation without a wake attempt needs no delay.
A failed or cancelled wake observation invalidates elapsed readiness time, even
if a newer intent superseded the observation. Verified ON starts a fresh delay.
A new effective sleep interrupts it. Intent submission publishes under the
owner's existing lock. An effective target change immediately withdraws readiness before any
settings or hardware I/O. The last observation may remain visible while the new
target is pending. A superseded Future cannot authorize playback. Only the
current generation can establish fresh readiness. Frozen status reports lifecycle,
backend choices, operating intent, physical and signal observations, evidence
class and fixed reasons.
If the current owner's
observation invalidates readiness or prior evidence, status becomes pending with
unknown evidence before any further probe or command, even when the owner stays
the same. A replacement must establish readiness from its own evidence.
Signal-only readiness always retains unknown physical state. No selector, tool
output or exception text is exposed and no physical hardware support is claimed.

### Compatibility mode (#218)

Only explicit `signal_cec` selects this sequence. Signal retains the output
handoff. After scheduled playback, audio and saver retirement and revocation of
input admission, the coordinator waits within its pass for the controls owner
to acknowledge disabled chrome or clean retirement. Disable only the selected
output and verify Off. The TV owns any later standby. Never send Standby here.

Verified Off during this continuous Sleep arms one subsequent Active edge,
even if HPD disappears later. Restore and verify Signal On first. Use only
the #221 managed route on that connector. The #217 directed wake revalidates
authority before sending. Pending claims and definitely unsent attempts can
recover on bounded passes. A possible dispatch consumes the attempt even
across repeated Active submissions or cancellation. Require verified transmit,
fresh post-send CEC On and a second current Signal On observation. Recheck
both reports after the delay. Loss withdraws readiness and restarts timing
without replay. Release still requires the current Active generation under
the intent lock. Pause survives. A saved replacement waits through handoff.

The #218 restart amendment adds one runtime-owned SQLite flag,
`application_settings.compatibility_handoff` (0 or 1, initially 0). Display
saves preserve it. Commit the flag before any combined Signal I/O, including
the Active startup probe and both reads of each subsequent Active poll.
A busy writer prevents the observation. Keep the reservation through commands,
Off, uncertain evidence and the final post-CEC read. A crash during a poll can
therefore require a fresh Sleep cycle even if the output stayed On.

An Active probe without an inherited hold, Sleep, uncertainty or command can
return its own reservation on verified On or definitive unavailability.
If clearance fails, only this continuous owner can retry that unused
reservation against fresh settings before any further probe or command.
A safe change of backend also releases the current poll's reservation before
probing the replacement. The replacement must establish its own readiness.

A set flag overrides the saved preference through process and host restart.
It conveys no edge, attempt, route, timing or positive evidence. Initial Active
without a verified edge holds playback and issues no wake. A new owner must
observe Off in current Sleep before a subsequent Active can wake. Neither a
CEC report nor elapsed time authorizes replay.

The explicit Signal-only exit uses that same verified edge. Elect it at the
first Active reconciliation with Signal only saved. Keep Signal selected,
require current On and the full delay, and issue no CEC power command.
Physical power remains unknown. A save after a possible dispatch cannot
convert the current attempt into this exit. Reversing the exit choice before
completion requires another edge or restoring the Signal-only choice.

Every discharge (unused probe, retry, replacement or completed handshake)
takes the short zero-timeout SQLite writer and compares the complete Display
snapshot including the flag. Only then, under the intent lock, the owner
checks the current Active generation, cancellation and corresponding live
probe or wake evidence. Consuming that authority orders discharge against
intent changes. Sleep accepted first invalidates the return even if Active
immediately supersedes it. Sleep accepted later starts a new live obligation
and requires a committed reservation before further combined Signal I/O.

Release the intent lock before updating or committing. Keep hardware outside
the transaction. A racing Save that changes the snapshot, database failure
or uncertain commit withholds admission until fresh durable reconciliation.
Recheck generation before continuing after commit and again at actual release.

Process or host restart follows the committed flag. Before commit even an
authorized discharge leaves the old hold intact. After commit the saved
policy applies until a new reservation commits. A later Sleep intent alone
is live only. Startup evaluates the current schedule with playback held,
without replaying an interrupted intent or inferring a wake edge.

### Live panel ownership (#113)

Enabled RuntimeHost owns exactly one #112 coordinator, its #111 capabilities and
one #62 WaylandSession. Trusted `POSTCARDSCENE_CONFIG` alone enables the group and
supplies optional CEC/DDC/HDMI selectors; missing tools/session/panel degrade
without replacing the coordinator or stopping catalog work. Managed installation
must enable it on supported appliance hosts; the default false is development
capability state, not a playback or screensaver setting.

The signal backend lazily calls #63 `select_connector(read_connectors(), override)`
inside the coordinator's existing pass. Its fresh named wlopm protocol observation
must establish matching Wayland identity before any command. No-display can retry
on later passes; after selection the exact identity survives intentional sleep
and outages. No mode reconciliation is necessary for wlopm power changes, which
retain output configuration. No second output loop or mode policy is introduced.

`intentional_signal_sleep` gates #63 from intentional signal sleep through
confirmed wake and the full readiness delay. An observed already-off signal
holds the same ownership as an attempted off. A sleep intent holds the handoff
even if neither OFF nor a command was established. Failed readback cannot release
it. A configured backend change cannot replace a selected Signal owner while
this handoff is unresolved. CEC/DDC physical ON is not evidence that the Wayland
output is awake. After verified Signal ON and the full policy handshake, the new
backend can be selected normally. With the
#104 join the gate also holds before the first schedule decision and through its
initial reconciliation while signal is a possible backend. Definitive Signal
unavailability alone leaves this startup hold provisional. Under effective
Active intent, an explicit replacement is allowed before any command attempt if
no OFF, sleep, wake or uncertain authority was acquired. The replacement must
establish Active readiness from its own observations before playback can resume.
The #124 output monitor suspends #63 mode reconciliation while this gate holds.
It is an ownership gate, not physical standby evidence. The local panel-only
socket exposes this gate as a strict JSON boolean, never an internal phase, with
the fixed #112 status in strict status-only v3. #115 Unit A keeps the
same socket and Signal ownership with no protection field. See
[operations](../reference/display.md#live-panel-runtime-and-local-control-113).
[The #104 target](runtime-and-scheduling.md#live-operating-target-104) waits for
playback retirement before requesting operating sleep and uses this owner's
Active readiness at the actual playback suppression change on wake.

### Shared display mutation (#124)

RuntimeHost constructs one `DisplayMutationGuard` before its signal backend and
output monitor. It contains one non-reentrant `threading.Lock`, with no thread,
policy, durable state or retry mechanism. Both owners acquire it in at most
50 ms slices, observing their existing operation cancellation predicate; cancelled
acquisition issues no command. CEC/DDC never acquire this guard.

Every output pass acquires the guard and **then** rereads the coordinator's
`intentional_signal_sleep`. If true, it skips all #63 reconciliation and reports
suspended while preserving the last snapshot. Otherwise it performs exactly one
existing bounded reconciliation under the guard. Signal `probe`, `observe`,
`request_on` and `request_off` hold the same guard across session/connector checks
and bounded wlopm command/readback, releasing on success or failure.

A reconciliation already holding the guard may finish before signal sleep;
the subsequent off operation is the final mutation. A monitor waiting behind
signal off must recheck and skip. During wake it still skips until #112 releases
retained signal ownership after confirmed on and the configured delay. There is
no concurrent wlr-randr mutation and wlopm operation. The guard never spans the one-second poll wait,
status publication, database work, Future completion, CEC/DDC, panel wake-delay
waits or unrelated cleanup. Failed output-tool kill/reap is fatal ownership
uncertainty, not an ordinary degraded snapshot permitting another pass. Either
owner publishes shared cancellation before releasing the guard on fatal failure,
so a waiting owner cannot begin work during the failure handoff.

`DISPLAY_CONNECTOR` is the single optional trusted graphics selector, validated
as `HDMI-A-N` independently of panel enablement and supplied identically to both
owners. `CEC_DEVICE`/`DDC_DISPLAY` remain panel-bound. No schema/UI selector,
second power policy, distro fork or labwc auto-output workaround is added.
No-display and ordinary #63 degradation remain nonfatal. #66 retains the V0
physical HDMI/hotplug evidence. Signal off never proves physical panel standby.

### Display control page (#114)

The authenticated server-rendered Display page edits the complete #110 policy
atomically, independently of live runtime availability. It separates persisted
policy from best-effort live schedule and #113 panel status. The persisted
maximum static duration limits playback exposure, not panel power. Physical
confirmation requires physical evidence; signal-only status leaves physical
state unknown, and unknown/degraded results make no standby claim. A joined
runtime that has not adopted its first scheduling intent reports waiting, not
Active. The Display page has no transient power actions. Existing Schedule
overrides are the manual operating controls. Keep active changes only the
schedule decision, not presentation policy.
Flask never executes hardware commands or exposes trusted host selectors.

## Static exposure and scheduled power

[#115](https://github.com/stef-k/PostcardScene/issues/115) supersedes protection
standby. Static exposure is a hardware-agnostic precaution, never a burn-in
guarantee. The [playback contract](runtime-and-scheduling.md#static-content-protection-and-utility-screensaver-115)
owns progression and the utility screensaver. Neither it nor a renderer stall
or fatal cleanup can issue panel standby. Scheduled Sleep retires all
playback/saver output before issuing panel sleep and still requires authoritative
Active readiness at wake release. Keep signal handoff, device ownership,
readback truthfulness and fail-stop behavior unchanged. #116 qualifies this
operating path and the visible screensaver on representative real Pi/HDMI;
software evidence cannot qualify a display or prove burn-in prevention.
