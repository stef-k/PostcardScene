# Headlines and mapped values · V1.6

[Architecture](../architecture.md#architecture-map) · [#314](https://github.com/stef-k/PostcardScene/issues/314) · [V1](../roadmap.md#rich-scenes--v1)

Design against `d4d765b`. Require independent design PASS and owner approval
before merge and implementation. No shipped behavior in this change.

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
  one explicit isolated read through the runtime Test slot, including
  when disabled. Show Testing and Cancel. No cache write or saved health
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
