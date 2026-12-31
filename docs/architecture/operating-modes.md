# Three-state operating schedule · V1 #331

**Proposed for independent review and owner approval.** Baseline
`7625cd4afc300a077822801c48355895cce92512`. Read with the
[architecture map](../architecture.md#architecture-map). After approval and
merge this governs the changes below to [#101–104, #115 and #239](runtime-and-scheduling.md#display-operating-schedule),
[#103](control-plane-and-security.md#webcontrol-application) schedule forms
and [#329](utility-screensaver.md#transition-matrix). Other contracts stand.
Implementation, #314, #209 and integrated acceptance #315 remain separate.

## Owner decisions and design basis

- `operating_schedule.py` already evaluates detached weekly rows in local
  minutes. Keep union for like modes. Reject different modes sharing a
  minute, including explicit Sleep. Priority or last-row-wins would let a
  valid-looking row silently do nothing. Sleep fills gaps, so a Sleep row
  documents time and guards it against conflicting additions.
- Accept one overnight row on its start day. Splitting at midnight costs
  two slots and makes the next edit ambiguous because legacy rows have no
  pairing identity. Preserve all 64 slots and existing midnight notation.
- `runtime/schedule.py` drives `ScheduleOperatingTarget`. Today a boolean
  controls panel intent, suppression, setup eligibility and Connections.
  Map both awake modes to the same panel intent. Give playback the full
  mode. Reusing Sleep suppression for Screensaver would reset static age
  in `playback_state.py` and prevent the required paint.
- Treat explicit Screensaver as a silent hold even over Idle. Count elapsed
  exposure conservatively across it. Preserve Pause and exclusions.
- Preserve established setup across awake changes. Provide local recovery
  even for seven full saver days or an enabled empty week. Sleep preempts
  ordinary visits. Only deliberate local maintenance can interrupt standby.
  This revises #239's no-wake rule and extends its input and visit contracts.

## One weekly rule

Store exactly `presentation`, `screensaver` or `sleep` per window. Monday = 0
through Sunday = 6. Start 0–1439 inclusive, end 1–1440 exclusive, integer
minutes. On input end 00:00 means 1440. Thus 00:00–00:00 is a whole day.
Reject other equal times. Earlier end means next day, wrapping Sunday to
Monday. Label the end day explicitly before Save. For validation and lookup
expand only in memory into day-local pieces split at midnight.

Intersect pieces on the same day when the later start is strictly before
the earlier end. Validate the entire set even when disabled. Same-mode
duplicates, intersections and adjacency keep their rows and cause no
restart. Different modes may touch. At the exact boundary the new row owns
the instant. No minimum runtime dwell or queued edge. A short interval
missed during downtime or delayed reconciliation is skipped.

| Saved week | No live override | Presentation override | Screensaver override | Sleep override |
| --- | --- | --- | --- | --- |
| Disabled, rows retained | Presentation | Presentation | Screensaver | Sleep |
| Enabled, matching row | Row mode | Presentation | Screensaver | Sleep |
| Enabled, gap or empty | Sleep | Presentation | Screensaver | Sleep |

Evaluate aware UTC now through the saved IANA timezone. Both occurrences
of a repeated minute use the rule, skipped minutes never match. A jump
into a window enters it immediately on evaluation. Recompute from now
after boot, clock correction or timezone change without rewriting rows,
moving UTC expiry or replaying edges. A source change with identical
effective mode updates status only unless work remains unsettled.

### Temporary authority and edits

One override, including while disabled. Set or replace for 1–10080 integer
minutes from floor(UTC Unix seconds at accepted write). Add duration in
seconds. Never extend from a previous expiry. Increment override revision
on every save, even identical values. At equality or later ignore it.
Resume clears immediately. Both clears null mode and expiry together and
retain revision. Reevaluate the latest week, including intervening edits.

Only the worker poll latches observed expiry as in #102. A release
recheck rejects expired authority without consuming it. Rollback before
the first observing poll can therefore revive the save. Once latched,
ignore that revision in all worker
checks during failed cleanup even after clock rollback. Compare-clear only
the still-present observed save. A lost comparison requires a fresh read
before acting. A committed clear cannot revive. After restart or restore
only persisted state and current UTC apply, so an uncleared save can
become live again behind its expiry. Label any request-time discrepancy
with runtime separately. Page reads never consume expiry.

Use short serialized SQLite writes. Read and validate raw state under
the writer before mutation. Carry the original weekly revision and zone
through Add/Remove and Save. Rotate the weekly revision on every complete
Save and actual Settings timezone change. Compare the edited timezone
against its original value on Settings save. Preserve unrelated fields.
Override Set/Replace and Resume compare original revision **and** nullable
mode/expiry, including absence. Expiry cleanup uses the same identity.
A stale form changes nothing. Show current values beside the retained
draft and require reload before resubmission. Never silently refresh its
write authority. Weekly and override edits commute, each changes only
its own fields. Compute results from a fresh consistent snapshot after
commit. Refuse exhausted counters, invalid data or failed transactions
without partial writes. No lock spans a request round trip or external I/O.

## Operating transitions

P = Presentation, S = explicit Screensaver, Z = Sleep. P includes ordinary
protective saver, Pause and deliberate Idle. The effective mode comes
only from the table above. A protective saver never changes it.
Apply the [setup matrix](#local-setup-and-maintenance) over these defaults
before issuing work. A held visit replaces the destination paint.

| From → to | Playback owner, in order | Panel owner |
| --- | --- | --- |
| P → S | Hold progression, retire content and audio, show utility under fresh authority | Keep Active, verify ready |
| S → P | Revoke scheduled ownership, retire utility, reconcile selection or ordinary fallback | Keep Active, verify ready |
| P → Z | Suppress, retire setup, media, web, fallback and audio | Only then request Sleep |
| S → Z | Suppress, retire utility or setup and confirm silence | Only then request Sleep |
| Z → P | Remain suppressed until ready, then revalidate current selection | Request Active and await readiness |
| Z → S | Remain suppressed until ready, then show utility directly, never start media | Request Active and await readiness |

### Ordering and interruption

1. Keep RuntimeHost's paired-owner startup held with no default wake.
   Without both owners show automation unavailable. One ScheduleWorker
   evaluates immediately and within the existing 15-second monotonic
   polling budget, including work. Publish desired mode and reason before
   waiting. On unreadable state retain last evidence as degraded, authorize
   no new release or panel change and retry. Existing settled output may
   continue under its safety limits. Retire to black if its authority or
   safety expires. Never guess a default mode.
2. On changed intent invalidate the prior transition generation immediately,
   including a reversal to the last applied mode. Serialize with the
   playback mailbox. Close playback input, invalidate offers, video tickets and
   pending publishes, cancel preparation and hold progression. A cancelled
   attempt never consumes history or a failure allowance. Keep one owner
   through teardown. Outside retained setup confirm black and silence including previews, isolated
   web and pending video before handing off. A late success can only retire
   its own resources. Never clear a newer surface or commit stale history.
3. Keep the target's four-second queue and retirement bounds and eight-second
   panel wait within remaining pass time. Cancel unstarted work, retry
   unavailable work at bounded cadence. Settle running retirement even on
   reversal. Missing retirement acknowledgement or uncertain cleanup is
   fatal. Stop the host, no replacement or new panel command. Preserve
   bounded shutdown and supervised restart.
4. Recheck current intent after waits and before panel submission.
   Use the same nonwaiting schedule comparison as for release below,
   without requiring prior panel readiness. Order the in-memory intent
   submission with that check. Reject stale queued backend actions at
   dispatch against the current panel generation. Submit
   only the required binary intent through [the existing panel owner](graphics-and-panel.md#live-panel-ownership-113).
   Retain a pending wake across polls and P/S changes. Never manufacture
   a Sleep edge to retry wake. Supersede opposite intent, discard late
   readiness and reconcile possible physical effects via current observations.
   Keep backend-specific no-replay, delay and signal-only rules. Failed
   Sleep stays silent and suppressed. Failed wake stays held. A lost output
   invalidates publication and triggers safe retirement and bounded recovery.
5. For transition release use #239's fresh snapshot and nonwaiting writer
   fence after blocking work. Compare the expected schedule including
   overrides and reevaluate UTC with the worker's expiry memory. Require
   current mode generation, settled matching panel intent via
   `release_if_ready`, uninterrupted output generation and live peer.
   Order the in-memory permission with cancellation under existing owner
   locks. Never wait for playback while holding a schedule or panel lock.
   No browser or hardware I/O under locks or the writer. On contention,
   mismatch or lost readiness stay held and reconcile afresh.
6. Carry that permission through the first actual publication, including
   deferred fallback. Recheck before navigation, reveal, audible play and
   final commit. Revoke on supersession, cancel and retire already issued
   work. Subsequent ordinary operations remain bound to the admitted mode
   generation. A database save is consumed on reconciliation, never a
   synchronous hardware command. Retry partial work even if desired equals
   last applied. Same-mode settled polls must not restart output.
   If a readiness or renderer failure occurs after admission, the existing
   monitor and playback owner retry only the admitted mode. Withdraw
   settled status on lost panel authority and reconcile even without an
   edge. Preserve panel supervision while content is unavailable.

### Playback and controls

- **P** retains normal transport, including scoped Activity, Play/Pause
  and Previous/Next on a protective saver under [#115](runtime-and-scheduling.md#exit-recovery-and-scheduled-sleep).
  Ordinary F12 setup requires eligible awake playback, Pause or Idle.
- **S** runs the [configured utility](utility-screensaver.md) even with
  no Sequence, disabled selection or an empty component list. Use the same
  trusted moving document, shared receipts, expiry, authorization checks,
  live configuration updates and Clock then Date fallback when nothing
  survives. Do not wait for network. No media probes, auto-reveal,
  transport or hotspot activation. Allow only the setup offer below.
  Revoke protective input even when entering from an identical-looking saver. Reestablish a fresh
  utility generation. On renderer loss retire safely, retry only utility
  outside setup on existing bounded saver cadence from black. No fallback to P.
- **Z** suppresses ordinary input, surfaces and audio. Only the local
  maintenance path below can interrupt standby for setup. Runtime scheduling,
  catalog and remote control continue. Keep Connections admission for
  both settled awake modes, independent of utility data or first paint.
  Preserve the existing epoch fence against Sleep and degraded admission,
  cache aging and coalesced overdue refresh. Never start provider work
  from scheduling or add a new cache.
- Reject disallowed actions at origin and in the mailbox before cancellation
  and at execution. Never queue for later. Reopen transport only on a fresh
  acknowledged controls paint in P. Authenticated remote administration remains available
  in every mode. **Show on frame** retains its confirmation and selection
  transaction. Explain deferred display in S, Z or setup. Selecting Idle,
  editing a Sequence or saving saver settings never overrides operating intent.

### Return to Presentation

Keep global Pause, last committed step, remaining dwell at interruption,
cursor, exact history, pending reverse search, failure counts and retry
deadline while the planner epoch survives. Freeze progression through S
and Z. Retry deadlines may pass. Do not charge hidden time to dwell.
Reopen video from the beginning with remaining timed budget, current
audio policy and Pause applied before play. No seek restoration promise.

Reread selection and revalidate at release. Idle or disabled selection
retires to black. On epoch change discard obsolete planner state and
use ordinary new selection startup with Pause retained. Otherwise resume
the held step if eligible, advance a completed dwell once when running,
and honor outstanding navigation. Running failure uses normal bounded
search and protective fallback. Paused recovery never auto-advances to
escape an unavailable or expired held step. Keep protective saver until
safe recovery or fresh permitted input. A scheduled exit is no Activity.

Keep [static ages and exclusions](rich-scenes.md#static-exposure-and-recovery)
through S, setup and failed transitions. Check elapsed monotonic time
against each key on existing policy wakes and before automatic reveal,
including partial overlap
and paused recovery. Latch expiry through policy changes as in #115.
Only confirmed completion of playback suppression for Z ends exposure
under the Sleep rule, even if panel standby subsequently fails. A pending
Sleep request alone cannot reset it. Retain ordinary #115 reset events.
On S exit distinguish an unexpired held match from expired content even
when the same utility is immediately needed for protection. Grant fresh
protective controls only after P admission and confirmed fallback paint.
Restart starts a fresh transient epoch, without saved Pause, history,
setup, input, exposure or pending work. Reevaluate durable intent first.

## Local setup and maintenance

Keep [the exclusive hold](runtime-and-scheduling.md#local-setup-hold-239),
[trusted controls](graphics-and-panel.md#local-administration-context-239)
and [isolated visit](control-plane-and-security.md#local-visit-authority-239).
Require healthy paired owners, configured origin, roots and local services.
Each entry gets fresh proof, covered login and ordinary administrator
authentication, throttling and CSRF. Physical access grants no account,
selection or schedule authority. Keep independent native Return, including
during login, errors and fullscreen preview. Retain the monotonic 15-minute
inactivity deadline from admission, renewable only by #239 interaction,
with its 30-second warning. No transition or status refresh renews it.
Admission starts the inactivity clock before launch. The visit becomes
live when the login cover is released.

| State and event | Required outcome |
| --- | --- |
| Admitted P or S, ready | P keeps existing eligibility. In S, F12 or bottom edge reveals only Set up frame and Hide, even on black during utility retry. No Activity or transport. |
| Fresh confirmation | Require the acknowledged mapping and a separate fresh press or click. Fence mode, panel and peer again at execution. Take hold, invalidate pending paint, retire all output including utility and audio, then launch covered setup. |
| Mode changes before login uncover | Cancel stale entry once, including queued confirmation. Reconcile from hold without exposing intervening content. |
| Live visit, P ↔ S by any cause | Retain visit, login state, browser, focus, selection range, unsaved values, validation and draft revisions. Rebind the hold to current intent. Defer media and utility until exit. Keep Return live across remapping. |
| Ordinary visit or entry → Z | Preempt immediately on reconciliation, even mid-warning, preview or Return. Revoke and retire once before panel Sleep. No resurrection on reversal. |
| Suppressed Z, fresh local request | Reserve setup exclusively before requesting Active. Keep presentation, saver, transport and Connections suppressed. Only maintenance login and setup may appear. |
| Maintenance → P or S | Consume the exception. Retain a live visit as ordinary setup, keep Active and recheck readiness. Cancel entry still under cover. A subsequent Z preempts. |
| Return, expiry or other exit | Revoke once and reconcile the latest effective mode under hold. Z requires silence then Sleep, S only utility, P ordinary guarded recovery. |

In S or maintenance stop local moving previews and their audio, including
buffered or pending starts. Block new play and unmute at delivery and in
the supervised browser. Require acknowledged silence before settling,
retire setup on lost control and fail stopped on uncertain retirement.
Keep editor state and static previews. Returning to P needs fresh explicit
preview play. Remote previews are independent.

### Requesting setup with HDMI off

Use the installed Pi's Linux seat0 while the host remains running.
[Native evidence](../evidence/116-pi-panel-and-saver.md) establishes live
services during signal-off. [Input tests](../display-hardware.md#qualification-status)
used simulated events. Use an attached USB keyboard without depending on
a mapped surface, HDMI input events, GPIO or firmware wake. This new
software path requires physical qualification below. Never assume a TV
wakes from signal alone.

- The host grants anyone at a local seat0 USB keyboard permission to
  request **login only** by holding both Shift keys and tapping F10
  twice within three seconds of pressing the second Shift, then releasing
  both Shifts within two seconds. Start from all three up, press both
  Shifts within two seconds of each other and require two
  complete down/up cycles on one keyboard. Ignore repeat and reset on
  wrong sequence, timeout, event loss, disconnect or seat change. Ordinary
  keys, pointer, TV remote, virtual devices and delayed labwc emitters
  cannot request wake. A USB device emulating a physical keyboard has
  the same login-only authority. F12 remains reveal-only. Never type credentials blind.
- During confirmed playback suppression with current Z panel intent
  (even if physical state is unknown), RuntimeHost opens one private
  systemd socket-activated input helper session. Use a protected socket
  restricted to the runtime UID, verify the caller UID and bind to a
  fresh per-arm nonce and live graphics session. The fixed helper alone
  gets read access to Linux input devices under an isolated identity.
  Accept only kernel USB-backed keyboard event nodes on the active
  appliance seat, including hotplug. Open read-only without grabbing,
  filter to the three keys with evdev masks and use monotonic event
  times. Fail closed on ambiguous device identity. Never capture text, log keys, export events or grant web,
  Chrome or runtime input-group access.
- Arm after discarding backlog and checking key-up state. Require fresh
  edges after arming. Discard input older than two seconds on read,
  measure the sequence at source and require all keys up after reset. Return at most one fixed request with nonce and final
  release time over that connection. Close on disconnect, cancellation
  or consumption. Bound reads and shutdown, no panel or database access.
  Invalidate on service, seat, policy snapshot or Z generation change.
  Reject stale or future timestamps, duplicates and mismatches at receipt
  and worker admission. Signal the single worker immediately, expire
  unaccepted requests two monotonic seconds after release. Never queue
  for a later Sleep. Re-arm from scratch after cancellation or reboot.

### Maintenance authority and failure

1. Under the ordinary schedule comparison verify unchanged Z, including
   override identity, current suppression and exclusive reservation.
   Admit one in-memory exception for **15 monotonic minutes total** from
   worker acceptance, including wake and login. No renewal by activity,
   repeated requests or edits. The earlier inactivity deadline also wins.
   The exception changes only panel intent and setup eligibility. It
   neither edits nor pauses any override, including explicit Sleep.
2. Use ScheduleOperatingTarget and the same panel owner with Active
   under this generation. Keep the existing per-pass limits, wake delay,
   compatibility handoff and no-replay rules. Allow up to 90 monotonic
   seconds across passes for readiness and covered login launch. Require
   current Active readiness, live peer, fresh uninterrupted ready output
   and the fenced schedule and reservation before uncover. Show login
   directly with Return. Before uncover, withdrawal of readiness
   cancels launch within the same overall timeout. Never start a
   presentation or utility behind it.
3. Until login uncover, cancel on changed policy snapshot. Uncover
   establishes the live visit. After uncover,
   ordinary Z continuity, including expiry into Z or Resume into Z,
   leaves the deadline unchanged. A newly set Sleep override, even
   another identical save, preempts maintenance. Weekly edits still
   yielding Z apply on exit. Expiry or edits into awake modes follow
   the matrix. Never restore an old snapshot on exit.
4. Cancel on Return, deadline, shutdown, lost authority, unreadable
   schedule, definitive wake or launch failure, or readiness loss after
   uncover. Fence every callback and panel dispatch by the live grant.
   Stop pending work, retire safely, reread and reconcile. While unknown
   stay black and silent without new panel commands. Late wake effects
   require current owner reconciliation, never late login. No automatic
   re-entry. Report unavailable input, timeout or failed wake separately
   in authenticated status and sanitized diagnostics. Check keyboard,
   installation and TV input or power before a fresh attempt.

### Protecting work and ordering exit

Use the worker's current snapshot and clock to find effective Sleep within
the next two minutes at each pass and ordinary visit entry. Consider real minute
boundaries, zone transitions and exact UTC override expiry, ignoring
masked edges. Refresh after edits and clock changes. Send the deadline to
the trusted warning surface. For predictable exits show at least 60 seconds
of notice (allow for polling), immediately if joining inside that period.
During maintenance warn for the cap instead of the already active Z.
When converting to ordinary setup replace that warning immediately.
Show both inactivity and forced deadlines when applicable. Continue affects only inactivity. Withdraw or
correct obsolete warnings. On unknown timing show that risk explicitly.

Across Scene and presentation editors, Schedule, Sources and all other
local pages, keep a persistent notice that immediate Sleep can lose
unsaved work. Announce the timed warning accessibly without moving focus
or repeating every tick, including over preview. Warn before a local
Save, Replace, timezone change or Resume that can force immediate exit.
Remote changes, a clock jump or late discovery may leave no warning time.
Preempt without waiting for acknowledgement, HTTP completion or autosave.

Never submit, flush, reset or discard a form in response to an awake
switch or warning. Keep ordinary dirty-navigation prompts and existing
draft autosave. Warn on voluntary Return about pending edits without
blocking emergency exit. Forced retirement loses browser-only fields,
credentials and possibly unacknowledged edits. Reopen committed guided
and rich drafts at their stored revisions after login. Check saved state
after interruption. Never persist secrets or add browser recovery storage.

Bind Return to the visit and acknowledged native control mapping,
independently of playback generation. Serialize Return and transitions
in the playback mailbox. Once exit starts,
coalesce further exits, revoke visit input and writes and finish retirement
even on reversal. A boundary first retains the visit only on an awake
switch, then honors its fresh Return. Return first never fixes a destination.
Order writes with #239 revocation, wait for admitted writers under its
one-second fence and reject late writes. Committed local Show exits even
on lost reply. Unknown outcome revokes without replay or success claim.
After quiescence reread selection and schedule including competing remote
writes. Recheck at first publication as above. Sleep wins before release,
a later change supersedes any issued work. Never wait for P to finish exit.
Return never clears an override. Uncertain cleanup stops the host.

## Status and journeys

At page load show saved baseline (disabled, gap or matching window), live
override and expiry, resulting target and next **baseline mode change**.
Use the pure rule without override. Find the first different mode strictly
after now across the next 15 elapsed days, including timezone jumps and
folds. Scan real UTC minute boundaries for modern minute-aligned zones,
including offset discontinuities as candidates. Skip touching like modes.
Show “No change while disabled” or “No change in next 15 days” when applicable.
Include local date, time, numeric offset and zone, seconds for expiry.
The wireframes abbreviate dates and offsets for space.
During override label masked changes and show baseline at expiry too.
Refresh from saved state on reload or successful write. Never arm a timer
to drive the appliance from the page.

In authenticated Schedule and Overview distinguish that calculation from
the worker's last observed target, reason and last applied mode. Applied
means matching ready panel policy and acknowledged playback mode admission
(or confirmed suppression for Z). It does not certify paint, audible sound
or physical power. Report actual output separately as playing, paused,
Idle, protective saver, scheduled saver, setup, loading, held or unavailable.
During an awake visit show “Setup · Screensaver deferred” or “Setup ·
Presentation held”. During maintenance show “Target Sleep · Maintenance”
with waking, login or setup and remaining time. Do not report settled
Sleep or applied Presentation. Include these phases in playback/3.
Indicate retained Pause separately on S. Preserve selection versus observed
instance and layer detail. Show transition or degraded even on reversal to
last applied. Keep panel observations and physical unknowns in Display.

Extend [#240](control-plane-and-security.md#playback-observations-240)
in place to strict `playback/3` on both ends, bounded to 256 bytes.
Retain existing layer encoding, peer, timeout and freshness rules. Include
separate worker and output observation times, nullable modes, phase,
Pause and fixed reason codes. Match playback and operating generation
before reporting settled, downgrade torn samples to waiting. Do not
freshen old output with a schedule tick. For Z use current suppression
and worker evidence. Unknown version, missing, stale or invalid evidence
cannot report current success. No status command, extra status listener or panel protocol
change. Report configuration contention, expiry cleanup, retirement,
panel readiness and renderer failure distinctly with sanitized logs.
Direct users to reload, check Display/HDMI, check playback or seek service
recovery for fatal cleanup. Never invite repeated wake commands.

### Desktop · Schedule

```text
Schedule     Status    Weekly hours    Override      Overview
Mon 21:00 · Europe/Athens UTC+02:00      [Settings]
Week Presentation · No override · Target Presentation
Applied Presentation · Playing “Coast”   Next Mon 22:00 Screensaver

[x] Enable weekly schedule                 Gaps sleep
Day      Start    End      Mode
[Mon]    [07:00]  [22:00]  [Presentation]    [Remove]
[Mon]    [22:00]  [05:00]  [Screensaver]     [Remove]
                  Ends Tuesday
[Tue]    [05:00]  [07:00]  [Sleep]           [Remove]
[Add window]   3 of 64     [Save schedule]  Discard draft

Temporary override     Mode [Screensaver]   Minutes [60]
[Save temporary override]                   Edit screensaver
```

Add Tuesday daytime to repeat the pattern. Saving the three rows alone
leaves Tuesday after 07:00 asleep. Show a summary of gaps, empty enabled
week and disabled behavior. Explain that S keeps setup available and
Sleep ends ordinary setup. Show the local wake instructions below
before enabling Sleep, including gaps and overrides. Flag missing
keyboard or helper readiness as a local recovery risk. Link to the existing utility editor. No drag grid.

### Mobile · override and repair

```text
Schedule       Jump to task
Mon 21:30 · Europe/Athens
Week Presentation
22:00 Screensaver · Skipped during override
Temporary Sleep until
Mon 22:30:00 UTC+02:00
22:30 Screensaver
Target Sleep · Applied Sleep
Playback suppressed · TV unknown
[Resume schedule now]
Mode     [Presentation]
Minutes  [30]
[Replace override]

Window 4 · Tuesday
Mode     [Presentation]
Start    [04:30]
End      [07:00]
Conflicts with windows 2, 3
[Review window 2]  [Remove]
```

Resume here returns to Presentation before 22:00. Replace starts a fresh
duration. To repair the draft start at 07:00 and end later. Identify both
rows and exact conflicting day/range for each overlap. Focus linked error
summary, preserve entries and offer discard/reload. Show saved authority
separately. Keep override and weekly forms independent. Warn before
discarding a dirty draft to set or clear an override.

### Local appliance · trusted controls and setup

```text
Screensaver                         [Set up frame] [Hide]
Sign in to make changes. Playback stays off.

Set up frame                            [Return to frame]
Screensaver deferred · Video preview paused
Sleep can end setup immediately. Save unfinished work.
Scene · Caption [A quiet morning|]           Saving draft…
Sleep at 22:00 · 1 minute left. Check your changes are saved.
Unsaved changes will be lost. Continue cannot delay Sleep.

Schedule · Temporary mode [Screensaver]      Minutes [60]
Setup stays open. Screensaver starts on exit if still scheduled.
[Save temporary override]                       [Cancel]

Sleep ends setup. To open login while asleep, hold both Shift
keys, tap F10 twice quickly, then release both Shift keys.
Wait for login before typing. Check TV power and input if dark.
[Confirm Sleep]                                 [Cancel]

Maintenance · 12:40 remaining             [Return to frame]
Sleep resumes on exit unless the schedule or override changes.
[Sign in]
```

These are separate states. Show the forced-exit warning across editors
without adding a Save action where the editor uses draft autosave.
Cancel leaves saved policy untouched. Revalidate on explicit confirmation,
including the current override. If an immediate local Sleep consequence
first appears at submission, require renewed informed confirmation before
mutation. A confirmed Sleep can retire setup before a success screen.
Print the gesture and timing in installed help for use with a dark TV.

Keep [shared task layout](../ui-design.md#task-layout),
visible labels, keyboard focus, announced errors, touch targets, responsive
stacking and both themes. Every write requires authenticated CSRF POST.
Add/Remove are draft only. Enter must never remove a row. Enforce server
bounds before binding and reject missing, duplicate or unknown row fields.

## Installation and recovery

Package the fixed helper and private AF_UNIX socket unit with managed
install, update, doctor and removal. Restrict the socket to postcardscene
0600 under a root-controlled directory. Use one connection at a time,
an isolated non-login helper with read-only input access, no network,
application state or writable installation access. Stop it and close
device handles before setup login or leaving Z. Fail closed on missing
filters, permissions, session identity or helper health. Keep schedule
evaluation and ordinary setup operational. Check host prerequisites
on fresh install, upgrade and both restore paths. Report unavailable
recovery explicitly. Check static installation separately from live input
availability. Report keyboard presence through the armed helper only,
otherwise mark it unchecked. Never silently change policy to compensate.

No database or backup fields for gestures, grants, visits, warnings or
pending wake. Reconstruct the listener session only after current Z
suppression on boot, including migrated empty weeks and Sleep overrides.
Preserve existing durable panel handoff rules independently of the grant.
Keep committed drafts under normal migration and restore revision rules.
A restored login needs a new gesture in Z and fresh authentication.

Add one forward Alembic revision after `0023_saver` at this baseline.
Advance packaged schema identity, models, fresh defaults and checks
together. Never migrate on startup. Fresh installs remain disabled with
no rows, no override and zero revisions.

1. Before mutation validate the single settings row, timezone, raw integer
   booleans, paired nullable fields, nonnegative signed SQLite expiry and
   revision, old window limits and strictly day-local intervals. Do not
   coerce damaged booleans or reinterpret corrupt earlier ends as overnight.
2. In one transaction retain IDs, ordering, minutes and every old row as
   Presentation. Keep enabled, timezone, override revision and UTC expiry
   unchanged, even if expired. Replace override boolean with nullable
   mode (1 → Presentation, 0 → Sleep, null → null). Initialize the new
   weekly counter to zero. Never synthesize Sleep or Screensaver rows.
   Preserve unrelated columns, checks, selection FK and deletion behavior,
   indexes, triggers, saver, catalog, accounts and provider state.
3. Enforce exact mode strings, null pairing, integer bounds, unequal
   stored endpoints and the 64-row insert trigger in SQLite. Check full
   shape, timezone and intersections on every complete write and detached
   read, including disabled schedules. Bound reads to 65 rows. Verify
   foreign keys, integrity, exact schema and mapped state before success.
   A valid but unformattable distant expiry retains authority. Show its
   UTC Unix seconds and keep Resume available.
4. Reject malformed state in migration, target checks and restore candidate
   validation before activation. Report a safe configuration error, block
   schedule writes, retain evidence and direct to verified recovery.
   Transaction failure rolls back. Never truncate, partially replace,
   force awake or silently discard an override.

Follow [managed update](installation-recovery-and-operations.md#forward-update-preparation-175)
with verified old recovery point, mutation lock, quiescence, explicit
upgrade and check. Fail stopped on uncertain or intermediate schema.
Keep old assets on migration failure. No automatic downgrade, old binary
on new schema or file-only rollback. Operator recovery uses matching
package and verified pre-update archive, with loss of subsequent edits
made explicit. [Backup and restore](installation-recovery-and-operations.md#backup-and-restore-boundary)
keep schedules in the consistent whole database. Both restore paths
preserve saved revisions and absolute expiry, revoke old sessions and
forms, and start cold. Restore older archives with their matching package
first, then upgrade. Never reset remaining minutes from backup time.

## Implementation acceptance

Require independent design PASS, owner approval and contract merge before
implementation. Extend existing product tests where they catch these risks.

- **Policy and persistence** — Compare pre/post upgrade decisions for a
  disabled week, empty week, 64 overlapping rows, both override values
  and expired saves. Exercise Sunday wrap, mixed conflict across midnight,
  adjacency, full day and malformed input. In Europe/Athens on 29 March
  2026 skip 03:00–04:00 and on 25 October apply 03:15–03:30 twice.
  Verify next-change offsets, timezone edits and large clock jumps.
  Race two editors, same-second replacement versus clear, cleanup contention,
  rollback before and after the observing poll, and restart. Inspect
  stored rows and authority.
- **Runtime** — Drive all six edges with real coordinator seams and
  controlled owner replies. Assert order, silence, panel command counts
  and actual publication. Reverse P→S→P mid-retirement, Z→P→S during
  wake and Z→S→Z before paint. Deliver stale input, ready, EOF and
  provider results. Delay or fail retirement, panel and renderer separately.
  Verify no false success, stale release, retry storm or shutdown hang.
  Include startup read failure, lost readiness and cold restart into S.
- **Playback** — Cross static expiry while paused in S, replace selection,
  return to Idle and recover unavailable media. Observe at least one
  ordinary recovery opportunity in S with eligible media. Verify movement,
  offline fallback, live edits and cache reuse without media takeover.
  Race setup entry, local activation either side of commit, Return and
  deferred handback with S and Z. Check final selection and no preview leak.
- **Local recovery** — Start in continuous S with failed utility paint.
  Confirm fresh setup, reject stale confirmation and observe silence,
  login isolation and timeout back to S. In continuous Z test held and
  repeated keys, ordinary remote input, delayed emitter, stale helper
  reply across reboot and one valid gesture. Verify hold before Active,
  no content, failed readiness, late success after 90 seconds, teardown
  on lost readiness, Return and absolute expiry despite interaction.
  Inspect unchanged override and expiry. Replace Sleep during the visit,
  expire into Z and into P, and compare actual panel calls and status.
- **Editing** — Carry dirty Scene text, presentation order, overnight
  rows and Source fields through P→S→P including a remote edit and
  override expiry. Inspect focus, values, draft revisions and requests,
  stopped preview audio and deferred paint. Check warning announcement
  and removal across masked Sleep, exact expiry and clock change. Force
  immediate remote Sleep, reopen acknowledged drafts and verify no
  surprise POST or credential persistence. Race Return on both sides
  of S and Z with a blocked writer and deferred first paint.
- **User and installation** — Exercise the wireframes in authenticated
  rendered journeys, inspect both themes, keyboard and narrow containment,
  conflict repair, stale forms, override expiry and failed transition
  status. Verify strict socket compatibility rejection. Exercise fresh
  installation, missing helper or keyboard, recovery-backed upgrade from
  continuous Sleep, failed migration and matching
  in-place and clean-host restore. Update operator help and Unreleased
  changelog with implementation.
- **Representative Pi** — On an authorized installed Pi 5 and 1080p HDMI
  display run a short weekly P→S→Z→P cycle and override P→Z→S→P.
  Include audible video, paused return, an offline moving clock, native
  setup interruption and restart during S. Without another device,
  recover from all-week S and from an empty enabled week after reboot
  with HDMI off. Use a real attached keyboard and the qualified
  [signal + CEC route](../display-hardware.md#example-with-an-lg-32le5300).
  Verify ordinary activity leaves Sleep intact, failed readiness never
  exposes content, then log in, change policy and Return. Observe a
  dirty native editor across an awake edge, warning and forced exit.
  Check timeout back to continuous Sleep and stale input after reboot.
  Block local recovery acceptance without this physical evidence.
  Record exact package/source,
  zone, times, backend, readiness, command sequence and observed output.
  Verify no intentional power edge on awake switches. Distinguish process
  retirement from heard silence and signal evidence from seen standby,
  wake and correct first picture. Record missing observations explicitly
  for #315. Reuse unchanged #329 and backend evidence with revision and
  limitations. Preserve media and backups and restore original settings.
  No new 4K, brightness, provider or hardware support claim.
