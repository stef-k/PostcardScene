# Installed Raspberry Pi video and HDMI audio (#76)

This record qualifies the integrated PostcardScene path, not a standalone
browser or a decoder prototype. See the [operator compatibility
boundary](../composition.md#video-compatibility) for the support claim.

## Candidate and procedure

The reference is a Raspberry Pi 5 Model B Rev 1.0, Ubuntu 26.04.1 ARM64,
kernel `7.0.0-1024-raspi`, labwc `0.9.3-1` and signed Google Chrome Stable
`158.0.8127.107-1`. The installed non-root service used HDMI-A-2 at
1920×1080/60 Hz and scale/DPR 1, driving an LG TV. Its ELD advertised
two-channel LPCM. Audio was observed independently at the TV and in Linux
PCM status.

The baseline was the installed [dev4 candidate][dev4], source
`354ad55b87f66ea4bb8a24cce5a88d15d38e33a1`. The application source tree at
the synchronized #76 base `8bdd67eeb45c5742a1e01c6e7399bc8505ddc6e8` was
byte-identical to dev4. The #76 changes used a root-owned temporary source
deployment in that same managed systemd unit. This was not a release or
a new browser installation. The existing profiles, device permissions,
labwc session, and native process retirement remained in use.

Each test used an actual catalog selection, pinned FD, scoped Range reader,
trusted HTML video and the #89 worker, with an image after the video and no
video dwell override. Observations used the service's loopback CDP to read
the trusted element and the native compositor to capture HDMI-A-2. The
ordinary HTML caption and bounded region were added only to the separate
composition observation, never to the sustained-playback runs or production
markup. Controls used the local #92 input seam.

### Fixtures and preset limits

The source is the [Blender Foundation Sunflower edition][source] of *Big Buck
Bunny* © 2008 Blender Foundation, under [CC BY 3.0][license]. The archive
`bbb_sunflower_1080p_30fps_normal.mp4.zip` had SHA-256
`e320fef389ec749117d0c1583945039266a40f25483881c2ff0d33207e62b362`.
Use a roughly 180-second excerpt from 00:30. This was fixture preparation
off the Pi using FFmpeg 6.1.1-3ubuntu5. PostcardScene played the resulting
originals without conversion.

| Fixture | Parameters | SHA-256 |
| --- | --- | --- |
| `h264.mp4` | 1920×1080/30, 8-bit 4:2:0 H.264 High L4.1 (copied video, 2.40 Mbit/s average), AAC-LC stereo 48 kHz at 128 kbit/s, 180.166 s | `26d2ea29331e8eecaa58a7db252bc4e68081ebcb886294dbe15cae4fb4960fb6` |
| `vp9.webm` | 1920×1080/30, 8-bit 4:2:0 VP9 Profile 0 (libvpx-vp9 CRF 30, GOP 120, ~2.38 Mbit/s total), Opus stereo 48 kHz at 128 kbit/s, 180.008 s | `363c47a7f905a17d6186b7570953eb05922e42d5c37f0337a00270a1a6d3ebe7` |
| `noaudio.mp4` | First 25 seconds of the H.264 video stream, remuxed without audio | `322d0f37311dfb248d1a2d50abd8e3bda5d864589065ec7c6f6e92d685203cda` |

The preset sustained limits were decoded start within 5 s, progression
within 2 s of active wall time, at most 1% Chrome-reported frame drops, no
repeated frame stalls over 1 s or visible corruption, and a normal transition
to the guard image within 2 s of EOF. Resource limits were mean runtime
cgroup CPU below 350% (one core is 100%), cgroup memory below 1.5 GiB, no
swap or observed thermal throttle, and temperature below 80 °C. These are
qualification tolerances, not software configuration or support promises.

## Video and controls

The installed baseline sustained both formats to natural completion. H.264
started in 3.82 s and advanced 180.13 s in 180.26 s with four reported drops
in 5,402 frames. The first VP9 run recorded a 5.17 s compositor frame-callback
gap near the display's standby-to-on transition, plus a 2.31 s observed
guard-image acquisition. The TV was reported previously off. That run does
not pass the preset envelope and is retained rather than attributed to a
decoder failure. With the TV left on, VP9 started in 3.01 s, reached its
180.008 s EOF in 180.08 s, and observed all 5,400 frames with zero drops,
a 0.29 s maximum sampled gap, and a guard image in 1.93 s. No new boot,
hotplug, GPU or native 4K campaign was run.

| Installed run | Frames dropped / total | Mean runtime CPU | Peak sampled runtime memory | Peak temperature |
| --- | ---: | ---: | ---: | ---: |
| dev4 H.264, silent | 4 / 5,402 | 115% | 567 MiB | 57.3 °C |
| dev4 VP9, TV on throughout, silent | 0 / 5,400 | 168% | 466 MiB | 59.5 °C |
| `9b8c630` H.264 with AAC routed | 0 / 5,402 | 109% | 492 MiB | 57.9 °C |
| `9b8c630` VP9 with Opus routed | 2 / 5,400 | 171% | 471 MiB | 60.6 °C |

Chrome reported `FFmpegVideoDecoder` for H.264 and `VpxVideoDecoder`
for VP9, with `kIsPlatformVideoDecoder=false` for both. The sampled
compositor captures showed no visible corruption. Swap stayed at zero
and the Pi reported `get_throttled=0x0`. The two routed runs observed
the element's actual EOF, with audio on the selected PCM throughout
playback. H.264 started in 4.03 s and reached EOF in 180.36 s. VP9 started
in 3.56 s and reached EOF in 180.15 s. The routed H.264 and VP9 guard
images took 2.34 s and 2.30 s, respectively, above the 2 s observation
target. The video itself finished on time. The guard requires a separate
native image startup.

Two native captures of the same selected moving video showed a 1459×821
region at (230, 130) with a static ordinary HTML caption above the changing
picture. The sample DOM was inspection-only. The ordinary controls were
independently rendered as the GTK panel and showed seek only while the
active video was seekable. No absolute/scrubber seek is shipped. The
representative relative jumps were checked without issuing a second command
while the first seek was still waiting for its decoded frame. The final
payload started from SMB in 4.65 s. The paused position held at 2.556 s
for two seconds, moved to 12.556 s and back, and resumed with advancing frames.

## HDMI audio

The stock dev4 Canvas was silent even with Widget opt-in. The qualification
candidate changed the trusted launch and video transport for audio and
retained the default-silent route. On the connected TV, the new operator
setting selected the on-board `vc4hdmi1` PCM. The audio service PID that
opened that PCM was in the exact Chrome launch process group. The unused
HDMI PCM did not open. A route probe using the same launch envelope preceded
the integrated control run and is not the product acceptance evidence by itself.

On source `9b8c63076c80e2afd3a9c4977c64351b604d0481`, the integrated
Widget started paused at volume 40 with both PCMs closed. Play opened
only HDMI-A-2. The normal controls applied 40 → 70, mute/unmute,
pause/resume and then switched to the guard image with both PCMs closed.
The TV listener independently confirmed sound from the clip and audible
breaks. The listener did not independently identify every control
transition. Element state and kernel PCM ownership are separate evidence.

Independent review reproduced a false audio control capability when
Chrome fell back to a fake sink despite decoded audio. The correction
at `dff75526502439956cdb93c5f10f064215dcdf96` verifies actual PCM ownership
in the current launch group before exposing capability. This does not
change the ALSA route, decoder, or video reader measured above. With the
selected PCM held by a separate silence-only ALSA process, the video kept
playing without audio controls or an application handle to either sink. A
non-opted-in clip with an audio track and an opted-in video with no track
both left the HDMI PCMs closed. Killing only the active Chrome group leader
while audio was running closed the PCM and delivery endpoint. The guard
returned in 1.95 s and the web login remained HTTP 200.

A second review reproduced that Chrome does not open the PCM at initial
volume zero. Final native payload `82239203dfdbdf950bcb0f5a93353bf31a5f7610`
kept both PCMs closed at zero and exposed only the increase action. The actual
local Volume +10 command opened only HDMI-A-2 at volume 10. Normal audio
controls then used the verified PCM. Stopping the same managed runtime while
the selected PCM was running took 0.59 s. Both PCMs and the media endpoint were
closed afterward and the web login returned HTTP 200 in 0.002 s. Suppression
reuses that same full-retirement primitive from #93. This is not qualification
of the future schedule-to-panel integration.

## Storage and failure limits

The H.264 fixture started and sought through a real read-only, wired Linux
CIFS mount backed by a disposable SMB test share. The share negotiated SMB
2.0 for that isolated laboratory transport. This is not a recommendation to
change an operator's NAS protocol or a NAS performance/availability claim.
The same previously cataloged path contained a matching local file after
unmount. Playback rejected the missing mount and showed the guard in 2.09 s
rather than falling through to that local file. A missing cataloged local
file and invalid MP4 showed the guard in 2.36 s and 3.96 s, respectively,
with the catalog identities still present. No NFS host was tested.

A deliberate frame-progress stall during an active native video advanced to
the guard in 12.27 s. The old browser and media endpoint no longer listened.
The separate 10 s frame-stall timeout is not EOF. The remainder is bounded
retirement and image startup. Reuse #93's same-owner/pinned FD tests for Range
bytes, an interrupted mounted read, cancellation, and fail-stopped cleanup
uncertainty. A hung physical NAS or kernel mount cannot be inferred from those
simulated failure checks.

## Scope retained

Reuse #93 C4 for unchanged mixed-media selection/history, static owner
recovery and suppression ordering, and #66 for the installed graphics
baseline. No result here closes #66 Phase B/#31, #94, #104/#116 or #194.
There is no physical qualification of another distribution, HEVC, hardware
decode, native 4K video, or native 4K output.

[dev4]: https://github.com/stef-k/PostcardScene/releases/tag/v0.1.0.dev4
[source]: https://download.blender.org/demo/movies/BBB/
[license]: https://creativecommons.org/licenses/by/3.0/
