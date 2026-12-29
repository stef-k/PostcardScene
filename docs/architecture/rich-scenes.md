# Rich Scenes · V1.2

[Architecture](../architecture.md#architecture-map) · [Editor](../ui-design.md#viewport-editor) · [#310](https://github.com/stef-k/PostcardScene/issues/310)

This is the implementation contract against V1.1 at `680df6bbfe67891abd632ea46d490d8e7cf867c3`.
It extends V0 for explicitly authored rich content. Shared dependency
protection and photo exposure accounting also apply across legacy boundaries.
Mixed-Scene hardware qualification remains open.

## Composition

Keep Source → Widget → Scene → Sequence. A Scene owns the arrangement
and entrance effect. A Widget selects content. A membership owns one
occurrence. Store typed placement fields alongside the existing references.
Keep one occurrence of a Widget per Scene, unique regions and contiguous
zero-based positions from back to front. Reuse a Source across distinct
Widgets. No nested scenes, timeline, rotation or arbitrary HTML/CSS.

| Starting layout | Regions in initial paint order | Rectangles as percent (left, top, width, height) |
| --- | --- | --- |
| single | main | 0,0,100,100 |
| split_vertical | left, right | 0,0,50,100 and 50,0,50,100 |
| split_horizontal | top, bottom | 0,0,100,50 and 0,50,100,50 |
| Background and panel | custom | 0,0,100,100 and 5,65,90,30 |
| Main and strip | custom | 0,0,100,75 and 0,75,100,25 |

Preserve canonical layout names and region keys on round trip. Any
noncanonical geometry, count or stacking change switches to `custom`
with regions `layer_0` through `layer_3` assigned by position. Keep
selection attached to the Widget across renumbering. Returning to a
preset is explicit. Never infer legacy semantics from equal rectangles.
A background is an ordinary full-size bottom placement, initially Cover.
Uncovered canvas and Contain bars are black.

### Geometry and paint

- Store x, y, width and height in integer hundredths of one percent of
  the logical viewport, origin top left, positive right/down. Require
  x,y ≥ 0, width,height ≥ 1000 and each far edge ≤ 10000. Reject
  booleans, unknown fields, missing values, fractions of a unit and
  overflow before mutation. No server repair. Validate complete sets
  on save, activation and playback read. Invalid structure rejects the
  whole Scene. Temporarily missing content is a layer failure.
- For each edge use floor((edge × current axis size + 5000) / 10000)
  in logical CSS pixels. Subtract mapped edges for sizes. Divide child
  cells with the same shared-edge rounding. Clip descendants and paint
  within each rectangle in order using normal alpha composition.
  Overlap is intentional. Except for video, allow full coverage with a warning
  and layer-list access. No collision pushing or automatic reordering.
- Recompute from stored units on viewport, scale or orientation change.
  Never write back rounded pixels, swap axes, reflow regions or restart
  surviving content. Suspend publication and silence at zero size. Recheck output authority
  before restoring. Reuse the same local layout and style code for the
  trusted Canvas and inert preview with separate data and capabilities.
  Render preview at the target size then scale uniformly to fit.
- Images and video use centered Contain or Cover after orientation.
  Default to Widget image fit or Contain. Store the resolved choice per
  rich placement. Media opacity is integer 10–100 percent, default 100,
  applied to the entire clipped layer including black bars. Text uses panel opacity instead.
  Reject fit on text and unsupported effects on web.

### Rectangular visibility

Subtract the union of higher rectangles at 100% placement or panel
opacity, including bars and transparent image pixels. Treat lower
opacity as nonblocking. This conservative test ignores file alpha,
glyphs and entrance effects. It measures placements, not picture detail.
Use all configured rectangles in stored units for save and activation.
Reject zero remaining video area. Warn for covered nonvideo layers.

Preview warns separately for the mapped target. At reveal and every
resize use only ready layers and the actual rounded rectangles. Require
at least one uncovered logical pixel for video. Before changing geometry
gate sound and play, then resume eligible video at its existing position
subject to Pause and output authority. If coverage removes the last pixel,
[retire video](#video-retirement) and apply nonvideo timing. Never add it
back on expansion in this occurrence. A zero-sized viewport suspends
output under existing output-loss rules, without deciding coverage.

## Supported content and bounds

One to four trusted placements. At most one video and at most four
potential stills per Scene. Count image as one, portrait pair as two,
strip as three even when partly empty. One video plus stills is legal.
Validate these limits on every authoring route including dependency
changes. Use the existing filesystem catalog, safe-open, mount, pick and
orientation rules. Never expand missing picks to a folder.

- Image and pair retain #56 selection and lookahead. A pair subdivides
  its own rectangle. Either both selected images decode or the pair fails.
- `photo_strip` uses one image selection and takes up to three distinct
  consecutive eligible photos without wrapping within the occurrence.
  Traverse at most three candidates. Keep successful cells in order,
  evenly redistributed horizontally if width ≥ height, vertically
  otherwise. One survivor fills the region. Zero fails the layer.
  Default fit is Cover for a new strip. No independent timer, scrolling or extra reads to fill holes.
- Video uses one folder stream, pinned file and #93 Range delivery.
  No individual saved video picks until #209. No autoplay in setup.
- `text_panel` has no Source. Store one literal body, normalize CRLF/CR
  to LF, trim outer whitespace, require 1–512 Unicode code points and
  reject remaining controls except LF. Use text nodes, preserve line
  breaks and wrap long tokens. White on black with integer panel opacity
  80–100 percent, default 85. Inset 5% of the shorter region dimension.
  Measure line boxes before preview scaling. Allow glyph ink into the
  inset and clip only at the placement boundary. Review samples each
  literal at the selected target, independently of live playback.
  Start at 4% of viewport short side, shrink in whole CSS pixels to
  fit down to 2% (round both up, minimum 1 px), line height 1.25.
  If still too long, ellipsize at the last fitting grapheme and flag
  truncation in preview and status. If even an ellipsis cannot fit,
  fail this layer. Require 4.5:1 contrast including over white.
- Keep web as a separate canonical fullscreen single only, per the
  [web boundary](#web-boundary).

For rich stills enforce 24 million decoded pixels per Scene and 32 MiB
encoded per file in addition to existing limits. Admit in paint order,
then cell order, from verified dimensions and file size before decode.
A pair reserves together. Skip excess cells without consuming pixel
budget. Do not reassign reservations after decode failure. Check pinned
identity and dimensions against the plan. Bound delivery to the selected
files for this generation. Extend #58 and #93 with one trusted document,
an allowlist of generation-scoped still routes and one Range route.
Retain existing token, Host, origin, no-store, script and pinned-file
checks. Revoke each failed route and all routes on retirement. Allow
at most two simultaneous still transfers,
one video and no preload of the next Scene. Release old media before
allocating replacements. Never change legacy single limits.

[Pi image samples](../evidence/59-pi-images.md) reached 1,359 MiB for
the runtime group with a 24 MP mounted photo. [Video](../evidence/76-pi-video.md)
reached 171% mean CPU for VP9. These separate measurements justify
a conservative initial envelope and a shared readiness deadline. They
cannot establish combined peaks or bound Chromium allocations by themselves.

## Persistence and adoption

Use explicit Alembic upgrade from `0018_source_instance`. Add a durable
Scene execution discriminator with legacy default, nullable rich fields
for placements and Scene transition, and versioned rich drafts under
the [guided lifetime rules](control-plane-and-security.md#guided-draft-lifetime-246).
Use a distinct draft kind with unambiguous routing and format checks.
Keep old payloads readable and byte-identical. No implicit migration on
read, startup or restore.

1. Existing singles keep their exact execution path including image fade,
   fit, pairing, video timing and web. Existing splits stay round-trippable
   and skipped even when enabled, referenced, reordered or reactivated.
   Preserve disabled flags, IDs, instance tokens, picks, memberships,
   settings, active selection, schedules and catalog. Do not validate
   legacy rows against new authoring limits during upgrade.
2. Offer **Review as rich copy** on a saved show and **Use in new draft**
   on an individual Scene. Expand repeated occurrences into independent
   editable copies with their overrides. Fill canonical rectangles,
   use Cut and existing media settings. Mark each skipped split as
   **Previously skipped**. Require explicit Include or Remove per occurrence
   before conversion. Disabled or unrepresentable dependencies require
   explicit replacement or removal. Never silently omit or enable them.
   Above editor limits explain the exact excess and link to Advanced.
3. Save inactive creates a new named Sequence with new Scenes and Widgets,
   reusing unchanged Sources by instance and reviewed configuration.
   Preserve each reviewed selection. Bind web by Source instance and
   reviewed configuration digest. Never copy URLs or access data into
   rich drafts. Reject missing or changed bindings on resume until repaired.
   Bind submitted changes to the draft revision and original graph, including ordered membership, dependencies,
   picks and active selection. Detect deletion/recreation as well as edits.
   Use non-reused identities for mutable references where integer reuse
   could authorize stale edits. No in-place overwrite, shared mutation
   or automatic playback. Preserve existing guided Edit semantics for
   supported V0 shows. Older editors must refuse lossy edits, including
   rich singles, and link to the rich route.
4. Save the graph, enqueue necessary #52 requests and consume the draft
   atomically. Use short transactions and recheck authority under the
   writer. No filesystem, browser or IPC work inside. On conflict, busy,
   disk full or validation failure retain prior state and acknowledged
   draft. Keep unrelated Advanced records editable. All activation paths
   for rich shows must use the same reviewed checks. Treat a Sequence
   as rich when it contains any rich Scene. Advanced must not bypass
   adoption by enabling a legacy split. Keep legacy nonexecution
   independent of the enabled flag.
5. Include new state in whole-DB backup and schema checks. Apply existing
   update recovery gates, FK and uniqueness verification. Roll back failed
   migrations. Restore matching archives with the matching package before
   upgrading. Both restore paths revoke logins and rotate all draft
   revisions, preserving content and bindings. No downgrade by swapping
   files. No durable samples, media, playback cursors or renderer tokens.

### Draft and activation limits

Bound a rich draft to 16 occurrences, 16 distinct source scopes, 64
placements and 4 MiB encoded including review baseline. Retain #244
name, path, pick and database growth bounds across the draft. Count
repeated picks. Reject excess before storing, with the specific limit.
Reject unknown versions without rewriting them. Empty slots are legal
in drafts only. Reuse #246 ownership, CSRF, revocation, conflict,
readback, proof invalidation and no-store requirements. Keep raw invalid
geometry page-local. Preview and conversion require acknowledged valid
values. Autosave never creates playable objects.

Bind all Source choices to saved enabled instances. Creating a missing
Source is a separate explicit operation. A new catalog can be pending.
Require a fresh structural review before inactive save. Permit catalog
pending, missing or offline media with explicit warnings. Activation
requires a new signed review bound to the exact saved graph and current
active choice. Require every included filesystem Widget enabled with a
ready catalog and at least one currently matching safely opened, eligible
candidate within the rich bounds. Use #245 bounded checks outside the
writer (batches ≤8, five seconds total, fail closed) including video
file authority, without promising decoding. Check combined reservations
on the representative selection. Take first eligible candidates in
canonical order, including pair lookahead and up to three strip cells.
Require one surviving cell for each strip and the complete selected
frame for each pair. Reject full video coverage in stored units. Explain that later
selections can still degrade. Validate web configuration without
fetching. Recheck review, login, graph and active choice in the final
selection transaction. Refusal leaves playback untouched. Show the
specific repair and allow fresh review. Activation changes selection
only. Existing step boundaries, setup hold and scheduled Sleep win.

### Selected graph protection

Use the existing selected-presentation guard under the writer on every
route, including Advanced and indirect edits through another show.
Check the graph before and after the proposed write. While a rich
Sequence is selected, even disabled, paused or asleep, refuse changes
to playback configuration anywhere it references. Include membership,
order, timing, Scene layout, Widget settings, picks, dependency enablement
and Source authority (including whole-folder path, recursion and URL).
Allow cosmetic names and deliberate Sequence disable. Never delete or
redirect a selected dependency. Keep existing stricter protections.

Offer the independent copy workflow, using a separate Source for a
different target, or switch away before editing. A selected legacy
show can become rich only by activating a reviewed inactive copy.
Preserve unrelated legacy edits. Allow deliberate Idle or switch.
Keep an existing disabled selection, but refuse direct re-enable
of a selected disabled rich show. Select Idle or another show, enable
while inactive and use the same reviewed Show on frame to return.
Require an enabled rich show and that check for any new rich selection.

Invalidate stale reviews on configuration changes. Folder membership,
catalog reconciliation, provider updates, news rotation, financial data
refresh and availability recovery within unchanged authority need no
new confirmation. Keep normal readiness checks at activation.

## One display step

Extend `playback_configuration`, `display_planner`, the worker,
`scene_presenter`, Canvas delivery and playback observations together.
Keep the existing serialized owner, one trusted document and one event
generation per presentation. No player loop per layer.

1. Snapshot the occurrence and ordered placements in one short read.
   Use #88 ordered/shuffled membership and per-Widget streams including
   the 32-item recent bound. Advance selected identities once per new
   forward attempt including failed decodes. Never consume pair lookahead
   that was rejected. Exclude earlier strip choices even if shuffle
   relaxes history. Keep pending choices through cancellation until
   superseded. No media advancement on redraw, replay or refresh.
2. Revalidate exact configuration and media authority at execution and
   the generation before reveal. Discard superseded work. Prepare hidden
   and silent under a shared ten-second monotonic limit after prior
   retirement. At eight seconds drop unfinished layers and cancel their
   work. Reserve the remainder for safe cleanup and publication. Keep
   tighter existing deadlines. A blocked source cannot serialize all
   other work behind it. Prepare text immediately, give each still
   transfer at most three seconds and schedule video independently.
   No transaction spans I/O. Use actual image decode and paused video
   frame acknowledgment. No late additions after publication.
   Disabled Scene or malformed graph skips the occurrence. A disabled
   Widget or Source makes only that placement unavailable.
3. Publish survivors together after all settle. Count only ready layers
   with visible area. A fully obscured lower layer cannot drive audio or
   progression. Apply [rectangular visibility](#rectangular-visibility).
   Keep covered stills ready under the covering layer.
   Record them for replay and age them conservatively from reveal.
   Absent layers reveal lower content. Do not move surviving placements.
   One new forward reveal commits one history entry with ordered
   surviving identities, never capabilities, URLs or content bytes.
   Keep the existing planner history bound. A failed or cancelled
   attempt does not become a replay target.
4. Previous and forward replay revalidate that exact occurrence and
   its recorded choices. Omit unavailable layers. Never draw substitutes
   or resurrect failed cells on replay. Skip invalid history in the
   requested direction under #89. A replay starts at the beginning
   with fresh dwell and retains Pause. Ordinary forward visits retry
   missing layers. Restart discards cursors, history, pause and mute,
   rereads current selection and schedule and uses #87 startup order.

### Timing and transitions

Start one monotonic clock at authoritative reveal. A positive integer
membership override wins over Scene seconds (both 1–86400, blank inherits).
With a ready video advance the entire Scene on real EOF or that explicit
deadline, whichever comes first. Without explicit seconds wait for EOF.
No looping or frozen final frame. Without video use explicit seconds or
application dwell (initially 30 s). After safe video removal,
keep survivors and apply the nonvideo rule measured from
original reveal. Advance immediately if already due. EOF is success.
Coalesce coincident EOF and dwell. Suppression and cancellation supersede
stale completion. Static expiry wins over normal automatic progression.

- Entrance belongs to the destination Scene. Cut by default or Fade
  from black over 300 ms, linear whole-Canvas opacity, within dwell.
  Never crossfade documents, video or sound. Use Cut for reduced motion
  in that client, paused starts, recovery, saver, web and output changes.
  Pause finishes a fade immediately. Navigation cancels it. Retire
  outgoing authority before preparing the next. No delayed callback
  may repaint, advance or unmute after interruption.
- Start muted. Only the single ready video can arm #93 HDMI audio after
  reveal and play authorization. Default off, volume 50 (integer 0–100).
  Route loss drops audio, never reroutes. Transient controls reflect
  acknowledged capabilities only. Pause freezes dwell and actual video,
  silences it and preserves the frame. Resume continues remaining time.
  Seek affects only video position. Keep #89 polling and stall handling.
  Next/Previous act once on the occurrence and preserve Pause.
- On change, Sleep, setup takeover, output loss, saver, cancellation or
  shutdown invalidate the generation, silence first, retire all layers,
  requests, pinned descriptors and helpers through the existing bounded
  owner. Confirm disappearance before replacement. Uncertain cleanup
  retains ownership and raises cleanup_failed with the original cause.
  No success claim or new owner until resolved. Preserve current wake,
  local setup return and #127 held-step recovery semantics.

### Video retirement

Only a rich Scene may keep the same document for surviving layers after an
isolated element failure (load, decode, delivery or confirmed media
stall) or loss of visibility. Withdraw video commands, disarm sound
and ignore further video events including EOF. If attachment has not
started, verify no live element. Otherwise require the responsive
trusted controller to acknowledge for this generation that the element
is muted, paused, source cleared, unloaded and detached. Revoke the Range
route, terminate transfers and verify reader and pinned file release.
Keep still routes and the Scene clock, history and Pause intact. Apply
the same checks during hidden preparation within its original deadline.

On browser or controller failure, lost authority, missing acknowledgment,
timeout during removal or uncertain silence or cleanup, retire the entire
Scene through the existing bounded owner. Do likewise without survivors.
Use normal failure recovery only after confirmed retirement. Preserve
cleanup_failed otherwise. Ordinary EOF still ends the entire Scene.

### Degradation and exposure

Isolate ordinary selection, resource, timeout and decode failures. A strip
can degrade per cell. A shared document crash, lost authority or no viable
content fails the step. Retire safely and use #89 bounded directional skip,
eight consecutive failures then five seconds of degraded idle, with #115
saver or black. No immediate reloading a failed layer. Recovery at the
next ordinary visit requires no restart. A visible text-only survivor
counts. Expose configured versus observed occurrence, each placement
position, kind, ready/degraded/unavailable, fixed reason and repair action
through authenticated #240 status. Respect bounded transport and old
reader rejection of unknown versions. Never expose text, URL, paths,
credentials or tokens. Use sanitized reasons in logs.

### Static exposure and recovery

Extend [#115](runtime-and-scheduling.md#static-age-and-bounded-progression)
in the same worker. Keep one monotonic start and expiry latch per
distinct published photo (existing Source-relative identity), normalized
literal text privately and paused video frame. Count covered stills and
panels. Split legacy pairs into individual keys too, preserving ordered
pair selection, atomic decode and replay. Confirmed changed paused seek
replaces only the frame key. Confirmed resume removes only that key.

At guarded publication compare actual survivors. Transfer starts for
the intersection, start new keys at reveal and forget absent keys only
on successful replacement. Refresh, resize, reorder, animation, retry,
temporary loss and black cannot renew retained ages. Recheck at reveal.
The earliest deadline triggers one whole-Scene transition. Latch each
expired key even through threshold increases. Reject any candidate
sharing one until a successful replacement omits it or #115 ends or
deliberately resets that exposure. Keep paused expiry, saver, suppression,
restart and web rules.

For [#127](runtime-and-scheduling.md#running-recovery-after-unavailability)
compare unordered sets for static steps. Equal sets are held matches.
A different set, including partial overlap, may win forward search
subject to exclusion. Running video remains a forward candidate subject
to its overlays. Restore a held step only with its exact recorded content
and all keys unexpired, never a partial fallback. Preserve the existing
last slot, history and backoff. Paused automatic recovery tries only
that exact step. A degraded forward choice still uses ordinary admission.

- At a 300 s limit, reveal T + P1 at 0 and T + P2 at 290. At 300
  reject T + P4. P2 + P3 may publish, retaining P2 until 590 and
  ending T's exclusion only on success.
- With T since 0 and video paused at 290, loss at 295 permits exact
  paused recovery before 300. T alone cannot restore it. Resume at
  299 still leaves T due at 300. If still paused then, enter the saver.

## Web boundary

[Owner split #318](https://github.com/stef-k/PostcardScene/issues/318)
retains independently movable and resizable web regions in V1. Until
its separate reviewed decision, #189, #65 and #83 govern unchanged.
Chrome kiosk and labwc provide no current verified subregion boundary.
`ContentSurfaces.select` retires the previous controller. A CSS clip
cannot constrain a foreign top-level window. Keep GTK for controls.

Allow one existing validated web Widget alone, full viewport, Cut,
no geometry or opacity edits, through the isolated top-level profile
and existing #82 URL and #115 same-URL checks. Save as a canonical
single. Require verified cross-owner retirement. Never navigate during
preview, fetch on the server, embed, proxy or capture the page. Reject
mixed, layered or resized web on all new writes and activation of invalid
rich records. At runtime skip malformed arrangements as a unit. Retain
unmodified legacy splits under their existing skip rule.

## Integration boundaries

#311 owns connections, credentials, refresh and cache independently.
#312 adds Weather using local data and separately extends the saver.
#313 supplies provider-native media identities to these same fit, strip,
video and transport rules. #314 evaluates rotating multi-feed headlines,
financial and other numeric values, percentage changes, tables and
possible charts. Plain mapped output can reuse literal text presentation.
Do not freeze one feed per panel, store values as draft literals or
introduce a finance provider, chart engine or generic binding language.
Future updates replace only their authorized placement in the current
generation, without changing history, dwell or static age. #209 integrates
providers and richer selections. #315 refines the delivered journeys.

## Qualification

Use existing seams and fixtures. Retain failures and report evidence by
revision. No new browser matrix or repeated V0 qualification.

- Upgrade a populated V1.1 DB with active mixed Sequence, duplicate
  occurrences, disabled and skipped splits, pair, explicit picks and
  unfinished draft. Compare ordered rows, IDs, schedule, selected
  output and draft resume before and after upgrade and restart. Inject
  failed upgrade and stale conversion. Exercise matching restore,
  revision revocation and explicit copy activation. Try shared folder
  retarget, selected-disabled re-enable and stale activation after edit.
  Verify refusal and ordinary catalog recovery without confirmation.
- Compare preview and browser output with marked EXIF photos, split,
  customized strip, layered video, white and black text backgrounds at
  1920×1080, 3840×2160 and 900×1200. Require identical mapped edges,
  original-aspect fit and centered crop geometry, correct overlap and
  no bleed. Check crop intent visually. Sample landmarks need no pixel match.
  With opaque upper spans 0–5000 and 5002–10000, resize fullscreen
  video from 3840 wide (one visible pixel) to 1920 (none) and back.
  Verify silent removal, nonvideo timing and no late restart.
  At 1001×701 a vertical split shares x=501. Resize back without drift.
  Exercise the [editor checks](../ui-design.md#viewport-editor).
- Use controlled time and publication barriers. With Scene 12 s and
  override 7 s, EOF at 4 advances once at 4, EOF at 10 advances at 7.
  Pause at 2 for 5 s leaves 5 active seconds. Fail untimed video at
  31 s with default dwell and advance immediately after safe removal.
  Check isolated failure before reveal and with armed sound at 12 s
  (survivors until 30 s), then lost detach acknowledgment forcing
  whole retirement. Exercise the [exposure examples](#static-exposure-and-recovery).
  Interrupt Fade, delay obsolete readiness, expire retained text,
  exhaust failures, recover and verify history, sound and observed state.

### Mixed Scene qualification

On installed Pi 5 Ubuntu ARM64, labwc and official Chrome at native
1080p run the [#76](../evidence/76-pi-video.md) VP9/Opus fixture with
text and a 2 MP image to natural EOF with routed sound. Include the
following still Scene in the planned 20 switches through video, a
24 MP aggregate strip plus main and isolated web. Use monotonic time.

| Binding measurement | Limit |
| --- | --- |
| Verified prior retirement (or initial preparation start) to acknowledged decoded paused video frame | ≤5 s |
| Same origin to synchronized visible reveal of all expected rich layers (start of entrance) | ≤10 s, preparation settled by 8 s |
| Actual play start to element EOF, excluding Pause | Within 2 s of encoded duration, Chrome drops ≤1%, no repeated frame gaps over 1 s or visible corruption |
| Element EOF to visible replacement still Scene, including retirement | ≤12 s total and ≤10 s after verified retirement |

The 12 s qualification ceiling allows 2 s for handover beyond the
shared reveal budget. Keep tighter operational timeouts. Record the
old 2 s EOF-to-guard target for comparison only. #76 routed H.264
and VP9 took 2.34 and 2.30 s despite on-time EOF. Rich replacement
includes serial teardown and preparation without preload.

During sustained playback and across switches require mean runtime
cgroup CPU <350% (100% per core), peak sampled cgroup memory <1.5 GiB,
temperature <80 °C, no swap, throttling, leaked owners, stale frames
after retirement or audible overlap. Sample at least once per second.
Check baseline owner counts after teardown, physical Pause, F12 return
and silent Sleep. Record versions, peaks and failures. These limits
remain unproven. Misses block acceptance pending correction or explicit
owner revision. [#94](../evidence/94-pi-mixed-sequence.md) establishes
sequential playback only. No physical 4K claim.
