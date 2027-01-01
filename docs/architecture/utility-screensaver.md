# Configurable utility screensaver · V1 #329

**Approved in #335** against `603f9accd00fe79ad9867568e084b2bb776af687`.
Read with the [architecture map](../architecture.md#architecture-map).
This replaces the fixed clock/date plus single Weather slot
and its layout in [Rendering](rendering.md#system-utility-presentation-115)
and [Weather](weather.md#utility-presentation). Keep all other protections.

## Findings and choice

- `runtime/static_playback.py` already owns entry, recovery and input admission.
  `ScenePresenter` hands the shared surface to `graphics/chromium/_utility.py`.
  Preserve that silent bundled document, its hash CSP and offline readiness.
  A user Presentation would introduce selection, history and media ownership
  into the fallback for failed playback.
- `connections/records.py` stores one restrictive Weather link.
  `selected_graph.py`, Source usage reports and Display assume that singleton.
  Extend them together. Reuse typed Widget options and paint directly without
  creating Widget rows or following mutable Scene placements.
- `VisibleWeather.utility` assumes slot zero. Its signature omits most options
  and an empty packet set cannot clear old output. Generalize the saver
  snapshot including explicit empty state. Reuse the local reader in
  `runtime/connections.py` and the receipt timers in `weather-card.js`.
- `weather_saver.html` and `weather-saver.js` approximate the runtime with
  separate fonts, motion and a fixed 1080p sample. Share one bundled layout
  and paint routine. A short ordered list gives users priority and predictable
  reflow without another placement editor. #209 and #315 retain broader UX.

## What users can save

One ordered list of **zero to four** rows. Four bounds fitting and reads
while accommodating both offline rows and two locations, or four data
cards. Every row counts once. No spacers, coordinates, opacity or speed
controls. Reject unsupported fields and types on the server.

| Add component | Choices and defaults | Identity |
| --- | --- | --- |
| Clock | Application zone, en-GB 24-hour HH:mm, no seconds | Once |
| Date | Same zone, en-GB full weekday and date | Once |
| Weather | Choose an enabled reviewed Weather Source. °C by default or °F. Place, Icon and Today on, Humidity off. Keep current temperature and condition subject to shared fit rules | Once per Source instance, even with different options |

Clock and Date are independently removable and reorderable. Start with
Clock then Date. Show exactly the surviving rows. If none survive, including
an intentionally empty list, show the built-in **Clock then Date** without
writing them back. This lets users choose data alone without risking blank
output during an outage. A lone Date stays alone. Idle and Sleep still win.

Only [#314](feeds-and-data.md#rendering-and-movement) may enable additional closed choices. Require its approved
Source authorization, bounded normalized data, freshness, mandatory credit
and shared text painter first. **Headlines** takes one feed and its first
eligible title in provider order. **Mapped value** takes one compatible
Source and one saved public scalar mapping by stable identity, including
its label and formatted value/unit. One per feed or per Source/mapping
pair. Missing or changed incompatible mapping means unavailable. Use
provider defaults, no rotation or extra options. No raw fields, markup,
images, expressions or links. Hide and reject these kinds until supported.
No Calendar, generic registry, media, scripts, web or new provider work.

## Weather location identity

Count Weather rows in the full draft for Preview and in the full saved
list for output, before availability or fitting. With one Weather row,
keep the ordinary optional Place behavior. With two or more, **every
visible Weather card must identify its location**, even if only one
survives. Retain each Place preference for single-row use. Explain beside
each disabled Place control that multiple Weather rows always show labels,
even when Place is off. Show the effective label beside the Source.

Resolve labels identically for both surfaces from the bound Sources'
[confirmed places](weather.md#search-and-selection), independent of observations. Use isolated
plain text. Compare complete labels after Unicode NFKC normalization,
case folding and collapsing whitespace. Apply each step to **all** members
of a collision, including the first.

1. Start with **name, country code**. For matching names within a country,
   insert the saved region (admin1) before the country where available.
2. For remaining duplicates append **GeoNames #** and the full saved place
   ID. Distinct Sources can use the very same place. For those also append
   **Source** and the shortest common-length unique prefix of their
   immutable instance codes (at least four hex digits). Show this same
   distinction in the Source picker. Never use coordinates, editable
   nicknames, suppliers, list positions or arrival order as identity.
3. Fix these choices for the configured bindings. Reordering, withdrawal,
   expiry, recovery and fit retries cannot change a survivor's label.
   Keep unavailable bindings in comparisons. Resolve from configuration
   even on cold start, never exposing withdrawn rows on the moving surface.
   Omit any row whose identity is missing or remains ambiguous.
   Include the effective label and whether it is mandatory in paint updates.

## Display journey

Use the [shared forms](../ui-design.md#task-layout) in Display, separately
from power and exposure. Show saved summary above the draft. Illustrative
desktop view with Athens expired and Berlin still visible follows.

```text
Utility screensaver                         Saved · Clock, Date
Components · 3 of 4                         Preview · 1440×1080 [Change]
1 Weather     [Down] [Remove]               ┌──────────────────────────┐
  Source [Athens ▾]  Units [°C ▾]           │        Berlin, DE        │
  [ ] Place (off) · Athens, GR required     │        18°C Clear        │
  [x] Icon [x] Today [ ] Humidity           │        Credit*           │
  Expired · omitted  [Manage Sources]       │        17:08             │
2 Weather     [Up] [Down] [Remove]          └──────────────────────────┘
  Source [Berlin ▾]  Units [°C ▾]           [Pause motion] [Close preview]
  [ ] Place (off) · Berlin, DE required
  [x] Icon [x] Today [ ] Humidity           * Full forecast and place credit.
  Multiple Weather rows always show location labels, even with Place off.
3 Clock       [Up] [Remove]
[Add component ▾]   [Preview]
[ ] I understand saving updates a visible screensaver on its next check.
[Save screensaver] [Cancel]
```

```text
Mobile · 320 CSS px              Appliance · Set up frame
Utility screensaver              [Return to frame]  Display
Saved · Clock, Date              Components        Preview
[Jump to components]             1 Weather         ┌───────────────────┐
Preview · Portrait               Athens · Fresh    │ Athens  18°C      │
┌────────────────────┐           [Edit] [Remove]   │ Clear             │
│       17:08        │                             │ open-meteo.com ·  │
│ Tuesday 29 December│                             │ GeoNames · adapted│
│        2026        │                             │ CC BY 4.0 URL*    │
└────────────────────┘                             └───────────────────┘
Components · 0 of 4              [ ] I understand saving updates
Offline clock and date           a visible screensaver on its next check.
will appear. [Add component]     [Save screensaver]
                                 * Full required credit on real output.
[Back to preview]
```

1. **Add component** appends and focuses its first field. Disable used
   choices and impossible moves. Explain capacity and duplicates. With no
   eligible Source offer **Manage Sources** to create or repair one, then
   return to Display and reload choices. Never implicitly select a location.
2. Edit inline, move one place with Up/Down, remove immediately in the draft.
   Keep focus on the moved row or nearest remaining row, then Add if empty.
   Announce changes politely. Wrap names and actions, preserve visible labels,
   keyboard focus, touch targets, theme contrast and both jump links on mobile.
3. **Preview** opens the moving draft in this page. Fit all four edges using
   [whole-frame targets](../ui-design.md#preview-and-delivery), default
   1920×1080, also 1440×1080, 900×1200 and observed logical size if known.
   Measure before scaling. Label assumed sizes and sample time. Use the
   application zone, real cache and same motion starting at phase zero.
   Pause motion only in preview, initially paused for reduced motion.
   Time and expiry continue. Never control frame, playback or power.
4. Show omitted fields, fit failures and fallback outside the moving image.
   For each Source show last observed Fresh, Stale with last success, or
   Unavailable with reason, actual supplier and backup where relevant.
   Distinguish cold cache, expiry, access refusal and review. Offer Preview
   to recheck and Sources for Retry or repair. Never fill gaps with examples.
5. Explain application at the next successful visible check and continued Source refresh
   after removal. Require users to check the acknowledgement before
   every Save. Start unchecked and clear it on edits. No deferred apply option.
   Preview is optional. Cancel discards and rereads saved state.
   Warn before ordinary dirty navigation including Sources. No autosave.
   In [local setup](runtime-and-scheduling.md#local-setup-hold-239) keep
   Return and timeout warning reachable. Saving stays in setup. Return and
   expiry discard unsaved changes. A Sleep boundary preserves active edits.

## Writes and dependencies

Reuse [connection controls](connections.md#control-and-disclosure) throughout,
including restricted transport, login, visit, CSRF, same origin, no-store
and 16 KiB form limit. On insecure binds show setup guidance. Keep the
draft in page memory only. Use one opaque saver revision and ordered
dependent rows with unique contiguous positions and restrictive Source
foreign keys. Bind durable links to immutable Source instances as well as
checking kind. Resolve current Source revision on read to allow safe rename.

- Load one consistent snapshot. Submit the full replacement, base saver
  revision and exact instance/revision for each retained or added Source.
  Under one short SQLite writer recheck session, visit, confirmation,
  revision, shape, uniqueness, eligibility and references. Serialize with
  Source changes. Replace all rows and rotate revision together. Removed
  links require no current Source grant. No cache hit required.
- Reject stale edits atomically, keep the draft for comparison and require
  Reload before retry. Focus linked errors, preserve correctable inputs.
  On lost response show **Save uncertain · reload to verify**, never replay.
  On success reread canonical state and distinguish saved from observed
  output. A concurrent rename invalidates retained draft bindings.
- Apply [selected graph protection](rich-scenes.md#selected-graph-protection)
  across all mutation paths even asleep. List every saver use. Rename
  rotates Source revision and invalidates data. Block disable, target,
  mapping or credential changes and deletion until detached everywhere
  required. Drafts alone confer no lock. To repair, remove or replace all
  affected rows and Save, switch away from dependent shows as needed,
  repair and confirm in Sources, then explicitly reselect and Save.
  Existing Widget deletion restrictions remain.
- Withdrawal, key reset, failed authorization or restore review overrides
  display use immediately. Preserve broken rows for removal or replacement,
  block saving them unchanged. Never bind a same-name or recycled ID.
  A provider outage alone leaves the binding editable and valid.

## One path from cache to pixels

1. [Connections](connections.md#runtime-ownership) alone schedules work.
   Keep the 32 Source inventory, one sequential periodic attempt, 16 KiB per
   normalized entry and 512 KiB total. Share one result per instance and
   revision with all Widgets. No saver Test, upstream Retry, durable copy
   or independent fetch. Preserve [ordered fallback](weather.md#ordered-fallback).
   Hard refusal withdraws that supplier immediately. Only independently
   authorized backup data may replace it, with its own complete credit.
2. On entry and once per second while visible, read current settings and
   resolve all bindings including omitted rows from one immutable batch.
   Use [display admission](connections.md#display-admission) on the trusted
   output. Missing Connections removes data only. Read offline settings
   independently. For an explicitly open, visible preview use the same
   cadence via authenticated local status. Project the requested rows
   together, splitting only transport if necessary. Accept parts from
   one batch and draft generation only. No overlapping rounds. This changes
   the single-sample rule **only for this open saver preview** so withdrawn
   data disappears. Keep each IPC packet within 16 KiB and its 500 ms
   deadline. Cancel unfinished browser reads at the next tick. Stop and
   clear on hide, close, navigation or authority loss. Resume with new
   reads on visible reentry after session validation. No visit renewal.
   On draft changes clear removed or changed bindings synchronously,
   repaint retained authorized values with new options and coalesce reads
   to the next tick. If another editor saves, flag the stale base on the
   next preview check or Save. No silent merge or rebinding.
3. Recheck current settings revision (draft generation in preview), Source
   instance, revision, enabled/review state, credential and cache authority
   at the immediate send handoff for output and before returning preview data.
   Recheck login and visit after preview IPC. Never hold
   DB locks over IPC or paint. Send only bounded typed presentation values,
   options, credit, state and timing. No provider URLs for fetching, secrets,
   remote assets or executable text. Deliver one complete ordered view,
   at most four entry payloads plus bounded metadata. Clear omissions in
   that same update. On unreadable settings or structural corruption use
   built-in defaults. On individual failure omit only that row.
4. Bind each result and timer to document or visit, current edit or saved
   revision, row position and binding, poll sequence and receipt. Increment
   generation on every edit including A → B → A, target change, reload or
   retirement. Discard old results even for reused positions. Authorize
   against current output, mode and document before reveal. Never let a
   stale success or failure undo a newer state. Acknowledge controller
   updates. On failed delivery use ordinary renderer failure handling.
5. Deduct elapsed monotonic time from read start through delivery. Weather
   becomes Stale on transient failure or at I, disappears at age ≥ 3I
   (I = saved interval). Never extend those deadlines without a new success,
   even across Sleep. Renew both on identical new receipts. Drop invalid
   data on the next successful reconciliation. As a backstop, expire data locally two seconds
   after the last successful authority check began if checks stall. Reject
   already expired packets. Refresh timers even when pixels are unchanged.
   Only repaint changed content, state, time or geometry. Reflow on loss,
   recovery, timezone change, minute and Source-local date rollover.
   #314 supplies its own earlier freshness or removal deadlines.

## Shared automatic layout

Use active logical width W, height H and short side S. Floor available
pixels, round minimums up. Recompute from scratch on resize. Paint one
centered vertical stack in list order on black, clock/date #777 and muted
cards #888, no stationary credits, badges or controls. One column preserves
order across aspect ratios and leaves full width for credit.

- Bound the stack to 76% W × 76% H. Separate rows by 1% S (round up). Use system
  sans-serif, tabular clock digits, 1.35 line height. Start Date at 2.4% S
  and Clock at 1.65 times that. Center each, break Date at spaces, reserve
  measured heights including ink. Reduce each by whole pixels only for
  width down to 2% S for Date and 3% S for Clock. Protect configured
  offline rows first regardless of order.
- Split remaining height equally among available data rows, each at most
  40% H and 60% W wide, centered. Give each the full capped width.
  Reuse [Weather card](weather.md#shared-weather-card) geometry, font
  floors and grapheme handling with S as reference. Keep temperature
  with unit, complete forecast and place attribution, Backup and Stale
  when due, and any mandatory location label together on the same card.
  Follow the shared omission order except that mandatory labels never
  drop or take an ellipsis. In that case retry sizes after each removal
  in order — humidity, daily condition, Today, icon and finally current
  condition. Measure the full single-line label including qualifiers.
  If the mandatory fields cannot fit together, fail the card
  and report the reason in Display. Never shorten two names to a shared
  prefix or use credit to identify the place.
- For future text use the same secondary sizes and ink
  checks, up to two title lines with grapheme ellipsis, or complete label
  and scalar with unit. Retain all mandatory credit and state.
- If any card fails, remove the **last failing** card and recompute from
  original fields with unchanged labels, at most four passes with data.
  When remaining space is nonpositive, omit all data. If offline rows alone
  overflow or nothing survives, fit built-in Clock and Date, scaling the
  pair uniformly down only as needed for exceptional tiny viewports.
  If even a pixel per glyph cannot fit, use safe black until resize.
  Never crop or conceal attribution. Keep at most one current stack and
  one replacement, release failed canvases, no offscreen page rotation.
- Keep the 7% inset and at least 10% travel on each axis. Interpolate
  linearly over available travel through (0,0), (100%,18%), (82%,100%),
  (0,82%) and home, 64 seconds per leg. Preserve the 256-second phase
  through reflow and Save. Move every pixel together. No brightness or
  hardware changes. This reduces exposure without promising panel safety.

## Transition matrix

[Playback and static protection](runtime-and-scheduling.md#static-content-protection-and-utility-screensaver-115)
own fallback. The saver never changes selection, history, dwell, exclusions,
Pause or panel intent. Keep existing playback status including paused saver.

| Event | Owner and required outcome |
| --- | --- |
| Active playback or deliberate Idle | Playback continues. No Sequence or disabled selection retires to black. Saved rows never activate output. |
| Running static expiry or unavailable selection | Playback tries bounded eligible progression, excluding expired keys. On failure retire media, web and audio, invalidate input, show offline utility immediately then apply current rows. No policy yet means safe black. |
| Pause and recovery | Paused expiry enters saver directly. Retry unavailable playback on existing cadence, counting static age through loss. Automatically restore paused only for matching unexpired held content. Running recovery honors exclusions. Empty probes keep saver. |
| Local input | Chrome reveal alone does nothing to exposure. Fresh acknowledged Activity revalidates held content, Toggle changes Pause once and attempts reveal, Previous/Next navigate once preserving Pause and exclusions. Only successful deliberate Activity or Toggle reveal may renew same-key age. Drop stale input. |
| Save, refresh or failure | Presenter applies latest committed list by next successful local poll without restarting document, motion, input scope or exposure. Provider arrival never acts as Activity. Inactive changes wait for entry. |
| Setup and Return | LocalSetup admits from eligible awake Idle or playback including Pause. The protective saver offers no direct setup. Scheduled Screensaver offers setup under #331. Hold before retirement. Return fences writers and callbacks, rereads schedule, readiness, selection and settings, then revalidates held state including elapsed age. No automatic exit on saver Save. |
| Sleep and wake | Defer Sleep during local use. Once admitted, Sleep suppresses all presentation. Revoke input and pending work, verify retirement and silence before panel off. Connections cancel and age. Wait for current panel and output readiness on wake, reconcile latest selection with Pause preserved and completed Sleep exposure reset. Resume overdue refresh once. |
| Renderer or output loss | Cancel old generation, use verified black and existing bounded recovery. Uncertain retirement fails stopped without replacement or new panel command. Restart cold under normal readiness gates. |
| [Scheduled mode #331](operating-modes.md) | Schedule worker and existing target own mode and overrides. Explicit Screensaver supersedes ordinary Idle and recovery while selected, preserves logical playback and Pause and uses this same silent surface. No automatic or input-driven media reveal through that intent. Switch awake modes without power cycling. Reconcile current state on release. #331 specifies controls, setup admission, exposure accounting and timing. |

## Upgrade and verification

Follow [installation and recovery](installation-recovery-and-operations.md).
One explicit forward Alembic migration from the then-current head
(today `0022_immich`). Convert `0021_weather`'s singleton in one transaction
after ordinary pre-update backup. Off becomes Clock, Date. On appends
Weather with identical Source, units and Widget defaults, even pending
review. Off has no active units. Rotate saver revision, remove obsolete
authority and reject old forms. Abort on malformed legacy state or dangling
foreign key. Preserve unrelated configuration. Update schema identity and
installed update checks together. No startup rewrite or downgrade.

Back up ordered settings with SQLite. Require matching restore compatibility.
Restore older archives through their compatible release then upgrade.
Both restore paths retain links and options, rotate saver revision and
apply [connection invalidation](connections.md#recovery-and-removal).
No restored data before review and explicit repair. Keep ordinary rollback
on failure. Never archive previews, cache or motion state.

### Weather acceptance in Chromium

Compare draft Preview and actual saved output at the same logical size,
cache state and time, including the painted text and omissions. At
1440×1080 use four Weather rows with Athens and Berlin first, both Place
preferences explicitly off. Use stale Pirate Weather backup observations
at 18°C with Clear, no daily data and full credits.

- In four 864×196 slots verify **Athens, GR** and **Berlin, DE** remain
  with temperature, Stale, Backup and both credits. Drop Clear for space.
  With three Weather rows (864×266 each) verify both labels and Clear fit.
- Expire Athens, let Berlin move up, recover Athens and reverse the order.
  Check Berlin's label throughout, including with all other reads failed.
  Check the Place explanation and saved off preference, then remove all
  but Berlin in the draft and verify optional Place resumes.
- Compare Athens in GR and US, then two Springfields in different US
  regions. Repeat with absent or identical regions, distinct place IDs
  and two Sources for one place. Verify the same qualifiers after reorder,
  outage and restart. Include case and whitespace variants.
- Use long names differing only beyond the old ellipsis point. Verify
  whole labels or omission, last failing card removed first, refit from
  original fields, and Clock then Date if no row survives.

### Implementation acceptance

- Exercise fresh install, Off and linked °F upgrade, both staged restores
  and failed migration. Race two editors and a Source mutation at the
  writer. Verify exact persisted order, no partial replacement, restrictions
  after restart, detach and repair, review blocks and ID reuse rejection.
- With a shared Widget and saver, count actual upstream dispatches across
  preview, repeated edits, outage and wake. Verify unchanged cadence,
  stale and exact expiry, identical renewal, refused supplier and credited
  backup, stalled checks, delayed replies after reorder, removal and Sleep.
  Verify empty updates clear pixels and recovery restores only current rows.
- In real Chromium compare preview and trusted output at matching targets
  including portrait and 4K logical resize. Inspect full travel, long credit,
  four rows, exclusions for fit, empty fallback, DST rollover and motion
  continuity. Exercise the matrix including paused expiry, failed handback
  and late input. Follow [rendered journeys](../development.md#rendered-journey-checks)
  at desktop, 320 CSS px and local setup, both themes, keyboard and touch.
  Capture and inspect actual edit, conflict, degraded and recovered states.
- On the installed Pi 5 and 1080p HDMI baseline observe one full loaded
  loop, legibility, live reorder, loss and recovery, Return, silent takeover
  from media and Sleep/wake with no surviving audio or unintended panel
  action. Record build, configuration, observed output and resource stability.
  Reuse applicable unchanged Weather and panel evidence with revision and
  limits. Software geometry cannot establish physical 4K support.
- Update Display help, operator guidance and Unreleased on implementation.
  Provider additions and scheduled-mode tests belong to #314 and #331.
