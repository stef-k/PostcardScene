# Runtime and services — technical reference

[User guide](../operations/runtime.md) · [Architecture](../architecture.md) · [Contributor guide](../development.md)

Use this guide to operate the installed runtime and web services, configure the
production control plane, inspect owned storage, and manage playback and schedules.

Return to [Appliance operations](../operations.md). Provisioning and recovery are in
[Installation and diagnostics](installation.md); graphics, rendering and panel
contracts are in [Display, rendering and panel control](display.md).

## Installed runtime service (#122)

The package asset `postcardscene/runtime/systemd/postcardscene-runtime.service`
is the canonical RuntimeHost unit. #26 supplies the managed environment at
`/opt/postcardscene/venv`, installs/enables the unit for `multi-user.target`, and
provisions users, groups, directories and protected configuration. These assets
perform no installation or host mutation themselves. The independent web unit is described below.

The unit executes `/opt/postcardscene/venv/bin/postcardscene-runtime` directly as
`postcardscene:postcardscene`, with `Type=exec`. Its only application environment
setting is `POSTCARDSCENE_CONFIG=/etc/postcardscene/config.py`; both installed
application services use that trusted operator Python file. Never populate it
from ordinary web input. A specified missing/unreadable file fails startup.

Supervision is `Restart=on-failure`, `RestartSec=5`,
`StartLimitIntervalSec=60`, `StartLimitBurst=5`, `TimeoutStartSec=15`, and
`TimeoutStopSec=30`. `KillMode=control-group` and `SendSIGKILL=yes` bound remaining
process cleanup after cooperative SIGTERM. Thirty seconds accommodates sequential
component joins; the graphics service's five-second stop limit is insufficient
for the runtime. Clean SIGTERM exits zero without crash restart; fatal startup,
worker or cleanup failure exits nonzero. Repeated failures eventually hit the
start limit and require operator diagnosis. Boot activation requires #26 enablement.

`After=postcardscene-graphics.service` and `Wants=postcardscene-graphics.service`
order startup without coupling lifetimes. There is no `Requires`, `BindsTo` or
`PartOf`: graphics absence/recovery must leave catalog/background work alive.
Graphics clients check readiness before use. Renderers remain runtime-owned and
are never placed in labwc autostart. `Type=exec` confirms process execution,
not completion of application startup checks.

| Installed authority | Responsibility |
| --- | --- |
| `/etc/postcardscene/config.py` | Shared trusted operator configuration; #26 provisions/protects the file and parent. |
| `/var/lib/postcardscene` | Shared durable SQLite state, group `postcardscene`; never automatically cleaned. |
| `/var/lib/postcardscene-web` | Private durable web signing authority; web-owned 0700, key 0600. |
| `/var/cache/postcardscene` | Replaceable application caches, including the [Chrome disk cache](#chrome-disk-cache). |
| `/run/postcardscene` | Transient state including panel and photo sockets; systemd/installer ownership, never durable or backed up. |
| `/run/postcardscene-wayland` | Independent graphics-service input channel directory. |
| `/run/user/<runtime-uid>/wayland-0` | Compositor socket in the dedicated PAM-owned runtime directory. |
| Logs | Journald only in V0; no duplicate application `/var/log/postcardscene` tree. |

Application startup never recursively creates, changes ownership of, or deletes
these roots. Missing/foreign/unsafe authority fails or degrades at its owning
capability. #26 owns provisioning; #27 owns backup destinations and recovery.

The runtime CLI uses stdlib logging to stderr, captured by journald along with
stdout. Fixed messages report startup beginning, entry into normal service,
shutdown beginning/completion and fatal failure. Default diagnostics omit raw
exceptions/tracebacks, media paths, URLs, device selectors, environment values,
secrets and subprocess output. No UI status parses journal text. Inspect with
`journalctl -u postcardscene-runtime.service`; distro/systemd journal limits own
persistence/rotation. The application does not mutate `journald.conf`; #26/#28
retain host journal usage documentation/checks.

Restart constructs a fresh RuntimeHost and discards transient playback state.
Startup checks existing database compatibility/integrity without auto-migration
or repair. See the [Pi service and recovery evidence](../evidence/127-pi-recovery.md)
for measured reboot behavior and the limits of that evidence.

## Installed web service (#125)

The packaged `postcardscene/web/systemd/postcardscene-web.service` executes exactly
`/opt/postcardscene/venv/bin/postcardscene-web` as `postcardscene-web:postcardscene`.
Its only application environment setting is
`POSTCARDSCENE_CONFIG=/etc/postcardscene/config.py`. The [production serving
contract](#production-control-plane-131) owns all bind, Host, proxy and cookie
settings in that trusted file; the unit duplicates none of them.

The unit uses `Type=exec`, `Restart=on-failure`, `RestartSec=5`,
`StartLimitIntervalSec=60`, `StartLimitBurst=5`, `TimeoutStartSec=15`,
`TimeoutStopSec=30`, `KillMode=control-group`, `SendSIGKILL=yes` and
`WantedBy=multi-user.target`. Execution is not HTTP readiness. Invalid startup
exits nonzero and is eligible for restart/rate limiting. Default SIGTERM terminates
Waitress's foreground process, including its threads; it does not promise request
draining or emit the normal-return “stopped” message. Systemd treats SIGTERM as a
clean termination for this service type; explicit stop does not trigger restart.
After the stop timeout systemd kills remaining cgroup processes.

There is no runtime/graphics ordering or lifetime dependency in the web unit and
no reverse web dependency in those units. Stopping, restarting or losing one
service cannot propagate a systemd stop to the others. Control-plane availability
still depends on its own healthy configuration, signing authority and database.
Startup neither migrates nor repairs the database or filesystem permissions.

Hardening uses `NoNewPrivileges=yes`, empty bounding/ambient capability sets,
`PrivateDevices=yes` and `DevicePolicy=closed`. `ProtectSystem=strict` leaves only
`/var/lib/postcardscene` writable in the persistent filesystem. The private
`/var/lib/postcardscene-web/session.key` remains readable, but read-only inside the
service; initialize/recover it separately while web is stopped. `ProtectHome=yes`
hides home directories, and `InaccessiblePaths=-/run/postcardscene-wayland` masks
Wayland authority when present at startup. If graphics creates it later, its
runtime-owned 0700 mode still denies the separate web UID access. `PrivateTmp=yes` provides disposable
private temporary space needed for Waitress request/response buffering. It is not
a durable cache or an application log tree.

`RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6` preserves the panel client and
both configured IP transport modes; no private network namespace is introduced.
The runtime-owned 0750 `/run/postcardscene` remains visible and read-only: connecting
to its 0660 sockets does not require directory writes. The shared primary GID
satisfies SO_PEERCRED for the panel, playback, visit and photo sockets.
Web gets no device supplementary groups or hardware command authority.

#26 provisions both identities, trusted config, shared DB/WAL/SHM permissions,
private web key, package/static assets and any proxy, then copies/enables this
versioned unit. Custom development database/key paths under home or outside these
installed roots are not supported by this unit. No directories, keys or schemas
are created by systemd startup hooks. #29/#134 retain the final privilege audit.

Stdout/stderr go only to journald: inspect with
`journalctl -u postcardscene-web.service`. Existing fixed startup/server diagnostics
omit request URLs, cookies, form fields and credentials. There is no access log
or duplicate `/var/log/postcardscene` tree. Diagnose repeated startup failures and
correct trusted configuration/provisioning before resetting the start limit.

Asset assertions and real foreground loopback tests cover both transport modes,
private-key loading, unchanged durable bytes, sanitized logs and bounded SIGTERM.
They model installed roots under the test UID. A separate local systemd user-service
smoke on 2026-09-09 used the built wheel and locked dependencies, the unit's
hardening/supervision properties, `PrivateUsers=yes`, and disposable bind-mounted
installed roots. Both transport modes served login/static assets, loaded the private
key, wrote SQLite, connected to the read-only runtime directory's panel socket,
and stopped through systemd. Home/device access was denied and the key was
read-only. The smoke used the test UID and invoked the same Python entry function
through the mapped environment; it does not prove installed two-UID DB/WAL/SHM
permissions or real runtime/graphics stop propagation. Those installed-host checks
remain required with #26 provisioning; physical Raspberry Pi/unattended evidence
remains #127. No physical-support claim follows from these software tests.

## Production control plane (#131)

V0 uses only Waitress 3.x, a pure-Python single-process threaded WSGI server,
through the packaged foreground command:

```bash
POSTCARDSCENE_CONFIG=/etc/postcardscene/config.py /opt/postcardscene/venv/bin/postcardscene-web
```

This is the installed launch contract, not an installation command. #125 owns
`postcardscene-web.service`; #26 provisions the environment, users and directories.
No runtime/background worker starts with web. The development Flask server is
never a production substitute. Invalid configuration/startup exits nonzero with
fixed stderr diagnostics; Flask/Waitress diagnostics omit raw values/tracebacks.
No request-access log is added.

The same trusted operator Python file used by RuntimeHost contains serving fields;
none belong in SQLite or administrator forms. A minimal loopback configuration is:

```python
TRUSTED_HOSTS = ["localhost", "127.0.0.1"]
# Defaults:
WEB_TRANSPORT_MODE = "direct_http"
WEB_BIND_HOST = "127.0.0.1"
WEB_BIND_PORT = 8080
WEB_ALLOW_INSECURE_REMOTE_HTTP = False
```

`TRUSTED_HOSTS` is mandatory and nonempty in production. Entries must be strings
without whitespace/control characters, URL schemes/paths or wildcard `*`.
Flask's leading-dot subdomain syntax is supported; Flask performs Host matching.
`SERVER_NAME` is neither a bind selector nor a Host allowlist. Bind hosts must be
IP literals; ports must be integers 1024–65535, with booleans rejected. The insecure
opt-in is strictly boolean. Direct HTTP ignores forwarded authority and forces
`SESSION_COOKIE_SECURE=False` even if configuration asks otherwise.

For deliberate private-LAN plaintext exposure, choose a non-loopback IP (or
wildcard IP `0.0.0.0`/`::`), set the appropriate `TRUSTED_HOSTS`, and explicitly
set `WEB_ALLOW_INSECURE_REMOTE_HTTP=True`. **Passwords and session traffic travel
in plaintext. This is unsuitable for untrusted networks or Internet exposure.**

Secure network-facing deployment uses a same-host HTTPS reverse proxy:

```python
WEB_TRANSPORT_MODE = "reverse_proxy_https"
WEB_BIND_HOST = "127.0.0.1"
WEB_BIND_PORT = 8080
TRUSTED_HOSTS = ["display.example.com"]  # replace with your external Host
```

Waitress accepts forwarding authority only from peer `127.0.0.1`, count exactly
1, trusting only X-Forwarded-For, X-Forwarded-Proto and X-Forwarded-Host. The proxy
must supply the actual client, external HTTPS scheme and external Host, replacing
untrusted inbound values. Other forwarding headers are cleared. No ProxyFix is
used. Requests without application-visible HTTPS receive 400; Flask validates the
external Host after Waitress rewrites it. Secure cookies are forced true.
Both modes retain HttpOnly, SameSite=Lax and the 12-hour session limit.
#26/#28 own proxy prerequisites/examples; this command installs no proxy, TLS
certificate, firewall rule or DNS configuration.

### Setup on the appliance

On an awake frame, press **F12** or move the pointer to the bottom edge.
Choose **Set up frame** with a fresh Enter, Space or click. Tab changes focus
and Escape hides controls. Sign in with the normal administrator account.
Playback pauses while you work. Open **Presentations** to prepare photos or
preview a recording. Video starts muted. Use its controls to unmute or seek.

Wait for **Draft saved** before leaving. **Save inactive** preserves the
selection. Reveal controls again and choose **Return to frame** even
if the browser stops responding. A confirmed **Show on frame** ends setup.
Saving a selection in Settings leaves setup open. Return uses the latest
selection, including remote changes, subject to Sleep and media availability.
In **Settings**, choose the local inactivity timeout in whole minutes.
The default is 15 minutes. Typing, clicking or scrolling keeps setup open,
even when Sleep is due. Choose **Continue** during the last 30 seconds to
stay. Save before leaving. Return and inactivity discard unsaved changes.
Return ends only this visit. Logout and password reset revoke all logins.

If setup is missing, check managed playback, panel scheduling, approved
media roots, the photo listener, the installed input emitter and the GTK
overlay. The setup bindings require labwc 0.9.3. Other versions keep ordinary
display operation. Restart graphics and runtime after provisioning the
bindings. Remote administration remains independent.

Use the same serving settings for both services. Direct HTTP prefers the
trusted listener address and bind port.
Otherwise one exact trusted hostname can supply the host. HTTPS uses the
external proxy origin (default port 443). For ambiguous hosts, patterns or
a different external port, set `WEB_LOCAL_ORIGIN` to the complete trusted
origin, for example `"https://display.example.com:8443"`. Use the configured
transport and omit credentials, paths, query and fragment. The appliance
must reach and trust the proxy certificate at that name. There is no direct
backend fallback. Restart both services after changing the origin.

### Signing out

**Log out all sessions** signs the administrator out on every device. Wait
for the login screen. If the database is unavailable, you may still be signed
in. Keep the device with you and use **Try again to log out all sessions**
when storage is available. If the frame has already left setup, sign in
again to retry. **Return to frame** ends only the local visit.

### Login throttling

Login protection allows five failures per client IP in a rolling five minutes.
The fifth still shows ordinary login failure; later POSTs return 429 and a
`Retry-After` of 1–300 seconds. Wait for that interval before retrying. Successful
login clears the IP's history. Invalid forms count; CSRF-rejected requests do not
verify passwords. Failure and throttle pages use the same message and do not
redisplay submitted credentials. Clients behind the same NAT share the budget.

The limiter lives only in the single web process: restarting it clears history.
Its 256-IP bound evicts the least recently active entry without an ongoing login;
expired idle entries are removed first. Concurrent verification reserves slots;
capacity occupied only by ongoing attempts may return a one-second retry.
IP churn can evict histories, so this does not make Internet exposure safe.
The client IP comes exclusively from the Waitress boundary described above.

Remote control pages deny framing. The isolated local setup browser allows
same-origin framing for its own interface. Responses prevent MIME sniffing,
limit HTTPS referrers to the same origin, omit HTTP referrers and deny
camera, microphone, geolocation and payment access.
Strict CSP permits local scripts/styles/assets and Bootstrap's embedded SVG
images, without remote assets or inline script/style exceptions. Non-static
responses remain `Cache-Control: no-store`. The application does **not** emit
HSTS: configure it at the external same-host HTTPS proxy for secure deployments.
Direct HTTP remains supported; cookie/session settings are unchanged.

The installed web UID is `postcardscene-web`, primary GID `postcardscene`.
Runtime retains UID `postcardscene`. Web receives no runtime graphics/device groups
(DRM/render/video/audio/CEC/input) or access to `/run/postcardscene-wayland`.
Runtime-owned `/run/postcardscene` uses group `postcardscene`, mode 0750;
`panel-control.sock` and `photos.sock` use that group, mode 0660. The web primary
GID satisfies SO_PEERCRED without directory replacement rights. The runtime
opens the separate [photo setup socket](../architecture/control-plane-and-security.md#remote-photo-setup-235)
when allowed roots are configured, including in catalog-only mode. If browsing
is unavailable, check both services, their shared root configuration and the
runtime directory. Grant media access to the runtime only.

For mounted Sources, arrange the SMB/NFS mount on the host before use.
Check that the runtime sees the expected mount at the configured path.
Keep local roots separate from mountpoints and use literal paths without
symlinks. In **Prepare photos**, choose **Network (NAS)** for mounted
folders. Under **Videos**, use **Play** or enter an exact video file name
if the listing is partial. Playback starts muted in your browser. Use its
controls to seek, unmute or replay, and **Stop** to release the recording.
Format support depends on your browser. Videos never join the photo
selection or change playback on the frame.

If a share disappears, restore
the mount and refresh under **Advanced → Sources**. Never switch its kind
to local to bypass a failed check. A timeout or sample limit leaves
eligibility unresolved. Retry after checking storage or narrow the sample.

Shared SQLite remains `/var/lib/postcardscene/postcardscene.sqlite3`, with shared
application group access. #26 owns exact directory/file modes and umask, and
#125/#26 must prove web/runtime two-UID WAL/SHM writes. Neither process recursively
repairs ownership or permissions. Private signing authority is separately
`/var/lib/postcardscene-web/session.key`: web-owned directory 0700 and regular key
0600, exactly 32 bytes, no symlink/extra hard link. #26 provisions/initializes it
with existing auth CLI as the web identity; RuntimeHost never reads it. Existing
installations using an explicit `SESSION_SECRET_PATH` keep that override; no key
is automatically moved or regenerated. #27 owns sensitive backup/restore of this
secret and administrator DB state. These are software contracts, not evidence of
installed two-UID operation or physical Raspberry Pi/network validation.

## Owned storage snapshot (#123)

Authenticated **Overview** shows one **Owned storage** row for durable state
(`/var/lib/postcardscene`), replaceable cache (`/var/cache/postcardscene`) and
transient runtime storage (`/run/postcardscene`). Durable state appears first;
each class shows its current state and, when available, rounded free GiB.
A missing/inaccessible root is unavailable, including on an unprovisioned checkout.
Custom database locations are not discovered by this row; database integrity
remains a separate check.

Critical means free space **below 256 MiB or below 2%**. Otherwise warning means
**below 1 GiB or below 5%**; otherwise healthy. MiB is 1024 * 1024 bytes and GiB is
1024 * 1024 * 1024 bytes. Comparisons are strict: equality does not trigger that
dimension, but the other dimension can still degrade health. Critical takes
precedence, then warning, unavailable and healthy. Details retain all unavailable
checks even when another resource produces a worse overall state.

Free space uses filesystem `f_bavail`, excluding blocks reserved for root, with
fragment-size byte conversion (block size only when fragment size is zero).
Invalid statistics become unavailable. Refresh Overview to check current space.
Opening the page only reads storage statistics. It cannot start cleanup or tell
you whether cleanup ran. For an unavailable check, verify the installed path
and service access. If warning or critical persists, **free space on the affected
filesystem** and refresh. Check host usage and journal retention with the host
administrator. [Chrome cache cleanup](#chrome-disk-cache) can recover only
replaceable files on the cache filesystem.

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

**Refresh status** reads a new snapshot. Samples expire after 30 seconds.
With scripts disabled the page shows only the snapshot at load. Stale or
missing status cannot confirm playback. After startup, check the
[runtime service](#installed-runtime-service-122), [playback configuration](#playback-worker-capability-89)
and [panel service settings](display.md#live-panel-runtime-and-local-control-113).
Both features must be enabled for player status. Check runtime directory
permissions if the socket cannot start. Administration remains available.

## Playback worker capability (#89)

Managed playback defaults to catalog-only. On Ubuntu ARM64, once the
[Chrome package, private profiles and GTK/layer-shell prerequisites](installation.md#chrome-apt-authority-and-security-updates-93-c3c)
are verified, set `PLAYBACK_LAUNCH = "managed"` in trusted
`/etc/postcardscene/config.py` and restart only `postcardscene-runtime.service`.
Select an active Sequence in the control plane. Choose Idle for no active
Sequence, or set `PLAYBACK_LAUNCH = False` and restart the runtime to disable
playback and local controls. Updates leave this operator choice unchanged.
The packaged runtime accepts only `False` or the fixed managed launcher, which
uses the appliance Wayland session, distinct Chrome profiles and `/usr/bin/python3`
for the GTK overlay. There is no managed launcher for Raspberry Pi OS yet.

For local development outside the packaged unit, a test launcher can supply a
mapping with exactly `command`, `trusted_profile`, `web_profile` and
`overlay_python`. Executable and profile paths must be absolute, and profiles
must be private and separate. The packaged runtime rejects this mapping and
invalid configuration fails startup.

Shutdown closes the local controls command gate, wakes playback and cancels and
retires in-flight content before waiting on controls and the independent catalog,
output and panel owners. Playback and controls each have a five-second join bound.

A scene switch confirms native group retirement before replacing the browser.
Failure to confirm retirement keeps playback stopped and reports a fixed cleanup
failure. The existing output monitor wakes playback to check the static browser
leader without polling the page, including when paused. A lost browser is
retired before bounded fallback and the user's Pause is retained. On whole-unit
stop or death, systemd terminates all runtime cgroup
members. Do not follow singleton links to clear failures. Controls reconnect
after recoverable labwc loss without restarting the playback worker.
Seek, mute and volume clicks belong to the video shown by the overlay. A clip
change discards old queued video clicks before accepting controls for the new clip.

The local Python command seam accepts `next`, `previous`, `pause`, `resume`,
`toggle_pause`, `seek_relative`, `mute`, `unmute`, `set_volume`, and
`set_output_suppressed`. Commands return Futures with fixed outcomes, never backend
exception details. Seek is limited to finite ±3600-second deltas and volume to
integer 0–100; actual availability and seek bounds remain presenter responsibilities.
A full 32-command mailbox returns busy. `request_shutdown()` bypasses the mailbox.
Do not wait for command results on the playback thread itself.

Pause holds remaining dwell and automatic progression without reopening the active
video. Video status reads cannot delay a timed Scene past its dwell budget.
Manual navigation retains Pause, including video paused from its first authoritative
state. Web pages remain live while logically paused. Suppression retires output/audio
and holds progression without changing user Pause or claiming panel standby. Release revalidates the
current step; a video may restart from its beginning. Live scheduling is the
sole runtime caller of suppression. Scheduled Sleep retires the utility saver
just like other visible presentations before requesting panel power.

To apply a changed selection during ordinary paused playback, use local Next
or resume playback. While the saver is showing, the playback retry also
observes selection changes. **None / Idle** leaves black HDMI output once
the worker rereads settings. It is not panel standby. A runtime restart rereads the saved active
selection and fallback dwell, but resets the current step, history, media stream
and Pause. An ordered Sequence starts at its first eligible occurrence.
See the [mixed-Sequence run](../evidence/94-pi-mixed-sequence.md) for native
input, failure and recovery observations.

### Video HDMI audio (#76)

The managed trusted Canvas is silent by default. On the qualified Ubuntu
ARM64/Pi 5 path, optionally add `VIDEO_HDMI_OUTPUT = "HDMI-A-2"` to the trusted
runtime configuration, then restart `postcardscene-runtime.service`. Set it to
the physical HDMI connector wired to the intended display. The reference test
used HDMI-A-2. The selector maps HDMI-A-1 and HDMI-A-2 to their corresponding
on-board Pi ALSA PCMs. No other sound device or system default is selected.
Omit the setting to keep all trusted video silent.

The appliance UID needs normal playback access to the selected PCM. The
display must advertise LPCM. Audio is opt-in per Video Widget and transient
controls only apply after Chrome opens that PCM. A missing track, a disconnected
or occupied output, or an unverified stream stays silent without routing to
another device. Ordinary video can continue. If an active output is lost,
that presentation stays silent until a video is selected again.
With an opted-in track starting at volume zero, **Volume +10** can try opening
an available HDMI route without showing it as already open.

See the [video compatibility boundary](../composition.md#video-compatibility)
for the tested combinations. HDMI audio routing is not HDMI-CEC television
power control.

Eight ordinary failed attempts produce safe degraded idle and a five-second backoff.
Intentional Idle is normal; disabled/no eligible configuration is degraded and
reevaluated boundedly. Public snapshots expose composition IDs and safe progress,
never source paths or URLs. They describe the last worker update rather than a
continuously refreshed clock. Restart discards Pause, current step, dwell and history.

## Chrome disk cache

Managed playback directs Chrome's HTTP and code caches to separate private
directories. Chrome decides how much space to use.

| Content | Directory | Advisory target |
| --- | --- | ---: |
| Images and pinned video | `/var/cache/postcardscene/chromium/trusted_image` | 32 MiB |
| Isolated web pages | `/var/cache/postcardscene/chromium/untrusted_web` | 512 MiB |

The combined 544 MiB target reserves no space and imposes no hard quota.
Total browser storage can be larger. Profiles, legacy in-profile caches,
cookies, preferences, local storage, IndexedDB, service workers, Cache Storage
and GPU data remain outside this policy. Playback serves original images and
video with `no-store`.

Managed playback checks [owned storage](#owned-storage-snapshot-123) at startup,
after browser retirement and periodically. A cache warning or critical reading
can trigger cleanup. A durable-state warning or critical reading qualifies only
when it shares the cache filesystem. Runtime storage alone never triggers it.

While the corresponding browser is inactive, the runtime can remove files
only in the `Cache` and `Code Cache` subdirectories of `trusted_image/SceneCanvas`,
`trusted_image/Default` (legacy) and `untrusted_web/Default`.
It leaves directories, profiles and website data intact. It never interrupts
playback, resets profiles or deletes original media, application state, backups
or logs. Busy or uncertain owners and unsafe files can prevent reclamation.
At most once a minute, a pass can remove up to 512 files. Large caches can take
several passes. Check `journalctl -u postcardscene-runtime.service` for examined
and removed counts, blocked work, pass limits and fresh cache and durable-state
readings. A removal count does not guarantee enough free space. If space stays
low, free space on that filesystem even if the runtime removed some files.

If managed Chrome cannot start, check that the installed cache root and its
Chrome directories are writable private directories owned by `postcardscene`
(mode `0700`), without symlinks. Invalid cache paths block launch. Preserve
the browser profiles when correcting the installation.

## Weekly schedule and temporary overrides

Open **Schedule** after logging in. The page shows the saved configuration's
current Active/Sleep decision at page load, evaluated in the application timezone.
Change that single IANA timezone in **Settings**; Schedule has no separate zone.
The decision describes configured intent, not measured playback or panel power.

- **Disabled** means normally active all the time, preserving any saved windows.
- **Enabled** means active inside any matching weekly window and asleep outside.
- **Enabled with no windows** intentionally means sleep all the time.

Use **Add window** and **Remove window** to edit a draft of up to 64 weekday rows.
Multiple spans per day and overlaps are allowed; any matching span means active.
**Save schedule** replaces enablement and the complete window list together.
Invalid rows leave the saved configuration intact. **Discard draft** reloads the
saved state. Draft changes do not affect the displayed current decision.

Enter local times as `HH:MM`, from `00:00` through `23:59`. An **end of `00:00`**
means end of that day (`24:00`), so `00:00` to `00:00` is a full local day.
A window includes its start minute and excludes its end. Overnight activity needs
two explicit rows: for example Monday `22:00` to `00:00`, then Tuesday `00:00`
to `06:00`. A single `22:00` to `06:00` row is rejected. Sunday overnight activity
continues in a Monday row. Windows are never automatically merged or split.

Daylight saving follows the local wall-clock minutes that actually occur:
spring-forward skipped minutes never match; repeated fall-back minutes obey the
same window in both occurrences. Timezone changes and clock corrections cause a
fresh current-state evaluation, without replaying missed transitions.

The separate **Temporary override** form offers **Keep active** or **Sleep** for
an integer **1–10080 minutes** (at most seven days). It replaces any prior override,
persists across web/runtime restarts, and leaves weekly windows and enablement
unchanged. Expiry is stored as an absolute UTC instant and displayed in the
application timezone, including its UTC offset. Expired overrides no longer affect
the decision. **Resume schedule now** clears the override and returns to the saved
baseline. These actions do not save an unsaved weekly draft. There is no indefinite
override. Keep active changes the operating decision, not presentation policy.

Flask only saves durable configuration. With playback and panel power enabled,
the runtime evaluates current intent at startup and reevaluates within 15 seconds
after saves, clock/timezone changes and override expiry. It never replays missed
transitions. Configuration does not send an immediate command to the runtime.
An observed expired override stays ineffective in the running process during
cleanup retries, even after a backward clock correction. A new save replaces it
even if the state and expiry are identical. If the runtime restarts before
cleanup commits, it evaluates the saved override against the current clock.
Panel readiness can take longer than one reevaluation interval.

Under the #104 contract accepted and merged in PR #206, Sleep retires
playback and audio before requesting panel standby. It holds
playback even when panel standby cannot be confirmed. Wake waits for panel
readiness and any configured wake delay, then checks current Active readiness
at the playback release boundary. A user Pause
survives sleep and wake. Exact video position is not guaranteed. Unavailable
operations retry on the bounded cadence.
The [Display page](display.md#display-settings-and-status) distinguishes
signal-only evidence from physical state. A schedule decision or blank screen
does not prove physical standby. The [#116 native run](../evidence/116-pi-panel-and-saver.md#weekly-schedule-and-hdmi-signal)
verified scene/audio retirement and five-second wake gating on Signal only.
Its TV displayed No Signal and did not establish scheduled physical standby.

## Security audit and host trust (#134)

The [V0 trust-boundary audit](../architecture/control-plane-and-security.md#v0-trust-boundary-audit-134)
records renderer, media, every application subprocess family, service identities
and diagnostic authority. Catalog metadata now uses the same pinned no-follow
file opener as media delivery, including mounted-file identity checking.

Keep media roots/ancestors, executable launchers and Linux mounts under trusted
host administration. An unavailable NAS must remain a `mounted_directory`; do not
change it to a local Source to hide the outage. Mount checks do not authenticate
which server/export was mounted at an authorized path.

PostcardScene sends no external analytics or telemetry by default.
Configured web pages can contact third parties and local or LAN services
through Chromium. Do not put
provider credentials in URLs, log into PostcardScene administration in the kiosk,
share/copy browser profiles, or expose CDP/journal/process inspection through a
proxy or status page. Loopback CDP is not an isolation boundary against malicious
local host processes. Keep the dedicated web UID free of runtime device groups;
the shared group grants DB and fixed panel-protocol access, not Wayland ownership.

The audit fixes the local metadata read race; no separate software blocker was
identified. Physical Pi/seat/device/HDMI/panel evidence remains #66/#116/#127 and
exact-release security/dependency closure remains #135.

## Local administrator recovery (#133)

For a forgotten administrator password on a managed installation, use authorized
host access. There is no web recovery bypass, default password or emailed reset.

1. Stop or restrict web access while recovering; for a stopped service use
   `sudo systemctl stop postcardscene-web.service`.
2. Run the packaged reset as the managed web identity with its existing trusted
   configuration (replace `admin` with the existing username):

   ```bash
   sudo -u postcardscene-web env POSTCARDSCENE_CONFIG=/etc/postcardscene/config.py /opt/postcardscene/venv/bin/python -m flask --app postcardscene.web:create_app auth reset-password --username admin
   ```

   Enter and confirm the new password at the hidden prompt, never in arguments.
   Initial administrator creation uses `auth create-admin` only during bootstrap;
   it refuses an existing administrator. If the administrator is missing but
   drafts remain, keep web stopped and investigate database recovery or use
   the [same-version restore procedure](installation.md#managed-same-version-restore-170). Do not delete drafts to retry setup.
3. A successful reset verifies the existing protected signing key before any
   password mutation. Do not replace it or run `auth init-secret` to repair a lost
   key. If verification fails, leave web stopped and investigate installation
   authority or use the [reviewed same-version recovery](installation.md#managed-same-version-restore-170).
4. Run `sudo systemctl restart postcardscene-web.service`.
5. Authenticate with the new password. All previous browser sessions are revoked.

Reset preserves unrelated settings, compositions, schedules, catalog, backup
policy, managed config and signing-key bytes. Only the administrator password hash
and session identity change. Passwords remain scrypt hash-only in durable SQLite.

Loss/corruption of `/var/lib/postcardscene-web/session.key` is **not password
recovery**. Ordinary startup never self-heals it: missing authority fails requests
closed and invalid authority prevents startup. The key must remain a web-owned,
one-link regular 0600 file in its private 0700 directory; configured `SECRET_KEY`
or fallback keys cannot replace it. Keep the matching database and key in sensitive
backups for faithful signing continuity; never print key/hash/cookie/token values
in diagnostics or put them in config, command lines or release payloads.

V0 permits no stored long-lived third-party credentials, including in trusted
config, Source/Widget JSON or URLs (userinfo, path, query or fragment). Use
credential-free web content and host-managed mounts. The first future credentialed
integration needs a separately reviewed credential-at-rest design before storing
anything; V0 provides no provider vault, keyring or master-key system.
