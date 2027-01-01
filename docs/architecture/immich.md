# Direct Immich media and V1 selection

**Approved V1.5 design.** Implementation qualification is tracked in #313. Read with the [architecture map](../architecture.md#architecture-map),
[connections](connections.md), [composition](composition-and-catalog.md),
[rich Scenes](rich-scenes.md), [rendering](rendering.md) and
[runtime](runtime-and-scheduling.md). Preserve their limits unless explicitly
extended here. The [roadmap](../roadmap.md) requires conventions for both
Source families before V1 acceptance.

## Owner-approved allocation

- [#313](https://github.com/stef-k/PostcardScene/issues/313) delivers direct
  Immich including directory conventions, editing, refresh and playback.
  Use the shared rule and examples below.
- [#209](https://github.com/stef-k/PostcardScene/issues/209) delivers
  filesystem conventions with picker, video and overlap work and integrates
  cross-provider editing and preview.
- [#309](https://github.com/stef-k/PostcardScene/issues/309) requires both
  and verifies parity for final V1 acceptance.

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

Test the entered configuration in isolation. Each interactive step runs
as a separately bounded operation with page polling and Cancel. Verify version, key permissions,
current user UUID, album list and first library page. Report each capability,
including an oversized index separately. Lack of visible media permits setup.
Require successful identity and permission checks on credential or
operational Save, even after Test. Bind a single-use runtime result to
the same login, exact submitted values, credential and revision under
V1.3 Test lifetime. Reject changed inputs or expired proof. Never move a
secret into a draft.

Persist the account UUID and immutable Source instance with the reviewed
origin. New origin or different account requires a new Source and explicit
reselection. Same-account key rotation requires fresh verification, increments
revision and invalidates all past results. Recheck identity before each
refresh pass and interactive session. Compare on reconnect. A mismatch
blocks use until repaired. Preserve selected graph protections, reference
checks and revision conflicts including drafts. Apply these rules across all editors.

### Withdrawal and repair

- Enforce the [selected graph guard](rich-scenes.md#selected-graph-protection)
  under the writer even when disabled, paused or asleep. Allow only rename
  on a selected Source. Switch to Idle or another independent show before
  Disable, Remove key, Replace, repair or deletion. Keep reference checks.
- Allow rename and standalone Disable offline. Disable retains the envelope.
  Immich has no Anonymous or Clear mode. Confirmed **Remove key** works
  offline even with a broken key. Atomically disable, delete the envelope,
  clear private binding and require review. Keep instance, account, origin,
  links and picks. Explain logical deletion and separate upstream revocation.
- For emergencies revoke upstream or withdraw host grants under V1.3.
  For immediate local cutoff stop services and use the existing host-only
  [credential reset](connections.md#recovery-and-removal), including its
  all-token scope and interruption rules. Like restore this preserves
  enabled intent and selection but removes credentials and requires review.
  No selected edit exception. Upstream changes take effect on detection
  or lease expiry. Never wait for Resume to enforce them.
- Every edit or reset rotates revision and invalidates dependent reviews,
  handles, attempts and media, including paused pixels. Reject late results
  and keep Sleep closed. Require explicit reviewed Save with current grants
  and fresh same-account key after removal or reset. Re-enable deliberately
  if disabled and obtain fresh Show review before returning. Preserve
  prior durable state on write failure.

### Stored selections

Use explicit Alembic migration and existing versioned Widget and draft
storage. Add version 1 selection with Source instance, mode, media kind and
values below. Validate at every write and read, including import from an
existing show. Bind review to instance, revision, choices and active graph.
Preserve existing configurations, drafts, skipped layouts, active selection
and schedules unchanged. No backfill into new modes. Unknown versions
remain unplayable and untouched. Treat selected paths and IDs as private
durable configuration in the protected backup. Apply V1.3 restore review,
key re-entry and account check before any request with restored selections.
An album or individual pick may include its chosen display label (up to
255 printable characters) as private selection text. It describes the choice
at selection time, even if later renamed or missing. Never use labels for
lookup, authorization or membership. Older choices without labels remain
valid. Exclude discovery results, media, proofs and playback state from backup.

## Bounded upstream operations

Initial qualification target **Immich 4.0.1**. Require that exact version
until fixtures and live checks qualify further versions. Show unsupported
version before sending the key. No legacy pagination or internal APIs.
Use the pinned [API](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/open-api/immich-openapi-specs.json).
Under fixed `/api`, GET only except the one read-only JSON POST below.
Bind UUID path segments server-side. Send only `x-api-key` for authentication
after version check. Repeat that check at pass or session start. Require the listed grants, explain excess permissions,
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
Album details carry no asset list. For a library traversal use filter={} when unscoped, never
a path pattern or filename search. See [search scope](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/server/src/services/search.service.ts).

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
Reject absent libraryId for directory use, keeping explicit null distinct.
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

### Filesystem publication in #209

For filesystem conventions only, add a nullable last successful presence
generation to derived catalog state via migration. Start unknown on upgrade,
Source replacement, authority invalidation or restore. Never backfill from
rows, timestamps or status. Only #30's successful presence writer may set it,
in the short transaction committing `ready` after normal enumeration exhaustion,
all observations and bounded cleanup confirming no obsolete rows remain.
Recheck enabled Source instance and scan ownership
at commit. A crash before commit leaves no proof for that attempt.

Require this proof to equal both current scan and completed generations with
`ready` on the same enabled Source. Scan start and disable advance the scan
generation, immediately fencing prior results. Disable can advance both
counters while retaining `ready` and mixed rows. Neither supersession,
re-enable, request handling nor failure advances the proof. Preserve #52
inventory, health and ordinary pick behavior. While unproven, report pending
or unavailable and skip the rule. Never report an empty set on failure.
Offer #52 Refresh when proof is missing and no scan is pending. Only a fresh successful pass can
restore proof. Missing mounts remain unavailable even with proof. Preserve
unseen rows on outage and never use a local namesake.

Rebuild active rules automatically on successful presence completion.
Bind each build to that proof, Source instance, authorized scope and selection
revision. Only the latest build attempt may publish.
Presence completes before independent image metadata.
For images also pin a catalog eligibility revision incremented transactionally
on eligibility or presentation changes. Coalesce rebuilds after metadata
work settles, including failure. Only eligible images enter the set.
Check the binding in the same short read transaction as each page or row.
Discard invalidated work, samples and activation proofs. Retire the prior
index from new use immediately on mismatch. Never patch it or reconstruct
it from mutable rows. Already revealed, safely pinned media follows existing
retirement and failure rules.

Walk the authorized prefix by indexed relative-path keyset in batches
of at most 500 outside the playback thread. Apply component, kind and
eligibility checks before ranking. Stage a private immutable result in
path order using compact row IDs as generation-local locators only.
Charge staging and published indexes to the match and shared byte limits
below. Yield between batches, cap a build at one million examined rows
or 60 minutes including waits. Never hold a transaction across batches
or walk the mount again. On interruption or excess discard staging.
Report limits with narrower-scope advice. Retry on next completion or
explicit Retry against valid proof.

Only at exhaustion, including sparse and empty results, recheck the binding
in a short #52 writer transaction to exclude concurrent catalog edits.
Swap the complete index atomically while that check holds.
Preview, match count, activation, ordered traversal, shuffle ranks and replay
must pin one published index per operation. Reject stale continuations and
late results. Revalidate history by Source instance and relative path against
current membership. Recheck binding before returning results and at reveal,
and require current identity, eligibility, freshness and safe-open for media.
A failed open can skip a member but cannot establish or rewrite membership.

## Refresh and fair playback

Keep two saved slots in total. Count each periodic saved attempt as
one until settled. Immich refresh and activation traversals share the
remainder under the existing turn limits. If both slots serve Immich,
offer the next released slot to eligible periodic saved work before
another Immich turn. Periodic work can never occupy the other slot.
Preserve shared traversal, fair continuation and activation deadlines.
Keep on-demand media, access retirement, transfer and buffer budgets
independent of this scheduling. Never serialize them behind periodic work.

Share one interactive handle across enrollment, browsing, preview and
[periodic Test/Search](connections.md#turn-selection), including waiting
and unconsumed results. Either family can proceed during a saved turn
subject to its own execution rules. Return Busy with Retry on contention.
To prevent repeated capture, if the other family was refused for occupancy,
give it first refusal for one polling interval (one second) after release.
Keep only the family indication, no request, secret or automatic retry.
Do not extend this window on repeated attempts. Keep existing chunk and
proof expiry. Coalesce identical current queries. Refresh
enabled selections in the active graph, and prepare others on explicit
Review. Share one library traversal across folder rules per Source and one
per distinct selected album. Narrow library scans by libraryId.eq when
all participating rules use one library. Recheck every match locally. Resolve exact picks directly by ID with their
saved scope checks. No full-library read just to play an album or exact pick.

1. Traverse at most three requests or 10 s per turn, then yield to the back
   of the due queue, round robin among unfinished queries and Sources.
   Resume from the last completely validated page. Start a request only
   with a fresh 10 s budget or clamp it to the remaining turn time. A failed request ends
   that pass except for definitive individual misses. Preserve V1.3 cadence, Retry-After, backoff and manual Retry
   across passes. Charge continuation to the pass, not as a new refresh.
   Limit a pass to 10,000 requests or 60 minutes elapsed. On limit report
   incomplete and suggest an album or exact picks. Never restart on every tick.
2. Stage only matching UUIDs, type and dimensions per distinct selection
   in runtime memory. Bound to 100,000 unique matches per selection and
   32 MiB total compact indexes including cursor history, staging and
   published sets. Reserve space before growth, release abandoned passes.
   Charge shared cursor costs once. Admit growth in due queue order,
   then stable selection order (first graph occurrence). Never evict
   live results to make room. On match or allocation excess discard
   only that selection's staging and continue others from the same
   page. Failure of shared traversal or cursor storage fails all
   unfinished participants. Stop when none remain. No SQLite mirror.
3. Publish each exhausted selection independently and atomically under
   V1.3 authority plus selection, generation and attempt. Empty replaces
   prior results. Never publish a prefix. A cursor walk cannot guarantee
   a snapshot. Restart from the beginning next pass, recheck actual use
   and converge after stable traversal. Changed paths may join a rule,
   never repair an explicit ID.
4. Sort dynamic Immich sets by UUID bytes, exact picks by saved order.
   Filesystem retains canonical relative paths. Advance ordered streams
   by last consumed key, wrapping once. Shuffle across the entire eligible
   rank range with #88 recent exclusions and relaxation. No first-page
   sampling for playback. Stable ordered passes cover every member.
   Shuffle retains its existing statistical guarantee. Refresh alone
   cannot reset progression. Retain Widget streams, pair lookahead,
   strip no-wrap, 32-step history and replay revalidation. Changed intent
   resets affected streams. Never persist playback position.

### Progress and expiry

Charge exact picks as one ordered pass per selection, deduplicating
identical scoped checks. Bound to 768 IDs and the same turn, elapsed
and 10,000 request limits including identity checks and continuations.
Count every request toward the turn. No per-ID retry loop. Treat missing
members as individual withdrawals and report them. A transient traversal failure,
timeout or capacity refusal leaves only still-authorized prior results
on their original clock. Apply transient backoff per failed selection,
respect Source-wide server delays and retry only due participants.
Show reason, last completion, progress, next retry and advice to narrow
or free capacity. Keep ordinary status within 16 KiB.

For Immich measure age from successful completion per selection. Stale at I or
transient failure, discard at exactly 3I even mid-pass. Release space
and expire dependent leases without restarting valid work. Show unavailable
while refreshing until atomic success. At I=5 minutes a 60-minute walk
can leave a gap after minute 15 from the last success. Never extend proof by progress.

### Access at use

An index is never delivery authority. Before every preview, preparation,
replay and reveal recheck local binding and generation. Obtain fresh exact
membership and eligibility before each fetch, including album containment,
owner, scope and path rule. Recheck after still transfer before publication.
Reject changed updatedAt, edit state, type or identity and refresh. Recheck
visible media every 30 s including paused frames. Each successful check
grants at most 60 s from check start, capped at index expiry for playback.
Expire locally even on runtime or IPC loss. A transient outage permits only
an already visible frame within that lease. No new use without validation.

On confirmed removal, empty exact membership, visibility change or
asset 404 immediately withdraw affected uses even during incomplete
refresh. Global lifecycle loss applies across scopes. Album loss drops
all and only its dependent uses including individual picks. Keep saved
intent. Never borrow another album's proof.

Treat [album search 400](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/server/src/services/search.service.ts#L310-L332)
as possible denial even for a later cursor or single member. Immediately
withdraw that album as for album 404. Report access or request failure,
never infer cause from error text. Other search 400 withdraws the
affected query and its consumers. Reject locally invalid queries before
dispatch. Suspend affected automatic reads until explicit Retry or
repair. Restart at page one with fresh identity, scope and membership.
Album detail success alone cannot restore authority. Independent B
remains usable for the same asset after A fails.

401/403, changed account, version, credential, grants, disable, destination
or TLS refusal block the Source and drop data per V1.3. On any withdrawal
invalidate proofs, cancel work and revoke routes immediately. Remove
pixels and silence affected media within one second, escalating failed
cleanup under rendering rules. Keep safe survivors. Report affected
placement separately.

On transient renewal failure keep only already visible stills to their
existing deadline. Do not uncover hidden stale layers. Retry on the
ordinary 30 s check schedule only while leased. Expiry withdraws the
display grant even if a check is outstanding. Immediately mute and retire even paused or buffered
video, close the stream, discard buffered data and clear its surface
under the same cleanup deadline. Apply rich video failure dwell from
original reveal. No frozen poster, synthetic EOF or mid-Scene restart.
Recover on fresh authorization at the next ordinary playback opportunity.

## Delivery within the existing Scene

The runtime owns upstream bytes. Extend the trusted local routes with a
generation and placement bound Immich reader. Keep Host, origin, private
unguessable token, no-store, log suppression and isolated web restrictions.
No credentials, provider IDs as capabilities, privileged URLs, arbitrary
proxy or remote browser fetch. Use the existing killable work boundary
and V1.3 cancellation deadlines. Reserve independent media capacity for
two stills and one video, separate from discovery. Bound active membership
checks to one per media slot, batch visible renewals in paint order.
No next-Scene preload. On navigation, replacement, cancellation, Sleep,
shutdown or authority loss close sockets and pipes, revoke grants and
release buffers. Gate both success and failure by current epoch. Sleep
stops all provider work and audio. Wake rechecks before use.

### Photo quality

Show this at setup even with original downloads off. **Immich may show
the unedited photo while edits are processing or missing. A crop cannot
be relied on to hide private details.** Request edited=true for edited
assets on all thumbnail sizes. Accept the server's best available rendition.
The [repository](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/server/src/repositories/asset.repository.ts)
orders by edit preference without requiring an edited file. Never explicitly
request an original for edited or unknown state.

Use thumbnail for grids and preview for editor detail. For display request
fullsize first. On a fullsize redirect discard Location. For freshly
confirmed unedited IMAGE with opt-in and download grant only, try the fixed
original route on this redirect. Otherwise request preview independently.
On size, pixel or unsupported format refusal try preview once. At most
three requests within the **same three-second** still deadline. Never
downgrade after authorization, TLS, framing or destination failure.
Report reduced detail when using preview or upscaling. No guarantee of
native 4K detail. Server [generation settings](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/server/src/services/media.service.ts)
determine available dimensions.

Require identity-coded 200, single still JPEG, PNG or WebP with matching
signature, type and verified header. Reject animation, unsafe dimensions
and decode errors. Bound encoded bytes before and during read. Use one
immutable RAM buffer per transfer, at most 32 MiB each, release on decode
acknowledgment or retirement. Reserve **24 million decoded pixels across
the Scene** in paint and cell order including filesystem stills. Charge
actual representation dimensions before decode, pair together. Preserve
embedded profile and bytes for Chromium color management. Account for
EXIF swaps in layout, apply orientation once in the decoder. Never rotate
a derivative again from original metadata. Reject inconsistent portrait
classification for pairs. No routine recompression, HDR or calibrated color
promise. Keep legacy local limits.

### Mixed still admission

Use the same plan for activation and playback. Start local safe-open and
header checks independently. Keep two simultaneous still transfers
across providers. Local files can wait pinned without a transfer slot.
Allocate slots in decision order, both together for a pair. Release slots
on completed transfer or confirmed cancellation. Separately cap retained
remote data at two 32 MiB buffers until decode acknowledgment or
retirement. Pinned local reads need no remote buffer. A stalled earlier remote
must yield by the cutoff below.

1. Prepare remote candidates in paint and cell order. Verify actual
   encoded bytes and headers within the single three-second transfer
   budget including fallback. Unknown dimensions reserve zero and
   authorize no decode. Hold later headers behind unresolved earlier
   decisions. Never charge by advertised metadata or completion order.
2. At the head of the order, skip failed or timed-out candidates. If a
   verified representation alone exceeds 24 MP allow the individual
   preview fallback above. If it fits alone but exceeds remaining space,
   skip without fallback. Sum both members before admitting a pair.
   Free rejected buffers immediately. Commit fitting pixels before decode.
   Never reuse committed pixels after failure or cancellation in this plan.
3. When a later local still awaits admission, cap **all** earlier unresolved
   remote decisions at second three from preparation start, including
   queued work. Cancel and discard unfinished candidates at that boundary,
   ignore late completions and advance immediately. A later local candidate
   with verified dimensions can now reserve and decode before second eight.
   Give admitted local transfers priority over further remote starts. Never
   extend the shared deadlines or displace an admitted layer.

### Video

Use [playback](https://github.com/immich-app/immich/blob/276e3c4d6ad2090ae82fbd530a3cef6912ecae1a/server/src/services/asset-media.service.ts)
even with original photos disabled. Explain that Immich can serve original
video when no encode exists. Require browser-supported video/mp4 or
video/webm. Preserve the existing single-range parser and local HEAD/GET
semantics. Reject multi-range and unsatisfiable requests before forwarding.
Probe bytes 0–0 to establish total length and type. Require exact 206,
Content-Range and Content-Length, positive signed 64-bit total and identity
coding. Translate a whole local read to the corresponding upstream range.
Check every interval against the pinned total, type, current asset revision
and any supplied ETag and Last-Modified. Use If-Range for a strong ETag.
Without strong validation compare available validators and metadata before
each request and acknowledge same-metadata replacement cannot be excluded.

One active upstream video body. Cancel superseded seeks first. Stream with
backpressure in ≤64 KiB reads and ≤256 KiB queued. Three seconds for
connect, headers and each demanded read without progress, ten seconds total
to first byte clamped by Scene readiness. Stop at the requested length.
Reject ignored ranges, redirects, short or changed responses. Abort the
layer on interruption, never splice a retry or signal successful EOF.
Close on client disconnect. Stall, pause, seek, progress, EOF, mute,
volume and retirement remain under the existing player and watchdog.

### Presentation and control

Keep hidden silent preparation, eight-second cutoff and ten-second shared
deadline including rechecks. Preserve stricter local deadlines. Never
stall local planning for network work. Require actual decode and paused
video frame before reveal. Publish surviving layers together, no late
insertions. Preserve pair atomicity, strip redistribution, visible-area
audio arbitration, dwell, transitions, static exposure, Previous/Next,
failure pacing and safe idle. No local transcoder or persistent media cache.

## Editing and activation

Follow the [shared journeys](../ui-design.md#rich-scenes-workflow).
Open Sources directly or from Presentations. Return from separate connection
creation to the same draft, placement, selection and focus. Cancel leaves
saved dependencies alone. Guided supports a simple photo show with the same
picker. Offer explicit transfer to Advanced for video, strips or mixed
layouts, preserving choices. Reopen without silently converting or mutating
shared objects. Keep #246 draft expiry, conflict, logout and readback rules.

Page the validated album index by name then UUID, 24 per page. Page assets
in upstream order, 24 visible at once, keeping a single upstream page and
back cursors for up to 32 pages, then offer restart. Distinguish shared
albums, whole album and ordered individual picks. Show type, disabled
reason, selected count, remove and reorder, folder examples and matching
scope. Preserve selections across pages, failure, Retry and Back. Keep the
confirmed page and history on transient failure. Retry the same move with
fresh access checks within the original 30-second browsing session. Show
limited discovery, empty library, empty album, no matches, missing pick,
refused access, unsupported version, unavailable server and pending refresh
separately. Offer narrower scope on limits and repair or Retry on failure.

Use authenticated, same-origin, no-store control responses and V1.3 secure
transport, local visit, CSRF and cancellation for all interactive work.
Bind random single-use 128-bit preview handles to login or visit, current
selection, revision and expiry (30 s maximum). Recheck on read. Clear
superseded images and placeholders on logout, revocation or expiry.
Lazy-load one thumbnail at a time (1 MiB and 1 MP each), retain at most
eight visible decoded thumbnails. For Review use first canonical eligible
choices, pair and strip rules. Allocate four sample cells to stills first.
Use a spare cell for the Immich video poster. Otherwise retain its exact
region and stacking with **Video · poster omitted (sample limit)**.
Never shrink the strip to fit a poster. Preserve local #247 controls.
Keep the shared five-second Scene sample budget. Label exhausted cells.
Activation checks every required placement including omitted video.

Cap upstream preview at 8 MiB and 4 MP per cell. Strip metadata and
return only bounded oriented #235 JPEG samples with verified dimensions
for rich geometry. Never export originals to the picker. Show target aspect,
fit, crop, layer order, timing and transition. Label sample, lowered detail,
partial results and unavailable media. Drop stale responses after changes.

### Control transport

Keep every V1.3 typed packet within 16 KiB including framing and every
exchange within 500 ms. Start by saved graph or acknowledged draft ID,
revision and placement, never inline the pick list. Runtime loads the
exact version under existing size and authority checks outside the
exchange. Before acknowledgment use only bounded single-page discovery
operations. Page sanitized results by encoded packet size as well as row
count. Reject an oversized single record explicitly.

Poll asynchronous jobs under Test ownership and cancellation rules.
For a completed sample read sequential chunks of at most 12 KiB binary
payload by single-use handle and expected offset, rotating the handle
each reply without extending expiry. Keep one bounded sample in flight.
Verify declared total against the sample limit, binding and exact end
before inline no-store delivery. Limit output to 320 pixels per side
and 1 MiB per JPEG. Abort and discard on gap, replay,
timeout, authority change or cancellation. No provider wait in a packet,
no generic file reader or browser access to runtime.

### Show on frame

Save inactive after structural review with warnings for missing or pending
content. For activation show asynchronous progress and Cancel.

1. Allow one 60-minute monotonic deadline from explicit start through
   commit including queueing and confirmation. Obtain one fresh
   completed membership result per distinct Immich selection. Pin each
   completion and generation. Stop at first failure, supersession or
   expiry including an early result reaching 3I. Never restart a pass
   within this attempt.
2. Only then check representatives once, one Scene at a time under Scene
   limits with the same still admission and video range probe. Preserve
   [rich requirements](rich-scenes.md#draft-and-activation-limits)
   including filesystem probes. Bind success to the signed review, login,
   exact graph, active choice, Source revisions and membership generations.
   Require explicit confirmation before the earliest lease ends
   (60 s from each representative check start, capped at index expiry). No renewal
   loop. Show remaining time and fail closed on missing required content,
   expired proof, lost access, pending data or conflict.
3. Recheck local authority and deadlines in the final short write.
   On failure keep playback unchanged, identify the affected selection
   and offer fresh Review, narrower selection or fewer Scenes. Preserve
   setup hold and Sleep precedence.

### Sleep during authoring

On Sleep close provider admission and invalidate pending Save verification,
preview and Show attempts including unconsumed proofs. Fence completion
against the current operating epoch at final admission. If Sleep wins,
leave the connection and active choice unchanged. Report **Asleep · retry
after wake**. Keep acknowledged drafts and inactive shows, discard secret
input and return to the same step after reauthentication as needed.
After wake require explicit Retry with key re-entry for replacement or
creation, fresh verification or fresh Review and Show confirmation.
Never resume a pending write automatically. If already committed, read
back the saved identity or selection and show waiting for wake, without
repeating the write. Offline withdrawal and structural inactive Save
remain available without provider checks.

## Evidence and implementation gates

The two prior investigations at PostcardScene `8f21a88` informed this
proposal. Reuse [Media Gateway](https://github.com/stef-k/media-gateway/tree/aa296575333ca9185a6e9cafa35c5ab7ce5ff558)
component matching and streaming checks, [WordPress](https://github.com/stef-k/stefk-site/tree/c8ab846a53cf9c8764bc1724f5aa8154d4d2bd44)
picker interactions and [Wayfarer](https://github.com/stef-k/Wayfarer/tree/dde5b29a6cb77fa2ec41fa1ce7de7a5029c75ac1)
identity rechecks conceptually. No upstream code import. The pinned search,
edit and media observations are source evidence. A local SQLite 3.45.1
in-memory WITHOUT ROWID table with 16-byte ascending primary keys, kind
and 4000×3000 dimensions used 3,211,264 page bytes for 100,000 rows after
50,000 duplicate insert attempts. This measures neither process RSS nor
Pi throughput. The caps above are design budgets pending qualification.

Require the following before accepting the respective implementation.
Preserve failing observations, versions, exact revisions and sanitized
captures. Update operator instructions, compatibility and Unreleased notes.

1. Exercise a disposable 4.0.1 server with two accounts, least grants,
   private TLS and a recording fixture. Verify methods, scopes, permissions,
   exact cursor membership, shared removal while otherwise readable,
   archive, stack, offline, rename, path move, key replacement, wrong
   account, grant withdrawal, redirects and recovery. Confirm no writes,
   leaked credentials, paths in diagnostics or traffic to rejected targets.
2. Run the same directory examples locally, mounted and on Immich. Include
   two nested matches, literal %, underscore and Unicode, filename-only,
   direct folder, overlapping picks, a new late match, interrupted scan,
   missing mount with local namesake and successful empty refresh. Exercise
   100,000 distinct candidates with sparse matches beyond page one, repeated
   cursor and over-cap input. Compare actual ordered pass and shuffle rank
   endpoints with expected IDs. Verify yield to another Source, unchanged
   history on refresh, no partial replacement and cancellation at Sleep.
   For #209 replace a matching old.mp4 with new.mp4 on an unselected Source.
   Disable after insertion before cleanup, then re-enable with delayed or
   failed queueing. Verify retained `ready 3/3` after scans 1 and 2 admits
   neither row, even across restart. Fail the next refresh, then complete
   one. Check all consumers see unavailable until recovery, then only
   new.mp4. Also interrupt between deletion batches and reject late builds.
3. Inspect real derivative dimensions, edits pending and complete, EXIF
   rotations, tagged colors, redirects, opt-in and disabled original reads,
   oversized headers, corrupt bytes and aggregate mixed reservations.
   Exercise encoded and original 1080p video, seek, pause, EOF, interruption,
   range mismatch, stalled consumer and removal mid-play. Observe decoded
   output, actual silence, lease expiry, cleanup and unrelated local progress.
   Apply [mixed Scene qualification](rich-scenes.md#mixed-scene-qualification)
   on representative Pi hardware with measured peaks. Keep 4K claims separate.
4. Upgrade populated state and verify rollback on failure, restored review
   and re-entry on both restore paths. Exercise guided and Advanced via
   [rendered checks](../development.md#rendered-journey-checks) on desktop,
   phone and local setup. Inspect keyboard, touch, both themes, dirty return,
   concurrent edits, reboot, invalid save, activation and preview against
   observed output. Verify independent selections from one Source and
   continued Weather and filesystem playback through outage and repair.

### Required regression cases

- Attempt selected edits awake, paused and asleep. Reset offline, reject
  stale proofs and verify same-account repair without changing picks.
- Lose A on a later-page 400 while B still reads the asset. Check query
  errors, explicit retry, immediate withdrawal and buffered video silence
  on transient renewal failure versus still expiry.
- Interrupt #52 after insertion before deletion. Check preview, activation,
  ordered, shuffle and replay through recovery and missing mount.
- Share a pass between one and 100,001 matches. Exhaust staging with a
  live prior set, cross 3I mid-pass, hit exact-ID limits and expire the
  first proof during later work. Verify termination and explicit retry.
- Review strip, image and video together. Exercise maximum draft,
  multipart sample interruption and Sleep either side of Save and Show.
- Complete earlier remote 16 MP and later local 12 MP in both orders.
  Only remote reserves. Stall it past second three and verify local
  survival, late response rejection and peak reservations. Fail decode
  after reservation and verify no reassignment.
