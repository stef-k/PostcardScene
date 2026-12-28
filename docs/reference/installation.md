# Installation and diagnostics — technical reference

[User guide](../operations/installation.md) · [Architecture](../architecture.md) · [Contributor guide](../development.md)

## First installation

Use a dedicated ARM64 host. The [tested display setup](../display-hardware.md#qualification-status)
uses a Pi 5 with Ubuntu Server 26.04.1, Google Chrome Stable and 1080p HDMI.
Keep SSH or another independent console open. Installation takes over tty1
and can stop the desktop login screen. Save work and end desktop sessions first.

1. Check [host requirements](#read-only-managed-host-preflight-139).
   Install the distribution's `python3` and `python3-venv` packages and
   [signed Google Chrome Stable ARM64](#chrome-apt-authority-and-security-updates-93-c3c)
   on Ubuntu. Allow network access for package downloads.
2. [Download and verify the release](#verified-github-release-bundles-143).
   Use the extracted bundle on the appliance. Keep it intact for maintenance.
3. On a clean host, run `python3 -B install_preflight.py` from the bundle.
   Resolve reported problems and review the planned changes. Then run
   `sudo python3 -B install.py install` and create your PostcardScene
   administrator at the prompts. [Interrupted the prompts?](#managed-initial-installation-140)
4. [Enable the frame](#enable-the-frame) and [choose photos](../composition.md#prepare-a-photo-presentation).
   A black screen before you select a show is normal.

For existing installations use [update](#managed-forward-update-177),
[backup](#manual-sensitive-backups-158), [restore](#managed-same-version-restore-170),
[removal and reinstall](#managed-remove-and-reinstall-142) or
[permanent removal](#start-over-permanently).

### Enable the frame

The initial configuration has no approved folders and leaves playback off.
On the tested Ubuntu setup, use `sudoedit /etc/postcardscene/config.py`.
Keep the existing database, key and trusted host settings. Replace the
empty media roots setting and add the two playback settings below.
Use your actual [approved media directory](../sources.md#before-adding-a-filesystem-source).
The `postcardscene` user needs read and directory traversal access.

```python
MEDIA_ALLOWED_ROOTS = ["/srv/postcardscene-media"]
PLAYBACK_LAUNCH = "managed"
PANEL_POWER_RUNTIME_ENABLED = True
```

With a single HDMI display, start with **Automatic**. Check
[display settings](display.md#display-settings-and-status) before enabling a
schedule. Audio stays off unless you [configure HDMI sound](runtime.md#video-hdmi-audio-76).

```bash
sudo systemctl restart postcardscene-web.service postcardscene-runtime.service
sudo systemctl status postcardscene-graphics.service postcardscene-runtime.service postcardscene-web.service
sudo /opt/postcardscene/venv/bin/postcardscene-doctor
```

Check each service is active. When run as root, the [doctor](#installed-read-only-diagnostics-141)
can report `graphics / capability_unavailable` and exit 1 because the display
probe runs only as the runtime user. Check the screen and investigate any
other warnings.

On labwc 0.9.3, press **F12** or move the pointer to the bottom edge,
choose **Set up frame**, then sign in and open **Presentations**. See
[local controls](runtime.md#setup-on-the-appliance) if setup is missing.

### Connect from another device

The default web interface listens only on the appliance. On a computer
with SSH access, substitute your Linux login and the appliance address.

```bash
ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 user@appliance
```

Leave that terminal open. Visit <http://127.0.0.1:8080/> on that computer
and use your PostcardScene login. Press Ctrl-C in the terminal when done.
For a permanent network address, use the
[same-host HTTPS proxy configuration](runtime.md#production-control-plane-131).
See [administrator recovery](runtime.md#local-administrator-recovery-133)
if you forgot your password.

## Release inputs (#138)

CPython 3.12–3.14 is the application compatibility boundary. Generic
Linux CI is Python evidence only; Raspberry Pi ARM64/graphics/device support
still requires the owning physical validation gates.

The versioned application input is `postcardscene-<version>-py3-none-any.whl` plus
`runtime-requirements.txt`, generated from the exact `uv.lock`. Installation must
use hashes and binary dependencies only, followed by the wheel with `--no-deps`;
a missing compatible dependency wheel fails rather than compiling on the target.
No configuration, signing key, database, cache/profile or backup belongs in these
release inputs.

The GitHub Release artifact set is one native archive, the same application wheel
for audit/development, and external `SHA256SUMS`. No optional SBOM is adopted in
this change; dependency/security assessment remains with #135.
See [development checks](../development.md#release-input-development) and the
[release contract](../architecture/installation-recovery-and-operations.md#deterministic-release-inputs-138).

## Verified GitHub Release bundles (#143)

Choose a release from [GitHub Releases](https://github.com/stef-k/PostcardScene/releases).
Use the guide at that tag for older versions. Development builds may lack
the setup recovery and purge commands below. If the release you need is
unpublished, wait for its assets.

On the appliance, using the GitHub CLI, replace `0.1.0` with the published
version without its leading `v`. Run each step only after
the previous one succeeds. Use a new directory for every download.

```bash
version=0.1.0
mkdir -m 700 postcardscene-download && cd postcardscene-download &&
gh release download "v$version" --repo stef-k/PostcardScene \
  --pattern "postcardscene-$version-linux-native.tar.gz" \
  --pattern "postcardscene-$version-py3-none-any.whl" --pattern SHA256SUMS &&
sha256sum --check --strict SHA256SUMS
```

**Stop if checksum verification fails. Verify before executing any extracted
installer or support code.** Obtain `SHA256SUMS` through the trusted GitHub Release
channel alongside the archive; the internal manifest cannot authenticate its own
containing archive. Checksums establish correspondence to that release authority,
not an independent publisher signature.

Require **OK** for both the archive and wheel. In the same terminal,
extract into an empty directory as your normal user.

```bash
mkdir -m 700 bundle &&
tar --extract --gzip --file "postcardscene-$version-linux-native.tar.gz" \
  --directory bundle --no-same-owner --no-same-permissions &&
cd bundle
```

Keep all extracted files together, including the wheel, requirements,
installer helpers and manifest. Store downloads and logs outside this
directory. Continue with [first installation](#first-installation) step 3
or [update](#managed-forward-update-177).

### Release verification details

The native workflow requires the exact `v<project.version>` tag, a clean
checkout and uv 0.13.5. Pushing that tag or running the workflow on it
publishes automatically through a draft. Development and prerelease versions
become GitHub prereleases. Final versions become normal releases.
Inspect any incomplete draft before recovery. Existing releases are never
overwritten. See the [complete bundle inventory](../architecture/installation-recovery-and-operations.md#deterministic-release-inputs-138).

The fixed schema-1 manifest records version/tag/source SHA, package Python range,
managed target classes, packaged SQLite application/Alembic identity, and exact
size/SHA-256 for every other member. It does not hash itself.
`install_inputs.py` checks this closed schema and extracted member set before
host/preflight helper execution or any install/remove/update host mutation.
The input validator itself first passes the code-owned pin in `install.py`;
all existing helper/requirements pins remain mandatory. `install.py` is the
initial bootstrap authority authenticated by the external archive checksum;
it does not pin the manifest, avoiding circular trust.

Archive construction uses sorted regular flat members, mode 0644, zero UID/GID,
empty owner names, USTAR metadata and the source commit timestamp for tar/gzip
and `SOURCE_DATE_EPOCH` for wheel building. The build rejects unsafe or unexpected
archive members before extracting. Reproducibility is scoped to identical source,
pinned tools and compression/build environment; different upstream tool/platform
bytes are not assumed identical. Every rebuild/repack with different bytes is a
new candidate requiring fresh external checksums and smoke evidence. Never reuse
an earlier archive checksum or readiness result.

Quality and release smoke consume the just-built archive, verify external sums,
safely extract its exact fixed members, validate installer pins/manifest and the
`install`/`remove`/`update` surface, then install its binary hash-locked dependencies and
wheel in a fresh supported Python venv. Installed metadata, entry points and
assets are checked outside the checkout. This is generic Linux artifact evidence;
the existing privileged lane owns real two-UID remove/reinstall evidence. Neither
proves ARM64 provisioning, physical Pi/HDMI behavior or final security closure.
The release includes the [MIT license](https://github.com/stef-k/PostcardScene/blob/main/LICENSE)
and [Bootstrap and Popper notices](https://github.com/stef-k/PostcardScene/tree/main/src/postcardscene/web/static/vendor/bootstrap-5.3.8)
in the application wheel. The installer fetches the locked Python packages separately.

### Certificate trust maintenance (#190)

The [uv advisory](https://github.com/advisories/GHSA-hq85-5cpj-mr62) affects the
CLI's bundled roots before 0.13.4. CI/release now pin 0.13.5; the separate
`uv_build==0.12.10` backend and runtime lock/export are unchanged. Application
dependencies contain neither pip nor certifi, and uv project venvs remain pip-less.
Managed install/reinstall/update and archive smoke create a distro-Python venv,
then bootstrap pip 26.2.2 with vendored certifi 2026.10.19 before dependency fetches.
The [Python advisory](https://discuss.python.org/t/109576) supplies its exact wheel
URL and SHA-256: an affected seed pip must verify that hash before installation.
Failure stops staging. No system Python packages are changed.

The native archive carries this installer contract, rather than a bundled uv,
Python, pip or certificate store; the application wheel contains no trust bundle.
The host owns APT and browser trust. Keep host and Chrome security updates current. This patch does not establish browser/OS trust health
or demonstrate exploitation. On 2026-10-22 the repository had no published GitHub
releases or tags, so there is no existing artifact to reissue and no version bump.
Future release candidates must include this fix and fresh final-byte checksums.

## Read-only managed-host preflight (#139)

Run `python3 -B install_preflight.py` from the source/native support files, or add
`--json` for the frozen result schema (`ok`, fixed `reasons`, nullable `plan`).
This standalone stdlib module needs no installed PostcardScene or root execution.
#140 `install.py` consumes `preflight()` directly; #143 ships the module
beside it. Exit 0 means the clean host has a representable provisioning plan;
exit 1 means inspection failed and there is no plan. It does not mean packages
are already installed, conflicts resolved, or physical playback validated.

| Managed target (Raspberry Pi 4/5-class ARM64) | Package authority |
| --- | --- |
| Ubuntu Server 24.04 LTS / Noble | Ubuntu archive tools and host-installed Google Chrome Stable ARM64. |
| Ubuntu Server 26.04 LTS / Resolute | Same authority and native runtime contracts. |
| Raspberry Pi OS 64-bit / Debian 13 Trixie, preferably Lite | Debian/Raspberry Pi archive tools only. No qualified production browser. |

Point releases retain these release identities. Exact `ubuntu` with its matching
release/codename, or `debian`/`raspbian` 13 with `trixie`, are recognized; `ID_LIKE`
does not authorize derivatives. Machine ARM64, 64-bit bootstrap userland and dpkg
`arm64` must agree. Containers, WSL and hosts without systemd PID 1 are rejected.
This is the managed target matrix, not proof of Raspberry Pi model or HDMI support.

[Installed Phase B](../evidence/66-pi-phase-b.md) verified the native
Chrome session on Ubuntu Server 26.04.1 ARM64 with the Pi 5 at 1080p.
Other host combinations in this table have no equivalent physical qualification.
SceneCanvas needs no mpv package or launch setting. Clean install and update
preflight ignore mpv and never uninstall it.
Video on Ubuntu 26.04.1 ARM64 / Pi 5 has a separate #76 compatibility boundary.
HDMI audio is an opt-in runtime setting and needs the nominated PCM to be
accessible to the runtime user. See [video HDMI audio](runtime.md#video-hdmi-audio-76).
Native 4K HDMI remains intended but physically unqualified and is not a V0
gate. See the [display qualification status](../display-hardware.md#qualification-status)
and the separate [video compatibility notes](../composition.md#video-compatibility).

Clean preflight rejects any existing entry at `/home/postcardscene` before
mutation. The existing `/home` parent must be local, root-controlled and
searchable by the service UID. Preflight does not create a home or profiles.

The fixed apt set includes `labwc`, `wlr-randr`, `wlopm`, `ddcutil`,
`v4l-utils` (owns `/usr/bin/cec-ctl`), `python3`, `python3-venv`, `python3-gi`,
`gir1.2-gtk-3.0`, `gir1.2-gtklayershell-0.1`, `systemd`, `systemd-sysv`,
`libpam-systemd` and `libseat1`. Native tool paths are `/usr/bin/<tool>`. Default seat authority
is logind; both seat choices require active logind/PAM for the user runtime
directory. `--seat seatd` explicitly adds `seatd` and a socket access
provisioning action, without automatic fallback. The packaged #62 PAM/VT
and seatd templates remain authority for later installation.

`/usr/bin/python3` must already provide distro-owned CPython 3.12–3.14 and
importable venv/ensurepip with an available pip version. Missing bootstrap support
fails `python_bootstrap_required`; an operator must supply the distro prerequisite
before retrying. Preflight never creates a venv or installs into system Python.
Missing native tools return `install_required` only when cached apt candidates
have supported origins. No apt update/download is performed. Candidate and
installed versions must be represented by the official Ubuntu ports/archive/
security or Debian deb/security/Raspberry Pi archive URLs; custom mirrors and
locally supplied package versions require explicit operator resolution.

A distro prerequisite needs a healthy ARM64 or architecture-independent
dpkg record matching the installed version in APT policy. A foreign record
alone does not satisfy it. To catch broken indirect dependencies, preflight
also reads dpkg error and installation states for **all host packages** with
`dpkg-query`. Even an unrelated package awaiting reinstallation, configuration
or trigger processing blocks install, reinstall and update. Healthy multiarch
records and residual configuration files are allowed. The installer does no repair.

For a package preflight failure, including `package_state_invalid`,
read the findings from `dpkg --audit` even if it
exits successfully. Resolve incomplete package operations and check installed
versions against `apt-cache policy`. Once all direct packages are present,
preflight runs a read-only `apt-get -s check` across
the host. Resolve any unmet dependencies before retrying if preflight reports
`package_dependencies_invalid`.

Installed executable authority is checked against dpkg ownership/integrity and
root-controlled paths before bounded version probes. Missing installed executables and malformed versions fail closed. The two
Wayland clients use package metadata so no compositor is required. Ubuntu
preflight checks the separately installed [Chrome APT prerequisite](#chrome-apt-authority-and-security-updates-93-c3c)
without launching the browser.
Installed labwc retains #62's 0.7.1 floor; no new media/panel version minimum is
invented. Package presence cannot prove seat, codec, audio, CEC or DDC behavior.

The installed roots in the table below, plus `/opt/postcardscene`, are
inspected only through existing ancestors/targets. Symlinks, foreign/writable
ancestors and unrecognized existing roots fail closed. Supported local persistent
filesystems are ext2/3/4, btrfs, xfs, f2fs and zfs; `/run` may also use tmpfs.
Unknown/network mounts are rejected before inspecting their installation paths.
Standalone preflight rejects existing PostcardScene accounts, units and
installation roots. Use the installer directly for a managed reinstall. Loaded tty1 getty or
display-manager units produce explicit `reserve_tty1`/`resolve_display_manager`
actions, not implicit permission to stop or disable them.

This snapshot makes no package/user/config/service/database mutation, recursive
root scan or repair. Commands use fixed argv, a clean environment, five-second
limits and 256 KiB output caps; failures omit raw output, identities and paths.
The installer repeats these checks before making changes.
Fixture tests and local Ubuntu x86/WSL rejection/package-query observations are
software evidence only. ARM64 boot, real seat/device access and physical display
validation remain with #66/#116/#127 and the release-candidate gates.

Package evidence checked for #139: [Ubuntu release families](https://packages.ubuntu.com/),
[Noble labwc 0.7.1/arm64](https://packages.ubuntu.com/noble/labwc),
[Resolute wlopm](https://packages.ubuntu.com/resolute/wlopm),
[Trixie labwc](https://packages.debian.org/trixie/labwc),
[v4l-utils arm64 file list](https://packages.debian.org/trixie/arm64/v4l-utils/filelist),
and [Raspberry Pi OS Trixie images](https://www.raspberrypi.com/software/operating-systems/).
These are package/provisioning evidence, not hard-coded current version promises.

### Chrome APT authority and security updates (#93 C3c)

On Ubuntu the host owner installs and updates only `google-chrome-stable:arm64`
from Google's signed Stable APT repository. It is a separately obtained vendor
package and is not included in the PostcardScene archive. Do not fetch a browser
from a PPA, choose another Chrome channel, or uninstall a previously installed
browser as part of this migration.

Use Google's [Linux package-signing instructions](https://www.google.com/linuxrepositories/)
and export only the verified primary key
`EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796` into the root-owned
`/usr/share/keyrings/google-chrome.gpg`. Use a source-specific keyring, not a
globally trusted key. Reconcile any existing Google entries instead of adding
a parallel source or replacing unrelated host configuration. The package's
canonical `/etc/apt/sources.list.d/google-chrome.sources` uses:

```text
Types: deb
URIs: https://dl.google.com/linux/chrome-stable/deb/
Suites: stable
Components: main
Architectures: arm64
Signed-By: /usr/share/keyrings/google-chrome.gpg
```

With the signed source configured, refresh APT, check the candidate comes only
from that source, and install the ARM64 package before PostcardScene preflight:

```bash
sudo apt-get --error-on=any update
apt-cache policy google-chrome-stable:arm64
sudo apt-get install --no-install-recommends --no-remove google-chrome-stable:arm64
```

Preflight validates the effective APT source, single Google signing authority,
cached signed Release index, current cached candidate and the package-owned
native launcher and executable. It runs no APT refresh or package mutation.
`chrome_package_required` means the operator must install it first.
`chrome_apt_authority_invalid` means to repair the verified source, key or
authenticated cache. `chrome_security_update_required` means the installed
version differs from the verified candidate. A cached index does not prove that
every new upstream security release has been fetched.

Check Google Stable security releases and refresh APT at least daily. Apply
available Chrome security updates within 24 hours, as soon as possible for a
known exploited issue, and restart `postcardscene-runtime.service` in the same
maintenance window so the running browser cannot retain old code. Refresh
APT, verify the official candidate, then use
`sudo apt-get install --only-upgrade --no-remove google-chrome-stable:arm64`.
Verify package integrity with `sudo dpkg --verify google-chrome-stable:arm64`
and the installed version before restarting playback, then check runtime status.
Ubuntu's default
unattended-upgrades rules do not cover Google. The operator owns this policy
even when local automation performs it. Do not hold an old build, bypass
signatures or use another browser if the verified update is unavailable.
Keep playback disabled until a current, verified browser is available.
No PostcardScene installer or updater changes Chrome or its update policy.

## Managed initial installation (#140)

From the [verified bundle](#verified-github-release-bundles-143), run
`sudo python3 -B install.py install` in an interactive terminal. Stay there to
create your PostcardScene administrator. Your Ubuntu account stays unchanged.
Use a username of 1–64 characters without spaces at either end. Type a new
password of 12–128 characters twice. Correct mistakes at the prompt.

**If administrator setup is interrupted**, repeat the same command in the same
bundle. It checks the existing installation and continues without reinstalling
dependencies, initializing the database or replacing the key or administrator.
If a staged application file is missing or differs from the verified wheel,
setup stops with `staged_application_invalid`. Keep services stopped and
preserve the staged files and `pending-admin` record for inspection.

The installer validates the wheel, Python metadata, entry points, assets and
RECORD hashes. It checks every support module and the requirements against
SHA-256 pins in `install.py` before executing helpers or changing the host.
Support reads reject symlinks, multiple hard links, non-regular files and oversized
inputs; the loader executes only the verified bytes, without sibling imports.
`install.py` owns CLI/lifecycle ordering, `install_inputs.py` deterministic wheel/input
validation, `install_host.py` fixed provisioning primitives,
`install_services.py` exact systemd authority/retirement primitives, and
`install_preflight.py` the existing read-only host gate. The installer itself is
trusted executable bootstrap authority. These checks do not authenticate a
published release alone: first verify the external archive checksum as described
above. The manifest then verifies the extracted member set before host mutation.

The only initial path uses #139's default logind/PAM plan. Standalone preflight's
explicit seatd inspection remains available; this initial command does not select
seatd. Failed preflight or a non-root/non-interactive invocation changes nothing.
Unrecognized accounts, files and services block installation. Repeating install
on a running system cannot reset credentials. See [removal and reinstall](#managed-remove-and-reinstall-142)
for preserved data and fresh starts.

The mutation sequence is:

1. Both clean install and preserved-state reinstall skip `apt-get update` and
   `apt-get install` when all prerequisites pass. Read-only checks still use
   `apt-cache policy` and, on Ubuntu, `apt-get indextargets` for the separately
   installed Chrome package. If distro packages are missing, the installer
   refreshes APT (600-second limit). A failed refresh stops provisioning.
   Preflight then rechecks package origins and recomputes `missing_packages`.
   Only packages still missing are requested (900-second limit). APT resolves
   dependencies with removals forbidden. A final preflight must confirm all
   packages, dependencies and tools before application provisioning. Package
   failures leave application state untouched. Inspect the package manager's
   records for any host changes.
2. Create a root-controlled `/opt/postcardscene/releases/<wheel-version>/venv`,
   using the supported distro Python. Bootstrap hash-pinned pip as described
   above, then install pinned requirements with required
   hashes and binary-only policy, then the app wheel with `--no-deps`. Check pip
   consistency, installed version, imports, entry points and packaged files before
   bootstrap or activation. No distro-Python pip installation or source build runs.
3. Create locked, nologin `postcardscene` and `postcardscene-web` users with shared
   primary group `postcardscene`. Runtime supplementary groups are selected only
   from actual root-owned group-readable/writable DRM, sound, CEC and I2C character
   devices and their allowlisted `render`/`video`/`audio`/`i2c` groups. Logind owns
   session device access. Web receives no supplementary/device/seat groups.
4. Provision the authorities below, copy wheel-owned systemd/PAM assets, and keep
   labwc configuration in the versioned wheel where its launcher already reads it.
   Install web/runtime `UMask=0007` drop-ins and a tmpfiles entry for reproducible
   `/run/postcardscene` creation. Record prior getty/display-manager states and
   local unit symlink targets in root-controlled
   `/opt/postcardscene/service-conflicts.json`, disable/stop loaded conflicts and
   mask tty1 getty. No desktop profile is rewritten.
5. Require inactive application services. Exclusively reserve the new empty
   database as the runtime UID with mode `0660`: SQLite's default initial `0644`
   cannot acquire group write through umask alone. Alembic owns all DB content.
   As the web UID with umask `0007`, run
   packaged `auth init-secret`, `db upgrade`, `db check` and `auth create-admin`.
   Username/password prompts use the interactive CLI; passwords never enter argv,
   environment, config or an installer log. No default password is generated.
6. Atomically create `/opt/postcardscene/venv` pointing to the validated release
   venv. Only then daemon-reload, enable graphics/runtime/web for multi-user boot,
   start them in that order and check active state. Existing independent service
   lifetime policies remain intact. Active units do not prove display readiness.

| Authority | Installed owner/group and mode |
| --- | --- |
| `/opt/postcardscene` and releases | root-controlled, directories 0755; payload not service-writable |
| `/etc/postcardscene`, `config.py` | root:postcardscene 0750 / 0640 |
| `/var/lib/postcardscene` | postcardscene:postcardscene 2770; SQLite/WAL/SHM 0660 |
| `/var/lib/postcardscene-web`, `session.key` | postcardscene-web:postcardscene-web 0700; web-owned key 0600 |
| `/home/postcardscene` and its fixed Chromium profile roots | postcardscene:postcardscene 0700; managed-home record root-owned |
| `/var/cache/postcardscene` | postcardscene:postcardscene 0700 |
| `/run/postcardscene` | postcardscene:postcardscene 0750; panel socket 0660 |
| `/run/postcardscene-wayland` | graphics unit-owned 0700, independent of shared IPC |

The initial configuration uses the shared database, a private signing
key and loopback HTTP. [Enable playback](#enable-the-frame) before local setup
or [connect over SSH](#connect-from-another-device) to administer the frame.
No provider credentials are written.

### Enroll managed HDMI CEC (#221)

Enrollment is off by default. In root-owned `/etc/postcardscene/config.py`
(`root:postcardscene`, mode `0640`), set these values using the actual HDMI
connector selected for the appliance:

```python
PANEL_POWER_RUNTIME_ENABLED = True
DISPLAY_CONNECTOR = "HDMI-A-2"
CEC_PROVISION_PLAYBACK = True
```

Verify the HDMI route on **this host**. Use
`sudoedit /etc/postcardscene/cec-playback` to approve it locally. Put only the
exact connector name (for example `HDMI-A-2`) on one newline-terminated line.
Set the file to `root:postcardscene`, mode `0640`. It must be a regular file,
not a symlink. Missing, invalid or mismatched approval leaves CEC unavailable
when managed provisioning is requested. An archived `CEC_DEVICE` does not
become a legacy route.

Omit `CEC_DEVICE` to let the runtime follow kernel connector identity across
CEC device renumbering. If set, it is an additional assertion of the exact node.
The existing `postcardscene` service user needs read/write access to the CEC
character devices used for discovery. The installer admits the `video` group
for root-owned CEC nodes with group read/write access. If that group was not
present at initial install, verify the host device permissions and add only
`postcardscene` to `video` (`sudo usermod -aG video postcardscene` on such hosts).
Never add the web account or make the device world-writable.

Restart `postcardscene-runtime.service` after changing config, approval or
groups. Update, remove/reinstall and same-host restore leave local approval
in place. Backups preserve the exact config but exclude the approval file.
A clean replacement host can start the restored runtime without claiming a
CEC address or sending CEC power commands. Verify its route, including any
`CEC_DEVICE` assertion, and approve it locally before using managed CEC there.
Do not copy the approval file from another host.

To disable managed CEC, remove the local approval and restart. Removing
`CEC_PROVISION_PLAYBACK` from the config instead restores legacy behavior if an
explicit `CEC_DEVICE` remains. Neither action clears a claim already held by
the kernel. See [panel troubleshooting](display.md#troubleshoot-panel-status).

### Install failures and evidence

Failure exits nonzero and reports the failed phase. Before bootstrap begins,
cleanup removes only the newly staged release; created config/identities/roots,
package changes and conflict records remain for inspection. After bootstrap starts,
payload, config, database and key are preserved without downgrade or rollback.
Activation failures attempt to disable and stop the new application units; a
failed stop/disable is reported separately and requires operator attention before
recovery or reboot. Do not delete durable authority or retry this as an update.

When setup stops at the administrator prompt, use the continuation command
[above](#managed-initial-installation-140). This requires a bundle that recorded
the interruption. Earlier installer versions and failures before the prompt
require host inspection. Keep services inactive. Verify the staged release,
configuration, key and runtime-owned database (group `postcardscene`, mode
`0660`) before any repair. Never use password reset to retry installation.

The privileged disposable Linux CI smoke stages the real wheel at the installed
paths, creates genuinely distinct UIDs, uses normal persistence transactions in
both directions with live WAL/SHM sidecars, and exercises the group-authorized
panel socket. It proves private-key, socket replacement, Wayland and representative
character-device DAC separation and starts canonical runtime/web units under their
installed identities. It deliberately bypasses ARM64/package detection on the CI
VM. Graphics boot, actual distro provisioning on ARM64, HDMI/GPU/audio and physical
Pi behavior remain unverified; #66/#116/#127 retain that evidence.

## Installed read-only diagnostics (#141)

Run `/opt/postcardscene/venv/bin/postcardscene-doctor` as an authorized local host
administrator (normally via `sudo`); add `--json` for the same ordered, immutable
check results in JSON. No configuration-path, command, impersonation or repair
options are accepted. Exit **0** means all applicable checks are ready; **1** means
degraded/unavailable checks need attention; **2** means an installation identity or
configuration inconsistency (or invalid invocation); **3** is an internal command
error. Backup diagnostics read persisted policy/history through the same bounded
private DB snapshot; doctor never probes the backup destination.

Fixed check identifiers cover release/wheel identity, exact #140 assets and
conflict-record structure, config/two-UID/key/DB/sidecar/IPC permissions, independent
service states, DB/schema/catalog health, #123 storage thresholds, web serving,
graphics and executable panel-tool prerequisites. No secrets, hostnames, media
paths, URLs, symlink targets, raw configuration or tool/error output are printed.
Each check has a five-second deadline and isolated failure; systemd output is
limited to 16 KiB and three allowlisted properties. Storage warning/critical
thresholds remain exactly #123's policy.

Doctor never opens the installed database through SQLite, which could create
sidecars even for a read-only query. It checks a private, disposable copy of only
the main DB and existing WAL (64 MiB combined maximum), rejecting files that
change while copied, then reuses `Database.check()` and persisted catalog health.
Private 0700 scratch under `/tmp` and 0600 copies are removed after each check,
including a check timeout. This is diagnostic sampling, **not a backup**. A busy,
oversized or unreadable DB reports unavailable; catalog summaries cap Sources at
1,000. Installed DB/WAL/SHM and signing-key authority are never repaired or created.

To avoid executing host code, configuration inspection accepts literal Python
assignments only. Valid dynamic Python remains service-owned and reports
`config_not_inspectable`; doctor does not execute it. Serving classification uses
the existing #131 validator without a listener. Graphics checks use the existing
session and read-only output probes only under the runtime UID; outside that UID,
including root, `capability_unavailable` is expected. Tool readiness means executable
DAC prerequisites only, not device access or physical panel support.

Doctor does not restart services, migrate, rescan media, read signing-key bytes,
parse journals, mutate hardware or establish HDMI/4K/acceleration evidence. Use
#140/#142 for provisioning/reinstall ownership, #144 for recovery-backed updates,
#27 for backup/restore, and #66/#116/#127 for physical validation. Review individual
service results independently; web failure does not imply runtime failure.

## Managed remove and reinstall (#142)

Use the trusted extracted input set matching the installed wheel and run
`sudo python3 -B install.py remove`. The complete helper/requirements set is
SHA-verified before any helper executes. Removal requires exact managed root,
identity, asset, configuration, database and key authority; source checkouts,
foreign layouts and partial installations are never adopted. Dynamic Python
configuration that cannot be inspected without execution requires manual
reconciliation, as with doctor.

### Start over permanently

**Permanent removal erases presentations, settings, administrator, signing
key, configuration, local database and managed browser profiles.** First
[create and verify a backup](#manual-sensitive-backups-158) if you might
need the data. From a verified bundle with purge support, run only this
command. Enter **y** to confirm or press Enter to cancel.

```bash
sudo python3 -B install.py remove --purge
```

Wait for the message confirming removal. Stop here to leave the app removed.
Original media, backup archives, Ubuntu packages, local CEC approval and
unrelated account files stay in place. The installer keeps the locked service
accounts and their ownership record for reuse. For a fresh start after
successful removal, run `sudo python3 -B install.py install` in the same
bundle. Create a new administrator and [enable the frame](#enable-the-frame)
again.

This also works after ordinary removal. The installer checks the release,
host, managed files and database before proceeding. If a backup or restore is
busy, let it finish. Unknown files, mounts or changed ownership require inspection.
Once data deletion begins, the installer refuses to reuse the old installation.
If deletion stops partway through, preserve the remaining files for inspection.
Keep the SQLite database and its WAL together.

### Keep data for reinstall

Ordinary removal leaves the following managed state.

```text
/opt/postcardscene/                         root:root 0755
/opt/postcardscene/service-conflicts.json   root:root 0644
/etc/postcardscene/config.py                existing config authority
/var/lib/postcardscene/                     existing DB and durable state
/var/lib/postcardscene-web/                 existing private signing authority
/home/postcardscene/                        existing managed runtime home, if provisioned
postcardscene + postcardscene-web           existing users and groups
```

Config directory authority, DB/admin credentials, signing key and backups remain
unchanged. The active venv, releases directory, canonical units/drop-ins/PAM/
tmpfiles assets, cache and both runtime directories are absent. Host prerequisite
packages remain installed.
The retained root-controlled conflict record is required ownership evidence.
Do not delete, edit or replace it with a symlink to make a partial state appear
managed.

Removal first stops/disables the backup timer and stops its oneshot, then
stops/disables the three always-on PostcardScene services and verifies that no
service-UID process survives (with a bounded 15-second retirement grace), then restores recorded getty/display-manager state
before deleting validated payload/assets and replaceable roots. Unexpected
owners, symlinks, mounts, socket residue, changed assets or uncertain service
restoration cause nonzero failure and preserve uncertain targets. There is no
recursive ownership repair. Repeating remove on exact `removed_preserved` succeeds
without deleting anything or replaying boot-service restoration.

For reinstall, run `sudo python3 -B install.py install` from a compatible trusted
input set. The installer must first positively recognize `removed_preserved`.
Only then can it request the internal preserved-state prerequisite mode. The
standalone preflight CLI continues to require a clean host and has no adoption
switch. Distro, architecture, Python, package/tool, seat and local-filesystem
policy are unchanged.

Reinstall stages a fresh payload and validates a private DB snapshot against the
incoming application's schema/identity and existing administrator. It validates
the existing key as the web UID. It never runs migrations, admin bootstrap or key
initialization. It then recreates replaceable authority, atomically refreshes the
conflict record from current host state, reserves graphics and activates services.
Operator getty/display-manager changes made while removed become the state
restored by the next removal. Installing older bytes is not database rollback;
unproven compatibility requires the documented update/restore workflow.

The runtime home and all existing browser profiles survive ordinary remove/reinstall but
are not backed up. Reinstalling a compatible bundle over previously removed
legacy state creates the home only after the DB and key checks. It changes only
the runtime account's passwd home, not its UID, groups, login restrictions or
the location or contents of `/var/lib/postcardscene`.

On reinstall failure, preserve config, DB, key, marker and remaining assets. Inspect
protected service/package diagnostics and reconcile the reported phase manually;
a partial state cannot be repaired by simply rerunning installation. Staged
payload cleanup is limited to an exact validated inactive release. Before durable
reprovisioning, reinstall also removes its newly created, empty root-owned
`releases` parent, restoring exact `removed_preserved` state. Uncertain cleanup
authority is retained and reported for inspection. Reinstall success requires coherent installed authority and active services. Run
`postcardscene-doctor` afterwards for current installation diagnostics.

The privileged Linux smoke exercises remove/reinstall with real distinct UIDs,
SQLite/admin/config/key preservation, fresh conflict capture and doctor checks.
Its x86 package/platform and graphics-start substitutions provide software/DAC
evidence only, with no physical Raspberry Pi, seat, HDMI or 4K claim.


## Manual sensitive backups (#158)

Run the one backup CLI as the managed web identity, which can already read the
shared DB, managed configuration and private signing key:

```bash
sudo -u postcardscene-web /opt/postcardscene/venv/bin/postcardscene-backup create --destination /absolute/backup-directory
sudo -u postcardscene-web /opt/postcardscene/venv/bin/postcardscene-backup list --destination /absolute/backup-directory
sudo -u postcardscene-web /opt/postcardscene/venv/bin/postcardscene-backup verify /absolute/backup-directory/postcardscene-backup-20260910T120000000000Z-v0.1.0.tar.gz
```

Use the actual filename returned by `create`/`list` for verification. Commands emit
sanitized JSON and return zero on success, one on operation failure, or two for
CLI usage errors. List reports `verified`, `incomplete`, or `invalid` for recognized
backup names. An invalid/incomplete row is not a recovery point, even if listing
itself exits zero. Verification does not restore or change installed state.

The destination must already exist, be accessible to `postcardscene-web`, and be an
absolute local or already-mounted directory with no symlink components. Provision
its permissions and any mount/transport outside PostcardScene. Ensure an intended
remote destination is actually mounted before invoking the CLI; a path alone is
not evidence of a particular remote mount. There is no mount command, credential
management, cloud provider or fallback path. The destination filesystem must
honor private file modes and support fsync and Linux atomic no-replace renames;
unsupported operations fail before being considered a complete backup. For a new
local destination, a host administrator can provision a private directory:

```bash
sudo install -d -o postcardscene-web -g postcardscene -m 0700 /srv/postcardscene-backups
```

For remote storage, establish and verify the mount first; do not run a directory-
creation command on an absent mount and mistake local storage for remote backup.

Each `postcardscene-backup-YYYYMMDDTHHMMSSffffffZ-v<version>.tar.gz` contains exactly:

| Member | Recovery role |
| --- | --- |
| `postcardscene.sqlite3` | Online SQLite-consistent snapshot, including account and application state. |
| `config.py` | Exact managed `/etc/postcardscene/config.py` bytes. |
| `session.key` | Exact existing `/var/lib/postcardscene-web/session.key` bytes. |
| `backup-manifest.json` | Fixed v1 identity and DB/config/key sizes and SHA-256 hashes. |

The database may contain media catalog rows, classified in the manifest as
`regenerable_reconcile_required`. Restore invalidates catalog rows/freshness and
requires reconciliation. Original media, provider assets, browser profiles,
caches/runtime files,
logs, releases/venv, systemd/PAM assets and `service-conflicts.json` are excluded.
Do not use this archive as a host image or a backup of external media libraries.

**Archives contain sensitive account data, password hashes, private paths/config
and a signing key. PostcardScene does not encrypt them.** Protect destination and
transport confidentiality yourself, including any filesystem snapshots/copies.
Created archive/sidecar/temp files are 0600 and scratch directories 0700. Checksums
detect corruption; someone able to replace both archive and sidecar can forge a
pair. Never dump archive/config/key contents into logs or support messages.

Build happens in private host-local `/tmp` scratch, ignoring `TMPDIR`. Allow local
space for capture, the compressed archive, and a second archive/snapshot during
post-publication verification (up to about 18 GiB at the fixed maximum). Limits
are 4 GiB for the DB, 64 KiB for config, exactly 32 bytes for the key, 8 KiB for the
manifest and 5 GiB compressed archive. DB capture has a 120-second deadline;
each create/verify/list call allows 300 seconds overall and 30 seconds without
progress, plus bounded worker cleanup. Large or slow backups can therefore fail
before reaching byte limits. SQLite services may remain online; no live-file
copy, checkpoint, vacuum or migration is performed to create a backup.

Publication first writes destination-local temp files and then atomically renames
each final file without replacement. A complete backup requires **both** the final
archive and matching sibling `<archive>.sha256`, with full verification passing.
There is no atomic transaction spanning the pair. Interruption may leave private
temp files or half a pair; these are never listed as verified. A kernel-stalled
worker may remain kill-pending and leave private scratch. Treat a timed-out attempt
as unconfirmed and explicitly verify any resulting final pair before relying on
it. The command never cleans older archives or retries at another destination.

List examines at most 1000 direct entries, including foreign entries in that bound;
it never recurses or opens foreign filenames. An overfull directory fails visibly.
Verification checks the external SHA-256 first, all fixed archive structure,
manifest/member hashes, then the snapshot's application ID, packaged Alembic head,
WAL/quick/FK integrity. Repeated list/verify do not change destination contents.
The immutable returned identity includes the exact final hash and filename for
future recovery checks; it does not authorize restore, migration or rollback.
Scheduled execution/retention and advisory UI/doctor status are described below.
Forward update uses the target bundle command below. Restore first uses #169
root-only preparation: a fresh root-private local `/tmp`
candidate is fully checked before any host mutation. It requires the exact installed
application version/current schema, a valid DB with an Administrator, canonical
literal-only config and a 32-byte signing key. Older-schema retention ownership is
insufficient. Local candidate revalidation needs no further destination reads.
The caller owns successful sensitive scratch cleanup; failures attempt local cleanup
and report a fixed category if cleanup is uncertain. No services are stopped and no
current config, DB, key or catalog state is replaced by preparation.


## Managed same-version restore (#170)

On an existing managed host, or after a clean installation of the **exact matching
release** on a replacement host, run:

```bash
sudo /opt/postcardscene/venv/bin/postcardscene-backup restore /mounted/backups/postcardscene-backup-20260910T120000000000Z-v0.1.0.tar.gz
```

Substitute the actual archive filename and keep its sibling `.sha256` beside it. Root is
required. Preparation fully verifies the archive into root-private local `/tmp`
scratch before inspecting or changing the installation. After preparation, restore
performs no backup-destination I/O; a vanished destination does not prevent recovery.
The existing managed config/DB/key may have corrupt contents, but their filesystem
ownership, modes, regular-file/one-link authority and managed unit layout must be
intact. A missing/unsafe target or unsafe existing lock requires operator repair of that authority.

Restore exclusively creates the canonical web-owned `backup.lock` if absent,
then validates and takes the shared inode nonblocking; `operation_busy`
means no services were changed. It persistently stops/disables the backup timer and
graphics/runtime/web, stops the backup oneshot and requires both service UIDs to be
quiescent. These units stay disabled across a reboot during replacement. Exact old
config/DB/WAL/SHM/key bytes, ownership, modes, timestamps and extended attributes are
captured into private rollback scratch without opening the old DB through SQLite.
Incoming config/DB/key are atomically replaced on their respective filesystems.
Old sidecars are discarded; archived sidecars are never restored.

Before commit, restored config/key/DB and Administrator authority must validate.
All derived MediaItems and catalog freshness are invalidated; Sources, accounts,
settings, compositions, schedules and backup policy remain. No media/NAS scan runs.
Both restore paths retain the archived signing key and revoke existing logins.
Sign in again. Unfinished photo drafts return to their state at capture,
including any deleted since then. Later changes cannot be recovered from this
archive. Discard old forms and previews and check the restored state before editing.
After commit, services are enabled/started in managed order. The timer is enabled,
the shared lock released, and the timer started/required active **even when restored
backup policy is disabled**. A replacement host's unavailable backup destination
may remain advisory; restore does not rewrite that policy or require doctor `ready`.
A clean replacement starts without [local CEC enrollment](#enroll-managed-hdmi-cec-221),
even if the archived config requested provisioning on a connector of the same name.

Failure results are fixed and omit private values:

- `restore_failed_stopped`: replacement did not begin; units remain retired.
- `restore_failed_rolled_back`: exact previous bytes/metadata were proven restored;
  the command still failed and all units remain stopped/disabled.
- `restore_manual_recovery_required`: retirement or rollback could not be proven.
  Keep units stopped/disabled and inspect the root-private
  `/tmp/postcardscene-rollback-*` scratch, including `rollback-metadata.json`, for
  manual recovery. Preserve this sensitive material before reboot or `/tmp` cleanup.
- `restore_activation_failed`: restored data was committed and retained; activation
  failed and all unit retirement actions were attempted. Inspect systemd before
  manually enabling/starting anything; this result is never a healthy mixed state.
- `restore_cleanup_uncertain`: sensitive local scratch cleanup could not be proven;
  inspect the root-private restore/rollback scratch. Committed data is not rolled back.
  If another restore error also occurred, that host outcome stays in `error` and
  cleanup uncertainty appears separately as `cleanup: restore_cleanup_uncertain`.

Successful restore or proven rollback removes its rollback scratch; candidate
scratch is cleaned once no worker owns it. Scratch and archives are sensitive and
PostcardScene does not encrypt them. Release payload, conflict metadata, packages,
users/groups, systemd/PAM assets, external media and host cache/runtime state are
not restored. Updates, application downgrade, web restore and physical Pi evidence
remain outside this command. Disposable Linux evidence simulates only graphics
activation while exercising installed root/DAC, runtime/web and timer behavior.


### Replacement-host recovery checklist (#161)

1. Retain the selected archive **and its matching sibling `.sha256`** on protected
   storage outside the lost host. Also retain the exact release bundle and its
   external checksum authority. Neither backup nor restore supplies media or OS files.
2. Provision a clean supported host and verify/install the **same exact release**
   using the [normal installer](#managed-initial-installation-140). Bootstrap its
   temporary administrator normally. Restore requires this fresh managed layout;
   do not copy an old venv, users/groups, conflict record or unit files into it.
3. Make the trusted pair accessible to root at an existing local/already-mounted
   destination. Run `sudo /opt/postcardscene/venv/bin/postcardscene-backup verify`
   followed by the actual archive path, then the root `restore` command above.
   Restore performs its own strict intake; a prior doctor/status result is insufficient.
4. After `restore_complete`, sign in with the **original backed-up administrator**.
   Original settings, Sources, composition, schedule, backup policy, managed config
   and signing key replace bootstrap state. Check trusted Hosts/network settings
   because the original config returns too. Same-version/schema is mandatory;
   installing older files is never a database downgrade procedure.
5. Re-establish external media mounts and their host permissions separately. Catalog
   rows and freshness are cleared deliberately: use Sources' **Refresh**
   action once storage is available, and check reconciliation health before relying
   on playback. Restore does not scan or assert that a NAS is reachable.
6. Run `sudo /opt/postcardscene/venv/bin/postcardscene-doctor --json` and check
   runtime/web/graphics services and `postcardscene-backup.timer`. Backup policy may
   reference unavailable old storage; configure `/backup` for this host. A degraded
   advisory row does not undo successful restore. For failed restore, follow the
   fixed fail-stopped/manual-recovery outcomes above before restarting units.

The installed-Linux drill preserves the same pair through both in-place recovery
and a genuinely fresh installation of the same release. Its exact host-loss teardown
is disposable test code and also removes service identities, which product purge keeps.
This proves software/DAC recovery, not physical Pi/HDMI or NAS-server behavior.

## Scheduled backups and retention (#164)

The managed installer always enables/starts `postcardscene-backup.timer`, including
when the persisted backup policy is disabled (the default). Its hourly persistent
wake invokes the existing CLI as `postcardscene-web`, group `postcardscene`, with
umask 0077:

```bash
sudo -u postcardscene-web /opt/postcardscene/venv/bin/postcardscene-backup scheduled
systemctl status postcardscene-backup.timer
journalctl -u postcardscene-backup.service
```

The oneshot normally remains inactive between runs. Python uses the shared #163
policy/timezone decision, owing at most today's local date after the configured
hour. Disabled, before-hour and already-satisfied runs do no destination I/O.
A skipped DST hour is caught by the next wake later that local day; a repeated
hour does not create a second backup after that date succeeds. Downtime and forward
clock jumps catch up only today's obligation, never every missed date. A backward
jump does not repeat an already satisfied date; timezone changes use the current
application timezone and retained local-date satisfaction. Unavailable policy/time
fails safely. Destination/count/due date stay fixed for
the run; policy changes take effect next invocation. Configure policy through
the authenticated Backup page described below.

Manual create and scheduled create+retention share one nonblocking local lock at
`/var/lib/postcardscene-web/backup.lock`. `operation_busy` reports contention;
there is no waiting queue or recursive acquisition. The private lock is operational
state. Only complete removal retires it, holding the lock through deletion. Workers retain
it until exit if their controller dies; kernel-stuck cleanup requires operator
attention and cannot trigger a second writer or fallback destination.

After fully verified creation, retention keeps the newest configured number
(1–30), always preserving the new verified backup. It enumerates at most 1000 direct
entries and deletes only exact complete archive/sidecar pairs with valid checksums,
structure and manifest/member hashes. Foreign files/directories, temp/orphan files,
incomplete and malformed pairs remain untouched. Changed file authority or deletion
failure stops cleanup and records `ready_retention_degraded`; the new backup remains
successful. Listing/verifying or manual creation does not prune historical pairs.

The same administrator-provided destination prerequisites described above apply:
existing accessible directory, no symlink components, a correctly mounted remote
filesystem when intended, private modes and required publication semantics. No
NAS mount, credentials, alternate destination or encryption is provided. Archives
remain sensitive and non-encrypted; protect their storage and transport.

The backup units are auxiliary; graphics/runtime/web remain the three always-on
services. Install/reinstall activates the timer only after schema/payload coherence.
Remove stops/disables the timer and stops any executing oneshot before web-UID
quiescence, then removes their assets while preserving archives, policy/history
and private state. Compatible reinstall restores the timer without policy changes.
If activation fails, recovery attempts to stop/disable auxiliary work before the
other services; a reported stop/disable failure requires host reconciliation before
recovery or reboot. Uncertain assets and durable authority remain preserved.


## Backup policy and advisory status (#165)

The authenticated `/backup` page edits enabled, literal absolute destination path,
local hour (0–23 in the application timezone), and retention count (1–30).
Saving checks syntax and writes SQLite only: it does not test destination existence,
mount state or writability. Disabling can retain the path. The installed timer
remains enabled and wakes hourly; disabled policy makes scheduled execution a no-op.

The shared daily decision shows not yet due before the local hour, due/overdue
when today's obligation is owed, or satisfied today after persisted verified
scheduled success. Failed attempts and successful backups with degraded retention
are shown separately; no successful history means no scheduled success is recorded.
Unavailable timezone produces unavailable status without a UTC scheduling fallback.
History timestamps are labeled UTC; configured scheduling remains local time.

Doctor uses the same status logic on its bounded private main/WAL snapshot, never
opening the installed live DB through SQLite for this check. Its single row ranks:
disabled, unavailable status/snapshot/timezone, failed attempt, never succeeded,
currently due, retention degraded, then ready. Details remain empty. Neither doctor
nor the page probes destinations, runs backup workers or queries/starts systemd
for backup status. There is no web backup-now, archive browser or download action.

Persisted basename/time and doctor-ready are advisory history, not proof an archive
still exists or recovery authority. Use concrete `postcardscene-backup verify`
against the archive and sidecar for recovery evidence. Archives remain sensitive
and unencrypted by PostcardScene.

The internal #176 transaction selects a concrete archive and calls ordinary strict
`postcardscene.backup.verify(selected_archive)` immediately before durable/schema
mutation, including when the update has just created a backup. The recovery point
is the selected path plus the freshly returned immutable `VerifiedBackup` held in
memory. Any later recheck must equal that complete identity (basename, final SHA-256,
creation UTC, application version, SQLite application ID, schema revision and catalog
classification). A different valid pair cannot be silently substituted. No persisted
history/doctor result authorizes mutation, and no universal backup-age threshold is
imposed here. `VerifiedBackup` is never persisted as update authorization; restore is not downgrade.


## Internal forward migration boundary (#176)

The updater holds the canonical backup/restore lock from recovery through target
post-checks. `prepared` proves strict verification, not quiescence; `migrating`
requires stopped/disabled units and no managed UID processes; `committed` requires
exact staged-target DB validation and allows finish-forward only. See the public
command and interruption table below for recovery actions. The snapshot excludes
application writes after capture. The updater never invokes restore itself.

## Managed forward update (#177)

Verify the external checksum and extract the **target** release as described above.
From that directory, substitute an existing absolute directory writable by
`postcardscene-web` and run:

```bash
sudo python3 -B install.py update --backup-destination /absolute/backup-directory
```

No bundle URL or archive argument selects executable code. Without an explicit
recovery archive, the updater creates and strictly reverifies a fresh old-version
backup, using the supplied destination or the managed backup policy destination.
No available destination means failure before disruption. An explicit absolute
recovery archive accepts its age for this attempt, but must verify against the
current application and schema. The two recovery options are mutually exclusive.

After durable commit, rerun the same exact target bundle to finish forward; no
new old-schema backup or migration is needed. The updater converges each managed
asset and the active symlink through exact reserved `.postcardscene-update.new`
siblings and atomic replacement. Foreign bytes or unsafe scratch are refused;
preserve them for manual inspection. An interrupted incomplete scratch write is
not an authorized target sibling and is not silently repaired.

The first update from a legacy runtime home checks that `/home/postcardscene`
is unoccupied before disruption. After database commit, finish-forward publishes
the managed home and changes only the runtime account's passwd home. If it is
interrupted between those steps, rerun the same verified target bundle. Never
move the database directory or manually adopt a different home.

Target services and installation-critical doctor checks must succeed before the
old release is retired. Partial old-release deletion resumes only for the exact
inactive source path, after target authority and deletion safety are re-proven.
The old release is diagnostic retention, not a rollback slot. Activation failure
retires every app unit and the backup timer best-effort and preserves committed
state for a forward rerun. Config, signing key, identities, service-conflict record
and backups are preserved.

The backup timer is enabled under the shared lock and started after lock release.
The phase file is removed last; success requires ordinary one-release target
`installed_managed` authority. Doctor catalog/storage/backup warnings and physical
capability degradation do not substitute for, or invalidate, successful required
installation checks. The single installed-Linux lane exercises this public CLI
from an extracted candidate; Raspberry Pi/HDMI evidence remains separate.


### Update downtime and interruption recovery

Staging and backup run before service disruption. Allow downtime from timer/app
quiescence through migration, activation and doctor checks; its length depends on
the database and host. The snapshot captures state at backup time, not later writes
before shutdown. No host packages are installed or upgraded by the updater.
For updates from before #93 C3, first install missing `python3-gi`,
`gir1.2-gtk-3.0` and `gir1.2-gtklayershell-0.1` from the host archive, and
satisfy the signed Chrome prerequisite on Ubuntu. A missing Ubuntu/Debian tool
or GTK package rejects update preflight before quiescence. Finish-forward uses
new isolated Chrome profiles without copying or removing previous profiles.
The installer and updater never opt the host into managed playback. See the
[runtime configuration](runtime.md#playback-worker-capability-89) for explicit activation.

To explicitly accept the age of an existing verified recovery point,
use `--recovery-archive /absolute/path/to/backup.tar.gz` instead of
`--backup-destination`. Choose one update command.

The default command without either option uses the configured backup destination
and creates a fresh backup. Retain the selected archive and sidecar outside the
bundle. One canonical `/var/lib/postcardscene-web/backup.lock` flock remains held
continuously from fresh creation/strict verification through application post-checks.

After an interrupted command exits, inspect the root-owned
`/opt/postcardscene/update-state.json` and systemd status locally. Preserve the exact
verified target bundle. Do not edit/delete phase state, scratch or release paths to
force acceptance. Re-run the same update command for the following recognized states:

| Observed state | Supported next action |
| --- | --- |
| No phase; inactive same-target staging residue | Exact target rerun validates and discards only recognized safe staging prefixes, then stages again. Foreign residue requires manual inspection. |
| `prepared` | Old services may still run or be partly retired. Rerun obtains a strict recovery point and re-proves full quiescence. |
| `migrating` | Rerun inspects the DB: exact source needs a new recovery gate; exact target can finish commit; same-schema still runs upgrade/check. Unknown/intermediate/corrupt state stays stopped. |
| `committed` | Exact target rerun finishes forward, including partial old-release cleanup and timer/state finalization. Never start old application bytes or switch the symlink back. |

Staging residue and `.postcardscene-update.new` siblings are scratch, never extra
phases. A state-file scratch sibling cannot authorize mutation even if it contains
valid JSON. Asset scratch must contain exact target bytes with safe metadata;
partially written or foreign scratch fails closed for host-administrator inspection.

Before `committed` only, while old symlink/assets remain authoritative, the existing
[same-version restore](#managed-same-version-restore-170) may recover the old version
**after the updater exits and releases the lock**. Independently verify the old
archive using the old installed backup command before restore. Then rerun the exact
target updater. After `committed`, #160 is not rollback authority: finish forward
only. Failed activation retains target durable state and attempts to retire every
service; inspect reported retirement failures before reboot. Update cleanup never
deletes backups, and old release retention never provides a rollback slot.

### First-release update evidence (#178)

CI derives unpublished version `0.0.0` from immutable baseline
`fde2cd540220e53c19d726147aa8956f45ce0d91` in a temporary repository. Version
and version-derived lock data change, alongside #190's uv/pip security-tooling
backport and refreshed installer host pin. Product/schema code remains frozen;
the local unpushed synthetic commit uses its security-patched normal release
builder (`require_tag=False` from a test helper). Provenance names the backport.
Both SHAs and archive hashes appear in build output; `v0.0.0` manifest metadata
is not a real tag or supported release. Never install this fixture outside CI.

The single privileged lane retains install/remove/reinstall/restore evidence,
then runs uninterrupted and SIGKILL-resumed public updates at staging, prepared,
migrating and committed boundaries. Systemd/runtime/web, locks, backup/reverify,
database commands and doctor installation checks are real; x86 ARM64/package
preflight and graphics activation/observation are substituted. Upgrade/check
migrate the frozen `0012_backup_policy` predecessor to `0014_signal_cec`
without changing the saved override or other predecessor data. A separate
installed-target ancestor fixture and root contracts retain their earlier coverage.

See the [#144 evidence audit](../architecture/installation-recovery-and-operations.md#managed-update-evidence-and-144-audit-178)
for provenance and coverage. This is installed Linux software evidence, never
ARM64 provisioning, Pi/HDMI/4K/acceleration/audio/physical graphics or #145 closure.
