# Ubuntu production browser decision (#93)

On 2026-12-04 the maintainer selected official Google Chrome Stable ARM64 as
the sole production browser on Ubuntu. Reuse the Chromium SceneCanvas, existing
#64 controller and PAM/labwc session. The decision did not authorize a fallback
browser or changes to host packages, browser profiles or durable application data.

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

## C3a exact-candidate native run

On 2026-12-04, `1728b0f0250611a60a43b3a1ccc4d5035c211d85` passed independent
software re-review and the authorized C3a native campaign. The final review
verified that the packaged runtime rejects development browser mappings before
constructing playback. Missing or disabled configuration remains catalog-only.

The campaign used the existing Ubuntu ARM64 Pi PAM/labwc session and locked
appliance UID. A transient systemd unit mounted the unmodified, extracted
`google-chrome-stable:arm64` `158.0.8127.107-1` payload at its canonical path.
The package SHA-256 was
`5219b93ae567c8ccc4e80626d1c5f959147222caee961b8efa6bd2f60f1b9fa5`,
as verified against the signed index in #66. Resolved dependencies and two
fresh private profile roots were isolated from the actual host installation.
The probe used `ChromiumController.managed`, not a second launcher, and the
candidate's `ReadOnlyPaths`, `PrivateTmp` and `KillMode` policy.

- Both trust contexts used native Wayland, a loopback-only CDP listener and
  normal `chrome` AppArmor attachment. Renderer checks confirmed non-root
  nested PID namespaces, `NoNewPrivs=1` and `Seccomp=2`. Invalid profile modes
  and missing session authority failed closed.
- All 100 alternating native document switches retired the previous process
  and CDP listener. Maximum observed retirement was 0.305 s. Per-launch
  residual scratch and persisted metrics files and bytes were zero. The
  transient unit reported a 251.8 MiB peak.
- All 20 abrupt owner SIGKILLs retired the cgroup, including two separate-session
  children per launch. No old CDP socket, live browser or private temp subtree
  survived. Installed runtime, graphics and web service PIDs were unchanged.

These are C3a native lifecycle results. No browser package was installed and
managed playback was not enabled. C3c still owns the installed package and
update delta, and #66 Phase B and #31 remain open.

## C3c predecessor check

The reference Pi was still running the Phase A application version
`0.1.0.dev0`. In read-only inspection it had neither `gir1.2-gtk-3.0` nor
`gir1.2-gtklayershell-0.1`. The C3c installed-host preflight returned
`update_prerequisites_missing` with no plan. It made no package or service
changes. The matching Ubuntu software lane exercises the same preflight with
mpv absent. The Pi's existing mpv and Snap packages are not removed.

## C3c installed-browser qualification

On 2026-12-04 UTC, the maintainer authorized only host package installation and
an isolated installed-browser qualification on the reference Pi. The test used
`abb7dd041dac96fbca91e061339cf1c66a8a25a1` and its wheel with SHA-256
`ba295de96e99dabab6ff3b170f473ba606f174b050203a02be2b67350d508162`.
The Raspberry Pi 5 (8 GB) ran Ubuntu Server 26.04.1 ARM64,
`7.0.0-1024-raspi`, labwc `0.9.3-1`, wlroots `0.19.2-1`, Wayland client
`1.24.0-2` and systemd `259.9-0ubuntu0.1`. Its existing PAM/logind appliance
session drove the LG TV on HDMI-A-2 at 1920×1080/60 Hz and scale 1.

| Installed package (ARM64) | Version | APT authority |
| --- | --- | --- |
| `google-chrome-stable` | `158.0.8127.107-1` | Google Stable |
| `gir1.2-gtk-3.0` | `3.24.52-0ubuntu1` | Ubuntu Resolute main |
| `gir1.2-gtklayershell-0.1` | `0.10.0-1` | Ubuntu Resolute universe |

APT installed 37 packages including dependencies, upgraded and removed none,
and `dpkg --audit` and verification of the three named packages were clean.
The installed launcher reports Chrome `158.0.8127.107`. The downloaded Chrome
archive matched the signed ARM64 index and the C3a package bytes (SHA-256
`5219b93ae567c8ccc4e80626d1c5f959147222caee961b8efa6bd2f60f1b9fa5`).
The December 4 InRelease signature used subkey
`0E225917414670F4442C250DFD533C07C264648F` under Google's primary
`EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796`. The root-owned,
source-scoped keyring and deb822 entry remained valid after Google package
setup, with no duplicate source or globally trusted Chrome key. The installed
version equalled the refreshed official candidate, and the upgrade-only
simulation had nothing to apply. The actual predecessor's read-only
`installed_managed` host preflight now returned a plan with all prerequisites
installed. This is not a managed forward update or activation.

Ubuntu periodically refreshes APT, but its effective unattended-upgrade
origins on this host exclude Google. The operator must follow the
[Chrome security update policy](../operations/installation.md#chrome-apt-authority-and-security-updates-93-c3c).
Check daily, apply security updates within 24 hours (sooner if actively
exploited), verify the package, and restart the runtime in the same separately
approved maintenance window when it is using Chrome. No automation or service
policy was changed.

The installed Chrome executable ran at its canonical path, with no browser
payload bind mount, under a transient systemd unit using the packaged runtime's
UID, control-group kill, private temp and read-only metrics policy. The unit
bound only a disposable home over the appliance home, loaded the exact wheel
code, and could not access managed configuration or database state.

| Check | Result |
| --- | --- |
| Wayland and GTK | Managed socket ready. System GTK3 initialized and layer-shell reported support. No input or overlay interaction was tested. |
| Browser authority and sandbox | Separate managed profiles for the trusted and untrusted contexts and loopback-only CDP. Ubuntu's ordinary `chrome (unconfined)` AppArmor label attached to the canonical executable. This label permits sandbox setup and is not an enforcing AppArmor profile. The actual renderer PIDs in both contexts had a non-root UID, nested PID namespaces, `NoNewPrivs=1` and `Seccomp=2`. |
| Trusted portrait pair | The real image adapter reported decode and reaped the helper. Its listener was gone. The two synthetic portraits remained visible in the compositor capture from the enabled HDMI output, and Chrome reported a 1920×1080 logical viewport at DPR 1. |
| Isolated web | The web adapter displayed a local fixture on that output, with no access to the trusted browser's test cookie for the same origin. |
| Retirement and safe black | Two ordinary retirements and one induced browser-leader death left no live Chrome process, old CDP listener or launch scratch. Recovery displayed the web fixture again. Compositor captures were entirely black before the first launch, between owners, after the crash and after final retirement. Longest measured retirement was 0.283 s. |
| Resource and preservation | No metrics files or per-launch scratch accumulated. The transient unit peaked at 332.1 MiB and was removed along with its disposable home. Before/after checks matched for the managed configuration, DB, active release, Snap package and profile data, and the runtime/graphics/web and snapd service invocations. |

The first probe never launched because its script was in the private-temp
namespace's hidden `/var/tmp`. A second attempt displayed the retained pair
but did not identify renderers with an argv heuristic. The successful run
staged the probe under `/run` and used Chrome-reported renderer PIDs
verified against kernel cgroup and sandbox state. Neither correction changed
the product, the installed package or its confinement. GTK reported that
the accessibility bus was absent, but Wayland GTK/layer-shell initialization
passed. The focused local installer, Chromium, image and web checks had 149
passes (including the mpv-free update preflight test) and six root-only skips.

Independent review passed for the isolated result. It confirmed the wheel
payload against the tested source, package integrity and signing authority,
all seven captures, the sandbox evidence and before/after state.

This qualifies the installed browser inside the isolated service envelope on
the native output. It does not replace the required managed-service evidence.
The predecessor `0.1.0.dev0` stayed active, the candidate wheel carries the same
version, and no clean install, managed forward update, service restart or
playback activation was attempted on the Pi. A real forward update needs a
distinct newer authenticated candidate, a verified backup and a separately
approved controlled run. The packaged runtime deliberately rejects enabled
playback configuration at this pin. Activation evidence must respect that
fence. Reuse the historical Snap Phase A evidence for the unchanged PAM/logind,
compositor and HDMI foundations, and the exact C3a native campaign for repeated
switch and abrupt-owner-death coverage. Neither supplies installed production
Chrome cutover evidence. Keep C3c's managed-service gate, #66 Phase B, #31,
#76 video/audio qualification and #194 native 4K open.

## C3c managed forward update

On 2026-12-04 the public updater advanced `piserver` from the exact Phase A
`0.1.0.dev0` installation to the independently reviewed
[`v0.1.0.dev2` prerelease](https://github.com/stef-k/PostcardScene/releases/tag/v0.1.0.dev2).
The immutable candidate source was `e756534073d50da43db713daf7741a1fb3db89ba`.
The [Native release workflow](https://github.com/stef-k/PostcardScene/actions/runs/47290423405)
built and published the authenticated archive. Published archive and wheel
SHA-256 values were `3c7e8bfc28f3ead2c50787fc3d5ba4059f035d980e81c9da1e713440175390be`
and `99b8a7f804cbb3c7e1cb481031427c02706747919557011edbf2ca007a8953f1`.
The earlier `v0.1.0.dev1` tag failed five release tests that assumed the
fixture wheel was still `dev0`. It was never published or deployed. `dev2`
corrected the fixture expectations and retained the same application and installer code.

- The live predecessor wheel matched the Phase A SHA-256
  `029f3f618f0562997b3283dfe8e23db2c38d380583fc4206bcb2f06f9f892934`.
  The Phase A builder also reproduced the original archive and wheel hash.
  Both installed versions used SQLite application ID `1347633998` and
  `0012_backup_policy`. This was a real forward release change with no schema
  transition. The verified predecessor archive, identified by SHA-256
  `db59d9a227527660d5636675bd564bb7f599d096d4423c5306d60ea73b279c2c`,
  matched the live logical database, configuration and signing key before use.
- The published target passed exact predecessor recognition and installed-host
  preflight. The Chrome and GTK package-integrity checks were clean. Chrome
  matched the signed Stable ARM64 candidate `158.0.8127.107-1`, with no hold
  or pending Chrome upgrade. Google is excluded from effective unattended
  upgrades, so the existing daily check and 24-hour patch policy still applies.
  The updater installed no host packages. The Pi retained its existing mpv
  and Snap, and the separate software preflight exercised mpv absence.
- `install.py update --recovery-archive` completed successfully in 58 seconds.
  Graphics, runtime, web and the backup timer restarted through the updater
  and came back active/enabled. Only the target release remained active and
  no update phase file remained. Installation-critical doctor checks and the
  target `db check` passed. The loopback login page returned 200. No password
  was used or reset. All logical DB rows, including the Administrator verifier,
  and the config, key, service identities and existing Snap trees matched before
  and after. `snapd` and SSH invocation IDs were unchanged.
- The existing managed home gained only the two private Chrome profiles. The
  deployed runtime retained control-group kill and had private temp and both
  read-only BrowserMetrics mounts. On the real managed Wayland output a
  post-update capture was entirely black at 1920×1080 with playback disabled.
  This is managed update and disabled-service evidence. Explicit opt-in and
  integrated playback require the separately qualified activation candidate.
