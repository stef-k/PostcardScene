# Install and maintain your frame

[User guide](../index.md) · [Administration and troubleshooting](../operations.md)

**Check your version first.** This guide covers 0.1.0. For a published
build, open [Releases](https://github.com/stef-k/PostcardScene/releases), select
its tag and read `docs/operations/installation.md` there. For example, the
[dev4 guide](https://github.com/stef-k/PostcardScene/blob/v0.1.0.dev4/docs/operations/installation.md)
predates local setup, resumable administrator creation and permanent removal.

## Local wake in the development build

The managed runtime starts `postcardscene-wake.socket`. A separate on-demand
reader checks attached USB keyboards and mice during Sleep. It needs the
Linux input group, evdev event masks and an active PostcardScene tty1 session
on seat0. Keep the runtime and web accounts out of the input group.
Check `systemctl status postcardscene-wake.socket` and Schedule if
[local wake](runtime.md#local-wake-and-return) is unavailable. Keep remote
access until you have verified wake on your TV.

Use the normal recovery-backed forward update for private dev346.
The updater checks the old units against the installed package and
retires them after migration. On a conflict, keep services stopped and
compare the installed files with the matching package before retrying.
Keep the recovery archive and keys. Restore an older archive using its
matching package before updating.

## First installation

Use a dedicated ARM64 host. The [tested display setup](../display-hardware.md#qualification-status)
uses a Pi 5 with Ubuntu Server 26.04.1, Google Chrome Stable and 1080p HDMI.
Keep SSH or another independent console open. Installation takes over tty1
and can stop the desktop login screen. Save work and end desktop sessions first.

1. Check [host requirements](#host-requirements).
   Install the distribution's `python3` and `python3-venv` packages and
   [signed Google Chrome Stable ARM64](#install-and-update-chrome)
   on Ubuntu. Allow network access for package downloads.
2. [Download and verify the release](#download-and-verify).
   Use the extracted bundle on the appliance. Keep it intact for maintenance.
3. [Check the host and install](#install-and-create-an-administrator). On a clean host,
   run `python3 -B install_preflight.py` from the bundle.
   Resolve reported problems and review the planned changes. Then run
   `sudo python3 -B install.py install` and create your PostcardScene
   administrator at the prompts. [Interrupted the prompts?](#install-and-create-an-administrator)
4. [Enable the frame](#enable-the-frame) and [choose photos](../composition.md#prepare-a-photo-presentation).
   A black screen before you select a show is normal.

For existing installations use [update](#update-the-frame),
[backup](#back-up-the-frame), [restore](#restore-a-backup),
[removal and reinstall](#remove-and-reinstall) or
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
schedule. Audio stays off unless you [configure HDMI sound](runtime.md#hdmi-audio).

```bash
sudo systemctl restart postcardscene-web.service postcardscene-runtime.service
sudo systemctl status postcardscene-graphics.service postcardscene-runtime.service postcardscene-web.service
sudo /opt/postcardscene/venv/bin/postcardscene-doctor
```

Check each service is active. When run as root, the [doctor](#check-the-installation)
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
[same-host HTTPS proxy configuration](runtime.md#network-access).
See [administrator recovery](runtime.md#recover-administrator-access)
if you forgot your password.

<a id="release-inputs-138"></a>

<a id="read-only-managed-host-preflight-139"></a>

## Host requirements

Use a dedicated 64-bit ARM machine with systemd. The installer checks the
operating system, processor and package architecture. Containers, WSL,
x86 PCs and distribution derivatives are outside the installer targets.

| Operating system | What to expect |
| --- | --- |
| Ubuntu Server 26.04 ARM64 | Recommended. Tested on a Pi 5 with 26.04.1 at 1080p HDMI. |
| Ubuntu Server 24.04 ARM64 | Installer and playback available. Check your display tools and labwc version. |
| Raspberry Pi OS 64-bit or Debian 13 Trixie | Installer recognizes these systems. Managed playback is unavailable. Choose Ubuntu for a working frame. |

Use local storage for the installation and database. Reserve network shares
for media and backups. On Ubuntu, install the distribution's CPython
3.12–3.14 and virtual environment support. For the download example you
also need the GitHub CLI (`gh`) signed in, or download the three assets
manually into a new private directory and run the same checksum check.

```bash
sudo apt-get update
sudo apt-get install python3 python3-venv
```

<a id="chrome-apt-authority-and-security-updates-93-c3c"></a>

### Install and update Chrome

On Ubuntu install `google-chrome-stable:arm64`
from Google's signed Stable APT repository. It is a separately obtained vendor
package and is not included in the PostcardScene archive. Do not fetch a browser
from a PPA, choose another Chrome channel, or uninstall a previously installed
browser during setup.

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

The installer checks the cached package list without refreshing it.
If the check fails, use the message to decide what to fix.

| Message | Action |
| --- | --- |
| `chrome_package_required` | Install the ARM64 package above. |
| `chrome_apt_authority_invalid` | Check the repository address, signing key and APT update result. |
| `chrome_security_update_required` | Update Chrome to the verified version offered by APT. |

Check Google Stable security releases and refresh APT at least daily. Apply
available Chrome security updates within 24 hours, as soon as possible for a
known exploited issue, and restart `postcardscene-runtime.service` in the same
maintenance window so the running browser cannot retain old code. Refresh
APT, verify the official candidate, then use
`sudo apt-get install --only-upgrade --no-remove google-chrome-stable:arm64`.
Verify package integrity with `sudo dpkg --verify google-chrome-stable:arm64`
and the installed version before restarting playback, then check runtime status.
Ubuntu's default automatic updates do not cover Google. Check your own
update settings. If the verified update is unavailable, do not bypass
signature checks or substitute another browser.
Keep playback disabled until a current, verified browser is available.
No PostcardScene installer or updater changes Chrome or its update policy.

<a id="verified-github-release-bundles-143"></a>

<a id="certificate-trust-maintenance-190"></a>

## Download and verify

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
page alongside the archive. Checksums detect damaged or mismatched files.
They do not independently verify the publisher.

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
or [update](#update-the-frame).

<a id="managed-initial-installation-140"></a>

## Install and create an administrator

In the extracted directory, check a **clean** host without making changes.

```bash
python3 -B install_preflight.py
```

Review the plan for package installation and changes to tty1 and the
display manager. For `python_bootstrap_required`, check the distribution
Python packages above. For `package_state_invalid`, inspect `dpkg --audit`
and finish pending package operations first. For dependency failures,
check `apt-get -s check`. Resolve errors before continuing.
Use [reinstall](#remove-and-reinstall) for a previously removed frame.

From the [verified bundle](#download-and-verify), run
`sudo python3 -B install.py install` in an interactive terminal. Stay there to
create your PostcardScene administrator. Your Ubuntu account stays unchanged.
Use a username of 1–64 characters without spaces at either end. Type a new
password of 12–128 characters twice. Correct mistakes at the prompt.

**If administrator setup is interrupted**, repeat the same command in the same
bundle. It checks the existing installation and continues without reinstalling
dependencies, initializing the database or replacing the key or administrator.
If an application file is missing or differs from the verified wheel,
setup stops with `staged_application_invalid`. Keep services stopped and
preserve the staged files and `pending-admin` record for inspection.

For failures before the prompt or during service startup, keep the files
and note the failed step. Check [service status](runtime.md#services-and-logs)
before restarting or rebooting. Do not delete the database or key to force
a fresh install. After success, [enable playback](#enable-the-frame).

<a id="installed-read-only-diagnostics-141"></a>

## Check the installation

Run `sudo /opt/postcardscene/venv/bin/postcardscene-doctor --json`.
This reads local health information without repairing anything. Exit 0 means
the checks passed, 1 means a warning or unavailable check, 2 means an
installation, configuration or command error and 3 means the check itself
failed. See the [graphics warning](#enable-the-frame) for root.
Check the physical display and backup files separately.

<a id="manual-sensitive-backups-158"></a>

## Back up the frame

Backups contain the database, administrator account, presentations, drafts,
settings, configuration and signing key. **They are unencrypted.** Keep
the archive and its matching `.sha256` file together on protected storage.
Keep another copy off the appliance, along with the exact release bundle.
Back up your original photos and videos separately.

For a new local directory, create it once. For a remote destination, verify
the mount first and ensure the underlying local directory cannot accept
writes when disconnected. Use an existing directory without symlinks,
writable by `postcardscene-web`, with private file permissions and support
for atomic renames and syncing to disk.

```bash
sudo install -d -o postcardscene-web -g postcardscene -m 0700 /srv/postcardscene-backups
backup=/opt/postcardscene/venv/bin/postcardscene-backup
sudo -u postcardscene-web "$backup" create --destination /srv/postcardscene-backups
sudo -u postcardscene-web "$backup" list --destination /srv/postcardscene-backups
```

Replace the example name with the archive you just created. Verify the copy
again after transferring it. If verification fails, keep the last good pair.

```bash
archive=/srv/postcardscene-backups/postcardscene-backup-20260910T120000000000Z-v0.1.0.tar.gz
sudo -u postcardscene-web /opt/postcardscene/venv/bin/postcardscene-backup verify "$archive"
```

<a id="scheduled-backups-and-retention-164"></a>

<a id="backup-policy-and-advisory-status-165"></a>

### Schedule daily backups

Open **Backup**, enable backups, enter the absolute directory, choose a local
hour (0–23) and how many backups to keep (1–30). Choose **Save backup policy**.
For example, use hour 3 and retention 7 to keep seven backups. The timer
checks hourly. Backups start disabled. Saving does not test the directory.
Check the last successful run and verify a real archive after the first day.

Only successful scheduled runs prune old verified pairs. Use a separate
directory for manual copies you want to keep. If retention fails, the new
backup may still be valid. Check space, permissions and the timer.

```bash
systemctl status postcardscene-backup.timer
sudo journalctl -u postcardscene-backup.service -n 50
```

For `operation_busy`, wait for the other operation to finish and retry.

## Connection keys and private services

The installer creates a separate random key on first installation or the
first update supporting connections. Keep `/etc/postcardscene/provider.key`
on this host. Both service accounts can read it. Keep every other account
out of their shared group and do not grant extra file access through ACLs.
Never use the configuration directory as media storage.

For a private GitLab or Immich server, verify its addresses with the service operator.
Install a valid certificate trusted by the host. Stop the runtime, then
replace `/etc/postcardscene/provider-origins` atomically. Use a regular
file owned by root, group postcardscene, mode 0640, like the provider key.
For example, prepare a file called `approved` containing this line with
your own server and address. For Immich use the second line only.

```text
project_issues https://git.example.org:443 10.1.1.5
immich https://photos.example.org:443 10.1.1.5
```

Use one exact address per line, single spaces and a final newline. Include
the port, even for 443. Use up to 32 distinct lines. Approve every IPv4
or IPv6 answer, using RFC1918 or fd00::/8 only. Use brackets around IPv6
in an origin and omit them in the address column. Avoid mixed public and
private DNS answers. The frame itself cannot be the destination.

```bash
sudo systemctl stop postcardscene-runtime
sudo install -o root -g postcardscene -m 0640 approved /etc/postcardscene/provider-origins.new
sudo mv -T /etc/postcardscene/provider-origins.new /etc/postcardscene/provider-origins
sudo systemctl start postcardscene-runtime
```

To withdraw approval, stop the runtime, remove the entry and restart it.
Reinstating identical grants reauthorizes unchanged settings. For permanent
revocation, clear the token in Sources and revoke it in GitLab. Use host
egress controls where network routing can redirect public addresses.

For a lost key or planned rotation, use the matching verified bundle
from the host console. Resolve unsafe ownership or links first.

```bash
sudo python3 install.py reset-provider-key
```

Confirm only if ready to re-enter **every** connection token. The reset
stops services, clears token access before replacing the key, and leaves
anonymous settings and administrator sign-in intact. If interrupted, leave
services and the backup timer stopped. Correct the reported problem and
repeat the reset before re-entering tokens. The reset verifies the stopped
units and restarts them after installing the new key.
Normal removal and reinstall preserve the key. Purge removes it with the
database and keeps operator approvals. Revoke old tokens separately.
Historical backups and SQLite free space may retain encrypted records.

## Connect Immich

The V1.5 development build targets Immich **4.0.1**. Open Sources over
the secure control address. Choose Immich and enter the HTTPS origin
without a path. Create a dedicated key with `user.read`, `album.read`,
`asset.read` and `asset.view`. Only add `asset.download` if you enable
original photos. Test the connection and save it. The server sees the
frame address and requested media. **Immich may show an unedited photo
while edits are processing or missing. A crop cannot hide private details
reliably.**

In Presentations choose an album, individual items or an owned library
folder. A named directory selection matches exact directory components
below the selected folder, including case. Use Advanced for strips, video
or mixed Scenes. Selected names describe the choice when saved. A rename
does not change which item plays. If browsing is busy or the connection
drops, **Retry** continues from your page within the original 30 seconds.
After expiry or loss of access, restart browsing to check access again.
Picks stay in the open picker. Choose **Use selected items** to apply them.
Save keeps the show inactive. Review its media and confirm Show while
the checks are current. After Sleep, retry checks when the frame wakes.
If a pick is missing, check its position and name. Restore access, edit
a copy to remove or replace it, or confirm with the available items when
offered. If checks fail, review the indicated Scene and layer. For a strip, at
least one photo must fit the remaining Scene budget and open successfully.
Overview reports reduced detail when the frame uses an Immich preview
or scales a photo up. Editor thumbnails do not predict display quality.

Switch away from the show before disabling the Source or removing its
key. Revoke compromised keys in Immich too. For repair or after restore,
check private approvals, enter a fresh key for the same account, review
and save. Re-enable the Source and review the show again. A new account
or server needs a new Source and new selections. Protect backups because
they contain selection names, paths and IDs. Media and runtime indexes stay
outside backups.

<a id="managed-same-version-restore-170"></a>

<a id="replacement-host-recovery-checklist-161"></a>

## Restore a backup

**Restore replaces current data and signs everyone out.** Changes since the
backup will be lost. Save the current state separately if possible. Use only a
trusted archive with its checksum and the same application version and schema.

1. For a replacement machine, install the exact matching release on a clean
   host and create a temporary administrator. On an existing installation,
   leave the application and service files in place.
2. Put the pair where root can read it. Replace the example path below.
   Run restore only after verification succeeds. Expect service downtime.

```bash
archive=/mounted/backups/postcardscene-backup-20260910T120000000000Z-v0.1.0.tar.gz
sudo /opt/postcardscene/venv/bin/postcardscene-backup verify "$archive" &&
sudo /opt/postcardscene/venv/bin/postcardscene-backup restore "$archive"
```

The archive contains encrypted records. Provider keys, private approvals
and cached values stay off the archive. An in-place restore keeps local
files. A clean installation supplies a new key and no private approvals.
Both paths clear token access and pause **all** connections. Open each
connection in Sources, verify the destination and current approvals,
re-enter any token and confirm the review before saving.

After `restore_complete`, sign in with the **backed-up account**. Review
network settings, drafts, schedule and backup destination. Reconnect media
and check permissions. Restore clears the catalog, so choose **Refresh**
under **Advanced → Sources**. Check services, the timer and the screen.
[Approve CEC](#enable-hdmi-cec) separately on a replacement machine.

If restore fails, leave stopped services stopped. Preserve any private
`/tmp/postcardscene-rollback-*` directories before reboot. Check the
[recovery result codes](../reference/installation.md#managed-same-version-restore-170)
before attempting repairs.

<a id="internal-forward-migration-boundary-176"></a>

<a id="managed-forward-update-177"></a>

<a id="first-release-update-evidence-178"></a>

## Update the frame

Schedule downtime and finish edits before starting. Check the new release's
requirements and install missing system packages first. Verify and extract
the **new** bundle. From that directory, use an existing backup directory
writable by `postcardscene-web`.

```bash
sudo python3 -B install.py update --backup-destination /srv/postcardscene-backups
```

The updater makes and verifies a backup before stopping services. Keep the
backup and both bundles. Check [installation health](#check-the-installation),
sign in and verify the selected show and schedule after the update.

### Interrupted update

Once the command exits, inspect `/opt/postcardscene/update-state.json` as
root and check service status. For recognized `prepared`, `migrating` or
`committed` states, rerun the same command from the **same target bundle**.
After commit, finish the update with that version. Never switch back to
old application files or edit the state file. For unknown states or failed
recovery, preserve the files and consult the [recovery table](../reference/installation.md#update-downtime-and-interruption-recovery).

<a id="managed-remove-and-reinstall-142"></a>

## Remove and reinstall

From the verified bundle matching the installed version, run
`sudo python3 -B install.py remove`. This stops the services and removes
the application while keeping accounts, configuration, database, signing key
and backups. Keep the remaining files intact. To reinstall, run
`sudo python3 -B install.py install` from the same bundle and use your
existing login. Use [update](#update-the-frame) to change versions.

### Start over permanently

**Permanent removal erases presentations, settings, administrator, signing
key, configuration, local database and managed browser profiles.** First
[create and verify a backup](#back-up-the-frame) if you might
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

<a id="enroll-managed-hdmi-cec-221"></a>

## Enable HDMI CEC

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
automatically authorize another connection.

Leave `CEC_DEVICE` unset so the player can find the connector even if Linux
renumbers devices. Setting it requires that exact device.
The existing `postcardscene` service user needs read/write access to the CEC
character devices used for discovery. The installer uses the `video` group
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
