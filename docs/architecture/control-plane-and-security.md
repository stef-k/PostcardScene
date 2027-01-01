# Control plane and security

Flask management surfaces, authentication, network exposure, secrets and privilege boundaries.

Read the [architecture entry point and map](../architecture.md) first. Together,
the overview and linked subsystem documents form the architecture authority.

Filesystem authority is in [Composition and catalog](composition-and-catalog.md#filesystem-source-contract-22); untrusted web URL/profile semantics are in [Rendering](rendering.md#web-content-isolation).

## Web/control application

The web interface should provide purpose-built management pages rather than expose raw database structures.

The default HTTP request body limit is 128 KiB to accommodate signed Scene
choices in long Sequences. Explicit `MAX_CONTENT_LENGTH` settings override
this default. Only the guided photo editor POST sets its own 480 KiB limit
before CSRF parsing. Operation-specific bounds still apply.

Expected areas include:

```text
Dashboard
Presentations
Sources
Scenes
Sequences
Schedules
Display
Playback
Integrations
Users
System
```

The control frontend uses server-rendered Flask/Jinja and locally vendored compiled
Bootstrap 5.3.x (initially 5.3.8). A small PostcardScene CSS-variable layer defines
the visual identity, with dark default and explicit light support through
`data-bs-theme`. Browser-local theme preference is independent of application
settings and projected-scene styling. First-party CSS/JS is served directly as
readable, unminified source; browser code uses small modern vanilla JavaScript
native ES modules. There is no Node, Sass, TypeScript, bundler/minifier, asset
manifest or SPA/HTMX pipeline. Future tooling requires a concrete owning issue;
substantial client state or typed editor/API contracts may justify TypeScript.
See [UI design](../ui-design.md) for the visual, accessibility and asset policies,
including image-first projected content with dark translucent information overlays.

The base settings/status UI should be responsive and preserve normal accessible labels, keyboard operation, focus/error feedback, and reasonable contrast.

The Flask development server/debug mode is not the production appliance serving contract.

Issue #13 provides `postcardscene.web.create_app(config=None)`, a `control`
blueprint for the overview, and shared Jinja templates/local CSS. Future
settings, status, source, scene and sequence features should add focused blueprints
under `web` when their owning issues implement them, rather than populate empty
feature modules now. Importing the package or constructing the app starts no
runtime work, background threads or servers.

Configuration precedence is Flask defaults with debug/testing disabled and no
secret, optional operator-owned Python file via `POSTCARDSCENE_CONFIG`, then
explicit mapping overrides. A specified invalid file fails startup. This permits
Flask Host configuration without requiring production settings for development or
CLI use. #131's production entry point validates serving authority, passes one
already-loaded operator snapshot to the factory, then applies transport overrides.
Server binding remains outside the factory; no forwarded-header middleware is
installed in Flask. The shell has a lazy shared
database handle and explicit migration CLI; #15 adds authentication, without settings
behavior or runtime IPC. See [Development](../development.md) for local startup.

Issue #16 adds authenticated Overview/status and Settings. The explicit
`0003_application_settings` migration seeds one typed singleton with timezone `UTC`;
validated IANA names use Python `zoneinfo` and short shared transactions. This is
durable appliance configuration; #9 retains scheduling/DST ownership. Status
composition lives in a small explicit `postcardscene.status` view model using
`Database.check()`, with sanitized failure rows. Later owning issues add concrete
contributors that contain their own failures, without a registry. [Playback observations](#playback-observations-240)
are independent of these health checks. Authentication still depends
on a compatible readable database; status does not bypass that boundary.

Issue #25 adds the authenticated filesystem `sources` blueprint: list,
create/edit, POST refresh and POST delete, all mutations CSRF-protected. Forms
validate through `PathPolicy(MEDIA_ALLOWED_ROOTS)` and #22 before short Source
write transactions; normalized configuration goes through the domain seam.
Enabled creation, authority edits and re-enable queue #52 requests after commit;
queue failure preserves the saved Source and offers manual retry. Rename does
not queue; disable and authority invalidation retain #52 semantics. Empty/invalid
roots leave the DB-only list usable but prevent filesystem form saves. Roots are read-only
host guidance; there are no mount controls, credentials or filesystem browser.

A small explicit view model derives health from persisted Source/catalog state,
prioritizing disabled, interrupted, queued, then last result. It shows older
result/freshness, timestamps in the Settings timezone, and #30 grouped counts
without materializing MediaItems or touching storage. Retained counts are not
current availability claims; only a completed authoritative presence scan means
Ready. Database failures produce sanitized 503 feedback. Deletion uses the
existing restrictive domain/FK lifecycle. Schema remains `0008_catalog_requests`.

Issue #82 extends Sources with **Add web Source** and a dedicated structured
name/kind/URL/enabled form, using the shared web semantic validator before saving.
Edit selects the form from the stored Source kind; web/filesystem conversion is
not offered. Login and CSRF protect every page/mutation. URLs are shown only in
the authenticated Sources area. Web saves require no media roots or network probe,
create no Widgets/catalog/refresh requests, and invalid input leaves state intact.
Web cards omit filesystem health/counts/refresh; restrictive deletion is shared.
Filesystem forms, refresh/invalidation and health retain #25's behavior.

Issue #90 adds authenticated `widgets` and `scenes` blueprints with structured
Flask-WTF forms and POST/CSRF mutations. Widget kinds are fixed at creation;
image/pair/video/web forms normalize configuration through #56/#71/#82 validators.
Source compatibility is rechecked inside the short writer transaction, including
disabled compatible Sources. Scene editing replaces one `main` placement through
the domain with layout fixed to `single`; existing splits remain listed as
non-executable in V0, reject edits, and retain restrictive deletion. Disabling
preserves references and related state. These DB-only pages perform no content
probes, catalog requests, rendering, Sequence editing or runtime commands and add
no schema. See the [composition guide](../composition.md) for the operator workflow.

Issue #91 adds authenticated Sequence forms with complete domain membership
replacement, repeated occurrences, and server-rendered draft Add/Remove/Move
controls. New membership choices are single Scenes, including disabled Scenes;
existing splits stay visible and must be explicitly replaced or removed before
saving. Before allocating a Sequence ID, Advanced creation and presentation
conversion check the current selection under the SQLite writer. Idle is valid.
A missing selected Sequence blocks creation so ID reuse cannot start playback.
Advanced keeps the submitted form available for retry after repair.

Advanced Sequence Edit signs the [saved baseline](composition-and-catalog.md#saved-lifecycle-after-237)
from the same snapshot as the stored fields. Bind it to the login and edit
action. Carry the original proof through ordering and error redisplays.
Recheck the owner, instance, configuration and selection under the SQLite
writer before replacing occurrences. A current review permits deliberate
legacy edits even when selected, subject to [V1.2 selected graph
protection](rich-scenes.md#selected-graph-protection). Refuse stale edits without renewing authority.
Use that same verified snapshot to warn about changes to a selected show.
For creation and editing, sign each offered single Scene and its stored
placements, Widgets, photo selections and Sources for this login. Recheck
chosen configurations under the writer before replacing memberships.
Scene IDs can be reused. Identical stored graphs cannot be distinguished.
Keep rejected values visible outside the valid options even if the old
configuration returns. Only an explicit choice can replace them.
Only the initial review offers separate saved deletion controls. After a
refusal, direct users to review the current entry in the originating inventory.

Settings exposes explicit active Sequence/Idle and fallback dwell through
separate POST/CSRF forms using #87 typed setters. Both saved deletion forms
bind the stored name and canonical baseline from one snapshot to a dedicated
login-bound proof. Authenticated CSRF POST rechecks owner, target, resolved
selection and proof under the SQLite writer. Reject selected or changed
targets and pre-restore authority. Report success only after commit.
Except for [rich activation checks](rich-scenes.md#draft-and-activation-limits),
these operations require no live media checks or runtime IPC beyond local
visit authorization and ordering (#239).

For the V0 baseline, #103 adds authenticated **Schedule** with weekly enablement/windows,
server-rendered draft Add/Remove, complete atomic Save, bounded temporary
Keep active/Sleep override and Resume schedule now. All actions are POST/CSRF;
#101 owns persistence and pure request-time evaluation. Local HH:MM conversion
happens only at the web boundary, with end 00:00 representing minute 1440.
Settings remains the timezone authority. The page labels configured intent and
local override expiry, without claiming actual runtime/panel state. Errors are
sanitized; there are no probes, runtime commands, schema or scheduler additions.
See [operations](../reference/runtime.md#weekly-schedule-and-temporary-overrides) and [V1 scheduling and status](operating-modes.md#schedule-and-status).

## Remote photo setup (#235)

Authenticated Presentations forms submit one bounded delta at a time.
Preserve acknowledged choices on rejection. Browse, sample, save and
confirmation use POST. The web UID never opens media. It asks RuntimeHost
through a separate private `/run/postcardscene/photos.sock` with the same
directory, socket modes, peer credentials and stale endpoint checks as #113.
The panel protocol stays unchanged. Each photo seqpacket exchange carries
one UTF-8 JSON request and reply capped at 32 KiB in and 128 KiB out.
Each request names the storage kind, absolute path and recursion choice.
Browse and direct listing use separate exchanges. Grouped preview, save recheck and confirmation each reuse
one authenticated connection and disposable helper across locations. Only
samples may follow a sample and only checks may follow a check. Revalidate
roots, mount coverage and file freshness on each batch. At most 272 exchanges cover 2,048 names in
eights plus a partial or whole-folder batch per group. Close on completion
or failure. No helper is shared across connections.
List child folders or direct photo candidates, sample photos or check a
bounded catalog sample. For #236, list regular image-suffix names within the
entry and packet budgets. Support exact lookup of one direct photo name
outside the listing by the same runtime authority. Grouped preview and
save check [durable membership](composition-and-catalog.md#grouped-photo-presentations-244)
in batches of eight until a match or exhaustion. Coverage checks may
require further pinned observations even after a match.
After a ready refresh, compare all picks with eligible catalog members for
review, including when none remain. Confirm eligible picks in batches of at most
eight under one five-second client deadline. The confirmation marker binds
the reviewed candidates, missing picks, occurrence identities, settings and
active selection. The standalone client accepts at most 128 batches per call. Require matching catalog size
and mtime. Skip stale picks and stop on a successful sample. Continue only
after a batch confirms no usable picks. Report no eligible picks only after
exhaustion. Limits, timeouts and other errors leave the selection unchanged. Preserve
all selected names when saving, including missing members. Clearing the last
checkbox leaves an empty draft until the user picks again or explicitly
switches to the whole folder.
No arbitrary file fetch, display, mount, catalog or playback action.

A serial runtime listener delegates each connection to a disposable process with
a shared four-second deadline, bounded kill/join and a 768 MiB address space
limit. Runtime supplies its own allowed roots. Apply #22 validation and
descriptor-relative no-follow traversal. Match the deepest covering mount
to the declared kind and the pinned directory, entry and image mount IDs.
Mounted requests require NFS, NFS4 or CIFS. Before and after each batch,
including the final local or mounted batch, compare the deepest mount records
for paths already checked on this connection. Reject loss, replacement or
changed authority even if the mount ID is reused. Ignore unrelated changes.
Operators must keep local roots local and control mount topology.
Never retry a failed mounted request as local.

Across one connection allow 8,192 directory entries and 512 MiB of image
file sizes submitted for decoding. A limit without a match is inconclusive.
Each batch inspects at most 512 entries, 16 levels and eight image
candidates, returning up to 32 child folders
or two JPEG samples at most 320 pixels per side. Use #23 suffix classification,
pinned regular file size/mtime checks and EXIF orientation. Restrict decoding
to JPEG, PNG, WebP, AVIF, GIF and BMP up to 64 MiB and 48 megapixels. Deliver only re-encoded samples inline in the
no-store admin response. Use Fit/Fill in a representative 16:9 viewport
for guided setup. [Rich preview](../ui-design.md#preview-and-delivery)
uses the uncropped sample and verified dimensions within the same bounds.
Distinguish invalid scope, unavailable storage, empty, unsupported, exceeded
bounds and runtime failure. Whole folders and exact picks share image-open
error handling. An I/O failure means unavailable storage and a timeout stays
a timeout. Neither establishes absence. If a listed child directory vanishes
before recursive open, continue with siblings and report a limit if no photo
qualifies. Before continuing and before returning a result, reopen the root
without following links and compare it with the pinned directory. A missing
or replaced root means unavailable, even after decoding a sample.
Missing photos and undecodable media permit later candidates. If no match survives, distinguish unsupported media
from an entirely missing selection. No durable preview, helper URL or original bytes.

Save rechecks the sample before a short atomic write. Only an unchanged,
ready local or mounted Source may be shared. Queue new Sources through #52 in the same
transaction. Each save owns a new Sequence and a fresh image Widget and Scene with
explicit dwell per group. Confirmation checks the reviewed settings, ready catalog
and a fresh pinned decode outside transactions, then compares the snapshot
again under the SQLite writer before setting active Sequence. No selection
on uncertainty. Normal playback boundaries and scheduled suppression still
apply. A successful sample cannot guarantee future storage or browser decode.

## Guided draft lifetime (#246)

The [picker](../ui-design.md#prepare-photos-246-design) treats a
draft as unfinished presentation configuration. The control plane owns it.
For #251, construct `photo_drafts.Drafts` with the database, trusted path
policy and current revocable login. Pass the rendered summary to mutations.
Use the last summary as the next-page cursor (ten per page). Each Add accepts
one folder or up to 512 direct names from one location. The #252 caller owns
HTTP authentication, CSRF, form limits and page lifetime. Include the
per-login CSRF seed in the signed review context. Use distinct proofs for
Edit, Edit a copy, each conversion action and each activation interface. Check the acknowledged revision before displaying a
delayed result. A lost reply triggers readback and never automatic replay.
Runtime never enumerates drafts for playback, scheduling or reconciliation.
Create, Edit and Edit a copy each insert an independent draft on explicit POST.
Autosave, Rename and confirmed Delete affect only that draft. They never
create or modify Sources, Widgets, Scenes, Sequences, catalog entries,
refresh requests or active selection. Closing or cancelling setup keeps it.
Only confirmed deletion or successful conversion removes it. No expiry,
eviction, draft count limit or background content cleanup.

### Storage and recovery

Use the `photo_draft` table in the [shared database](installation-recovery-and-operations.md#shared-persistence)
via explicit packaged Alembic upgrade. Store one row per draft with a
non-reused opaque ID, stable Administrator ID, revision, UTC modified time,
name and versioned, validated JSON for ordered original choices, scope and
binding snapshots, overlap decisions and settings. Store each name once
per group and refer to choices by position within that version. Keep
correctable bounded input including incomplete name and timing. Validate
playability separately. No live foreign keys into composition. A single
bounded snapshot costs a rewrite per change but needs no staging graph,
sidecar recovery, edit history or per-member queries.

Treat drafts as sensitive durable configuration under the existing
[whole-database backup and restore](installation-recovery-and-operations.md#backup-and-restore-boundary).
No extra archive members or media. Restore the snapshot's drafts in place
and on a replacement host, including drafts deleted since capture. Require
[restore invalidation](installation-recovery-and-operations.md#guided-identities-and-restore-246)
of sessions, reviews and draft revisions alongside catalog invalidation. Reopen without
storage access, flag changed bindings and require fresh authority, coverage
and preview before conversion. Never drop unreadable versions on load.
Acknowledged state survives browser closure, logout, reset, web restart
and appliance reboot. Restore returns to the archived point in time.
It cannot recover later acknowledgements.

### Resource bounds

- Apply [#244 limits](composition-and-catalog.md#grouped-photo-presentations-244)
  to the complete draft before consolidation, across requests. Bound each
  path to the editor's 4,096 characters and Source configuration budget,
  names to 255 UTF-8 bytes each, title to 128 characters and raw seconds
  to 128 characters for correction. Use closed settings and compact indexed
  decisions, at most one per pair of groups. Share path references across
  scope and binding fields. Use a 4 MiB encoded ceiling checked before
  parsing. With literal UTF-8 and standard JSON escaping, allow six
  bytes per input character at worst. Up to 512 KiB of name bytes and
  65,536 path characters leave over 600 KiB for compact metadata.
  C1 must measure the actual serializer at legal maxima including worst
  escapes, all metadata, 120 pair decisions and the compact #238 baseline.
  Round-trip without loss. Reject oversized writes before persistence.
  No accumulated evidence, listings or navigation log.
- Page summaries by indexed owner, modified time and ID with a fixed page
  size. For original-target context, open only those rows as read-only SQLite
  BLOBs within the page snapshot. Check the v1 header (32 bytes,
  up to 800 for escaped seconds) and at most 160 trailing bytes for a
  possible baseline or null. These bounds cover bytes returned to Python.
  SQLite may traverse overflow pages to reach the tail. Reject impossible
  framing and combined title/payload overflow. Leave unknown context
  unavailable. Hints stay tentative until Resume validates the full body.
  Load one draft for editing. Coalesce typing, serialize changes per
  tab and send bounded deltas against the rendered revision and location.
  Keep existing form limits. Missing off-page fields never imply removal.
  Reject excess visibly with a removal path and no partial acceptance.
- Before growth check [#123 space](installation-recovery-and-operations.md#owned-storage-health-123)
  on the configured database volume outside the writer. Warn on low space,
  refuse growth on critical or unknown space. Include Save inactive even
  when consuming a large draft. Under the writer compare SQLite page count
  times page size before writes and after flushing every change, including
  graph creation, refreshes and draft deletion, before commit. Roll back
  the entire operation for growth beyond the #158 4 GiB DB member limit.
  Other writers and WAL still consume space.
  Allow cleanup attempts even under pressure. Handle full disk, busy or
  failed commit explicitly and retain the prior committed state.

### Authorization and concurrency

Authenticate every request and scope every lookup to the administrator.
A new login by that account can resume. An ID alone grants nothing.
Require CSRF-protected POST for changes and photo reads. Serve no-store
responses. Keep draft contents out of cookies, persistent browser storage,
URLs, diagnostics and logs. Reload by opaque reference without replay.
Recheck revocable login identity under the short SQLite writer on every
mutation. Issue a fresh opaque 256-bit cryptographically random revision
at creation and every committed autosave or Rename. Never count, derive
from time or reuse a prior revision. Compare owner, draft ID and rendered
token atomically for autosave, Rename, confirmed Delete and Save inactive.
Require exactly one match. Update token, content and timestamp together or
consume the row on success. Rollback preserves the last acknowledgement.
Both restore paths revoke even archived cookies and matching revisions.
Reject old forms even after another tab signs in and makes new changes.
Never upsert missing drafts. Discard late results after navigation,
mutation, logout or deletion. Resolve uncertain responses by reading
current state before retrying. Stop queued writes on conflict or
revocation. Never automatically replay or rebase a stale mutation.

Keep browsing history (up to 32 locations for Back) and pending input
page-local. Use a compact authenticated review digest bound to the login,
web process, draft ID and revision, ordered choices, decisions, current
evidence and settings. Keep it in the preview page only. Reject stale
proof on change, logout, session expiry, revocation or web restart.
Resume requires a new preview. Retire expired sessions under existing
authentication rules. Drop samples and review state on invalidation or
page exit. Close connections, descriptors and disposable workers on
completion, failure, disconnect or deadline under #245. No server cache
requiring abandoned-tab cleanup. Never hold a transaction across IPC.
Keep aggregate per-action budgets including failure paths. A listing and
requested photo list may be separate actions. No background crawl or retry
loop. Identify the failing group when known.

Reuse the runtime-only reader for every media operation, including exact
lookup and new folders. Allowed roots carry paths only. Require explicit
Local or Network context for entry, preserve it across navigation and bind
it to each choice. Existing mounted locations retain their kind even on
failure. Never offer a local retry for a missing mount or allow a declared
mounted scope to be retargeted through direct entry. Preserve the host
obligation to separate local roots from mountpoints. No auto-detection
from path strings or a successful directory listing.

Use the [group contract](composition-and-catalog.md#picker-scope-and-overlap-246)
and bind preview to the full ordered choices, accepted coverage and effective
settings. Verify the review digest on Save. Recheck before
commit. For confirmation recompute the saved review including active selection
and use #245 activation with its original deadline. Fail closed on any
mismatch. Neither draft nor review confers file or display authority. The
same controls serve both routes without privileged HTTP operations or a
client-selected mode flag.

## Local visit authority (#239)

Mount the same Flask app under `/local/` using WSGI `SCRIPT_NAME`, including login,
redirects, forms, errors, fetches and media URLs. Shared public static assets
carry no authority. Select the session boundary before loading credentials.
Require a live visit even to start local login. Missing, ambiguous, expired or
mismatched proof fails closed within that namespace. Never redirect to remote
login, accept a remote session there or accept local credentials on ordinary
routes. Neither Host, peer address, forwarded headers nor a route grants entry.

Pin one canonical scheme, host and effective port from trusted #131 settings
only when they identify a unique reachable appliance origin. Prefer the
actual loopback listener for direct HTTP when trusted. A wildcard bind,
host pattern or backend proxy port alone cannot identify an origin. Otherwise
require `WEB_LOCAL_ORIGIN` consistent with transport and Host policy.
Reject credentials, paths beyond root, query and fragment. Use the external
HTTPS origin through the configured proxy with ordinary certificate and name
validation. Never downgrade or bypass the proxy. Unresolved authority disables
local entry with actionable feedback while remote control remains available.

Runtime creates fresh unpredictable proof for one visit and installs it through
private browser supervision before first local navigation. Unit A supplies
the cookie parameters in memory. Unit C delivers and rechecks the proof
through Chrome's private pipe. Only visit-bound responses allow same-origin
framing inside the kiosk shell. They retain a sandbox and deny nested frames.
Ordinary control responses still deny embedding. Scope the proof
(`postcardscene_visit`) and session (`postcardscene_local`) to `/local` as
host-only HttpOnly session cookies with SameSite=Lax and Secure on HTTPS.
Use a separate per-visit signing salt.
Flask binds that session to the visit and checks both on every protected
request. Retain normal administrator login, strong session protection, expiry,
throttling and CSRF. Keep proof out of script, URLs, arguments, diagnostics,
logs and durable state. The signing key stays exclusively with web.

Use one AF_UNIX seqpacket connection per request to `/run/postcardscene/visit.sock`
with the panel listener's UID, directory and socket protections. Web verifies
the runtime peer UID before sending proof. Cap active requests at 16 and
web socket waits at 500 ms per call. Limit exchanges to this visit's validation,
operation lifetime and guided **Show on frame** outcome. A media operation
registers a fresh 16-byte request identifier on this connection. The first
packet on each related photo or video connection carries that identifier.
A queued open needs a live matching request. Retirement shuts down the
runtime write half and waits for web EOF, reader cleanup and the writer fence. Web cannot mint a
visit, command the display or extend inactivity. Leave panel status v3 unchanged.

Return, inactivity expiry and browser failure retire only the local
visit. [#331](operating-modes.md#local-use-and-inactivity) defers Sleep during local use. Preserve remote sessions. Missing or expired visit proof denies local
authority. Runtime retires the affected local context. An unbound request
cannot dismiss another visit. During a live visit the following rules apply.

- Invalid credentials keep the local login form, normal feedback and throttling.
- Committed Logout from either interface or password reset revokes all signed
  administrator sessions. On Logout contention preserve authentication and
  the #275 warning and CSRF-protected 503 retry in the same namespace.
- On detected login revocation or expiry, stop protected work, cancel active
  previews including stalled streams, retire buffered video and preview audio
  and return to local login. Keep the visit and its inactivity deadline.
  Test remote Logout and reset during unmuted preview separately from Return.

Unit A makes local reads query-only. After waits and under `BEGIN IMMEDIATE`,
recheck administrator identity, deadline and connection (zero-wait poll)
before mutation. That final authorization orders the write. Keep transactions
short and never wait for IPC, browser teardown or media transfer under the writer.

Retirement immediately closes admission and connections, including queued
retries and new ranges. Revocation first prevents commit. An authorized writer
can still finish even if its response is lost. Probe `BEGIN IMMEDIATE` without
waiting on retirement and restart. Busy, timeout or failure leaves retirement
unconfirmed. Test both orders with suspension through Return or expiry and restart.

Reserve one guided selection on its request connection before acquiring the
writer. Report commit or known rollback only after releasing it. Disconnect,
uncertain commit or a five-second timeout without a confirmed result closes
admission with outcome unknown. Never infer success from the selected Sequence
or replay the request. Reject stale replies across visits and restarts.

## Local panel control (#113)

The runtime owns `/run/postcardscene/panel-control.sock`: Linux AF_UNIX
SOCK_SEQPACKET, one JSON packet per connection, request/response maximum 1024
bytes. #104 / PR #206 established the exact `status` action. #115 Unit A updates
both ends to strict v3 on the same socket and removes `protection_sleep` from
configured status. Only fixed panel status and outcome fields leave the process.
No mutation actions, backend arguments, paths, schedule fields or raw tool output
are accepted. There is no v1/v2 support, negotiation or screensaver status.
An unmatched version leaves live status unavailable and Display settings usable.

The pre-existing directory must belong to the non-root runtime UID with mode
0700 (socket 0600), or 0750 (socket 0660, directory GID). Only the runtime owner
can replace the endpoint; SO_PEERCRED permits the owner UID or the configured
directory group's primary GID. #26 owns eventual web/runtime user/group
provisioning. The runtime holds a nonblocking exclusive directory lock through
endpoint cleanup. It can reclaim only a single-link socket matching that UID,
mode and required group. A Linux datagram probe of the pinned inode must return
ECONNREFUSED and the pathname must still name that inode. A live seqpacket
owner gives EPROTOTYPE even before listen. All uncertainty fails startup.
The runtime never creates or chowns the parent. Clients
have 100 ms I/O bounds and the single listener joins within five seconds.

#114 provides authenticated **Display** with atomic #110 policy replacement.
#218 adds a radio draft with contextual guidance and explicit Save, separate
from saved policy, the runtime's last read and its applied selection. The v3
vocabulary adds `signal_cec`, `awaiting_sleep` and `cec_report`. For this mode
`signal` describes HDMI and `physical` carries only the TV's CEC report when
available. Neither proves physical state. No action or field is added.
The ordinary-Python `panel_client` uses the fixed path/version and status action, one connection/packet per
request, 1024-byte receive bound and 100 ms connect/read/write timeouts without
retries. Invalid responses and socket failures become sanitized unavailable
feedback. Only validated fixed vocabulary reaches templates. Settings saves send
no socket command; unavailable runtime status leaves durable management usable.
The v3 fields `operating_active` and `desired_active` report the same intent and
are both null on joined startup until a decision is adopted. Neither supplies
physical evidence.
Flask never imports/constructs panel hardware owners or invokes their tools.
Unit A retains the atomic save and existing maximum-static setting (default 1800
seconds, inclusive integer range 300–14400, no Off in V0). Stored values do not
change and no migration is needed. Enforcement and the utility saver are Unit B.
Cleanup failure requires runtime recovery and is never retried from Flask. General runtime/playback
IPC remains #29 authority. See [Display guidance](../reference/display.md#display-settings-and-status).
See [wire protocol and operations](../reference/display.md#live-panel-runtime-and-local-control-113).

## Playback observations (#240)

Authenticated Overview and Schedule read this optional status. [Operating modes](operating-modes.md#status-and-journeys) supersedes the binary observation contract below. With playback and
panel power enabled, RuntimeHost owns a separate sibling socket at
`/run/postcardscene/playback.sock`. Reuse the [panel listener](#local-panel-control-113)
directory lock, cleanup, permissions and peer checks. Web also requires the
peer UID to match the non-root runtime directory owner. Keep panel v3 unchanged.

One Linux seqpacket connection takes only the ASCII packet `playback/3`.
The reply repeats that prefix followed by output and worker monotonic nanoseconds, desired and applied modes, phase, reason, Pause, remaining maintenance seconds, recovery state, a fixed code
and, only for `playing` or `paused`, the 64 lowercase hex characters of the
Sequence instance. For a trusted rich Scene append the membership ID in
lowercase hex without leading zeros and one to four ASCII letters in paint
order. A–Y encode the ordered product of image, portrait pair, strip, text,
video with ready, partial, unavailable, truncated, covered. Weather uses
`Z` (ready), `a` (partial), `b` (unavailable), `c` (truncated) and `d` (covered).
Only when reporting Immich photo quality, prefix the layer field with
`+` and permit the additional codes `e–z` followed by `0–9`. In order,
four groups of eight represent image, portrait pair, strip and partial
strip. Each group reports full size, original, preview or mixed full
size and original, each at normal scale then upscaled. Any preview or
upscaling flags the placement. Reject unmarked extensions, a marker
without quality data, other codes and other versions.
Fields use single spaces. Other codes are `idle`, `sleep`,
`setup`, `loading`, `waiting`, `saver`, `paused_saver` and `unavailable`.
Allow at most 256 bytes and 100 ms per socket operation, without retries.
Reject invalid data. No names, media, paths, input authority or commands cross
this boundary. No database transaction spans the socket read.

Web discards future or 30-second-old samples and never caches success. Resolve
only the exact instance against the saved presentation list, using its current
name and distinct display reference. A missing match cannot identify a new
occupant of the same row ID. Keep catalog failures separate and scoped to the
saved selection. General status and transport remain open.

## Individual video preview (#247)

The existing administrator session authorizes browsing and preview within
the same local and mounted roots as photo setup. Remote preview requires
no extra credentials, consent, host enrollment or browser placement checks.
Local preview additionally inherits the [visit boundary](#local-visit-authority-239).
Bind references and readers to that visit. Check visit and login before each
read and release. Cancel stalled readers and responses independently of another
browser pull. Already delivered bytes cannot be recalled. Prove the local
consumer is gone and no further delivery is possible before resuming.
Remote streams retain their own lifetime. Authenticate
each request, including ranges. Preserve CSRF protection for mutations.
Bind access to the chosen recording and session. Never serve arbitrary
paths or expose renderer credentials. Keep responses private and uncached.

Keep filesystem access in runtime. Use isolated reads, no-follow traversal,
pinned regular files and fresh checks of file identity and mount continuity.
Reject replacements and lost mounts without falling back to local files.
Keep the serial photo listener available throughout playback.

Stream incrementally through stock Waitress and Caddy with backpressure,
bounded buffers and controlled concurrency. Bound stalled reads and release
application resources on disconnect, cancellation, failure or completion.
Do not cap recording size or duration, assemble samples, transcode, add a
service or manage third-party memory. Verify seeking, slow clients and
cancellation through the actual serving stack.

A CSRF-protected `POST /setup/video` selects a directory (`kind`, `path`)
and one direct video `name` in an owner-checked `draft`. Recheck mounted
Sources and that draft’s current declarations at selection, on GET and
HEAD, and before reading and releasing each block. A newly reserved Local
folder returns 409 or ends an already-started response early. Keep database
transactions separate from IPC and streaming.
The process retains the last 64 opaque
references, bound to the login and session CSRF identity. A restart or
eviction requires reselection. GET and HEAD use the returned URL. Reject
conflicting browser origin metadata and prohibit cross-origin resource
use. GET accepts a single byte range. Malformed or multiple ranges return
400 and unsatisfiable ranges return 416 with the current length.

After peer verification the photo listener hands off `video:` requests
to at most two supervised readers. Each reopens through the shared pinned
file boundary. Recheck directory, file and covering mount identities before
returning each requested block (up to 64 KiB). Allow four seconds per open
or read and fifteen seconds between pulls. A late failure truncates the
declared response so the client detects incomplete delivery. Waitress uses
a 512 KiB output high watermark and one request of lookahead for disconnect
detection. Backpressure can suspend WSGI iteration until the client drains
or disconnects. The runtime reader expires independently.

A local GET retains its visit connection until WSGI close. Each active
local stream uses one watchdog within the existing two slots. It checks
the connection, signed login lifetime and current administrator every
100 ms. On cancellation it shuts down just the socket behind the pinned
Waitress disconnect callback. Waitress owns buffer cleanup and wakes the
blocked writer. Keep the watchdog through the final queued block.
Validate the bound callback, live channel and socket before streaming.
Cancel only the original request on that connection. A failed interruption
reports a fixed diagnostic and retains the visit fence while bytes remain queued.
The isolated browser world checks
login once per second via a visit-only HEAD request to `/local/.session`.
On revocation it clears the player and document before navigating to local
login. A failed check retires the visit. Checks never renew inactivity.

## Authentication, network exposure, and secrets

Initial authentication should be simple and appropriate to a self-hosted appliance.

Expected initial authority:

- administrator
- optional viewer/operator only when a concrete need appears

Issue #15 uses a single SQLAlchemy administrator (explicit `0002_administrator` migration), Werkzeug scrypt hashes, Flask-Login strong session protection and Flask-WTF CSRF. Logout/reset rotate its revocable login identity; all sessions are revoked.

Explicit logout reserves the SQLite writer before reading the administrator.
Clear the browser session and redirect to login only after revocation commits.
If the initial login lookup fails, the bounded wait expires or persistence
fails, return 503 with a warning that sessions may remain active and a
CSRF-protected retry. A failed lookup grants no access to administration.

Host CLI commands provision a protected persistent signing file and bootstrap/reset the administrator without database editing.
Initial creation checks the singleton and its draft ownership under the same
immediate writer. If drafts survive a missing administrator, refuse creation
and direct the operator to recovery. Password reset retains draft ownership.
Cookies are HttpOnly/SameSite=Lax, age-bounded to 12 hours; Secure is transport-derived in production and configurable for development. [Managed recovery](../reference/runtime.md#local-administrator-recovery-133) owns the installed procedure; [Development](../development.md) covers local setup.

### V0 secret authority and credential persistence (#133)

V0 does not implement or permit persistence of long-lived third-party provider
credentials: no provider passwords, API keys, bearer tokens, client secrets or
similar credentials in SQLite, trusted `/etc/postcardscene/config.py`, URLs,
Source/Widget JSON or any other persistence surface. Current semantic configuration
validators accept only their owned fields; trusted executable host configuration
and free-text URLs are not a secret detector. Operators must not embed credentials
in URL paths, queries or fragments either. No feature may use these surfaces as a
credential store. There is no encrypted credential table, vault, keyring, KMS or
master-key hierarchy in V0.

[V1.3](connections.md#authority-and-persistence) proposes the first exception
for built-in provider tokens only. See its [outbound policy](connections.md#outbound-authority).

The first credentialed V1/V2 integration must introduce a separately reviewed
credential-at-rest design under #29 security authority **before persistence**.
It must define authenticated/encrypted storage, key authority, backup/recovery and
re-entry for that concrete provider. The session signing key is not an encryption
master key.

The protected 32-byte signing file is the sole signing/verification authority.
Configured `SECRET_KEY` and `SECRET_KEY_FALLBACKS` are non-authoritative. Missing
keys fail normal requests closed; unsafe or corrupt keys fail startup. Ordinary
startup never creates or replaces lost authority. Key loss/corruption is not
password recovery: it requires explicit installation/recovery action. Initialization
never replaces existing authority. Key bytes belong only in the protected file,
process memory and the sensitive #27 archive, never SQLite, trusted config,
command lines, logs/status/doctor output or release artifacts.

Administrator passwords remain scrypt hash-only; the local host-authorized CLI
prompts without echo and offers no plaintext persistence or web recovery bypass.
Reset changes only the password hash and persisted session identity, revoking all
previous browser sessions while preserving unrelated durable state. Errors and
diagnostics must not disclose passwords/hashes, session identities, key bytes,
session cookies or CSRF tokens. Browser cookies and CSRF form fields remain their
intended protocol surfaces, not diagnostics.

#27's unchanged sensitive recovery set classifies administrator password hash and
session identity as durable SQLite state, `session.key` as durable sensitive secret
authority needed for faithful signing continuity, and provider credentials as
**none in V0**. For #246 restore keeps matching database/key authority and rotates the
revocable login identity before service activation. Existing
archive manifests contain only the existing identity/classification/checksums,
never secret values.

No external telemetry/analytics is enabled by default.

## Production serving (#131)

`postcardscene-web` runs Waitress 3.x through its Python API in one foreground
process. It reads the shared trusted `POSTCARDSCENE_CONFIG` file, validates before
listening, and starts no runtime workers. Debug/testing are forced off; startup
failure exits nonzero. Flask/Waitress diagnostics use fixed sanitized messages,
without exception text or request-access logging. The factory/CLI remains usable
without production serving settings. See [operations](../reference/runtime.md#production-control-plane-131)
for the exact configuration and installed paths.

Production requires nonempty finite-sequence Flask `TRUSTED_HOSTS`: string
entries without whitespace/control characters, schemes, paths or wildcard `*`.
Leading-dot subdomains remain supported; Flask owns final Host matching.
`SERVER_NAME` supplies neither a bind address nor an allowlist.

`WEB_TRANSPORT_MODE` defaults to `direct_http`; `WEB_BIND_HOST` defaults to IP
literal `127.0.0.1`; `WEB_BIND_PORT` defaults to integer 8080 (1024–65535, no bool).
`WEB_ALLOW_INSECURE_REMOTE_HTTP` is strictly boolean and defaults false.
Direct HTTP trusts no forwarded headers and forces non-Secure cookies.
Non-loopback/wildcard binds require explicit insecure opt-in: credentials and
session traffic are plaintext, suitable only for a deliberately trusted private
LAN, never untrusted networks or Internet exposure.

`reverse_proxy_https` requires binding exactly `127.0.0.1`, trusting only that
peer with count 1 and only X-Forwarded-For/Proto/Host. Waitress clears untrusted
forwarding headers; Flask never applies ProxyFix. Application-visible non-HTTPS
requests are rejected with a fixed 400 response before authentication/CSRF.
Flask validates the rewritten external Host. Secure cookies are forced true;
both modes retain HttpOnly, SameSite=Lax and the 12-hour session limit.
The same-host TLS proxy is operator/install authority; no TLS/DNS/proxy automation
is added. [Waitress options](https://docs.pylonsproject.org/projects/waitress/en/latest/arguments.html)
define the server's native one-hop forwarding semantics.

Installed runtime UID remains `postcardscene`; web UID is `postcardscene-web`
with primary group `postcardscene`. Web receives no runtime DRM/render/video/audio/
CEC/input groups and no `/run/postcardscene-wayland` authority. Its primary GID
satisfies the existing panel SO_PEERCRED check: runtime-owned `/run/postcardscene`
is 0750 with shared group, and `panel-control.sock` is 0660 with that group.
Web can send the fixed panel protocol but cannot replace runtime directory files.

Private signing authority defaults to `/var/lib/postcardscene-web/session.key`:
web-owned parent 0700, key 0600, exactly 32 bytes, regular file, no symlink or extra
hard link. RuntimeHost never reads it. Shared SQLite state stays under
`/var/lib/postcardscene` with group `postcardscene`. #26 provisions the identities,
secret via existing auth CLI as web UID, and exact DB/WAL/SHM modes/umask; #125/#26
must prove two-UID database operation without web graphics authority. Application
startup performs no recursive chmod/chown repair. #27 owns sensitive backup/restore.
#125 packages the [independent web unit](../reference/runtime.md#installed-web-service-125)
with no capabilities or device/Wayland access, read-only signing authority, and
writes limited to shared state plus private temporary buffering. Network and
fixed panel-client access remain available. #26 installs/provisions it; #29/#134
retain the final privilege audit.

## Control-origin abuse protection (#132)

The single-process Waitress service owns one memory-only login limiter keyed only
by `request.remote_addr`, after #131's server boundary. Five failed submissions
per IP fit in a rolling 300-second monotonic window; the fifth returns ordinary
401 failure, and later POSTs return 429 with whole-second `Retry-After` (1–300)
until the oldest failure expires. Success clears that IP's history. Invalid form
submissions count as failures; CSRF rejection remains 400 without password
verification. Already-limited POSTs are rejected before form/CSRF processing.
All login failures and throttles use the same fixed message and blank credential
fields. Known and unknown usernames both verify the single administrator hash.

Short locked memory operations reserve capacity before verification; no lock is
held across password hashing or database I/O, and no sleep/delay is inserted.
In-flight attempts reserve failure slots, with a one-second retry when only
pending attempts exhaust capacity. At most 256 IP entries are retained. Expired
idle entries are removed first, then the least recently active entry without an
in-flight attempt is evicted (ordered access/completion breaks ties). If all 256
entries are in flight, new IPs receive a one-second retry. Restart clears state;
shared NAT clients share a budget and IP churn can evict histories. This is bounded
appliance abuse resistance, not distributed or Internet-scale protection.

One response hook covers control/login/static/error responses with `nosniff`,
`Referrer-Policy: no-referrer` (same-origin on HTTPS for Flask-WTF), `X-Frame-Options: DENY`, and Permissions-Policy
camera/microphone/geolocation/payment denials. CSP uses `default-src 'self'`,
self-only scripts/styles/fonts/connections, `object-src 'none'`, `base-uri 'none'`,
`frame-ancestors 'none'`, `form-action 'self'`, and no frames or workers.
Images allow only self and `data:` for vendored Bootstrap's embedded SVG controls.
The template inventory has no inline script/style/event handlers; first-party
control.js and Bootstrap/CSS need no nonce, hash or unsafe-inline exception.
No remote asset origins are allowed. This policy covers the control origin only,
not projected web scenes. Non-static responses retain `Cache-Control: no-store`.
Flask emits no HSTS; the external same-host HTTPS proxy owns it where appropriate,
while supported direct HTTP and #15/#131 session/cookie semantics remain intact.

## Privilege boundaries

The normal Flask service must not run with broad root privileges.

Potential privileged/device operations include:

- display/GPU/CEC/DDC device access
- service/install operations
- future controlled mount changes

Prefer normal Linux group/device permissions where possible. If elevation is necessary, use a narrowly scoped helper/service exposing only exact allowlisted operations and validated arguments.

Subprocesses should be invoked with argument vectors rather than untrusted shell construction. Avoid `shell=True` for application-controlled external commands.

## V0 trust-boundary audit (#134)

This implementation audit starts from `b10808db4c669cf0597a70fb1ef6f7165aa95d23`
and consumes #22/#64/#83/#111/#124/#125/#131–#133. It covers shipped capabilities,
including those awaiting runtime/physical integration; it does not certify a
release candidate, dependencies, artifacts or backups (#135). Outcomes are
`clear`, `hardened here`, `blocking issue required`, and `physical evidence`.
Test paths below are relative to `tests/`; they identify regression evidence,
not physical device proof.

| Boundary / ingress | Validator / owner | Authority granted | Process / UID boundary | Public diagnostic exposure | Regression evidence | Outcome |
| --- | --- | --- | --- | --- | --- | --- |
| Web Source URL and detached target | `web_selection` exact URL-only schema; `WebRenderer`; Chromium caller/final-URL validation | HTTP/HTTPS navigation, including intentional LAN/loopback targets; no userinfo, extra headers, cookie/token injection or arbitrary CDP | Untrusted runtime Chromium; no Flask browser work | URL hidden from target repr and renderer errors; full URL only in authenticated Source management | `test_web_selection.py`, `test_web_sources.py`, `test_web_renderer.py` | `clear` |
| Browser startup/profile/CDP | `ChromiumLaunchSpec`, context-marked `Profile`, `_cdp.PageControl` | One private profile/process/control session; deny downloads before content; reject caller file/script/data/extension/internal schemes; no broad file-access flags | Distinct trusted-image/untrusted-web roots and groups; runtime UID, separate from web signing authority; minimal child environment | No URL/profile/token/CDP port or raw browser output; private CDP logger does not propagate | `test_chromium.py` profile, launch isolation, malformed metadata/protocol and cleanup cases; download-order/environment assertions strengthened here | `clear` |
| Filesystem Source form/catalog identity | `PathPolicy`, `validate_source`, descriptor-relative traversal; `mounted_source` deepest NFS/NFS4/CIFS coverage | Read only beneath trusted roots; no descendant symlinks/special files; no mount command or root-policy edit in Flask | DB-only control health; runtime catalog and spawned mounted operations | Authenticated Source forms show configured paths; anonymous requests and health/error rows do not disclose them | `test_filesystem_source.py`, `test_local_directory.py`, `test_mounted_source.py`, `test_sources.py` | `clear` |
| Image/video bytes and catalog metadata | Shared no-follow `open_image_item` / `_open_media_item`; fresh Source snapshots; pinned-file mount check | Selected regular file only; image token routes or inherited video FD, never arbitrary media path API | Runtime-owned helpers; private image loopback server and mpv socketpair; no Flask media serving | Fixed failures, no original path/token in HTTP errors or access logs | `test_image_safe_open.py`, `test_image_delivery.py`, `test_video_file.py`; `test_catalog_metadata.py` decoder-open race and mounted-local rejection | `hardened here`: metadata now uses the existing pinned opener instead of reopening a checked pathname |
| Installed identities, DB and panel socket | Versioned units; `install_host.preserved_identities`; doctor identity checks; `PanelControl` / `panel_client` | Shared SQLite/WAL/SHM and strict status-only v3 protocol; no live endpoint replacement | `postcardscene-web:postcardscene` versus runtime `postcardscene`; web has no supplementary device groups, capabilities or Wayland access; parent 0750, socket 0660 | Closed panel vocabulary only; no device selector/backend argument crosses the socket | `test_web_service.py`, `test_panel_control.py`, `test_display_ui.py`, `test_doctor.py`; existing `scripts/smoke_native_install.py` two-UID Linux lane | `clear` for software; device behavior is `physical evidence` |
| Config, status, errors and logs | Trusted config loader; typed runtime/status results; production `safe_diagnostics`; auth/recovery and doctor owners | Host configuration is executable host authority, never web-editable; public results grant no new authority | Signing key private to web; runtime configuration contains only its selected fields; no full parent environment to graphics children | No signing/password/hash/session/cookie/CSRF authority, raw CEC/DDC selectors, arbitrary environment, subprocess output or secret command lines in application diagnostics | `test_auth.py::test_known_diagnostics_and_errors_do_not_disclose_auth_values`, `test_web_server.py`, `test_runtime_service.py`, `test_configuration.py`, `test_resource_health.py`, `test_power_command.py`, `test_doctor.py` | `clear` |

### Complete application-owned subprocess inventory

The audit inspected Python `subprocess`, `multiprocessing`, `os.execve` and the
packaged systemd/labwc launch assets, including indirect users of shared runners.
Every external invocation is an argument vector; none uses `shell=True` or
constructs an untrusted shell program. Trusted host executable/package choices
are separate from Source/Widget/HTTP input. Python `-c` installation snippets are
fixed shipped code, not user command strings. Build/CI smoke scripts are tooling,
not V0 appliance entry points. Existing privileged lifecycle commands are listed
for completeness only; #134 adds no root command, sudo rule or setuid helper.

| Family / ingress | Validator / owner and granted authority | Process / UID | Output and cleanup boundary | Regression evidence | Outcome |
| --- | --- | --- | --- | --- | --- |
| Chromium (`chromium/_launch.py`) / host launch spec, validated target | Absolute package launcher, code-owned flags, private profile; URL travels only over private CDP | Runtime, separate pinned process group per context | stdout/stderr discarded; failed group retirement retains profile/process ownership and blocks replacement | `test_chromium.py`, `test_web_renderer.py` | `clear` |
| mpv playback (`video_player.py`) / pinned media FD and audio policy | `command_words`, read-only regular FD, `AudioPolicy`/`intended_device`; no config/scripts/autoload/references; fixed IPC operations | Runtime, pinned process group, inherited media and socketpair FDs only | No media filename in argv; stdout/stderr discarded; cleanup uncertainty prevents replacement | `test_video_player.py`, `test_video_file.py` | `clear` |
| mpv surface probe (`mpv_probe.py` through `_capability.HelperProcess`) / host launcher | Inert native-Wayland surface; no media/audio/scripts | Runtime pinned group | Capped private Wayland trace, fixed status; retained cleanup authority | `test_graphics_helpers.py`, `test_graphics_surfaces.py` | `clear` |
| GTK overlay (`overlay.py` through `HelperProcess`) / fixed helper and control state | Absolute system Python, packaged helper, bounded closed JSON/action protocol | Runtime pinned group, private inherited pipes | stderr discarded; protocol text never rendered as an error; failed retirement blocks launch | `test_graphics_helpers.py`, `test_graphics_input.py`, `test_controls.py` | `clear` |
| labwc and input emitter (`graphics/cli.py`, packaged XML/systemd) / host seat and local keys | Fixed `execve` vector, packaged config, allowlisted seat environment; fixed emitter path plus one typed action; no autostart/shutdown commands | Graphics/runtime UID; input socket inside owner-only 0700 Wayland root | Launcher/emitter failures fixed; labwc's own journal output is host diagnostics, not a public application feed; systemd owns cgroup retirement | `test_graphics_session.py`, `test_graphics_input.py`, `test_runtime_service.py` | `clear`; real seat/device behavior is `physical evidence` |
| wlr-randr (`output_probe.run_command`) / selected HDMI connector and advertised mode | Fixed `/usr/bin/wlr-randr`; bounded connector/mode parsing; output owner and shared mutation guard | Runtime; doctor may query only under appropriate runtime identity | Capped stdout, discarded stderr, safe connector/mode codes only; failed reaping is fatal shared cancellation before guard release | `test_graphics_output_command.py`, `test_graphics_output.py`, `test_output_monitor.py` | `clear` |
| CEC, DDC, signal (`power/_command.py`) / host selectors and panel intent | Fixed cec-ctl/ddcutil/wlopm; bounded `/dev/cecN`, DDC number/bus, selected HDMI-A-N; TV power, D6, or signal operations only | Runtime device groups; never Flask; signal shares output mutation guard | Capped capture/private signal trace; fixed result vocabulary; unreaped command latches owner against another command/backend | `test_power_command.py`, `test_power_backends.py`, `test_panel_coordinator.py` | `clear`; physical confirmation is `physical evidence` |
| Mounted scan/metadata, image-frame, mounted-video helpers (`mounted_source.py`, `image_delivery.py`, `video_file_worker.py`) / validated Source and selection | Fixed Python spawn targets, shared path authority; image helper token routes; video SCM_RIGHTS transfer | Runtime children, private Pipe/socketpair; image listener loopback only | Fixed IPC failures; bounded terminate/join/kill; incomplete traversal never authorizes deletion; unreapable read helper is an error, not successful cleanup | `test_mounted_source.py`, `test_catalog_metadata.py`, `test_image_delivery_lifecycle.py`, `test_video_file.py` | `hardened here` for metadata read authority; other launch contracts `clear` |
| Doctor child and systemctl query (`doctor/bounded.py`) / closed check identifiers | Fixed check functions/unit names; systemctl show and read-only graphics query; no dynamic config execution | Invoking host identity; no impersonation/device escalation | Child stdout/stderr suppressed; capped tool result, closed schema; check process group killed at deadline | `test_doctor.py` | `clear` |
| Backup worker and restore systemctl (`backup/__init__.py`, `restore_host.py`) / owned operation/path | Fixed isolated Python module and operation; fixed managed unit set; destination validation remains #27 | Existing web-UID CLI/oneshot; restore is explicit root host operation, never Flask | Worker stderr discarded, bounded result pipe; inherited mutation lock prevents duplicate mutators; restore failure remains fail-stopped | `test_backup.py`, `test_backup_scheduled.py`, `test_restore_host.py`, `test_restore_execution.py` | `clear` for launch boundary; archive/recovery audit excluded |
| Native preflight (`install_preflight.Host.command`) / fixed host/package/tool queries | Closed distro/tool/package selectors; systemd-detect-virt, dpkg/dpkg-query, apt-cache, APT index targets, GPG/GPGV, systemctl, Python/GI and tool-version probes | Existing host-admin preflight | Minimal environment, capped capture and fixed reports; group cleanup on exit/deadline | `test_install_preflight.py` | `clear` |
| Managed install/remove/update (`install_command.command`, `install_host`, `install_services`, `install_update*`) / authenticated shipped lifecycle code | Fixed apt-get, user/group provisioning, systemd-tmpfiles/systemctl, isolated Python venv/pip/Flask/schema helpers; package/path/phase authority owned by #26 | Existing root CLI; explicit runtime/web child UID with supplementary groups cleared | Noninteractive output discarded or bounded; interactive admin password prompt never puts password in argv; fixed CLI errors; inherited update/recovery lock and fail-stopped phase ownership | `test_native_install.py`, `test_update_transaction.py`, `test_update_recovery.py`, installed-Linux lane | `clear` for launch boundary; artifact/update audit excluded |

### Findings and deliberate residual limits

The local finding is a check/open race in catalog image metadata: Pillow formerly
received a pathname after validation. A regression reproduced reading an outside
image when that name became a symlink. Metadata now passes the existing pinned
no-follow stream to Pillow, checks the opened mount for mounted Sources and
rechecks that descriptor's freshness. No new filesystem policy or decoder exists.
The audit found no substantial finding requiring a blocking issue.

LAN/loopback web targets are intentional browser network authority. Normal page
scripts and browser-origin rules still apply; V0 supplies neither a network
allowlist nor a server-side fetch/proxy/scanner. Do not configure credentials in
URLs or sign the kiosk into administration. One replaceable untrusted profile
shares ordinary site state across Sources; there is no per-Source isolation or
supported login/session provisioning.

Loopback CDP is private from the LAN and application API, **not Unix-UID-authenticated**.
Its random port and protected metadata do not constitute isolation from malicious
local host processes. Trusted/untrusted browser groups run under the same runtime
UID; OS/browser compromise, hostile host administrators and local process inspection
are outside this frozen boundary. Browser sandbox/TLS protections are not disabled;
the URL validator and profile separation are not a generic OS sandbox.

Host-controlled media roots/ancestors and Linux mount administration remain trusted.
The deepest mount and pinned-file checks reject local fallthrough, but do not
authenticate server/export identity at the same mountpoint or freeze in-place
file writes. Read-only helpers cannot be guaranteed reapable during kernel
uninterruptible sleep; they report incomplete/error and rely on outer host/service
recovery. Mutable renderer/panel/output ownership instead fails stopped as above.

Application diagnostics discard or sanitize child output. The directly exec'd
labwc service retains native protected journald diagnostics under #62; it receives
fixed launch/configuration authority, not configured URL/password arguments.
Do not expose that journal, private profiles or process command lines as a public
status feed. #66/#116/#127 retain real package, seat, device, HDMI and panel evidence;
software tests and the installed-Linux lane cannot close those gates. #135 retains
exact-candidate security/dependency closure.

### SceneCanvas video authority (#189)

The audit above includes the mpv reference. #93 C2 uses the
[trusted SceneCanvas media endpoint](rendering.md#composable-video-contract).
Only the pinned FD is reachable, through an exact tokenized route with validated
Host, origin and single byte ranges. The page and video share an origin but
responses prohibit cross-origin sharing, sending referrers and caching.
Chromium accepts only closed video commands against the exact trusted document,
not caller-supplied scripts. Neither the admin app nor the separate untrusted URL
context gains media, browser or process authority. The trusted browser launches
muted unless host configuration selects an explicit Raspberry Pi HDMI PCM.
The selected route is not a media command and cannot be changed by Widget
settings or CDP transport values. Audio controls modify only the active trusted
video. The #134 audit did not cover this later #76 path.

C3's Chrome launcher and profiles come only from trusted host provisioning.
Ordinary browser retirement uses the native pinned process group. The existing
runtime service's [control group](graphics-and-panel.md#managed-native-lifecycle-93-c3a)
owns whole-unit termination. Profile metadata, singleton links and temporary
files authorize neither process signals nor deletion. Flask and remote content
gain no service authority.
