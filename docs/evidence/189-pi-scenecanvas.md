# #189 Raspberry Pi SceneCanvas evidence

## Decision context

The [revised #189 decision](../architecture/rendering.md#scenecanvas-189)
selects Chromium SceneCanvas. H.264/MP4 and VP9/WebM at 1080p30 are the first
qualification candidates, not a support statement. Native 4K video and HEVC are
not required for V0. Neither run qualifies native 4K HDMI, which was a release
gate at the time and is now deferred to #194. The previously proposed standalone
Pi OS HEVC test is superseded.
No decoder experiment, spare boot media or OS migration is required to conclude
the investigation. The packaged Wayland path still needs its #66 fix and
installed Ubuntu 1080p verification before #58/#93. That prerequisite is
separate from final 1080p graphics qualification and the deferred 4K follow-up.
#76 qualifies integrated production video.

## Reference target and provenance

Both campaigns ran on 2026-12-02 on a Raspberry Pi 5 Model B Rev 1.0 with 8 GB,
Ubuntu Server 26.04.1 ARM64 and `7.0.0-1024-raspi` (`7.0.0-1024.24`). The
physical HDMI-A-2 link to an LG TV (EDID GSM/0001) ran at 1920×1080 at 60 Hz,
scale 1. It advertised no 4K timing. No native 4K viewport, 4K HDMI output,
Pi 4, Raspberry Pi OS, long soak, or full production install was tested.

The app baseline was `156a1ad3e81f4da044b7e60ae36e41df4cbf2327`. The initial
probe used a Mint-built wheel, the #62/#63/#64 graphics path, labwc 0.9.3,
wlroots 0.19.2, wlr-randr 0.4.1, the Canonical Chromium snap 158.0.8127.88
rev 3611, and mpv 0.41.0 with Ubuntu FFmpeg 8.0.1. Test processes ran as a
non-root user with the normal device groups. No desktop was installed.

## Initial campaign on Ubuntu

Five 25-second clips from FFmpeg 6.1.1 `testsrc2` were 30 fps and 8-bit 4:2:0.
H.264 High MP4 was 8.2/31.1 Mb/s video for 1080p/2160p, VP9 Profile 0 WebM was
8.7/33.5 Mb/s including Opus, and the 2160p HEVC Main video was 28.9 Mb/s in
MP4 tagged `hvc1`, with AAC. The natural-motion check was a 25-second
stream-copy excerpt starting at 249 s from Big Buck Bunny, 2160p30 H.264 High,
7.5 Mb/s video, with MP3 audio. [Blender source](https://download.blender.org/demo/movies/BBB/)

| Source | Chromium fullscreen / bounded in about 5 s each | Shipped mpv in about 7 s |
| --- | --- | --- |
| H.264 MP4 1080p30 | 5.01 / 5.04 s advanced, 0 / 0 of 152 / 151 frames dropped | 7.07 s advanced, 0 output drops |
| VP9 WebM 1080p30 | 5.02 / 5.04 s advanced, 0 / 0 of 152 / 151 dropped | 7.10 s advanced, 0 output drops |
| H.264 MP4 2160p30 | 3.10 / 3.31 s advanced, 12 / 10 of 96 / 98 dropped | 6.73 s advanced, 168 output drops |
| VP9 WebM 2160p30 | 3.22 / 3.43 s advanced, 36 / 32 of 84 / 94 dropped | 6.40 s advanced, 155 output drops |
| HEVC MP4 2160p30 | AAC only, 0×0, no video decoder, zero video frames | 4.83 s advanced, 113 output drops |
| Big Buck Bunny 2160p30 | 2.29 / 3.04 s advanced, 2 / 5 of 73 / 90 dropped | 6.30 s advanced, 154 output drops |

- Chromium Media CDP reported software `FFmpegVideoDecoder` and
  `VpxVideoDecoder` (`kIsPlatformVideoDecoder=false`). WebGL2 and GPU
  composition used ANGLE/Broadcom V3D 7.1.7 with OpenGL ES 3.1. The maintainer
  saw moving video beneath the translucent DOM weather card in both layouts.
  The same live scene resized from 1080p60 to 720p60 at scale 1, with 308 total
  frames and zero drops in that separate run. #63 rechecked restored 1080p60.
- mpv reported `hwdec-current=no` at baseline and with `--hwdec=auto` on
  HEVC. The auto arm recorded 126 output drops. No decoder FD was visible
  in the readable process samples. Browser player CPU was 86–139% of one
  core on the 1080p sources, 347–382% on the 2160p H.264/VP9 samples, and
  about 470–756 MiB readable browser-process PSS. mpv reported 57–59% and
  256–276% respectively, and about 139–375 MiB PSS. These are short player-side
  measurements, not identical benchmarks. Video time and output-frame drops
  measure different failure modes. Observed temperatures were about 50–60 °C
  with no swap or reported throttle after the Chromium run.
- Chromium started paused and muted, played without a synthetic gesture,
  paused, completed a seek, resumed, ended, and clamped volume. A tokenized
  loopback server delivered only one pre-opened asset with CSP and nonzero
  byte-range responses. An independent Mint check verified exact range bytes
  and 416 handling. Playback seeks were not attributed to individual requests.
  mpv used a read-only descriptor and private IPC for playback controls.
- Chromium's temporary PulseAudio sink was mapped to HDMI `vc4hdmi1`. PCM
  was active and the stream disappeared on retirement. mpv's explicit Pulse
  path used the null output, while direct ALSA to `vc4hdmi1` worked with Pulse
  stopped. Audio routing and player mute/EOF were observed, not sound at the TV.
- The #62/#63 session was ready on the packaged `/run/postcardscene-wayland`
  socket, but the Canonical snap could not use it. The physical playback arm
  used the same #62 launcher and #64 controller with PAM's `/run/user/<uid>`,
  a private snap profile and a probe-only bounded initial CDP retry. The browser
  sandbox and AppArmor policy were not overridden. This was not a passed
  production launch.
  [Snap Wayland policy](https://github.com/canonical/snapd/blob/master/interfaces/builtin/wayland.go)

## Follow-up on the same Ubuntu target

The recreated 2160p HEVC fixture matched the first run's SHA-256
`ae771107c64459098d6473a0d84db2a932f14b078ddce77f4167339d24a405b5`.
The 720p30, three-second, video-only HEVC control was Main/8-bit with SHA-256
`f119896c3dbca09a543768f5f8340305ef2139449319c9fdf30908be9616062d`.
The previous visual, H.264/VP9, and audio observations were not repeated.

| Probe | Result on the tested target |
| --- | --- |
| Kernel and normal device permissions | `rpi-hevc-dec` at `/dev/video19` and its paired `/dev/media1` were available to the non-root video-group user. `S265` means parsed slices and stateless requests. Capture is Broadcom tiled 8/10-bit. Node numbers can change. |
| Ubuntu FFmpeg and VA-API | FFmpeg `8.0.1-3ubuntu2` exposes `hevc_v4l2m2m`, a stateful wrapper, not Pi Request decoding. Explicit selection reported no valid device for the fixture. `vainfo` could not initialize `v3d_drv_video.so`, absent from the tested Mesa package. GPU rendering was unaffected. |
| Stock GStreamer | `v4l2slh265dec` (Bad Plugins `1.28.2-1ubuntu1.2`) registered both nodes and negotiated SAND128 `DMA_DRM` / `NV12:0x0700000000000004`. Output pool configuration failed before preroll with `fakevideosink`, `waylandsink`, and `glimagesink`. |
| GStreamer allocation diagnostic | An `appsink` using a generic pool and VideoMeta passed allocation with no GStreamer/kernel changes. Both queues streamed on, media request allocation and compressed input queueing succeeded, then `VIDIOC_QBUF` for `CAPTURE_MPLANE` returned `EINVAL` for both fixtures. No request was submitted or picture dequeued. The format request used two planes for uppercase `NC12`, but the kernel returned one. The plane discrepancy is diagnostic, not proof of the cause. The process had an outer timeout in addition to the bus deadline. |
| Canonical Chromium | Exact stable and reviewed beta/edge recipes omit Linux ARM64 `use_v4l2_codec`. Stable and edge binaries have VA-API markers, not the V4L2 backend markers. Linux software fallback does not decode HEVC. The snap shell could open the video node and CMA heap, but could not open the media-controller node. A different socket or runtime flag cannot provide a missing backend. |
| Official Google Chrome ARM64 | Signed `158.0.8127.107-1` stock payload, temporarily extracted without package, repo, or setuid helper installation. WebGL2 used V3D at physical 1080p60. Advertised no video decode profiles. Both HEVC layouts again had 0×0, zero frames, AAC only. A separate startup-only test succeeded on the ordinary #62 socket. A non-root renderer had nested PID namespaces, `NoNewPrivs=1` and `Seccomp=2`. This was not a media retest or production package qualification. |

The Ubuntu follow-up did not establish standalone hardware-decoded frames,
sustained decode speed, correct colors, or successful import of tiled frames.
Neither opening devices nor an advancing audio clock counts as proof of decode.

[Linux stateless V4L2](https://www.kernel.org/doc/html/latest/userspace-api/media/v4l/dev-stateless-decoder.html) ·
[GStreamer HEVC decoder](https://gstreamer.freedesktop.org/documentation/v4l2codecs/v4l2slh265dec.html) ·
[GStreamer format table](https://github.com/GStreamer/gstreamer/blob/1.28.2/subprojects/gst-plugins-bad/sys/v4l2codecs/gstv4l2format.c) ·
[Ubuntu Mesa files](https://packages.ubuntu.com/resolute/arm64/mesa-libgallium/filelist) ·
[Canonical recipe](https://git.launchpad.net/~chromium-team/chromium-browser/+git/snap-from-source/tree/args.gn?id=249ba2ccf71be6a966c69e3aa665b92642588335) ·
[Chromium build defaults](https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.88/media/gpu/args.gni)

## Maintained alternative assessment, not physical tests

- The official Trixie ARM64 Chromium reviewed was
  `1:156.0.8078.114-1~deb13u1+rpt1`. It enables V4L2 but filters out
  Request-capable stateless devices. The official FFmpeg
  `8:7.1.5-0+deb13u1+rpt2` and GStreamer Bad `1.26.2-3+rpt4+deb13u3`
  carry Pi Request or tiled-capture/display support. Neither changes what
  Chromium uses. Pi OS and its independent decoder remain untested here.
  [Official Pi index](https://archive.raspberrypi.com/debian/dists/trixie/main/binary-arm64/Packages.gz) ·
  [Chromium Request-device filter](https://github.com/RPi-Distro/chromium/blob/db54202631e3f4b5ee94d29021cbc67d72f71f4e/debian/patches/rpi/v4l2-do-not-advertise-stateless-codecs.patch)
- The read-only `sslivins/chromium-rpi-hevc` review found changes to decoder
  advertising/selection, HEVC slice controls, and tiled frame import. Its
  `.79-hevc1` report targeted Pi OS 1080p, not Ubuntu 4K, and its Ubuntu report
  showed wrong pictures despite hardware selection. No external binaries were
  used. Do not adopt a browser, FFmpeg, GStreamer, or kernel fork.
  [Patch reference](https://github.com/sslivins/chromium-rpi-hevc/releases/tag/chromium-156.0.8078.79-1-rpt1-hevc1) ·
  [Ubuntu interoperability report](https://github.com/sslivins/chromium-rpi-hevc/issues/81)
- WPE uses GStreamer for HTML media, but Ubuntu Resolute has no WPE/Cog, and
  Trixie's WPE 2.48.3 has open security issues and older sandbox bindings
  that omit these decoder nodes. Upstream WebKit has a device-binding fix.
  Ubuntu WebKitGTK includes it but is a different port, untested here, and
  does not remove the independently observed Ubuntu decoder failure.
  [Ubuntu release status](https://ubuntu.com/security/CVE-2026-112626) ·
  [Debian WPE security status](https://security-tracker.debian.org/tracker/source-package/wpewebkit) ·
  [WebKit device-binding fix](https://bugs.webkit.org/show_bug.cgi?id=311007)

## Restoration and evidence limits

The initial campaign removed its account, profiles, transient units, PAM file,
fixtures, payloads, and probe-only packages, and restored tty1. Graphics and
ALSA diagnostic packages were retained. The Chromium snap had automatically
installed CUPS and opened TCP 631. Both print services were disabled and the
listener was verified absent. The follow-up removed its temporary staged
payloads and fixtures. Installed package/version fingerprints matched before
and after that run. The two runs ended with functioning SSH, sudo, normal tty1,
and no failed units or remaining probe listeners. No OS, browser package,
network settings, or kernel were replaced during the follow-up.

The measurements are historical physical evidence tied to the tested versions.
Neither the test harness nor the raw logs are production payloads. Hosted CI
checks documentation and software only and does not qualify video or HDMI.
