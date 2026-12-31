# Three-state operating schedule · V1 #331

**Proposed for independent review and owner approval.** Baseline
`7625cd4afc300a077822801c48355895cce92512`. Read with the
[architecture map](../architecture.md#architecture-map). After approval and
merge this governs the changes below to [#101–104, #115 and #239](runtime-and-scheduling.md#display-operating-schedule),
[#103](control-plane-and-security.md#remote-photo-setup-235) schedule forms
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
4. Recheck current intent after waits and before panel submission. Submit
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
