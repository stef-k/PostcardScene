# Three-state operating schedule · V1 #331

**Proposed for independent review and owner approval.** Baseline
`7625cd4afc300a077822801c48355895cce92512`. Read with the
[architecture map](../architecture.md#architecture-map). After approval and
merge this governs the changes below to [#101–104, #115 and #239](runtime-and-scheduling.md#display-operating-schedule),
[#103](control-plane-and-security.md#webcontrol-application) schedule forms
and [#329](utility-screensaver.md#transition-matrix). Other contracts stand.
Implementation, #314, #209 and integrated acceptance #315 remain separate.

## Findings and choices for approval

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
  exposure conservatively across it. End setup on entry and retain #329's
  ban on direct setup from any saver. This means a frame scheduled for
  continuous Screensaver needs remote administration to leave it early.
  Warn before saving. No unauthenticated wake or playback shortcut.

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

Retain #102's observed-expiry rule. Ignore that revision in all worker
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

| From → to | Playback owner, in order | Panel owner |
| --- | --- | --- |
| P → S | Hold progression, retire setup or content and audio, show utility under fresh authority | Keep Active, verify ready |
| S → P | Revoke scheduled ownership, retire utility, reconcile selection or ordinary fallback | Keep Active, verify ready |
| P → Z | Suppress, retire setup, media, web, fallback and audio | Only then request Sleep |
| S → Z | Suppress, retire utility and confirm silence | Only then request Sleep |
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
   playback mailbox. Close input, invalidate offers, video tickets and
   pending publishes, cancel preparation and hold progression. A cancelled
   attempt never consumes history or a failure allowance. Keep one owner
   through teardown. Confirm black and silence including previews, isolated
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
  transport, hotspot activation or setup. Revoke protective input even
  when entering from an identical-looking saver. Reestablish a fresh
  utility generation. On renderer loss retire safely, retry only utility
  on existing bounded saver cadence from black. No fallback to P.
- **Z** has no surface, audio, local input or setup. Runtime scheduling,
  catalog and remote control continue. Keep Connections admission for
  both settled awake modes, independent of utility data or first paint.
  Preserve the existing epoch fence against Sleep and degraded admission,
  cache aging and coalesced overdue refresh. Never start provider work
  from scheduling or add a new cache.
- Reject disallowed actions at origin and in the mailbox before cancellation
  and at execution. Never queue for later. Reopen only on a fresh acknowledged
  controls paint in P. Authenticated remote administration remains available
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

### Setup races

Require effective and admitted P for offer, confirmation, login uncover and
handback. Keep [#239](runtime-and-scheduling.md#local-setup-hold-239)
inactivity, Return, visit revocation and writer quiescence. S and Z preempt
even pending entry, confirmation, preview, activation or Return. Close
admission and retire once. Do not wait for a P-only handback to acknowledge
teardown. Keep the operating hold throughout. On uncertain teardown fail
stopped. Never reopen a visit after reversal.

Order commits with revocation under existing visit authority. A committed
local Show exits even if its reply was lost. Reject unadmitted late writes.
On unknown outcome revoke without replay or success claim. Wait out admitted
writers within #239 bounds and use latest committed selection, including a
competing remote change. Return never clears an override. Reconcile P, S
or Z afresh, including after a local Save that itself ends the visit.
A same-mode save alone leaves setup open.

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
cannot report current success. No command, new listener or panel protocol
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
week and disabled behavior, plus a warning that S and Z end setup and
block local controls. Link to the existing utility editor. No drag grid.

### Mobile · override and repair

```text
Schedule       Jump to task
Mon 21:30 · Europe/Athens
Week Presentation
Next 22:00 Screensaver
Temporary Sleep until
Mon 22:30:00 UTC+02:00
Then Screensaver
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

### Local appliance · authenticated setup

```text
Set up frame                            [Return to frame]
Schedule · Playback on hold · Presentation
Temporary mode [Screensaver]    Minutes [60]
Saving ends setup. Local controls return in Presentation.
Use another device to change this sooner.
[Save temporary override]               [Cancel]
```

Cancel leaves the saved rule untouched. After commit allow immediate
teardown without a success screen. A remote user can Resume from Overview's
Schedule link. Keep [shared task layout](../ui-design.md#task-layout),
visible labels, keyboard focus, announced errors, touch targets, responsive
stacking and both themes. Every write requires authenticated CSRF POST.
Add/Remove are draft only. Enter must never remove a row. Enforce server
bounds before binding and reject missing, duplicate or unknown row fields.

## Installation and recovery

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
  rollback of the clock and restart. Inspect stored rows and authority.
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
- **User and installation** — Exercise the wireframes in authenticated
  rendered journeys, inspect both themes, keyboard and narrow containment,
  conflict repair, stale forms, override expiry and failed transition
  status. Verify strict socket compatibility rejection. Exercise fresh
  installation, recovery-backed upgrade, failed migration and matching
  in-place and clean-host restore. Update operator help and Unreleased
  changelog with implementation.
- **Representative Pi** — On an authorized installed Pi 5 and 1080p HDMI
  display run a short weekly P→S→Z→P cycle and override P→Z→S→P.
  Include audible video, paused return, an offline moving clock, native
  setup interruption and restart during S. Record exact package/source,
  zone, times, backend, readiness, command sequence and observed output.
  Verify no intentional power edge on awake switches. Distinguish process
  retirement from heard silence and signal evidence from seen standby,
  wake and correct first picture. Record missing observations explicitly
  for #315. Reuse unchanged #329 and backend evidence with revision and
  limitations. Preserve media and backups and restore original settings.
  No new 4K, brightness, provider or hardware support claim.
