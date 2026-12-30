# Weather and the utility screensaver · V1.4

Owner-approved [#312](https://github.com/stef-k/PostcardScene/issues/312) contract
against `fa05308fc77721080d7feca0dc3966dd724b01fb`.
Independent design review passed at `b460c7808ef3cf10a10d09d340b2511a25e5a5bc`.
Inherit [Connections](connections.md), [Rich Scenes](rich-scenes.md),
[setup and editing](../ui-design.md#rich-scenes-workflow) and
[utility presentation](rendering.md#system-utility-presentation-115).
Only the following Weather-specific extensions are in scope.

## Provider decision

Use two independently operated worldwide forecasts for personal,
noncommercial installations (29 Dec 2026). Keep a closed list of one
to four qualified services. Each addition requires the same evidence
and an exact built-in operation. No regional services or plugin framework.
Consume hosted JSON only. Server licenses, data reuse and free hosting
are separate decisions. Neither accuracy nor uptime is guaranteed.
Current means a model estimate, never a station report or safety warning.

- **Open-Meteo** by default. [AGPLv3 server](https://github.com/open-meteo/open-meteo/blob/main/LICENSE),
  [CC BY 4.0 data](https://open-meteo.com/en/licence),
  [free without registration or key](https://open-meteo.com/) for eligible
  use. [Global models and regional refinements](https://open-meteo.com/en/docs)
  supply 15-minute current estimates and daily rows. Also supplies Search.
- **Pirate Weather** optional as primary or backup. [AGPLv3 server](https://github.com/Pirate-Weather/pirate-weather-code),
  [worldwide current and daily, free reuse including commercial and
  10,000 calls/month](https://pirateweather.net/). Public agency inputs,
  [mixed sources](https://docs.pirateweather.net/en/latest/DataSources/),
  no assumption of a single open license for all raw grids. Requires
  registration, free plan and personal key. No paid plans, pooled project
  key or quota circumvention. Its separate gateway and servers can survive
  an Open-Meteo outage. Both draw on NOAA GFS and ECMWF, so upstream
  delays can correlate. Neither solves local network loss. Search remains
  a single dependency only for choosing a new place.
- **Exclude MET Norway** despite [global coverage](https://api.met.no/doc/locationforecast/datamodel),
  free keyless CC BY 4.0 series suitable for deriving current and local
  daily values, and [FORTI backend](https://api.met.no/blog/2020-06-12-locfc2)
  ([Apache 2.0](https://github.com/metno/forti), excluding batch generation).
  Its [terms](https://api.met.no/doc/TermsOfService) require redirect and
  gzip support incompatible with V1.3. Identification, four-decimal
  truncation, Expires, conditional reads and aggregate traffic limits
  would also apply. Do not relax transport for it.
- **Exclude OpenWeather**. [One Call](https://openweathermap.org/guide)
  offers a global service with a free allowance and metered overage.
  Could not verify an open-source license for that server. A free tier
  or open client is insufficient.

### Permission, disclosure and credit

- Before Search, Open-Meteo Test or Save require acknowledgment of
  [terms and privacy](https://open-meteo.com/en/terms) and
  [free tier limits](https://open-meteo.com/en/pricing). Personal home use
  qualifies. Exclude commercial products, advertising, subscriptions and
  promotional signage. The project's MIT license and open data rights do
  not grant commercial API access. Recheck terms before release or changing
  distribution. Paid endpoints and Open-Meteo keys are outside scope.
- Explain that Open-Meteo sees the appliance's public IP, submitted place
  text on Search, coordinates and zone on Test and enabled refresh, even
  with no visible Widget. Troubleshooting logs can contain coordinates
  for 90 days. No device location, inferred city, tracking or travel context.
  Keep queries, results, coordinates and request URLs out of logs, errors,
  general status, browser storage and drafts. Saved place details are
  administrator data in the DB and its sensitive backups.
- Separately acknowledge each forecast destination before Test or Save,
  even as backup. Bind consent to operation scope, provider, place,
  role and disclosure version. Show the proposed order and explain
  automatic fallback and recovery even off screen. Reconfirm changes
  and restored settings. Search consent covers only Open-Meteo Search.
  Pirate Weather receives IP, key and coordinates, never query text or
  zone. Explain [account and usage logging, location, analytics and
  service providers](https://github.com/Pirate-Weather/pirateweather/blob/main/docs/Apiable/ApiablePrivacy.md)
  and [adult account and terms](https://github.com/Pirate-Weather/pirateweather/blob/main/docs/Apiable/ApiableTerms.md).
  No outbound calls for unchecked destinations.
- Credit Search as Open-Meteo / [GeoNames](https://www.geonames.org/export/).
  Keep that place credit when showing a searched name. Beside every
  observation identify its actual supplier with [Open-Meteo](https://open-meteo.com/)
  or [Pirate Weather](https://pirateweather.net/) and mark adaptations
  (rounding, mapping and units). Include [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
  for Open-Meteo data. For Pirate Weather add its linked model credits
  (Data Sources above) and list NOAA, ECMWF, ECCC, DWD and FMI in Source
  details as possible inputs. Use no-referrer links in remote controls.
  Print URLs on inert preview, kiosk and output, distinguishing place
  from forecast. Never crop credit or leave it fixed behind the moving
  saver. No third-party assets.

## Permitted operations

Extend the built-in kind checks in `connections/records.py`, destination,
fetch and response handling with Weather. Public HTTPS 443 only.
Require [outbound authority](connections.md#outbound-authority) unchanged
for every host, including all-answer checks, pinned verified TLS,
one GET, no redirects, cookies, proxy or implicit retries,
identity JSON, 1 MiB strict parser and ten-second watchdog. Encode typed
parameters once. Never accept a URL, provider link, arbitrary field list
or private grant. Use V1.3 JSON, identity and close headers, fixed
`User-Agent: PostcardScene/<application-version>`, anonymous except
for the one Pirate header below. Keep GitLab behavior isolated.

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
   on), ordered authorizations, credential if needed and interval in one revision-checked write.
   This tuple alone determines the forecast target and local day. Never
   re-geocode, substitute a model grid point or trust a browser timezone.

### Open-Meteo forecast and shared normalization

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

### Pirate Weather forecast

Use the [documented header alternative](https://docs.pirateweather.net/en/latest/API/)
on `api.pirateweather.net` only. GET `/forecast/placeholder/{lat},{lon}`
with the same signed decimal degrees (five places, ASCII minus if negative),
literal dummy segment, `units=si`, `blocks=currently,daily,flags` and
`daily_indices=0,1`. Only `apikey` carries the secret, never the URL.
No city lookup or alternate authentication on failure.

- Require one non-error object with numeric latitude and longitude matching
  the request within 0.00005° per axis (decimal comparison, [four-place
  echo](https://github.com/Pirate-Weather/pirate-weather-code/blob/09323c5c4323bb54467191b5de79c7898bce0621/API/responseLocal.py#L1385-L1386)).
  Never persist the echo. Require `flags.units=si`, resolvable IANA
  `timezone`, and [currently](https://docs.pirateweather.net/en/latest/API/data-blocks/)
  object. Apply the same Unix time window to `time`, Celsius bounds
  to `temperature` and shared display conversion. Optional finite
  `humidity` in 0…1 becomes percent, round halves up. Map `clear-day`
  and `clear-night` to Clear, both `partly-cloudy-*` day/night variants
  to Partly cloudy, `cloudy` to Overcast. Map rain, snow, thunderstorm,
  fog, wind and sleet literally. Use local text and symbols only. Unknown
  or absent icon follows unknown code rules. Ignore summaries and URLs.
- Neither supplier needs client aggregation. For non-null `daily` require
  entries in its `data` array, both objects. Require integer Unix `time`
  at consecutive midnights in the returned zone. Check both boundaries
  against saved-zone midnights, first date at request or receipt.
  If civil dates or boundaries disagree omit daily and explain, never shift
  or replace the place. Use `temperatureMax` and `temperatureMin` with
  the same bounds, pair and missing rules. Omit Pirate daily condition
  because its summary period can differ from midnight-to-midnight.
  Treat Pirate numeric −999 as missing for optional humidity and
  extrema only. Apply shared type and structural rejection throughout.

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

Reuse [V1.3 credential handling](connections.md#records-and-mutations)
including protected POST, token bounds, one sealed envelope, private
handoff and redaction. For Weather authenticate the canonical compact
JSON array of instance, "weather", "public", "https://api.pirateweather.net:443",
"forecast", latitude and longitude as fixed decimal strings, saved zone,
ordered provider IDs and "apikey" (version 1 envelope). Keep only on
identical binding, otherwise require re-entry. Removing Pirate clears
the envelope atomically. Restore and key reset require review and key
re-entry for affected Sources. Never open or forward a key for Search
or Open-Meteo. Never put credentials in drafts or Test replies.

- Reuse the 32-connection inventory, two saved slots and
  [runtime owner](connections.md#runtime-ownership). Extend `cache.Entry`
  and `Placement` with the typed value in place of the issue number.
  One RAM entry per enabled reviewed Source revision, irrespective of
  consumers. Interval I is 15, 30 or 60 minutes, default 15. First due
  immediately, then I after success. Fresh until I or a subsequent failure,
  stale until **exactly 3I** then discard. Age by monotonic receipt time.
  Display last success in application time and the next eligible attempt.
- Preserve final DB and awake epoch checks, cancellation and reaping.
  Sleep cancels attempts and closes admission, retains aging cache.
  Wake schedules overdue work once. Restart cold. Pause and setup alone
  allow refresh. Both restores retain settings and references but rotate
  revisions and require review. No durable samples, additional key store or worker.

### Ordered fallback

1. Save one primary and zero to three distinct enabled backups in preference
   order, restricted to qualified IDs. Default Open-Meteo alone. Reject
   duplicates, unknown IDs and missing consent or credentials. Test only
   the explicitly selected member once. Never fail over Search or Test.
2. On each due round scan in order, skipping suspended, cooling or
   quota-blocked members. Attempt each eligible member at most once,
   sequentially. Stop on first valid observation, including partial
   optional fields. Release and reap before the next dispatch through
   the same scheduler. One active round per Source, no hedging, sleeps
   or nested retries. Recheck authority and budgets before each leg.
   Bind publication and cancellation also to round, member and attempt.
3. Apply [V1.3 failures](connections.md#time-and-publication) per member.
   Timeout, network/DNS loss, 429, 5xx or malformed response advance
   immediately to the next eligible member. Maintain separate exponential
   backoff per member, reset only by that member's success. Forecast 400
   (check place/settings), 401/403 (access refused, check key or terms),
   redirect, TLS or destination refusal and other hard HTTP failures
   suspend that member until explicit Retry or edit. Withdraw its data
   immediately and continue only to independently authorized members.
   Never infer bad location from outage. Invalid Source authority,
   configuration, failed decryption or uncertain cleanup stops the whole
   round, blocks use and requires repair. Cancellation never triggers fallback.
4. Atomically replace the complete observation, supplier, credit and
   deadlines on success. Never fill gaps from another read. After backup
   success hold all higher preferences out for **2I from first takeover**
   or longer server/backoff delay. Do not slide this hold on routine
   backup refreshes. At the first due round after the hold try higher
   preferences in order. Failed probe followed by backup success starts
   a new hold. A newly lower supplier starts its own hold. If the backup
   fails during hold, finish the ordered scan, respect existing holds.
   No background probes. Only successful validated reads renew lifetime,
   including identical values within the timestamp window.
5. Without success retain only still-authorized last-good data, stale
   after failure, with original credit and unchanged 3I cutoff. Otherwise
   show Unavailable. Schedule at the earliest remaining eligibility,
   or await repair when all suspended. Manual Retry coalesces, lifts
   member suspension and bypasses exponential backoff only. Respect
   holds, quota and server delays. Start a manual round at least one
   minute after the revision's last saved dispatch. Distinct legs of
   one round may follow immediately.
   Edits including reorder and rename invalidate the entire revision.

### Admission limits

- Retain rolling RAM caps of 60/min and 250/h combined Weather starts,
  reserving the last 10/min and 50/h for saved work. Count every dispatch
  including Search, Test, probes and cancellations. Open-Meteo free limits
  are 600/min, 5,000/h, 10,000/day and 300,000/month. Routine maximum
  3,072/day. Respect longer valid Retry-After on 429/503 host-wide across
  all operations and revisions. Apply at least one minute host cooldown
  on 429. Charge observed limits even on Test or supersession without
  publishing obsolete observations or health.
- Additionally serialize Pirate starts across the appliance, at most
  12/rolling hour (8,928 per 31 days), last two reserved for saved work.
  Warn when configured demand exceeds 12/h even counting backups.
  On [monthly quota](https://docs.pirateweather.net/en/latest/API/alerts-flags-errors/)
  exhaustion (429 or RateLimit-Remaining zero) block Pirate appliance-wide
  through RateLimit-Reset (positive decimal seconds from receipt, otherwise
  31 days), respecting longer Retry-After. Accept a valid final 200.
  Use monotonic deadlines, saturate on overflow. Never rotate accounts.
  Refuse interactive excess with wait time, defer saved work without
  spinning or extending freshness. Retain oldest-due fairness. Local
  counts cannot guarantee shared IP/account usage or survive restart.
  Require the free plan, explain external usage and upstream refusal.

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
   and enabled state. Show **Primary** and **Backup** (Off by default),
   only the other provider as backup at launch. Show free plan sign-up,
   protected key field and Keep/Replace when Pirate is selected. Name
   each destination at consent and Test. Update the sample location
   immediately. **Test**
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
4. Show actual supplier and **Using backup** when applicable in Sources,
   preview and Review. Source details show each provider's last result,
   fixed reason, next eligible time or repair, separately from data age.
   Use supplier credit plus “Backup” on the card and moving group.
   Label Fresh, Stale with last success, or Unavailable with reason and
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
  Keep temperature with unit, full supplier credit including backup
  status and **Stale** when applicable.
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
   redirect on all three operations through the V1.3 adapter. Check privacy,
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

### Additional checks for provider choice

Extend the preceding cases with controlled peers and a recorded request
sequence. Use the original timing cases with backup Off.

- Prove no backup traffic on primary success, missing optional humidity,
  unchecked consent or primary-only Test. Reverse preference. Inspect
  actual path, parameters and header isolation, including blocked TLS,
  redirect, restore, replacement and cancellation. Verify a Pirate key
  sentinel reaches only its intended header. Before shipping Pirate
  confirm header-only authentication, response framing, units and free
  plan limits with an authorized account. Never silently use URL keys.
- At I=15 let primary time out then Pirate succeed at minute zero.
  Observe exactly Pirate at +15, primary first at +30. Fail that probe,
  recover via Pirate, then succeed on primary at +60 without a backup
  GET. Check both Widgets and moving saver share one sequence. Verify
  supplier, credit, age, omissions and backup label switch together.
- Repeat New York rollover with Pirate local midnights, SI 10°C → 50°F,
  humidity 0.705 → 71%, mismatched zone boundaries and inverted extrema.
  Send 40.71283,−74.00602 unchanged, accept a 40.7128,−74.0060 echo,
  reject 40.7130,−74.0060. Verify no new Search or mixed fields.
  Hold a superseded result across reorder and Sleep. Reject late status,
  pixels and deadline renewal. Fail every eligible member transiently
  through 3I and observe disappearance, offline clock and later recovery.
- Exercise 401 withdrawal and suspension, 429 reset longer than hold,
  last allowed 200, manual Retry, Test and a second Source during embargo.
  Assert exact host counts, admission after reset, and no authority leak
  or retry loop with no eligible provider.
