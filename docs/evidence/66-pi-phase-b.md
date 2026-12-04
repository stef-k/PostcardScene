# Installed Pi 5 graphics qualification (#66 Phase B)

**Result: PASS for the required V0 graphics baseline on the reference Pi.**
Native 1080p boot and hotplug, the GTK overlay above both browser contexts,
local input through the real compositor, V3D rendering, device access and
lightweight viability passed. Physical keyboard, mouse and touchscreen
compatibility is optional for V0 and remains **NOT TESTED**.

## Exact reference

The 2026-12-04 UTC run used the installed
[PostcardScene 0.1.0.dev4 release][dev4], source
`354ad55b87f66ea4bb8a24cce5a88d15d38e33a1`. The installed wheel's SHA-256
`1dabf889e0d0b947af06a26311ad36c39497d4f1fef9af9f024b71fe30624315`
matched the published asset. The packaged runtime used managed playback
with its normal private profiles and services. No host package, application
payload, unit, compositor config or browser flag was changed.

| Component | Observed |
| --- | --- |
| Host and OS | Raspberry Pi 5 Model B Rev 1.0, 8 GB, Ubuntu Server 26.04.1 LTS (Resolute), ARM64/aarch64, kernel `7.0.0-1024-raspi` |
| Browser | Native Google Chrome `158.0.8127.107`, signed Stable APT package `google-chrome-stable:arm64` `158.0.8127.107-1`, launcher `/opt/google/chrome/google-chrome` |
| Graphics and seat | labwc `0.9.3-1`, wlroots `0.19.2-1`, libwayland-client `1.24.0-2`, wlr-randr `0.4.1-1build1`, libseat `0.9.2-2`, systemd/logind `259.9-0ubuntu0.1`; dedicated non-root PAM/logind seat0/tty1 |
| Overlay | GTK3 `3.24.52-0ubuntu1`, gtk-layer-shell `0.10.0-1` |
| Physical output | LG TV (EDID manufacturer/product `GSM/0001`), HDMI-A-2, 1920×1080 at 60.000 Hz, scale 1, position 0,0, normal transform |

| Platform | Phase B scope |
| --- | --- |
| Ubuntu Server 26.04.1 ARM64 / Pi 5 | **PASS** for the measured 1080p graphics baseline below. Physical input peripherals are **NOT TESTED**. |
| Ubuntu 24.04, Raspberry Pi OS, other Pi models | **NOT TESTED.** No additional platform support inferred. |
| Native 4K HDMI and panel standby/wake | **NOT TESTED.** Separate #194 and #10 scope. No output cap or mode-policy change. |

## Acceptance evidence

| Criterion | Result and evidence |
| --- | --- |
| Native target, safe boot and ready session | **PASS.** Both DRM HDMI connectors were disconnected before reboot and still disconnected at 10:07:59. The new boot started all three installed services, no display manager, and a non-root labwc session on seat0/tty1. The #62 probe reported `ready` and #63 reported `no_display`. First connect produced black at Idle, then the existing mixed demo played after selection. The maintainer observed both at the TV. |
| 1080p mode, output policy and logical viewport | **PASS.** Current and desired wlr-randr timings agreed at 1920×1080/60.000 Hz throughout the connected samples. At the same mode, DRM reported default colorspace, no HDR metadata and VRR disabled. Live Chrome reported 1920×1080 CSS pixels and DPR 1 in both contexts. The maintainer saw the trusted portrait pair. Reuse the [#93 installed-browser viewport and frame evidence](93-browser-decision.md) for layout without a resolution-specific profile. |
| Two live unplug/reconnect cycles | **PASS.** The maintainer physically disconnected HDMI twice during the existing demo and saw black or No Signal both times. Read-only checks observed `no_display` at 10:09:29 and 10:10:43, then enabled HDMI-A-2 with the same current and desired 1080p mode at 10:10:13 and 10:11:18. Content returned unaided on both reconnects. Boot identity and labwc/runtime PIDs stayed unchanged with zero service restarts. |
| Native trusted/isolated Chrome, lifecycle and frame retention | **PASS (reused).** [#93](93-browser-decision.md) proves physical native-Wayland viewport and decoded frame retention after helper exit in the isolated installed-browser probe. Its dev4 managed run separately proves private profiles, loopback-only CDP, renderer sandbox, isolated web output, black fallback, retirement and recovery. This run confirmed the same installed dev4/native package, visible trusted and web output, and the fixed black page at final Idle. It did not repeat the induced crash or helper-retention campaigns. Historical [Snap Phase A](66-pi-phase-a.md) is not native Chrome evidence. |
| Overlay show and hide | **PASS.** On the TV the maintainer saw Previous/Play/Next above the trusted portraits and separately above the isolated web page. The strip disappeared on both with the underlying content still visible. The installed local emitter sent bounded activity to show it and the normal inactivity timeout hid it. |
| Hidden-panel input and virtual keyboard/pointer | **PASS at the native compositor seam.** Disposable Wayland virtual input drove the actual labwc seat, not CDP input injection. At the same point in the former panel area (960,1044), each Chrome page received a pointerdown and click when hidden, neither while shown, and both again after auto-hide. The intentionally separate 8-pixel edge hotspot is not part of this pass-through claim. Virtual Left/Right exercised the packaged compositor binding and private emitter across the trusted/web transition. Virtual clicks on GTK Next advanced from web to the return image and from the return image to the portrait pair. |
| Physical keyboard, mouse and touchscreen (optional) | **NOT TESTED.** The operator had no keyboard or mouse available for the Pi and no touchscreen was identified. Virtual seat input does not establish physical peripheral compatibility. |
| GPU/V3D rendering | **PASS.** The actual managed browser reported hardware GPU compositing and rasterization in both contexts, with `ANGLE (Broadcom, V3D 7.1.7.0, OpenGL ES 3.1 Mesa 26.0.8-1ubuntu0.3)`. The non-root GPU process held `/dev/dri/renderD128`. Chrome reported its GPU process as unsandboxed, consistent with the sampled GPU process having no seccomp filter and no sandbox-disabling launch option. Sampled renderer processes separately had nested PID namespaces, `NoNewPrivs=1` and `Seccomp=2`. |
| Decode and HDMI audio | **PASS (reused for the qualified software paths).** [#76](76-pi-video.md) records software video decode and the appliance UID's HDMI-A-2 PCM route, audible TV output and retirement. Chrome's GPU feature list is not proof of hardware decode. Hardware decode was **NOT TESTED** here. No codec or audio matrix was repeated. |
| Non-root device access and diagnostics | **PASS.** The compositor held KMS `card1`, `renderD128` and seat input event FDs. The runtime UID had read/write access to the render node, the HDMI-A-2 PCM and a V4L2 node. That last check proves permissions, not decode. The runtime-owned input socket was mode 0600. The separate web UID could not read the render node or HDMI PCM. Installed doctor release, identity, services and Wayland permission checks were ready. Its root graphics row correctly reported `capability_unavailable`; the same check as the runtime UID returned `software_ready`. The [seat provisioning guide](../operations/display.md#linux-graphical-session-62) distinguishes the tested PAM/logind path from the seatd alternative. |
| Lightweight resource viability | **PASS.** During a 10 s static portrait interval, the runtime cgroup used about 0.9% of one CPU core and labwc was below the sample's 0.1% resolution. Runtime was 618 MiB with a 696 MiB boot-session peak. Sample RSS was about 306 MiB for the Chrome leader, 144 MiB for GPU, 79–129 MiB per sampled renderer, 61 MiB for GTK and 104 MiB for labwc. RSS includes shared pages and is not additive. No swap was configured or used and no recurring compositor/browser/GPU crash appeared. Temperature was about 49°C. The kernel logged one brief undervoltage at 10:08:20, normalized two seconds later, with no active throttle in the later samples. This is a spot check, not a soak or power-supply qualification. |

The virtual input probes used the appliance's private Wayland socket and
standard [virtual pointer][pointer] and [virtual keyboard][keyboard]
protocols. Temporary browser listeners only recorded hit delivery and
prevented the test clicks from activating page actions. They were removed.
The short-lived probes left no files or virtual devices behind.

## Independent review

The review of `e31347c` matched the Pi's wheel digest to the release asset
and checked the native run transcript against that release's production
input code. The disposable clients bound `wl_seat` on the installed labwc
socket. Keyboard events traversed the packaged Left/Right binding, fixed
emitter and private input socket. Pointer events went through compositor hit
testing to GTK or Chrome. CDP only read diagnostics and installed or read back
temporary listeners. There was no CDP or DOM event injection.

The paused sequence changed content owners in response to Left/Right and
advanced on GTK Next over both browser contexts. At the same point outside
the edge hotspot, each page saw 2, 0 and 2 new events before show, while shown
and after auto-hide. These observations cover the production input mechanism
without requiring web-page cooperation. They do not cover the physical
device path or qualify the separate edge reveal gesture.

The labwc bindings, socket owner, GTK helper and common navigation path
remain applicable after #76. Its later audio/volume changes were not part of
this Phase B input run. The installed #93 browser evidence and #76 HDMI
audio observations retain their separate scopes.

## Final state

**PASS.** Restored the prior None/Idle selection and advanced the paused
step so the worker read it. The maintainer confirmed black on the connected
TV. The trusted owner retained only its fixed black page and the old isolated
web endpoint no longer listened. HDMI remained at 1080p and the installed
services continued without another reboot or service restart.

This record qualifies the tested graphics baseline, not an exact final V0
release candidate or another OS, Pi model or display configuration.

## Installed web scenes (#84)

The 2026-12-04 run reused the reference Pi 5, Ubuntu Server 26.04.1 ARM64,
native Chrome Stable `158.0.8127.107-1` and labwc above. DRM showed HDMI-A-2
connected. The LG was driven at 1920×1080/60 Hz and scale 1. Captures used
the native labwc output, not Chrome screenshots, a virtual display or a new
human panel inspection. [#93](93-browser-decision.md) remains the authority
for the managed browser and #31/#66 for the display baseline. This was not a
repeat of graphics, hotplug, audio or mixed-Sequence qualification.

The tested application source was main at
`da396e6c7d282902b02ce28d284b3889b57fade8`. A temporary wheel from that clean
checkout (SHA-256 `dc44d17653e73a98819d64acb24c98e044165582c421e09c5541f704847bc272`)
supplied the Python payload to the installed runtime service through a
temporary override. The installed venv, launcher, runtime UID, real Wayland
seat and managed profiles were retained. No release or host package was
replaced. A separate local production WSGI instance used a disposable
database, signing key and administrator. The administrator signed in normally
and saved CSRF-protected Sources, Widgets, Scenes and Sequences. The runtime
played `web_url → web_view → WebRenderer → UNTRUSTED_WEB` on the real output.
The original management service remained active and its account was not used.

| Case | Native observation |
| --- | --- |
| Public HTTPS and private LAN HTTP | Chrome displayed the public Example Domain page and a controlled private-IP HTTP page through the same kiosk context. The LAN page showed 1920×1080 CSS pixels at DPR 1. Both were legible in the native capture, although one writing system on the public page rendered missing-glyph boxes. Site layouts, fonts and other assets still depend on the page and host. |
| Replacement and HTTP status | A warmed kiosk navigated from one fixture document to another with a fresh request and unchanged browser owner. A fixture HTTP 503 with a loadable document rendered normally. There is no page-health inference from HTTP status. |
| Connection refused and untrusted TLS | Each failed replacement used the current owner, retired it, retried with a fresh one and retired that owner before another valid scene. Valid output was visible in about 3 s after each command. The deliberate self-signed certificate had a matching IP SAN but was untrusted. Chrome did not load it, the fixture received no HTTP request, and the host's default-trust check identified the self-signed certificate. No flags, trust overrides or certificate exceptions were used. |
| Attachment | The controlled download response was requested twice, with distinct owners. No fixture download was found in the runtime home. The valid next scene returned in about 3 s. |
| Browser killed during navigation | Killing the exact managed untrusted Chrome leader during a delayed response left black content beneath the transient controls. A different owner retried and displayed the target about 5.4 s after the kill. The next valid page displayed normally. |
| Hung response and cancellation | The stalled endpoint received exactly two requests about 16.1 s apart. The capture after controls hid was black at every pixel. After the second owner retired, the next valid page was visible 32.8 s after selection. In a separate automatic pending presentation, Next cancelled the stalled target without retry and showed a valid page in about 1.5 s. |

During the stall and after recovery the installed login and the authenticated
fixture control page both remained responsive. The retry counts above refer
to a single presentation, not future Scene/Sequence scheduling. The OS
cleanup-uncertainty branch was not faulted on the appliance. The focused
software checks cover retained cleanup authority and no retry in that case.

### Isolation, persistence and limits

The protected settings URL rendered the login form in the kiosk while the
separate administrator client opened that same URL with its authenticated
session. Switching from web to the trusted return image and back retired
the previous owner each time. The image used its own private profile and
local frame authority, and its temporary frame listener did not remain
available. The fixture cookie was found only in the untrusted profile.
No browser was navigated manually or via the inspection probe. The probe
read local target metadata and process ownership only. Service diagnostics
contained no fixture URL marker, session-cookie name or CDP path. The
focused software checks retain scheme/userinfo validation and download
policy coverage under #64/#82.

The LAN origin's ordinary cookie and local storage survived the managed
browser replacement and a second fresh untrusted owner using the same profile.
The first switch about 15 s after seeding lost the not-yet-durable fixture
cookie. Seeding again and allowing about 45 s before switching preserved it.
That observation is not a guaranteed Chrome flush time.
Profiles remain replaceable and outside backup/restore. There is no
third-party login provisioning, credential injection or portable session.

A 10 s static LAN sample used about 1% of one CPU core and 315 MiB at sample
start falling to 314 MiB at end for the entire runtime cgroup. SoC temperature
was about 46 °C. These are spot checks, not a soak or resource ceiling.
The supported web claim is limited to this Ubuntu/Pi/Chrome 1080p reference.
No Raspberry Pi OS, other Pi model, native 4K HDMI (#194), arbitrary
authenticated site, panel protection (#10), full mixed-Sequence runtime (#94)
or final security audit (#29) is qualified here.

The temporary runtime override, WSGI instance and test database were removed
after clearing the fixture cookie and local storage. The original installed
payload, database and configuration matched their pre-run hashes. Graphics
and production web invocations were unchanged. Runtime was restored to
None / Idle, production login returned 200, and all 2,073,600 pixels in the
final capture of the connected HDMI output were black.

[dev4]: https://github.com/stef-k/PostcardScene/releases/tag/v0.1.0.dev4
[pointer]: https://wayland.app/protocols/wlr-virtual-pointer-unstable-v1
[keyboard]: https://wayland.app/protocols/virtual-keyboard-unstable-v1
