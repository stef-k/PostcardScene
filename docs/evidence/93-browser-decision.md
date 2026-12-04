# Ubuntu production browser decision (#93)

On 2026-12-04 the maintainer selected official Google Chrome Stable ARM64 as
the sole production browser on Ubuntu. Reuse the Chromium SceneCanvas, existing
#64 controller and PAM/labwc session. No fallback browser and no changes to
existing host packages, browser profiles or durable application data.

## Why XtraDeb was rejected

The 2026-12-04 review verified the XtraDeb PPA's signed Ubuntu 26.04 ARM64
index against fingerprint `5301FA4FD93244FBC6F6149982BB6851C64F6880`.
It found a native, publicly built package and a successful read-only dependency
simulation (36 new packages, no upgrades or removals). This was a security
update decision, not a package-availability or runtime failure.
[ARM64 build](https://launchpad.net/~xtradeb/+archive/ubuntu/apps/+build/34026103)

- The signed PPA offered `156.0.8078.114-1xtradeb1.2604.1` with no newer ARM64
  build published or pending at that check. The package used the Extended
  Stable branch. On that same branch Google had released `156.0.8078.129`
  with security fixes on December 1 and Debian accepted the corresponding
  Chromium security source on December 3.
  [ARM64 publication history](https://api.launchpad.net/1.0/~xtradeb/+archive/ubuntu/apps?ws.op=getPublishedBinaries&binary_name=chromium&exact_match=true&distro_arch_series=https%3A%2F%2Fapi.launchpad.net%2F1.0%2Fubuntu%2Fresolute%2Farm64) ·
  [Debian security source](https://tracker.debian.org/news/1832290/accepted-chromium-15608078129-1deb12u1-source-into-oldstable-security/)
- The first XtraDeb ARM64 build carrying a fix for actively exploited
  CVE-2026-125350 arrived November 23, roughly 14 days after disclosure.
  XtraDeb's stated package testing covered amd64 only. Ubuntu's default
  unattended-upgrades set did not include that PPA.
  [November disclosure](https://chromereleases.googleblog.com/2026/11/stable-channel-update-for-desktop_018223192.html) ·
  [XtraDeb maintenance policy](https://xtradeb.net/about/)

No XtraDeb browser was launched on the reference Pi after the security finding.
This comparison does not imply runtime or sandbox failure on that package.

## Retained native and historical evidence

The [December 3 standalone Chrome probe](https://github.com/stef-k/PostcardScene/issues/66)
used signed Google Stable `158.0.8127.107-1` ARM64 on Ubuntu Server 26.04.1,
Raspberry Pi 5 and native 1920×1080 at 60 Hz. It did not install the package or
enable playback. The stock run retained 158 metrics files allocating 632 MiB
and observed one `cleanup_failed` during rapid switching, after the 50th
progress checkpoint. The saved traceback ends at native process retirement
before temporary-directory or profile cleanup, but does not identify which
inner check failed. The next stock run passed 100/100. With isolated service
temp and the two metrics directories mounted read-only, 100/100 normal switches
and 20/20 abrupt owner deaths passed with no leftover live browser, CDP listener,
private scratch or metrics. These results belong to the standalone probe,
not the managed runtime or installed package.

The [original Snap Phase A evidence](66-pi-phase-a.md) remains the historical
implementation prerequisite. Its later scope retirement campaign at
`6e5cccf529c61fe72a796b2e613061e79a402d67` successfully retired the browser
but left 300 singleton entries over 100 ordinary stops and 80 over 20 abrupt
owner deaths. No historical run is an installed Chrome or Phase B pass.

## C3a local validation

With Chrome Stable `158.0.8127.107-1` on x86-64 Mint, the native controller
ran two isolated headless contexts in disposable systemd user services. With
`KillMode=control-group`, `PrivateTmp=yes`, and `ReadOnlyPaths` on the two metrics
directories, 100 alternating normal retirements completed with no surviving
process or old CDP socket, zero residual per-launch scratch and zero metrics
files. The longest observed retirement was 0.257 s. Twenty forced owner deaths
also retired all live children, including two separate-session helpers per
launch, and old CDP listeners. No launch temp appeared in the host `/tmp`.
The software regression for delayed group-exit confirmation failed under the
old half-second bound and passed under the new bound. It does not identify the
exact cause of the one historic Pi failure. This was headless software evidence,
not an exact-candidate ARM64/Wayland or installed service pass.
