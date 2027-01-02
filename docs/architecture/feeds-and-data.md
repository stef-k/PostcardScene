# Headlines and mapped values · V1.6

[Architecture](../architecture.md#architecture-map) · [#314](https://github.com/stef-k/PostcardScene/issues/314) · [V1](../roadmap.md#rich-scenes--v1)

This contract governs feed and mapped JSON Sources, Rich Scene panels and
utility screensaver rows.

## What appears on the frame

Paste a feed URL and check the headlines. Or open a small JSON endpoint,
pick a field by name and see exactly how it will look. Save each Source
once. Put a changing headline beside a photo and a labelled exchange rate.
At night let the moving clock share the same rate. If the service goes
away, keep a clearly stale rate briefly, then let the clock stand alone.

Use two built-in Source kinds, `feed` and `mapped_json`, each owning one
[Connection](connections.md). Add Headlines and Mapped value as closed
data variants of the trusted text panel renderer. Keep literal panels
source-free. No article reader, feed discovery, images, scraping, trading
service, transformations, templates, tables, history, charts or plugins.
A supplied change percentage is useful directly. Computing one needs
another observation and time semantics. Defer that and arbitrary groupings.
Leave web/map isolation (#318) and media selection (#209) alone.

## Setup and preview

Use [Connection management](../ui-design.md#connection-management)
including secure transport, cancellation, dirty return, focused errors and
separate saved health. Start with Public, enabled, anonymous and 15 minutes.
Suggest an editable name and mandatory plain credit from hostname on paste.
Confirm permission to display these public fields and adequacy of the credit
before Save. Use another endpoint if terms require links, logos or more.
Explain address, query, key disclosure and quota including off-screen reads.
Show “Choose up to two feeds per panel” before the first feed selection.
The limit keeps the wait between headlines from each publisher short.

```text
Sources / Add / News feed
Feed URL [https://feeds.bbci.co.uk/news/rss.xml]   Name [BBC]
Credit [BBC News]   Refresh [15 min]   Age [7 days]   Titles [5]
[Test and preview]  Test only · 5 eligible · 2 too old
1  …headline…     Published …          [Save Source] [Cancel]

Sources / Add / Mapped JSON
Endpoint [https://api.frankfurter.dev/v1/latest?base=EUR&symbols=USD]
Name [Euro rates]   Credit [Frankfurter]   Access [Anonymous ▾]
[Test and inspect]   rates › USD   Number   [Select]
Label [1 EUR]   Format [Number ▾]   Decimals [4]   Unit [USD]
Preview from test   1 EUR   1.0585 USD   Frankfurter
[Add field] [Save Source]     Saved separately from this presentation

Presentations / Scene / Add content
Headlines     [BBC] [+ second feed] [Move up]    [Next sample]
Mapped value  [Euro rates] [1 EUR ▾]             Opacity [85%]
[Whole frame] [Refresh preview]   Stale · Last checked … [Open Source]
[Review] [Save inactive]                         [Show on frame]

Display / Screensaver
1 Clock   2 Headlines · BBC   3 Mapped value · Euro rates / 1 EUR
[Add component] [Move up] [Remove] [Preview] [Save]
```

- Expose Network, Refresh and Enabled under shared settings. Test makes
  one explicit isolated read through the shared interactive handle,
  including when disabled. Show Waiting or Testing and Cancel. No cache write or saved health
  change. Poll and consume under #311's login, visit and handle limits.
  Never start on typing, inspection, mapping changes, repaint or Save.
- On JSON Test show a bounded field tree in response order with types
  and zero-based row numbers. Show values only for explicitly selected
  fields in the local test preview. Use an ephemeral sanitized candidate
  list in page memory, clear on exit, authority loss or new Test. Changing
  target, network or credentials also clears it and cancels pending work.
  Formatting changes reuse it. Ignore superseded results even after A→B→A.
  Retain no test data in forms submitted for Save.
- Test is optional for feeds and existing mappings. New fields and path
  repairs use the picker. Save validates typed configuration independently
  even offline, never treats a sample as authority. Mark Unverified until
  saved refresh. Permit reviewed restore Save with retained paths before
  testing. Offer **Inspect again → Replace field** beside a failed mapping,
  showing old path, expected type and affected uses. Preserve other edits.
- Follow [Weather authoring](weather.md#authoring-journey) for separate
  creation and return, local snapshot on selection, resume, explicit preview
  and Review, signed activation, local setup hold and remote isolation.
  Read once per distinct saved instance per action. Saver uses #329's
  preview lifecycle. Show sample time, stale/empty/omitted reason and
  repair beside each affected row or layer. Never imply preview is live.

## Evidence behind the choices

Public response snapshots retrieved during research, potentially intermediary
cached. Parsed in memory with Python feedparser 6.0.14 using byte streams.
Counts describe samples only. No installed appliance transport, current
news, contractual availability or live key qualification implied.

| Publisher | Observed format, entries and consequence |
| --- | --- |
| [BBC, UK](https://feeds.bbci.co.uk/news/rss.xml) | RSS 2.0, 35 English titles, text/xml |
| [Le Monde, France](https://www.lemonde.fr/rss/une.xml) | RSS 2.0, 16 French titles, accents and nonbreaking space, application/xml |
| [NHK, Japan](https://www3.nhk.or.jp/rss/news/cat0.xml) | RSS 2.0, 7 Japanese titles, weak ETag and Last-Modified |
| [Heise, Germany](https://www.heise.de/rss/heise-atom.xml) | Atom 1.0, 150 entries, HTML title type, published and updated |
| [Tagesschau, Germany](https://www.tagesschau.de/infoservices/alle-meldungen-100~atom.xml) | Atom 0.3, 40 updated-only entries. Recognized but outside V1 |

All five parsed without a bozo flag. IDs were available across these
samples. [RSS 2.0](https://www.rssboard.org/rss-specification) permits
description alone and optional dates and GUIDs. [Atom 1.0](https://www.rfc-editor.org/rfc/rfc4287)
distinguishes publication from update and supports typed text constructs.
Prefer [feedparser](https://feedparser.readthedocs.io/en/latest/) over
[atoma](https://pypi.org/project/atoma/) for one normalized entry API,
date handling, malformed input signals and alignment with #311. Neither
library grants network authority or makes markup display-safe.

| JSON evidence | Selection and implication |
| --- | --- |
| [Frankfurter](https://api.frankfurter.dev/v1/latest?base=EUR&symbols=USD) | Observed numeric `/rates/USD` and separate `/date`. Rate date can precede retrieval. |
| [Coinbase spot](https://api.coinbase.com/v2/prices/BTC-USD/spot) | Observed decimal string `/data/amount`. Offer explicit numeric display. |
| [World Bank](https://api.worldbank.org/v2/country/GR/indicator/SP.POP.TOTL?format=json&per_page=1) | Observed metadata then records. `/1/0/value` and year `/1/0/date`. A position can change meaning. |
| [Open-Meteo](https://api.open-meteo.com/v1/forecast?latitude=52.52&longitude=13.41&current=temperature_2m) | Observed `/current/temperature_2m` with sibling units and local time. Prefer Weather for forecasts and attribution. |
| API Ninjas [stock](https://api-ninjas.com/api/stockprice) and [crypto](https://api-ninjas.com/api/cryptoprice) | Documentation only. X-Api-Key, ticker or symbol query and price field. Check plan, instrument coverage and display rights. |

A stock, ETF or index quote works when a provider returns a direct
scalar for a stable instrument under these rules. No symbol lookup,
market clock, entitlement inference or real-time guarantee. A dated
key that changes daily needs remapping. Prefer a latest-value endpoint.

## One authorized request

Extend [#311 outbound authority](connections.md#outbound-authority)
and `connections/{destination,fetch,response,records}` only as follows.
Same policy for Test, Retry and refresh. Use a single GET, never a URL
passed to a parser. No pagination, redirects (even same origin), cookies,
environment credentials, proxies, secondary requests or browser network.

- Split the literal HTTPS origin using #311 syntax before URL normalization.
  Allow an optional ASCII path of slash-separated nonempty unreserved
  segments, optional trailing slash, no dot segments. Default to slash.
  Optional query is ordered unique ASCII unreserved names and nonempty
  unreserved or comma values as name=value pairs joined by &. Reject all
  other syntax including escapes, userinfo, fragments, controls, backslashes,
  duplicate names ignoring case and secret-like names below. Maximum
  2048 bytes. Reject request preparation that changes the validated target.
  No signed URLs or secrets in paths or queries. Explain before entry
  that settings and backups contain the URL. No reliable detection of
  arbitrary embedded secrets.
- Public HTTPS 443 or explicit Approved private network with exact
  kind/origin/IP host grants. Extend grant parsing with both new kinds.
  Never inherit Immich or Project issues grants. Keep the existing fresh
  complete DNS check, all-answer rejection of wrong scope, special or own
  addresses, numeric peer pin, original Host, SNI and verified TLS.
  The host grant authorizes **all permitted GET paths** at that service.
  Use only dedicated read-safe origins. No changes to other providers.
- Feeds anonymous. JSON Anonymous or X-Api-Key only. Use #311 Token
  validation, Keep/Replace/Clear, envelope and reset including auth=token.
  Bind authenticated data to instance, kind, network, grants, canonical
  origin, path, exact query and auth including header choice. Never reuse
  stored keys across targets. On change require re-entry or confirmed
  Anonymous. No query keys, OAuth, arbitrary headers or request body.
- Preserve #311 identity coding, framing, 1 MiB streamed cap, connect/idle
  3 s, 10 s end-to-end watchdog including parsing, kill and reap.
  Enforce 32 container/element levels, 20,000 nodes (count JSON keys too)
  and 256 MiB address space in these fetch children before parsing.
  Reject over-budget results as transient. Keep 16 KiB form, config,
  IPC and snapshot ceilings. Cap normalized content and Test candidates
  separately at 8 KiB compact UTF-8 each, one per reply. Validate actual
  encoded packets including envelopes before dispatch and publication.

## Disclosure and text

Narrow #311's upstream text prohibition only for reviewed display data
and the authorized Test picker. Use endpoints containing **only public
display data**, even when a key meters access. Explain that candidate
values reach the admin browser. Do not expose private account responses.
After Unicode NFKC, case folding and removing non-alphanumerics for
screening only, deny names containing password, passwd, secret, token,
apikey, authorization, credential, cookie or signature, plus exact key,
auth or sig. Omit entire matching subtrees and reject such saved paths.

Inside the fetch child reject the entire Test or saved response before
handoff if the credential appears directly in any decoded JSON key or
string, original number lexeme (before conversion), boolean or null
literal. Check even omitted fields, candidate paths and validators.
No echo may reach Test previews or candidates, saved mappings or
observations, shared cache, runtime output, logs or diagnostics.
Reject a key contained in the requested URL. These checks cannot
identify arbitrary personal information or transformed secrets.

Only normalized selected scalars, titles, credit and state reach display.
Never send raw payloads, errors, URL, validators, keys or samples to
diagnostics, status, drafts, history, browser storage or logs. Keep path
and URL details in protected Source setup only. Use typed IPC, authenticated
no-store responses and text nodes with directional isolation throughout.
Normalize display strings to NFC, collapse whitespace, trim, reject empty,
surrogates, residual controls and bidi control characters. Keep natural
RTL, combining marks and emoji. No innerHTML, active links or resource
loads. Apply the same rules to labels (40 code points), optional unit
(12) and required credit (64).

## Feed normalization

Accept 200 application/rss+xml, application/atom+xml, application/xml
or text/xml, UTF-8 only including declarations. Require well-formed RSS
2.0 with one channel or Atom 1.0 feed. Use a streaming
[XML safety check](https://docs.python.org/3/library/xml.html)
with maintained Expat, DTD, entity declarations and external resolution
forbidden, before feedparser on the same in-memory stream rewound.
Reject bozo, wrong version/root or over 500 direct items/entries.
No custom syndication parser. Ignore links as destinations, content,
summaries, authors, enclosures and images.

1. In document order use title only. Keep plain text. For HTML/XHTML
   use feedparser sanitization then a non-rendering HTML parser collecting
   visible text with tag boundaries as spaces, excluding script/style
   subtrees and attributes. Never reparse extracted text as markup.
   Skip unsafe, blank or over 256 code points. Explain skipped items.
2. Use parsed published UTC then updated UTC, never sort. Default maximum
   age 7 days, options 1, 7, 30 or Unlimited. Skip future dates, omit
   undated entries under finite limits and label them Undated otherwise.
   At age ≥ limit withdraw even between reads. Compute remaining age at
   receipt from UTC, decrease monotonically and clamp on forward clock
   corrections. Never renew publication age by revalidation.
3. Among eligible entries keep first per exact stripped parsed ID
   (Atom ID or RSS GUID), else parsed link, else normalized title.
   Namespace by Source instance and identity kind. Keep only a digest
   for comparison. Take up to N, integer 1–10 default 5. Retain dates
   and ordered titles, no link or raw ID. For usable titles skipped as
   future, keep only the earliest such UTC time, even for an empty
   selection. Refilter on read, no backfill until the next complete 200.
4. Zero entries clears previous data as a valid empty success. For a
   nonempty feed, validate titles first. If none are usable, treat the
   document as invalid. If all usable titles fail the date filter, clear
   previous data as a valid empty success even if other titles were rejected.
   Preview distinguishes no entries, missing dates, age and malformed
   titles. Offer age adjustment or check feed URL as appropriate.

## Mapping and formatting

Require 200 application/json (optional UTF-8), [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259)
object or array. Extend #311 strict duplicate, depth, trailing input and
finite checks with decimal parsing for this kind. Reject unpaired surrogates.
No implicit conversions. Walk depth first. Offer first 40 safe scalar
candidates within the packet budget, stop before overflow and indicate
truncation. Show null as unavailable, never selectable. Suggest a smaller
response if the field is outside the sample.

- Generate [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901)
  tokens from clicks, escaping ~ and / as ~0 and ~1. Persist pointer
  (≤256 UTF-8 bytes) with object/array parent kind per step. Exact keys,
  no normalization, no empty, control or bidi-control keys. Canonical
  zero-based decimal indices. No wildcards, filters or manual expressions.
  Warn that row zero follows position even after reorder. Prefer keyed
  objects. Reject container changes even for a numeric object key.
- Save 1–8 fields with distinct labels ignoring case. Default to final
  key or Field plus ordinal. Capture exact JSON string, number or boolean
  type. Strings up to 128 code points display as normalized text.
  Boolean shows Yes/No. A string matching JSON number grammar in full
  may explicitly use numeric formatting while retaining string type.
- Numbers default to two decimals. Offer 0–8 places, half-even decimal
  rounding, fixed trailing zeros, dot decimal, no grouping or negative
  zero. Limit numeric inputs to 32 significant digits and adjusted exponent
  −32…32 (zero canonicalized), reject overflow beyond 48 output characters.
  Choose Number with optional space and unit, Currency with uppercase
  three-letter code prefix and space, Percent already scaled or Fraction
  multiplied by 100, both with % suffix. No conversion. Show timestamps
  as separate mapped fields. Fresh means recently checked, never a claim
  about observation time or markets.
- On a valid response publish compatible fields together. Withdraw each
  missing, null, unsafe, oversized or incompatible field immediately with
  specific reason. No zero substitution or borrowing a previous field.
  Even all fields absent is a mapping failure with normal refresh and
  no visible values. Only invalid documents or transport failures retain
  eligible stale results. Resume automatically when fields match again.

## Shared observations

Use the [sequential Connections owner](connections.md#work-and-cancellation)
and [immutable observations](connections.md#immutable-observations) across
all consumers. Interval I is 5–1440 whole minutes. First due immediately,
then I after successful completion. Show actual age and overdue status.
Use #311 transient exponential backoff and manual Retry minimum. Additionally
hold both new kinds at that origin through valid 429/503 Retry-After
(seconds or HTTP date), including Test, Retry and edits. Apply communicated notices through
final drain even if superseded. Bound combined origin holds and cooldowns to 64,
refuse new origins while full until space returns. Restart clears RAM.
Explain quota costs and reject Test within 60 seconds of a Test start
at that origin under the same bounded accounting.

Follow [HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110)
for saved reads only. Keep single valid ETag (including weak) and/or
Last-Modified privately beside a live snapshot, ≤256 ASCII bytes each,
no controls. Ignore invalid or repeated validators. Send If-None-Match
and/or If-Modified-Since only for that same binding. Replace validators on
200. Accept bodyless 304 only for a conditional attempt with still-live
matching representation and no conflicting validator. Reuse normalized
data, refresh receipt and retain validators. Otherwise fail transiently
and clear validators for unconditional retry. Never follow Location.

For feeds the owner advances age even without viewers, during active
turns, before each due GET and at result acceptance. Use the greater of
UTC and the previous effective time plus monotonic elapsed time for the
retained observation. Latch eligibility changes across clock rollback.
Readers filter against published deadlines without changing validators. If any
retained title has aged out or the earliest skipped future date has
arrived, send the due GET without either validator. If this
happens during a conditional read, a valid 304 can renew only the
still-eligible subset. Omit both validators at the next scheduled GET.
Keep that requirement through transient failures until a valid 200
recomputes eligibility, deduplication, selection and the next future
date from the complete body. No extra timer, request or cadence change.

Store no HTTP responses. The normalized display
is an application observation, never served as an HTTP response. Schedule
origin reads by I and the shared turn rules regardless of HTTP max-age (BBC sample 2 s,
NHK 60 s). Do not use HTTP freshness as news age or polling cadence.
Reject no-store for Test without changing saved state. For saved refresh
withdraw the observation, clear validators and suspend on no-store.
Coinbase illustrates the shape only, its sampled no-store policy precludes
reuse. Require permission to retain and display observations.

Apply #311 failure table. Stale immediately after transient failure or at
I, drop at 3I or earlier deadline. Report last success, attempt, next
eligible time and actionable reason. Timeout → Retry, 429 → wait, 401/403
→ check access or Replace, redirect → supply final URL, bad certificate
→ repair host. Suspend and discard on terminal refusal. On Sleep cancel,
age and reject manual reads. Presentation and scheduled Screensaver both
admit work. Wake once when overdue. No Flask worker or Widget scheduler.

## Rendering and movement

- A Headlines placement selects one or two distinct ordered feeds.
  Interleave first A, first B, second A, second B and so on, skipping
  missing entries, no cross-publisher deduplication. Show one headline
  with its Source credit and Stale when due.
- Keep the next position per placement in runtime RAM across automatic
  visits. Start at zero and reset on selection or configuration change
  or runtime restart. On automatic departure save the last displayed
  index plus one. Leave it unchanged if nothing was shown. On entry
  wrap against the current eligible list. Advance with wrap every ten
  seconds of unpaused visible occurrence time. On updates including
  withdrawal and recovery reuse the index modulo the new count without
  restarting the tick. While empty omit the panel and hold its position.
  Preview starts at first with manual Next sample. The first-only saver
  never reads or moves the cursor.
- Mapped value takes one Source and mapping ID. Stack label, formatted
  scalar with unit, then credit and Stale when due. Repeat placements
  for more values. Each uses one of four trusted slots, zero stills.
  Use [Weather card](weather.md#shared-weather-card) secondary sizing
  (3% down to 2% of target short side), primary 6% down to 4% for
  title or scalar, same coordinated shrink, inset, line height, opacity,
  ink and overlap checks. Wrap title up to three lines, grapheme ellipsis
  at minimum size. Require at least one visible title grapheme. Keep
  label and credit complete, scalar with unit on one line. If mandatory
  text would clip or intersect higher rectangles omit that placement
  and explain resize/reorder. Measure before scaling preview.
- Share painter, formatting and deadlines across preview and output.
  Use the shared [display admission](connections.md#display-admission)
  including absent slots and identical renewals. Reselect against the
  surviving list at admission without advancing the cursor. Preserve dwell, Pause,
  media and history. Apply Weather's conservative static key policy with
  one key per new Widget kind across all content, including rotation.
  Recover in place with survivors, otherwise use Rich bounded progression
  and held restore with current eligible data only.
- Follow [#329](utility-screensaver.md) unchanged for Display, row count,
  order, safe stack, motion, preview, fallback and authority. One Headlines
  row per feed uses **first eligible** only, two lines maximum. One
  Mapped value per instance/ID pair. Use #329 secondary text rules for
  both, complete credit and Stale on the moving card. Omit failed rows,
  recompute, Clock then Date if none survive. No extra settings, sound,
  activity, schedule or change to [local controls](operating-modes.md).

## Durable references and repair

1. Keep versioned nonsecret Source configuration including ordered field
   definitions and random server-issued 128-bit mapping IDs. Use existing
   Binding, revisions and short writer checks. IDs survive reorder,
   presentation edits and explicit same-type path repair with confirmation.
   Never reuse a removed ID. Type change requires a new mapping. Show
   affected uses before shared edits. Never bind by label or index.
2. Save `headlines` or `mapped_value` Widget with ordinary restrictive
   Source FK, opacity and required mapping ID for the latter. For a second
   feed add one optional link row keyed by Widget (cascade on Widget
   deletion, restrictive Source FK). Include both edges everywhere,
   especially dependency lists, selected graph, draft limits, copy,
   review and activation. Count all Source scopes. Bind drafts to instance
   and revision, retain invalid picks for explicit repair. Never serialize
   fetched text into a presentation.
3. Explicit Alembic upgrade from current head. Rebuild utility_component
   preserving positions, settings revision and options. Add nullable
   mapping ID required only for `mapped`, permit `feed` with Source and
   instance, retain restrictive FK and offline checks. Replace global
   unique Source and instance constraints with partial uniqueness for
   Weather/feed and pair uniqueness with mapping ID for mapped rows.
   Verify current instance, kind and mapping under writer. Change the
   Weather-only detach message in selected_graph. Preserve existing
   shows, drafts, credentials and schedules without activation.
4. Serialize edits against new references on every route including
   Advanced. Selected show or saver permits rename only. Switch away and
   detach saver rows first even for repair. Block deletion with any saved
   references and mapping removal with any saved use. Draft-only links
   warn without locking. For inactive uses confirm shared changes, including
   target replacement and compatible repairs. Disable preserves links
   but blocks use. Require enabled reviewed authorized configuration for
   new references, Review and activation, permit cache outages with warning.
   Recheck exact graph under writer. Conflicts preserve prior state.
5. Every edit including rename rotates revision, invalidates reviews,
   jobs, validators and observations. Re-resolve saved references against
   current authority. Never substitute on broken binding. Keep #311
   backup format, key reset and both staged restores including envelope
   and grant clearing, review hold, login and draft revocation. Retain
   definitions and links. Switch away, detach, confirm destination and
   re-enter keys, then explicitly reselect before use.

## Implementation acceptance

### Sequential execution revision

After independent contract PASS, owner approval and merge, use forward
commits on [#343](https://github.com/stef-k/PostcardScene/pull/343)
from [68d5147](https://github.com/stef-k/PostcardScene/commit/68d5147df059d19a892a122cfa29fbe32451ebcd).
Keep the existing implementation blocked until authorized.

1. In `runtime/connections.py` and `runtime/connection_tests.py` replace
   competing periodic dispatch, listener launch and deferred collection
   together. Run one turn with direct supervision and final drain using
   `connections/attempt.py` and `fetch.py`. Retire periodic job maps,
   per-attempt watchdog threads, quota callbacks, active-origin counts
   and Pirate busy flags. Keep the helper, typed IPC, transport adapters,
   exact grants, all-address checks, pinned verified TLS, redirect refusal,
   credential isolation and echo screening. Keep Immich job tracking,
   joined activation and refresh passes, discovery, samples, indexes,
   transfer limits and independent access retirement where still used.
2. In `connections/cache.py`, `observations.py` and `rounds.py` move
   aging, validator changes and refusal handling out of reads. Publish
   immutable observations from the owner. Preserve Weather normalization,
   consent and supplier order, bounded feedparser input, mapped field
   identities, formatting, repair and restrictive references.
3. Replace per-binding confirmation loops in `runtime/weather.py` and
   identical-packet suppression with [one send decision](connections.md#display-admission)
   in the trusted Chromium controller and `_cdp.py`. Preserve the existing
   Scene and utility painters, document and update identities, playback
   acknowledgements, reveal and retirement checks and Immich media leases.
4. Keep migration `0026_data`, packaging and notices. No scheduler schema
   change, reinstall or data reset. Preserve configuration, credentials,
   schedules, presentations and backups on update. Retain both staged
   restore paths with credential and grant clearing, review and re-entry.

Use four behavioral scenarios for this revision. Extend existing runtime,
Weather, data panel and saver preview fixtures with deterministic barriers,
controlled clocks, bounded helpers and representative Chromium runs.
Replace assertions about job dictionaries, thread joins and collection
windows. Retain the observable regressions behind
`test_superseded_hold_before_collection`, `test_completed_weather_behind_writer`,
`test_queued_pirate_embargo` and `test_refusal_between_headline_reads`.

1. Hold a helper open after flushing Retry-After. Submit Test and due
   work, cancel and supersede. Observe actual starts, final drain even
   with malformed body, no overlap or early reuse, retained restriction
   and unrelated progress. Exercise repeated Test/Search and Retry,
   blocked oldest work, waiting timeout, cancellation and uncertain reap.
   Under mixed load verify aggregate limits and Immich browsing,
   activation, refresh and media progress.
2. Hang a provider under SQLite contention. Observe deadline enforcement,
   playback and local preview progress, immediate waiting feedback and
   Cancel. Edit target or key and disable during fetch. Reject obsolete
   success, failure and output. Verify original completion times and
   hard refusal after a writer releases. Exercise settled Presentation
   and Screensaver, Sleep with active and waiting work, aging, one overdue
   wake round, bounded shutdown and cold restart.
3. Withdraw A during clock, loader or transport waits and separately just
   after admission. Inspect actual outgoing membership for forced and
   ordinary Scene sends and utility delivery. Verify surviving B, headline
   reselection, deferred-send readmission, old document rejection, unchanged
   renewal, earlier item expiry, stalled two-second retirement and recovery
   without media restart. Verify utility reflow and Clock then Date fallback.
4. Insert an interactive turn between Weather legs. Check order, credit,
   non-sliding preference hold, rolling saved shares, Pirate final 200 and
   reset, cancellation and delayed quota notices. Drive the feed eligibility,
   rotation and partial JSON cases below through failure and recovery.
   Include clock rollback without viewers, valid empty, conditional renewal,
   unconditional retry through failure and no-store withdrawal.

Require fresh Weather scheduling and delivery evidence. Reuse matching
[prior evidence](https://github.com/stef-k/PostcardScene/pull/343#pullrequestreview-6585694702)
for unchanged parsing, protocol, migration and restoration. No new
owner-assisted hardware campaign.

### Provider and journey coverage

The following cases define #314 feature coverage. Use existing evidence
where inputs and behavior still match. Record provider variability
separately from deterministic checks.

1. Once through actual setup with permitted public endpoints preview one
   RSS and one Atom feed and map Frankfurter plus a second compatible
   shape. Record sample timestamp, type and outcome without raw payloads.
   Substitute an equivalent publisher if unavailable. No live CI dependency.
2. With fixtures verify Unicode and HTML titles, duplicates, missing dates,
   age crossing during 304 and invalid versus empty. At seven days an
   eight-day-old title plus a current untitled entry clears prior headlines.
   The untitled entry alone causes transient failure.
   With N=1 and an unchanged ETag put a nearly seven-day-old title before
   a one-day-old title. Expire the first during a conditional GET. Its
   304 must not restore it. Verify the next due GET sends no validators
   and the unchanged 200 reveals the second title in both Scene and saver.
   Separately let a skipped future title ahead of a current one become
   eligible before the due GET. Verify no validators and replacement
   by that newly eligible title on both surfaces.
   Check escaped keys, array reorder, decimal-string formatting, false,
   null, type drift, partial recovery and confirmed repair without
   rebinding unrelated values.
3. Observe actual request destination and header with disposable key.
   Exercise mixed DNS, changed grant, redirect, TLS failure, key replacement,
   echo and denied fields, DTD, deep or oversized body and timeout.
   Check no secondary request, script execution or secret disclosure.
   In Test and ordinary refresh echo a disposable digit-only API key
   as an unquoted number in an otherwise selectable field mapped from
   a clean sample. Verify rejection before handoff and absence from
   previews, candidates, saved mappings and observations, shared cache,
   Scene and saver output, logs and diagnostics.
4. At I=15 min share one Source across two placements and two distinct
   saver mappings. Count one saved GET per due read. Test separately,
   cancel and change target. At minute 15 return 429 with 40 minutes'
   delay, verify stale, no early Retry/Test, disappearance at 45 and
   unconditional recovery at 55. Verify 403 withdrawal, malformed retention,
   lost authority during publication, Sleep cancellation and wake.
5. On desktop, narrow phone and local setup exercise keyboard/touch,
   preview, inactive save, activation and repair. Inspect real Chromium
   output alongside media, two-feed order and Pause, long multilingual
   text, stale credit, resize and static expiry. Verify four moving rows,
   removal to fallback, scheduled silent saver, Return and Sleep.
   With two stable titles per feed, successive automatic eight-second
   visits show A1, B1, A2, B2, A1. Withdraw A before the next visit
   and expect B2. Restore A for the following visit and expect A2.
   Verify reset to A1 on selection change, configuration edit or restart.
6. Upgrade populated state, compare old drafts and playback, race a
   second-feed or mapping deletion against Save, check selected guards,
   stale proof and ID reuse. Restore both ways, verify no fetch before
   review and successful re-entry. Include locks, package notices,
   operator guidance and Unreleased notes at implementation. No new
   physical qualification for data processing.
