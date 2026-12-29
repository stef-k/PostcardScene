# Installation, recovery and operations

Package bootstrap, shared persistence/migrations, reliability, release/install/update, backup/restore and release evidence.

Read the [architecture entry point and map](../architecture.md) first. Together,
the overview and linked subsystem documents form the architecture authority.

Deployment instructions remain in [Installation and diagnostics](../reference/installation.md); product usage and setup begin at the [documentation home](../index.md).

## Bootstrap package and tooling

Issue #12 establishes one `postcardscene` distribution under `src/postcardscene`,
with side-effect-free `web` and `runtime` namespaces. The #138 contract supports
CPython 3.12–3.14 (`>=3.12,<3.15`), covering the managed targets' distro defaults. Static
`[project].version` in `pyproject.toml` is the sole application version authority.
The first stable V0 line is `0.1.x`. No runtime constant,
Git-derived version or environment override is added. Issue #13 adds Flask as the control-plane
dependency; the core and runtime namespaces remain independent of Flask.

uv CLI >=0.13.4 and the committed `uv.lock` own project environments and dependency
resolution; release/CI use 0.13.5. The separate `uv_build==0.12.10` backend owns
builds and does not fetch dependencies or supply a TLS trust store. Ruff is the sole project-local formatter/linter and pytest
the test runner. Quality runs the full suite on 3.12 and locked behavioral
checks on 3.13 and 3.14, with one build/package smoke on 3.12. The
[CI contract](../development.md#v11-ci-contract) defines the split. Generic Linux CI proves
Python portability only, not Raspberry Pi ARM64, graphics, codecs or devices. No mandatory static type checker is introduced;
revisit typing when substantive contracts warrant it.

## Shared persistence

Issue #14 freezes the shared persistence foundation in `postcardscene.persistence`:
ordinary SQLAlchemy 2.x models/metadata and explicit unit-of-work sessions, usable
without Flask. Alembic owns all schema changes through packaged online migrations;
a thin Flask CLI adapter exposes upgrade/check/revision commands. No extension
owns a separate Flask-only model or session layer.

The database is an absolute host-local file, defaulting to
`/var/lib/postcardscene/postcardscene.sqlite3`, configurable with `DATABASE_PATH`.
The operator/installer provisions its shared application-group parent directory;
network storage is suitable for external media, not this database. Normal access opens an existing
file only. App construction is lazy and performs no schema work; transactions
reject missing/unrecognized/incompatible databases before application use.

Connection policy is SQLite WAL, `foreign_keys=ON`, `synchronous=FULL`, a five-second
busy timeout, and automatic WAL checkpoints at 1000 pages. Only explicit migration
enables WAL; ordinary access validates it. Use SQLAlchemy `NullPool` so each unit
of work gets a fresh connection, closed on completion. The schedule worker opts
into a separate zero-timeout engine so even connection setup cannot wait on a
SQLite lock. Both paths use the same connection setup and schema validation.
Engines are process-local; never pass connections/sessions across process
boundaries. SQLAlchemy emits explicit deferred `BEGIN` for consistent
transactional reads and DDL, overriding sqlite3 legacy
transaction handling. Do not override isolation level on these connections.

WAL permits readers alongside one writer, not concurrent writers. All owners use
short transactions; prepare network/media work outside them and commit catalog
batches between cancellation checks. Reads hold snapshots until completion;
long readers can delay checkpointing and grow the WAL. A competing write can fail
with SQLite BUSY/LOCKED after the timeout, or immediately for a stale read snapshot.
Roll back and surface the failure. Later owning features may retry the entire
idempotent unit with a bounded policy, never just a statement or a tight loop.
The foundation does not retry automatically or use SQLite as a work queue.
Independent-engine tests exercise reader visibility, writer contention and
recovery on a real local SQLite file; they do not claim network-filesystem support.

`Database.transaction()` owns commit/rollback/close, with autoflush disabled and
normal expire-on-commit behavior. No implicit Flask teardown commits or persistent
runtime sessions are allowed. Future models inherit the common `Base`, including
stable constraint naming for migration generation. No domain tables are needed
for the baseline.

Identity combines the installed `postcardscene` distribution version (from the
single `pyproject.toml` version), SQLite `application_id=0x5053434E` (`PSCN`), and
the exact Alembic revision (`0001_baseline` initially). Application access accepts
only the packaged expected revision. Migration accepts an empty file or a known
single revision with matching file identity; it refuses unknown/unversioned
nonempty databases. Revisions are immutable once shipped. Future schema changes
update the expected revision and must demonstrate preservation across upgrade.
Identity supports comparison/recording for #26/#27 but is not by itself proof of
backup or cross-version restore compatibility. `0013_override_revision` adds a
nonnegative revision defaulting to zero without changing an existing override or
other durable data. It requires the same explicit migration and old-schema
recovery point as other forward changes. Restore still requires the archive's
exact application version and schema.

`Database.check()` validates identity/WAL, SQLite quick integrity and foreign-key
integrity without repair. Compatibility/integrity failures raise `DatabaseError`;
SQLAlchemy storage/constraint/locking exceptions remain distinguishable to callers.
SQL parameter values are hidden in SQLAlchemy exception formatting; raw exceptions
still belong only in protected diagnostics. This is a primitive for later
operator/backup checks, not a status UI or recovery implementation. Migrations
require all database users stopped; production backup/update orchestration stays
with #26/#27. See [Development](../development.md) for initialization and development commands.

## Reliability, logging, and resource bounds

PostcardScene is intended to run unattended for long periods.

The runtime must tolerate:

- service restart
- host reboot/power loss
- display absent at boot
- display disconnect/reconnect
- NAS temporarily offline or unresponsive
- internet/provider outage
- Chromium crash/hang
- browser media load failure or stalled video
- malformed/unsupported media
- missing files
- renderer stall
- catalog interruption/restart

The control plane should remain reachable whenever the host itself is healthy.

#122 freezes `postcardscene-runtime.service` supervision and the installed
[path/logging contract](../reference/runtime.md#installed-runtime-service-122).
`/etc/postcardscene/config.py` is the shared trusted operator configuration for
installed runtime and web services. #131 supplies foreground `postcardscene-web`
using Waitress; #125 packages its independently supervised
[web unit](../reference/runtime.md#installed-web-service-125), with persistent writes
limited to shared state and read-only private signing authority. Web runs as `postcardscene-web` with primary
GID `postcardscene`, without runtime device/Wayland authority. Shared SQLite
under `/var/lib/postcardscene` uses group `postcardscene`; #26 owns exact modes,
umask and two-UID WAL/SHM evidence. Private durable signing authority is instead
`/var/lib/postcardscene-web/session.key`, web-owned 0600 under web-owned 0700 parent.
#26 initializes it through existing auth authority as the web UID; RuntimeHost
never reads it. #27 must explicitly back up/restore this sensitive authority.
See the [serving/identity contract](control-plane-and-security.md#production-serving-131).
`/var/lib/postcardscene` is durable,
`/var/cache/postcardscene` replaceable, `/run/postcardscene` transient, and
`/run/postcardscene-wayland` independently graphics-owned. Application startup
does not recursively provision or repair these roots; #26 owns provisioning.

V0 runtime lifecycle logs use stdlib logging and journald only, with fixed safe
messages and no raw exceptions/tracebacks or host/configuration values. Distro
journal limits own persistence/rotation; no duplicate application log tree or
global journald configuration mutation is introduced. Cache growth should be
bounded/cleanable. Low disk-space state should be visible through status/doctor
paths rather than discovered only after corruption/failure.

## Owned storage health (#123)

`postcardscene.resource_health` supplies immutable ordinary-Python snapshots for
explicit trusted durable-state, cache and transient-runtime roots. Overview checks
only the installed `/var/lib/postcardscene`, `/var/cache/postcardscene` and
`/run/postcardscene` roots, in that order. Custom database paths remain covered by
the separate `Database.check()` row; no parent-directory or mount discovery occurs.
The seam can be reused by #26 doctor with explicitly supplied owned roots.

Each direct `os.statvfs()` call uses `f_blocks * f_frsize` capacity and
`f_bavail * f_frsize` free bytes: space available to the unprivileged application,
excluding root-reserved blocks. Only zero fragment size falls back to `f_bsize`.
Counters and byte products must fit unsigned 64-bit values. Invalid integer
values (including booleans), nonpositive capacity, negative free space, free above
capacity and stat/arithmetic failures return unavailable with fixed safe reasons.

Frozen V0 thresholds are critical first: free bytes **< 256 * 1024 * 1024** OR
free/capacity **< 2%**; otherwise warning if free bytes **< 1024 * 1024 * 1024** OR
free/capacity **< 5%**; otherwise healthy. Comparisons are strict: equality alone
does not trigger that threshold, but the other dimension can. Integer
cross-products compare the ratios exactly without floating-point rounding.
Thresholds are not configurable.

One authenticated Owned storage row presents the worst state using
critical > warning > unavailable > healthy, with durable state first in details
and each unavailable resource still named. It exposes rounded free GiB and fixed
states, never paths or exceptions. This is a current host snapshot and advisory
only. Requests never trigger cleanup. The managed runtime separately uses this
policy for [cache reclamation](graphics-and-panel.md#managed-chrome-caches-126).
External media/NAS and backup destinations are excluded. Journald retention
remains with systemd. #26 owns doctor and service installation checks.

## Release, installation, and update boundary

V0 targets a managed native Linux installation rather than requiring users to deploy from a Git checkout.

Expected conceptual layout separates:

```text
application payload
configuration
secrets
SQLite/durable application state
replaceable caches
transient runtime state
logs
backup destination
```

Normal managed installation should use an isolated project-owned Python environment or another equally safe supported mechanism rather than modifying distro-owned Python through privileged pip installation.

### Deterministic release inputs (#138)

The canonical application payload is one standards-compliant
`postcardscene-<version>-py3-none-any.whl`, built from an immutable source candidate
with `uv build --wheel --no-sources`. A native/platform wheel fails validation.
The wheel carries Python modules/console scripts, Alembic migrations, Flask
static/templates, runtime/web units and graphics systemd/PAM/labwc/helper assets.
Payload validation compares all package files with tracked source; no generated
host configuration, secrets, database, cache/profile, backup or credentials belong
in it. Release secret/dependency auditing remains #29's responsibility.

`uv.lock` remains resolution authority. The generated `runtime-requirements.txt`
is the exact pip-compatible runtime-only export, with hashes and without the local
project or development dependencies. A stale export fails the repository package
check. The managed installer and archive smoke first replace the distro's venv seed
pip with pip 26.2.2 (vendored certifi 2026.10.19), using the advisory's direct wheel
URL and SHA-256 before any runtime dependency fetch. Failure stops staging. The
hash authenticates this first download even with an affected seed trust bundle;
system Python and pip-less uv project environments are not modified.
Clean installation then uses `pip install --require-hashes --only-binary=:all:
-r runtime-requirements.txt`, then installs the application wheel `--no-deps`.
Targets never resolve fresh unconstrained dependencies or fall back to source
builds; unavailable compatible wheels fail visibly.

New bundles must declare the current Python range exactly. Forward update can
still recognize an installed predecessor declaring `>=3.11,<3.15` after the
usual wheel and installed-payload checks. The host must meet the new floor.

Future release tags must be exactly `v<project.version>`, such as `v0.1.0rc1` or
`v0.1.0`. Tag, wheel metadata, installed `importlib.metadata.version("postcardscene")`,
Overview and release manifest must agree exactly before publication; #143 owns
that publication gate and final manifest/checksums.

The GitHub Release archive is
`postcardscene-<version>-linux-native.tar.gz`, containing:

```text
postcardscene-<version>-py3-none-any.whl
runtime-requirements.txt
install.py                 # trusted CLI/lifecycle entry point #140/#153
install_inputs.py          # deterministic input/wheel validation #153
install_host.py            # fixed host provisioning primitives #153
install_services.py        # exact managed systemd host support #164
install_home.py            # managed home and profile provisioning
install_chrome.py          # Chrome package authority
install_lifecycle.py       # administrator continuation and confirmed purge
install_preflight.py       # standalone read-only install support #139
install_update.py          # internal pre-mutation update primitives #175
install_update_state.py    # exact durable phase-file primitives #175
install_command.py         # bounded managed subprocesses #176
install_update_recovery.py # old-version recovery/shared flock #176
install_update_database.py # interrupted DB identity #176
install_update_transaction.py # quiescence/migration/commit #176
install_update_assets.py   # atomic target assets/symlink #177
install_update_finish.py   # activation/retirement/finalization #177
release-manifest.json      # release child #143
```

Only explicitly documented release metadata/checksums may extend that shape.
`install.py` is a standalone stdlib-oriented entry point. No source checkout
or preinstalled PostcardScene import is required. #138 supplies inputs and freezes
the initial layout, expanded by #153 with the two reviewed support modules;
it does not create an installer, mutate a host, migrate production
state or publish a release. GitHub Releases is the V0 channel; no PyPI publication,
`.deb`, APT repository, Docker or frontend build is introduced. Repacking different
bytes creates a new artifact candidate requiring new checksum/evidence.

Stable releases should be tied to immutable source/tag/version identity and final artifact checksums. Clean-install smoke tests, explicit migrations, diagnostics, backup-backed forward updates, and safe removal/reinstall are V0 lifecycle requirements.

V0 does not require an APT repository, mandatory `.deb`, Docker, an auto-update daemon, or a transactional application/database rollback engine.

### Managed-host preflight (#139)

The standalone stdlib `install_preflight.py` freezes the read-only gate consumed
by #140's native installer and shipped beside it by #143. Managed V0 targets are
Raspberry Pi 4/5-class ARM64 with Ubuntu Server 24.04/Noble or 26.04/Resolute LTS,
or Raspberry Pi OS 64-bit / Debian 13 Trixie. Point releases keep those identities;
generic x86 CI remains portability evidence. Distro differences are provisioning
data, never alternate application or graphics architectures.

The frozen result contains either safe failure categories with no plan, or a
closed immutable package/tool/seat/action plan. Ubuntu checks the separately
installed Google Chrome Stable ARM64 package against Google's scoped signed APT
authority. The installer package plan contains only distro archive packages.
Other recognized host families have no production browser fallback. Distro CPython
3.12–3.14 with venv/ensurepip is required before provisioning. Default logind/PAM
and explicit seatd retain #62 ownership. Missing installable tools are actionable;
unknown package authority, unsafe/non-local roots, existing unrecognized
accounts/installations/units and unavailable host facts fail closed. Tty1/getty
and display-manager conflicts remain explicit actions for the installer.
The installed plan includes system Python GTK/layer-shell bindings for local
controls. Neither clean-install nor update preflight requires mpv.

Every plan also requires settled dpkg states across all architectures.
This covers indirect dependencies that can satisfy APT even while broken.
Preflight checks before package provisioning as well as before payload creation
or update staging, so the installer never relies on APT to repair the host.

No package/user/directory/config/venv/service/database mutation occurs in this
gate. Existing managed-state recognition belongs to #140/#142; standalone preflight
accepts clean installation only. #142 adds an installer-internal preserved mode
only after verified removal or purge; prerequisite policy is unchanged. The plan is a snapshot, not a reusable grant of
filesystem/service authority: the installer must revalidate before mutation.
See [operations](../reference/installation.md#read-only-managed-host-preflight-139) for fixed
packages/paths, command bounds, package evidence and diagnostic interpretation.

### Immutable release bundles (#143)

The release workflow accepts only the exact package-version tag at its recorded
commit, with clean locked validation and pinned uv. Both tag push
and manual release require successful full tests on CPython 3.12, 3.13 and
3.14 at that commit before any publication. It builds the final archive,
external `SHA256SUMS` and minimum candidate notes; publication uses native `gh`
through a draft with write permission confined to the publish job. Existing
releases are never overwritten. The validated package/tag version determines
GitHub prerelease status: pre/dev versions are prereleases and final stable
versions are normal releases, with no manual override. Publication does not close
V0 readiness or the physical/security/recovery gates.

External checksums authenticate downloaded archive bytes before extracted code
execution. The fixed schema-1 manifest records source/tag/version, wheel Python
range, managed target classes, packaged application ID/Alembic head and size/hash
for every other member. `install_inputs.py` validates the exact extracted set and
returns authenticated bytes before host/preflight helpers execute. The validator
itself runs only after all code-owned support/requirements pins pass. Those pins
remain defense in depth; `install.py` never pins the manifest that hashes it.

Archive metadata/order/timestamps are normalized and final bytes are smoked in an
isolated extraction/venv. No optional inventory format is adopted. Repacking
changes candidate authority and requires fresh sums/evidence; reproducibility is
scoped to identical source/tool/compression inputs. See
[release operations](../reference/installation.md#verified-github-release-bundles-143)
for the exact trust and operator sequence. Install/remove/reinstall retain their
existing lifecycle and support split; update and backup/restore remain separate.

### Managed initial installation (#140)

Standalone `install.py install` consumes the validated #138 wheel/requirements
and pinned reviewed support before host mutation. #153 separates deterministic
input/wheel validation into `install_inputs.py` and fixed host provisioning into
`install_host.py`; #164 factors exact systemd authority/retirement into authenticated
`install_services.py`. `install_preflight.py` retains read-only host inspection.
`install.py` retains CLI, phase ordering, recovery dispatch and the initial trust
authority. It reads the entire fixed support/requirements set with bounded,
no-follow, regular-file, one-link checks and authenticates all SHA-256 pins before
executing any helper. Only verified bytes are loaded; no ordinary sibling imports
or preinstalled application are needed. #143 includes these modules in the fixed
manifest/member hashes and clean archive smoke described below. Clean install and
preserved-state reinstall refresh APT only for missing distro packages.
After refresh, preflight revalidates candidate origins and determines which
packages still need installation. A prepared plan requires healthy native or
architecture-independent dpkg records matching APT policy and a successful
read-only dependency check. Both paths repeat preflight before provisioning
application state, even when they skip APT provisioning. Published bundles
also require the #143 manifest and integrity checks above.

The initial path selects logind/PAM, stages a root-controlled versioned venv,
provisions distinct locked runtime/web UIDs with shared primary group and setgid
SQLite state, then uses existing web-UID secret/migration/admin CLI authority
with umask `0007`. The runtime UID exclusively reserves the new empty DB file
with mode `0660` before Alembic writes its content; SQLite's `0644` initial file
mode cannot gain group write from umask alone. Versioned units/PAM and wheel-local labwc assets remain their
owning subsystems' policies. Root-owned web/runtime umask drop-ins grant shared
SQLite sidecar access without broadening private signing-key authority. Only
successful bootstrap permits atomic active-symlink publication and service
enablement/start. No legacy adoption, credential reset, update or DB rollback is
introduced. Repeat installs reject installed authority unchanged; #142 recognizes
only the exact removed-preserved footprint for compatible reinstall.

See [managed operations](../reference/installation.md#managed-initial-installation-140) for
exact modes, phase/failure recovery and conflict records. Privileged disposable
Linux CI proves real distinct-UID SQLite/WAL/SHM and panel socket cooperation,
private-key/Wayland/device separation and canonical runtime/web service identity.
It does not establish ARM64 provisioning, graphics boot or physical HDMI support.

### Managed runtime home (#66, #93)

New managed installs use the locked runtime account's private
`/home/postcardscene` home and two private Chrome roots under `chrome`. The
installer publishes each context marker, its `profile` directory and the
`BrowserMetrics` mount point as one subtree. systemd mounts only the two
metrics directories read-only. App installation and update never install the
Google package or rewrite its APT source. The host owner follows the
[Chrome security-update policy](../reference/installation.md#chrome-apt-authority-and-security-updates-93-c3c).
The web account and durable SQLite paths do not change. Playback stays
disabled while qualification is incomplete.

After database commit, finish-forward can create a previously absent managed
home or add the new Chrome subtree to a recognized home. Both UIDs are
quiesced under the existing recovery lock. A legacy passwd home changes without
moving files. Existing profiles, packages and operator configuration are not
adopted, moved or deleted. Unrecognized or unsafe Chrome paths fail closed.
Retries recognize a fully published subtree and do not replace it.

Ordinary removal preserves the managed home and accounts. A compatible reinstall retains
the existing tree and adds missing Chrome paths only after DB/key and process
checks. Browser profiles are replaceable local state outside portable recovery
authority.

### Managed removal and reinstall (#142)

`install.py` owns lifecycle dispatch and staged-application compatibility checks;
`install_host.py` owns managed-state inspection, removal and reprovisioning.
Authenticated `install_lifecycle.py` bootstraps the database and key and recognizes
two additional footprints that would otherwise be partial installations.

After schema validation, a root-only `pending-admin` record binds the verified
manifest, service identities, configuration, conflict record, database and key
to the interrupted prompt. The same installer verifies the inactive release
and services under the backup mutation lock. The web UID checks schema and key
and creates only a missing administrator. An existing account survives loss of
the original success response. The record is consumed before activation.
Other partial states still require inspection.

Normal removal retains `/opt/postcardscene/service-conflicts.json` as root-controlled
ownership evidence alongside config, durable DB, private key and stable users/groups.
Payload, canonical service assets, cache and runtime roots are removed only after
validated ownership and service/process quiescence. Repeated removal is idempotent.

Confirmed `remove --purge` checks the verified bundle and host before downtime,
then uses the same service retirement and conflict restoration under the shared
mutation lock. Verify database identity on a private copy and inspect the
closed managed file set. Remove only application data, including marked Chrome
and earlier Snap contexts. Retain external archives, media, operator CEC approval
and other home files. A root-only `retained-accounts` receipt binds the locked
users and groups to the marked home so a fresh install can reuse their numeric
ownership without adopting unrelated accounts. No UID or GID is freed.

Compatible reinstall classifies preserved state before the internal prerequisite seam, checks
incoming schema/application identity using a detached DB snapshot, and reuses admin
and key authority without migration or initialization. Current conflict state is
atomically recaptured before reserving graphics. Partial layouts fail closed.
See [remove/reinstall operations](../reference/installation.md#managed-remove-and-reinstall-142).
The full fixed support set remains authenticated before any helper execution;
#143 publication and #144 recovery-backed updates remain separate.

### Forward-update preparation (#175)

The externally verified executing target bundle remains the only target-code
entry. Authenticated `install_update.py` supplies internal recognition/staging;
`install_update_state.py` owns bounded exact phase-file operations. The public update command is completed by #177. #176 owns recovery locking, quiescence and migration;
#177 owns committed activation and the public CLI; #178 owns lifecycle evidence.

Recognition reads the current root-controlled release wheel without executing
it or opening SQLite. Its version, wheel hash, Python boundary, application ID
and linear migration graph establish source identity independently of the target.
The active symlink, installed distribution location/METADATA/WHEEL, stored inputs,
current wheel-derived host assets, durable/config/key metadata, identities and
service-conflict record must agree. Internal managed preflight rechecks host,
package/tool and service prerequisites without installing/upgrading anything.

Only an exact fresh target release is staged, in wheel -> requirements -> venv
order. The staged target's explicit `packaging` dependency supplies real PEP 440
ordering; normalized equality and downgrades fail. The current wheel head must
lie on the target's single ancestor chain, with shared revision ancestry unchanged.
Same-schema forward application versions are valid. Concrete live DB identity is
not inferred from this check: #176 must prove it through old-version strict backup
verification and target migration/check before mutation/commit.

Before phase persistence, the same authenticated target may discard/re-stage
only one inactive extra release whose top-level shape follows the staging order,
whose present wheel/requirements match exactly and whose tree passes existing
bounded payload cleanup checks. Foreign or unsafe residue is preserved for manual
reconciliation. Handled staging failure removes only the attempt-owned target.
Ordinary install/remove classification remains strict and accepts no extra roots.

The sole authority file is `/opt/postcardscene/update-state.json`, root:root 0600,
regular/no-follow/one-link, containing only `phase` (`prepared`, `migrating`,
`committed`), source version/wheel SHA/schema and target version/wheel SHA/manifest
SHA/schema. The fixed `.postcardscene-update.new` sibling is non-authoritative;
only exact safe metadata permits its removal. Writes fsync complete JSON before
atomic replacement, then fsync the parent; removal also fsyncs the parent.
Scratch alone never establishes a phase. Exact persisted identities permit intact
old+target recognition; mixed activation/partial old cleanup follows #177 below.
No archive path, recovery token, backup result or fourth staging phase is persisted.


### Recovery-locked forward commit (#176)

Authenticated `install_update_transaction.transaction()` consumes #175 staging and
yields only after durable `committed`, retaining the same canonical backup flock
through its caller context so #177 can activate without a release/reacquire gap.
The bootstrap mirrors #170's exact root bootstrap/private-parent/inode checks;
old backup code is never imported into the root installer process. Fixed old-Python
helpers run as the web identity, with inherited fd for `_create_locked` and ordinary
strict `verify`. Only the complete immutable verification result and selected path
are carried in memory. Policy supplies a destination only; no history authorizes work.

After strict verification, write `prepared`, retire the timer/oneshot then each
service in reverse order, attempting all retirement/inspection steps despite failure.
Require persistent disabled state, inactivity and no managed UID processes. A phase
file never proves quiescence. Revalidate the old DB head before entering `migrating`;
a valid explicit archive cannot authorize initializing an empty/unrecognized live DB.

Interrupted-head classification copies stable main/WAL bytes to private local scratch
(up to 4 GiB combined, 120-second cooperative copy/SQLite budget). SQLite opens only
the private copy; source signatures reject changes. Exact application ID, WAL mode,
quick/foreign-key integrity and one exact old/target revision are required. Unknown
or intermediate heads fail stopped. Old head needs a new strict recovery point;
target head needs target `db check`; same-schema reruns still execute upgrade/check.

The authenticated staged Python runs the exact managed Flask `db upgrade` then
`db check` as web with the fixed config/environment, cwd `/`, bounded time/output,
and inherited mutation fd. `install_command` owns that shared subprocess boundary.
Only exact target application/version/ID/schema output permits `committed`. Migration
failure preserves disabled units and old assets/symlink; after commit there is no
old-app restart, automatic restore or downgrade. Public activation/cleanup follows #177 below; full
installed update evidence is specified below. Existing #27 APIs and behavior are unchanged.


### Committed finish-forward update (#177)

The target bundle exposes `install.py update` with mutually exclusive backup
destination/recovery-archive options, as documented in the operations guide.
`install_update_assets` owns exact old/target file validation and atomic replacement;
`install_update_finish` owns committed recognition, activation and retirement.
The persisted target wheel/manifest/schema identity and staged target DB check
are mandatory under the continuous mutation lock. Before creating mixed assets,
all app units and the backup timer/oneshot must be persistently quiescent.

Each external asset uses its exact ignored `.postcardscene-update.new` sibling:
root:root 0644, regular one-link, exact target bytes. Exclusive no-follow creation,
file fsync, replacement and parent fsync precede daemon-reload and fixed tmpfiles.
The root-owned target symlink uses the same reserved suffix and parent fsync on
both sides of replacement. Unknown active or scratch bytes fail closed.

Coherent target DB/assets/symlink authority permits idempotent service activation
and a bounded root doctor check. All installation-critical results must be ready;
nonfatal advisory or physical capability warnings are not false installation
failures. Any activation/check failure attempts every service/timer retirement.
No old app or DB rollback occurs after committed.

Only after successful target checks may the exact inactive source release be
recursively removed. A partial source tree needs structural root-owner/no-mount/
no-device/no-hardlink safety, including confined dangling links after interrupted
removal, rather than an intact old wheel. No other release path gains deletion
permission. Timer enablement precedes shared-lock release; timer start/active
verification follows it. Fsynced phase removal is last, and ordinary target-only
installed classification is required for success. These contracts do not establish
physical Pi/HDMI support.


### Managed update evidence and #144 audit (#178)

The single PR-only Quality installed-Linux lane builds a CI-only `0.0.0`
predecessor from immutable parent `fde2cd540220e53c19d726147aa8956f45ce0d91`.
A separate temporary repository changes `pyproject.toml` version and its
`uv.lock` entry (runtime export stays byte-identical), then backports #190's
uv/pip tooling fix and corresponding installer host pin. Product/schema code stays
frozen. One local unpushed synthetic commit runs its security-patched builder with
`require_tag=False` through a test helper. Both SHAs, the explicit tooling backport
and final archive checksums are recorded; no tag
or historical release is created. The candidate uses its own normal release builder.

External checksums precede extracted code execution. The target bundle's public
CLI performs uninterrupted and SIGKILL-resumed updates with real two-UID durable
state, shared flock, old-version creation/reverify, quiescence, exact staged-target
upgrade/check, asset/symlink activation, doctor and final managed classification.
The representative interruptions cover staging, prepared-before-stop, migrating,
and committed target-symlink scratch. Focused root tests retain finer atomic-write,
unknown-head, post-activation failure, partial retirement and timer/final cleanup
coverage. No extra CI lane or historical release matrix is introduced.

The frozen predecessor has schema `0012_backup_policy`. The current pair exercises
a forward migration through `0013_override_revision` to `0014_signal_cec`, preserving
the prior override and initializing its revision. #218 widens the checked
display choice, preserves saved values and initializes the runtime-owned
compatibility handoff flag to zero. A separate installed-target
fixture upgrades from recognized `0011_display_power_settings`. Future real releases should use the immediately
previous supported release when available. The x86 preflight/graphics substitutions
prove software authority only, never ARM64/Pi/HDMI/4K/acceleration/audio capability.

#144 acceptance maps to #175 identity/staging/state contracts, #176 continuous
recovery/quiescence/migration contracts, #177 committed finish-forward contracts,
and #178 release/installed/interruption evidence plus operator/release documentation.
The installed drill compares all non-catalog durable rows, exact config/key/conflict
bytes and identities, retains recovery archives and requires target-only ordinary
`installed_managed` authority. No update semantics are deferred to #145. Full Quality
must pass on the delivery head before closure, and merge remains required before
marking the child complete. #26 remains open for #145's later cross-epic candidate gate.

Before `committed`, #160 old-version same-version recovery remains available only
while old assets/symlink are authoritative and after the updater releases the lock.
After `committed`, recovery is finish-forward only; old bytes cannot authorize
rollback. `VerifiedBackup` stays in memory, never persisted authorization. Backup
archives remain #27-owned and are never deleted by update cleanup.


## Installed doctor (#141)

`postcardscene-doctor` owns bounded, read-only administrative aggregation of the
existing persistence, persisted catalog, resource, serving and graphics seams.
Its closed immutable check model supplies both human and JSON output. Exact
#140 layout metadata and the explicit installer console-script set include doctor;
#143 retains final release-manifest/member-hash authority.

Each check runs in a short-lived isolated Linux child with a five-second deadline,
fixed output vocabulary and bounded tool capture. It never executes Python host
configuration: literal assignments feed the existing serving validator; dynamic
configuration is unavailable to this read-only observer. DB checks use a bounded
private main/WAL copy, rejecting concurrent changes, so SQLite cannot create or
modify installed sidecars. Only disposable scratch is writable and parent-owned
cleanup survives check timeout. This sample is not a backup or recovery claim.
Graphics ownership is not bypassed, and executable tool prerequisites do not
establish device/physical capability. See [doctor operations](../reference/installation.md#installed-read-only-diagnostics-141)
for limits, result/exit categories and repair/evidence ownership.

## Backup and restore boundary

#158 implements one packaged `postcardscene-backup` CLI and ordinary-Python
`postcardscene.backup.create`, `verify`, and `list_backups` APIs. Manual commands
run as the existing `postcardscene-web` UID, outside Flask/runtime. They neither
gain privileges nor broaden the private signing key's permissions.

#133 classifies administrator password hashes/session identities as durable SQLite
state, the signing file as durable sensitive authority for faithful signing
continuity, and third-party provider credentials as none in V0. This classification
preserves the existing matching database/key restore and archive mechanics.

[V1.3 provider recovery](connections.md#recovery-and-removal) extends staged
invalidation and installation inventories while retaining the archive format.

The flat gzip/ustar v1 recovery set is exactly `postcardscene.sqlite3`, `config.py`,
`session.key`, and `backup-manifest.json`. Capture validates the managed canonical
config, runtime-owned DB, web-owned key and their parent metadata without following
symlinks. Config uses the installer's literal-assignment convention and must retain
canonical DB/key paths. Existing config/key bytes are copied exactly; neither is
executed or printed. SQLite's read-only online backup API captures the whole DB in
bounded page batches without a checkpoint, migration, vacuum or application-held
SQL transaction. `Database.check()` checks the private snapshot's packaged identity,
WAL mode, quick integrity and foreign keys before publication.

The DB can physically contain `MediaItem`/`MediaCatalogState`; the fixed manifest
classifies these as `regenerable_reconcile_required`. #160 owns invalidating those
observations and requiring fresh Source reconciliation. External media/provider
assets, cache/runtime/browser state, logs, release payload, systemd/PAM/tmpfiles,
host-specific `service-conflicts.json` and the local CEC approval
`/etc/postcardscene/cec-playback` are excluded. The latter is operator-owned,
preserved in place and never restored from an archive. Archived `config.py` is
still restored byte-for-byte, but cannot enroll a replacement host on its own.

Schema-1 manifest fields are closed: archive schema/kind, UTC creation time,
application version, SQLite application ID/schema revision, catalog classification,
and exact DB/config/key names with byte sizes and SHA-256. No manifest self-hash,
host identity, paths, environment or secret values are added. Normalized archive
members have mode 0600, UID/GID 0 and empty owner names. The fixed filename includes
UTC microseconds and application version. A sibling SHA-256 sidecar checks the
final archive bytes; checksums provide integrity, not encryption or proof against
an attacker able to replace both files.

The fixed packaged worker runs with Python isolated imports (`-I -B`) and cwd `/`,
excluding caller CWD, `PYTHONPATH` and user-site packages from its import authority.
Destination filesystem operations run in one disposable subprocess per worker call, bounded
by 30 seconds without progress, 300 seconds overall and one second kill/reap.
Capture also has a 120-second cooperative deadline. Private local `/tmp` scratch
ignores `TMPDIR`; host-local storage there is an operator prerequisite. Sensitive
files use 0600, directories 0700. A killed worker may leave private scratch or
incomplete destination files; kernel-stalled cleanup is explicitly uncertain and
never waits indefinitely. No other destination or storage root is selected.

Publication pins the exact existing absolute destination without symlink traversal,
stages destination-local private files, fsyncs, and uses Linux atomic
`RENAME_NOREPLACE` for each final filename. Unsupported filesystems and collisions
fail closed. Pair publication is not a two-file transaction: only both final files
with a matching sidecar and successful full verification constitute a backup.
Manual creation does not apply retention. Verification first checks the external archive hash,
then bounded fixed structure before extraction to private scratch, exact manifest
and member hashes, and DB integrity. Extra/duplicate/path/link/device/extension
members fail closed. List scans at most 1000 direct entries, ignores foreign/temp
names without opening them, and reports owned pairs as verified, incomplete or
invalid. Exceeding the bound fails rather than presenting a partial inventory.

`VerifiedBackup` is immutable: archive filename/hash, UTC creation time, application
version, SQLite application ID, schema revision and catalog classification. It is
verification evidence only; #144 must reverify at use and #160 owns same-version
restore authority. #165 exposes DB-only authenticated policy/status and private-
snapshot doctor diagnostics; both remain advisory and perform no destination I/O.
Managed destructive restore is implemented by #170 below. #161 composes the
installed recovery evidence; installed update evidence is described in #178 above.
See [manual operations](../reference/installation.md#manual-sensitive-backups-158)
for command usage, size limits and confidentiality responsibilities.


### Concrete update recovery evidence (#161)

The stable #144 gate is exactly `postcardscene.backup.verify(selected_archive)`
returning the frozen `VerifiedBackup`. A recovery point is the **in-memory pair**
`(selected archive path, freshly returned VerifiedBackup)`, with all seven identity
fields listed above. There is no persisted recovery token or additional model.

Immediately before a durable/schema-changing update gate, #144 must select a
concrete path and invoke ordinary strict `verify()`. This reopens its sibling
sidecar/archive through the bounded worker and checks final SHA, fixed structure,
manifest/member hashes and DB identity/integrity. Even a newly created pre-update
backup must pass this same seam; `create()`'s return is not a second update gate.
Carry the path and immutable result through the attempt. Any later recheck must
return the **same complete `VerifiedBackup`**; a valid replacement pair with a
different identity cannot silently replace the selected recovery point.

Persisted `last_success`, `/backup` and doctor state are advisory only and never
select a recovery point or authorize mutation. #144 owns fresh creation versus an
explicitly selected point with acceptable recency; no generic 24/48-hour threshold
is frozen here. Verification does not authorize application/database downgrade;
exact same-version/schema restore remains #160 authority. #161 adds no update code.

### Non-destructive restore intake (#169)

`postcardscene.backup.restore.prepare_restore(archive, staging_root)` is a root-only
ordinary-Python seam consumed by the restore CLI. The caller supplies one fresh,
empty root-owned 0700 direct child of host-local `/tmp`; `TMPDIR` never selects it.
The parent and isolated `restore-stage` worker validate no-follow directory
ownership/mode and the same device/inode identity. Staging must share `/tmp`'s
filesystem; `/tmp` itself must be root-owned 1777. Extraction uses the pinned local
directory descriptor and exclusive private 0600 files.

The existing bounded worker copies the archive and consumes its external checksum
through the destination authority, then uses normal strict current-schema archive
verification. Retention's older-schema ownership seam is never restore authority.
Acceptance additionally requires the installed application version exactly,
`Database.check()`, at least one Administrator, literal-only canonical DB/key config
and a 32-byte signing key. No archived Python executes. Staged files must be private,
root-owned regular one-link files; no services or current durable state are touched.

`PreparedRestore` holds immutable verified backup identity, the exact private root
and its device/inode, plus fixed file sizes/hashes for the copied archive, manifest,
DB, config and key. Paths and member identities are excluded from repr; contents
are never returned. `revalidate_restore(candidate)` compares local authority and
all fixed file hashes immediately before target staging. It needs no backup
destination access, including after that destination disappears. This is an
in-process candidate, not a serialized token or permission to replace host state.

Failure cleans only accepted local scratch best-effort and returns fixed safe
categories. `restore_cleanup_uncertain` preserves confidentiality while reporting
unproven local cleanup; `worker_cleanup_uncertain` leaves scratch to a potentially
kill-pending worker. Successful scratch lifetime belongs to the restore caller.


### Guided identities and restore (#246)

Packaged revision `0016_photo_drafts` adds the draft table and a unique,
non-null, immutable instance token on Source. It adds the column in place
to preserve incoming foreign keys. A trigger rejects the SQLite migration
default on insert. Backfill each existing row once with independent 256-bit secure
random values. Verify uniqueness, foreign keys and preservation of IDs,
configuration, references, catalog and selection before accepting upgrade.
Generate a fresh token on every insert, including clones and recreation.
Reject collisions. Never derive tokens from IDs or content, copy them to
new rows or rotate them on edits. Keep existing integer keys and relations.
Packaged revision `0017_sequence_instance` applies these rules to Sequence
in place, preserving ordered occurrences, active selection and draft content.
No registry or identity changes for unrelated tables.

Revision `0018_source_instance` (#265) checks existing Source tokens before
replacing only the insert trigger. Like Sequence, each token must be SQLite
text containing exactly 64 lowercase hexadecimal characters without NULs.
Malformed rows stop the upgrade without repair or identity rotation. Restore
older archives with their matching package before upgrading the database.

Revision `0019_rich_scenes` adds [rich composition](rich-scenes.md#persistence-and-adoption),
immutable Scene and Widget identities and separate draft kinds. Existing
Scenes retain legacy execution. Apply the migration explicitly after the
normal recovery checkpoint. Use the matching prior package to restore
an older archive before upgrading it.

Whole-DB backup preserves instance tokens, drafts and their bindings.
For both in-place and replacement-host restore, keep the exact version,
schema and key checks below. After validation and before activation, extend
the catalog invalidation transaction to rotate Administrator.session_id
and every restored draft revision with fresh random values on every restore,
even for the same archive. Update only those fields for revocation, without
loading draft payloads into memory. Require success before restore commit
or use #170 pre-commit failure handling. Keep signing key bytes, account ID,
password hash, draft IDs, owners, modified times, content, instance tokens
and #238 baselines intact. Restored catalog readiness still requires normal
reconciliation. Never regenerate missing instance identities on load.

### Destructive managed restore (#170)

The existing CLI adds only root-only `restore <archive>`. `restore_execute` consumes
#169's local candidate and uses a fixed packaged `restore_host` boundary, independent
of extracted installer support. Read-only release/assets/conflict metadata checks
are reused; current config/DB/key contents need not be healthy. Exact target and
unit authority remains mandatory, including only three services and two backup
auxiliary units. No destination I/O follows candidate preparation.

Root takes the same #164 web-owned/shared-group/0600 one-link no-follow
lock. If absent, root creates it exclusively under the validated private parent,
sets its exact authority and validates it normally. An existing inode is never
replaced or repaired; the public entrypoint remains web-only. The lock
precedes all systemd changes and covers stop/disable, quiescence, raw rollback
capture, replacement, validation, catalog invalidation and service activation.
Timer and services remain persistently disabled throughout the destructive window.
Handled interruptions use the same bounded failure path; SIGKILL/power loss relies
on persistent disabled units and requires operator recovery.

`restore_files` captures bounded raw bytes and metadata to root-private local
rollback scratch, including existing sidecars, without opening current SQLite.
The candidate is revalidated immediately before per-target-filesystem staging;
copy-time size/hash checks, final owners/modes, fsync and atomic replacement protect
each incoming config/DB/key. No archived sidecar is restored. Pre-commit failure
attempts exact byte/metadata rollback, retires every unit even after proven rollback,
and preserves scratch when manual recovery is needed. Uncertain cleanup is visible.
Secondary cleanup failure preserves the primary restore error and adds the fixed
JSON field `cleanup: restore_cleanup_uncertain`; it never hides host state.

Commit follows canonical non-executing config validation, exact key authority,
current DB identity/integrity/Administrator checks and committed catalog
invalidation with login and draft revision rotation. The catalog-owned bulk helper is equivalent to superseding each
state with invalidation: delete MediaItems, advance/completely supersede generation,
handle current requests, reset result to `never_scanned` and clear attempt/success
freshness. All non-catalog durable rows remain, including Widget selection
mode and exact photo paths from `0015_photo_picks`. Reconciliation restores
eligibility only for matching paths. A restored compatibility handoff still
blocks ordinary startup and carries no wake authority. A historical backup
cannot describe later hardware operations. No scan is performed.

After commit, activation failure retains valid recovered data and attempts full
fail-stopped retirement. Successful activation enables/starts graphics/runtime/web,
enables the timer, releases the shared lock, then starts/requires the timer active
regardless of backup policy. One engine covers in-place and exact-matching fresh
replacement installation. Host-specific installation state remains untouched;
#161 exercises one canonical backup through in-place recovery and test-only host
loss followed by a clean exact-release install and replacement-host recovery.
The existing installed-Linux lane verifies original durable state and exact config/
key bytes, catalog invalidation, scheduled retention and install/doctor authority.
Only graphics activation is simulated; installed update evidence is described in #178 above.


### Persisted backup policy and daily due state (#163)

Explicit migration `0012_backup_policy` follows `0011_display_power_settings` and
adds one `backup_policy` row (`id = 1`), preserving existing appliance state.
`postcardscene.backup_policy` owns frozen policy/history/status values and short
DB-only transactions. Defaults are disabled, no destination, local hour 3 and
retention count 7. Replacement requires a real bool, an absolute nonempty path
of at most 4096 characters (nullable only while disabled; no NUL), integer hour
0–23 and retention 1–30. Validation never probes or resolves the destination;
#158's worker remains accessibility and filesystem authority. Malformed stored
policy/history fails closed with `DatabaseError`, rather than being defaulted.

`evaluate_backup_due` consumes an explicit aware UTC datetime, the existing
application IANA timezone, policy and history. It owes only the current local
date after its configured hour. A skipped DST hour is caught on a later invocation
that date; a repeated hour cannot duplicate a satisfied date. A satisfied ISO date
greater than or equal to today suppresses work after backward clock/date movement.
Downtime owes only today, without replay. Disable/re-enable and destination/hour/
retention edits preserve satisfaction. Invalid/unavailable timezone yields fixed
`timezone_unavailable`, never UTC fallback. `get_backup_status` reads the existing
application timezone and invokes this same evaluator; destination text is omitted
unless its authenticated caller explicitly requests it. #165 consumes this seam
from `/backup` and doctor's private snapshot; neither performs destination I/O.

`record_backup_attempt` records a nonnegative signed-64-bit UTC epoch-ns timestamp
and conservatively marks `failed` until verified success, including on interruption.
`record_backup_success` consumes an already obtained `VerifiedBackup`, explicit
success-completion epoch-ns and the scheduled obligation's ISO local date. It stores
only that date/time and the bounded exact #158 archive basename, refusing backward
satisfaction movement. The execution owner must record the attempt first and owns
serialization; no create/verify/list operation occurs in these transactions.
The closed results are `never`, `failed`, `ready` and `ready_retention_degraded`;
the last denotes verified success with failed retention cleanup. Later attempts or
failures preserve the last known-good success identity. Persisted history is
advisory operator evidence, never a verified recovery point: restore/update must
reverify the concrete archive and sidecar at use. #164 owns execution and retention.

### Scheduled execution and auxiliary lifecycle (#164)

`postcardscene-backup scheduled` holds one nonblocking `flock` on the local
`/var/lib/postcardscene-web/backup.lock`: regular, no-follow, one link, web-owned,
shared group, mode 0600 inside the protected private root. Manual create takes the
same lock; scheduled calls the already-locked create primitive and retains the
lock continuously through retention. Mutation workers inherit that same open
lock so controller death or kernel-stuck cleanup cannot permit a competing writer.
The lock survives ordinary removal and is never archived. Only confirmed purge
retires the locked inode with its private directory after services and workers
are gone and the database and signing key have been removed.

Each invocation reads one immutable #163 status snapshot with explicit UTC now.
Disabled/before-hour/satisfied return success without destination I/O. Unavailable
policy/time fails with a fixed safe category. A due invocation freezes destination,
retention count and due local date; it records one attempt, creates outside every
DB transaction, then records the already-verified identity for that captured date.
Retention uses the same destination/count. Failure preserves success and records
`ready_retention_degraded`; creation failure preserves the previous success identity.

Retention stays inside the existing isolated, bounded worker. At most 1000 direct
entries are enumerated; exact complete pairs require bounded checksum, flat archive,
manifest and member-hash evidence, without historical SQLite integrity scans.
V1 ownership accepts schema identifiers of 1–32 ASCII letters/digits/underscores
(starting with a letter/digit), including older revisions. Normal verification
keeps its separate current-schema equality check; retention ownership does not
establish recovery compatibility.
Deterministic oldest-first deletion retains the newest N owned pairs, reserving
one slot for the new verified backup even after a clock reversal. Foreign, temporary,
incomplete and malformed entries confer no deletion authority. Exact no-follow
file identities are rechecked immediately before unlink; uncertainty stops deletion.

The packaged backup oneshot/timer are auxiliary managed units. The three-service
`install_host.SERVICES` contract stays graphics/runtime/web. The hourly persistent
timer is enabled and started after coherent payload/schema activation on every
install/reinstall, including disabled policy. The web-UID/shared-group oneshot has
umask 0077, no capabilities/device access and a 660-second start timeout covering
both bounded worker calls. Destination access uses ordinary DAC, without a
policy-dependent unit path allowlist or mount/credential provisioning.

Clean preflight requires both units absent; installed classification checks exact
assets, effective unit authority and enabled/active timer without requiring the
oneshot active. Unknown PostcardScene units remain rejected. Removal retires the
timer and oneshot before service-UID quiescence, removes auxiliary assets and retains
archives, policy/history and private state. Failure recovery attempts timer stop,
disable and oneshot stop before always-on service recovery, preserving uncertain
assets for diagnosis. After verifying an intentional SIGTERM and worker retirement,
the installer uses `busctl` to call `ResetFailed` on that invocation’s systemd
object path. A stale path or failed call blocks cleanup without a unit-name retry.
Removed-preserved requires absent/inactive auxiliary authority;
compatible reinstall restores the timer without changing policy/history.

## Documentation and release evidence

Documentation is part of feature completion.

Before V0 closes, a new administrator must be able to determine support, install, configure, secure, diagnose, update, remove/reinstall, back up, and recover the appliance without reading implementation code.

Hardware claims should distinguish physically tested configurations from intended/untested possibilities.

PostcardScene is licensed under the MIT License. Before a public distributable release, the project must also provide any required third-party notices/attributions.

The V0 tracker/release issue owns exact-candidate closure evidence for:

- source/tag/version/artifact checksum
- CI/test/lint/security state
- schema/migration identity
- clean installation
- physical native 1080p graphics and evidence for any additional advertised configurations (deferred 4K is not a V0 gate)
- backup/restore
- security review
- operator docs/license/notices
- no known release blocker
