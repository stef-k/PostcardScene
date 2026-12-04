# Installed Pi 5 mixed Sequence (#94)

## Candidate and scope

The 2026-12-04 UTC run used application source
`b6d77ba3eb0e959ce2012338eac9d3c5097806e9` on `piserver`. The built
`postcardscene-0.1.0.dev4-py3-none-any.whl` had SHA-256
`0096fd1ae29461a05b75bdd66badbc0e3c11525be31d6e7ad22aea1e8ca4fab7`.
All 176 extracted file entries matched the wheel. The managed web and runtime
units loaded the root-owned candidate from a temporary location. The installed
dev4 venv, service entry points, labwc session, native Chrome, and separate
trusted and untrusted browser profiles remained in use. This was an installed
appliance run with a test payload, not a new release or installation campaign.

The reference was the same Raspberry Pi 5 Model B Rev 1.0, Ubuntu Server
26.04.1 ARM64, kernel `7.0.0-1024-raspi`, labwc `0.9.3-1` and signed Chrome
Stable ARM64 `158.0.8127.107-1` used for the
[#31 graphics](66-pi-phase-b.md), [#59 image](59-pi-images.md),
[#76 video/audio](76-pi-video.md), [#84 web](66-pi-phase-b.md#installed-web-scenes-84)
and [#93 RuntimeHost](93-browser-decision.md) evidence. The connected LG on
HDMI-A-2 reported its preferred 1920×1080 at 60 Hz with logical scale 1. Trusted
and web content reported 1920×1080 CSS pixels and DPR 1. No mode-specific Scene,
layout or profile was used. This run did not requalify the individual formats,
browser trust prerequisites, boot/hotplug or display modes.

The authenticated control plane used a SQLite-consistent copy of the appliance
database, a disposable administrator login and signing key, and the same production
Waitress and RuntimeHost entry points. Configuration used browser forms, no direct
domain calls or SQL writes to the composition graph. SSH was used for the
loopback administration tunnel, fixture files, native read-only observation and
controlled process tests. The HDMI audio setting temporarily selected HDMI-A-2.

## Setup and ordered progression

Three local directories held labeled JPEG images, portrait test cards, and the
unchanged #76 H.264/AAC and VP9/Opus files. The Pi verified both video hashes
against the [fixture table](76-pi-video.md#fixtures-and-preset-limits). The web
Source used a controlled LAN page with a visible timer. The four Widgets each
occupied the main region of a single Scene. The portrait Scene had a seven-second
duration. Default dwell was six seconds. The saved ordered occurrences were:

| Position | Scene | Occurrence override |
| --- | --- | --- |
| 1 | Image | — |
| 2 | Portrait pair | 11 s |
| 3 | Image | — |
| 4 | Video | 9 s |
| 5 | Video | — |
| 6 | Web | — |
| 7 | Portrait pair | — |
| 8 | Video | 195 s |

Two links in Sources initially both opened the web form. The browser reproduced
the defect on synchronized main `b64dd52c3bc083a599a41e52da7e86c47d9aef23`.
The authenticated source-list regression followed those exact links and failed
on the filesystem form assertion before the fix. The distinct route endpoints
restored the filesystem create link. The test and deployed browser retest passed.

The first normal images were A, M and then Z across occurrences and cycle
boundaries, despite Z's catalog ID preceding A and M. The portrait step paired
P01 and P02 in two 960×1080 regions. The following candidate P03 was a landscape
and survived lookahead as its own display step. Compositor and read-only browser
samples showed separate underlying browser and delivery identities where
applicable, not a manual renderer or direct test controller.

The first image and web page each held for about 6 s. The first portrait pair
held about 11 s, overriding its 7 s Scene setting. P03 used the Scene's 7 s.
The first video retired at the 9 s dwell with 8.99 s as the last sampled media
position, well before its 180.166 s EOF. The next occurrence used a different
file, VP9, reported actual EOF at 180.008 s, retired its HDMI PCM, and reached
the isolated web page. The 195 s occurrence used H.264 and allowed its much
earlier natural completion at 180.166 s, before the next cycle's image. The
final portrait P04 played alone on the next pair occurrence rather than pairing
across the media wrap. Normal images wrapped Z → A. Startup and retirement gaps
are separate from dwell.

## Shuffle and fresh epoch

The saved order, after moving the Video occurrence up using the narrow browser
form, was Image (3 s), Video (7 s), Portrait pair (4 s), Web (5 s), Image (6 s).
The distinct image durations identified both occurrences in the native run.

| Observed cycle | Occurrence order |
| --- | --- |
| First | Image (6 s), Image (3 s), Web, Pair, Video |
| Second | Web, Image (6 s), Pair, Video, Image (3 s) |
| First after service restart | Video, Image (6 s), Web, Image (3 s), Pair |

The first two cycles chose images M, A, Z, M and videos VP9, H.264. The
five membership IDs, configured order, durations and default dwell were
unchanged across the restart. This demonstrates new runtime ordering and no
immediate media repeat in the observed small libraries, not a statistical test
or a promise of full-library permutations. The 32-identity recent-exclusion
policy and its exhaustion behavior retain #88's deterministic coverage.

## Pause, native controls and ownership

The test sent virtual keyboard and pointer events through the private native
Wayland socket and the production labwc seat, using the protocols qualified in
#31. Chrome inspection read only viewport and fixture presentation state.
The visible controls were captured from HDMI-A-2 via native screencopy, not
from the browser DOM. No page or CDP input injection drove playback.

| Case | Observation |
| --- | --- |
| Image dwell | With a 10 s override, Pause was issued roughly 3.2 s after the initial image. It stayed visible for about 12.6 s until Resume. The image retired about 6.9 s after Resume, using the saved remainder. |
| Overlay visibility | The initial frame had no controls. Transport revealed the panel and it hid after about five seconds on both a paused image and paused web. At the same screen center just above the 8-pixel edge the click reached the web fixture without opening the panel. Movement into the edge revealed it. Moving away allowed normal auto-hide. |
| Web logical pause | The Scene held while the fixture's own counter continued. The common panel showed only Previous, Play and Next and did not add markup to the site. |
| Audio-enabled start while paused | Next from the paused portrait pair opened H.264 with decoded frames, position 0, paused and muted. The native PCM/process sampler used nominal 15 ms intervals. It observed both HDMI PCMs closed from owner launch until explicit Resume, including during paused seek. #76 supplies the prior independent TV listening evidence. #94 did not add a room-microphone measurement or a new listener. |
| Video transport | Ctrl+Right and Ctrl+Left moved the held clip 0 → 10 → 0 s. Resume advanced video and opened only HDMI-A-2. Pause again held position at about 4.48 s and muted the element. M toggled mute and Up changed 40 to 50. Audio capability and seek were shown with the applicable video, not with image or web. |
| Switching surfaces | Native captures and owner sampling showed black between content and no surviving old foreground owner. Moving from the running video to the isolated web page closed HDMI PCM and removed the trusted video group and delivery endpoint. The web and trusted contexts had separate profiles. The GTK owner was independent of both. |

## History, restart and configuration

Previous and Next walked the same A, P01+P02 and H.264 identities back and
forward without consuming fresh media. Next after a Previous replayed the saved
forward step. Both directions worked while paused. After the web Source URL was
edited, returning through history loaded the new controlled page. The old page's
URL was not needed, consistent with the URL-free step records and playback status
covered by #88/#89 tests. The browser's isolated navigation storage is a separate
concern. No attempt was made to fill the 32-entry history window via HDMI.

Removing P02 and refreshing the catalog through Sources made the recorded pair
unavailable. Previous from H.264 skipped it and returned to A without substituting
another portrait. Restoring P02 and requesting refresh restored four ready images.
Clicking the actual GTK Next button via the virtual pointer then replayed the
restored pair.

The installed run covered a refreshed catalog, not a stale catalog row with a
missing file. The PR #205 correction exercises that separate case in software
through the playback worker, planner, presenter and real image delivery. With
two prior pairs and playback paused on a third Scene, Previous skips the pair
whose file vanished without a catalog refresh and displays the exact first pair
while still paused. No new Pi or HDMI evidence is claimed for this correction.

A clean runtime-only restart from the paused pair, with the same ordered Sequence
still selected, started again at A with Pause cleared. Previous was a no-op at the
empty history boundary. The saved selection and six-second fallback were still
shown in Settings. The former runtime, Chrome group and GTK helper were gone, and
the local input socket at the same path had a new inode. The compositor and web
service remained available. A refresh completed independently while playback was
paused.

At browser widths of 1440 and 390 CSS pixels the forms supported creation and
editing, a real reordering before save, and independently saved active selection
and fallback dwell. There was no page-level horizontal overflow. Invalid video
volume was rejected and deletion of a referenced Widget explained how to remove
the Scene reference. The run did not create an unsupported split layout in the
database. Existing deterministic coverage owns its non-executable status and
restrictive form behavior.

## Failure and bounded recovery

- With only a refused LAN web target, the runtime launched and retired 16 isolated
  Chrome groups before a 5.055 s gap and a new attempt. This is eight worker
  attempts with two browser launches per failed web presentation, not 16 worker
  attempts. The output was black, both PCMs were closed, and the control login
  stayed reachable. Changing the Source back to a live target produced its page
  on a subsequent attempt without a runtime restart.
- Killing only the visible web Chrome leader in the mixed recovery Sequence
  removed that owner and displayed image A in about 3 s. Disabling the referenced
  Web Widget skipped it and progressed through M and Z. Re-enabling it restored
  the site without losing the configured occurrence.
- Moving a cataloged image file while leaving its catalog identity intact
  exercised the delivery failure, independently of the stale history test.
  An initial measurement mistakenly matched the old web window and restored
  the file too early. The corrected probe held the file out until a new
  isolated web owner was observed after black, then restored it and reached
  the next valid image.
- Selecting **None / Idle** returned to safe black with both PCMs closed. This
  is intentional runtime Idle, not renderer failure, suspend or panel standby.
  The artificial cleanup-uncertainty edge keeps its deterministic #93 coverage.

There was no automatic service restart or recurring renderer crash in the
observed mixed run. Native observations included about 506 MiB sampled runtime
cgroup peak and 55.65 °C during ordered playback. In three-second spot checks
the runtime used about 6% of one core at Idle and 11% while paused with probes
running. No swap was in use. These are spot checks, not a soak or thermal limit.
The installed service journal had no fixture URL markers or runtime fatal errors.

## Boundaries and restoration

This run does not qualify physical keyboards, mice or touchscreens. HDMI sound
routing and silence were observed at the element and native PCM boundary, with
independent listening evidence inherited from #76. Raspberry Pi OS and other
installations are not advertised as supported by this run. Native 4K remains
#194. Scheduling, panel power or protection, final managed provisioning and
security remain separate in #9, #10, #26 and #29. Rich multi-region composition
remains V1 scope.

The temporary configuration, database and credential copy, candidate payload,
media files and LAN fixture service were removed. The original configuration and
signing-key hashes and logical database digest matched their pre-run values. The
original selection was None / Idle with 30 s fallback. The web, runtime and
graphics services were active, both HDMI PCMs were closed, and the final native
black capture matched the baseline byte-for-byte (PNG SHA-256
`c1161e09bb43363d2777bdb410b3e59e98b33eae3b374322b5e86079ab089a12`).
