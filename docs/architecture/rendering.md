# Rendering

Image delivery/presentation, video/audio, scene rendering, untrusted web content and live-update transport.

Read the [architecture entry point and map](../architecture.md) first. Together,
the overview and linked subsystem documents form the architecture authority.

Session, controller and surface ownership are in [Graphics and panel](graphics-and-panel.md); playback execution is in [Runtime and scheduling](runtime-and-scheduling.md).

## SceneCanvas (#189)

Use one durable Chromium HTML/CSS/JavaScript SceneCanvas across V0–V2. A
photograph or local `<video>` is an ordinary layer that can be a background
beneath another Widget. Layers share responsive regions, stacking order and
opacity in one page. V0's single-Widget Scene is the simplest instance of this
model, not a separate renderer. This decision adds neither a multi-Widget
schema nor a V1 editor or provider.

Labwc owns the display session, not Widget layout. GTK layer-shell remains
outside the Canvas for transient appliance controls only. Untrusted URL Scenes
remain isolated top-level presentations in a different process/profile, not
iframes in the trusted Canvas. The supervisor retires the prior owner before
switching. This is a trust boundary, not a second composition engine.

#58 adds the trusted image adapter to the common path. It preserves #56
selection and grouping and #57 decode readiness, frame retention and responsive
fit. #93 adds the trusted video layer and one RuntimeHost presenter for images,
video and isolated URL Scenes. A standalone mpv window is comparison evidence
only, not a product fallback or an installer/runtime requirement for SceneCanvas.

The [Pi evidence](../evidence/189-pi-scenecanvas.md) demonstrates real DOM
composition with short 1080p samples and records why neither 4K decoder probes
nor alternate engines justify replacing that foundation. The installed Ubuntu/Pi
1080p prerequisite in #66 unlocks #58/#93 while #66/#31 stay open for mandatory
physical 1080p graphics evidence. #76 qualifies video after #93, independently
of native 4K HDMI, whose physical qualification is deferred to #194.

## System utility presentation (#115)

The existing trusted SceneCanvas serves the bundled clock/date document
as a local data document under the single shared surface owner. It needs no
media delivery helper. Updating the timezone does not remap the clock. It is neither a stored Scene/Widget
nor a third-party Web Scene. Reuse trusted navigation/readiness, cancellation,
blanking and verified retirement. Never leave video/audio or an isolated web
owner running behind the saver. A failing Canvas degrades to safe black and
ordinary recovery, not another browser owner or a power command.

Show local hour/minute, date and weekday in the configured application IANA
timezone, including date rollover and DST. Use the local system clock, packaged
assets and fonts. The clock needs no network. Optional [Weather](weather.md#utility-presentation) uses only a local runtime snapshot and moves with the clock. Use a black background and a
small, comfortably readable, muted information group. Keep the whole group
within safe insets of the active logical viewport, including after reflow.
Move smoothly around the safe regions on a continuous loop, taking at least
one minute between regions. No jumps in steady state, rapid bounce, blinking,
fixed bright marks, seconds display or ornamental animation. Icons, if used,
follow the same dim treatment and move with the group. Motion and clock updates
belong to the document, not a runtime render loop.

Future Weather and Calendar support should reuse their ordinary presentation
components and cached data providers inside this system-owned presentation.
Missing or unusably stale optional data must not replace or obscure the clock
and date. V0 adds no registry, widget schema, provider, credentials, or cache.

## Image behavior

### Image Widget semantics and selection (#56)

`postcardscene.image_selection` is the ordinary-Python, DB-only semantic seam for
`image` and `portrait_image_pair`. `validate_image_configuration` accepts an object
with only optional `fit`: `{}` normalizes to `{"fit": "contain"}`, and the only
values are `contain` and `cover`. Other keys/values are rejected. Generic domain
JSON validation remains structural. Presentation uses a fixed neutral black
background and centered object position: contain preserves the whole image with
unused black area; cover fills the region with centered cropping. Widget JSON
contains no duration, transition, selection/shuffle/history, crop coordinates,
color-profile or panel-safety configuration.

`resolve_image_context(session, widget_id)` requires an existing enabled image
Widget referencing an existing enabled `local_directory` or `mounted_directory`
Source. Invalid contexts raise `ImageSelectionError` without catalog mutation.
Within the caller's short transaction, `get_selected_image` looks up canonical
`(source_id, relative_path)` under that Widget, returning `None` for absent,
mismatched or ineligible media. `list_selected_images` returns an immutable page
plus its last row ID as continuation, or `((), None)` at exhaustion. Both queries
resolve context on each call. Only same-Source images with metadata `ready`,
positive presentation dimensions and a normalized portrait/landscape/square
orientation are eligible; video and pending/error metadata are excluded.

Pages accept 1–500 items and a nonnegative `after_id`. The existing
Source/type/orientation index supports three bounded orientation queries; merging
at most three pages avoids sorting a whole remaining Source catalog. Row IDs are
only keyset continuation details, never media identity or playback ordering.
For #236 the same context filters both lookup and paging by the Widget’s
exact names before applying limits. #244 uses a Widget-scoped SQL subquery
over `widget_photo` so paging needs no per-name parameters and an empty
explicit set never broadens playback. Only whole-source mode omits this filter.
The presenter repeats the lookup for every member, including both halves of
a historical pair, before accepting a frame.

Frozen `SelectedImage` records contain only Source ID, canonical relative path,
expected `size_bytes`/`mtime_ns`, presentation width/height and normalized
orientation. Frozen `ImageFrame` records hold one or two selected images plus
normalized fit. Neither retains an ORM object/session, absolute path, bytes,
Scene identity or playback state. Later file delivery must re-resolve current
Source authority and recheck freshness when opening; a snapshot grants no lasting
filesystem authority. Selection performs no storage probe, scan, read or decode.

Catalog/Pillow metadata readiness is **not proof of Chromium format support**.
There is no browser-format extension filter in selection. #57 owns browser
readiness/decode-failure handling, #58 integrates that result with the real #31
controller, and #59 owns the physically evidenced format/color/quality matrix.
An eligible image may fail browser decoding safely without catalog deletion.

### Automatic portrait grouping and runtime ownership

`build_image_frame(widget_kind, fit, first, lookahead=None)` returns
`(frame, consumed_count)`. The caller supplies already-selected candidates in its
own runtime order. Ordinary `image` always consumes one. `portrait_image_pair`
pairs only two distinct canonical identities with portrait orientation and
consumes two; otherwise it presents the first singly and consumes one. Landscape,
square and final unpaired portraits remain visible. Duplicate identity never
pairs, even when freshness differs. Lookahead remains caller-owned and unconsumed
on single fallback. There are no aspect-ratio heuristics or image-owned iterator,
push-back buffer, cursor, shuffle or history.

#8 defines consecutive candidates through its ordered/shuffled stream and advances
by the consumption count. It owns display-step history, dwell execution,
Previous/Next, Play/Pause and common auto-hiding controls. Scene duration and
Sequence overrides remain #19/#20 configuration. Shared transitions remain #8;
#57 may use a simple fixed image-local fade without another Widget option.
#115 owns the static presentation precaution, including while paused.

### Trusted image frame delivery (#57)

`capture_image_source(session, frame)` captures a frozen DB-only `ImageSource`
for a validated one/two-image `ImageFrame` and one enabled filesystem Source.
Capture immediately before `start_image_frame(frame, source, policy)`; the snapshot
is short-lived launch authority, not a live subscription to Source edits. No ORM
object or Source-path I/O crosses into the parent delivery operation.

Each frame owns one disposable `spawn` helper bound to `127.0.0.1` on an ephemeral
port. Its unpredictable token authorizes only the fixed page, asset `0` (and `1`
for a pair), and empty ready/failed POSTs. Exact routes, Host/origin checks and
hashed-inline CSP restrict browser authority; there is no general media API,
Flask service, `file:` access, persistent cache or playback-control surface.

All local/mounted Source access occurs inside the helper. `open_image_item`
rechecks #22 authority, pins directories with descriptor-relative no-follow opens,
rejects special files, and compares opened size/mtime to selection before serving.
Mounted access also reuses #24's deepest NFS/NFS4/CIFS mount guard and checks the
opened descriptor's mount identity to refuse local mountpoint fallthrough.
Original compressed/profile bytes stream from that descriptor in bounded 64 KiB
chunks with HTTP backpressure, without Pillow decoding or conversion.

The fixed black, centered HTML page uses one viewport image or two equal vertical
columns, `object-fit: contain|cover`, and `image-orientation: from-image`. It waits
for all image decodes before asserting ready, or asserts failed on load/decode
failure. The first valid terminal callback wins; byte transfer alone is not ready.
`handle.wait_ready()` consumes the closed progress/terminal protocol and reaps the
helper. Always close the handle (or use it as a context manager). Startup and
waiting enforce a trusted finite positive lack-of-progress timeout and prompt
caller cancellation. Close uses bounded terminate/join/kill/join; Linux
uninterruptible kernel sleep can still prevent timely final reaping.

`ImageDeliveryError.reason` distinguishes invalid context, unsafe/stale item,
unavailable Source, timeout, helper/protocol failure, presentation failure and
cancellation without raw diagnostics or catalog mutation. #8 owns skip/fallback
and global controls. #58 consumes the protocol below; #59 owns actual
format/color/quality evidence.

### Trusted image renderer (#58)

`ImageRenderer(surfaces).show(frame, source, policy, cancelled=...)` borrows
the trusted Chromium owner from #65. It blanks previous content, starts the
#57 helper and navigates to that helper's exact tokenized URL. The trusted
document checkpoint is DOMContentLoaded, not the full subresource load. The
adapter then waits for #57's actual browser decode assertion with a
lack-of-progress bound while checking the live browser target. After readiness
it reaps the helper and confirms the same browser page remains current. Success
returns an immutable `ImagePresentation` and leaves the decoded page visible.

The adapter exposes typed delivery or browser failures without paths or tokens.
Queued failure or EOF can explain a failed navigation when a helper has exited.
An asset disconnect triggers a browser check rather than counting as a decode
assertion. A failed replacement retires to compositor black. If the browser or
a pending helper cannot be reaped, #65 retains the owner and blocks replacement
across content classes until retirement is confirmed. Cleanup does not mask the
original failure. Clear blanks just the trusted Canvas, and stop retires its
browser and delivery idempotently. The
[C1 presenter](runtime-and-scheduling.md#image-and-web-presenter-93-c1)
serializes these synchronous calls with isolated web playback outside DB
transactions. C2 adds the video layer below and C3 wires managed activation.

### Presentation and quality boundaries

Images use the same Chromium SceneCanvas as video. #57 implements trusted
disposable image delivery and its HTML/CSS frame. #31 owns the production session,
Chromium supervision and common overlay/input. #58 adapts the frame to that
controller and keeps #56 responsible for selection, not rendering.

Image presentation must respect EXIF orientation, preserve original bytes/profile
data and useful 1080p/4K quality without ordinary recompression, and bound
malformed, huge, unreachable or unsupported-image load/decode failures.
[#59](../evidence/59-pi-images.md) qualifies the reference photo path and
records the [operator compatibility limits](../composition.md#image-compatibility).
Chromium and the display stack own color management. Application code does not
strip or replace ICC profiles, and a decoded image is not a calibration result.

## Video and audio behavior

Issue #71 implements `postcardscene.video_selection`, an ordinary-Python,
DB-only semantic/query seam. Generic `domain.create_widget` JSON validation stays
structural. `validate_video_configuration` accepts only kind `video` and an object
with optional `audio_enabled` (real boolean, default `false`) and `volume`
(integer 0–100, default 50; booleans rejected). Unknown keys are invalid. Volume
may remain configured while audio is disabled without implying sound. Mute is
transient active-player state; intended audio-device selection is a trusted
host/runtime concern, not Widget JSON. Duration, seek increments, codec/hwdec
policy, Scene dwell, Sequence state and panel safety are not Widget options.

`resolve_video_context` requires an enabled video Widget referencing an existing
enabled local or mounted filesystem Source. `get_selected_video` looks up canonical
`(source_id, relative_path)` identity; `list_selected_videos` returns a tuple of
snapshots and a row-ID keyset continuation, with default 100 and maximum 500 items.
Both use the common catalog, exclude other Sources and non-video items, and need
no image metadata or `duration_ms`. Missing/disabled/invalid context raises
`VideoSelectionError`; absent/ineligible media returns `None`. Malformed paths
retain the shared filesystem validator's typed `InvalidSource` error; pagination
bounds raise `ValueError` as in the catalog.

Immutable `SelectedVideo` carries only `source_id`, canonical `relative_path`,
nonnegative integer `size_bytes` and integer `mtime_ns` (including pre-epoch values).
It carries no ORM/session, absolute path, file descriptor, bytes or playback state.
Selection does no filesystem scan/open, reconciliation, decoder probe or catalog
mutation. #72 revalidates and pins current file authority as described below.
Catalog video classification identifies candidates, not actual browser/container/codec
support; unsupported media remains catalog knowledge. Progress/duration comes
from the active player without catalog-wide duration indexing.

#8 owns order/shuffle/history, Previous/Next, global Play/Pause and transport UI;
row-ID pagination here defines none of those behaviors. #72 owns file authority.
#73–#75 inform active-player controls and audio. End-user playback is not
implemented by #71. Physical claims remain gated by #66/#76.

### Setup playback (#247)

The setup browser plays the selected recording in a native HTML video
element. Keep this independent of SceneCanvas, its private endpoints and
presentation audio. Reuse the pinned file authority below for
[authenticated streaming](control-plane-and-security.md#individual-video-preview-247).
Stop and replacement must release the media source and cancel pending reads.

### Pinned video file authority (#72)

Call `video_file.capture_video_source(session, selected)` in a short transaction
immediately before opening; it revalidates the current enabled filesystem Source
and copies its identity/configuration without storage I/O. End the transaction,
then use `with open_video_item(selected, source, policy) as fd:`.
The immutable #71 selection is freshness state, not file authority. Capture is
point-in-time; callers must recapture for every new pin after Source changes.

The context yields one borrowed read-only, non-inheritable-by-default integer FD.
It checks Source identity, canonical relative path, trusted PathPolicy authority,
recursive policy, no-follow descendants and regular-file size/mtime freshness.
The existing image stream API retains the same shared opener and mount checks.
Rename/replacement after pin cannot redirect the FD; in-place writes by an external
owner are not prevented, and equal-size/equal-mtime content changes cannot be
distinguished by the catalog freshness contract. Original media remains
external/unowned and is never copied into PostcardScene.

Mounted opens run entirely in a fresh spawned helper, including path resolution,
open/fstat, current network coverage and the pinned FD's actual mount identity.
A private Unix socket transfers the already-open FD using SCM_RIGHTS, never a
pathname for later reopening. Progress resets the configurable ten-second default
idle timeout. Cancellation is polled during waiting. Every outcome closes socket
and partial FD copies and uses bounded terminate/join/kill/join cleanup; a kernel
task that resists reaping reports helper failure, preserving an existing primary
failure. No mount worker/service or fallback to local mountpoint content is added.
Local opens can also use this helper. The C2 presenter always isolates the
pin, so even local filesystem I/O does not hold the playback worker.

`VideoFileError.reason` is only `invalid`, `unavailable`, `timeout`,
`cancelled` or `helper`; diagnostics omit paths and raw OS/child details.
The FD is trusted player plumbing only: do not close the borrowed FD, publish it
in Flask/status, or persist it. The #73 controller duplicates this borrowed FD
during preparation, so the safe-open context can close independently. No player
is launched by #72, and physical NAS/codec/HDMI support remains unproven.

### Supervised video process (#73)

This section and the #74/#75 sections describe the completed mpv reference
implementation. Preserve its tested semantics, not its process/IPC design.
The [production video contract](#composable-video-contract) supersedes it.

`video_player.MpvController` consumes the same Wayland session and implements the
`ContentSurfaces` VIDEO owner contract. Construct the coordinator first, then
`prepare(fd)` with a borrowed #72 pinned descriptor. Preparation duplicates the
read-only regular-file FD; callers may then exit the safe-open context. Only one
prepared/active item is allowed. Stop clears preparation and is idempotent.

Every prepared item starts one fresh process with only the media and private
socketpair endpoint in `pass_fds`. Media uses `fd://N`; JSON IPC uses inherited
`--input-ipc-client=fd://N`, with no filesystem socket or network listener.
Launch argv is shell-free, native Wayland, fullscreen and borderless. Host config,
scripts, terminal/default input, OSC, external-file discovery and media references
are disabled. Audio follows the explicit #75 policy below. No playlist progression,
codec/hwdec selection or runtime scheduling is added.

Startup waits boundedly for `file-loaded` and a correlated fixed JSON handshake.
Messages are capped at 8 KiB and processing at 32 steps per poll. Unknown or invalid
protocol fails closed. `end-file` with reason `eof` after load means `ended`;
other endings, crash, timeout and cancellation produce fixed playback failures.
The serialized owner polls `status`/surface reconciliation regularly; there is no
background monitor or automatic retry. EOF reaps the child while retaining observable
`ended` state until owner retirement.
Stop closes parent FDs and sends bounded group TERM/KILL, retaining the child handle
and `cleanup_failed` if reaping fails. Replacement content remains blocked through
ContentSurfaces until cleanup succeeds. Launchers must retain descendants in their
process group; systemd remains the outer runtime-owner crash boundary.

### Active video transport (#74)

`MpvController.snapshot()` returns an immutable `PlaybackSnapshot`: lifecycle state,
fixed reason, cleanup marker, optional position/duration in seconds, seekability,
and absolute-seek capability. These are live private IPC properties, never catalog
`duration_ms` updates. Nonfinite, negative or missing numbers become `None`;
absolute seek requires seekability and a known positive duration. Unknown seekability
is false; an unavailable/malformed pause property fails the operation explicitly.

`pause()`/`resume()` set the actual pause boolean idempotently. `seek_relative(seconds)`
accepts finite signed deltas within ±3600 seconds; `seek_absolute(seconds)` requires
0 through the known duration inclusive. Booleans and nonnumeric values are rejected.
Out-of-range absolute targets are rejected, leaving future UI clamping to #8.
Both use mpv keyframe seek modes for ordinary playback and return a refreshed snapshot;
relative boundary behavior follows mpv, without editing-grade accuracy guarantees.

All operations share the controller lock and correlated private IPC owner. The
one-second default deadline covers each complete control operation, including lock
acquisition and snapshot refresh; callers may supply a finite timeout up to 60 seconds
and cancellation callback. Stop signals cancellation before acquiring the lock.
Timeout, cancellation and protocol/process failures during IPC retire the child through #73;
cancellation before lock acquisition sends nothing and leaves cleanup to the owner.
Retirement invalidates queued commands even if the controller is reused.
mpv command rejection raises `PlaybackError("command_failed")` without restarting.
Invalid seeks and unavailable capabilities also leave the player intact. Inactive
controls raise `not_active`, or `cancelled` after retirement; terminal snapshots remain
readable with unavailable progress/capabilities. No operation prepares another item.

Successfully loaded video has no maximum playback duration: it reaches real EOF
unless its owner retires or pauses it. These are #6 media capabilities beneath #8's
global Play/Pause. Previous/Next are #8 display-step navigation, never mpv playlist
commands. No UI/history or panel-safety policy is introduced.

### Active video audio (#75)

`prepare(fd, configuration=...)` consumes #71's validated video Widget JSON:
`audio_enabled=false`, integer `volume=50` by default, bounded 0–100. Disabled
players launch with `--audio=no` and never select an audio device. Enabled players
start unmuted with explicit initial volume, `--volume-max=100`, passthrough and
ReplayGain disabled; user config/scripts remain disabled. No normalization,
equalizer, dynamic-range processing or other advanced audio controls are added.

The controller's optional trusted `audio_device` constructor argument accepts
`None`/`auto` or one ASCII mpv `driver/device` value of at most 256 characters
(letters, digits and `_./:,=-`, no leading dash). It is a single shell-free
argument, never Widget JSON, a persistent setting, enumeration or a mixer command.
Explicit devices do not fall back to another real output: mpv's
`--audio-fallback-to-null=yes` preserves silent video on device-open failure.
Automatic selection permits mpv's normal output choice. Final HDMI/device policy
and physical support remain gated by #66/#76.

`PlaybackSnapshot.audio` is immutable: configured `enabled`, live `available`,
optional `muted`/bounded `volume`, fixed `reason`, and `device_policy` (`auto` or
`explicit`). Scalar selected-audio-track and current-output IPC properties establish
`no_track`, `device_unavailable` (including null output), or `ready`; readiness is
mpv output evidence, not proof that a physical speaker is audible. Missing output
means unavailable; malformed properties fail the bounded control operation.
Inactive/disabled/degraded audio exposes no mute/volume capability or raw device data.

`mute()`/`unmute()` set the actual boolean idempotently; `set_volume(value)` accepts
only integers 0–100, rejecting booleans and invalid values with `invalid_volume`.
These use #74's serialized deadline/cancellation/retirement boundary and refresh
live state. Unavailable audio raises `audio_unavailable`; inactive players follow
#74's `not_active`/`cancelled` contract. Adjustments write no database state and
never carry into another prepared video's initial policy.

Stop, failure, cancellation, EOF and content retirement close IPC and reap the
process group; successful mute is never the final silence authority. Failed cleanup
retains degraded ownership and reports `cleanup_failed`, not confirmed silence.
#8 must retire video before changing display steps; #10 must use this same stop
primitive for sleep/off. Neither runtime integration nor panel policy is added here.

### Composable video contract

Resolve the exact #71 catalog identity and use #72's fresh pinned read-only file
authority, including its bounded mounted-source seam. A runtime-owned,
presentation-scoped loopback endpoint serves only that asset via an unguessable
token and validated single HTTP byte ranges. The trusted page and video endpoint
share a private origin without cross-origin access for URL Scenes. The endpoint
reads from the pinned file, not a reopened path, and retires it with the layer.
Malformed or out-of-range requests must fail safely. No public media API,
broad `file:` access, persistent proxy, copy, transcoding or user conversion is
part of this design. Trusted page controls are narrow, not general CDP or
arbitrary DOM access.

C2 gives a disposable reader the #72 descriptor over a private Unix socket.
The reader serves only the fixed document and its relative media route. It
uses bounded-size positional reads, validates host and origin, rejects multiple,
malformed and unsatisfiable ranges, and emits no request logs, referrers or
cacheable responses. The playback worker never reads source bytes or joins a
blocked reader without a deadline.

Use real browser media state for readiness, progress, duration, EOF,
pause/resume and capability-aware seek. An audio clock or a successful HTTP
request does not prove a decoded video frame. A Chromium video-frame callback
acknowledges readiness while still paused. While playing, advancing decoded
frame timestamps prevent a stall timeout. Seek targets are bounded to the live
seekable timeline and a seek past the end lands just inside the last range.
Only the media element reports EOF. #89 owns dwell deadlines and progression.

The trusted Canvas launches browser-muted unless the operator chooses a
qualified native Raspberry Pi HDMI connector. With a selection, the trusted
Chrome launch uses the connector's explicit ALSA PCM and no PulseAudio server.
The untrusted browser is unchanged. No default sound sink, content-provided
route, or routing daemon participates. A failed open may leave Chrome decoding
audio silently, and decoded bytes do not prove an output.

The fixed video document starts muted. Only an opted-in Widget on an available
configured HDMI output arms audio, and only Play releases initial silence.
Expose mute and 0–100 volume only after the selected PCM belongs to the current
Chrome launch and the clip has a decoded audio track. Opening a video paused
must never send early samples. User mute and volume are transient and may be
adjusted during ordinary pause after the route has been verified. A lost
connector or competing owner disables audio for that presentation without
handing the stream to another real device.
An opted-in track starting at volume zero may raise its volume to try opening
the otherwise available route. This does not advertise an open PCM.

Closing or replacing a video retires the Chromium owner and the reader
including the token and pinned descriptor. The same rule applies at EOF,
failure, cancellation, suppression and shutdown. Cleanup uncertainty is fatal
to the presenter, not confirmation of silence. Only [verified rich
video removal](rich-scenes.md#video-retirement) permits the same
document to retain other layers after a local failure or loss of coverage.

#76's [compatibility boundary](../composition.md#video-compatibility) covers
H.264 High Profile in MP4 and VP9 Profile 0 in WebM at 1080p30 on the installed
Ubuntu 26.04.1/Pi 5 reference. Native 4K video, HEVC and hardware decode do not
inherit support. Unsupported, corrupt,
stalled or unavailable items are distinct bounded failures, not ordinary EOF.
Preserve original bytes and catalog rows. Retire the item and let #89
skip to eligible content or settle on safe black if none remains. Advertise
only qualified combinations and enable controls only for actual capabilities.

## Scene composition and rendering

### Viewport and resolution contract

PostcardScene-owned presentation is viewport-driven. The active logical browser/display viewport and each Scene region are the layout authority; `1920x1080` and `3840x2160` are reference viewport sizes, not fixed coordinate systems or separate layout profiles. Renderer adapters must not branch on those resolutions merely to calculate Scene geometry.

For V0 image presentation, a single image sizes against its current region and a portrait pair divides that current region into two equal vertical columns. `contain`/`cover`, centering, overlays, and later multi-region composition operate against the available region rather than hard-coded output pixels. PostcardScene-owned layout should remain structurally usable at a different safe mode or aspect ratio even when that mode is outside the formally validated support matrix. Third-party web pages may impose their own responsive limitations; PostcardScene must still provide the correct current browser viewport without resolution-specific wrappers.

Fixed logical-pixel values remain valid for intentional local details such as bounded spacing, minimums, typography, or an edge reveal target; they must not encode an assumed output resolution or become whole-Scene/media bounds. Where a practical renderer test seam exists, exercise 1920×1080, 3840×2160 and a non-reference viewport to catch fixed geometry. This is layout evidence only, not physical HDMI compatibility or performance.

[Rich scenes](rich-scenes.md) extend the same Chromium SceneCanvas using HTML/CSS/JavaScript.
Configured maps and other web pages remain [isolated](rich-scenes.md#web-boundary).

This provides a flexible composition surface for:

- CSS Grid/Flexbox layouts
- overlays
- cards/panels
- typography
- trusted information panels
- smooth transitions
- viewport-driven responsive scaling across supported display modes and aspect ratios
- lightweight animations
- image presentation effects where appropriate

The runtime/player service coordinates the active Scene and the supervised
trusted or untrusted Chromium owner.

## Web-content isolation

Configured web pages are untrusted renderer content even when an administrator
chose the URL. #82 implements `postcardscene.web_selection` independently of Flask
and Chromium. `validate_web_source(kind, configuration)` requires `web_url` and
exactly `{"url": "..."}`. It trims outer whitespace, bounds the result to 8192
characters, rejects controls/DEL, embedded whitespace, backslashes, userinfo,
missing hostnames and invalid/zero ports, and accepts absolute HTTP/HTTPS only.
Paths, case, percent-encoding, query strings and fragments are preserved.
Loopback, private/link-local addresses and LAN/mDNS hostnames are deliberately
allowed for configured local services. Validation does no DNS, HTTP, reachability
or browser work. HTTPS retains normal Chromium certificate validation: no TLS
bypass or application-managed trust store; deliberately configured LAN HTTP is
supported when a service lacks a browser-trusted certificate.

`validate_web_configuration(kind, configuration)` requires `web_view` and exactly
`{}`. Generic domain JSON remains structural; semantic callers validate before
writes. `resolve_web_target(database, widget_id)` owns one short read transaction,
requires the current enabled Widget and enabled referenced `web_url` Source,
validates both configurations and returns a frozen `WebTarget(source_id, url)`.
Missing, disabled, mismatched or invalid state raises sanitized `WebSelectionError`.
The snapshot contains no ORM/session authority; resolve anew for every display
step and never keep a transaction open during browser/network work. URL is omitted
from the target repr; do not emit full URLs in public diagnostics or renderer logs.

Public/share-display URLs, including share identifiers in path/query, are supported
content configuration. V0 has no generic username/password/API-key/token fields,
userinfo, generated credential headers/cookies/JavaScript, cookie import/export,
profile copying, DOM login scripting, OAuth automation or authenticated-page
provisioning. Protected third-party credentials require a later #29-owned design.

Use one installation-owned `untrusted_web` Chromium profile root, separate from
trusted-image and administration cookies/secrets. Ordinary cookies, local storage
and site preferences may persist through browser restarts and host reboots within
that installation. There are no per-Source/per-site profiles. This is replaceable
browser/runtime state, excluded from V0 backup/restore authority; a replacement
host or fresh install may begin clean. Persistence promises neither third-party
login provisioning nor session portability. #64 owns profile/process lifecycle;
no profile wipe/copy machinery is added to emulate incognito.

Scene duration and Sequence overrides own dwell, executed later by #8. Each new
web presentation navigates freshly. A candidate rejected by the
[#115 preflight](#isolated-web-preflight) is not a new presentation. V0 has no
web-specific duration or periodic reload option. Third-party pages may continue
their own scripts/timers/network; Pause holds Scene progression without freezing
web execution. #82 launches no browser and adds no Scene/Sequence execution.
Production CDP stays private to local controller authority and is not a Flask API.

#83 implements synchronous `web_renderer.WebRenderer(surfaces)` with
`show(WebTarget, cancelled=...)`, `clear(cancelled=...)` and `stop()`. The caller
serializes these calls outside Flask/DB transactions. `ContentSurfaces.operation`
lends its exact untrusted controller and retains cleanup authority; it refuses
another active content class or pending retirement. #8 still owns global switching
through the coordinator. Renderer clear/stop never activate or retire other classes.

Each show validates the detached target, loads #64's fixed black document (default
five-second bound), then performs a fresh navigation with a 15-second bound.
Success means #64 main-document load completion; normal rendered HTTP error pages
remain content. There is no DOM inspection, injected control UI or background loop.
Startup/control/navigation/crash failure permits at most one fresh-browser retry,
after retirement through #64/#65. Cancellation, invalid input/configuration,
unavailable session and cleanup uncertainty are not retried. Invalid replacement
input also retires prior web content. Clear blanks; failed blank/navigation retires
to compositor black. Stop is bounded/idempotent. Cleanup failure retains authority
and prevents subsequent activation until explicit cleanup succeeds; black cannot
be guaranteed when the OS refuses retirement.

`WebRendererError` exposes only `WebFailure` (`invalid_target`, `unavailable`,
`cancelled`, `cleanup_failed`) and a secondary `cleanup_failed` boolean. It retains
no URL/target or successful-page state. #8 owns subsequent skip/fallback decisions.
[#84](../evidence/66-pi-phase-b.md#installed-web-scenes-84) qualifies the web
path on the #31 native 1080p reference only. The mixed-Sequence and final
security gates remain separate.

## Guarded static re-presentation (#115)

For [multiple static identities](rich-scenes.md#static-exposure-and-recovery)
apply this gate to any retained key, using the earliest retained cutoff
and revealing the complete prepared composition together.

Trusted same-key media retaining its original
interval requires guarded publication. A foreground web candidate matching
the active exposure's configured URL is rejected before target navigation
except for [running browser crash recovery](#isolated-web-preflight).
A genuinely different URL may paint provisionally before authoritative
readiness. Apply the [playback history rules](runtime-and-scheduling.md#expiry-aware-planning-and-history)
independently of paint. A different ready static key, a successful authorized
Activity or Toggle Pause reveal from a confirmed saver, and successful
readiness after completed scheduled suppression start new exposures, not
guarded repeats.

A rejected, failed or cancelled attempt does not replace the last-ready held
identity. Keep a still-authoritative presentation or confirmed saver where
safe. If handover already retired it, leave verified black or restore the
saver through the existing owner. Cancel or retire failed work through that
owner. Uncertain retirement remains fatal. No unverified browser replacement,
second browser, overlay cover or panel action may stand in for safe surface
ownership.

### Trusted SceneCanvas publication

Ordinary unguarded media may paint before the adapter reports readiness.
The same-key path guards every trusted single image, ordered portrait pair or paused
video frame attempt that retains the original static interval, whatever time
remains. This includes early Previous/Next, normal dwell rollover, history
replay and running or paused recovery. Inspect without committing and
revalidate the candidate before presentation. The existing trusted scene
document must withhold all candidate media from paint starting with its first
render. Prepare under the existing controller and surface owner. Wait for all
required image decodes or confirmation of the decoded frame in the required
paused state. The final operation makes the complete image or pair, or the
paused frame, paintable. Neither portrait member can paint independently.

After final validation, the worker may authorize one reveal under the existing
mailbox, bound to the operation, observed planner epoch, revalidated
presentation, exact browser, page session and prepared top-level document.
Admission of shutdown or applicable cancellation or observed supersession
under the same mailbox wins if it happens first. In that case do not enqueue
or send a reveal. After authorization, the exact command may be dropped or
attempted once even if invalidation wins before the actual write. It must not
be transferred, renewed or replayed. Keep database, renderer and transport
work outside the mailbox. Independent configuration writes are observed at
the existing revalidation seams.

The browser decides paint eligibility synchronously in the exact document.
Check the document identity, hidden state and readiness for all required
decodes or a decoded paused silent video frame. Use a finite cutoff equal to
the earlier of the original exposure cutoff and the one-second reveal
operation deadline. That operation starts with the prepared document's clock
exchange and includes final validation and acknowledgment. Translate the cutoff
conservatively using the document's monotonic clock sample and a resolution
margin. Preparation never renews the exposure cutoff. Delay and invalidation
never restart either deadline. Reject if a required fact cannot be established
or the browser samples at or after the cutoff. Success removes hiding for
the whole layer in the same operation. No later callback grants paint
authority. This is a software decision, not a physical frame or HDMI deadline.

Transport acceptance is not acknowledgment. Only a positive reply matched to
the command, session and still-current document can support commitment.
Recheck invalidation, observed epoch and presentation, and expiry at the
separate mailbox commitment point. Losing results do not alter committed
history, cursor, held identity, Pause, retry accounting or exposure age.
A successful held restore leaves history and original age unchanged.
This does not roll back an earlier legitimate local action or prevent
independent epoch invalidation.

If a reveal may have executed but cannot commit, the same owner retains
picture, audio, browser and delivery until verified retirement. This includes
a post-acknowledgment selection of No Sequence / Idle. Blanking the document
or disconnecting transport does not prove retirement. Uncertain retirement is
fatal and preserves the primary failure without replacement or new panel
intent. Do not retry the command. If an adapter cannot enforce the gate, skip
the candidate without exposing it. An unexpired, fully ready held single image
or pair must still be able to publish.

For acceptance, with pair P1 authoritative at 60/1800 seconds, press Next to
select P2 with the same ordered pair. Decode one member and delay or fail the
other. Verify neither can paint, P2 does not commit, and P1's original age and
held identity remain. If both members are ready and published before expiry,
verify atomic publication and one guarded commitment without renewing age.
With both ready but publication delayed until the exact deadline, verify
no paint or commitment. Exercise the corresponding single-image, paused-video,
Previous, rollover, replay, held restoration from saver/black and cancellation
paths. Inspect the paint boundary, not just the return value.

### Isolated web preflight

The current `WebRenderer.show` blanks, then navigates the foreground kiosk;
its main-document load milestone arrives after navigation starts and is not a
visibility gate. The one-active-surface contract has no verified hidden load
and reveal path for this kiosk. Outside the #127 exception below, reject every same-URL
repeat before target navigation while the original static exposure remains
active, regardless of estimated time remaining. This includes early ordinary
Next and dwell rollover, forward history replay, Previous, and running or
paused recovery. Compare the fresh validated configured request URL during
inspection and recheck at the final `ScenePresenter` authority read before
target navigation, including after a verified cross-owner retirement. If
that read changes a different target to the held URL, reject it at preflight
as well. The exceptions above still apply, including another defined end to
the old exposure.

For a skipped candidate, do not reload the held page or reset static age. A skip
preserves a still-authoritative page or confirmed saver where safe, otherwise
use the established saver/verified-black fallback after retirement. Test
preflight from healthy playback and from confirmed saver or verified black
with a same-URL page that could paint before a delayed load. Verify zero
target navigation and zero paint from the repeat, not just an unchanged
history or a rejected result.

After a confirmed exit of the running web browser and successful retirement,
#127 allows only the [reserved held attempt](runtime-and-scheduling.md#running-recovery-after-unavailability)
to reload the same URL. Require an exact match and an unexpired original
exposure at inspection, before each target navigation and at commitment.
After browser readiness, use one final snapshot for both selection and
target validation. Resolve the eligible member, Scene, Widget and Source
together. If the read fails or the Source identity or configured URL
differs from the successful navigation, retire the page and use the existing
bounded fallback without renewing exposure or advancing history.
Like a different URL, this foreground load can paint before readiness.
Use the existing cancellation checks to interrupt a load at expiry and retire
late or failed output. This provides no physical frame deadline guarantee.

### Different-URL foreground navigation

After the final preflight check, a genuinely different configured URL uses
the existing foreground kiosk. Partial HTML may become visible before its
main-document load milestone or while the readiness result is pending. This
paint is provisional. Only successful readiness from the still-current
presentation and epoch authorizes history commitment, new static age and
replacement of the last-ready held identity. Cancellation, epoch changes and
another authoritative presentation invalidate any pending result.

In the [A1 → A2 → B example](runtime-and-scheduling.md#expiry-aware-planning-and-history),
the same bounded Next skips A2 with no target navigation, paint or commitment,
then navigates to B. Exercise B with visible HTML and a delayed load. Verify
its provisional paint does not advance history or replace held A1. On success
verify one commitment and B's new age and held identity. On timeout or failure,
retire B through the existing owner and use the bounded retry/fallback rules.
Never leave an incomplete or failed page as authoritative, and treat uncertain
retirement as fatal. Do not add a hidden staging renderer, publication
framework, additional browser or compositor overlay to hide ordinary
different-URL loading.

## Live updates

Some scenes may benefit from server-to-renderer updates without full reloads, especially later Wayfarer live-location views.

Use the simplest transport that satisfies the required update cadence. Ordinary authenticated HTTP polling is preferred where it is adequate because PostcardScene is a small local appliance and the control plane does not otherwise need an async-first web architecture.

If a concrete V1/V2 requirement demonstrates that server push materially improves behavior, evaluate the smallest suitable mechanism at that time, such as SSE or WebSockets. Do not preselect Flask-Sock, Socket.IO, an ASGI migration, a message broker, or other event infrastructure without evidence that the simpler path is insufficient.

The renderer transport is distinct from the control-plane/runtime IPC boundary: live state remains authoritative in the runtime/player process, so changing browser transport must not collapse the process separation defined elsewhere in this architecture.
