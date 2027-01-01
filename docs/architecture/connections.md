# Connections, credentials and cached data · V1.3

[Architecture](../architecture.md#architecture-map) · [#311](https://github.com/stef-k/PostcardScene/issues/311) · [Sources journey](../ui-design.md#connection-management)

Design for review against `081303e14411ad9c66bf81805aa3f732e9a2453a`.
Require fresh independent review and owner approval before implementation
or credential persistence under #29/#133. This describes planned behavior.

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

- Poll enabled reviewed rows once per second like #52. Limit to 32 saved
  connections including disabled (a small appliance inventory). Two saved
  fetch slots, oldest due first, tie by instance. One extra Test slot
  with no queue. At most one saved attempt per Source. A slow read leaves
  another slot and Test cannot starve refresh. Never enqueue unbounded
  tasks. Reject excess before saving. One Test result for 30 s
  after completion or until consumed, keyed to an unpredictable 128-bit handle and initiating
  login/visit. Poll once a second. Busy while occupied. Cancel on disconnect
  from the page via explicit cancel or after three seconds without polling.
  Recheck authority on each web operation. Drop expired and superseded results.
- Run attempts in killable spawned processes. Observe cancellation and
  deadlines at most 100 ms apart independently of DB polling. Close pipes,
  terminate, escalate to kill after 500 ms and reap within one second total
  in parallel. Keep uncertain slots charged, report cleanup failure and
  propagate shutdown failure within the existing 30 s service stop budget.
  Never wait for a fetch on playback or schedule threads.
- Gate on current operating intent. Use ScheduleWorker.active
  when present. Start closed until awake is established. With no schedule
  owner configured (including catalog-only operation), admit work while
  runtime runs. Never interpret schedule startup or error as absence.
  On Sleep intent close admission and invalidate attempts before panel work,
  including Test. Reject Test/Retry while asleep. Cancel on lost
  schedule authority and reopen on confirmed active state. Cancel on shutdown too.
  Keep prior eligible data aging through Sleep. Wake admits overdue work once.
  No catch-up. Pause, output loss and local setup alone do not stop refresh.
  Restart loses data, status, tests, Retry and backoff. Reread configuration
  and schedule initial work for all eligible connections. No startup fetch
  required to show unrelated content.

### Time and publication

Use monotonic elapsed time for scheduling and age, UTC for displayed
timestamps localized in application timezone. Whole minutes 5–1440,
default 15 (four routine reads per hour, daily option). First eligible
observation, re-enable or revision change is due immediately. Even rename
discards old observations. Success schedules the next attempt one interval
I after completion. For consecutive transient failure n starting at 1,
retry after min(I, 60 minutes, 1 minute × 2^(n−1)), saturating before
overflow. On 429 or 503 honor a longer valid Retry-After (seconds or HTTP
date converted once). Manual Retry makes one attempt due now, coalesces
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

Keep one immutable normalized result per Source in runtime RAM only,
at most 16 KiB serialized each (512 KiB total payload). No raw bodies,
history or durable cache. Publish only under current enabled, reviewed
instance, revision, exact configuration and credential binding, current
awake epoch and active attempt ID. Serialize the final short DB check
against writers and the swap against cancellation. Never hold a transaction
over network, IPC or rendering. Discard superseded failures too. Cancel
obsolete jobs on observation. Check current DB authority again on reads
and before reveal, fail closed on uncertainty. Invalidate old entries and
deadlines on edit, disable, clear, reset or removal. No stale ID reuse.

Poll local snapshots once per second while visible. Gate delivery by
current presentation and placement generation. Include remaining lifetime
so readers expire locally even on IPC failure. Remove invalid data on
the next poll at latest. Update only that placement on recovery. Preserve
timing, playback, history, static exposure and all unrelated layers under
[Rich Scenes](rich-scenes.md#integration-boundaries). No credential, privileged
URL or direct provider access in Canvas.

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
   While one fetch hangs and Test is busy, complete a second due Source
   before timeout, advance playback and admit Sleep without waiting on I/O.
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
