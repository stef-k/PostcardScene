# Development

[Documentation](index.md) · [Architecture](architecture.md) · [Install a frame](operations/installation.md)

Use CPython 3.12–3.14 and [uv](https://docs.astral.sh/uv/getting-started/installation/)
0.13.4 or newer. CI and release builds use uv 0.13.5.

```bash
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run pytest
uv build
```

See [project guidance](https://github.com/stef-k/PostcardScene/blob/main/AGENTS.md#project-local-development-tooling) for
installed Linux checks and the documentation-only CI policy.

## Control shell development

Use a private local directory outside the checkout for development. Set
`POSTCARDSCENE_CONFIG` to the absolute path of a trusted Python file there.
The key's parent must belong to your user with mode `0700`. Use your own
absolute paths in place of these examples.

```python
DATABASE_PATH = "/absolute/private/state.sqlite3"
SESSION_SECRET_PATH = "/absolute/private/session.key"
MEDIA_ALLOWED_ROOTS = ["/absolute/photos"]
```

With database users stopped, initialize the development installation.

```bash
uv run flask --app postcardscene.web:create_app auth init-secret
uv run flask --app postcardscene.web:create_app db upgrade
uv run flask --app postcardscene.web:create_app db check
uv run flask --app postcardscene.web:create_app auth create-admin --username admin
uv run flask --app postcardscene.web:create_app run --host 127.0.0.1 --no-debug
```

Sign in at <http://127.0.0.1:5000/>. Use the Flask server only for local
development. To reset this development login use
`uv run flask --app postcardscene.web:create_app auth reset-password --username admin`.
See [installed account recovery](reference/runtime.md#local-administrator-recovery-133)
for a managed appliance.

## Rendered journey checks

For meaningful changes to controls, setup or projected content, use
[established patterns and existing components](ui-design.md#task-layout).
Explain any necessary departure in the change description.

1. Run the application with representative disposable data. Follow the
   affected path from entry through its outcome. Include relevant errors,
   correction and return. Verify saved or observed results where applicable.
2. Capture and **look at** representative rendered screenshots at actual
   viewport size. Inspect hierarchy, wrapping, contrast, focus, clipping
   and which controls remain visible together. Include affected desktop,
   narrow (320 CSS px), both themes and local setup layouts, including
   shared pages in the local shell. Inspect projected changes on the
   rendered frame too. DOM sizes and automated checks alone are insufficient.
3. Watch behavior that stills miss, such as keyboard focus after rejection,
   touch scrolling, resize, a transition or delayed feedback. Fix affected
   usability and visual defects and repeat the affected steps before
   reporting completion. State any unresolved limitation explicitly.
4. Report the journey, viewing conditions and result with a small selection
   of safe captures available for review. Keep credentials, private paths
   and personal media out. Temporary browser tools suffice. No routine
   screenshot commits, video recording or new test infrastructure.

When independently reviewing, inspect relevant captures against the UI
contract. Replay changed interactions or unclear results where risk warrants
it. Reuse unchanged evidence within the existing review. Browser and virtual
setup checks do not qualify physical hardware. Require hardware only for
claims or contracts that depend on it.

## Runtime development

In another terminal with the same configuration, run
`uv run postcardscene-runtime`. Stop either process with Ctrl-C.
The default runtime handles catalog refresh requests. Managed playback
and panel operation require [additional host setup](operations/installation.md#enable-the-frame).

## Persistence development

The shared `postcardscene.persistence` module uses SQLAlchemy without Flask
contexts. Alembic migrations are packaged with the application; the thin Flask
`db` command group uses that same persistence layer (no Flask-SQLAlchemy or
Flask-Migrate extension is needed).

`DATABASE_PATH` defaults to `/var/lib/postcardscene/postcardscene.sqlite3`. It must
be an absolute file path on local storage, never an SMB/NFS filesystem or an
in-memory database. The installer/operator owns directory creation, permissions
and selection of the shared path for both services. Keep the parent directory
private to the service account; SQLite also needs permission to create WAL/SHM
sidecars there. Neither app construction nor normal database access creates a
missing file or directory. Tests supply isolated temporary paths.

For development, provision a private directory outside the checkout and put
`DATABASE_PATH = "/absolute/path/to/state/postcardscene.sqlite3"` in the trusted
Python configuration file selected by `POSTCARDSCENE_CONFIG`. Then run:

```bash
uv run flask --app postcardscene.web:create_app db upgrade
uv run flask --app postcardscene.web:create_app db check
```

`upgrade` explicitly creates an empty database or migrates a recognized revision
to the packaged head; repeated upgrades are safe. Stop all database users before
migration. It refuses unrelated, unversioned nonempty, corrupt and unknown-revision
databases. There is no automatic startup migration, `create_all`, stamping,
downgrade or repair path. App construction remains database-lazy so the migration CLI is available before
initialization; each application
transaction checks schema compatibility before yielding a session.

`check` performs schema/WAL, SQLite `quick_check` and foreign-key checks and emits
JSON application/version/file/schema identity only on success. It is a diagnostic
primitive, not a backup or proof of semantic correctness. Failures exit nonzero;
no check attempts repair. Python callers receive `DatabaseError` for compatibility
or integrity failures and SQLAlchemy exceptions for storage/locking failures.
CLI errors omit raw database details. Keep underlying exceptions in protected
operator diagnostics, not web responses.

Future models inherit `postcardscene.persistence.Base`. Use
`with database.transaction() as session:` for a short unit of work: success
commits, exceptions roll back, and the session always closes. Autoflush is off;
flush explicitly before queries that need pending changes. Commit still flushes,
and objects expire on commit. Do not share sessions across requests, threads or
processes, or retain them during network/media work. There is no request-teardown
commit or global scoped session. Flask callers obtain the process-local database
from `app.extensions["postcardscene.database"]`; runtime callers instantiate
`Database(absolute_path)` directly. Dispose the engine when its owner shuts down.

When a later issue changes models, import them into the migration metadata and
run `db revision -m "description"` in a writable development checkout against an
up-to-date disposable database. Review the generated Alembic script, including
SQLite batch operations and data preservation, format/lint it, update
`SCHEMA_REVISION` to the new single head, and test an explicit upgrade. The initial
baseline contains only Alembic revision bookkeeping and the SQLite application
ID; it does not pre-create future domain tables. Production uses packaged
migrations, never autogeneration. Forward production updates and restore require
[verified recovery](reference/installation.md#managed-forward-update-177). Replacing application files or
matching the schema revision alone does not establish safe rollback.

## Release input development

`pyproject.toml` is the sole application version authority for the
`0.1.x` V0 line. Installed metadata and Overview
read that distribution identity. Future release tags must equal `v<version>`;
tag, wheel, installed/Overview version and release manifest must agree before
publication. V0 publication belongs on GitHub Releases, with no PyPI publication
required.

After a deliberate dependency or version change, update `uv.lock` with `uv lock`
and regenerate the third-party runtime input using pinned uv 0.13.5:

```bash
uv export --format requirements.txt --locked --no-dev --no-emit-project \
  --no-sources --no-header --output-file runtime-requirements.txt
uv build --wheel --no-sources
uv run python scripts/check_release_inputs.py
```

When generated requirements or any installer support module changes, review
and refresh its corresponding `INPUT_HASHES` pin in `install.py` using `sha256sum`.
The release-input check requires a clean checkout, builds the final native archive
with its manifest/external checksums, and validates the exact extracted bytes.

uv 0.13.5 emits hashes by default; it has no `--generate-hashes` flag.
`--no-header` removes the invocation-dependent comment so the output is byte
reproducible. Never maintain `runtime-requirements.txt` by hand. The check rejects
a stale export, checks the pure-Python wheel metadata and complete tracked package
payload, then creates a disposable venv, bootstraps hash-pinned pip 26.2.2, and
uses that pip with `--require-hashes
--only-binary=:all:` for runtime requirements and `--no-deps` for the application
wheel. It verifies installed imports, entry points, assets and Overview identity.
It requires network access to the locked dependency wheels and runs once in
Quality. This is generic Linux Python evidence only.

## V1.1 CI contract

Quality and Native release use locked sync and report the interpreter
running the tests. The local development commands above still apply.

| Run | CPython | Required work |
| --- | --- | --- |
| Quality | 3.12 | Both Ruff checks, full pytest, existing root restore/update set, build and release input check, each once |
| Quality | 3.13 and 3.14 | Run the compatibility selection below on each |
| Native release | 3.12, 3.13 and 3.14 | Full pytest once per version at the same release commit, both Ruff checks once overall |

Run this selection from the repository root on each additional PR interpreter.

```bash
uv run pytest tests/test_auth.py tests/test_persistence.py \
  tests/test_operating_schedule.py tests/test_runtime.py \
  tests/test_presentations.py::test_preview_reports_only_observed_unavailable_picks
```

This exercises Flask sessions and CSRF, Alembic and SQLite contention, real
presentation preview and saved membership, clock transitions and runtime
startup and shutdown. Keep equivalent coverage if modules move. A collection
error, empty run or skipped area cannot establish compatibility. Optional
Chrome tests require separate browser evidence for UI changes.

Keep PR path filters, Package metadata and the separate installed-Linux
install, removal and interrupted update checks. Keep release validation
independent of PR filters and results. Require every release test lane before
publishing even a draft. Build and smoke the native bundle once on 3.12.

See [verified release bundles](reference/installation.md#verified-github-release-bundles-143)
for publication, download verification and lifecycle ownership.
