# Installed Pi 5 image playback (#59)

The reference Pi 5 (8 GB, Ubuntu Server 26.04.1 ARM64) drove an LG TV
(`GSM/0001`) on HDMI-A-2 at 1920×1080/60 Hz and scale 1. The installed
non-root runtime used signed Chrome Stable ARM64 `158.0.8127.107-1` under
labwc. Native captures came from that Wayland output. Browser inspection
reported a 1920×1080 logical viewport at DPR 1 and did not change the page.

The installed [dev4 candidate][dev4] was built from
`354ad55b87f66ea4bb8a24cce5a88d15d38e33a1`. Reuse [#31/#66 Phase B](66-pi-phase-b.md)
for the HDMI, Wayland and graphics baseline, including the 4K software layout
check, [#93](93-browser-decision.md) for managed browser/RuntimeHost authority
and recovery, and #58 for the image adapter's readiness and retirement
checks. No hotplug, boot, GPU, mixed-media or physical 4K campaign was
repeated. The #76 changes since dev4 affect the video/audio route, not image
delivery, fit, color or the default-muted browser launch used here.

## What appeared on the display

The installed runtime cataloged temporary Sources and played them through
ordinary Widgets, single Scenes and ordered Sequences. Local Next used the
installed input emitter. A disposable screencopy client captured the output
after the shared controls hid. No image filename, path, camera text or
image-specific bar appeared. The page DOM had no visible text.

| Case | Compositor observation |
| --- | --- |
| 3:2 JPEG, Contain | Red top and blue bottom markers both remained visible, with about 150 black pixels on each side. |
| Same chart, Cover | The canvas filled edge to edge. Left yellow and right cyan markers remained, top/bottom edge markers were cropped symmetrically and the white center stayed centered. |
| Green portrait + purple EXIF portrait | Two 960×1080 regions. Both arrows point up with yellow feet below. The purple JPEG stores 900×600 pixels with EXIF orientation 6 and was cataloged and displayed as 600×900. |
| Orange portrait followed by landscape | Orange appeared alone and the landscape appeared at the next step. |
| Final blue portrait | Stock dev4 paired it with the first green portrait across the list wrap. The fix stopped ordered pair lookahead at the end of the current pass, without stopping ordinary wrap or changing shuffle. |
| PNG transparency | Fully transparent areas were black. Source RGB `(255,128,64)` at alpha 128 composited to `(128,64,32)`. |
| ICC color | Identically encoded source RGB `(64,128,192)` stayed unchanged with an sRGB profile and became `(137,188,225)` with a linear-light RGB profile using the same D65 white and sRGB primaries. This matched an independent LittleCMS conversion. |

The installed service retest used a temporary, root-owned copy of dev4
with just the two planner/stream modules from `90817f2` replaced. That
replay yielded image counts 2, 1, 1, 1, 2. Native captures verified the
blue portrait centered alone and the original green/purple pair at the
start of the next pass. The planner regression failed on the original
code and passed with the correction. No installed app files were replaced.

The Earth photograph ([NASA ISS063-E-60282][photo], Nikon D5, 5568×3712)
retained distinct fine detail in the clouds and coast in the native capture.
The maintainer saw it on the LG and reported it looked OK. The maintainer
also confirmed Contain, full-screen Cover and an upright pair using authorized
copies of real travel photos. The travel photos are not included here. Color
numbers come from compositor output, not a sensor on the TV. No calibration,
HDR, wide-gamut display capability or perceptual losslessness is claimed.

## Format, bytes and resource measurements

JPEG, PNG with alpha, WebP, AVIF, still GIF and BMP rendered through the
production path. A catalog-ready TIFF reached Chrome and was rejected.
The HEVC-based HEIC/HEIF sample was discovered under both extensions but
rejected at the catalog stage, so this is not a claim about Chrome alone.
See the [operator format table](../composition.md#image-compatibility).
An invalid JPEG header was excluded. Some damaged files may still be decoded
partially by Chrome. Decode readiness is not a file-integrity check.

Actual #57 HTTP asset bodies exactly matched original SHA-256 for the
3,306,349-byte NASA JPEG and the 3,097-byte linear ICC PNG. Before/after
hashes checked the fixture files. Only Chrome decodes or scales images during
playback. There is no product-generated thumbnail, recompression or persistent
media copy. The two large JPEGs below are deliberate fixture-only enlargements
of the same NASA photo, not evidence of additional optical detail.

| Input on installed runtime | Observed command to ready | Peak sampled runtime cgroup |
| --- | ---: | ---: |
| 20.67 MP camera JPEG, local | 1.31 s | 872 MiB |
| 24 MP (6000×4000, 9.10 MB), local | 1.45 s | 1,321 MiB |
| Same 24 MP bytes, read-only CIFS | 1.42 s | 1,359 MiB |
| 88.92 MP (11400×7800, 23.57 MB), local | 1.14 s | 1,205 MiB |

Approximate wall time includes local input/selection, delivery and decode,
sampled at roughly 0.1 s intervals. Memory is the whole cgroup including the
browser, helper and recently displayed content, not per-file allocation.
An 89.7 MP (11500×7800) fixture was excluded by metadata safety. The
installed Pillow threshold is 89,478,485 pixels. Staying under
it does not guarantee playback. The static gallery sample spent about
1.6 CPU-seconds across a decode and 15-second hold, with no swap. Successful
same-owner runs returned to the pre-frame process count after each helper
exited. The CIFS share was disposable and served over a LAN SSH tunnel.
These are spot observations, not NAS performance, sustained resource or
minimum-RAM claims.

## Bounded failure and recovery

- **Corrupt, oversized and unsupported.** Junk and a corrupt JPEG with no scan
  were filtered before playback. TIFF reached the decoder, did not become
  active and settled to black. The following valid image played.
- **Local freshness and absence.** A replacement with changed stat metadata
  and a removed cataloged file did not display under stale selection. Both
  attempts were black by the 3.1 s end of the observation, and a valid guard
  frame returned in 2.2 s or less after Next. The retained catalog was not
  deleted by playback.
- **Stalled mounted read.** Pausing only the disposable SMB server left a
  pending, not-ready image with a real CIFS read blocked. The installed
  runtime retired traffic and the frame at 11.21 s from selection, consistent
  with the 10 s no-progress bound plus startup/retirement. A local guard
  was ready 1.93 s after selecting it. The web login returned 200 both while
  pending and after recovery. This is not a claim that every kernel-blocked
  filesystem operation is interruptible. The existing fail-stopped cleanup
  policy applies when retirement cannot be confirmed.
- **Mount disappeared.** After a normal unmount, a local copy with the same
  bytes, length and mtime at that path did not play. The output was black
  by the 3.05 s observation and the local guard played in 2.00 s after Next.
- **Cancellation/skip.** Next during an automatically started, still-pending
  mounted frame cancelled that frame and showed a local guard in 1.88 s.
  The pending helper was gone and web returned HTTP 200. A second Next
  while the previous manual Next was still outstanding was instead subject
  to the existing shared input busy gate. The timeout still retired that
  frame safely. These are distinct from an image decode failure.
- **Chrome loss.** Killing just the managed trusted browser leader while an
  image was active led to automatic recovery with a new owner and valid frame
  in 2.67 s. The old leader was gone and web returned HTTP 200.

## Final appliance state

Removed the temporary Sources, Widgets, Scenes, Sequences and catalog entries.
The installed runtime returned to the unmodified dev4 payload and None / Idle.
The final 1920×1080 compositor capture was black. Config bytes and logical
SQLite contents matched the pre-run state. The independent web and graphics
service invocations persisted, with web login returning HTTP 200. No host
package or user media was changed.

[dev4]: https://github.com/stef-k/PostcardScene/releases/tag/v0.1.0.dev4
[photo]: https://commons.wikimedia.org/wiki/File:ISS063-E-60282_-_View_of_Earth.jpg
