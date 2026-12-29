# Weather and the utility screensaver · V1.4

Proposed [#312](https://github.com/stef-k/PostcardScene/issues/312) contract
against `fa05308fc77721080d7feca0dc3966dd724b01fb`.
Require independent PASS and owner approval before implementation.
Inherit [Connections](connections.md), [Rich Scenes](rich-scenes.md),
[setup and editing](../ui-design.md#rich-scenes-workflow) and
[utility presentation](rendering.md#system-utility-presentation-115).
Only the following Weather-specific extensions are in scope.

## Provider decision

Choose [Open-Meteo](https://open-meteo.com/) for eligible noncommercial
installations. One operator supplies place search and a combined current
and daily read with public HTTPS JSON, no registration, key or recurring
fee. Automatic model selection combines global and finer regional coverage
(down to about 1 km in some areas). Current means a model estimate at
15-minute resolution. Neither local accuracy nor uptime is guaranteed.
Do not present it as a station observation or safety warning.

[MET Norway](https://api.met.no/) also offers free global coverage,
including commercial reuse under CC BY. Its keyless
[Locationforecast](https://api.met.no/weatherapi/locationforecast/2.0/documentation)
has richer Nordic data but gives a coordinate time series. We'd need
separate place and zone lookup and local daily aggregation.
[Service rules](https://api.met.no/doc/TermsOfService) require identification,
cache discipline, staggered requests and under 20 requests/s for ordinary
use. IP and coordinates can be logged. No SLA. Public HTTPS is viable,
but this adds work and special request policy. Ship only Open-Meteo.

### Permission, disclosure and credit

- Before Search, Test or enabling, show and require acknowledgment of
  [terms and privacy](https://open-meteo.com/en/terms) and
  [free tier limits](https://open-meteo.com/en/pricing). Personal home use
  qualifies. Exclude commercial products, advertising, subscriptions and
  promotional signage. The project's MIT license and open data rights do
  not grant commercial API access. Recheck terms before release or changing
  distribution. Paid endpoints and keys require separate approval and design.
- Explain that Open-Meteo sees the appliance's public IP, submitted place
  text on Search, coordinates and zone on Test and enabled refresh, even
  with no visible Widget. Troubleshooting logs can contain coordinates
  for 90 days. No device location, inferred city, tracking or travel context.
  Keep queries, results, coordinates and request URLs out of logs, errors,
  general status, browser storage and drafts. Saved place details are
  administrator data in the DB and its sensitive backups.
- Follow the [attribution rules](https://open-meteo.com/en/licence).
  Beside results and every data display credit Open-Meteo and
  [GeoNames](https://www.geonames.org/export/),
  link [Open-Meteo](https://open-meteo.com/) and
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), and identify
  formatting, rounding and conversion. Use no-referrer links in remote
  controls. For inert preview, local kiosk and output print the URLs
  in place without navigation. Use the compact credit below. Never crop
  it or leave it fixed behind the moving saver. No third-party assets.

## Two exact operations

Extend the built-in kind checks in `connections/records.py`, destination,
fetch and response handling with Weather. Public 443, Anonymous only.
Require [outbound authority](connections.md#outbound-authority) unchanged
for **both** hosts, including all-answer checks, pinned verified TLS,
one GET, no redirects, cookies, credentials, proxy or implicit retries,
identity JSON, 1 MiB strict parser and ten-second watchdog. Encode typed
parameters once. Never accept a URL, provider link, arbitrary field list
or private grant. Keep GitLab behavior isolated.

### Search and selection

1. **Find places** alone sends the trimmed name or postal code (2–80
   Unicode code points, reject controls and bidi overrides) to
   [geocoding-api.open-meteo.com](https://open-meteo.com/en/docs/geocoding-api)
   at `/v1/search` with `name`, `count=5`, `format=json`, `language=en`.
   No typeahead. Offer city plus country or region to refine. Require a JSON
   object. Absent results or [] means no matches unless an error is reported.
   Reject nonarrays, more than five, error bodies or malformed rows.
2. Keep provider order. Require distinct positive signed 64-bit integer IDs,
   name, two-letter ASCII country code, optional admin1, finite numeric
   latitude −90…90 and longitude −180…180, and a resolvable IANA timezone.
   Bound each label and zone to 128 UTF-8 bytes, trim, reject empty or
   control/bidi override text, isolate as plain text. Reject booleans as
   numbers throughout. Round coordinates to five decimals, ties away
   from zero. Show name, region when present, country code, zone, coordinates
   and ID. Require explicit selection even for one match.
3. Bind each normalized option to the initiating login/local visit, form,
   saved instance and revision if editing, with a web-signed choice valid
   15 minutes. Check signature, scope, expiry and schema on Test and Save.
   Permit unchanged saved place by exact current binding without a search.
   Keep the old selection until explicit **Change place**, then clear it.
   Editing search text invalidates pending results and proposed selection.
   Never fall back to the prior place on submission. Invalid, missing or
   expired choice gives **Choose a place again**. Zero results invites
   refinement. Transport failure offers another explicit search.
4. Save the selected tuple, existing Source name, enabled intent (default
   on), fixed provider binding and interval in one revision-checked write.
   This tuple alone determines the forecast target and local day. Never
   re-geocode, substitute a model grid point or trust a browser timezone.

### Forecast and normalization

Use [api.open-meteo.com/v1/forecast](https://open-meteo.com/en/docs)
with saved or explicitly selected latitude, longitude and timezone,
`temperature_unit=celsius`, `timeformat=unixtime`, `forecast_days=2`,
`current=temperature_2m,weather_code,relative_humidity_2m` and
`daily=temperature_2m_max,temperature_2m_min,weather_code`.
Default model, no additional reads. Keep one normalized observation.

- Require one object, no error, integer `utc_offset_seconds` within ±14 h,
  current object and integer Unix seconds within −30 to +5 minutes of
  receipt UTC. Require finite current temperature in −100…70 °C. Check
  declared units for supplied values (`unixtime`, `°C`, `wmo code` and `%`).
  Wrong types, units, nonfinite or out-of-range values and malformed
  structures reject the whole observation. Ignore unrelated metadata.
- Missing/null current code gives **Conditions unknown**. Map the documented
  integer codes to local text and matching bundled monochrome symbols.
  0 Clear, 1 Mainly clear, 2 Partly cloudy, 3 Overcast, 45/48 Fog,
  51/53/55 Drizzle, 56/57 Freezing drizzle, 61/63/65 Rain, 66/67 Freezing
  rain, 71/73/75/77 Snow, 80–82 Showers, 85/86 Snow showers, 95/96/99
  Thunderstorm. Unknown integers use unknown text without icon. Humidity
  is optional, integer 0–100. Omit missing/null humidity.
- Missing/null daily block means no forecast. Otherwise require two
  consecutive daily timestamps. Recover **date labels** by adding the
  response's fixed offset to each Unix second then taking its UTC date.
  Require shifted midnight and first date equal to the Source-local day
  at request start or receipt. Open-Meteo uses the request offset across
  DST boundaries, so these are model days, potentially shifted an hour
  from civil-day aggregates. Do not relabel by converting the second
  midnight through a new offset. At every use select only the row matching
  today's date in the saved IANA zone at current UTC, including rollover
  during an outage. No matching date means omit the forecast.
- Supplied daily value arrays must have two entries. Missing/null highs
  or lows omit that day's pair. Apply current temperature bounds and
  reject inverted pairs. Daily code describes the day's weather, separate
  from current conditions. Use the same mapping, omit unknown daily code.
  Never splice fields from an older response. Surface omissions in Test
  and Source details. Celsius default or Fahrenheit (`C × 9/5 + 32`),
  round only at display to whole degrees, decimal halves away from zero,
  normalize negative zero. Label both extremes and units. No other units.

## Authorization and lifecycle

Use [connection controls](connections.md#control-and-disclosure) including
transport restrictions, CSRF, visit checks and no-store for Weather
management, Search, Test and preview reads. Extend the existing typed
runtime IPC and single Test slot to return up to five choices or a
normalized **Test only** sample. Keep packets including envelope ≤16 KiB.
Bind requests and consumption to the exact operation, initiating authority,
handle and saved revision. Recheck on completion. Retain one-second Test
polling, cancel on edit, navigation, visit loss or three seconds without
polling, consume once within 30 seconds. Busy refuses immediately. No
saved health or cache mutation. Test is optional even offline. Disabled
records can be tested explicitly. Restore review blocks Search on that
record, Test, Retry and reads until explicit confirmed Save. If selected,
switch the show away and detach saver use first, then review and reselect.

- Reuse the 32-connection inventory, two saved slots and
  [runtime owner](connections.md#runtime-ownership). Extend `cache.Entry`
  and `Placement` with the typed value in place of the issue number.
  One RAM entry per enabled reviewed Source revision, irrespective of
  consumers. Interval I is 15, 30 or 60 minutes, default 15. First due
  immediately, then I after success. Fresh until I or a subsequent failure,
  stale until **exactly 3I** then discard. Age by monotonic receipt time.
  Display last success in application time and the next eligible attempt.
- Apply [failure policy](connections.md#time-and-publication) including
  transient parse failures, exponential backoff and manual Retry minimum.
  HTTP 400 on forecast means rejected location/settings, clear immediately,
  advise checking the place. Never infer invalid location from a timeout.
  Hard failures suspend until repair or Retry. Honor 429/503 Retry-After
  across Weather requests to that host including Test and new revisions.
- Free limits per IP/application are 600/min, 5,000/h, 10,000/day and
  300,000/month. Routine maximum here is 3,072/day. In runtime RAM admit
  at most 60/min and 250/h combined Weather starts in rolling windows,
  including Search, Test, retries and cancellations. Reserve the last
  10/min and 50/h for saved work. Refuse interactive excess with wait time,
  defer due work to eligibility without spinning or extending freshness.
  No guarantee across restarts, shared addresses or installations.
- Preserve final DB and awake epoch checks, cancellation and reaping.
  Sleep cancels attempts and closes admission, retains aging cache.
  Wake schedules overdue work once. Restart cold. Pause and setup alone
  allow refresh. Both restores retain settings and references but rotate
  revisions and require review. No durable samples, new secrets or worker.

## Authoring journey

1. **Sources → Add connection → Weather** or **Add Widget → Weather**.
   Immediately show a clearly fictional **Sample** card on Widget choice.
   Offer saved enabled reviewed Weather Sources and **Add Weather Source**.
   Acknowledge the draft before leaving, return to its Scene and slot by
   identity, never overwrite a concurrent change. Use the same scoped
   [connection form](../ui-design.md#connection-management) from either
   entry. Show saved state separately from proposals. Keep errors beside
   fields, focus the first invalid input, preserve edits and dirty return.
2. Name, acknowledge disclosure, find and choose a place, choose interval
   and enabled state. Update the sample location immediately. **Test**
   shows progress, Cancel and either test-only Weather or actionable
   failure. **Save connection** persists separately and starts eligible
   refresh even if the draft is discarded. Return with the Source selected
   if eligible. Editing shared settings lists affected shows and saver,
   requires confirmation of changes and invalidates earlier reviews.
   Selected show or saver permits rename only. Switch away or create a
   separate Source to change target. Block deletion with links to detach
   Widgets and saver. Draft-only references warn and require repair.
3. Store Source instance and revision in draft bindings. Save an ordinary
   Weather Widget referencing the Source, with °C/°F, **Place**, **Icon**,
   **Today** (all on) and **Humidity** (off). Always request current
   temperature and condition. No fit control. Use text panel opacity.
   Choices repaint locally without changing the Source or other Widgets.
   Use [whole-frame fitting](../ui-design.md#whole-frame-preview) and
   ordinary draft autosave. One local sample read on saved Source selection,
   resume or **Refresh preview**. No preview polling or upstream read.
4. Label Fresh, Stale with last success, or Unavailable with reason and
   link to Sources. Never substitute sample for a failed read. Expire the
   page-local snapshot with its remaining lifetime, age to stale at I,
   recompute date at rollover. Distinguish invalid binding from no cache.
   Cancel and increment a generation on every change including fields,
   target, selection, draft, visit and exit. Accept only the latest request
   for that generation and exact binding, even A → B → A. Repaint retained
   eligible data, replace a still-needed pending local read. Clear obsolete
   warnings, choices and test samples on invalidation.
5. **Review** the acknowledged graph. Sample every Weather layer at the
   target with the same local-only rule. Show place, units, missing fields,
   stale or unavailable state and fit warnings beside Scene and layer,
   link back and mark other sizes unchecked. **Save inactive** consumes
   the draft. Require enabled reviewed bindings at Save and separate
   signed **Show on frame** confirmation, with current → proposed summary.
   Reject changed bindings. Allow cache outages with explicit warning,
   including possible saver for Weather alone. Keep every other activation
   check, setup hold, Sleep and observed playback distinct.

## Shared Weather card

Take the current-first hierarchy and optional daily row from
[Home Assistant](https://www.home-assistant.io/dashboards/weather-forecast/),
the glanceable high/low from [Screenly](https://www.screenly.io/apps/weather/)
and optional ambient information from
[Nest Photo Frame](https://support.google.com/googlehome/answer/9136992?hl=en).
Follow [TV typography guidance](https://developer.android.com/design/ui/tv/guides/styles/typography)
with strong digits and short labels. Use no charts, scrolling or animated
icons. These illustrative wireframes share the credit block marked *.

```text
Wide                                      Narrow
Berlin, DE            Today · 29 Dec      Berlin, DE
[cloud] 8°C           Rain                8°C
Overcast              H 9°C  L 6°C        Overcast
Humidity 70%                              Stale
*                                         *

* open-meteo.com · GeoNames · adapted
  creativecommons.org/licenses/by/4.0/

Moving group
       17:08
 Tuesday 29 December 2026
 Berlin, DE   8°C   Overcast
 Today · 29 Dec   H 9°C  L 6°C
 *
```

- Extend `SceneLayout.paint` and shared text measurement for preview and
  trusted output. One trusted layer, no still slots. Use #322 inset,
  line height, ink containment, contrast and grapheme rules. At mapped
  width ≥ twice height use two columns (equal halves, current left,
  forecast right) when forecast present. Otherwise stack. Credit spans
  full width below. Without forecast use the full width for current.
  Use place name and country, current icon beside
  temperature, condition below, then humidity. Today shows Source-local
  day and English short month, daily condition and paired high/low.
- Start temperature at 6% of target short side and secondary text at 3%.
  Shrink together one CSS pixel per step down to 4% and 2% respectively
  (round up). Measure actual ink, allow credit breaks at URL separators.
  If still too large remove humidity, daily condition, whole daily row,
  icon, place then current condition in order, retrying sizes each time.
  Allow single-line grapheme ellipsis on place before dropping it.
  Keep temperature with unit, full credit and **Stale** when applicable.
  If these cannot fit, or a higher configured rectangle intersects credit,
  omit the layer. Explain omissions and offer resize or reorder in preview
  and Review. Never shrink to phone CSS size before measuring.
- Use the existing trusted controller to apply bounded, data-only changes
  to the exact document and placement. No provider authority in Canvas.
  Poll the local reader every second while visible, including absent
  Weather slots in surviving Scenes. Check authority again before paint.
  Pass conservative remaining freshness and expiry, deduct delivery time,
  mark stale at I and hide locally at 3I or on lost authority. For both
  Widget and saver, replace deadlines on every new successful receipt,
  even for identical observations. Bind timers and updates to the current
  document, consumer binding generation and monotonic receipt identity.
  Reject superseded timers and replies. Repaint only when state, value,
  date or layout changes. Preserve controller acknowledgment,
  cancellation, video coverage checks **before** reveal and verified
  retirement. No media reload, dwell restart, history write or new draw.
- Missing Weather is a failed layer. With no visible survivor follow
  [bounded progression](rich-scenes.md#degradation-and-exposure).
  For static protection use one conservative Weather key across places
  and values. Start at first publication, carry through refresh, temporary
  loss and reappearance until successful Scene replacement without it
  or ordinary #115 reset. Include it in guarded comparison, even covered.
  History retains configuration identity only for Weather. Exact held
  restore requires any previously painted Weather to be eligible again,
  using current data. Never replay expired observations.

## Utility presentation

**Display → Utility screensaver → Weather** defaults to Off. Select one
enabled reviewed Weather Source and °C or °F. Preview the moving group
with a local snapshot. Confirm and **Save screensaver** separately from
power policy. Explain immediate effect on a visible saver and that Off
leaves clock/date and Source refresh intact. Bind by Source identity
with a restrictive reference, revision-check settings and Source under
the writer. Turning off or switching detaches the old dependency.
Apply [selected graph protection](rich-scenes.md#selected-graph-protection)
to saver use too. Rename refreshes the binding and invalidates old data.
On removal races, restore review, disable or invalid configuration fail
closed to clock/date. No automatic substitution.

Extend the bundled `graphics/chromium/_utility.py` document through its
existing controller with the same local reader, formatter and fit logic.
Keep its hash CSP, no external loads. Stack Weather below the unchanged
application-zone clock and date. Use default fields, muted like the clock.
Reserve at most 60% of viewport width and 40% of height for Weather,
reduce to remaining space inside the 7% inset. Keep at least 10% of each
viewport axis free for travel inside that inset. Drop Weather first if
necessary. Keep the 256-second loop and phase through updates, moving
credit too. Missing or expired clears only Weather. Eligible stale shows
Stale. Recovery or settings changes update in place by next local poll.
Never wait on Weather for readiness or change the saver generation for it.

Preserve [#115 transitions](runtime-and-scheduling.md#static-content-protection-and-utility-screensaver-115).
Idle stays black. Static expiry, Pause, deliberate Activity, navigation
and unavailable playback recovery keep existing semantics. Weather
arrival alone never simulates Activity. Retire presentation and silence
audio before panel sleep. On authorized wake re-evaluate selection and
cache. No late paint from the old document, power action or second timer
for static protection.

## Implementation acceptance

Use controlled responses, injected clocks and barriers at existing seams.
Optional public smoke reads cannot replace these cases.

1. Return Berlin DE and US. Verify no preselection, choose US, inspect
   exact encoded requests, persisted tuple and reuse. Reject forged,
   expired and cross-visit choices, malformed zone and old revision.
   Exercise no matches, cancellation, busy, blocked destination and
   redirect on both operations through the V1.3 adapter. Check privacy,
   restored review and deletion guards, including a concurrent saver Save.
2. With appliance UTC and New York selected, use fixed −04:00 daily rows
   for 31 Oct and 1 Nov 2026. At 03:59 UTC Nov 1 select Oct 31, at
   04:00 select Nov 1, keep Nov 1 through the repeated hour. Use a
   fresh fixture near each boundary. Verify −2.5°C → −3°C and 28°F,
   high/low, unknown code, omitted humidity and missing daily data.
   Reject swapped extremes, wrong units and mismatched arrays.
3. At I=15 min inject malformed JSON then 429 with Retry-After. Check
   exact attempt times, stale immediately, expiry at 45 min even through
   Sleep, one overdue wake attempt after embargo and automatic recovery.
   With I=60 min, Retry at +1 min returning the identical model sample.
   Hold further results. In both Widget and saver verify fresh at +60,
   stale at +61, visible at +180 and gone at +181 minutes from first
   receipt. Old timers must have no effect. Contrast immediate refusal. Verify quota admission and
   cancellation on edit, restore, shutdown and scheduled Sleep.
4. In real software Chromium show photo + Weather. Delay A across B and
   A again, change units and target, reject late success and failure.
   Compare preview and output at 1920×1080, portrait and a minimum box
   over light and dark imagery. Inspect credit, long accented names,
   omission warnings and contrast. Refresh, expire and recover in place.
   Assert same photo, dwell, history and original static cutoff. Exercise
   last-layer loss and late update after retirement.
5. Share one Source across two Widgets and saver. Count one scheduled
   GET per due interval across transitions. Observe missing, stale,
   expired, recovered and Off during movement. Check extrema and reflow,
   offline clock rollover, paused expiry, Activity, Sleep silence and
   wake. Verify no panel requests from the saver or playback resurrection.
6. Run [rendered journeys](../development.md#rendered-journey-checks)
   at 1366×768 desktop, 320×680 phone and 1920×1080 local setup.
   Exercise both entries, keyboard correction, touch, themes, dirty
   return, Test without persistence, conflict, inactive Save, Show and
   local Return. Inspect captures and interactions against stored and
   observed state. Include migration from existing shows with saver Off,
   both restore paths, operator guidance and Unreleased notes.
   Distinguish simulated setup from physical evidence. Target a short
   viewing-distance and movement check on the existing Pi/1080p setup
   when available. No repeat codec, panel or 4K campaign or new hardware
   claims for this overlay.
