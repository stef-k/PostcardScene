# Use and manage your frame

[User guide](../index.md) · [Administration and troubleshooting](../operations.md)

For a first visit, [connect from another device](installation.md#connect-from-another-device)
or use the TV. Editing remotely lets the show continue. Sign in with the
administrator account you created during installation.

## Setup on the appliance

During Presentation or scheduled Screensaver, press **F12** or move the pointer to the bottom edge.
Choose **Set up frame** with a fresh Enter, Space or click. Tab changes focus
and Escape hides controls. Sign in with the normal administrator account.
Playback pauses while you work. Open **Presentations** to prepare photos or
preview a recording. Video starts muted. Use its controls to unmute or seek during Presentation.

Wait for **Draft saved** before leaving. **Save inactive** preserves the
selection. Reveal controls again and choose **Return to frame** even
if the browser stops responding. A confirmed **Show on frame** ends setup.
Saving a selection in Settings leaves setup open. Return uses the latest
selection, including remote changes, subject to Sleep and media availability.
A warning appears after 14½ minutes without local input. Choose Continue
before 15 minutes to stay. Sleep and expiry can discard pending edits.
Return ends only this visit. Logout and password reset revoke all logins.

If **Set up frame** is missing, check that the frame is awake and that
[playback and approved folders](installation.md#enable-the-frame) are configured.
Local setup requires labwc 0.9.3. On other versions, use remote access.
See [on-screen controls](../composition.md#local-playback-controls) to pause or skip.

### Signing out

**Log out all sessions** signs the administrator out on every device. Wait
for the login screen. If the database is unavailable, you may still be signed
in. Keep the device with you and use **Try again to log out all sessions**
when storage is available. If the frame has already left setup, sign in
again to retry. **Return to frame** ends only the local visit.

## Check playback

Open **Overview** and compare **Selected for the frame** with **Observed by the
player**. Match the reference beside the name when names repeat. A selection
can change before the player reaches the next item. Even a matching reference
identifies the presentation only. It cannot confirm the latest edit, a
specific photo or a visible picture on the TV.

- **Idle** with no selection is intentional. Choose a show in **Presentations**
  and confirm **Show on frame**. Enable a disabled selection in **Advanced →
  Sequences** or choose another.
- **Paused** waits for the appliance controls. A clock can replace still content
  or appear while items are unavailable. Leave local setup with **Return to
  frame**.
- For **Sleep** or a long wait, check [active hours and overrides](#weekly-schedule-and-temporary-overrides)
  and [Display status](display.md#troubleshoot-panel-status). Sleep holds
  playback even when the TV manages its own standby timer.
- A failed folder refresh can affect part of a show. Check storage and mounts,
  then [refresh the source](../sources.md#refresh-the-catalog). Retained files
  in the catalog do not prove the folder is online.

**Refresh status** gets a new reading. Readings expire after 30 seconds.
Check the [services](#services-and-logs) and [enable playback and panel control](installation.md#enable-the-frame)
if status remains unavailable after startup.

## Weekly schedule and temporary overrides

In the development build, open **Menu → Schedule**. Set the application
timezone in **Settings**. The baseline uses saved weekly hours. A temporary
override takes precedence. Check the target against the runtime observation
on **Overview** and check **Display** for power evidence. Applied means the
player admitted the mode and the panel policy was ready. It cannot confirm
what you see or hear.

- **Presentation** plays your selection with its audio settings. Disabled
  scheduling uses this mode and keeps your rows.
- **Screensaver** shows the moving [utility display](display.md) silently,
  even with Idle selected. A paused photo can reach its static limit while
  hidden. Returning to Presentation keeps Pause. Video may restart.
- **Sleep** silences playback and requests your configured power policy.
  Gaps sleep. Enabling an empty week means continuous Sleep.

Use **Add window** or **Remove window** to edit up to 64 rows. Save the whole
week together. For example, choose Monday 07:00–22:00 Presentation and
Monday 22:00–05:00 Screensaver. The second row ends Tuesday. With no
other windows, Sleep starts Tuesday at 05:00. Repeat both rows on each
start day for a daily pattern. End 00:00 means midnight. Use 00:00–00:00
for a whole day. Like modes can overlap. Different modes can touch but
cannot share minutes, including explicit Sleep. Follow the links to repair
conflicting rows. If someone saved first, review their values, copy any
changes you need and reload before editing again.

The later row owns a shared boundary. Skipped daylight-saving minutes
never occur. Repeated minutes follow the rule twice. Clock or zone changes
recompute the current mode without replay. The next weekly change ignores
overrides. Choose any temporary mode for 1–10080 minutes. Replacing it
starts a fresh duration. The absolute expiry survives restart.
**Resume schedule now** clears it. Neither action saves weekly edits.
On the frame, **Cancel** at a Schedule Sleep prompt keeps your weekly edits
open. While the prompt is open, Enter in Duration leaves the override unchanged.
Choose **Confirm Sleep** to apply it. Editing the pending week or override
dismisses its prompt. Save again to apply your edits. If the saved week,
override or immediate Sleep effect
changes before confirmation, review the current settings and repeat the
action. **Discard draft** reloads the saved week.
Allow 15 seconds for reconciliation and extra time for display readiness.

### Recover locally before choosing continuous Sleep

Keep remote administration available. Attached-keyboard recovery is pending
physical qualification. Test a short override with automatic expiry before
relying on a dark TV. Signal alone may leave the TV in standby.

1. For Screensaver press **F12** or move to the bottom edge. Separately
   confirm **Set up frame** and sign in. No transport is available.
2. During Sleep use one USB keyboard attached to the running appliance.
   Start with both Shift keys and F10 released. Press both Shifts within
   two seconds. Hold both through two complete F10 presses and releases
   within three seconds of pressing the second Shift. Release both Shifts
   within two seconds of the second tap.
3. Wait for login before typing. Sign in normally. Maintenance lasts at
   most 15 minutes **including wake and launch**. Activity cannot extend
   it. Return follows current policy. Change the schedule or override if
   you want to stay awake. Weekly edits that keep Sleep in effect leave
   the deadline unchanged. A new Sleep override ends maintenance immediately.
4. If login does not appear within 90 seconds, check TV power and HDMI input,
   reconnect the keyboard and check Schedule from another device. Check
   [installation health](installation.md#check-the-installation) and the
   maintenance socket. Ordinary input and repeated wake requests cannot
   repair an unavailable display. If the frame loses display readiness
   during maintenance, the visit ends. After recovery, repeat the keyboard
   gesture to open a new login if the frame is still asleep.

Awake changes keep your local editor open. Moving previews stop in
Screensaver and maintenance. Play again explicitly in Presentation.
Save before Return. A scheduled Sleep warning cannot be dismissed with
Continue. Immediate Sleep can end setup without warning or saving anything.
After signing in again, reopen acknowledged drafts and check revisions.
Browser-only fields, credentials and changes still being saved can be lost.

<a id="video-hdmi-audio-76"></a>

## HDMI audio

Video starts silent. For sound on the tested Pi, set
`VIDEO_HDMI_OUTPUT = "HDMI-A-2"` in `/etc/postcardscene/config.py`,
substituting the connected HDMI port (`HDMI-A-1` or `HDMI-A-2`).
Restart `postcardscene-runtime.service`. Check **Enable audio** on the
Video Widget, check its volume and unmute the TV.

If the picture plays silently, check that the clip has an audio track, the
TV supports LPCM and the player account has access to the audio device.
The player will not switch to another output. After reconnecting HDMI,
play the clip again. See [tested formats](../composition.md#video-compatibility).

<a id="installed-runtime-service-122"></a>

<a id="installed-web-service-125"></a>

<a id="playback-worker-capability-89"></a>

## Services and logs

Use SSH or an independent console. Check the service that matches the symptom.

| Service | When to check |
| --- | --- |
| `postcardscene-web.service` | Sign-in or administration pages fail. |
| `postcardscene-runtime.service` | Playback, folder refresh, schedules or power control stop responding. |
| `postcardscene-graphics.service` | No output on the TV even when the frame should be active. |

```bash
systemctl status postcardscene-web.service postcardscene-runtime.service postcardscene-graphics.service
sudo journalctl -b -u postcardscene-runtime.service -n 50
sudo /opt/postcardscene/venv/bin/postcardscene-doctor
```

Substitute the affected unit in the journal command. Review logs privately.
Keep passwords, keys, private addresses and media paths out of public reports.
After correcting a problem, restart only the affected service, for example
`sudo systemctl restart postcardscene-web.service`. This leaves playback
running. Restarting the runtime loses Pause, position and recent history.

<a id="owned-storage-snapshot-123"></a>

### Low disk space

In **Overview → Owned storage**, check the affected filesystem with
`df -h /var/lib/postcardscene /var/cache/postcardscene /run/postcardscene`.
Warnings start below 1 GiB or 5% free, critical alerts below 256 MiB or 2%.
Check logs and move unrelated files to free space. Preserve the database,
its companion files, signing key and backups. Refresh Overview. Automatic
[Chrome cache cleanup](../reference/runtime.md#chrome-disk-cache) can only
help on the filesystem containing the cache.

<a id="production-control-plane-131"></a>

<a id="security-audit-and-host-trust-134"></a>

## Network access

The default address is `127.0.0.1:8080` on the appliance. Use an
[SSH tunnel](installation.md#connect-from-another-device) for private access.
For a permanent address, arrange DNS, a trusted TLS certificate and an
HTTPS reverse proxy on the same host. PostcardScene does not install these.
In `/etc/postcardscene/config.py`, use your own hostname in place of the example.

```python
WEB_TRANSPORT_MODE = "reverse_proxy_https"
WEB_BIND_HOST = "127.0.0.1"
WEB_BIND_PORT = 8080
TRUSTED_HOSTS = ["display.example.com"]  # replace with your external Host
```

Forward to `127.0.0.1:8080`. Have the proxy replace incoming
`X-Forwarded-For`, `X-Forwarded-Proto` and `X-Forwarded-Host` with the
actual client address, `https` and the external hostname. Configure HSTS
at the proxy. Keep the backend private. Plain HTTP over a network exposes
login details. See [network settings](../reference/runtime.md#production-control-plane-131)
for all options.

For local setup, the frame must be able to reach that address and trust the
certificate. With multiple names or a nonstandard port, set
`WEB_LOCAL_ORIGIN = "https://display.example.com:8443"` to the actual origin.
Restart the web and runtime services and test both sign-in routes.

## Show Weather on the frame

Use the [secure connection controls](#read-gitlab-project-issues). In
**Advanced → Sources → Add connection → Weather**, enter a name, read
the Search disclosure and choose **Find places**. Check country, region,
timezone and coordinates before choosing a result. Choose again if it
expires after 15 minutes. Search uses Open-Meteo even for Pirate Weather.

- Choose **Primary** and optionally the other provider as **Backup**.
  Authorize each destination. Open-Meteo is for personal noncommercial
  use. Pirate Weather needs an adult account and a personal
  [free-plan API key](https://pirateweather.net/). Enter it only in the
  protected API key field. Changing the location or order can require
  re-entry. Removing Pirate Weather clears the saved key. Revoke obsolete
  keys with the provider. Treat backups as sensitive location data.
- **Test connection** reads only the chosen provider. **Save connection**
  starts enabled refresh even if you discard the show. The default is
  every 15 minutes. Share a Source between Widgets to conserve quota.
  Pirate Weather allows 10,000 calls per month. This frame limits starts
  to 12 per hour including tests. Other clients can exhaust the allowance.
  Choose a longer interval or disable unused Sources.
- In a rich show choose **Add Widget → Weather**. Replace the fictional
  sample with a saved Source or add one here. Choose units and fields.
  **Refresh preview** reads local data only. Review at the intended size.
  If attribution cannot fit, enlarge the panel or move it above overlapping
  layers. **Save inactive** and **Show on frame** are separate decisions.
- In [Display → Utility screensaver](display.md#choose-what-moves), add
  Weather, choose a Source and units, then confirm and save. To change
  a shared destination, switch away from any selected show and detach the
  saver first. Do this after [restore](installation.md) before confirming
  the Source and entering a new key. Recheck draft references.

Today follows the place timezone. The clock follows the frame timezone.
Model estimates can differ between providers. A missing field or mismatched
daily boundary leaves that part blank. A failed refresh can switch supplier.
After takeover the primary normally gets another try after two intervals.
Check Sources for the actual supplier, last success and next attempt.
Server limits can delay retries. Use **Retry saved connection** after
correcting access problems. Refused data disappears immediately. During
temporary outages, stale data expires three intervals after success.
Sleep stops requests while the data ages. With no remaining content the
frame can move on or show the clock.

## Read GitLab project issues

Use **Advanced → Sources → Add connection** on the configured HTTPS
site or a loopback-only listener using its literal address and port.
For an SSH tunnel, keep the same port at both ends. At a reverse proxy,
disable body logging, caching and disk buffering for connection requests,
including the `/local` routes. Keep form submissions under 16 KiB.

Enter the server origin without a path and the numeric project ID.
For a LAN server, arrange [host approval](installation.md#connection-keys-and-private-services)
first. Start with Anonymous. If necessary use an expiring read_api token
restricted to that project. Only choose servers you trust with the token.

**Test connection** makes one read without saving. **Save connection**
can work offline. An empty result means no open issues were visible.
Check access and the project number before assuming there are none.
Use **Retry saved connection** after correcting a problem. It leaves edits
alone and respects server delays and a one-minute minimum between reads.

Refresh runs every 15 minutes by default. During temporary outages a stale
value lasts at most three intervals from the last success. Access refusal
withdraws the value immediately. Sleep pauses requests while data ages.
Restart starts with an empty cache. This release shows results in Sources
and does not add a GitLab Widget.

<a id="local-administrator-recovery-133"></a>

## Recover administrator access

After five failed attempts from one address in five minutes, wait up to
five minutes before trying again. For a forgotten password, use the Linux
console or SSH. There is no default password or email reset.

1. Stop or restrict web access while recovering; for a stopped service use
   `sudo systemctl stop postcardscene-web.service`.
2. Run the packaged reset as the managed web identity with its existing trusted
   configuration (replace `admin` with the existing username):

   ```bash
   sudo -u postcardscene-web env POSTCARDSCENE_CONFIG=/etc/postcardscene/config.py /opt/postcardscene/venv/bin/python -m flask --app postcardscene.web:create_app auth reset-password --username admin
   ```

   Enter and confirm the new password at the hidden prompt, never in arguments.
3. If the reset succeeds, run `sudo systemctl restart postcardscene-web.service`
   and sign in with the new password. All previous sessions are revoked.

If the signing key is missing or damaged, keep the web service stopped
and [restore a matching backup](installation.md#restore-a-backup).
Do not generate a replacement key or delete drafts to retry setup.
