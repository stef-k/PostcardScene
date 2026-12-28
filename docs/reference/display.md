# Display, rendering and panel control — technical reference

[User guide](../operations/display.md) · [Architecture](../architecture.md) · [Contributor guide](../development.md)

Use this guide for the graphical session, HDMI output, Chromium, shared surfaces,
video/audio and panel controls, including their software and physical evidence limits.

Return to [Appliance operations](../operations.md). Provisioning is in
[Installation and diagnostics](installation.md); application services, playback
and schedules are in [Runtime and services](runtime.md).

Jump to [HDMI](#hdmi-output-reconciliation-63), [browser isolation](#isolated-chromium-control-64),
[overlays](#shared-surface-and-overlay-capability-65), [panel control](#live-panel-runtime-and-local-control-113)
or [screensaver](#utility-screensaver-115).

## Linux graphical session (#62)

Raspberry Pi 4/5-class ARM64 is the primary V0 hardware class. **Ubuntu Server LTS
ARM64 on Raspberry Pi is the first qualification target**. Raspberry Pi OS
64-bit remains an installation target to qualify before advertising support, using
one native Wayland/labwc implementation. Windows is outside V0; the graphics
module is separate from platform-neutral application/runtime behavior.

| Distribution path | Package/provisioning boundary |
| --- | --- |
| Ubuntu Server 24.04 LTS ARM64 | `labwc` 0.7.1 is in Universe for arm64; retain that configuration compatibility floor. Use systemd-logind/libseat with a service-owned local VT session. |
| Ubuntu Server 26.04 LTS ARM64 | `labwc` 0.9.3 is in Universe for arm64; use the same application files and session contract. |
| Raspberry Pi OS 64-bit, current stable Trixie | Use its packaged `labwc`/wlroots/libseat, independently of Raspberry Pi Desktop helpers. Prefer the same logind session where supported; seatd is an explicit provisioning alternative. |

Package evidence: [Ubuntu package index](https://packages.ubuntu.com/search?keywords=labwc),
[Raspberry Pi OS documentation](https://www.raspberrypi.com/documentation/computers/os.html).
Package availability is not Pi/HDMI validation. #66 must record exact OS/kernel,
package versions and non-root seat/device smoke on the Ubuntu reference path
and on each additional distro before advertising its support. Do not substitute a different renderer stack
when one distro needs provisioning corrections.

### Ownership and boot provisioning contract

The installed package contains `postcardscene/graphics/systemd/`, `pam.d/` and
`labwc/` assets. #26 installs the unit and PAM file under their standard `/etc`
locations and supplies the isolated Python environment referenced by the unit
(`/opt/postcardscene/venv/bin/python` is the template payload location). It creates
the dedicated, locked-password, non-root `postcardscene` user/group and enables
`postcardscene-graphics.service` for `multi-user.target`. This issue does not
install packages, create users, copy files into `/etc`, or enable host services.

The default system service owns tty1 through `PAMName=postcardscene-graphics`,
`pam_systemd`, `StandardInput=tty` and `TTYPath=/dev/tty1`. Logind registers the
local Wayland session and libseat acquires DRM/input device authority from it.
No shell login, display manager or general desktop is involved. Provisioning must
reserve and activate tty1 at boot, disable its getty/autologin and any competing
display manager, and ensure `libpam-systemd`/logind and the packaged libseat logind
backend are available. `Conflicts=getty@tty1.service` prevents concurrent ownership;
masking/disabling conflicting boot services belongs to #26. Do not change an
administrator's normal desktop profile. Verify the session is active on seat0
with `loginctl session-status` on the target hardware.

Where seatd is the appropriate distro-supported authority, install the packaged
`systemd/seatd.conf` as a service drop-in. It retains PAM runtime-directory
ownership and sets `LIBSEAT_BACKEND=seatd`. Provision seatd and permission to its standard local
socket through the distro's seat-access group. It uses the same user, VT, labwc
files and Python capability. No application-level distro detection chooses a
backend. Inspect actual udev/group policy before granting render/video/audio
access needed by later clients; never solve device access by running Flask,
labwc, the runtime or renderers as root. Do not apply `PrivateDevices` or other
hardening that hides required devices/session authority without validating it.

PAM/systemd owns the dedicated UID's private `/run/user/<uid>` directory. The
managed launcher requires that exact PAM directory, and labwc creates
`wayland-0` there. It rejects a competing listener, bad metadata or an unexpected
Wayland slot. Libwayland can recover a dead, owned socket with an available
lock. The launcher does not unlink sockets. The separate graphics-owned 0700
`/run/postcardscene-wayland` directory still owns the appliance input channel.
The exec-only launcher records its PID there before starting labwc. Systemd
removes the record with the service runtime directory.

### Environment, readiness and lifecycle

`postcardscene.graphics.WaylandSession` is the shared ordinary-Python seam.
`client_environment()` validates ownership/mode and returns only the explicit
Wayland/runtime-directory and toolkit variables. Chromium launchers
compose these with their own narrow environment and native-Wayland engine
arguments. Do not merge the parent's full environment: omit `DISPLAY` and
`WAYLAND_SOCKET`, and never import the administrator's desktop activation state.
This issue starts neither renderer nor the application RuntimeHost.

`inspect(compositor_pid=...)` returns a frozen `SessionStatus`: availability,
compositor state, runtime-directory validity and a fixed diagnostic reason.
On managed services, the kernel socket peer must match the launcher's record.
An explicit `MainPID` must also agree with that record. A missing record reports
`compositor_unclaimed` and never authorizes rendering. Readiness requires a core Wayland sync reply
within 250 ms, not merely a socket file, accepting listener or cached ready flag.
The probe does not establish a connected output, visible frame, acceleration or
physical panel state. Public diagnostics contain only fixed fields/vocabulary,
never arbitrary environment values, paths, exceptions or secrets.

`Type=exec` tracks labwc directly: **systemd active means process activation, not
graphical readiness**. Consumers must inspect the capability before launching
clients. A failed exec or compositor crash exits nonzero; systemd retries after
five seconds, with five starts per minute before visible failed state. A live
but unresponsive compositor remains unavailable to callers; later runtime policy
owns any recovery decision. `RuntimeHost` remains application lifecycle authority;
there is no second application loop, restart supervisor or durable ready state.

Use these commands as the graphical user on a provisioned host:

```bash
/opt/postcardscene/venv/bin/python -m postcardscene.graphics.cli status
/opt/postcardscene/venv/bin/python -m postcardscene.graphics.cli wait --pid "$(systemctl show --property=MainPID --value postcardscene-graphics.service)"
```

`status` returns JSON and exits nonzero if unavailable. `wait` polls the same
capability for at most roughly ten seconds (including bounded probe overhead),
exits immediately for an exited/mismatched compositor or invalid directory, and
emits only safe diagnostics on failure. Get the PID from
`systemctl show --property=MainPID --value postcardscene-graphics.service`.
Keep raw compositor journald logs in host-authorized diagnostics. Do not equate a
successful `systemctl start` with the result of this readiness check.

Stopping the service sends SIGTERM to labwc; the five-second stop bound escalates
to SIGKILL if necessary. Repeated `systemctl stop` is safe. No shutdown hook starts
work. The PAM scope may own compositor children separately from the service
cgroup; this contract starts no lasting graphical child or renderer there.
Later renderers must belong to RuntimeHost's own bounded lifecycle, not labwc
`autostart`, and stop their processes when their graphical connection is lost.
A task stuck in uninterruptible kernel sleep cannot be guaranteed reaped by a
timeout; failed cleanup must remain visible rather than be called clean.

### Appliance presentation and validation limits

The dedicated `-C` configuration directory prevents fallback to personal/distro
configuration or autostart files. Explicit inert key/mouse bindings prevent
labwc 0.7.1 from restoring its terminal/menu defaults when lists are empty.
`XKB_DEFAULT_OPTIONS=srvrkeys:none` removes ordinary VT-switch keysyms. There are
no menus, desktop panel, notifications or wallpaper helper. The only setup
launch action sends a fixed reveal request through the private emitter. Empty labwc/
wlroots scene composition clears to opaque black, including between renderer
surfaces. This is graphical fallback, not panel standby, boot-firmware blanking,
or a physical-access security boundary. #26/#66 must verify boot console/getty
policy; #10 owns power and panel protection.

XWayland is outside the application contract. Older labwc builds may initialize
lazy X sockets internally; `WLR_XWAYLAND=/usr/bin/false` refuses an attempted X
server launch, and application clients receive no X display. Both distro paths
must use native Wayland clients. #64 owns Chromium controls/isolation; #65 owns
mpv/surface/overlay proof. #63 output selection and hotplug are described below.

A controlled Ubuntu 24.04 x86-64/WSL smoke used distro labwc 0.7.1 and wlroots
0.17.1, extracted into a temporary directory, with headless/pixman backends and
the packaged appliance configuration. It answered the real sync probe, loaded
no default key/mouse bindings, exited zero on SIGTERM, and became unavailable
after exit. A 1280x720 capture confirmed a black background with the default
pointer; pointer visibility/overlay behavior remains #65. This is software/session
evidence only. Headless backends are not production launch options. #66
retains real Pi ARM64 boot, seat, 1080p HDMI and input evidence for V0.
See the [display qualification status](../display-hardware.md#qualification-status)
for the deferred physical 4K work.


## HDMI output reconciliation (#63)

The graphical/runtime user calls
`postcardscene.graphics.output.reconcile_display(WaylandSession.managed())` to inspect
and, when necessary, configure the one HDMI output. This is a mutating Python
operation, not a read-only doctor command. Its frozen `DisplayStatus` has
`public_diagnostics()` for safe serialization; the existing session CLI remains
session-only. #124 starts one output monitor in the configured runtime executable,
including when panel power is disabled; no additional feature switch is required.

#26 must provision `/usr/bin/wlr-randr` with working `--json` support and the
wlr-output-management protocol on labwc. The same executable path, session
capability and DRM sysfs policy apply on Ubuntu Server and Raspberry Pi OS.
An older tool lacking JSON support reports `tool_failed`/`malformed_output`;
there is no text-output or desktop-session fallback. Verify the installed tool
and compositor combination during #26/#66 provisioning.

V0 selects one connected HDMI-A connector. With multiple, the trusted Python
caller can pass `connector_override="HDMI-A-1"`; this is host configuration,
not a database/UI/Scene setting. A missing/disconnected override never selects a
different connector. Conflicting DRM card names or absent Wayland identity fail
closed. Non-HDMI outputs are ignored and no output is switched off by this policy.

The preference is advertised 4K60-class, then 1080p60-class, then safe preferred
or current <=60.2 Hz. Scale 1, position 0,0 and normal transform are enforced.
Unsupported high-refresh-only/ambiguous timings remain degraded. Successful
application requires fresh matching Wayland state. There is no 1080p cap.
Advertised/selected 4K timings are not proof of visible pixels, cable bandwidth
or qualified 4K operation. Signal state does not establish physical panel power.

A runtime-owned consumer can iterate `monitor_display(session, stop_event)`.
It reconciles immediately and waits interruptibly for one second between calls,
including after failures. Connect/disconnect/reconnect converge on later polls;
no-display is normal and skips tool execution. The owner must consume snapshots
promptly, share its shutdown Event and stop consuming when appropriate. Commands
are capped at two seconds and 256 KiB of stdout; cancellation is checked every
50 ms during command waits, with up to 250 ms for kill/reap. The session probe
retains its 250 ms bound. Sysfs enumeration is capped at 256 entries, status at
32 bytes per connector and EDID at the 128-byte base block. As with other local
kernel I/O, a driver stuck in uninterruptible sleep cannot be given a Python
wall-clock guarantee; #66 must exercise the actual hardware/driver path.

| State/reason | Meaning and operator action |
| --- | --- |
| `no_display` | No connected eligible HDMI connector; compositor remains alive. |
| `ready` | Selected output matches software mode/layout policy. |
| `ambiguous` | Multiple connected HDMI connectors; provide an exact host override. |
| `session_unavailable` | Check the #62 session capability and service/seat provisioning. |
| `drm_failed`, `connector_mismatch`, `invalid_connector_override` | Check connector presence, host override and DRM/Wayland identity; retry on a later poll. |
| `tool_missing`, `tool_failed`, `tool_timeout`, `oversized_output`, `malformed_output` | Check installed wlr-randr/JSON support and compositor responsiveness. Raw command output is never published. |
| `no_safe_mode`, `ambiguous_mode`, `apply_failed` | No proven selectable safe mode or fresh post-state disagrees; inspect the provisioned tool/display combination. |
| `cancelled` | Cooperative runtime shutdown interrupted a command. |

Diagnostics retain only manufacturer letters and hexadecimal product code from
a checksum-valid EDID base block; missing/malformed EDID is optional diagnostic
loss. No monitor serial, model/description text, raw EDID, environment or command
output is retained. Snapshots and this policy have no durable state to back up.

Unit/process tests prove software decisions and bounded tool behavior. Physical
Pi/1080p HDMI/hotplug claims remain #66. Native 4K physical qualification is
separate (#194). Panel standby/wake stays with #10. #124 suspends and serializes
this reconciliation against intentional signal sleep.
Renderer lifecycle and shared surfaces remain #64/#65.

## Isolated Chromium control (#64)

See the [production Chrome session](../architecture/graphics-and-panel.md#production-browser-session-18966)
for the managed package and qualification boundary. Standalone probes are not
operator installation instructions.

The controller lives in `postcardscene.graphics.chromium`. #58 uses it for
trusted images and #83 for isolated web rendering, both under #65's shared
surface ownership. #93 wires these and Canvas video into runtime playback.
Video is silent by default. #76 qualifies the
[explicit HDMI audio route](runtime.md#video-hdmi-audio-76).

#26's managed package and private profile selection supply `ChromiumLaunchSpec`.
`command` is a tuple whose first element is an
absolute launcher path; remaining words are package invocation arguments, never
browser options (prefix words beginning with `-` are rejected). A direct binary,
installer-owned wrapper, or package invocation uses the same controller and
code-owned flags. Managed Ubuntu selects only the canonical Chrome Stable ARM64 launcher.
Launchers must forward the appended argv, stay in the owned process group, and
exec or wait for Chromium; daemonizing/escaping the group is unsupported.

Use two distinct, non-nested local roots owned by the dedicated non-root
graphical/runtime user, mode `0700`, beneath trusted ancestors. Managed setup
supplies the context marker and private `profile/` user-data directory, including
the read-only metrics mount point. Do not select an administrator's browser
profile or an SMB/NFS path. The controller validates and locks the marker. Cross-context reuse, symlinks, foreign
ownership, loose permissions and adoption of nonempty unmarked roots fail closed.
No cookie/history/profile copy or recursive permission/deletion operation occurs.

Managed Chrome uses the dedicated runtime home with context-specific config
and cache paths. The optional non-secret overlay accepts only `PATH`, `LANG`
and `LC_ALL`. It cannot replace the #62 Wayland environment or import
`DISPLAY`, `WAYLAND_SOCKET`, preload variables, proxy settings or secrets. Defaults
are `/usr/bin:/bin` and `C.UTF-8`. Package launchers needing more must receive a
deliberately reviewed provisioning change, not a second renderer implementation.

Both trusted-image and the single installation-owned untrusted-web root are
replaceable browser/runtime state, excluded from V0 backup/restore authority.
The isolated untrusted-web profile may retain ordinary cookies/local storage/site
preferences across Chromium restarts and reboots. It is never shared with
administration or trusted-image state, and is not split per Source/site. A fresh
installation or replacement host may start clean. V0 provides no third-party login
provisioning, session portability, credential injection, cookie import/export,
profile copying or login scripting. Long-lived protected credentials await #29.
#64 owns lifecycle; #26/#11 own managed cache/root cleanup and disk bounds. No
incognito-emulating deletion machinery is added. Never remove a root while its
controller is running or its lock is held.

The [native lifecycle](../architecture/graphics-and-panel.md#managed-native-lifecycle-93-c3a)
uses private per-launch and systemd service temp. Read-only mounts on the
two fresh profiles' `BrowserMetrics` directories bound per-launch metrics
without deleting files. Do not remove any old browser package, profile or
scratch as part of this migration.

Configured web URLs accept HTTP/HTTPS, including deliberate loopback/private/LAN
services and public/share identifiers. Source forms perform no DNS/HTTP/browser
probe. Normal Chromium TLS validation stays enabled: no certificate bypass or
application trust store. A LAN service without a browser-trusted certificate can
use intentionally configured HTTP. Keep full URLs out of renderer/public logs
and diagnostics because share identifiers can be non-public. See the
[Sources guide](../sources.md#web-url-sources) for configuration. #82 implements
configuration and target resolution. #83 owns the bounded renderer lifecycle.
The [installed web run](../evidence/66-pi-phase-b.md#installed-web-scenes-84)
qualifies public HTTPS and private LAN HTTP using the #31 Pi 5 / Ubuntu Server
26.04.1 ARM64 / Google Chrome Stable 1080p baseline. A rejected certificate is
a failed presentation, not an operator prompt or a reason to weaken TLS.
An HTTP response that Chrome loads, including a site's HTTP error page, can
still appear. Chrome can batch site-state writes, so do not depend on state
set just before a scene switch, crash or power loss.

`WebRenderer(ContentSurfaces(...))` accepts only a resolved `WebTarget`. Its caller
must serialize `show(target, cancelled=...)`, `clear(cancelled=...)` and `stop()`
outside requests/transactions. Global runtime switching must retire any different
active content first. The renderer borrows only the coordinator's untrusted owner.
Each presentation blanks (five seconds by default), then navigates freshly (15
seconds). Recoverable browser startup/control/navigation/crash failure gets at most
one fresh-browser retry after cleanup. Invalid input, cancellation, unavailable
session and cleanup uncertainty receive no retry. A loaded page continues its own
scripts/network; a rendered HTTP error response is still page content.

Failed loads and clear failures retire to compositor black. A cleanup failure
retains ownership and blocks activation until `stop()` succeeds; report this
honestly rather than claiming black if retirement failed. Public renderer errors
contain only `invalid_target`, `unavailable`, `cancelled` or `cleanup_failed`, plus
secondary cleanup status. Never serialize traceback locals or controller internals.
No periodic reload, new worker, Flask browser endpoint or Scene controls are added.
Deterministic tests cover the renderer policy and existing Chromium navigation
seam. No local Chromium/labwc installation is available for a real-browser smoke;
this supplies no physical Raspberry Pi/HDMI evidence for #84.

CDP is bound to `127.0.0.1` with port `0` (OS selection). Under the private root,
`DevToolsActivePort` is bounded to 512 bytes, validated as an owned regular file,
and removed before launch and after cleanup. It is runtime metadata, never a
persisted port setting. WebSocket messages are capped at 256 KiB, the receive
queue at eight frames, and command-time event buffering at 128 messages. No
HTTP discovery redirects, proxy use, CDP forwarding through Flask, or remote
control endpoint is supported. Same-account/root access remains a host trust
boundary for #29; profile permissions are not isolation from the appliance user.

The owning runtime component serializes calls and supplies its shutdown Event's
`is_set` as `cancelled`. Defaults are 10 seconds for start/restart, 15 for navigate,
and 5 for blank, including startup when needed; explicit deadlines must be finite
and within `(0, 120]` seconds. Protocol waits check cancellation/process exit every
50 ms; a startup connect/handshake may take up to 250 ms per bounded phase.
Cleanup adds at most a 100 ms CDP close, 250 ms TERM grace and 500 ms leader-reap
allowance. No other component may reap this controller's child. Failed operations
stop the browser; failed cleanup retains authority and blocks replacement.

`ChromiumError.reason` distinguishes `invalid_spec`, `invalid_url`,
`session_unavailable`, `startup_failed`, `cdp_startup`, `cdp_failed`,
`navigation_timeout`, `navigation_failed`, `browser_exited`, `cancelled` and
`cleanup_failed`. A secondary cleanup failure preserves the primary reason and
sets `cleanup_failed=True`. Do not serialize exception locals or private controller
state: URLs/frame tokens, cookies, debugging endpoints and browser output are not
public diagnostics. On a healthy browser, blank success means its fixed black
document loaded; it does not establish HDMI visibility or physical panel standby.

Deterministic process/CDP tests and a real loopback WebSocket peer validate the
software boundary. No suitable local Chromium/labwc installation was available
for #64's optional browser smoke. Actual packaged Chromium plus private native
Wayland, sandboxing, profile permissions and process-group behavior must still be
validated on the installed Ubuntu 1080p path under #66 before integration,
and on any additional platform before advertising it. This is not a
physical Pi/GPU/HDMI/4K support claim.


## Shared surface and overlay capability (#65)

For production, #93 will use the trusted SceneCanvas and isolated web Chromium
contexts with #65 switching, black fallback, overlay and private input.
The inert mpv probe below is historical software evidence only. Do not provision
or select it for production playback.

The ordinary-Python APIs are `ContentSurfaces.select/reconcile/stop`,
`MpvSurfaceProbe.ensure_started/stop`, `Overlay.start/show/hide/receive/stop`,
and `InputChannel.start/receive/stop` under `postcardscene.graphics`. They are
serialized capabilities for the later runtime owner, not an installed player
loop or end-user controls. Use one `WaylandSession` and the existing #63 output
policy. The original software proof supplied the two #64 Chromium contexts and
the inert mpv probe to one `ContentSurfaces`. Consumers do not independently
start owned surfaces and may navigate the selected browser through #64's API.

Selection stops the old group before starting another class. `none` leaves
labwc's black background. A crash check retires the failed owner without
restarting it or revealing an older surface. A stop failure retains authority
and blocks a replacement until cleanup succeeds. The runtime must poll
`reconcile` and call `stop` on shutdown/cancellation; systemd remains outer
process-tree supervision. Do not launch helpers through labwc autostart.

### Host launch and toolkit boundary

The historical `MpvSurfaceProbe(session, command=(absolute_mpv_launcher, ...))`
accepts absolute, trusted package invocation words, never a shell command or
caller-provided mpv options. Launchers must exec or wait and
keep descendants in the owned process group. The probe uses `--no-config`,
`--gpu-context=wayland`, `--vo=gpu`, immediate force-window/idle/fullscreen,
no border, no audio, no default bindings/OSC and no scripts. It loads no media
and opens no mpv IPC. The [mpv windowing options](https://mpv.io/manual/stable/)
provide a surface proof, not video/codec/hardware-decode support.

`Overlay(session, system_python=absolute_system_python)` executes the packaged
`overlay_helper.py` directly with the provisioned system Python. Ubuntu 24.04's
GTK3 baseline is sufficient: `python3-gi`, `gir1.2-gtk-3.0`,
`gir1.2-gtklayershell-0.1` and their system libraries. Raspberry Pi OS uses the
same helper. Do not install PyGObject through uv or require GTK4-layer-shell.
Package/launcher provisioning remains #26; no system installation command is
introduced here. All children receive #62's explicit native-Wayland environment,
not inherited application secrets or X11 state.

### Overlay and local input protocol

The helper writes `ready` after toolkit/layer-shell initialization and a Wayland
round trip, initially with neither input surface mapped. The parent sends closed
JSON state with boolean `enabled`, `visible`, `paused`, `seekable`, `audio`,
`keyboard`, `warning` and `covered`. The `trusted` action is setup, return or
null, `muted` is boolean/null and `volume` is integer 0–100/null. Commands carry a 48-digit lowercase hexadecimal
tag (16 digits of sequence and 32 of random challenge), followed by a space.
After applying the command and completing a Wayland round trip, the helper
replies with the same tag and `updated`, `shown` or `hidden` as appropriate.
Only the exact outstanding reply is accepted.
No title/path/URL/HTML/progress payload is needed. Frames are ASCII and bounded to
1024 bytes including newline; duplicate/unknown keys and wrong types are rejected.
The idempotent `show`/`hide` commands remain for controlled diagnostics; `stop`
exits without replying. Nonblocking output, malformed input,
EOF and parent disconnect cause retirement, with bounded process-group cleanup.

Helper output tags closed navigation, transport and hotspot events with the
acknowledged paint. The inherited-pipe parent retains at most 16 frames.
`InputChannel` still verifies and owns the private 0600 socket in the 0700 runtime
directory, but its legacy action-only datagrams cannot invoke playback or show
controls. Unknown or oversized datagrams fail closed. For
[local setup](runtime.md#setup-on-the-appliance) the graphics launcher uses
a private copy of the packaged configuration. F12 sends only `reveal`.
Confirmation requires fresh input on the visible trusted panel.

The compact dark control panel unmaps on hide. Its separate 8-logical-pixel
hotspot maps only while enabled and hidden. During ordinary playback, moving
into or within the hotspot reveals controls. Leaving the pointer parked at the
edge lets the controls hide and stay hidden, even while paused.
On the utility saver, only movement within the mapped hotspot reveals
chrome, while a fresh click or touch can request held-content reveal. There is
no full-screen interceptor. Suppression disables both surfaces.

One cancellable Controls thread updates changed state and submits only scoped
paint actions to the playback mailbox. Both input sources still use bounded
reads and existing helper/socket retirement. Controls auto-hide after five
monotonic seconds without activity, including while paused. Trusted controls
allow 60 seconds for confirmation. The inactivity warning stays visible
until activity or expiry. Video commands
also require their original video generation.
Unknown mute/volume values are not guessed. Ordinary helper or Wayland
loss can recover after both endpoints retire and Wayland is ready again. A
malformed helper frame or local input datagram stops automatic controls recovery
without stopping playback, even during peer loss. Pending input is checked within
bounded retirement and is not dispatched. Uncertain retirement is fatal and wakes
shared host cancellation. RuntimeHost reports the fixed primary controls reason
without logging raw input or exceptions, then exits nonzero for systemd supervision.

### Diagnostics and evidence limits

`CapabilityError.reason` and `CapabilityStatus.public_diagnostics()` expose
fixed reasons only: readiness/stopped, invalid specification, unavailable
session/input/content, startup failure, helper exit or I/O error, protocol
failure or unverified output, timeout, cancellation or cleanup failure.
`cleanup_failed` preserves a primary failure
when retirement also fails. Content diagnostics include `active_content` and
per-class last-probe availability; these are capability observations, not live
physical-display health. Overlay status describes helper availability, while
`visible` records the acknowledged panel state. No window lists, URLs, titles,
raw input, subprocess output, GTK objects or environment dumps are exposed.

A controlled Ubuntu 24.04 x86-64/WSL software smoke used labwc 0.7.1/wlroots
0.17.1 with the headless pixman backend, GTK3 3.24.41 and gtk-layer-shell 0.8.2,
mpv 0.37.0, and cached Chrome for Testing 151.0.7922.34 through the unchanged
#64 launcher/controller (including its sandbox policy).
System packages were unpacked privately for this test, not installed as an
appliance. Both isolated browser contexts and mpv created surfaces on the same
session; retirement restored the black compositor background. Overlay show/hide
was checked with compositor screenshots. Both browser contexts rendered a
controlled local HTTP page. A compositor virtual-pointer click activated the
visible probe above each content class; W-F12 injected by wtype exercised the
actual labwc Execute -> fixed emitter -> private channel path with each content
owner focused. Test input injection was confined to the disposable compositor;
none of that machinery is shipped in the application. This proves software
pointer/button routing, not a physical touchscreen. The cached testing browser
shows its own testing banner; it is not a production package recommendation.
This is software evidence only.

Deterministic tests cover stop-before-start ordering, retained cleanup authority,
crash-to-none behavior, same-class reuse, native launcher flags/environment,
configured buffer-backed mpv readiness, capped malformed/timeout helper protocol,
cancellation, process-group descendant cleanup and private typed input/config.
Those software tests do not qualify hardware. [#66 Phase B](../evidence/66-pi-phase-b.md)
records native 1080p HDMI and the production overlay and local-input path using
virtual input in labwc. Physical keyboard, mouse and touchscreen compatibility
is not tested. #92 owns software controls, #93 wiring, #6 video, #7 web policy
and #10 panel power/protection.

### Supervised video capability (#73)

The following mpv notes describe the historical reference implementation. The
appliance does not use a standalone native video fallback under #189. See
[video compatibility](../composition.md#video-compatibility) for the V0
SceneCanvas target and the distinction between source video and HDMI output.

`video_player.MpvController(session, command=(absolute_mpv_launcher, ...))` is the
real video owner beneath `ContentSurfaces`; `MpvSurfaceProbe` remains inert.
Supply the existing #62 session and a trusted exec/wait launcher retaining its
process group. Prepare one borrowed #72 FD after coordinator construction, then
select VIDEO. Preparation owns a duplicate, so the safe-open context may end.
Switching content retires the video through the existing black interstitial rule.

The child inherits only pinned media and private socketpair IPC descriptors.
The [mpv JSON IPC contract](https://mpv.io/manual/stable/#json-ipc) supports inherited
`--input-ipc-client=fd://N`; no listener or runtime socket provisioning is needed.
Poll the serialized controller's status regularly to observe playing/ended/failed;
startup is bounded by its timeout/cancellation and requires authoritative load.
Stop retires prepared/active authority with bounded group TERM/KILL. A retained
`cleanup_failed` indicates unresolved process authority (including possible kernel
I/O stalls); do not activate replacement content until retirement succeeds.
Diagnostics contain only state, fixed reason and cleanup marker.

Poll `snapshot()` on demand for immutable live position/duration and seek capability.
`pause()`/`resume()` are idempotent; relative seeks accept ±3600 seconds, and absolute
seeks require a known positive duration and reject targets outside it. Unknown duration
disables the scrubber; non-seekable media disables all seeking. Operations default to
a one-second deadline, support cancellation, and raise fixed `PlaybackError` reasons.
Stop cancels pending IPC and retires the child. Successful load has no hidden playback
time limit; the owner observes real EOF. See the [architecture transport contract](../architecture/rendering.md#active-video-transport-74).

Pass #71 Widget JSON to `prepare(fd, configuration=...)`. Omission is silent:
`audio_enabled=false`, volume 50. Opt-in audio starts unmuted at its configured
integer volume (0–100), capped at 100. `snapshot().audio` reports enabled/available,
transient mute/volume, a fixed reason and automatic versus explicit device policy.
`mute()`, `unmute()` and `set_volume(integer)` are bounded active-audio operations;
changes are transient and reset on a newly prepared video.

Trusted host callers may construct `MpvController(..., audio_device=...)` with
`None`/`auto` or one bounded mpv `driver/device` value; see the [architecture audio contract](../architecture/rendering.md#active-video-audio-75).
There is no device setting/UI or enumeration. A missing track plays silently;
[mpv's null-output fallback](https://mpv.io/manual/stable/#audio) preserves silent
video when an intended device cannot open, without selecting another real device.
The snapshot reports `device_unavailable`, not ready audio. No passthrough,
normalization or advanced processing is enabled.

EOF now reaps the child and preserves `ended` for the owner. Scene retirement and
future #10 sleep/off integration must call stop; process termination is the final
silence boundary. `cleanup_failed` means silence is unconfirmed and replacement
content must remain blocked. #8 controls, #10 panel/schedules and physical
Pi/HDMI/audio/codec/hwdec evidence (#66/#76) remain separate.
Deterministic helper-process tests prove FD/IPC/lifecycle behavior, not physical
playback support. No installed mpv/Wayland smoke is available in this development
environment.


## Panel power capabilities (#111)

The ordinary-Python CEC, DDC and signal capabilities are implemented independently
of the running appliance. #113 constructs them when trusted host configuration
enables the live panel group below. The schedule uses that owner through #104.
Playback enforces static duration separately from panel power. See the [utility screensaver](#utility-screensaver-115).

Managed installation provides the fixed trusted tools
`/usr/bin/cec-ctl`, `/usr/bin/ddcutil` and `/usr/bin/wlopm`, with normal non-root
device/group permissions. No udev mutation or root application is needed.

- Unenrolled CEC needs a trusted `/dev/cecN` with a preexisting non-TV address.
  [Managed enrollment](installation.md#enroll-managed-hdmi-cec-221) can claim a
  Playback address on a verified connector. Both paths use directed Image View On
  for wake and directed Standby for sleep. Wake requires a complete
  successful transmit record matching the adapter's logical address, the TV
  destination, and the Image View On frame. Exit success alone is not enough.
  A matching power-status reply reports the TV's CEC On or Standby state, not
  an independent observation of the physical panel.
- DDC optionally consumes a trusted positive display number. Without it, multiple
  responsive displays are unavailable/ambiguous. Brief discovery must identify one
  I2C bus and D6 must be readable before control. The capability retains that bus,
  including across standby query loss, and writes only D6 on `0x01` or off `0x04`.
  It disables user tool configuration and implicit set verification, then performs
  its own bounded readback. A successful set with missing readback is unknown;
  a later explicit wake can address the same retained bus without rediscovery.
- Signal power needs the existing private Wayland session and the exact ready
  #63-selected HDMI output, plus working `wlopm` output-power protocol support.
  Fresh `wlopm` output-mode readback confirms only compositor signal on/off.
  The query also requires a matching output-power mode event from a private
  `WAYLAND_DEBUG=client` trace; missing/failed events cannot masquerade as off.
  **Signal off never confirms physical monitor/TV standby.** The runtime suspends
  output reconciliation throughout intentional scheduled Signal sleep and wake.

Each command has a three-second deadline, 16 KiB capture limit and 50 ms
cancellation polling, followed by at most 250 ms kill/reap cleanup. Public results
contain only closed state/reason values; raw output, stderr, selectors, display
serials and environment values are discarded from status. Stderr is discarded
except query-only Wayland trace, which shares the same capture cap and is parsed
privately before being discarded. A timeout or uncertain request must not trigger
another backend. If the runtime cannot confirm child ownership after a launch
error or cannot retire a known child, it stops for supervisor recovery without
issuing another panel command. Do not replace these tools with shell wrappers.

Tests cover fake protocol responses and controlled child-process failure,
cancellation and reaping. They do not prove tool/package compatibility, physical
standby/wake, Raspberry Pi/HDMI support or device permissions. #26/#116 retain those
installation and physical evidence gates; CEC/DDC availability can disappear on
standby or HDMI disconnect without establishing the physical power state.


## Live panel runtime and local control (#113)

`postcardscene-runtime` optionally starts exactly one panel coordinator alongside
catalog refresh. Trusted `POSTCARDSCENE_CONFIG` accepts:

| Key | Accepted value / default |
| --- | --- |
| `PANEL_POWER_RUNTIME_ENABLED` | Exact bool; default `False` |
| `CEC_DEVICE` | Optional canonical `/dev/cecN`, N 0–9999 |
| `CEC_PROVISION_PLAYBACK` | Exact bool, default `False`. Requires managed panel enablement, an explicit `DISPLAY_CONNECTOR` and matching [host-local approval](installation.md#enroll-managed-hdmi-cec-221) |
| `DDC_DISPLAY` | Optional integer 1–9999, never bool |
| `DISPLAY_CONNECTOR` | Optional exact `HDMI-A-N`, N 1–9999, using #63 rules |

`DISPLAY_CONNECTOR` is graphics authority and is valid without panel enablement.
The output monitor and enabled signal backend receive the same validated value.
CEC/DDC selectors require panel enablement. Without selectors or enrollment,
CEC is unavailable, DDC requires one unambiguous display, and Signal requires
unambiguous #63 HDMI selection. Invalid values fail before workers start.
These inputs never come from SQLite or web requests. The existing
`/run/postcardscene-wayland` remains graphics authority. Panel power is off by default.

The host directory `/run/postcardscene` must already exist, owned by the non-root
runtime user, mode 0700 or 0750, under trusted ancestors. Application code creates
only `panel-control.sock`, mode 0600 or 0660 respectively; for 0750 it inherits
the directory GID explicitly. A separate web user must have that group as its
primary GID for SO_PEERCRED authorization. #26 provisions users/groups and tools;
this change installs nothing. After a crash the runtime automatically reclaims
a [verified abandoned panel socket](../architecture/control-plane-and-security.md#local-panel-control-113).
Live, unexpected or uncertain endpoints block startup. Establish ownership and
verify the old owner has stopped before intervening. Normal cleanup removes only
the socket inode this process created.

Clients connect with Linux AF_UNIX `SOCK_SEQPACKET` and send exactly one UTF-8 JSON
packet, maximum 1024 bytes, with exactly these keys:

```json
{"version":3,"action":"status"}
```

#104 (PR #206) established status-only access. #115 Unit A removes the dormant
protection-sleep status and updates both ends to strict v3 on the same socket.
Only `status` is accepted, with no additional arguments, v1/v2 support or
negotiation. Update web and runtime together. A mixed-version pair cannot read
live panel status, but saved settings remain usable. The listener handles one client at a time with
100 ms receive/send bounds. Oversized/malformed/unauthorized packets are rejected;
clients should use a bounded timeout and treat absent socket, timeout or disconnect
as unavailable. Responses fit one packet of at most 1024 bytes:
`version`, `outcome` (`accepted|unavailable|rejected|cleanup_failed`) and `status`.
Status contains configured/lifecycle/backend, operating and desired intent
(the same schedule decision), physical/signal observation, evidence, fixed
reason and signal-sleep ownership. `intentional_signal_sleep` is always JSON `true` or `false` when
configured, including startup, wake delay and degraded status.
No selectors, serials, tool output, environment or schedule data leave
the runtime. Accepted means status read, not confirmed physical transition;
read status to observe convergence. Signal-only evidence always leaves physical
state unknown. On joined startup the operating and desired intent fields can be
null while the runtime waits for or adopts its first schedule decision.

Normal service shutdown stops
requests, joins the panel owner, then continues catalog cleanup without requesting
on/off. Panel unavailability degrades locally. Cleanup uncertainty stops the host
and returns nonzero for supervisor recovery. The control plane is independently
restartable.

Signal selection reuses #63 inside the existing panel pass without mode reapply.
The selected output survives intentional off. The #124 output monitor and signal
backend share one non-reentrant `DisplayMutationGuard`: acquire in cancellable
slices of at most 50 ms, then recheck `intentional_signal_sleep` before any
reconciliation. Signal holds that guard through every bounded wlopm operation
and readback; CEC/DDC remain outside it. A pass already in progress finishes
before signal off; a waiting pass skips until retained sleep/wake authority clears.
This also applies when the panel finds signal already off. A backend setting
change does not relinquish an unresolved Signal handoff. Ordinary output
reconciliation resumes after verified Signal ON and the configured readiness delay.
If startup is Active and Signal is definitively unavailable, saving another
explicit backend can recover without a restart, provided Signal has not observed
OFF, attempted a command, or acquired sleep/wake or uncertain authority.
Playback remains held until the replacement verifies Active.
Failed or cancelled wake readback restarts the delay at the next verified ON.
Neither poll waits, DB work nor wake delays hold the guard.

Startup reserves panel control and starts the coordinator before the monitor.
Shutdown sets shared cancellation, stops control requests and joins the monitor,
panel and catalog within existing bounds. Missing session, no display and ordinary
tool degradation are nonfatal; uncertain output-tool cleanup stops the runtime
with nonzero exit rather than replacing the owner. In-process
`host.display_status` retains the last immutable #63 snapshot (initially `None`);
`host.output_monitor_status` separately reports fixed suspension without rewriting
that snapshot as on/off/ready. No new status IPC, renderer or labwc configuration
is introduced. Wlopm changes power without requiring a mode reapply.
[Live scheduling](runtime.md#weekly-schedule-and-temporary-overrides) joins the
existing playback and panel owners. #116 still owns scheduled power and
screensaver evidence on actual hardware. Unit A software checks make no physical
standby/wake or Raspberry Pi support claim.

## Display settings and status

Open authenticated **Display** to save the backend, wake delay (0–30 seconds), and
maximum static dwell (300–14400 seconds) together. Invalid input preserves the
previous complete policy. Runtime/socket unavailability does not prevent saving.
Automatic tries usable CEC -> DDC/CI -> signal capabilities in fixed order;
all explicit choices are strict. Radio changes only preview a draft. Save the
complete policy and compare the saved mode with the last policy read and the
applied mode. Automatic shows the actual capability selected when available.
Uncertain command authority never permits stacking another backend. Device selectors
and permissions remain trusted host provisioning, outside this form.

For direct HDMI-CEC, on a Sleep → Active transition with an established route, PostcardScene
attempts directed Image View On before querying power, even after an On reply
or no reply. Only a definitely unsent wake can retry on the same validated route
in a later bounded pass. Failed or uncertain transmission keeps wake degraded
even if the TV reports On, with no replay or fallback during that Active interval.

After a verified transmission, playback still waits for a fresh CEC On reply
and the configured wake delay. Active readiness is checked again at playback
release, without clearing Pause. Startup in Active or a transition without an
established CEC route uses normal status-driven behavior. An On observation
that requires no wake attempt incurs no wake delay.

After a completed wake, a later Off report can trigger normal CEC recovery. A
later scheduled Sleep can still send directed Standby on the established usable
route if it remains valid but the TV has stopped answering power queries.

Maximum static dwell is separate from Scene/Sequence duration. Playback rereads
the saved setting within 15 seconds while static content or the saver is in use.
A save sends no runtime command.

**Live panel status** is a page-load snapshot; use **Refresh live status** for a new
bounded read. The runtime's configured/selected backend may lag saved policy.
Before joined startup adopts a schedule decision, operating intent shows
**Waiting for the first schedule decision**.
**CEC-reported power state** reflects what the TV reported, not independent
physical confirmation. A TV can report On while visibly in standby. **Physical
state confirmed** reflects DDC/CI readback. Signal output on/off leaves physical
panel state unknown. Unknown/degraded status never proves standby, and blank
playback is not power evidence. Unavailable/not-configured runtime, malformed
responses and socket failures show **Runtime panel status unavailable**, without
local paths or raw errors.

Use the existing [Schedule overrides](runtime.md#weekly-schedule-and-temporary-overrides) for manual
**Sleep** or **Keep active**. They obey the same playback and power ordering as
the weekly schedule. **Keep active** does not change what playback presents.
Display has no transient test actions. See the [Pi 5 / LG panel record](../evidence/116-pi-panel-and-saver.md)
for the tested modes, timing and installation permissions.

### Compatibility wake

Choose **HDMI signal + CEC wake** only if your TV ignores direct standby, sleeps
after losing signal and needs directed wake. First [enroll managed CEC](installation.md#enroll-managed-hdmi-cec-221)
on the selected HDMI connector. Sleep retires playback, sound and controls,
then turns off HDMI. Expect No Signal. The TV may stay lit indefinitely.
PostcardScene sends no Standby and sets no timer.

Active restores HDMI before one directed Image View On. Playback release
requires verified transmission, fresh CEC On, current HDMI On and the wake
delay. Pause remains in effect. The signal and CEC readings are separate.
Neither confirms what you see. Changing the saved mode during Sleep leaves
the applied mode responsible through wake, even after a runtime restart or
host reboot. The saved mode can differ from the applied mode during recovery.

### Troubleshoot panel status

Use **Refresh live status** after the runtime has had time to reevaluate.
If the runtime is unavailable, check the installed runtime service first.
If CEC is unknown or degraded, check the HDMI connection, TV CEC settings,
trusted connector and runtime device permissions. Enrolled hosts let the kernel
reclaim first after loss, then retry only an unclaimed route with backoff capped
at 60 seconds. A zero address mask is not a wake attempt. Do not
manually set a role while the runtime owns CEC. DDC/CI needs I2C access and VCP D6.
Verify standby at the panel. A claim, CEC reply or ACK does not prove it.

The LG 32LE5300 ignored directed CEC Standby in the managed test. In the
one-minute **Signal only** cycle, HDMI returned before the TV entered standby.
In a separate test, the TV entered its own standby after about 16 minutes without
signal. HDMI alone did not wake it, but a separate directed CEC Image View On
probe did. After overnight Sleep, HDMI can return while the screen stays dark.
See the [LG hardware guidance](../display-hardware.md#qualification-status).

On the original 2026-12-06 Pi/LG candidate, a ddcutil discovery diagnostic blocked
Automatic from reaching Signal. [#215](https://github.com/stef-k/PostcardScene/issues/215) / [PR #219](https://github.com/stef-k/PostcardScene/pull/219)
fixed that parser defect and physically retested Automatic startup in Sleep.
On this LG, [#217](https://github.com/stef-k/PostcardScene/issues/217) demonstrated
scheduled directed CEC wake. Direct CEC Standby failed, so CEC alone did not
qualify the full sleep/wake cycle.
For **HDMI signal + CEC wake**, check enrollment if status says **not configured**.
A recovering route can take several polls. An uncertain wake cannot be repeated
in the same Active interval. **Awaiting sleep** means the runtime lacks a new
transition, including after restart in Active. Use Schedule to enter Sleep,
verify Signal Off and ready, then return to Active. Restarting or refreshing
cannot supply missing wake evidence. An interruption during an HDMI status
check can also leave this hold in place, even if HDMI stayed On.

To leave this mode without managed CEC, save **HDMI signal only**. If the
runtime already took responsibility for Sleep or wake, use Schedule to enter
Sleep, refresh status until Signal is Off and ready, then return to Active.
Leave Signal only selected through the wake delay. This restores HDMI without
sending CEC power commands. The TV may still need its remote. If Signal
cannot be verified, repair the output first. Saving Automatic, CEC or DDC/CI
cannot bypass this hold. Before any such responsibility, an explicit working
backend can replace unavailable Signal directly.

Restoring a backup keeps any outstanding hold recorded in it. An older
backup cannot account for commands sent after capture. Check the actual TV
and the host's local enrollment before resuming scheduled operation.

On the [tested Pi 5 / LG 32LE5300](../evidence/116-pi-panel-and-saver.md#integrated-schedule-and-wake),
**HDMI signal + CEC wake** worked with an eight-second delay. Allow about
15 minutes for this TV to enter its own standby. Automatic remains the
default and never selects this combination.

## Utility screensaver (#115)

The utility screensaver is a precaution against prolonged static exposure, not a
guarantee against burn-in or a manufacturer-rated limit. [Issue #115](https://github.com/stef-k/PostcardScene/issues/115)
retains the **1800-second (30-minute)** default and inclusive integer range
of **300–14400 seconds (5 minutes to 4 hours)**. There is no Off setting in V0.
Existing saved values stay unchanged without a migration. Four hours is still
a limit, not a disable switch.

When eligible static content has stayed unchanged for the configured duration,
running playback tries to show different content first. If it cannot, or if
playback is paused at expiry, the existing SceneCanvas shows a dim clock, date and
weekday moving slowly on black. Repeating the same content does
not restart its age. Healthy running video keeps its normal playback behavior.

The clock and date use the application timezone, including daylight saving
changes. Text scales with the display and stays inside a 7% margin. V0 has
no language or region preference, so the saver always uses British English
(`en-GB`) and a 24-hour clock, even when the host uses a different locale.

While a web page's static interval is active, automatic progression and
Previous/Next skip candidates with the same configured URL, even before the
limit is near. The player does not reload the page for a skipped occurrence.
It looks for another eligible item in the requested direction. A different
URL may show part of its page while loading. The player updates history and
starts that page's static timer only when it is ready. A timeout or load
failure adds nothing to history and does not replace the last ready item
held for recovery.

A repeat of the same single image, portrait pair or paused video frame has
to be fully ready and safe to show before its original cutoff, even early
in the interval. Neither member of a pair appears on its own. A repeat that
fails or misses the cutoff does not change history or restart the timer.

The same screen covers an unavailable selected presentation, including a
mounted media outage. Time spent waiting still counts toward the old content's
static limit. On recovery, running playback tries different eligible content
first and falls back to the unexpired retained item only if no different item
can be shown in that bounded pass. While paused, only the unexpired retained
item is considered. The same cutoff applies to restoring retained media.
If the browser exits during running playback and no alternative succeeds,
the player can reload the same eligible page before its original cutoff.
The page may appear while loading. Failed loads return to the clock or safe
black and retry with backoff. Paused playback never automatically reloads
the same URL. If new files are not indexed, request
[catalog refresh](../sources.md) as usual. **None / Idle** stays black by choice.

On the saver, click or touch the bottom-edge hotspot to try to reveal the
held content without changing Pause. Hover alone cannot exit the saver or
reset the static interval, even if the hotspot reappears under the pointer
when the controls hide. Use the [on-screen controls](../composition.md#local-playback-controls)
to navigate or toggle Pause. A successful deliberate reveal can start a new
static interval. Ordinary playback still reveals controls on pointer-enter.

Scheduled Sleep still retires visible output and silences media before
requesting panel sleep. The saver never requests power; working power status is not a
prerequisite for the saver while standalone playback is active. The
[reference native 1080p run](../evidence/116-pi-panel-and-saver.md#native-static-presentation)
confirmed local exit and Pause retention. The [full motion check](../evidence/116-pi-panel-and-saver.md#native-motion-check)
confirmed readable time, weekday and date moving smoothly within the screen margins.
