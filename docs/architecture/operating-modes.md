# Three-state operating schedule · V1 #331

Approved revision for #331.
Read with the [architecture map](../architecture.md#architecture-map).
This replaces the interruption and recovery rules of #339. The shipped
V0 guides continue to describe their release.

## What the frame does

The schedule runs the frame when nobody is using it. Choose Presentation
for normal playback with configured audio, Screensaver for the silent
moving [utility display](utility-screensaver.md), or Sleep to stop content
and audio and request display off. Screensaver works overnight or all week,
even without a selected presentation. An enabled empty week means continuous
Sleep. Both choices leave local setup accessible.

One ScheduleWorker evaluates the current instant at startup and on the
existing bounded cadence (15 seconds including work). The existing operating
target coordinates the playback worker and sole panel owner. Apply these
rules in order, continuing to evaluate policy during local use.

1. Authentication, safe retirement and current display ownership always apply.
2. Local setup holds the display. Outside setup, recent deliberate local
   interaction defers only Sleep. Keep the current awake mode during that
   deferral. Presentation and Screensaver can still switch normally.
3. A live temporary override wins over the week, including when saved remotely.
4. Otherwise use the weekly rule below.

Setup is a temporary hold. Neither activity nor wake writes an override.
When a deferral ends, reconcile the latest policy once. Never replay a
missed transition. If Sleep ceased to be due, there is nothing to catch up.

## Local use and inactivity

Reuse [local setup](runtime-and-scheduling.md#local-setup-hold-239) and
its renewable monotonic inactivity clock. Expose one authenticated Settings
field, **Local inactivity timeout**, in positive whole minutes, default 15.
Validate storage and clock bounds. Apply a changed duration to the last
genuine interaction on reconciliation. Saving remotely cannot renew activity.

- Count fresh, deliberate input on the current local controls or visible,
  focused local setup, including sign-in, key presses, clicks, wheel input
  and Continue. Use the existing trusted event checks and original event
  time. Opening setup starts its inactivity period. Genuine use renews it
  indefinitely. Preserve the 30-second inactivity warning and Continue.
- Ignore passive movement, key repeat, stale or synthetic events, remote
  actions, polling, previews playing, presentation playback, provider work
  and other background traffic. Never record typed content. Revealing
  controls by pointer presence alone cannot postpone Sleep.
- With no live activity, start Sleep on the first due evaluation. Boot,
  a schedule boundary and override changes never start a fresh idle period.
  Order accepted interaction and Sleep admission under the existing playback
  mailbox. Discard old queued controls once suppression starts.
- During setup preserve authentication, editor, focus, selection and unsaved
  values across all policy changes, including a local or remote Sleep override.
  Hold presentation and utility output. Allow moving local previews only in Presentation. Retire them and their
  audio on leaving Presentation and require explicit play on return.
  Never renew authentication merely because the user is active.
- Return, confirmed local Show on frame and inactivity expiry end the hold
  and clear its activity immediately. Revoke local authority, settle writers,
  retire the browser and preview audio, then apply current policy without
  another wait. Keep ordinary Logout, revocation and session expiry rules.
  Lost visit authority, output ownership or browser supervision requires
  secure retirement. Never restore an old visit after recovery.

A temporary schedule read or evaluation failure leaves a valid visit and
its inactivity clock intact. Report degraded scheduling and retry normally.
Retain existing safe output only while its authority holds. Authorize no
new output or panel action on unknown policy. If setup ends meanwhile,
retire securely and stay blank and silent until policy is known.

## Wake and television power

From an awake frame, keep F12 and the bottom edge for controls. In scheduled
Screensaver offer Set up frame and Hide even during utility retry. Preserve
ordinary setup confirmation and trusted input checks.

During Sleep accept a fresh attached keyboard press or mouse-button click
on the active local seat. Ignore movement, held keys, repeats, synthetic
input and queued events from before Sleep. Consume the wake event once.
Hold playback silent, request Active through the panel coordinator and
wait for current output and panel readiness. Open the same covered local
setup at fresh sign-in. Never forward the wake key, expose an old browser,
authenticate automatically or start presentation audio through this hold.

On failure or lost readiness, retire the pending entry, remain silent and
report what failed. Reject late completions. A fresh action can retry
during Sleep. Ordinary scheduled wake follows current policy. Restart or
restore starts cold with no interaction, pending wake or local session.

Prefer the existing compositor path if it works with HDMI disabled and
can reject synthetic and stale input. An unscoped reveal or idle notification
alone proves neither. If necessary isolate physical detection in a restricted
reader active only during Sleep. Emit only a fresh wake signal. No schedule,
session deadline, authentication or panel decisions belong there. Never
grant general input access to the runtime, web process or Chromium.

Keep the [existing panel policy](graphics-and-panel.md#compatibility-mode-218).
With signal-off, remove HDMI after safe retirement. The TV owns any later
No Signal shutdown. For unattended Sleep at 22:00, suppression starts at
22:00 on the due pass. The owner's LG may enter standby around 22:15 on
its own 15-minute timer. Changing local inactivity never changes this timer
or adds an application delay. Keep directed CEC wake where configured.
Neither reliable direct standby nor wake from signal alone is universal.

## One weekly rule

Keep at most 64 rows. Store exactly `presentation`, `screensaver` or `sleep` per window. Monday = 0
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
Save and actual Settings timezone change. Compare the edited timezone and timeout
against their original values on Settings save. Preserve unrelated fields.
Override Set/Replace and Resume compare original revision **and** nullable
mode/expiry, including absence. Expiry cleanup uses the same identity.
A stale form changes nothing. Show current values beside the retained
draft and require reload before resubmission. Never silently refresh its
write authority. Weekly and override edits commute, each changes only
its own fields. Compute results from a fresh consistent snapshot after
commit. Refuse exhausted counters, invalid data or failed transactions
without partial writes. No lock spans a request round trip or external I/O.

## Applying the current policy

Use the existing [schedule and playback owners](runtime-and-scheduling.md#display-operating-schedule).
Start held until the first valid decision. Switching between awake modes
keeps Active panel intent. Never cycle power to change content.

| Destination after holds clear | Required behavior |
| --- | --- |
| Presentation | Wait for readiness and revalidate selection. Resume playback or ordinary protective fallback under the rules below. |
| Screensaver | Retire media, isolated web and audio. Show only the configured utility, including after wake. Retry utility from black on failure. Never start presentation as a probe. |
| Sleep | Revoke input and pending output, retire all surfaces and confirm silence before panel off. Stay suppressed even if power control fails. Keep runtime and remote administration alive. |

Preserve bounded cancellation, retirement and panel waits. Invalidate stale
work on supersession, including reversals. Settle running retirement once.
Uncertain cleanup stops the host without replacement or a new panel command.
Retain pending wake across polls and awake changes. Discard obsolete readiness
and recheck current intent at dispatch. Preserve backend delay and no-replay
rules. Reconcile partial failures even when desired mode returns to the last
applied value. Settled polls do not restart output.

After waits, use the existing nonblocking writer comparison of schedule,
override and current time for policy changes and release. Order permission
with current activity, cancellation, panel generation and output readiness.
Recheck at first publication, including deferred fallback, audible start
and final commit. A held visit can show login under Sleep only through
deliberate wake or a still-valid local entry. Never hold the writer or
owner locks across browser or hardware I/O. Late work cannot publish,
consume history or clear newer output.

Keep the utility's live settings, shared cache, offline clock/date and
movement. Scheduled Screensaver excludes transport and automatic media
recovery even over Idle. Replace protective input authority on entry.
Restore controls only on fresh acknowledged output. The existing schedule owner supplies
settled awake intent and epoch to [Connections](connections.md#work-and-cancellation).
Presentation and Screensaver admit background work. Sleep intent closes
dispatch and result acceptance before panel waits, cancels active and
waiting operations and invalidates late replies even across a quick wake.
Connections retains quota restrictions, ages eligible data through Sleep
and coalesces overdue work on wake. The schedule never starts provider
requests. Apply the same current policy at [display admission](connections.md#display-admission)
and retain independent reveal and retirement checks.

### Return to Presentation

Keep global Pause, last committed step, remaining dwell at interruption,
cursor, exact history, pending reverse search, failure counts and retry
deadline while the planner epoch survives. Freeze progression through Screensaver
and Sleep. Retry deadlines may pass. Do not charge hidden time to dwell.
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
through Screensaver, setup and failed transitions. Check elapsed monotonic time
against each key on existing policy wakes and before automatic reveal,
including partial overlap and paused recovery.
Latch expiry through policy changes as in #115.
Only confirmed completion of playback suppression for Sleep ends exposure
under the Sleep rule, even if panel standby subsequently fails. A pending
Sleep request alone cannot reset it. Retain ordinary #115 reset events.
On Screensaver exit distinguish an unexpired held match from expired content even
when the same utility is immediately needed for protection. Grant fresh
protective controls only after Presentation admission and confirmed fallback paint.
Restart starts a fresh transient epoch, without saved Pause, history,
setup, input, exposure or pending work. Reevaluate durable intent first.

## Schedule and status

Use the existing authenticated forms, CSRF, validation and draft protection
on desktop, mobile and the appliance. Keep Add, Remove, Save, temporary
override and Resume schedule distinct. Identify conflicting rows and explain
gaps, overnight ends and continuous operation before Save. Explain local
wake and any unavailable input or display capability. Saving Sleep during
setup needs no special confirmation. Explain that Return or inactivity
applies the current policy.

Show weekly mode, any masking override and expiry, next weekly change,
and actual runtime output separately. For example, “Scheduled Sleep · Local
setup open · Sleep deferred until Return or inactivity”. Distinguish a
protective saver from scheduled Screensaver. A saved preference, pending
wake or stale observation cannot establish applied state. Report unavailable
or degraded status with a useful retry or display check. Keep panel intent,
HDMI signal and confirmed physical standby distinct.

Use the configured timezone for displayed times, including expiry and
next change. Include the local date and zone or offset to disambiguate
repeated hours. Preserve an unformattable distant expiry and offer Resume
with a clear explanation instead of a raw timestamp.

## Forward update and recovery

Keep the explicit Alembic path from `0023_saver` through #340's
`0024_modes`. Add the timeout in a subsequent revision so both earlier
installs and the already migrated private dev346 database advance safely.
Never rerun or redefine an applied migration. Fresh installations start
disabled with no windows or override, zero revisions and the default timeout.

1. Validate the single settings row, timezone, raw booleans, integer ranges,
   paired override fields and up to 64 valid legacy day-local windows before
   mutation. Preserve IDs, order, minutes and enabled state. Map each old
   window to Presentation, retaining implicit Sleep gaps. Map override true
   to Presentation, false to Sleep and absent to absent. Preserve absolute
   expiry even if expired, override revision and zone. Initialize only the
   new weekly counter to zero. Never synthesize rows.
2. Keep exact SQLite mode, pairing, endpoint, row limit and integrity checks.
   Validate complete schedules including overlap on read, write, upgrade
   and restore. Verify mapped values, schema, foreign keys, indexes and
   triggers. Reject damage atomically. Preserve existing three-mode rows,
   revisions, selections, drafts, accounts, provider credentials and data.
3. Follow [managed update](installation-recovery-and-operations.md#forward-update-preparation-175).
   Verify the predecessor package, installed assets and recovery point.
   Under the mutation lock quiesce services and prevent socket activation.
   Keep predecessor assets through migration failure. Before restart retire
   obsolete units, links and configuration only where ownership and expected
   contents are verified. Reload systemd and verify no obsolete listener or
   dependency remains. Preserve unknown or modified files and stop with
   actionable diagnostics on conflict or uncertain partial cleanup.
4. Keep [both restore paths](installation-recovery-and-operations.md#backup-and-restore-boundary)
   and matching package, schema, secrets and key requirements. Preserve
   backups, absolute expiry and revisions. Revoke stale sessions and forms.
   Restore older archives with their matching package before forward update.
   Never downgrade the database or run old binaries against newer state.

## Implementation cleanup

After design review, approval and merge, bring approved main into the
existing [draft #340](https://github.com/stef-k/PostcardScene/pull/340)
through ordinary Git history. Keep its valid corrections and evidence.

| Area | Work on the implementation branch |
| --- | --- |
| Runtime | Delete `runtime/maintenance.py`, grants, separate admission, transfer, withdrawal and recovery. Simplify `schedule.py` and `operating_target.py` around current policy and the existing hold. Keep expiry, cancellation and release checks. |
| Setup and controls | Remove the absolute 900-second cap, forced scheduled exit and termination notices from `local_setup.py`, `local_visit.py`, controls and Chromium administration. Keep trusted input, inactivity warning, Continue, authentication, preview safety and secure retirement. |
| Input and installation | Remove both-Shift/double-F10 detection and the grant protocol from `maintenance_input.py`. Delete the module if compositor wake suffices. Otherwise keep only isolated wake detection. Retire obsolete service/socket, identity requirements, runtime dependencies, installer, doctor and restore checks together. Keep only prerequisites for the selected route. |
| Playback and panel | Keep three-mode playback, utility, panel readiness and handoff fixes. Remove grant coupling and countdown, transfer and recovery fields from both playback status endpoints. Preserve truthful output and failure reporting. |
| Web | Remove Sleep-specific authorization, `confirm_sleep.html` and associated scripts and styles. Keep overnight guidance, draft isolation, stale-write checks and ordinary setup and selection confirmations. |
| Tests and guidance | Delete gesture, grant, cap, forced warning, transfer and Sleep-confirmation cases. Retain independent playback, retirement, readiness and migration regressions. Replace obsolete operator, installation, UI and status instructions and update the changelog with implementation. |

## Acceptance

Use controlled clocks and existing product tests. Reuse unchanged evidence,
recording revision and limits. Exercise representative rendered journeys.

- Keep a focused unsaved edit and selection through repeated genuine input
  beyond 15 minutes, weekly Sleep and a remote Sleep override. Change policy
  while editing. Verify Continue renews, expiry applies the latest mode and
  Return acts immediately, including when Sleep has already passed.
- Exercise local controls outside setup. Show that unattended playback,
  synthetic input, repeat and network traffic never delay Sleep. Check
  silence before off without an extra timer. Verify overnight and continuous
  Screensaver, no awake power cycle, Pause, Idle and static protection.
- From continuous Sleep, verify fresh login, consumed input, failed readiness,
  safe retry and cold restart. Inject temporary schedule failure during an
  authenticated visit and verify intact editing, degraded status and recovery.
- Retain schedule, DST, override expiry and stale-edit checks. Exercise
  recovery-backed updates from binary schedules and dev346-equivalent
  installed state, including obsolete asset conflicts and both restore paths.
  Verify preserved data and credential usability with disposable fixtures.
- Require independent software acceptance before any physical qualification.
  Reuse applicable [Pi observations](https://github.com/stef-k/PostcardScene/pull/340#issuecomment-8277706128).
  Automate setup, timing, evidence collection and restoration. Limit owner
  observations to changed picture and sound, actual standby where supported,
  simple physical wake, local setup and Return. No extended editing, timing
  races or permutation drills. Signal loss alone cannot prove standby.
