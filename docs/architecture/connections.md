# Connections, credentials and cached data · V1.3

[Architecture](../architecture.md#architecture-map) · [#311](https://github.com/stef-k/PostcardScene/issues/311) · [Sources journey](../ui-design.md#connection-management)

[V1.6 #314](feeds-and-data.md) revises shared execution and delivery for
all periodic information Sources. [Immich](immich.md#refresh-and-fair-playback)
shares capacity and keeps its own media and traversal rules.

## One vertical slice

Use one fixed [GitLab project issues read](https://docs.gitlab.com/api/issues/)
as the numeric JSON case for #314. It exercises private and public hosting,
empty lists and [header authentication](https://docs.gitlab.com/api/rest/authentication/)
without choosing a Weather service or building a mapping UI.

- From Sources offer **Project issues (JSON)**. Take a name (existing rules),
  HTTPS origin, project number (positive signed 64-bit decimal), Public or
  Approved private network, Anonymous or Token, cadence and enabled (default
  on). Network and authentication are independent. Default to Public and
  Anonymous. Explain that Test and enabled refresh disclose the project
  number and appliance address to that server.
- GET `/api/v4/projects/{number}/issues?state=opened&order_by=created_at&sort=desc&per_page=1`.
  Request JSON. Send only `PRIVATE-TOKEN` for Token, recommending an
  expiring read_api token limited to that project. Never follow pagination.
  Require a list of zero or one object. Keep only the positive signed
  64-bit integer `iid` (no boolean) as the latest visible open issue number.
  Zero rows means **No open issues visible**, never proof of project access.
  A 404 can mean absent or hidden. Ignore extra object fields after validation.
  Do not retain titles, links, authors or response samples.
- Show that number or empty state in saved Source details. Test returns only
  success/empty or a fixed failure. Prove the same local read during playback
  with a disposable trusted presentation fixture. Ship no GitLab Widget,
  external test dependency or general request builder.
- A Source owns one connection. Widgets reference it and keep independent
  choices. #312 owns location, forecast days, attribution, units, preview
  and saver reuse. #313 owns Immich versions, read scopes, paged browsing,
  connection-scoped native IDs, revocation and separately bounded on-demand
  media delivery. Never force video through the metadata cache or filesystem
  catalog. [#314](feeds-and-data.md) extends these transport, disclosure and cache rules for feedparser over fetched bytes, safe XML and text,
  multi-feed selection, mappings and redacted samples. Apply destination
  checks to each future page or asset. Require reviewed provider limits
  before extending types, paths, authentication or budgets.
  #322 follows #311 before Weather. Leave #318 and the editor untouched.

## Outbound authority

[OWASP's SSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
motivates checking every answer and refusing redirects. A browser navigation
allowed by `validate_web_source` grants no authority to read on the server.
Use one small Requests transport for built-in GETs. Apply identical policy
to Test, Retry, refresh and later previews. No fetch from Flask or Chromium.

### Enrollment

Accept only an HTTPS origin with optional final slash. Parse once into
scheme, host and effective port. Reject whitespace, controls, backslashes,
userinfo, escapes, zone IDs, query, fragment, extra path, empty or nondecimal
ports and ambiguous authorities. Use lowercase ASCII DNS names (at least
two nonempty labels, 1–63 letters/digits/hyphens each, no edge hyphen,
253 total, alphabetic final label, no trailing dot), canonical dotted
decimal IPv4 or bracketed IPv6 normalized to compressed form. Reject legacy
numeric forms. Use absolute DNS lookup without search suffixes. Default
443, normalize explicit 443. Build the target solely from validated fields.

Public permits only 443. Private requires **both** explicit administrator
selection and host approval like the local CEC opt-in. The host administrator
installs `/etc/postcardscene/provider-origins` under the file rules below.
One ASCII line per grant, single spaces separating built-in kind
(`project_issues` here), canonical HTTPS origin including explicit port
1–65535 and one exact private IP without brackets. Allow at most 32 distinct
lines, LF terminated, no wildcards, duplicates or subnets. Multiple addresses
require separate grants. Reject malformed files as a unit for private use.
Missing means no grants. Never learn approvals from DNS or a restore.
Show the required entry format and ask the host administrator to verify
the service address independently. No in-app file write.

Stop runtime before changing grants, atomically replace or remove, then
restart to reload and drop prior jobs/data. Bind each private enrollment
to the sorted matching grant set. Compare with the current
set before every operation. A mismatch blocks all use of that saved
binding, including Test and Retry. Save the reviewed new set with new
credentials before using it. This is a current allowlist, with no history.
Restoring the exact previous grants deliberately reauthorizes unchanged
bindings on restart. For permanent revocation remove the stored token
and revoke upstream. Never switch modes automatically. A self-hosted service needs
a verifiable certificate even on a LAN. Use an operator-managed HTTPS
front end when necessary. No plaintext fallback or trust-on-first-use.

### One connection attempt

1. Resolve A and AAAA afresh inside the timed worker, or use the literal.
   Require a complete nonempty set. Allow authoritative no-data for one
   family, fail on lookup errors, partial failure or any forbidden member.
   Check parsed bytes against both [IPv4](https://www.iana.org/assignments/iana-ipv4-special-registry/)
   and [IPv6](https://www.iana.org/assignments/iana-ipv6-special-registry/)
   special-purpose registries. Ship reviewed prefix exclusions with the
   code, no live registry dependency or reliance on version-specific
   `is_private` alone. Public requires global unicast (IPv6 within
   2000::/3), excluding every listed special block. Private admits only
   individually granted RFC1918 or fd00::/8 addresses for that kind and
   origin. Reject mixed scopes, unspecified, loopback, link-local including
   metadata, shared space, multicast, broadcast, documentation, reserved,
   mapped, translation and transition ranges and the appliance's own
   interface addresses in both modes. Fail closed if local enumeration fails.
2. Select the lowest allowed address (IPv4 first). One fresh socket to
   that numeric address, no second hostname lookup, fallback, pooling across
   attempts or implicit proxy. Check the peer before HTTP. Preserve original
   authority in Host including nondefault port, DNS name in SNI and original
   host for certificate verification (IP SAN for literals). Use the host
   system CA bundle, normal chain, validity and name checks. No override.
   [urllib3's hostname controls](https://urllib3.readthedocs.io/en/stable/advanced-usage.html#custom-sni-hostname)
   support separating transport address from identity. Prove this through
   the actual Requests adapter and locked dependencies.
3. Disable environment trust, netrc, cookies, automatic authentication,
   retries and redirects. Send only the built-in request with fixed headers,
   identity encoding and the credential for that exact approved operation
   after TLS verification. No caller-supplied headers or ambient sessions.
   Reject every 3xx, even same-origin, without preparing a next request,
   reading its body or exposing Location. Use a streaming adapter directly
   to avoid Session redirect preparation. Never reuse stored credentials on a
   changed binding. Test with a stored token accepts only the saved target.
4. Trust host DNS infrastructure, routing, CA administration and intentional
   choice of service. The address gate controls socket destinations. It
   cannot infer transparent NAT, private routing of public space or upstream
   relays. Require host egress controls on such networks. An approved service
   receives its token and could misuse it. Avoid broad credentials.

### Budgets and response contract

[Requests timeouts](https://requests.readthedocs.io/en/latest/user/quickstart/#timeouts)
measure inactivity. Enforce ten seconds monotonic from dispatch through
spawn, DNS, connect, TLS, headers, body, parsing and result handoff with
a parent watchdog. Use three seconds each for connect and idle read,
clamped to time remaining. One attempt, no sleeps in a worker. This allows
a short WAN stall while bounding DNS hangs and trickle responses separately
from playback. Kill on deadline even before headers. Report Timeout.

Only 200 with application/json (optional UTF-8 charset), no content coding
except identity. Reject ambiguous framing, truncation, invalid chunking,
unexpected statuses and types. Require a single valid Content-Length or
chunked transfer, never both. Enforce 1 MiB maximum body on declared length
and streaming bytes before parsing, stop on the first excess byte. Bound
headers with the locked HTTP parser's line and count limits. Reject invalid
UTF-8, duplicate keys, nonfinite numbers, trailing documents, nesting over
32 containers or schema mismatch. Enforce depth before recursive processing.
A single result should fit easily. The cap allows metadata overhead while
limiting parser growth, independent of the much smaller published value.
No disk spool, executable content, secondary reads or raw exception output.

## Authority and persistence

Keep the existing scrypt, login revocation and web-only signing key
unchanged. No runtime access to `/var/lib/postcardscene-web/session.key`.
Use the existing two trusted identities. Web accepts and seals credentials,
runtime opens them for authorized requests. Both can technically decrypt.
Do not pass key material to browsers, renderers, child environments,
command lines, config, SQLite or backups. Give a fresh spawned fetch
helper only the single request secret over a private pipe. Disable core
dumps for secret-handling processes and suppress HTTP and SQL value tracing.

### Installation key

Provision 32 OS-random bytes once at fresh install or explicit first
upgrade from the pre-provider schema, as root at
`/etc/postcardscene/provider.key`. Use the existing root-owned 0750
configuration directory, group postcardscene. Both provider files are
root-owned, group postcardscene, mode 0640, single-link regular files.
Verify trusted ancestors, no links, no-follow descriptor metadata and
exact format before use. Publish via exclusive creation, sync file and
directory and never overwrite an unexpected file. Extend install,
update, rollback, restore, doctor and `install_lifecycle.check_configuration`
and purge inventories for these exact names. Preserve existing config
and CEC policy. Never adopt arbitrary files or generate during startup.

Verify only postcardscene and postcardscene-web have the shared group
as primary or supplementary members and no additional file grants.
Refuse provisioning or use on mismatch. Keep web unprivileged and off
devices. This protects a copied database or application archive.
Root, trusted group processes (including same-UID helpers), compromised
services, a compromised browser sandbox reaching host files, memory
inspection and full host backups are outside that guarantee. Keep both
files outside browsable media roots and deny their use as media.
Do not claim isolation between processes sharing a UID.

### Records and mutations

Explicit Alembic upgrade from `0019_rich_scenes`. Keep Source instance,
name, enabled and closed, versioned nonsecret configuration within the
existing 16 KiB limit. Add one dependent row keyed by Source with cascade
on removal, fresh random 128-bit revision, private grant binding if needed,
review-required flag and optional complete binary envelope. Enforce unique
ownership, all-or-none envelope and format lengths. Reject inconsistent
kind, auth mode or missing required envelope at use. No automatic repair.
Keep Widget FK restrictions. No changes to legacy data, drafts or selections.

- Token is 1–512 visible ASCII bytes without spaces. No trimming. Use
  [cryptography AESGCM](https://cryptography.io/en/stable/hazmat/primitives/aead/)
  with the separate 256-bit key, fresh random 96-bit nonce for every seal
  and full 128-bit tag. Store version 1, nonce and ciphertext with tag.
  Authenticate a canonical UTF-8 compact JSON array of version, Source
  instance, kind, network mode, canonical origin with port, sorted grant
  IPs (empty for public), project number and auth mode. This prevents
  swapping across owners or targets. No rollback resistance against a
  trusted DB administrator. Never substitute anonymous access on failure.
- Keep existing token only on identical authenticated fields. On target
  change require a new token or explicit confirmed switch to Anonymous.
  Replace writes a new envelope. Clear means switch to Anonymous and
  remove the envelope in the same commit. Removal drops the row. These
  are logical deletions. Revoke upstream separately, including old tokens
  after rotation. WAL, free pages and historical backups may retain bytes.
- Apply the [selected graph guard](rich-scenes.md#selected-graph-protection)
  on every route including Advanced. A selected dependency permits rename
  only. Switch away before changing credentials too. Invalidate reviews on
  any edit. Require the exact instance and revision for edit, Test of saved
  settings, Retry and removal. Recheck login, local authority, references
  and prior revision under the writer. Perform crypto and host checks
  outside the write. Commit Source, envelope and new revision together.
  On conflict, busy, disk full or failure retain prior state. Never
  silently reapply. Use fresh instance on recreation even with ID reuse.

### Recovery and removal

Preserve the whole-DB online snapshot and exact four-member archive,
including signing key. The DB carries ciphertext. Neither provider file
travels. No new manifest values. Keep archives sensitive. Apply normal
matching package/schema gates and pre-update recovery. Check migrations
and restore with the installed two-UID SQLite/WAL permissions.

On **both** in-place and replacement restore, in the existing staged
invalidation transaction alongside catalog and login/draft revocation,
clear every provider envelope and private binding, rotate revisions and
mark all connections for review. Keep settings, enabled intent and links.
While review is required, reject Test (even with new inputs on that
record), Retry and automatic reads. Only an explicit Save confirming
review of the destination, current grants and re-entered token where
applicable clears the flag. Never clear it via rename or enable alone. Even same-host restore must not
reactivate an obsolete token or target. Preserve local files on in-place
restore. On clean replacement provision a fresh key, no private grants.
Failed restore rolls back under existing recovery rules.

Missing, unsafe or unreadable key blocks token operations only. A failed
tag or unknown envelope version blocks that Source. Discard its data,
show **Credential unavailable** and direct to host repair or Replace.
Never self-heal. A wrong well-formed key is detected on authenticated
open. Allow explicit replacement under a valid key. For planned key
rotation or loss, provide a host-only reset in the managed installer.
Stop services and exclude backup/update/restore, confirm all token
connections need re-entry, transactionally clear their envelopes,
mark review required and rotate revisions **before** atomically installing
a fresh key. Refuse unsafe paths. On interruption keep services stopped
until checked reset completes. Repeating reset before re-entry is safe.
No dual keys or automatic re-encryption. Preserve anonymous records,
signing and administrator state. Safe remove and reinstall preserve files
and DB. Confirmed purge removes managed key with DB, preserves operator
grants like CEC approval and leaves external backups alone.

## Runtime ownership

Use one RuntimeHost component observing shared shutdown, independent of
catalog, panel, schedule and playback. Reuse the private listener lifecycle
and preview worker cancellation pattern. Web exchanges short versioned
AF_UNIX seqpacket messages under /run/postcardscene with exact peer UID
checks in both directions in addition to existing socket permissions.
Limit packets to 16 KiB, one operation each, 500 ms round trip. Reject
unknown fields, versions and oversized packets. No generic fetch or
decrypt verb. Test submits typed fields and optionally length-delimited
secret bytes, never a secret JSON field. Retry names saved identity only.
Status reads sanitized snapshots. Busy or absent runtime returns actionable
unavailable feedback without occupying a web thread for network I/O.

### Work and cancellation

The existing Connections background loop alone admits and starts periodic
work for Project issues, Weather, feeds and mapped JSON. It owns due times,
quota, child supervision, cancellation, retirement, acceptance, replacement
and expiry. Reconcile saved configuration once a second. Keep the 32 saved
connection limit including disabled records. Reject excess before saving.
The listener exchanges bounded commands, cancellation signals and replies
under short protection. It cannot launch periodic helpers or change entries.
Playback, Flask, the schedule and browser never wait on provider work.

#### Turn selection

1. Allow one active periodic HTTP attempt total, including Test, Search and
   each Weather leg. Count saved turns against the two shared saved slots
   and manual Test/Search against the one shared interactive slot under
   [Immich capacity rules](immich.md#refresh-and-fair-playback). Retry
   advances saved eligibility only. Coalesce missed intervals and Retry
   into one due round per Source, including work in progress. Preserve
   the earlier of existing due and first permitted Retry time. Repeated
   clicks cannot change that order or bypass minimum spacing or holds.
2. Select the oldest eligible saved due time, ties by Source instance.
   Skip blocked, suspended or embargoed work without moving its due time.
   Keep the original due time through Weather fallback. If the last periodic
   start was interactive and any saved work is eligible, require a saved
   start next, even if waiting for shared capacity.
   Otherwise give an accepted Test or Search the next turn. Recheck on
   dispatch. If newly eligible saved work must go first, refuse the
   waiting operation promptly. Never make it wait through a second turn.
3. Accept at most one interactive handle from waiting through execution
   and consumption or expiry. Accept waiting only when eligible for the
   very next turn. Return **Waiting** and **Cancel** immediately via the
   existing 500 ms exchange. Otherwise return **Busy**, explain whether
   to finish the current operation or retry after saved work, and give
   known wait times for limits. Reserve no provider quota while waiting.
   Bound waiting by the current attempt's remaining ten-second budget
   plus at most one second for cleanup (11 s absolute maximum from
   submission, monotonic). Polling cannot extend that deadline. Never
   wait behind unresolved settlement. With no active turn dispatch immediately or
   refuse. Fail promptly on new holds, lost authority or failed retirement.
   Drop waiting secrets on every exit, passing them only to the authorized
   helper at start. Execution gets its own ten-second budget.
4. Bind an unpredictable 128-bit handle to operation, initiating login,
   visit, inputs and applicable saved revision. Recheck each operation.
   Poll every second, cancel on edit, navigation, explicit Cancel, visit
   loss or three seconds without polling while pending. Consume once
   within 30 seconds of completion. Drop obsolete or expired results.
   Test and Search affect limits only, never saved health or observations.
   Allow explicit disabled Test subject to grant and restore restrictions.

#### Dispatch and settlement

Use the [existing operating policy](operating-modes.md). Start closed
until settled Presentation or Screensaver. Only when no schedule owner
is configured may runtime alone authorize work. Sleep intent, loss of
policy or shutdown closes admission, invalidates the awake epoch and
cancels waiting and active work before panel waits. Reject Test, Search
and Retry while closed. Keep aging prior eligible observations. Wake
reconciles once. Pause, output loss and local setup alone allow refresh.
Restart cold with no transient authority, handles, cache, holds or backoff.
Schedule all eligible Sources without delaying unrelated content.

At dispatch and result acceptance use the same short ordering as
[display admission](#display-admission). Compare current instance,
revision, exact target and options, grants, credential binding and review
state, enabled where required, awake epoch and cancellation against the
single current attempt or draft. Prepare secrets outside writer exclusion
and compare the exact sealed inputs again inside. Commit the start or
swap locally then release protection before I/O. Cancel obsolete work
when observed. Defer contended saved dispatch to reconciliation.
On writer contention at settlement keep just this turn's bounded result
and original completion clocks. Withhold affected output and retry the
local comparison on reconciliation until resolved or cancelled. Never
block cancellation, expiry, IPC or shutdown. End interactive work with
unavailable feedback on such contention. Discard unverifiable results.
Drop superseded failures as well as successes.
An edit cannot recall an already dispatched request.

- Supervise one fresh killable child directly. Keep the
  [end-to-end limits](#budgets-and-response-contract), private secret
  pipe, address and parser protections. Bound all pipe operations including
  partial frames. Observe cancellation and deadlines at most 100 ms apart
  even under SQLite contention. Never block supervision on database,
  IPC clients, playback, Immich work or browser activity.
- Charge actual dispatches once including cancellations. Receive bounded
  typed quota notices flushed as soon as relevant headers are validated,
  before body processing. Apply complete
  validated restrictions once from receipt, retaining the longest applicable
  hold across edits, malformed responses, cancellation, Sleep and supersession.
  Terminate on cancellation or deadline, escalate to kill after 500 ms,
  reap within one second total. Drain through final available complete
  notices after exit before closing pipes. No knowledge of uncommunicated
  headers is assumed.
- Only after final drain, safe retirement and result settlement may another
  periodic attempt start. On uncertain retirement or drain keep capacity
  charged, close periodic admission, report cleanup failure and propagate
  failed shutdown within the existing 30 s service stop budget. Never
  start a replacement beside an unconfirmed child.

### Time and publication

Use monotonic elapsed time for scheduling and age, UTC for displayed
timestamps localized in application timezone. Whole minutes 5–1440,
default 15 (four routine reads per hour, daily option). First eligible
observation, re-enable or revision change is due immediately. Even rename
discards old observations. Success schedules the next attempt one interval
I after completion. For consecutive transient failure n starting at 1,
retry after min(I, 60 minutes, 1 minute × 2^(n−1)), saturating before
overflow. On 429 or 503 honor a longer valid Retry-After (seconds or HTTP
date converted once), including on Test, across revisions of the same
target. Apply the wider provider scopes defined for Weather and feed/JSON.
Manual Retry makes one attempt due now, coalesces
with running/due work and respects server delay and a one-minute minimum
between saved starts for the revision. No reset of failures until success.

| Completed observation | Local result and next step |
| --- | --- |
| Valid value or empty array | Atomically replace even a previous value with empty, update last success, clear failure and reset cadence. |
| Timeout, DNS failure, network loss, 429, 5xx, malformed, oversized or wrong type | Retain eligible last success and record distinct reason. Apply transient backoff. |
| 401/403 | Drop result immediately. Indicate refused access. Check scope or replace token. |
| Other HTTP response including redirect or hidden project, TLS verification or destination refusal | Drop result immediately. Show specific status class and repair. |
| Missing authority, invalid configuration or failed decryption | Drop result and require repair. Never issue an unauthorized request. |

For the last three rows suspend automatic attempts until Retry or edit.
Always revalidate before use. Keep last success time for diagnosis within
the revision even after data is dropped. Keep latest attempt, fixed reason,
next eligible time and data state separately. Fresh for age less than I
unless a subsequent attempt failed. Then stale until age reaches 3I
(two missed intervals of grace). At exactly 3I discard, including empty.
No usable success means unavailable, initially pending. Never extend expiry
on failure, retries, redraw, clock adjustment or Sleep.

Intervals define normal eligibility. Show actual age and overdue time
separately from blocks and next eligibility. Six timeouts can take a
minute and 32 ten-second reads can exceed five minutes even before
cleanup. Cold panels populate progressively. Never move freshness or
receipt time forward to compensate for waiting or delayed acceptance.

### Immutable observations

Keep due order, holds, backoff, supplier preferences and validators
private to the owner. Publish immutable normalized observations in RAM,
one per Source revision (16 KiB each, 512 KiB total), with value or empty,
identity, supplier and credit where applicable, health, receipt and
deadlines. Keep no raw bodies, durable cache or history. Replace the
affected observation atomically, including on failure or expiry. Age
even without readers. Preserve provider-specific replacement and refusal
rules in [Weather](weather.md) and [feeds and mapped JSON](feeds-and-data.md).

Readers project one consistent batch at one time, checking current
configuration and authority even between owner scans. Omit uncertain,
expired or obsolete bindings immediately on read, including edit/revert,
disable, clear, reset, deletion, ID reuse and credential failure. Reads
never mutate health, values, deadlines, validators or future requests.
Only the owner records faults and retires data. Rich previews sample
locally on existing actions. Setup uses explicit private Test samples.
Only the open [utility preview](utility-screensaver.md#one-path-from-cache-to-pixels)
samples periodic observations live. No preview initiates implicit periodic provider work.

### Display admission

Apply one rule to forced pre-reveal, ordinary Scene and utility updates.

1. A queued candidate has no authority. Finish preliminary browser,
   clock exchange, target and loader checks, protocol mutex acquisition
   and transport readiness waits first. At the ready sender begin a fresh
   timed authority check. Use nonwaiting SQLite writer exclusion before
   reading current committed bindings, then short runtime protection in
   consistent order (activity, policy, observations, document). Use this
   order wherever these protections overlap. Never combine an earlier
   read transaction with a later runtime check. Fail closed on contention.
2. While ordered against commits, withdrawal, cancellation, operating
   intent and document replacement, select one immutable batch for the
   exact output, document, presentation or saver revision and placement
   generations. Recheck credential authority and deadlines. Omit earlier
   withdrawals, reselect headlines and retain independent healthy peers.
   If shared authority is uncertain, authorize no affected output.
   Commit this exact complete view once to immediate nonblocking send
   **at that decision**. Release database and runtime protection before
   I/O. No intervening queue, wait, reusable permission or deferred retry.
   If send would defer, discard and readmit from scratch. Treat ambiguous
   or partial delivery as transport failure under renderer supervision.
3. A later withdrawal may race that committed send even before bytes
   leave. In-flight bytes cannot be recalled. Keep ordered updates, exact
   document and generation checks, acknowledgements, video coverage,
   pre-reveal authority checks and verified retirement. Reject obsolete
   deliveries and timers. Never replay into a new document.
4. Reconcile every second while visible including omitted layers. Clear
   withdrawn data at the next successful reconciliation. Expire local
   permission two seconds after the last successful authority check
   **began**, capped by earlier observation or item expiry. Deduct elapsed
   time through delivery and reject expired packets. Renew unchanged
   content in the ordinary update without repaint, extra heartbeat or
   provider request. Preserve independent stale transitions, media,
   Pause, dwell, history, rotation and static exposure. Recover in place
   with survivors under [Rich Scenes](rich-scenes.md#integration-boundaries).
   Frozen Chromium requires existing supervision and recovery. No physical
   pixel deadline is guaranteed on a frozen display.

Keep credentials, privileged URLs and provider access out of Canvas.

## Control and disclosure

Use authenticated #131/#239 forms with login, CSRF on every command
(including Test and Cancel), same-origin checks, private no-store responses
and existing local visit isolation. Require verified proxy HTTPS or direct
HTTP bound only to loopback with literal loopback Host and matching port
for all connection management. Disable this surface on insecure LAN binds
with setup guidance. Do not rely on a forwarded header alone. Only render
credential controls on allowed transports. Accept secrets solely via a
dedicated POST form field, never query or JSON. Bound form bodies at
16 KiB before parsing. Disable proxy body logging and disk buffering
for these requests. No caching by service workers or browser storage.
Keep operator-entered names and endpoints nonsecret by contract.

Never echo secrets or upstream text in HTML, validation, redirects, cookies,
flashes, ordinary JSON, drafts, previews, exports, logs, status, diagnostic
reports, captures or manifests. Suppress request/header dumps, SQL parameters,
tracebacks and error bodies. Return only fixed reasons and typed fields.
A saved connection's authorized settings page can show its origin. General
status exposes no host, path, raw value or secret-derived identifier.

## Implementation acceptance

Use disposable services, synthetic tokens, controlled clocks and explicit
barriers. Record observations at the affected seams, including failures.
No live customer endpoint, production archive or physical display needed.

1. Through the shipped client use controlled DNS, local TLS and isolated
   routing. Check actual peer, SNI, Host, path and header receipt for public
   A and AAAA and explicitly granted private service. Change the answer
   between validation and connect, then repeat as a new attempt. Require
   the original peer first and fresh refusal next. Exercise mixed answers,
   missing grant, wrong port, loopback, link-local, mapped and own IP.
   Restart with changed grants, verify refusal including manual requests,
   restore the exact original set and observe reauthorization.
   Observe no HTTP to denied targets. Reject wrong-name and untrusted
   certificates before sending the token. Observe one request only for
   same-origin and foreign redirects with a second recording listener.
2. Install and upgrade populated state with existing drafts and selection.
   Verify schema checks, preserved rows, failed upgrade rollback, two UIDs,
   signing isolation, unsafe file refusal and group exclusions. Replace a
   token and observe only the replacement next. Swap envelopes, corrupt a
   tag and remove the key. Verify blocked reads, explicit repair, reset
   interruption, clear and deletion. Inspect DB, archive members and all
   disclosure surfaces with distinct sentinels. Restore in place and clean
   host. Attempt Test and Retry before confirming review. Observe no
   outbound work until reviewed Save with re-entry, then successful
   refresh. Verify preserved remove, reinstall and deliberate purge.
3. With saved playback running, test an edited draft, cancel mid-read and
   change target. Compare durable rows, saved cache, playback generation
   and upstream headers. Reject stale revisions, missing CSRF, expired visit
   and insecure control transport. Race removal with a new Widget reference.
   Confirm refusal without partial changes. Check selected graph protection.
4. At I = 15 minutes publish issue 42 at minute zero, timeout at 15,
   retry at 16 then 18 after another failure. Verify stale at 15,
   unavailable at 45 with continued failures, recovery to empty then a
   value. Repeat with early 403 and immediate withdrawal. Exercise invalid
   JSON, wrong shape, declared and streamed oversize, hung DNS, trickle and
   outage. Verify deadline, no worker leak and no invalid replacement.
5. Hold a result across edit, token replacement, deletion and ID reuse,
   Sleep and shutdown. Release it and check both status and consumer for
   obsolete publication. Check wake, restart, server delay and manual Retry.
   During a hung fetch advance playback and admit Sleep without waiting
   on I/O. While awake let the healthy peer progress after safe timeout
   retirement under the turn rule.
   Feed a trusted disposable layer local data through outage and recovery.
   Verify expiry, restored value and unchanged photo, dwell and history.
6. Run the [Sources journey](../ui-design.md#connection-management) under
   [rendered checks](../development.md#rendered-journey-checks) at 1366×768,
   320×680 and local 1920×1080. Inspect both themes, keyboard correction,
   touch scroll, pending cancellation, stale feedback, dirty return,
   dependency refusal and confirmation. Verify actual saved state,
   local hold and Return and remote playback isolation. Retain safe
   representative captures and distinguish virtual from physical evidence.

Implementation includes dependency locks, native install and update inputs,
operator instructions for grants, secure transport, reset and recovery,
and Unreleased notes. This design change ships no behavior.
