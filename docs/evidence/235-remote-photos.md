# Remote local photos (#235)

Software evidence for the implementation at `ed70daab1b951380129b8df7f3e2a239e5c7a9c1`
on base `712c1994959c33b8e7364a52877fbf39a061f2d7`. See the
[operator journey](../composition.md#prepare-a-photo-presentation)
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

## Unified workspace (#252)

Implementation on #253 merge `c22259ef64a088c2a0c5dc2670c917ee5a9e0a1b`.
These are local software observations for [the combined ledger](https://github.com/stef-k/PostcardScene/issues/246).
Independent review, hosted Quality and parent acceptance are separate.

### Rendered control journeys

One-off Playwright runs used Google Chrome 159.0.8154.107, loopback Flask,
SQLite and the spawned photo listener. Local fixtures supplied real photo
files. The listener used the #245 simulated CIFS topology and descriptor
IDs. The mounted catalog used matching fixture rows. No live NAS was used.

- Desktop keyboard at 1024 and 1200 CSS px and 320 px touch emulation,
  820 px tall, covered light and dark themes. Began with zero Sources.
  Opened a local folder, checked two names, went into a child and Back,
  opened a long UTF-8 path and added a Network folder. Invalid seconds
  survived navigation. Corrected them, previewed both groups and saved
  inactive. Also exercised Up, breadcrumbs, summary Open, duplicate
  selection, exact entry, rapid checks and removing the last name.
- Tab, Enter and Space exercised navigation, checks and disclosure.
  Checked the focus outline and hit target at the focused control,
  return to the originating check, empty selection, linked path error,
  preview heading, announced count markup and busy state. Fixed a Bootstrap
  focus override and a long-name flex overflow exposed at 320 px. Rechecked
  horizontal containment and focus after deleting a draft. Screen-reader
  announcements and physical touch were not measured.
- For both addition orders, resumed a ready folder and exact group with
  one missing member. Checked disabled consolidation, Keep both, two
  samples, removing the missing name, fresh choice, broader inclusion,
  removal and reselection, then keeping narrower choices. Also combined
  a recursive parent and child in both orders. Removed and recreated a
  Source at the same ID between preview and save. Save stopped and Resume
  flagged the row. Explicit removal, reselection and preview recovered.
- Submitted bounded authenticated deltas from Chrome for 768 + 768 + 512
  long names and 13 folder rules. Each limit plus one returned 422.
  Expanded the summary, advanced 31 pages and removed the last name in
  the first group. A forced SQLite write failure kept input visible and
  explicit retry persisted it after the trigger was removed.
- Switched Fit to Fill on a single folder, checked preview invalidation
  and a decoded 320 × 180 sample. Saved inactive, reopened Review and
  confirmed separately. Copied the selected presentation, closed, renamed,
  cancelled deletion and resumed. A second tab retained its conflicting
  input. Dropping the reply after a committed edit triggered readback
  and stopped writes. Reload showed the committed value. Logout elsewhere
  prompted sign-in without claiming restore. Resumed and confirmed Delete.
  Held a preview response until a concurrent rename committed. Readback
  rejected the old response, with no samples or Save. Deletion in another
  session stopped the next write. Rapid checks ending at the acknowledged
  value restored the saved timestamp without an extra mutation.
- Saved and confirmed separate exact-only and mixed presentations across
  Local and Network. Moved the second group's only pick away before Show,
  observed refusal, restored it and confirmed from a fresh review. On the
  resulting databases four planner steps alternated local red and network
  blue for exact picks. With a network folder the second network turn
  advanced to red. This checks planned media identities, not HDMI output.

### Automated and retained evidence

- `tests/test_presentations.py` now drives authenticated draft deltas and
  saved review. Rechecked ordered A deliveries through B preparation,
  failed validation, a stalled read, cancellation, rollback, inactive save,
  later-group failure and changed configuration. Checked fresh switching
  and scheduled suppression separately. The existing software endpoints
  and progression checks are described above.
- Exercised `tests/test_draft_restore.py` as root in a disposable offline
  x86-64 Linux 6.14 KVM guest. Both in-place and replacement-host tests
  passed, including repeated restore, stale cookies, CSRF, all four stale
  mutations and a prior preview submitted with fresh credentials and
  revision. The test substitutes systemd, password hash verification for
  the fixture account and the reader transport. Ordinary login was used
  in Chrome. No service privilege change was required.
- Reused #251 migration, encoded-size and transaction evidence and the
  installed UID checks from #235 and #245 above. Reran draft, grouped
  service, authority race, mounted reader, picks, catalog metadata and
  planner tests for capacity, independent progression, shuffle, refresh,
  missing and returning photos, decoys and storage continuity. No changes
  to installed permissions, runtime IPC, panel power or audio ownership.
  No new appliance or physical display qualification.

### PR #254 correction review

At `47f29a4`, Chrome at 320 CSS px showed **Draft saved** with two
photos after a SQLite trigger aborted green's update and red was checked
before the reply. Create from a consumed URL posted to that draft and
returned 400. Dropping a committed reply already stopped further writes.

Run `uv run --with playwright python -m pytest tests/test_photo_recovery.py`
with Google Chrome installed. The optional module uses loopback Flask,
authenticated browser sessions, SQLite and the existing photo reader fixture.
Without Playwright the ordinary suite skips it.

- At `2a6a69e`, after removing the trigger, explicit retry announced
  **Draft saved** only with three acknowledged picks. Preview rendered and
  inactive review listed blue, green and red in order. Discard restored
  blue alone. Lost acknowledgement and concurrent deletion stopped the
  queue with both local checks visible and no retry. Reload after the
  lost reply showed only the committed green.
- Reopening the converted draft retained the missing-draft warning.
  Create opened a new editor. Rename on another draft posted to
  `/presentations` with the previous-page cursor and showed the new name.

The 320 CSS px run passed all four cases alongside ten tests from
`test_presentations.py` and `test_photo_drafts.py`. A one-off repeat
of the four browser cases with only the viewport widened to 1024 CSS px
also passed. These checks cover the corrections only.
