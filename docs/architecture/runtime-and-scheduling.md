# Runtime and scheduling

Runtime lifecycle, display-step planning, playback execution and operating schedules.

Read the [architecture entry point and map](../architecture.md) first. Together,
the overview and linked subsystem documents form the architecture authority.

Catalog refresh is in [Composition and catalog](composition-and-catalog.md#manual-catalog-refresh-requests-52); rendering and panel targets are in [Rendering](rendering.md) and [Graphics and panel](graphics-and-panel.md).

For V1.3 see [provider work and cancellation](connections.md#runtime-ownership).

## RuntimeHost lifecycle and cancellation

Issue #17 provides the packaged `postcardscene-runtime` executable and ordinary
Python `RuntimeHost`, independent of Flask and display hardware. #52 injects a
shared Database/PathPolicy and starts one catalog request thread; the executable
checks the explicitly migrated database before starting. A bare host remains
available for lifecycle tests. It starts no renderers or schedules. `host.status` returns a frozen
`RuntimeStatus` with lifecycle state and fixed safe summary; control callers can
inspect it and call `request_shutdown()`. General RuntimeHost status IPC remains open.

Lifecycle states are `starting`, `running`, `degraded`, `stopping`, `stopped`, and
`error`. A host runs once: normal execution advances from starting through running,
stopping and stopped. Host-thread `mark_degraded()` represents optional impairment
while remaining alive; fatal failures set error, request cancellation and propagate.
The executable returns nonzero on fatal failure without publishing raw exceptions.
Physical panel sleep/off remains separate: runtime stays running or degraded.

One host-owned `threading.Event` is the process cancellation boundary.
SIGTERM and SIGINT only latch a shutdown request. The handler takes no lock,
sets no Event, logs nothing and performs no cleanup. The normal host path
checks the latch at startup boundaries and on idle waits sliced to at most
50 ms or an equivalent bounded wake. Ordinary callers and component failures
use the same shutdown admission path. Admission sets shared cancellation and
permanently closes runtime admission under the existing mailbox. It competes
with one-shot guarded reveal authorization, not the socket write, and does
not wait for renderer or transport work. Shutdown admission and later
renderer retirement are separate. See the [trusted publication contract](rendering.md#trusted-scenecanvas-publication).

Source reconciliation, scheduling, provider refresh and renderer supervision
remain outside Flask requests. They observe the shared event without clearing
it and bound their work and cleanup. #52 uses one dedicated catalog thread
with a bounded join. No job framework or third service is added.
#122 packages `postcardscene-runtime.service` with non-root `Type=exec`,
five-second failure restart, five starts per minute, and a 30-second cgroup stop
bound. Weak After/Wants graphics ordering preserves independent runtime lifetime.
The CLI emits fixed stdlib lifecycle events to journald without exception text or
tracebacks. See [installed service operations](../reference/runtime.md#installed-runtime-service-122)
for exact values and installed path ownership. #26 installs/enables/provisions it.

#113 optionally constructs one `PanelCoordinator` and one panel-only local
listener from validated trusted runtime configuration. The socket is reserved
before panel startup. A [verified stale socket](control-plane-and-security.md#local-panel-control-113)
can be reclaimed after a crash. Live or uncertain ownership blocks startup.
They share the host stop
Event and Database; one `WaylandSession` uses #62's existing directory. Backend
unavailability remains panel degradation without stopping catalog work. Fatal
panel cleanup or worker failure propagates to nonzero process exit. Shutdown
stops accepting and joins panel control first, then joins output monitoring,
the panel owner and catalog work, each with a five-second bound. Every cleanup is attempted even if an earlier
one fails; the primary error is preserved. Shutdown itself requests no panel
transition. Disabled development hosts construct neither backends nor listener;
`host.panel_status` reports configured false/unavailable. See the
[panel protocol](../reference/display.md#live-panel-runtime-and-local-control-113).

#124 adds exactly one `runtime.output.OutputMonitor` whenever trusted runtime
configuration is supplied, including the packaged CLI with panel power disabled.
A bare `RuntimeHost()` performs no graphics work. Startup order is catalog,
exclusive panel listener, panel coordinator, then output monitor. An occupied
panel endpoint prevents output-monitor startup too. The monitor shares the #62
session, connector selector and process stop Event; there is no display-enable
switch, renderer startup or replacement owner inside the process.

The monitor consumes #63's immediate pass and interruptible one-second cadence.
Ordinary no-display/session/tool/connector degradation is recoverable data and
leaves catalog/panel work running. Unexpected worker failure or output-tool
cleanup uncertainty requests shared stop and propagates nonzero exit. Normal
shutdown issues no panel transition and starts no new reconciliation.

`host.display_status` exposes the latest frozen #63 snapshot, initially `None`.
`host.output_monitor_status` separately reports running/suspended/stopped/error;
suspension uses fixed reason `intentional_signal_sleep` and retains the last
truthful display snapshot. Both properties are in-process only, for later #26
use, without general IPC or web API. Suspension does not prove physical standby.
See the [shared mutation ordering](graphics-and-panel.md#shared-display-mutation-124).
#104 joins the schedule to both playback and panel power as described below.
#115 owns static protection and #116 retains physical schedule/panel
and screensaver qualification on the #66 Raspberry Pi/HDMI baseline.

## Scene/sequence runtime behavior

### Active playback configuration (#87)

Migration `0009_playback_settings` follows `0008_catalog_requests`, preserves
existing configuration/catalog rows, and adds two singleton settings:
`active_sequence_id = NULL` and `default_scene_dwell_seconds = 30`.
Apply it explicitly with database users stopped; startup never migrates.

The nullable active Sequence FK is the sole selection authority. `None` means
intentional safe idle, with no guessing from names, IDs, enabled state or order.
An existing disabled Sequence may be selected and remains temporarily ineligible
until re-enabled. The application refuses selected Sequence removal even
during Pause, Sleep or unavailable playback. Switching or choosing Idle is
explicit. The FK retains SET NULL for database integrity. Removing an inactive
Sequence leaves selection and ongoing playback unchanged.

Ordinary Python callers use `settings.get_playback_settings`,
`set_active_sequence` and `set_default_scene_dwell`. Setters validate before
mutation in short write transactions; invalid input raises `ValueError`, while
schema/storage failures retain their separate database exceptions. Default dwell
is an integer 1–86400, never bool. No per-Widget dwell is introduced.

Progression duration precedence is membership `duration_override_seconds`, then
Scene `duration_seconds`, then application default dwell for image/portrait-pair
and web content. Untimed video uses natural EOF; explicitly timed video advances
at EOF or the dwell deadline, whichever occurs first. This normal progression
policy is distinct from #115 maximum static duration. #87 freezes
configuration semantics only; later #8 children execute timers and completion.

`playback_configuration.resolve_active_sequence(database, membership_id=...)`
returns frozen settings, Sequence and ordered membership records, optionally
including that membership's Scene and canonical Widget ID. One short read
transaction covers the entire result and closes before return. Eligibility
separates intentional idle, missing/disabled/damaged Sequence, missing/disabled
Scene, unsupported layout, and malformed occurrence/placement configuration.
A stale or foreign membership never selects another occurrence. Storage errors
propagate separately. Content-specific Widget/Source resolution stays with
#56/#71/#82; these snapshots neither select media nor authorize rendering.

V0 executes only `single` Scenes through #65's one-active-surface contract.
#93 uses the common trusted Chromium SceneCanvas for image and video layers and
the separate #83 owner for untrusted web content. It does not activate a native
video window. Unplayable media returns a bounded failure to #89, which retains
skip and safe-idle ownership. #93 connects managed playback configuration
using #66's provisioned browser/session authority before #76 tests the installed
path. It does not wait on release-epic closure to become usable on that path.
Start #58/#93 only after #66's installed Ubuntu/Pi 1080p prerequisite is recorded.
Neither integration nor #76's 1080p qualification waits for native 4K HDMI or a
second OS installation.
A `portrait_image_pair` Widget in the `main` region satisfies side-by-side
portraits. Persisted `split_vertical` and `split_horizontal` remain valid,
round-trip configuration for V1 rich composition, but return unsupported-layout
eligibility in V0; they are never silently converted to single content.

Settings/configuration are reread at display-step boundaries, without DB
notifications or IPC. Restart creates a new transient epoch: ordered playback
later starts at the first currently eligible membership and shuffle creates a
fresh in-memory epoch. No cursor, history, random seed or current media identity
is persisted. #91 exposes active selection and dwell in authenticated Settings.

### Bounded display-step planner (#88)

`display_planner.DisplayPlanner(database, rng=...)` supplies serialized `next()`
(including automatic forward progression) and `previous()` planning calls.
`PlanResult` distinguishes ready, temporarily ineligible, history boundary,
configuration change and planning failure without exposing raw exception values.
Each new forward call attempts one configured occurrence; #89 owns retries and backoff.
In ordinary playback a successful new plan enters history when returned. The
execution owner decides when to request progression and how to handle a subsequent
display failure. The [#115 static-content guard](#expiry-aware-planning-and-history)
is the exception to committing a plan or replay cursor before presentation.

Frozen `DisplayStep` records Sequence/membership/Scene/Widget identities, content
kind and exact canonical `(source_id, relative_path)` media identities only.
They carry neither file authority nor web targets. Execution must revalidate
current configuration/media before opening bytes or resolving a web target.
The planner calls no renderer and is not wired into RuntimeHost.

Ordered membership cycles preserve configured occurrences, including repeated
Scenes. Shuffle cycles visit every occurrence once and avoid repeating a cycle's
last occurrence immediately at the next cycle's start. Configuration is unchanged.
One transient media stream per Widget advances across all referencing occurrences.
`media_stream.select_candidate` uses canonical relative-path keysets and one wrap
for ordinary ordered progression. Ordered portrait lookahead stops at the end of
the current pass so a final portrait cannot consume the first image of the next
pass. SQLite's existing Source/path uniqueness index supports
these queries. For #236, apply the image context’s exact path set before
ordering, wrap, shuffle count, exclusions and ranking. The same selection
applies to portrait lookahead, pending identities and replay.
For [grouped photo presentations](composition-and-catalog.md#grouped-photo-presentations-244),
ordered playback visits groups in first-addition order, advancing each
Widget once per cycle. A missing group yields an ineligible occurrence.
The next attempt advances normally. Confirmation batches add no turns.

Media shuffle uses an injected random fraction generated outside transactions,
then count plus ranked canonical selection in a short transaction. SQLite may
scan eligible index entries for counts/ranks; Python receives a single candidate
and at most 32 excluded paths, never a complete library. Up to 32 consumed
identities per Widget exclude recent repeats. Exhaustion relaxes oldest eligible
exclusions first, retaining the latest where alternatives exist. Small libraries
avoid reuse until exhausted; larger libraries do not promise a full permutation.

Portrait grouping uses #56's first/lookahead consumed-count contract. A rejected
lookahead remains a revalidated identity owned by the Widget stream; only consumed
candidates advance its cursor/recent window. A shuffled singleton is not retained
as its own lookahead.

History holds at most 32 steps, without URLs. Previous skips invalid entries
backward and stops at the oldest usable boundary. Next/automatic progression
replays valid forward history before planning new content. Replay rereads current
composition and media eligibility, requires exact historical pair members and
pair compatibility, and validates the current web target without retaining it.
Replay does not consume or rewind media streams. Source/Widget/Scene eligibility
changes may invalidate entries without resetting the epoch.

An observed active Sequence change, idle/disabled selection, membership identity
or order replacement, or mode change clears streams, cycles and history. A
change detected during planning rejects the stale plan separately from an
ineligible occurrence. Restart constructs empty transient state. No database
transaction spans RNG/history computation or future rendering.

### Playback execution worker (#89)

`runtime.playback.PlaybackWorker(database, presenter, stop_event)` owns one stdlib
thread and a maximum of 32 pending commands. `start()` is called once;
`submit(name, value=None)` returns a Future containing a fixed `Outcome`, including
busy/rejected/unavailable results. There is no executor pool or request-thread
rendering. The worker serializes planner calls, presentation, video snapshots,
transport and cleanup. Its injectable presenter remains available for tests.
The [C1 presenter seam](#image-and-web-presenter-93-c1) binds actual image and
web adapters without changing the installed RuntimeHost.

`PlaybackState` consumes #88 Next/Previous directly. Planner `revalidate(step)`
reuses current composition/media validation without advancing order/history; it
supports re-presenting a held identity. Configuration is reread for each new or
replayed presentation. The presenter must re-resolve exact content authority at
execution, return that configuration snapshot for dwell, honor `start_paused`
before video becomes audible, and implement bounded cancellable operations.
`clear` must retire all content/audio to safe black and `stop` must finish
retirement. Cleanup uncertainty raises typed `cleanup_failed`.

Dwell uses injectable monotonic time with membership duration before Scene duration,
then default image/pair/web dwell or natural video EOF. Timed video ends at the
first of EOF and dwell expiry. Video state is inspected every 0.5 seconds, with
each poll capped by remaining unpaused dwell. Expiry advances normally without
recording a failed presentation. Image/web progression waits for its deadline
or a command. The existing output monitor wakes playback for a coalesced,
non-reaping local browser-leader check without browser or page I/O. A lost
static owner retires before bounded fallback, even while paused. Global Pause
freezes the remaining budget and automatic progression, pauses actual video, and leaves image
or web content displayed (web scripts continue). Previous/Next use planner history
while retaining Pause; new video receives `start_paused=True`. Pause is transient
and does not exempt visible content from the #115 static precaution.

Navigation/state commands cancel the private in-flight operation token. An
interrupted read-only video poll keeps the current browser, endpoint, video
position and remaining dwell, so Pause can act on that presentation. Cancellation
is not a failed-content attempt. Eight consecutive ordinary failed attempts retire
to degraded black/idle for five seconds before continuing the planner. A successful
presentation resets the budget. Ordinary Previous planning or presentation failure
retries backward through exact history in the same planner epoch. Pause/Resume and
output suppression preserve that search, any exact target held for re-presentation,
and the retry deadline. Success ends the search. Explicit Next supersedes it and
searches forward. Genuine history exhaustion after retiring the prior content holds
black for five seconds before ordinary forward recovery. A live epoch owns its
retry deadline even after reverse intent ends. A new epoch discards held steps,
reverse intent, failed attempts and the old deadline. A replacement starts with
fresh planning, without charging the rejected presentation as a failed attempt.
Idle and disabled selections enter their own five-second reevaluation wait.
Ineligible occurrences within a live epoch still consume the attempt budget.
There is no configuration notification service.

`set_output_suppressed(bool)` retires the active owner and its content/audio,
holds progression and retains the logical current identity and user Pause.
Controls hide and disable input from the suppressed snapshot. The playback
mailbox rejects transport while suppressed even when a command races that
snapshot. Release revalidates/re-presents the logical identity or enters normal
bounded fallback. Video position restoration is not promised. This seam makes
no physical-power claim.

Frozen thread-safe `status` contains fixed state/reason, composition IDs, remaining
dwell at the last update and optional bounded video progress/audio capabilities.
Media paths and web targets never enter it. No playback state is persisted.
For [Overview](control-plane-and-security.md#playback-observations-240), only a
ready presentation supplies its immutable Sequence instance. Date that evidence
with the local monotonic clock on content acceptance, including video polls and
static browser checks. A socket read or an unchanged dwell report cannot renew it.
Omit identity during loading, setup, idle, suppression and screensaver use.
During suppression use the schedule sample.
Only a ready Sleep decision with matching desired and applied state confirms
Sleep. Startup and unsettled wake remain unconfirmed. Thirty seconds allows
two normal schedule intervals before expiry. This makes no physical display claim.

The controls owner gets that snapshot, the opaque video generation and the
private input scope together. Once the playback worker establishes that a
presentation has retired during ordinary progression, replacement, fallback,
setup or suppression, it withdraws that presentation's observed Sequence
instance and media-specific capabilities before further blocking work. The
published snapshot and video ticket must agree. A retired video has no valid
ticket, even if the snapshot reports EOF. A held step, a retained decoded
frame or logical Pause alone cannot establish live playback.

On final shutdown, the stop request closes input admission immediately.
The `stopping` snapshot may temporarily retain the previous identity,
media-specific capabilities and ticket, but it cannot authorize commands
or confirm playback. The final `stopped` snapshot clears all three.

Capability-dependent commands carry the same generation through mailbox admission
and execution. Replacing the video invalidates the ticket even when replaying
the same catalog identity. Ordinary transport stays independent of media
generations, subject to the [#115 local admission boundary](#local-action-admission)
across saver, suppression and stop transitions. [Local setup](#local-setup-hold-239)
retains its own admission rules.

Unexpected thread failure or uncertain cleanup sets a fixed `failure` and the shared
host stop event; no replacement content starts after authority loss. The owner must
call `join()` when that event wakes: join cancels/wakes the operation or dwell wait,
waits at most five seconds and raises on failed cleanup or an unresponsive worker.
The daemon flag permits fatal process exit, not clean abandonment. The packaged
runtime exits nonzero on this failure for systemd cleanup; Flask remains independent.

### Image and web presenter (#93 C1)

`PlaybackWorker.for_surfaces(database, path_policy, surfaces, stop_event)` binds
one `ScenePresenter` to the existing worker. It accepts a shared #65 owner for
the #58 trusted Canvas and #83 isolated web contexts, with no native video
probe required. It does not configure or launch managed playback.

Before handing detached inputs to either renderer, the presenter reads the
active Sequence occurrence, executable Scene, Widget and Source authority in
one short read transaction. Images resolve the exact one or two #88 relative
catalog identities in order using current fit and eligibility. A missing or
incompatible member invalidates the pair. Web replay reads the current URL and
does not add it to history. Private relative catalog keys are not included in
step representations, public status or logs.

Cross-class replacement stops the old browser before taking new presentation
authority. The presenter passes that authoritative read to the planner before
checking eligibility or resolving targets. This makes an observed epoch change
visible even if the selection reverts during retirement. The worker reconciles
the new epoch before acting on cancellation or accounting for ordinary failure.
Dwell uses the same snapshot without reading configuration again after renderer
I/O. Same-class replacement can reuse a browser after verified black
blanking. Only the existing adapter readiness criteria count as success. Clear
retires the document even when a command was cancelled; failed blanking is
safe only after verified retirement. Ordinary failure or cancellation returns
to #89 fallback. Uncertain retirement latches the presenter, blocks replacement
and triggers the worker's fatal shutdown path. A fixed primary failure reason
survives secondary cleanup failure in `failure_primary_reason` and the `join()`
error, while `failure` and public status still report `cleanup_failed`. Backend
exception text is not published.

### Pinned video presenter (#93 C2)

The same presenter resolves exactly one planned #71 video identity and captures
current #72 Source authority in the short read transaction. After the
transaction it pins and delivers the file through the
[trusted Canvas video layer](rendering.md#composable-video-contract). It uses
the same surface owner as images, not the historical native probe. Video
replacement and clear retire the browser and the descriptor reader, including
if a mounted read is stuck. #89 rejects queued seek/audio commands after their
presentation retires, even if the same item replays. The trusted Canvas reports
no audio capability until the host can enforce the intended output.

### Managed playback delivery (#93 C3)

C3a owns the [managed native lifecycle](graphics-and-panel.md#managed-native-lifecycle-93-c3a).
Scene replacement depends on bounded, confirmed retirement. Whole-unit
retirement and temporary storage are owned by the runtime systemd unit,
independently of the current selection, profiles and availability of Wayland.
Uncertain scene retirement is fatal and does not authorize another browser.

C3b joins one playback worker and one controls owner under RuntimeHost. The
fixed Chrome launcher, separate private trust roots and system GTK Python use
the same #66 Wayland authority as the output monitor. Missing configuration
leaves catalog-only media operation. Partial or invalid supplied authority
fails startup closed. C3c owns clean-install and forward-update provisioning
without changing durable operator config. The packaged runtime rejects playback
launch groups while C3 or C4 checkpoints are incomplete.

Shutdown closes the controls command gate through shared cancellation. Playback
keeps its existing bounded join, and other joins still run if one fails.
RuntimeHost reports the original fixed reason for uncertain controls retirement,
even if a later component join also fails. With both playback and panel owners,
the [live operating target](#live-operating-target-104) wires schedule suppression
and joins the schedule worker before playback. Standalone playback has no
schedule worker.

## Local setup hold (#239)

`LocalSetup` runs on the playback thread. The runtime shares only the
operator's public serving settings needed to resolve the origin. A local
offer requires the panel, current policy, playback, ready graphics session,
trusted controls, configured roots and running photo listener.
Its single pending confirmation retains both the offer and the input scope
until execution under the mailbox. Retiring the controls helper revokes its
offer and any unclaimed confirmation. The hold blocks ordinary commands and
ticks independently of schedule suppression. Local use defers Sleep under
[#331](operating-modes.md#local-use-and-inactivity). Startup checks abandoned profiles and the SQLite writer
before starting any presentation or panel work. Retirement immediately
revokes admission and checks again for a busy writer for up to one second
after browser and listener shutdown. Uncertain cleanup stops the host.
The schedule worker supplies a fresh decision for entry and handback.
Keep the hold through the first resumed publication. After blocking work,
probe the pinned Wayland peer and require an uninterrupted ready output
generation. A failed peer probe invalidates the last output sample.
Under a nonwaiting SQLite writer reservation, compare the schedule and
override snapshot, reevaluate the current instant and order authorization
with queued Sleep and settled panel intent. Retry on uncertainty or change.
The same reservation orders release of the login cover for the live visit.
Browser I/O stays outside the reservation. After confirmed retirement a
replacement playback peer needs a new ready sample, independent of setup
input availability. Recheck before web navigation,
prepared Canvas or utility clock reveal, video play and the final in-memory
handback. Apply the same checks to fallback and deferred attempts.

RuntimeHost admits one [trusted confirmation](graphics-and-panel.md#local-administration-context-239)
from awake Idle or ordinary playback, including Pause. For scheduled saver
and local wake follow [#331](operating-modes.md#wake-and-television-power).
Require Active panel readiness and healthy ownership before showing login. Acquire an independent hold before releasing any presentation surface.
Invalidate playback input and pending publishes. Confirm retirement of media,
web, utility surfaces and audio before showing administration. During setup
keep scheduling, catalog work and remote administration live. Neither schedule
release nor selection changes can publish through the hold.

Runtime measures inactivity (default 15 minutes) on a monotonic clock from admission
or last deliberate local interaction. Show an accessible warning with 30 seconds
remaining. Fresh local keyboard or pointer interaction, including Continue,
resets it before expiry. Observe activity without recording typed content.
Ignore background traffic, playback, polling, synthetic activity, stale input
and remote actions. Use the shared local timeout. Check expiry even during
startup, failed login or stalls. The isolated browser world reports only
a fixed activity signal for fresh trusted key presses, pointer presses and
wheel input. Check focus after the first pointer press transfers it into the
visible frame, retaining the original event time. Auto-repeat and scripted
events do not count. The local visit owns the deadline across login changes.
Trusted Continue also renews it.

Only a confirmed guided **Show on frame** commit for this visit triggers
automatic exit on selection, even if the browser misses the HTTP response.
Known rejection or rollback with healthy authority leaves setup open with
an error. If service loss makes the outcome unknown, retire for loss of
visit authority without claiming success or replaying the operation. Test
service loss immediately before and after SQLite commit with a competing
remote selection in both cases.

Use one bounded, idempotent retirement path for that exit, Return, inactivity
expiry, visit or ownership loss, launch or browser failure and shutdown.
Close visit admission, revoke [local authority](control-plane-and-security.md#local-visit-authority-239),
cancel local delivery and retire all admin targets, processes and preview
audio. Fence late callbacks by visit. Web failure cannot strand Return.
Apply current policy on exit. Sleep requires silence before panel off. If retirement is uncertain, fail stopped
through restart under existing recovery with no replacement or new panel command.

Prove visit writers quiescent before rereading the latest durable selection
for playback. Never infer which operation committed from that selection.
Recheck schedule, overrides, output and panel readiness before releasing
presentation. Serialize release with suppression,
including Sleep arriving during reconciliation. Stay blank on unknown readiness.
Revalidate eligible held content under the current selection epoch. Preserve
Pause, remaining dwell, planner cursor/history and static constraints. Setup
alone never advances history, renews static age or clears exclusions. Apply
ordinary replacement, unavailable, saver and completed Sleep rules below.
Scheduled wake and restart never resume an old administration session.

## Scheduling and time semantics

Scheduling has two related but distinct responsibilities.

### Display operating schedule

See [#331](operating-modes.md) for the approved V1 replacement of binary intent and its effects on setup, recovery and local controls.

#101 implements the durable configuration and pure current-instant evaluator in
`postcardscene.operating_schedule`. Migration `0010_operating_schedule` preserves
existing settings/domain/catalog data and defaults to schedule disabled, no
windows and no override. These fields and windows are durable appliance state.

V0 stores at most 64 weekly **active windows**, OR-composed, with Monday = 0
through Sunday = 6. Each row is a same-day half-open interval: start minute
0–1439, end minute 1–1440, start strictly before end. Full day is 0–1440;
overnight activity requires two explicit adjacent-day rows. Overlap is allowed.
Disabled means normally active; enabled with no matching windows means sleep.
Python validation and SQLite constraints enforce ranges; a SQLite insert trigger
also enforces the complete-set limit. Replacement validates all inputs before
changing enabled/windows together in one short write transaction.

`OperatingSchedule` and `WeeklyWindow` are frozen detached records.
`get_operating_schedule` (or caller-owned `read_operating_schedule`) reads one
bounded snapshot, including the existing `ApplicationSettings.timezone` IANA key.
Malformed persisted state raises `DatabaseError`, never an invented active/sleep
fallback. The evaluator accepts an aware UTC instant and returns active intent,
a fixed reason (`schedule_disabled`, `schedule`, `override`) and expired-override
cleanup eligibility. It reads no clock or database and performs no side effects.

Evaluation converts the supplied absolute instant to the application timezone.
Spring-forward skipped wall minutes never occur; repeated fall-back minutes obey
the same window in both occurrences. Seconds do not change minute membership.
Fresh snapshots consume timezone changes without rewriting windows. Clock jumps
and downtime converge directly to the current rule, with no future transition
jobs, missed-event replay or persisted runtime history.

One optional temporary bool override wins over either schedule baseline until
its absolute UTC Unix-second expiry. Its two settings fields are both null or
both populated. `set_temporary_override` accepts integer 1–10080 minutes (seven
days maximum) and an optional aware UTC instant; expiry uses whole Unix seconds.
Every successful save atomically increments the durable override revision, even
when both values are unchanged. `clear_temporary_override` resumes the schedule
immediately; neither manual nor expiry clear resets the revision. Expiry cleanup
compare-clears only the still-present save at the observed revision. A concurrent
replacement survives, and a cleared save cannot return after a backward clock
jump. Each mutation owns a short database-only transaction.

#102 adds independently constructible `runtime.schedule.ScheduleWorker`: one
stdlib thread sharing RuntimeHost cancellation, immediate evaluation and a fixed
15-second monotonic polling budget including operation time. Every pass reads a
fresh detached snapshot and the current aware UTC clock; missed transitions are
never queued or replayed. Waits are interruptible and shutdown joins within five
seconds. Injected synchronous targets must bound their work and honor cancellation;
an uncooperative call causes a fixed fatal shutdown timeout rather than a clean
shutdown claim. The daemon thread preserves process exit in that case.

The sole target takes active intent, a shutdown predicate and a function giving
the remaining seconds in the same pass, returning
`applied`, `unavailable`, or `cleanup_failed`. Settled unchanged state is not
reapplied. Read/evaluation and ordinary target failures retain the last successful
state in status and retry at the bounded cadence. A partly applied target must
reconcile even if the decision reverses to the last successful value.
Expired overrides use the current baseline. The running worker remembers only the
expired revision until compare-clear succeeds or the save changes, so a backward
clock correction cannot revive it during retries. A new process has no such
marker. If cleanup never committed, it evaluates the saved override against the
current clock and can use it again if the clock has moved behind its expiry. Schedule
reads use the existing bounded 200 ms connection budget to allow the last WAL
connection to close during Return. Expiry cleanup and authority checks under
the writer remain nonblocking from connection setup onward.
A contended compare-clear degrades and retries without reversing the decision.
Target cleanup uncertainty is fatal, sets the shared stop event, and prevents
further transitions. Frozen lock-protected status contains lifecycle,
desired and applied modes, deferral, wake availability and fixed reasons. No runtime schedule status is persisted.

#103 exposes authenticated server-rendered schedule configuration using these
persistence helpers and request-time pure evaluation. Draft Add/Remove never
writes; complete Save replaces enablement/windows atomically. Overrides use
separate POST/CSRF actions. No request starts runtime work or sends commands.

### Live operating target (#104)

The [live schedule join in PR #206](https://github.com/stef-k/PostcardScene/pull/206)
was independently accepted. #115 Unit A removes its dormant protection-power
infrastructure; the schedule target coordinates panel intent including local wake.

With both owners configured, RuntimeHost starts exactly one schedule worker
after playback, controls and panel ownership exist. Playback starts held and
panel power defers default operating reconciliation until the first current
decision. An unreadable startup schedule cannot briefly launch media or trigger
a default wake. A host without both owners retains its standalone development
capabilities and starts no schedule worker.

The schedule target is the sole runtime caller of #89's boolean suppression
command. It records a changed state only after authoritative completion and
does not resubmit an acknowledged state. Queued work has not acquired renderer
authority and can be cancelled. The target reserves a bounded retirement
acknowledgment window within the remaining schedule pass before queueing work.
Missing or failed retirement acknowledgment is fatal; shared shutdown leaves
cleanup to the playback owner's bounded join.

Sleep establishes suppression and retires playback/audio before submitting
panel operating sleep. Panel failure keeps playback suppressed. Wake submits
panel operating active first and waits for current readiness including #112's
handshake. Panel waits use only the remaining pass budget. A pending generation
survives across polls for long handshakes and a newer intent supersedes it.
Wake releases playback only when the existing intent identity still belongs to
the current panel generation and Active is ready at the suppression-state change.
The playback worker makes that change under the panel intent lock, ordered
against invalidation. The lock does not span rendering, backend I/O or waits.
If readiness is lost before execution, playback stays suppressed and scheduling
retries. Wake clears schedule suppression and retains Pause and logical step. See
[panel power ownership](graphics-and-panel.md#live-panel-ownership-113).

The worker consumes saves, timezone changes, clock corrections and override
expiry within the existing 15-second reevaluation cadence. Owner convergence
can take longer when a wake delay or recoverable failure is involved. In-process
`host.schedule_status` uses only #102's fixed vocabulary. Shutdown closes both
command seams via the shared stop event, joins scheduling first, then retires
playback and the remaining owners without releasing suppression or requesting
power. Cleanup uncertainty is fatal.

### Content scheduling

Later content rules may control which sequence/scenes are appropriate at a given time. Rich conditional scenes are primarily V2 work.

Scheduling logic belongs to the long-running application runtime, not Flask request handlers.

## Static-content protection and utility screensaver (#115)

Playback owns static exposure and all presentation transitions under
[issue #115](https://github.com/stef-k/PostcardScene/issues/115). The saver is an alternative presentation, not output suppression
or a Sequence step. It does not own power and does not require the optional
panel runtime. Preserve normal duration precedence, history, logical Pause and
held playback identity. Explicit No Sequence / Idle (including a deliberately
disabled selection) stays black. A selected playback configuration that cannot
present eligible content uses the saver at the existing bounded idle/retry
point. Confirmed renderer unavailability still falls back to safe black.

### Static age and bounded progression

For V1.2 apply [set comparison and recovery](rich-scenes.md#static-exposure-and-recovery)
to the single-key rules below, including individual ages for both members
of legacy portrait pairs. Pair order still governs playback and history.

Start one worker-private monotonic age at authoritative static readiness.
Compare content equality, not membership, Widget or renderer generation.
Images use the ordered Source-relative media identities of the successful
frame and web uses the validated configured request URL from the presentation
authority snapshot. Paused video uses the pinned catalog identity, with a
confirmed changed paused seek starting a fresh age. No raw target becomes public.
There is no image hashing, DOM observation or claim of visual equivalence
across distinct configured targets.

Same-content repeats, reloads, overlay activity, Pause and temporary
unavailability do not stop or reset age. Black retry intervals and time on the
unavailable-content saver count toward the same interval. Evaluate expiry
(`age >= maximum`) before any automatic re-presentation, including normal dwell
rollover and unavailable-content recovery. A trusted same-key repeat must pass
the [trusted publication gate](rendering.md#trusted-scenecanvas-publication)
before the original deadline. Starting preparation earlier does not authorize
a later reveal. Foreground web uses the separate preflight below.
At a shared dwell and static deadline, use one expiry-aware forward transition.

Different ready static content starts a fresh interval. Confirmed video resume,
observed No Sequence/disabled selection, and completed scheduled suppression end
the old exposure. Restart starts a fresh transient epoch. A successful deliberate
reveal from the saver may also start a fresh interval for the same key.
Running video keeps existing supervision. There is no new video watchdog.

On expiry, running playback tries a different eligible presentation in normal
forward order. If its bounded attempt fails, show or keep the saver. At paused
expiry, go directly to the saver without advancing. Keep the last ready logical
step through failed probes while its planner epoch is valid. Once expiry is
observed, keep the excluded key through temporary losses, safe black, failed
probes and a threshold increase, until a different presentation is ready,
a deliberate reveal succeeds or the exposure ends as above.

Use the current playback mailbox, monotonic wait and retry deadline. The
worker bounds policy rereads to 15 seconds while static content or the saver
is in use, also reading at presentation/retry boundaries. Lowering the maximum
to or below current age takes effect at the next successful read. A transient
read failure retains the last valid policy. Without one, do not invent
threshold/timezone values. Use existing retry/degraded handling until a valid
read. This cadence is independent of panel configuration, not another scheduler.

### Expiry-aware planning and history

Use the existing planner and its one history of at most 32 entries. Inspect
without committing for saver-recovery/navigation probes, attempts with a
latched exclusion, every trusted same-key candidate that retains the original
static interval, and foreground web candidates subject to preflight. Revalidate
exact presentation authority before showing a candidate. For trusted single
images, ordered portrait pairs and paused video frames, apply guarded
publication regardless of time remaining, including early Previous/Next,
normal dwell rollover, history replay and restoration while the exposure
remains active. A fresh authority read that finds a trusted same-key match
must honor the same gate.

For foreground web, apply the [same-URL preflight](rendering.md#isolated-web-preflight)
while the original static exposure remains active. This
includes ordinary Next and normal dwell rollover even early in healthy
playback, forward history replay, Previous, and running or paused recovery.
Do not classify an attempt by estimated time remaining. Privately resolve
and compare the fresh validated configured request URL during inspection
and recheck equality at the final presentation authority read, including
after verified cross-owner retirement. Keep these web candidates uncommitted
through that check, even if initially different.
Never store the URL in history or use occurrence, Scene or Widget identity as
a proxy for equality. Except for the [#127 held recovery](#running-recovery-after-unavailability),
reject a same-URL candidate at preflight, before target
navigation or publication, including one that becomes a match at the final
read. Keep the still-authoritative presentation or confirmed saver if safe;
after retirement, use the existing saver/verified-black fallback. A skip
does not reset static age. Different URLs, authorized deliberate reveals
after confirmed saver entry, and presentations after completed scheduled
suppression or another defined end to the old exposure are not rejected by
this preflight.

A genuinely different URL uses the existing foreground kiosk navigation and
may paint partial HTML while load and readiness are pending. Provisional
visibility is not authoritative readiness. Only successful readiness from the
still-current presentation in the current epoch starts the new URL's static
age, replaces the last-ready held identity and commits its new step or replay.
If load fails or times out, retire the failed page through the existing owner
and apply bounded retry/traversal and fallback. Never keep an incomplete or
failed page as the authoritative presentation. Uncertain retirement is fatal.

Next, whether automatic or explicit, checks forward history before new
planning. Previous scans backward through existing history only. Skip
preflight rejections, expired matches, invalid entries and recoverable
failures in the requested direction. Replays neither append nor consume media
streams. New forward planning still visits occurrences and consumes attempted
stream positions under the ordinary ordered/shuffled and portrait grouping
rules. After a preflight skip, continue the same bounded operation in the
requested direction without restarting at the skipped candidate.

Only an authorized, ready presentation in the current epoch commits the
guarded attempt: append a ready new step or move the cursor to a ready replay.
A trusted same-key repeat also requires confirmation of gated publication and
retains the original age. A pending result cannot commit after cancellation,
expiry, an observed epoch change or another presentation becoming authoritative.
Admitted Sleep immediately invalidates unclaimed local input. A claimed local
action retains its once-only allowance. If Sleep cancels an active operation,
the same authorization ordering applies. Cancelled queued Sleep reopens only
with fresh input scope. Verify retirement and silence before panel Sleep.
Current Active readiness still gates the actual release on wake.
A held-step restore uses revalidation, not a new plan or a replay. It leaves
the committed history and cursor unchanged and does not draw from media streams.
An excluded, ineligible, failed or cancelled probe does not add or evict an
entry, commit a replay cursor or replace the last ready held step. Charge
inspected skips and ordinary failures to the existing attempt budget, with
the existing backoff. Cancellation is not a content failure. Automatic
forward recovery continues past candidates already inspected in the same
bounded search, including forward history across backoff. Any inspection
position belongs to the existing planner and epoch, not another history.
An explicit Previous/Next ends with that action and leaves no deferred
direction or probe for a later retry. An epoch change discards stale
inspection and held state. Ordinary planning and replay outside these rules
keep their existing semantics.

In the healthy ordered `A1 → A2 → B` Sequence, A1 is authoritative at
60/1800 seconds. A2 resolves to the same URL. Next spends one inspection on A2
without target navigation, provisional paint, reloading A1, resetting its age
or changing committed history. The same bounded Next starts foreground
navigation to different-URL B. B can paint HTML before its load milestone but
remains provisional while readiness is pending. On authoritative success,
append B once, start its static age and make B the last-ready held step.
On timeout or failure, commit nothing for B and continue within the existing
bound after verified retirement. If nothing succeeds, preserve A1 where it is
still authoritative and safe, or use confirmed saver or verified black if
its surface retired. Until authoritative replacement, retain A1's held
identity and original age. No explicit direction or probe is deferred.

### Exit, recovery and scheduled sleep

While the saver is visible, the existing controls and its transient overlay
remain available, without video-only transport. Activity from a fresh,
deliberate hotspot click or touch on the acknowledged saver input paint
revalidates/reveals the held step without changing Pause or advancing a planner
cursor. Chrome reveal is not Activity for playback.
Previous/Next make one bounded navigation in that direction, preserving
Pause and honoring any expired key. Toggle Pause changes the flag once and
tries to reveal the held step in the resulting state. If no eligible result
is ready, keep or restore the saver and do not queue the command for later.
Only a successful deliberate Activity or Toggle Pause reveal after confirmed
saver entry can restart exposure for the same held key. Normal dwell precedence
and the existing Pause freeze still apply.

Before automatic recovery, reevaluate expiry. At or after the deadline the
unavailable saver becomes an expiry saver and the held key is excluded from
automatic output. A remount, reload or retry does not remove that exclusion.
Paused playback revalidates only the held step. Restore it paused only if its
fresh content matches the unexpired held key and can be safely published. With
no such step, wait for explicit navigation or resume. Observe selection at
existing saver retry/policy wakes even while paused. A selection epoch change
invalidates stale held state; No Sequence or disabled selection retires to black.

Indexed media can recover when storage returns; newly available unindexed
items still need the existing catalog refresh. A probe needing the shared
surface can briefly use black and restore the saver on safe failure. Do not
retire a visible saver for an empty planning check. Failed saver or renderer
unavailability stays safely black and retries on the existing cadence.

After local use ends, due Sleep takes precedence. Retire the saver and any media/audio before
panel sleep and disable controls. Drop rather than defer local commands while
suppressed. On scheduled wake, still-current Active readiness releases
suppression and triggers ordinary revalidation or unavailable fallback. Pause
is unchanged, and the completed scheduled interruption permits a new static
interval. There is no persisted latch. Uncertain retirement fails stopped
and never starts a replacement renderer or issues a new panel command.

#### Running recovery after unavailability

While running, search forward for a different eligible presentation first,
including when both the interrupted content and a different candidate are back
on the first retry. Inspect forward history, then fresh plans. Skip held-key
matches on this pass, including if a fresh final authority read finds a match.
Invalid candidates and recoverable presentation failures do not end the search
while attempts remain. Accept the first different ready presentation and commit
it under the guarded history rules. Running-video failure retains its existing
supervision and forward recovery; it does not create a static fallback interval.

A same-epoch held static step is a fallback, not the next plan. While it is
unexpired, reserve the last slot of the existing eight-attempt window for one
held revalidation/presentation if no different result succeeds. Use at least
one slot for forward inspection in each search window. If only one slot
remained on entry, use it for forward inspection and take the normal backoff
if that attempt fails. Recheck expiry, epoch, fresh content equality and safe
publication before restoring the held step. If it is already excluded, use the
remaining slot for forward inspection instead. A successful held return retains
the original age and commits no history change. If it fails, charge that slot
and return to the existing bounded recovery/backoff with the saver or safe
black. Do not immediately retry the held step or rewind traversal. Cancellation
does not spend a failed attempt or trigger a fallback. There is no separate
retry budget, pending playback queue or change to scheduled wake revalidation.

For #127, a confirmed browser exit during running web playback allows this
held slot to restore that exact step and URL. Keep the exception through
failed probes and backoff. Clear it on successful presentation, epoch change
or suppression. Paused playback, ordinary repeats and expired content remain
excluded. The foreground load follows the [web preflight](rendering.md#isolated-web-preflight)
and never renews the original static age.

Exercise a running outage of A with both A and the next eligible B available
before A expires. B wins even if a forward replay of A comes first. If B fails,
continue the same search. With no successful alternative, verify an unexpired
held A can return without a new age or history change, and that failed or late
A remains on saver/black with the same backoff and no traversal rewind.

### Local action admission

Playback owns one private local admission scope. An ordinary scope spans
ordinary media replacements; a saver scope belongs to one ready saver
generation. The existing Controls owner carries proven scope to playback.
Each native input mapping tags actions before they can queue on the helper pipe.
The controller accepts actions only for the acknowledged producing paint and
Controls forwards the playback scope associated with that paint. A scope change needs a new input paint even
if the controls look identical. Drop frames or callbacks whose producing
paint cannot be established. If needed, retire the old input mapping through
the existing helper lifecycle before opening the replacement. Do not infer
scope from a newer Controls snapshot.

Distinguish pointer presence from activation at the hotspot's producing input
paint. Ordinary pointer-enter still reveals chrome only. On the saver, mere
entry is inert, including focus or enter generated by a stationary pointer,
surface remapping, paint refresh or auto-hide. Pointer movement within the
already mapped saver hotspot can reveal chrome only, making the separate
navigation and Play/Pause buttons accessible without revealing held content.
Initial pointer coordinates on a new mapping do not prove movement.
Report a fresh click or touch activation once, not a held button/contact across
remapping or both touch and its emulated click. Only deliberate scoped
activation may send Activity to playback. A chrome-only event cannot enter
the playback mailbox, cancel work or reset static age.

For a compositor action, original-event authority must be attached at labwc
dispatch, before the emitter can be delayed. The [packaged Execute seam](graphics-and-panel.md#shared-surfaces-and-transient-overlayinput-65)
has no such proof. #115 disables those action-only playback shortcuts and
rejects their invocations throughout the runtime, including ordinary playback
after reopening. Do not let an emitter mint scope from any later read. The
existing overlay and bottom-edge hotspot provide scoped local controls. No
new input owner, queue, capture or replay is needed.

The worker checks the scope at mailbox admission, before letting an action
cancel work, and again at execution before changing state. Invalidate the
scope before entering, replacing or leaving a saver or suppressing output,
including an automatic handover. During these transitions and while
suppressed, admit no new local actions.
Admitting scheduled Sleep invalidates queued local input immediately. If Sleep
is cancelled before execution, the current output can establish a fresh input
scope without retiring or replaying invalidated actions. Otherwise reopen with
a fresh scope only when the replacement input authority is established.
Wake still requires current Active readiness at the actual
suppression release; wake does not reauthorize buffered input. Stop closes
admission permanently for that runtime. An action that already won worker
serialization may finish once within existing bounds, but neither an old
producer frame nor a queued mailbox command can act on the replacement.

For software acceptance, delay a legacy Right invocation from a visible saver
before the emitter's first runtime/scope read. Release it after automatic
recovery to ordinary playback. Repeat with an invocation made during scheduled
Sleep, released after current Active readiness and a new input paint. Neither
may reveal controls, cancel work or act on the recovered/woken content. Also
reject stale overlay frames and queued commands without blocking fresh actions
from the acknowledged replacement paint or ordinary overlay navigation between
ordinary media presentations.

Park the pointer in the bottom eight logical pixels and let a paused singleton
image expire into the saver. Refresh or remap the acknowledged input paint
under the parked pointer, including after controls auto-hide. Verify no
automatic saver exit, held-content reveal or static age renewal. Verify fresh
scoped click and touch can each perform the approved Activity reveal, and
ordinary pointer-enter still reveals controls during ordinary playback.
