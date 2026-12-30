# Direct Immich media and V1 selection

**Proposed for independent review and owner approval.** No implementation
authorization. Read with the [architecture map](../architecture.md#architecture-map),
[connections](connections.md), [composition](composition-and-catalog.md),
[rich Scenes](rich-scenes.md), [rendering](rendering.md) and
[runtime](runtime-and-scheduling.md). Preserve their limits unless explicitly
extended here. The [roadmap](../roadmap.md) requires conventions for both
Source families before V1 acceptance.

## Recommended allocation, awaiting approval

- [#313](https://github.com/stef-k/PostcardScene/issues/313) should deliver
  the direct connection, all Immich modes including conventions, refresh,
  playback and usable editing together. Define the literal matcher and
  common examples here once. Directory browsing already needs the path,
  cursor and access checks. Deferring just the rule would reopen all three.
- [#209](https://github.com/stef-k/PostcardScene/issues/209) should apply
  that rule to the existing filesystem picker and catalog alongside its
  video and overlap work, then integrate the mixed editor and verify parity.
  This keeps mount and catalog changes together. Both issues retain their
  existing journeys and [#309](https://github.com/stef-k/PostcardScene/issues/309)
  retains final cross-provider acceptance. Neither assignment is settled.

## Connection and data ownership

Use one built-in `immich` Source per connection. Extend the existing kind
allowlists, destination grants, secret envelope, runtime supervisor and
typed IPC. No gateway, local Immich mount, public link, generic request
builder, provider framework, new service or filesystem MediaItem for Immich.
Use name, canonical HTTPS origin only, Public or Approved private network,
dedicated API key, enabled and cadence with V1.3 defaults. Add **Allow
original photos** (off). Explain disclosure of appliance address, requested
assets and server paths, key scope, bandwidth and the edit warning below.
Private requires the exact host grant with kind `immich` and trusted TLS.

Test the entered configuration in isolation. Verify version, key permissions,
current user UUID, album list and first library page. Report each capability,
including an oversized index separately. Lack of visible media permits setup.
Require successful identity and permission checks on Save, even after Test.
Bind a short-lived single-use runtime result to the same login, exact submitted
values, credential and revision under V1.3 Test lifetime. Reject changed
inputs or expired proof. Never move a secret into a draft. Disabled or broken
connections can always be disabled or cleared without contacting the server.

Persist the account UUID and immutable Source instance with the reviewed
origin. New origin or different account requires a new Source and explicit
reselection. Same-account key rotation requires fresh verification, increments
revision and invalidates all past results. Recheck identity before each
refresh pass and interactive session. Compare on reconnect. A mismatch
blocks use until repaired. Preserve selected graph protections, reference
checks and revision conflicts including drafts. Emergency revocation and
credential reset must still withdraw access.

Use explicit Alembic migration and existing versioned Widget and draft
storage. Add version 1 selection with Source instance, mode, media kind and
values below. Validate at every write and read, including import from an
existing show. Bind review to instance, revision, choices and active graph.
Preserve existing configurations, drafts, skipped layouts, active selection
and schedules unchanged. No backfill into new modes. Unknown versions
remain unplayable and untouched. Treat selected paths and IDs as private
durable configuration in the protected backup. Apply V1.3 restore review,
key re-entry and account check before any request with restored selections.
Exclude all discovery, media, proofs and playback state from backup.

## Bounded upstream operations

Initial qualification target **Immich 4.0.1**. Require that exact version
until fixtures and live checks qualify further versions. Show unsupported
version before sending the key. No legacy pagination or internal APIs.
Use the pinned [API](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/open-api/immich-openapi-specs.json).
Under fixed `/api`, GET only except the one read-only JSON POST below.
Bind UUID path segments server-side. Send only `x-api-key` for authentication
after version check. Require the listed grants, explain excess permissions,
never request write, admin, folder or map access.

| Operation | Purpose and permission |
| --- | --- |
| `/server/version` | Unauthenticated version gate |
| `/api-keys/me`, `/users/me` | Inspect current key and account, user.read |
| `/albums`, `/albums/{id}` | Visible index and selected album check, album.read |
| POST `/search/metadata`, GET `/assets/{id}` | Membership and current metadata, asset.read |
| `/assets/{id}/thumbnail` | size=thumbnail, preview or fullsize, asset.view |
| `/assets/{id}/original` | Opted-in unedited photo only, asset.download |
| `/assets/{id}/video/playback` | Encoded or original video, asset.view |

Apply V1.3 DNS, peer pinning, certificate, grant, secret, process,
framing and cancellation rules to **every** operation including each page,
fallback and range. Never follow Location or provider URLs. Rebuild fixed
requests only. Keep 10 s total and 3 s connect/idle per metadata call,
1 MiB JSON except the unpaged album index (4 MiB, 4096 albums, reject
excess without truncation, offer library browsing). Bound POST to 16 KiB.
Accept only validated success schemas and IDs. Constructor-owned fields
only. No upstream text in errors, logs, status, URLs or browser storage.
Escape approved labels as text and suppress controls. No EXIF dumps.

Use structured `filter`, size 100, withStacked true, withExif and withPeople
false, default file creation descending with ID tie-break. Read
`assets.items` and `assets.nextCursor`. Omit initial cursor, return subsequent
opaque values unchanged only to the same query. Null ends a pass. Reject
missing, repeated, empty or over-1024-byte cursors, malformed pages and
conflicting duplicates. Never infer completion from page length or counts.
Use `filter.albumIds.any` with exactly one UUID for album membership, add
`filter.id.eq` to recheck one member. Use id.eq alone for library checks.
Album details carry no asset list. No path pattern or filename search is
needed. See [search scope](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/server/src/services/search.service.ts).

## Selection and visibility

One Widget selects one Source and one mode. Keep image, pair, strip and
video media filters, Fit/Cover and In order/Shuffle. Reuse a Source freely.
Mixed albums contribute only the Widget's type. Show excluded counts.

- **Album** stores one native UUID. Include owned and explicitly selected
  accessible shared albums, including other contributors. Retain the UUID
  through rename. Never substitute by title or expand to the owner's library.
- **Individual** stores ordered asset UUIDs, first addition wins, up to 768
  per Widget and 2048 per show including repeats across Widgets. For a pick
  from an album store and recheck that album too, even if another route
  could read the asset. No replacement by path, checksum or name.
- **Folder** stores the library UUID (null is managed uploads), exact
  component prefix and Include subfolders, default off. Include direct
  files and, only when checked, deeper descendants.
- **Named subfolders** stores the same scope plus 1–16 distinct literal
  directory names. Always recursive within that authority. Preserve the
  [filesystem picker](composition-and-catalog.md#picker-scope-and-overlap-246)
  group, submission, direct-entry, coverage confirmation and byte limits.
  Apply the stricter existing rich draft and database limits throughout.

Library browsing, library picks and directory modes require current account
ownership. Discard partner results. Only album-bound choices admit shared
content. Require matching native UUID, visible timeline status, online,
not trashed and supported IMAGE or VIDEO. Exclude archive even in albums,
locked, hidden, deleted and offline records. Include each eligible stacked
asset independently, including its primary. Ignore embedded stack members,
motion companions and duplicates unless independently returned as eligible.
Missing mandatory identity or lifecycle facts invalidate the observation.
Use positive oriented dimensions for planning, verify against actual media.
Use valid capture timestamp with offset when available for authenticated
detail. Discard invalid optional dates and all coordinates after parsing.
No location selection or durable metadata mirror.

### One directory rule

Discover Immich prefixes from authorized library results only. Show
breadcrumbs from a selected example and let users choose any ancestor
including library root. Offer typed prefix checked against the same
paged discovery, with Continue and Cancel. A sample proves presence only.
Keep absolute and relative server namespaces distinct. Split originalPath
on literal slash, remove the final filename, compare whole components.
Reject empty interior, dot, dot-dot, backslash, controls, invalid UTF-8,
components over 255 bytes and paths over 4096 bytes for directory use.
Do not decode escapes, resolve paths or infer camera folders from uploads.
Show missing or unsuitable paths and suggest albums. Never open server paths.

For filesystem use validated Source-relative components from the authorized
local or mounted catalog. Require recursive scope for conventions. Offer
explicit creation of a recursive scope if necessary. Preserve approved roots,
mount identity, symlink checks, #245 probes and fresh safe-open.

Take only directory components **after** the exact scope prefix. Match if
any equals any selected name. Same component validation for names, no slash,
trimming, case or Unicode folding, wildcard, regex, marker or reserved name.
Deduplicate identical names in first-entry order. Within a Widget emit each
(Source instance, asset UUID) or (Source instance, relative path) once,
including nested matches. Independent Widgets and deliberate repeated
occurrences keep independent intent. Never delete an exact pick because
a dynamic rule currently includes it. Explain overlap at review.

Under scope `/Trips/Frame`, names `Frame` and `Family (Selected)`,
include `May/Frame/Day/a.jpg` and `Family (Selected)/b.jpg`. Exclude
`a.jpg`, `May/Frame` as a file, `frame/c.jpg` and sibling `Frame2`.
