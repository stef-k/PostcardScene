# Remote local photos (#235)

Software evidence for the implementation at `ed70daab1b951380129b8df7f3e2a239e5c7a9c1`
on base `712c1994959c33b8e7364a52877fbf39a061f2d7`. See the
[operator journey](../composition.md#prepare-a-local-photo-presentation)
and [delivery contract](../architecture/control-plane-and-security.md#remote-photo-setup-235).

## Progression and activation

Run `uv run pytest -q tests/test_presentations.py tests/test_photo_setup.py`.
The authenticated Flask client uses real SQLite, RuntimeHost, scheduled
suppression, catalog worker, socket, disposable decoders, playback planner,
presenter and pinned image delivery. The browser substitute fetches actual
frame assets and acknowledges readiness. Graphics, overlay and panel endpoints
are software substitutes. The schedule test shortens the wait between checks.

- Started with no selection. Browsed from an approved root, previewed A,
  saved inactive and confirmed separately. Allowed for the idle retry.
- Compared every delivered image against the ordered blue, green, red PNG
  bytes, including wrap. Required another automatic delivery after each
  stage of copy/browse, Fill preview with changed dwell, cancel, invalid
  zero dwell, failed save, shared-folder save and different-folder save.
  No Next command. Compared A's effective configuration, identities,
  playback settings and request/scan generations throughout. A SQLite
  trigger rejected the final Sequence insert and no B Source, Widget or
  Scene survived. The same-folder copy shared only the ready Source.
- After confirmation the client substitute received B's yellow PNG and
  playback reported B playing. Asset arrival precedes the published playing
  state, so the test waits for both.
- With weekly scheduling enabled and no active windows, selected A and
  prepared B. Removing B's file blocked selection and preserved A. A stale
  confirmation after a rename was rejected. Fresh confirmation selected B
  without an On command or frame delivery. Playback remained suppressed.
- Also checked anonymous access, CSRF, no-store preview, missing roots and
  runtime, empty, unsupported, unavailable and over-budget folders, an
  escaping directory link, an EXIF-rotated JPEG and replacement of a
  sampled file with a symlink.

## Rendered administration

A one-off Playwright walk used headless Google Chrome 159.0.8154.58 over
loopback HTTP with the real Flask app, catalog worker and photo listener.
At 1280 × 820, logged in, opened Presentations, browsed into a long folder
name, chose direct children and previewed Fit. At 360 × 820, logged in,
used Edit a copy, entered the path, browsed it and changed to Fill and
three seconds. Both saved inactive and confirmed selection. Checked focused
controls with Enter, horizontal containment at actions, 160 × 320 decoded
EXIF sample dimensions and computed contain/cover. This was scripted
keyboard activation, not an assistive technology or physical device test.

## Installed-equivalent identity check

Booted a disposable, offline x86-64 QEMU/KVM Linux 6.14 guest with the
unpacked local wheel and locked Python 3.12 dependencies. Wheel SHA-256
`b427e165e54c3737135d92acd881d10bd1b8a29af00b21268507e1305f144c23`.
The initial fixture had a group-writable ancestor and a private database.
The listener refused startup and the web write failed. Applied the installed
modes in the guest and reran without changing service privileges.

- Runtime UID 1001 and web UID 1002 shared primary GID 1001 with no extra
  groups. Used runtime-owned 0750 socket directory, 0660 sockets, 2770
  shared state directory, 0660 database and web-private signing directory.
- Runtime created a JPEG under a 0700 media root, started the panel listener,
  photo listener and catalog worker. The web UID received PermissionError
  listing the root. Its authenticated Flask client browsed the child folder,
  received an inline preview, saved with a null active selection and
  subsequently confirmed selection 1 after catalog preparation.
- The guest exercised Linux permissions and packaged code. It did not run
  systemd, the full installer or a physical display. No new Pi, HDMI, audio,
  mounted-storage or release-candidate qualification is claimed.

## Mounted reader extension (#245)

The private client and spawned listener ran against local files with simulated
CIFS mount information and descriptor IDs in the child. See
`tests/test_mounted_photos.py` for direct lookup outside a partial listing,
recursion, link refusal, directory and image pin mismatches, disappearing
coverage and the shared byte limit. A mixed review reached the last of 768
exact names. Local decoys could satisfy neither save nor activation during
an outage. Restoring simulated coverage allowed both. The local 2,048-name
confirmation in `tests/test_photo_setup.py` took 1.13 seconds including fixture
writes in one software run. This timing is machine-specific.

`tests/test_presentations.py` substituted a blocking FIFO open for a mounted
directory read. Scheduled software playback delivered another expected frame
while the child was blocked. The request timed out, the child retired within
six seconds of starting the request and a fresh browse succeeded.
`tests/test_catalog_metadata.py` verifies retained rows across interruption
and absent coverage, then recovery through the existing catalog owner.

An offline Linux 6.14 x86-64 KVM guest used the unpacked Python 3.12 wheel
(SHA-256 `41a3e025009b04fa16daa40be95323a8a59574b664ba9d849e2cf28944c44e02`).
Runtime UID 1001 and web UID 1002 shared primary GID 1001 without supplementary
groups. The listener refused a group-writable guest ancestor on first setup.
With trusted ancestors, a runtime-owned 0750 directory and 0660 socket, web
could not list the 0700 media root. Its private client browsed, sampled and
confirmed a local image and received unavailable for the same path declared
mounted. This exercised packaged IPC and Linux permissions only. No live NAS,
installer, systemd or physical display qualification was performed.
